# AI Calling Agent

A real-time voice AI system that bridges Twilio Voice with your choice of **OpenAI Realtime API** or **Google Gemini Live API**. Switch providers with a single CLI flag — no code changes needed.

## Branches

- **[main](https://github.com/intellwe/ai-calling-agent/tree/main)** - Dual-provider: OpenAI Realtime API + Google Gemini Live API
- **[llama3](https://github.com/intellwe/ai-calling-agent/tree/llama3)** - Llama3 via Together AI (traditional, cost-effective)

## Features

- **Dual AI Provider Support** - Switch between OpenAI and Gemini with `--openai` / `--gemini`
- **Real-time Voice Processing** - Instant speech recognition and response
- **Smart Interruption Handling** - Natural barge-in detection and conversation flow
- **Flexible Configuration** - Models, voices, and prompts all configurable via `.env`
- **Call Recording** - Automatic recording with status callbacks
- **Inbound & Outbound Calls** - Full support for both call directions
- **WebSocket Communication** - Low-latency audio streaming
- **Production Ready** - Built with FastAPI for scalability

## Quick Start

### Prerequisites

- Python 3.8+ (Python 3.13 recommended for Gemini)
- OpenAI API key — for OpenAI provider ([platform.openai.com](https://platform.openai.com))
- Google API key — for Gemini provider ([aistudio.google.com/apikey](https://aistudio.google.com/apikey))
- Twilio account (SID, Auth Token, Phone Number)
- ngrok or similar tunneling tool

### Installation

1. **Clone the repository**

```bash
git clone https://github.com/intellwe/ai-calling-agent.git
cd ai-calling-agent
```

2. **Install dependencies**

```bash
pip install -r requirements.txt
```

3. **Configure environment**

```bash
cp .env.example .env
# Edit .env with your credentials
```

4. **Start the server**

```bash
# Using OpenAI Realtime API
python main.py --openai

# Using Google Gemini Live API
python main.py --gemini

# Or with uvicorn directly (set AI_PROVIDER in .env)
uvicorn main:app --port 8000
```

5. **Expose with ngrok**

```bash
ngrok http 8000
```

## Configuration

Create a `.env` file with the following variables:

```env
# AI Provider — used when running via uvicorn directly
# (ignored when using: python main.py --openai / --gemini)
AI_PROVIDER=openai

# OpenAI Configuration
OPENAI_API_KEY=your_openai_api_key
OPENAI_MODEL=gpt-4o-realtime-preview
OPENAI_VOICE=shimmer

# Google Gemini Configuration
GOOGLE_API_KEY=your_google_api_key
GEMINI_MODEL=models/gemini-3.1-flash-live-preview
GEMINI_VOICE=Aoede

# Twilio Configuration
TWILIO_ACCOUNT_SID=your_twilio_account_sid
TWILIO_AUTH_TOKEN=your_twilio_auth_token
TWILIO_PHONE_NUMBER=your_twilio_phone_number

# Server Configuration
NGROK_URL=https://your-ngrok-url.ngrok.io
PORT=8000
```

### Voice Options

**OpenAI voices:** `alloy`, `ash`, `ballad`, `coral`, `echo`, `sage`, `shimmer`, `verse`, `marin`, `cedar`

**Gemini voices (30 available):** `Aoede`, `Kore`, `Puck`, `Charon`, `Fenrir`, `Leda`, `Sulafat`, `Zephyr` and [more](https://ai.google.dev/gemini-api/docs/speech-generation)

### Model Options

**OpenAI:** `gpt-realtime-2025-08-28`, `gpt-4o-realtime-preview` (and more on [platform.openai.com](https://platform.openai.com/docs))

**Gemini:** `models/gemini-3.1-flash-live-preview`, `models/gemini-2.5-flash-native-audio-preview-12-2025` (also more to find online)

## API Endpoints

| Method    | Endpoint            | Description                    |
|-----------|---------------------|--------------------------------|
| GET       | `/`                 | Health check + active provider |
| POST      | `/make-call`        | Initiate outbound call         |
| GET/POST  | `/outgoing-call`    | Twilio outbound webhook        |
| GET/POST  | `/incoming-call`    | Twilio inbound webhook         |
| POST      | `/recording-status` | Recording status callback      |
| WebSocket | `/media-stream`     | Real-time audio streaming      |

### Making a Call

```bash
curl -X POST "http://localhost:8000/make-call" \
  -H "Content-Type: application/json" \
  -d '{"to_phone_number": "+1234567890"}'
```

### Handling Inbound Calls

Point your Twilio phone number's voice webhook to:
```
https://your-ngrok-url.ngrok.io/incoming-call
```

## Architecture

```
┌─────────────┐    WebSocket    ┌─────────────┐    WebSocket    ┌──────────────────┐
│   Twilio    │ ◄─────────────► │   FastAPI   │ ◄─────────────► │  OpenAI Realtime │
│   Voice     │                 │   Server    │                 │       OR         │
└─────────────┘                 └─────────────┘                 │  Gemini Live API │
                                                                └──────────────────┘
```

### Audio Format Handling

| Provider | Twilio → AI          | AI → Twilio          |
|----------|----------------------|----------------------|
| OpenAI   | mulaw 8kHz (native)  | mulaw 8kHz (native)  |
| Gemini   | mulaw → PCM 16kHz   | PCM 24kHz → mulaw   |

Gemini does not natively support G.711 μ-law, so the server automatically transcodes audio in both directions using `audioop`.

## Customizing AI Behavior

Edit `prompts/system_prompt.txt` to modify the AI's personality, instructions, and responses. The file is loaded at startup and sent as the system instruction to whichever provider is active.

## Development

### Setup Development Environment

```bash
pip install -r requirements-dev.txt
pre-commit install  # optional
```

### Code Quality Tools

- **Format code**: `black .`
- **Sort imports**: `isort .`
- **Lint code**: `flake8`
- **Type checking**: `mypy main.py`
- **Security scan**: `bandit -r .`
- **Run tests**: `pytest`

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Author

- [@FardinHash](https://github.com/FardinHash) -> [LinkedIn](https://linkedin.com/in/fardinkai)
- [@RianaAzad](https://github.com/RianaAzad) -> [LinkedIn](https://linkedin.com/in/riana-azad)
- [@Siyarbekir47](https://github.com/Siyarbekir47) -> [LinkedIn](https://www.linkedin.com/in/ramazan-duran/) — Gemini Live API integration

## ⚠️ Disclaimer

This project is not officially affiliated with OpenAI, Google, or Twilio. Use responsibly and in accordance with their terms of service.

---

⭐ If you find this project helpful, please give it a star!
