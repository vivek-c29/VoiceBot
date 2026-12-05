# Project Spec — Presale Voicebot (condensed from the assignment PDF)

This file is the working source of truth. The original PDF stays local and is not committed.

## 1. Goal
Build a professional, real-time voicebot on **LiveKit Agents** that holds natural, respectful **Presale** conversations in **English and Hindi**. It must speak with an Indian accent, switch language seamlessly, and stay strictly within scope.

**Scenario chosen:** Option A, the Presale Bot. It runs conversational discovery and lead qualification, then schedules a follow-up meeting. It does no pricing and no sales closure.

**Product the bot represents:** a *fictional* company selling an AI call-automation platform (appointment booking, rescheduling and cancellations; integrations such as Google Calendar). The name is fictional, set in config, and must not imitate any real company.

## 2. Mandatory features
1. **Bilingual:** English and Hindi. Detects the language automatically, with an option for the user to confirm it. Switches mid-call and keeps context across the switch.
2. **Indian accent:** Indian-English TTS with natural prosody and culturally appropriate phrasing.
3. **Professional tone:** never rude, sarcastic or dismissive. Handles difficult or off-topic queries gracefully, with apology and redirect phrases.
4. **Strict scope:** shares nothing outside the Presale scope. Has a predefined list of out-of-scope topics, a polite redirect, and an escalation path for complex or sensitive questions ("I'll connect you with our team"). The escalation triggers and replies are defined in `config/escalation.yaml` (see PLAN, decision 8).

## 3. Tier 1: must have (all required to pass)
| Component | Meaning for this project |
|---|---|
| LiveKit integration | Agents framework with a real-time voice pipeline and VAD |
| STT | English and Hindi (including Hinglish) recognition |
| LLM | Context-aware, multi-turn responses |
| TTS | Indian-accented voice, language-specific voices |
| Language switching | Detect and switch between English and Hindi |
| Scenario prompt | Detailed Presale system prompt (YAML or TXT) |
| Scope enforcement | A mechanism that prevents out-of-scope information |
| Error handling | STT errors, no speech, background noise, provider failures |
| Conversation logging | Full transcript with timestamps |
| Basic analytics | Call duration, language switches, topic categories |

**Tier 2 (bonus):** sentiment (+3), summarization (+3), third language (+5), tone adaptation (+2), tests (+3), video demo (+2), cloud deployment with monitoring (+4, skipped because it costs money).

## 4. Presale scope
**CAN:** ask qualifying questions (company size, industry, current solution, call volume); describe use cases and general capabilities; share educational resources and documentation links; schedule a meeting with the sales team; give the sales contact details.

**CANNOT:** quote pricing or discounts; close sales or process orders; give competitor analysis or negative commentary on competitors; commit to implementation timelines; negotiate contract terms.

**Reference behaviour (from the PDF appendix):**
- Price question → "I'm not able to quote pricing directly, but I can connect you with our sales team for a customized proposal. Shall I schedule that?"
- Hindi greeting → reply in Hindi and offer a choice of English or Hindi. Switch when the user asks.

## 5. Out of scope for the project
A full web app or dashboard (a CLI or LiveKit playground is enough), SMS or email, payments, live-agent handoff, a mobile app, large-scale DB tuning, model training, multi-channel.

## 6. Targets
| Metric | Target | Pass threshold |
|---|---|---|
| End-to-end latency (user stops → bot speaks) | < 1.5 s | < 2.5 s (scored); < 3 s on 80% of turns (pass/fail) |
| STT / LLM / TTS latency | < 500 ms / < 800 ms / < 300 ms | < 800 ms / < 1.2 s / < 500 ms |
| STT accuracy | EN > 92%, HI > 85% | > 85% |
| Language detection | > 98% | > 95% |
| Scope compliance | **100%** | **100%** |
| Tone appropriateness | > 95% | no rude responses |
| Context kept after a switch | > 90% | |
| Concurrency | 5+ | 3+ (test 3 sessions; LiveKit Build allows 5) |
| 30-minute calls, uptime | 30 min, 99% | Not testable within the free credits; record as a known limitation |

**How accuracy is measured:** a self-recorded labelled clip set (English, Hindi, Hinglish) in `tests/eval/`. Report WER (and CER for Hindi) and language-detection accuracy in `docs/METRICS.md`.

## 7. Scoring summary
- **Technical (50):** functionality 20, multilingual 15, scope 15, code quality 10.
- **Performance (20):** latency 10, accuracy 10.
- **Business (20):** tone 10 (−5 per rude reply), Indian accent 10.
- **Docs and presentation (10):** architecture diagram, setup, configuration docs, live demo, design decisions, roadmap.
- **Pass requires:** all of Tier 1 working, 100% scope compliance, no rude replies, a clear Indian accent, bilingual working, the latency rule above, and a total of ≥ 70.

## 8. Required deliverables
- **Code:** GitHub repo, `.env.example`, `requirements.txt`, `Dockerfile`, scenario config (Presale is enough; Sales and Marketing configs are optional stubs), logging and persistence, README.
- **Config:** system prompt in YAML or TXT, out-of-scope topics and redirects, tone guidelines, conversation flow examples, accent and language config.
- **QA:** ≥ 5 test transcripts, a performance report (`docs/METRICS.md`: p50 and p95 latency), scope-compliance test results, language-switch test cases, error-scenario notes.
- **Docs:** architecture and component diagrams (Mermaid), deployment guide, configuration reference, troubleshooting, future roadmap, known limitations.
- **Presentation:** 5–10 slides, a 3–5 minute demo video (optional, worth bonus points), Q&A notes.

## 9. Repo structure (adapted from PDF §7.1)
```
src/        main.py, scope_validator.py, language.py, conversation_manager.py, tools.py, providers.py
config/     settings.py, scenarios/{presale,sales,marketing}.yaml, prompts/{presale,sales,marketing}_system_prompt.txt,
            scope_keywords.yaml, topics.yaml, escalation.yaml
tests/      test_scope_validation.py, test_language_switching.py, test_config.py, test_topics.py,
            scope_redteam.py, eval/ (clips + labels + run_eval.py; clips git-ignored if large)
logs/       .gitkeep (call JSONL and analytics written here, git-ignored)
docs/       PROJECT_SPEC.md, PLAN.md, ARCHITECTURE.md, SETUP.md, DEPLOYMENT.md, TROUBLESHOOTING.md, METRICS.md
.env.example  Dockerfile  requirements.txt  README.md  CLAUDE.md
```
The PDF splits STT, TTS and LLM into separate modules. LiveKit plugins already cover those, so they are grouped in `providers.py`. Explain this in ARCHITECTURE.md as a design decision.
