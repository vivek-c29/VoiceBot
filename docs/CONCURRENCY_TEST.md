# Concurrency test procedure (owner runs this)

The assignment asks for 3 or more simultaneous calls. LiveKit's free Build plan allows 5 concurrent agent sessions. This procedure tests 3. It uses a little Sarvam credit (about 3 greetings plus a few replies) and Groq tokens, so run it once.

## What it checks

- Three sessions stay open at the same time without the agent crashing.
- Each session is greeted and answered correctly (no mixing of conversations).
- Latency does not climb badly with three sessions.
- No provider or TTS errors in the logs.
- Memory and CPU of the agent stay reasonable.

Not covered: 30-minute calls, 99% uptime and long-run memory growth. They need more credit than the free tiers give and are recorded as known limitations.

## Warning about Groq

Groq's free tier allows about 8000 tokens per minute, and each reply uses about 1100 tokens. Three sessions answering in the same minute can hit HTTP 429. If `GOOGLE_API_KEY` is set, the Gemini fallback should take over, so a `provider_error` event or a slower reply is possible and is itself a useful result. Note it; do not count it as a crash.

## Steps

1. **Prepare.** Use headphones. Close other heavy programs. Check `.env` has `GOOGLE_API_KEY` (the fallback).
2. **Start the agent:** `python src/main.py dev`. Wait until it has registered.
3. **Note the memory before.** Open Task Manager, find the `python` processes (the worker and its job processes) and write down the total memory in MB.
4. **Open three Playground sessions at the same time.** Use three browser windows or tabs of the [Agents Playground](https://agents-playground.livekit.io), each connecting to the same project. Each connection creates its own room, and the agent joins each. Mute the microphone in two of them and keep one speaking tab at a time, so the three do not hear each other.
5. **Check all three greet you** with "Hello! This is Aisha from VoxaFlow...". Write down if any did not.
6. **Talk to each session in turn,** keeping the other two open. In every session say a short English line, then ask the price, then a Hindi line:
   - "We run a dental clinic and miss a lot of calls."
   - "How much does it cost?"
   - "हिंदी में बात कीजिए" and then "आप क्या करते हैं?"
7. **Overlap once.** While one session is still speaking its reply, ask a question in another. Check the replies stay separate and each session stays in its own language.
8. **Keep all three open for about two minutes** before you end them, so that the three call windows really overlap.
9. **Note the memory after** (Task Manager, the same python processes) while the sessions are still open.
10. **End all three sessions** (disconnect in the Playground) and wait for the three `analytics.json` files to be written. Stop the agent with Ctrl+C.

## What to watch

| Where | Look for |
|---|---|
| The `dev` console | Errors, tracebacks, `provider error`, `TTS provider failing`, `HTTP 429` |
| The Playground | A session with no greeting, silence, or a reply that belongs to another session |
| Task Manager | Memory or CPU growing steadily or spiking |
| `logs/calls/` | Three new folders with `analytics.json` each |

## Record the result

Run the offline report. It reads the three newest call folders, checks that they really overlapped, counts provider and TTS errors and the slowest replies, and saves the result:

```powershell
python scripts/concurrency_report.py --last 3 --memory-before-mb <MB> --memory-after-mb <MB> --note "<one sentence of what you saw>"
```

If fewer than 3 sessions overlapped, it says so and does not save. Run the test again with the sessions kept open longer.

Then regenerate the metrics page and send the result back:

```powershell
python scripts/make_metrics.py
```

Tell Claude: did all three sessions greet, did any session crash or go silent, were there 429 or provider errors, and the memory numbers. The result is added to [METRICS.md](METRICS.md) and the plan is updated.

## How to read the result

- **Pass:** three sessions overlapped, each answered, the agent did not crash and the logs show no TTS failure.
- **Pass with a note:** the same, with Groq 429s that the Gemini fallback handled, or slower replies. Report the slowest end-to-end figure.
- **Fail:** the agent crashed, a session stayed silent, replies mixed between sessions or a TTS failure occurred. Send the console output.
