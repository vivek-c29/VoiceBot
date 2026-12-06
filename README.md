# Presale Voicebot (English + Hindi)

A real-time phone-style voice assistant built on [LiveKit Agents](https://docs.livekit.io/agents/) (Python). It plays **Aisha**, a presale assistant for a fictional company, **VoxaFlow**, which sells an AI call-automation platform. Aisha talks with prospective customers in **English and Hindi**, learns about their business, explains general capabilities and books a follow-up meeting with the sales team.

It stays strictly inside the presale scope. It never quotes prices or discounts, closes a sale, compares competitors, promises timelines or negotiates contracts. When a caller asks, it apologises and offers the sales team.

Everything runs on free tiers and free credits. No paid plan or billing card is needed.

## What it does

- **Bilingual:** detects English or Hindi (including Hinglish), switches mid-call on request or when the caller clearly changes language, and keeps the conversation context across the switch.
- **Indian accent:** Sarvam Bulbul text-to-speech with one female voice for both languages. Hindi is always written in Devanagari and English in Latin script.
- **Strict scope:** a keyword guard runs on the caller's words before the LLM. A banned topic gets a fixed polite reply and the LLM is skipped. Strict prompt rules are the second layer.
- **Escalation:** legal, privacy, complaint, human-request and abusive turns get a fixed reply that offers the sales team.
- **Meeting booking:** collects name, day and time and an optional phone number, reads them back and saves only after a spoken yes.
- **Robustness:** noise cancellation, no-speech and unclear-audio reprompts, a Groq to Gemini LLM fallback and a spoken apology on provider errors.
- **Logging and analytics:** a timestamped transcript, per-turn latency metrics and events for every call, plus an end-of-call summary, lead details and outcome.

## How it works (short)

```
caller audio -> noise cancellation -> Silero VAD -> Deepgram STT (nova-3, multi)
             -> scope guard (before the LLM) -> LLM (Groq, Gemini fallback)
             -> Sarvam Bulbul TTS -> caller audio
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the diagrams and design decisions.

## Requirements

- Python 3.12 (the pinned LiveKit packages were verified on 3.12; 3.14 is too new for them)
- Free accounts and API keys for: [LiveKit Cloud](https://cloud.livekit.io) (Build plan), [Deepgram](https://deepgram.com), [Sarvam](https://www.sarvam.ai), [Groq](https://console.groq.com) and [Google AI Studio](https://aistudio.google.com) (Gemini, used as the fallback)
- A microphone and speakers or headphones for voice tests

## Setup

**Windows (PowerShell)**

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env      # then fill in the keys
python scripts/check_env.py
```

**Linux or macOS**

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then fill in the keys
python scripts/check_env.py
```

`check_env.py` is offline. It checks the Python version, the imports and which settings are missing (names only, never values). It uses no credits.

More detail: [docs/SETUP.md](docs/SETUP.md).

## Usage

These commands make real calls to the providers and use free-tier credits.

| Command | What it does |
|---|---|
| `python src/main.py console` | Talk to the bot through the local microphone and speaker. Use **headphones**: the microphone picks up the speaker. Noise cancellation does not apply here. |
| `python src/main.py dev` | Connect to LiveKit Cloud and wait for a room. Open the [Agents Playground](https://agents-playground.livekit.io), choose your project and talk in the browser. This is the recommended way to demo. |
| `python src/main.py start` | The production worker mode. It is the Docker default. |

Every call writes its files to `logs/calls/<call_id>/`:

| File | Content |
|---|---|
| `transcript.jsonl` | Each turn with timestamp, role, text, language, topic and scope action (phone numbers masked) |
| `metrics.jsonl` | Per-turn STT, LLM, TTS and end-to-end timings |
| `events.jsonl` | Language switches, scope hits, escalations, reprompts, errors, meeting events |
| `analytics.json` | Duration, turns, language switches, topic counts, latency, lead details, summary and outcome |

Booked meetings go to `logs/meetings.jsonl`. The `logs/` folder is git-ignored.

## Tests

```powershell
pytest -q
```

The suite is fully offline (mocks and fakes, no credits). It covers the scope guard, language switching, config loading, topics, the meeting tool, robustness, post-call analytics and the STT scorer. Other offline commands:

```powershell
python scripts/redteam.py --guard-only   # the scope guard on 37 tricky messages
```

Scripts that use credits (the owner runs these): `scripts/run_eval.py` (STT accuracy on the recorded clips), `scripts/redteam.py` without `--guard-only` (about 10 short Groq calls), `scripts/compare_llms.py` and `scripts/test_llm.py`.

## Configuration

Secrets come from `.env` only (see `.env.example`). Everything else lives in `config/`:

| File | Purpose |
|---|---|
| `scenarios/presale.yaml` | Company, persona, greeting, facts, voice and STT settings |
| `prompts/presale_system_prompt.txt` | The system prompt |
| `scope_keywords.yaml` | Blocked, steered and ambiguous words (English, Hinglish, Devanagari) |
| `escalation.yaml` | Escalation triggers and the fixed replies |
| `language.yaml` | Language-switch rules and TTS text replacements |
| `robustness.yaml` | Noise cancellation, reprompts and the error phrases |
| `meetings.yaml` | Meeting phrases and the yes/no word lists |
| `topics.yaml` | The topic categories used in the analytics |
| `post_call.yaml`, `prompts/post_call_prompt.txt` | The end-of-call summary and lead extraction |

Every file and every `.env` key is explained in [docs/CONFIGURATION.md](docs/CONFIGURATION.md).

## Docker

```powershell
docker build -t presale-voicebot .
docker run --rm --env-file .env -v ${PWD}/logs:/app/logs presale-voicebot
```

The image runs as a non-root user and contains no secrets. `.env` is passed at run time. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Repository layout

```
src/        main.py (entry point), presale_agent.py (agent and hooks), scope_guard.py,
            language.py, topics.py, meetings.py, robustness.py, call_log.py,
            post_call.py, scenario.py, stt_eval.py
config/     settings.py (env loader), scenarios/, prompts/, and the YAML files above
tests/      offline unit tests, eval/ (STT clips, labels, results), redteam/ (results)
scripts/    check_env.py, run_eval.py, redteam.py, make_metrics.py, concurrency_report.py,
            record_eval.py, compare_llms.py, ...
docs/       the documents listed below
logs/       call output (git-ignored)
```

STT, TTS and the LLM are LiveKit plugins configured in `src/main.py`, so there are no separate stt, tts or llm modules. The reasoning is in the architecture document.

## Results

| Measure | Result | Source |
|---|---|---|
| STT accuracy (self-recorded clips) | English 97.1%, Hindi 96.9%, Hinglish 94.6% | `tests/eval/results/deepgram_20261206-165135.md` |
| Language detection | 100% (20 of 20 clips) | same report |
| Scope red-team | 37 cases, 0 guard surprises, 0 possible LLM leaks | `tests/redteam/results/redteam_20261207-005133.md` |

Latency (p50 and p95 per stage), the full tables and the honest notes are in [docs/METRICS.md](docs/METRICS.md).

## Known limitations

- **Only the Presale scenario exists.** `SCENARIO` accepts only `presale`; Sales and Marketing scenarios were not built.
- **Free-tier limits.** Groq allows about 8000 tokens per minute, which is tight with this prompt. The Gemini fallback protects calls, but its live test is still open. Sarvam credit is about 100 rupees, so TTS tests are limited. If it runs out, the caller hears nothing.
- **Not tested:** 30-minute calls, 99% uptime and memory stability could not be tested on free credits. Concurrency was tested lightly: 3 Playground sessions overlapped for about 30 seconds with no errors (memory not measured; see `docs/METRICS.md` and `docs/CONCURRENCY_TEST.md`).
- **Small, self-recorded eval set.** 20 clips from one speaker. Deepgram's prerecorded endpoint was used, and live streaming may be slightly less accurate.
- **Console mode echo.** The microphone picks up the speaker. Use headphones, or use `dev` mode with the Playground.
- **Personal data in logs.** Names and other free text a caller says are kept in `logs/calls/`. Phone numbers are masked there. There is no automatic deletion.
- **Meeting saves.** The tool saves only after a spoken yes. A live test once showed the model saving before the yes, and a code check now prevents that.
- **Scope guard is strict on purpose.** Words such as "cost" and "quote" always get the fixed reply, even in an innocent sentence, because scope compliance is pass/fail.
- **Windows:** LiveKit's native files can be blocked by Windows Smart App Control. See `docs/TROUBLESHOOTING.md`.
- **No cloud deployment.** It costs money, so only a guide is provided.

## Documentation

| Document | Content |
|---|---|
| [docs/SETUP.md](docs/SETUP.md) | Install, configure, first run |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Mermaid diagrams, pipeline, design decisions, file mapping |
| [docs/CONFIGURATION.md](docs/CONFIGURATION.md) | Every `.env` key and every file in `config/` |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Local, Docker and a cloud guide (not deployed) |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Problems seen and their fixes |
| [docs/METRICS.md](docs/METRICS.md) | Latency, STT accuracy, scope results, honest notes |
| [docs/transcripts/](docs/transcripts/README.md) | Seven transcripts from real calls |
| [docs/CONVERSATION_FLOWS.md](docs/CONVERSATION_FLOWS.md) | Conversation flow examples |
| [docs/LANGUAGE_SWITCH_TESTS.md](docs/LANGUAGE_SWITCH_TESTS.md) | Language-switch test cases |
| [docs/ERROR_SCENARIOS.md](docs/ERROR_SCENARIOS.md) | Error handling |
| [docs/DEMO_ACCESS.md](docs/DEMO_ACCESS.md) | How to join a live demo |
| [docs/CONCURRENCY_TEST.md](docs/CONCURRENCY_TEST.md) | Owner procedure for the 3-session test |
| [docs/ROADMAP.md](docs/ROADMAP.md) | What was skipped and what comes next |
| [docs/PROJECT_SPEC.md](docs/PROJECT_SPEC.md), [docs/PLAN.md](docs/PLAN.md) | Requirements; build order, decisions and learnings |
