# Error-scenario handling

What the bot does when something goes wrong, where the behaviour is configured and how it was checked. Phrases and limits are in `config/robustness.yaml`. The agent process must not crash, and the caller should hear something polite instead of silence wherever the TTS is still working.

| Scenario | What happens | Configured in | How it was checked |
|---|---|---|---|
| **No speech** | After 12 s of silence the bot asks "Are you still there?", up to 2 times, then says goodbye and ends the session | `no_speech_timeout_s`, `max_no_speech_reprompts`, `phrases.no_speech` | Unit tests; live: [transcript 5](transcripts/05_escalation_and_no_speech.md) |
| **Unclear audio** | A turn of at most 4 words with STT confidence under 0.35 gets "Sorry, I didn't catch that" and no LLM call. The language is not updated on such a turn, so noise cannot cause a switch | `min_transcript_confidence`, `unclear_max_words`, `phrases.unclear_audio` | Unit tests. Not triggered in the saved live calls |
| **STT error or empty transcript** | A recoverable provider error is retried by LiveKit. An unrecoverable one gets a spoken apology and a `provider_error` event. An empty transcript is ignored | `phrases.provider_error` | The error handler in `src/main.py` is **not** unit tested (it needs a live LiveKit session). Only the unclear-audio and empty-turn parts are |
| **LLM failure or timeout** | LiveKit's `FallbackAdapter` tries the other LLM. If everything fails, the caller hears the provider-error phrase (at most once per 8 s) | `LLM_FALLBACK`, `LLM_FALLBACK_MODEL` in `.env` | Unit tests of the adapter (`tests/test_llm_fallback.py`, `tests/test_main_wiring.py`). The spoken phrase itself is not unit tested |
| **Groq 429 (rate limit)** | The free Groq tier allows about 8000 tokens per minute. A 429 makes the adapter switch to Gemini (`gemini-3.5-flash-lite`), so the call continues | same | Unit tests with fake LLMs (rate limit, connection error, healthy primary, all failing). **The live fallback test is still open.** The red-team script waits out 429s when it runs |
| **TTS failure** | Logged loudly with a `tts_failure` event. No spoken fallback is tried, because it would use the same failing TTS. The caller hears nothing. The most likely cause on the free tier is the Sarvam credit running out (HTTP 402 or 429) | `src/main.py` error handler | **Not unit tested** (needs a live session). **Known limitation:** no second TTS
| **Background noise** | Krisp noise cancellation on the room audio in `dev` mode. In console mode the local microphone is used, so it does not apply. The unclear-audio check catches what remains | `noise_cancellation` (`nc`, `bvc` or `off`) | No measurement. Applies only in `dev` mode |
| **Echo (console mode)** | The microphone picks up the speaker, which can cut replies short or create stray caller turns. Use headphones, or use `dev` mode | none | Seen in [transcripts 6 and 7](transcripts/README.md) |
| **Meeting save failure** | A disk error is logged, a `meeting_failed` event is written and the bot speaks a fixed "could not save" phrase | `phrases.save_failed` in `config/meetings.yaml` | Unit tests |
| **Meeting saved too early** | The tool refuses unless the caller's latest turn is a yes and logs `meeting_unconfirmed` | `confirmation` words in `config/meetings.yaml` | Live: [transcript 7](transcripts/07_meeting_booking_confirmation_check.md) |
| **Logging failure** | A failed log write never breaks a turn. If the log folder cannot be created, the analytics are written to the process log as a last resort | `src/call_log.py` | Unit tests |
| **Post-call extraction failure** | The lead and summary sections get a status (`skipped`, `timeout` or `failed`) and the rest of the analytics are still written. With no caller speech, no LLM call is made. The 6 s limit leaves a margin before LiveKit ends the process at 10 s | `config/post_call.yaml` | Unit tests |
| **Bad config at start** | A missing prompt field, key or YAML entry raises a clear error at startup, not in the middle of a call | `config/settings.py`, the loaders | Unit tests; `python scripts/check_env.py` |
| **Abusive caller** | A calm redirect first, then an offer to end the call. The bot never argues and never hangs up by itself | `config/escalation.yaml` | Unit tests |

## What is not handled

- A Sarvam outage or an empty Sarvam balance leaves the caller in silence. There is no free second TTS worth the effort.
- A caller who says "close the session" gets a polite goodbye, but the call stays open until the no-speech timeout. An explicit end-call intent is a possible future addition.
- Names and other free text a caller says are kept in `logs/calls/`, which is git-ignored and has no automatic deletion.
