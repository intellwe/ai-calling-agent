import argparse
import asyncio
import audioop
import base64
import json
import os
import sys

import uvicorn
import websockets
from dotenv import load_dotenv
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import HTMLResponse
from fastapi.websockets import WebSocketDisconnect
from pydantic import BaseModel
from twilio.rest import Client
from twilio.twiml.voice_response import Connect, VoiceResponse

load_dotenv()

# ---------------------------------------------------------------------------
# Provider selection — set via CLI (python main.py --openai / --gemini)
# or via env var AI_PROVIDER=openai|gemini when using uvicorn directly
# ---------------------------------------------------------------------------
PROVIDER = os.getenv("AI_PROVIDER", "openai")  # overridden by __main__ below


def load_prompt(file_name: str) -> str:
    dir_path = os.path.dirname(os.path.realpath(__file__))
    prompt_path = os.path.join(dir_path, "prompts", f"{file_name}.txt")
    try:
        with open(prompt_path, "r", encoding="utf-8") as file:
            return file.read().strip()
    except FileNotFoundError:
        print(f"Could not find file: {prompt_path}")
        raise


# ---------------------------------------------------------------------------
# Environment variables
# ---------------------------------------------------------------------------
OPENAI_API_KEY  = os.getenv("OPENAI_API_KEY")
GOOGLE_API_KEY  = os.getenv("GOOGLE_API_KEY")
TWILIO_ACCOUNT_SID  = os.getenv("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN   = os.getenv("TWILIO_AUTH_TOKEN")
TWILIO_PHONE_NUMBER = os.getenv("TWILIO_PHONE_NUMBER")
NGROK_URL = os.getenv("NGROK_URL")
PORT      = int(os.getenv("PORT", 8000))

SYSTEM_MESSAGE = load_prompt("system_prompt")

# ---------------------------------------------------------------------------
# Provider-specific constants
# ---------------------------------------------------------------------------

# OpenAI
OPENAI_VOICE = os.getenv("OPENAI_VOICE", "shimmer")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-realtime-preview")
OPENAI_WS_URL = (
    f"wss://api.openai.com/v1/realtime?model={OPENAI_MODEL}"
)
OPENAI_LOG_EVENTS = [
    "session.created", "session.updated",
    "response.done", "response.content.done",
    "input_audio_buffer.speech_started", "input_audio_buffer.speech_stopped",
    "rate_limits.updated", "error",
]

# Gemini
GEMINI_VOICE = os.getenv("GEMINI_VOICE", "Aoede")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "models/gemini-3.1-flash-live-preview")
GEMINI_WS_URL = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
    f"?key={GOOGLE_API_KEY}"
)

# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------
app = FastAPI()


# ---------------------------------------------------------------------------
# Audio conversion helpers  (only used for Gemini — OpenAI handles g711 natively)
#   Twilio in:  mulaw 8 kHz  →  PCM 16-bit 16 kHz  →  Gemini
#   Gemini out: PCM 16-bit 24 kHz  →  mulaw 8 kHz  →  Twilio
# ---------------------------------------------------------------------------

def mulaw_to_pcm16k(data: bytes, state) -> tuple[bytes, object]:
    pcm8k = audioop.ulaw2lin(data, 2)
    pcm16k, state = audioop.ratecv(pcm8k, 2, 1, 8000, 16000, state)
    return pcm16k, state


def pcm24k_to_mulaw(data: bytes, state) -> tuple[bytes, object]:
    pcm8k, state = audioop.ratecv(data, 2, 1, 24000, 8000, state)
    mulaw = audioop.lin2ulaw(pcm8k, 2)
    return mulaw, state


# ---------------------------------------------------------------------------
# Shared Twilio routes
# ---------------------------------------------------------------------------

@app.get("/")
async def health_check():
    return {
        "status": "healthy",
        "provider": PROVIDER,
        "message": f"AI Voice Assistant running ({PROVIDER.upper()})",
    }


class CallRequest(BaseModel):
    to_phone_number: str


@app.post("/make-call")
async def make_call(request: CallRequest):
    if not request.to_phone_number:
        return {"error": "Phone number is required"}
    try:
        client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
        call = client.calls.create(
            url=f"{NGROK_URL}/outgoing-call",
            to=request.to_phone_number,
            from_=TWILIO_PHONE_NUMBER,
            record=True,
            recording_status_callback=f"{NGROK_URL}/recording-status",
            recording_status_callback_method="POST",
        )
        print(f"Call initiated: {call.sid}")
        return {"call_sid": call.sid, "status": "success"}
    except Exception as e:
        print(f"Error initiating call: {e}")
        return {"error": str(e), "status": "failed"}


@app.api_route("/outgoing-call", methods=["GET", "POST"])
async def handle_outgoing_call(request: Request):
    response = VoiceResponse()
    connect = Connect()
    connect.stream(url=f"wss://{request.url.hostname}/media-stream")
    response.append(connect)
    return HTMLResponse(content=str(response), media_type="application/xml")


@app.api_route("/incoming-call", methods=["GET", "POST"])
async def handle_incoming_call(request: Request):
    response = VoiceResponse()
    connect = Connect()
    connect.stream(url=f"wss://{request.url.hostname}/media-stream")
    response.append(connect)
    return HTMLResponse(content=str(response), media_type="application/xml")


@app.api_route("/recording-status", methods=["POST"])
async def handle_recording_status(request: Request):
    form_data = await request.form()
    recording_status   = form_data.get("RecordingStatus")
    recording_sid      = form_data.get("RecordingSid")
    call_sid           = form_data.get("CallSid")
    recording_url      = form_data.get("RecordingUrl")
    recording_duration = form_data.get("RecordingDuration")
    print(f"Recording status update:")
    print(f"  Call SID: {call_sid} | Recording SID: {recording_sid} | Status: {recording_status}")
    if recording_status == "completed":
        print(f"  URL: {recording_url} | Duration: {recording_duration}s")
    return {"status": "received"}


# ---------------------------------------------------------------------------
# Media stream — dispatches to the correct provider
# ---------------------------------------------------------------------------

@app.websocket("/media-stream")
async def handle_media_stream(websocket: WebSocket):
    print(f"Client connected [{PROVIDER.upper()}]")
    await websocket.accept()
    if PROVIDER == "gemini":
        await _stream_gemini(websocket)
    else:
        await _stream_openai(websocket)


# ---------------------------------------------------------------------------
# OpenAI Realtime API handler
# ---------------------------------------------------------------------------

async def _stream_openai(websocket: WebSocket):
    async with websockets.connect(
        OPENAI_WS_URL,
        extra_headers={
            "Authorization": f"Bearer {OPENAI_API_KEY}",
            "OpenAI-Beta": "realtime=v1",
        },
    ) as openai_ws:
        stream_sid = None
        session_updated = False

        await _openai_send_session_update(openai_ws)

        async def receive_from_twilio():
            nonlocal stream_sid
            try:
                async for message in websocket.iter_text():
                    data = json.loads(message)
                    if data["event"] == "media" and not openai_ws.closed:
                        await openai_ws.send(json.dumps({
                            "type": "input_audio_buffer.append",
                            "audio": data["media"]["payload"],  # already base64 mulaw
                        }))
                    elif data["event"] == "start":
                        stream_sid = data["start"]["streamSid"]
                        print(f"Stream started: {stream_sid}")
            except WebSocketDisconnect:
                print("Twilio disconnected.")
                if not openai_ws.closed:
                    await openai_ws.close()

        async def receive_from_openai():
            nonlocal stream_sid, session_updated
            try:
                async for raw in openai_ws:
                    response = json.loads(raw)

                    if response["type"] in OPENAI_LOG_EVENTS:
                        print(f"OpenAI event: {response['type']}")

                    if response["type"] == "error":
                        print(f"OpenAI error: {response}")

                    # Trigger greeting once session is ready
                    if response["type"] == "session.updated" and not session_updated:
                        session_updated = True
                        print("Session ready — triggering greeting")
                        await openai_ws.send(json.dumps({
                            "type": "response.create",
                            "response": {"modalities": ["audio", "text"]},
                        }))

                    # Stream audio back to Twilio
                    if response["type"] == "response.audio.delta" and response.get("delta"):
                        try:
                            await websocket.send_json({
                                "event": "media",
                                "streamSid": stream_sid,
                                "media": {"payload": response["delta"]},  # already base64
                            })
                        except Exception as e:
                            print(f"Audio error: {e}")

                    # Barge-in
                    if response["type"] == "input_audio_buffer.speech_started":
                        print("Barge-in detected")
                        await websocket.send_json({"event": "clear", "streamSid": stream_sid})
                        await openai_ws.send(json.dumps({"type": "response.cancel"}))

            except Exception as e:
                print(f"Error in receive_from_openai: {e}")

        await asyncio.gather(receive_from_twilio(), receive_from_openai())


async def _openai_send_session_update(openai_ws):
    session_update = {
        "type": "session.update",
        "session": {
            "input_audio_format": "g711_ulaw",
            "output_audio_format": "g711_ulaw",
            "voice": OPENAI_VOICE,
            "instructions": SYSTEM_MESSAGE,
            "modalities": ["text", "audio"],
            "temperature": 0.7,
            "turn_detection": {
                "type": "server_vad",
                "threshold": 0.5,
                "prefix_padding_ms": 300,
                "silence_duration_ms": 500,
            },
        },
    }
    print("Sending OpenAI session update...")
    await openai_ws.send(json.dumps(session_update))


# ---------------------------------------------------------------------------
# Gemini Live API handler
# ---------------------------------------------------------------------------

async def _stream_gemini(websocket: WebSocket):
    async with websockets.connect(GEMINI_WS_URL) as gemini_ws:
        stream_sid = None
        ratecv_state_in  = None
        ratecv_state_out = None

        await _gemini_send_setup(gemini_ws)

        async def receive_from_twilio():
            nonlocal stream_sid, ratecv_state_in
            try:
                async for message in websocket.iter_text():
                    data = json.loads(message)
                    if data["event"] == "media" and not gemini_ws.closed:
                        mulaw_bytes = base64.b64decode(data["media"]["payload"])
                        pcm16k, ratecv_state_in = mulaw_to_pcm16k(mulaw_bytes, ratecv_state_in)
                        await gemini_ws.send(json.dumps({
                            "realtimeInput": {
                                "audio": {
                                    "mimeType": "audio/pcm;rate=16000",
                                    "data": base64.b64encode(pcm16k).decode("utf-8"),
                                }
                            }
                        }))
                    elif data["event"] == "start":
                        stream_sid = data["start"]["streamSid"]
                        print(f"Stream started: {stream_sid}")
            except WebSocketDisconnect:
                print("Twilio disconnected.")
                if not gemini_ws.closed:
                    await gemini_ws.close()

        async def receive_from_gemini():
            nonlocal stream_sid, ratecv_state_out
            try:
                async for raw in gemini_ws:
                    response = json.loads(raw)

                    # Trigger greeting once setup is complete
                    if "setupComplete" in response:
                        print("Gemini setup complete — triggering greeting")
                        await gemini_ws.send(json.dumps({
                            "realtimeInput": {"text": "Greet the caller now."}
                        }))

                    if "serverContent" in response:
                        server_content = response["serverContent"]

                        # Barge-in
                        if server_content.get("interrupted"):
                            print("Barge-in detected")
                            if stream_sid:
                                await websocket.send_json({
                                    "event": "clear",
                                    "streamSid": stream_sid,
                                })

                        # Audio output
                        model_turn = server_content.get("modelTurn", {})
                        for part in model_turn.get("parts", []):
                            inline = part.get("inlineData", {})
                            if inline.get("data"):
                                pcm24k = base64.b64decode(inline["data"])
                                mulaw, ratecv_state_out = pcm24k_to_mulaw(pcm24k, ratecv_state_out)
                                if stream_sid:
                                    await websocket.send_json({
                                        "event": "media",
                                        "streamSid": stream_sid,
                                        "media": {
                                            "payload": base64.b64encode(mulaw).decode("utf-8")
                                        },
                                    })

                    if "error" in response:
                        print(f"Gemini error: {response['error']}")

            except Exception as e:
                print(f"Error in receive_from_gemini: {e}")

        await asyncio.gather(receive_from_twilio(), receive_from_gemini())


async def _gemini_send_setup(gemini_ws):
    setup_message = {
        "setup": {
            "model": GEMINI_MODEL,
            "generation_config": {
                "response_modalities": ["AUDIO"],
                "speech_config": {
                    "voice_config": {
                        "prebuilt_voice_config": {"voice_name": GEMINI_VOICE}
                    },
                },
            },
            "system_instruction": {
                "parts": [{"text": SYSTEM_MESSAGE}]
            },
            "realtime_input_config": {
                "automatic_activity_detection": {
                    "start_of_speech_sensitivity": "START_SENSITIVITY_HIGH",
                    "end_of_speech_sensitivity": "END_SENSITIVITY_LOW",
                    "prefix_padding_ms": 20,
                    "silence_duration_ms": 500,
                },
            },
        }
    }
    print("Sending Gemini session setup...")
    await gemini_ws.send(json.dumps(setup_message))


# ---------------------------------------------------------------------------
# Entry point — python main.py --openai | --gemini
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AI Voice Agent")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--openai", action="store_true", help="Use OpenAI Realtime API")
    group.add_argument("--gemini", action="store_true", help="Use Google Gemini Live API")
    args = parser.parse_args()

    PROVIDER = "gemini" if args.gemini else "openai"
    os.environ["AI_PROVIDER"] = PROVIDER

    # Validate only the key that's needed
    if PROVIDER == "openai" and not OPENAI_API_KEY:
        print("ERROR: OPENAI_API_KEY is missing from .env")
        sys.exit(1)
    if PROVIDER == "gemini" and not GOOGLE_API_KEY:
        print("ERROR: GOOGLE_API_KEY is missing from .env")
        sys.exit(1)
    if not TWILIO_ACCOUNT_SID or not TWILIO_AUTH_TOKEN or not TWILIO_PHONE_NUMBER:
        print("ERROR: Twilio credentials are missing from .env")
        sys.exit(1)

    print(f"Starting AI Voice Agent with provider: {PROVIDER.upper()}")
    uvicorn.run("main:app", host="0.0.0.0", port=PORT, reload=False)
