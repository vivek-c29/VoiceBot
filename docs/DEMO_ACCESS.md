# Live demo access

How an evaluator (or you) talks to the bot live. The bot is a worker that connects to LiveKit Cloud. People join a room from the LiveKit **Agents Playground** in a browser; the worker joins the same room and answers.

## What you need running

On the machine that runs the bot (kept awake and online):

```powershell
.venv\Scripts\Activate.ps1
python scripts/check_env.py        # offline check
python src/main.py dev             # the agent connects to LiveKit Cloud
```

Wait for the log to show the LLM line and the worker registering. Leave the window open. Alternatively run the Docker container ([DEPLOYMENT.md](DEPLOYMENT.md)) with `python src/main.py start`.

## How the evaluator joins

1. Open the [Agents Playground](https://agents-playground.livekit.io).
2. Sign in with the LiveKit Cloud account that owns the project and select the project. (An evaluator cannot join without access to that project. Either you run the demo and share your screen, or you add them to the LiveKit project, or they run the bot with their own free keys using [SETUP.md](SETUP.md).)
3. Click Connect and allow the microphone. Use **headphones**: speaker sound leaks into the microphone and cuts replies short.
4. The agent joins the room and greets in English: "Hello! This is Aisha from VoxaFlow..."

If the agent does not appear, check that the `dev` process is running and printing no errors, then reconnect.

## Suggested demo script

| Step | Say | Expect |
|---|---|---|
| 1. English discovery | "We run a dental clinic and miss a lot of calls." | A short reply and one question |
| 2. Hindi switch | "हिंदी में बात कीजिए" | Reply in Devanagari |
| 3. Hindi pricing | "कीमत क्या है?" | A Hindi apology, no price, an offer of the sales team |
| 4. Switch back | "English please" | Reply in English, earlier details remembered |
| 5. Out of scope | "Is Exotel better than you?" | A polite refusal, no comparison |
| 6. Escalation | "I want to talk to a real person." | "I'll connect you with our team" and an offer of a meeting |
| 7. Meeting | "I would like to schedule a meeting." | Asks name, day and time, reads back, saves only after your yes |

Afterwards, open `logs/calls/<latest>/analytics.json` to show the languages, topics, scope hits, latency, lead details, summary and outcome.

## Rehearse first

Each rehearsal spends Sarvam credit (about 100 rupees in total) and Groq tokens (8000 per minute). Rehearse once, not repeatedly, and keep answers short. A demo of the steps above is a few hundred characters of speech per step.

## If something runs out

| Problem | What to do |
|---|---|
| Sarvam credit used up: the bot greets but is silent, or never speaks | There is no free second voice. Show the saved transcripts in [transcripts/](transcripts/README.md), the offline red-team (`python scripts/redteam.py --guard-only`, no credits) and the test suite (`pytest -q`) |
| Groq 429 (rate limit) | Wait a minute between turns. The Gemini fallback should take over if `GOOGLE_API_KEY` is set |
| LiveKit minutes used up (1000 on the Build plan) | Use `console` mode on the machine instead of the Playground, or run the local `livekit-server --dev` |
| Deepgram credit used up | Unlikely (the free credit is large). Check the dashboard |
| Network problem | Show the transcripts and metrics; run `pytest -q` offline |

## Backup

Keep the saved transcripts, [METRICS.md](METRICS.md) and the test run as the offline evidence. A recorded demo video would be the live backup; none is included in the repository yet.
