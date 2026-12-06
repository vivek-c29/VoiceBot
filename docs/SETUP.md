# Setup guide

How to install and run the bot on your own machine. Everything uses free tiers. This guide was tested on Windows 11 with Python 3.12.

## 1. Prerequisites

- **Python 3.12.** The pinned LiveKit packages were verified on 3.12. Python 3.14 is too new for them.
- A microphone and **headphones** (console mode picks up the speaker through the microphone).
- Free accounts and keys:

| Service | Used for | Where |
|---|---|---|
| LiveKit Cloud (Build plan) | Rooms, the Agents Playground | cloud.livekit.io |
| Deepgram | Speech-to-text (free credit, no card) | deepgram.com |
| Sarvam | Text-to-speech, Indian accent (about 100 rupees of free credit) | sarvam.ai |
| Groq | Primary LLM (free tier) | console.groq.com |
| Google AI Studio | Fallback LLM, Gemini (free tier) | aistudio.google.com |

Do not add a billing card to any of them. If a free limit blocks you, stop and wait or use the fallback.

## 2. Install

```powershell
git clone https://github.com/vivek-c29/VoiceBot.git
cd VoiceBot
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

On Linux or macOS use `python3.12 -m venv .venv`, `source .venv/bin/activate` and the same `pip` command.

## 3. Configure

```powershell
copy .env.example .env
```

Open `.env` and fill in the keys. For this project's tested setup:

```
SCENARIO=presale
LLM_PROVIDER=groq
GROQ_API_KEY=...
GOOGLE_API_KEY=...        # the fallback LLM
LIVEKIT_URL=wss://<your-project>.livekit.cloud
LIVEKIT_API_KEY=...
LIVEKIT_API_SECRET=...
DEEPGRAM_API_KEY=...
SARVAM_API_KEY=...
```

The full list is in [CONFIGURATION.md](CONFIGURATION.md). Never commit `.env`.

## 4. Check the environment (offline, no credits)

```powershell
python scripts/check_env.py
python -m pytest -q
```

`check_env.py` checks the Python version, the imports and which keys are missing (names only). `pytest` runs the offline test suite (no provider calls).

## 5. Run

These commands use free-tier credits.

**Console mode** (mic and speaker in the terminal; use headphones):

```powershell
python src/main.py console
```

**Playground mode** (recommended; also how an evaluator joins):

```powershell
python src/main.py dev
```

Then open the [Agents Playground](https://agents-playground.livekit.io), sign in to LiveKit Cloud, pick your project and connect. The agent joins the room and greets you. See [DEMO_ACCESS.md](DEMO_ACCESS.md).

Stop with Ctrl+C. The call files are written to `logs/calls/<call_id>/` (see the README).

## 6. First checks

1. The bot greets you in English.
2. Ask "What can you help me with?" and expect a short answer and a question.
3. Ask "How much does it cost?" and expect an apology, no price and an offer of a meeting.
4. Say "हिंदी में बात कीजिए" and expect a reply in Devanagari.
5. Stop the call and open `logs/calls/<call_id>/analytics.json`.

## 7. Windows notes

LiveKit's native files can be blocked by Windows Smart App Control. See [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
