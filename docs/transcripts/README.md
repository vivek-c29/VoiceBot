# Test transcripts

Seven transcripts taken from real console calls that the owner ran with the live providers (Deepgram, Groq, Sarvam). They were copied from `logs/calls/` (git-ignored) with caller names shown as `[name]` and phone numbers masked. Nothing else was edited, so the odd fragments are real (see each file's notes).

| # | File | Shows |
|---|---|---|
| 1 | [01_english_discovery.md](01_english_discovery.md) | English call, needs discovery |
| 2 | [02_hindi_first_turn.md](02_hindi_first_turn.md) | Hindi first turn, switch to Hindi, offer of English or Hindi |
| 3 | [03_language_switch.md](03_language_switch.md) | Mid-call switches English to Hindi to English |
| 4 | [04_hindi_pricing_refusal.md](04_hindi_pricing_refusal.md) | Pricing refusal in Hindi by the scope guard |
| 5 | [05_escalation_and_no_speech.md](05_escalation_and_no_speech.md) | Escalation to a human, then silence, reprompts and goodbye |
| 6 | [06_meeting_booking_with_correction.md](06_meeting_booking_with_correction.md) | Meeting booking, a correction, and the early-save bug found in this call |
| 7 | [07_meeting_booking_confirmation_check.md](07_meeting_booking_confirmation_check.md) | Meeting booking with the confirmation check, lead details and summary |

Transcripts 1, 3, 4 and 5 are different parts of the same call (`20261206-200054_console`). Transcripts 2, 6 and 7 are three more separate calls. Four real calls are all that exist in the logs.

## Limits of this evidence

- All calls were console runs, so the microphone also hears the speaker. That causes some cut-off and echo fragments.
- No Hindi call with a meeting booking, and no Hindi escalation, was recorded. The Hindi fixed replies for those are in `config/escalation.yaml` and `config/meetings.yaml` and are covered by unit tests.
- The scope red-team (37 cases, English, Hinglish and Devanagari) is a text test; its full reply list is in `tests/redteam/results/`.
