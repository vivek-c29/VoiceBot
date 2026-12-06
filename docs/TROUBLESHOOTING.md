# Troubleshooting

Problems that actually happened during development, and how to tell them apart. First run `python scripts/check_env.py` (offline) to rule out a missing key or a broken install.

## Install and start

| Symptom | Cause | Fix |
|---|---|---|
| `did not meet the Enterprise signing level requirements` for `livekit_local_inference` or `livekit_blingfire` (`_native.pyd`) | Windows Smart App Control blocks LiveKit's native files | Turn Smart App Control off (Windows Security, App and browser control). It cannot be turned back on without reinstalling Windows on most builds. WSL2 is the alternative |
| Packages fail to install or import | Wrong Python version | Use Python 3.12 (`py -3.12 -m venv .venv`). 3.14 is too new for the pinned LiveKit packages |
| `Missing required settings: ...` | A key is empty in `.env` | Fill the named keys. Only names are printed, never values |
| `ws_url is required, or set LIVEKIT_URL environment variable` when running `dev` | Older versions of `src/main.py` did not load `.env` before LiveKit read the URL. Fixed (`load_environment` in `src/main.py`) | Update the code. Also check `LIVEKIT_URL`, `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET` are filled in `.env` |
| `dev mode is deprecated` warning | LiveKit prefers its own CLI (`lk agent dev`). The Python `dev` command still works | Ignore the warning |
| `SCENARIO must be one of ...` | Only the Presale scenario exists | Set `SCENARIO=presale` |
| A placeholder error from the prompt loader | The prompt uses a `$field` that the scenario does not define | Add the field to `config/scenarios/presale.yaml` or fix the prompt |
| A YAML word list behaves oddly (a "yes" never matches) | Unquoted `yes`, `no`, `on`, `off` become booleans | Quote them. A unit test checks the language and meeting lists |

## During a call

| Symptom | Cause | Fix |
|---|---|---|
| The bot hears itself, replies get cut short, stray "Sure." turns appear | Console mode: the microphone picks up the speaker | Use headphones, or use `dev` mode with the Playground |
| The caller hears nothing from the bot | TTS failing, most likely the Sarvam credit is used up (HTTP 402) or rate-limited (429). The log shows `TTS provider failing` and a `tts_failure` event | Check the Sarvam dashboard. There is no second TTS: wait or get more credit |
| Replies are slow or the log shows HTTP 429 from Groq | The Groq free tier allows about 8000 tokens per minute. The prompt is about 1100 tokens, so a few calls a minute fill it | Wait a minute. With a Gemini key set, the fallback takes over. Keep the prompt short. Several simultaneous sessions use the limit faster |
| Gemini returns 503 or times out | The plugin's default model was overloaded | Pin `LLM_MODEL=gemini-3.5-flash-lite` (the fallback default already is) |
| A Hindi sentence is split into two turns | The caller paused briefly, and Deepgram finalises quickly | Raise `turn.min_endpointing_delay_hi` in `config/scenarios/presale.yaml` (it is 0.9 s) |
| An English question is cut off ("What can you") | The turn ended on a short pause | Raise `turn.min_endpointing_delay` (0.5 s). It adds that wait to every reply |
| The first Hindi turn after an English start is slow | A language switch makes LiveKit call the LLM again | Expected. One extra LLM call per switch |
| "Price" is misheard ("Guys") and the guard does not fire | STT error inside a Hinglish sentence | The prompt rule is the backup layer. Add the misheard word to `config/scope_keywords.yaml` if it recurs |
| A harmless question gets the fixed refusal ("what does it cost me to miss calls") | The guard is strict on purpose: "cost", "quote" and similar words always block | Reword, or adjust `config/scope_keywords.yaml` knowing scope compliance is pass or fail |
| The meeting is not saved | The caller's latest turn was not a yes, or a field was invalid. The log shows `meeting not saved` or a `meeting_unconfirmed` event | The bot should read the details back and wait for a yes. Check `config/meetings.yaml` words |
| The call stays open after "close the session" | An explicit end-call intent is not built | The silence timeout ends it, or press Ctrl+C |
| After Ctrl+C in console mode: `KeyboardInterrupt` and `Event loop is closed` | Harmless shutdown noise from the key listener and sounddevice | Ignore it. Console mode is deprecated upstream; `dev` mode is the long-term path |
| `analytics.json` missing for a call | The process was killed before shutdown finished (LiveKit gives the job 10 s) | End calls normally. The end-of-call LLM step is limited to 6 s for this reason |

## Provider checks that cost nothing

- `python scripts/check_keys.py` calls read-only "list models" endpoints (no tokens, minutes or characters) for Deepgram, Groq and Google. Sarvam and LiveKit have no free check: a real voice test is the only way to verify them.
- `python scripts/test_llm.py` sends one tiny prompt (about 20 tokens) to tell a provider problem from a LiveKit problem.

## Read the logs

Look in `logs/calls/<call_id>/`: `events.jsonl` shows `provider_error`, `tts_failure`, `scope_hit`, `language_switch` and `meeting_unconfirmed` events with timestamps; `metrics.jsonl` shows per-turn timings; `analytics.json` summarises the call. The console prints a line for each scope hit, language switch and provider error.
