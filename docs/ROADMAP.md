# Roadmap and future improvements

What was built, what was skipped on purpose and what would come next. Items are grouped by the reason they were not done.

## Skipped on purpose in this project

| Item | Why it was skipped |
|---|---|
| Sentiment per turn and tone adaptation | Optional bonus; the core and the required deliverables came first |
| A third language | Optional bonus; needs new keyword lists, voices and tests in a third script |
| Sales and Marketing scenarios | The owner chose Presale only. `SCENARIO` accepts only `presale` |
| Cloud deployment with monitoring | Hosting costs money, and the project is zero cost. A guide is in [DEPLOYMENT.md](DEPLOYMENT.md) |
| Scope layer 3 (check the reply before speech) | Adds delay and cannot take back spoken words; the red-team found no leaks |

## Near term (small, low risk)

- **Run the open live tests:** the Gemini fallback under a real Groq 429, and three simultaneous sessions ([CONCURRENCY_TEST.md](CONCURRENCY_TEST.md)).
- **Explicit end-call intent:** hang up politely when the caller says goodbye or "close the session", instead of waiting for the silence timeout.
- **Hindi meeting and escalation recordings:** add real Hindi calls for these to the transcripts.
- **Larger evaluation set:** more speakers, accents, phone-quality audio and noise, and a streaming evaluation (the current one uses the prerecorded endpoint).
- **Persist caller-turn timings:** `metrics.jsonl` does not keep every caller turn's speaking times, so the all-turn end-to-end p95 cannot be recomputed from the raw files (only the per-call summary in `analytics.json` exists). Writing them would allow a true p95.
- **Log retention:** delete or anonymise `logs/calls/` after a set time; names and free text are kept today.
- **Spoken numbers:** mask phone numbers that STT writes as words in more cases.

## Medium term

- **Second TTS:** a backup voice for when the Sarvam credit or service fails, so the caller never hears silence.
- **Dashboard over `analytics.json`:** outcomes, topics, language mix and latency across many calls.
- **Real telephony:** a SIP trunk so callers can phone a number instead of using the browser.
- **Calendar integration:** book the meeting into a real calendar and send the sales team an invite, instead of a JSONL file.
- **Knowledge base:** answer product questions from a documentation index, with the scope guard still in front.
- **Prompt and keyword tuning from real calls:** use the stored transcripts and the red-team harness to find gaps.

## Long term

- **Production hosting:** health checks, alerts, autoscaling, secrets rotation and an uptime target (99% was not testable here).
- **Load testing:** the 30-minute call and concurrency targets on paid capacity.
- **More scenarios:** Sales and Marketing configs with their own scope lists, reusing the same guard and pipeline.
- **A tested human handoff:** transfer to a live agent. It was out of scope for this project.

## How to extend today

| To add | Change |
|---|---|
| A new refusal topic | A category in `config/scope_keywords.yaml`, a reply in `config/escalation.yaml`, a topic mapping in `config/topics.yaml`, and tests |
| A lead field | One line under `lead.fields` in `config/post_call.yaml` |
| A new fixed phrase or language-switch phrase | The matching YAML file in `config/` |
| Another LLM | A branch in `_make_llm` in `src/main.py` and an entry in `config/settings.py` |
