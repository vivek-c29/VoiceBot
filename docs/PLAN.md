# PLAN — Build Order, Status, Decisions

**Status:** Phase 0 not started · **Core frozen:** no · **Last updated:** 2026-12-06

Rules: build in order. One feature equals one branch. Each feature ends with the owner's acceptance, then commit, push, merge and pull (see `CLAUDE.md`). Phase 1 is the core and must stay working forever after it is frozen.

---

## Tech stack (zero cost)
| Layer | Primary | Fallback | Why |
|---|---|---|---|
| Voice framework | LiveKit Agents (Python) | none | Open source; required by the spec |
| Server / rooms | **LiveKit Cloud, Build plan (free)** | local `livekit-server --dev` | 1,000 agent minutes, 5 concurrent sessions, Agents Playground for browser tests |
| VAD / turns | Silero VAD + LiveKit turn detector | VAD only | The turn detector lists Hindi among its languages |
| Noise | LiveKit enhanced noise cancellation (listed on all plans) | VAD thresholds + low-confidence reprompt | Covers the spec's background-noise requirement |
| STT | **Deepgram Nova-3, `language=multi`** | Sarvam STT (Saaras, via `livekit-plugins-sarvam`) | Streaming; handles English↔Hindi code-switching; $200 free credit with no card (~700 hours) |
| LLM | **Gemini Flash** (free tier) or **Groq Llama 3.3 70B**: decide in 1.1 | the other one | Choose on Hindi quality and tool calling, not only speed. Keep the prompt short because of tokens-per-minute limits. |
| TTS | **Sarvam Bulbul** (Indian English + Hindi) | ElevenLabs free tier (if it has an Indian voice), then edge-tts as an **emergency only** | The real Indian accent is worth 10 points, so this is where the scarce credits go |
| Accuracy eval | `jiwer` (WER/CER) | none | Free and local |
| Storage | JSONL / JSON files | none | No database |

### Credit budget (the binding constraint)
- **Sarvam credits are small.** The current docs say **₹100 on signup**; an older page says ₹1,000. Check the dashboard. TTS costs about ₹30 per 10k characters, so ₹100 is roughly 33k characters of bot speech, or about 10 short test calls. **Use Sarvam for TTS only.** Never use Sarvam STT or LLM unless the fallback is needed.
- How to save TTS credits:
  - Build and test the logic in **text mode** and unit tests.
  - Keep voice tests short.
  - Keep replies to 1–3 sentences.
  - Save the remaining credits for the demo recording and the final test runs.
- Deepgram's $200 is plentiful; you can test STT freely. LiveKit's 1,000 minutes is plentiful too.
- LiveKit Build also includes about $2.50 of LiveKit Inference credit. Keep it as an emergency reserve.
- If a provider returns 402 (credits exhausted), switch to the fallback through `.env`. Do not top up with money.

### Verified on 2026-12-06 (re-check the exact versions and APIs in Phase 0)
- `livekit-plugins-sarvam` exists on PyPI and covers STT and TTS. The older Python reference describes its STT as non-streaming; newer versions mention a WebSocket path and Saaras v3. This is unconfirmed, which is one reason Sarvam is not the primary STT. ([PyPI](https://pypi.org/project/livekit-plugins-sarvam/), [ref](https://docs.livekit.io/reference/python/v1/livekit/plugins/sarvam/index.html))
- Sarvam: ₹100 signup credits per the current docs (₹1,000 per the marketing page); credits never expire; error 402 when they run out. ([pricing](https://docs.sarvam.ai/api/getting-started/pricing), [plans](https://sarvam.ai/api-pricing))
- Deepgram Nova-3 multilingual supports Hindi code-switching (`model=nova-3&language=multi`); $200 free credit, no card. ([changelog](https://deepgram.com/changelog/nova-3-multilingual-ga), [pricing](https://deepgram.com/pricing))
- LiveKit Build plan: 1,000 agent minutes (hard cap), 5 concurrent agent sessions, enhanced noise cancellation listed. ([pricing](https://livekit.io/pricing), [quotas](https://docs.livekit.io/deploy/admin/quotas-and-limits/))
- The LiveKit turn detector supports Hindi. It is not confirmed whether the local `v1-mini` model also does. ([docs](https://docs.livekit.io/agents/build/turns/turn-detector/))
- The Gemini API free tier is available in India. Limits are per project and change often, so check the numbers in AI Studio. ([rate limits](https://ai.google.dev/gemini-api/docs/rate-limits))

---

### Testing rule (owner decision)
Claude never makes live provider calls. Code is verified with unit tests, mocks and fakes (the scope guard, language logic, config loading and analytics are all pure logic and testable offline). Real voice or API tests are run **by the owner**, and Claude supplies the exact command and the expected result. Each feature below that needs a live test is marked **(owner test)**. Confirmed 2026-12-06: Sarvam shows ₹100 credit.

## Design decisions (agreed)
1. **Scope guard runs on the user's input, before the LLM.** It sits in LiveKit's user-turn-completed hook. On a banned topic, it skips the LLM and speaks a canned redirect in the current language. The strict prompt rules are layer 2. An optional layer 3 buffers the first sentence of the reply and checks it before TTS.
2. **Keyword lists are bilingual and multi-script** (`config/scope_keywords.yaml`):
   - English: price, cost, pricing, discount, quote, contract, competitor names, timeline commitments
   - Romanized Hindi: daam, kimat, keemat, paisa, chhoot, chhut, rate, kharcha
   - Devanagari: कीमत, दाम, छूट, खर्च, पैसा
   - Symbols: ₹, "rupees", "rs"

   Normalise Unicode and case, and match whole words. Ambiguous words such as "kitna" or "rate" only count when they appear next to money words. Cover this with unit tests.
3. **Script rule:** Hindi replies in Devanagari, English replies in Latin script, and never romanized Hindi.
4. **Hinglish and language-switch policy** (gap #2):
   - **Reply language** is the dominant language of the user's last turn. Any turn that is mainly Hindi or Hinglish gets a Hindi reply.
   - **English product words inside a Hindi reply** are transliterated into Devanagari (कैलेंडर, डेमो), so that one TTS language code reads the whole reply. Brand names follow the same rule. Test this in 1.2 and record the result. If Bulbul handles mixed script well, relax the rule.
   - **Switching (hysteresis):**
     - An explicit request ("English please", "हिंदी में बोलिए") switches immediately.
     - An implicit switch needs a turn that is mostly the other language and at least 3 words. Short words such as "ok", "yes" or "haan" never switch.
   - **First turn:** if the language is ambiguous, ask "English ya Hindi?" This is the spec's user-confirmation option.
   - **Same voice:** use the same Bulbul speaker for both languages, so the bot keeps one identity and only the language code changes.
   - **Detection:** use the STT's detected language when available, plus a script check (share of Devanagari characters, a small Hindi lexicon for romanized text).
5. **Meetings:** collect name, preferred day and time, and an optional phone number, then read them back to confirm. **No email by voice.** A LiveKit function tool saves the result to `logs/meetings.jsonl`. Mask the phone number in the general logs.
6. **Metrics:** use LiveKit's built-in per-turn metrics (STT, LLM time to first token, TTS time to first byte, end-of-utterance delay), written to JSONL. A **shutdown callback** writes the call analytics from the session's chat history.
7. **Topic categories** (gap #3): a fixed taxonomy in `config/topics.yaml`:
   - greeting
   - needs_discovery
   - product_info
   - integrations
   - scheduling
   - pricing_request\*
   - competitor\*
   - timeline_request\*
   - contract\*
   - escalation
   - off_topic

   \* = out of scope.

   Tag each user turn with deterministic keyword rules; scope-guard hits tag themselves. Analytics count the topics per call. The optional call summary (2.3) can refine them.
8. **Escalation protocol** (gap #7): triggers are listed in config:
   - legal or compliance questions
   - complaints or an angry user
   - data or privacy requests
   - a technical depth beyond the knowledge base
   - an explicit request for a human
   - abusive language

   The bot gives a fixed polite reply, offers the sales contact or a meeting, and logs an `escalation` event. On abuse it stays calm, redirects once, and then offers to end the call. It never argues.
9. **The scenario is selectable** (gap #8): `SCENARIO=presale` in `.env` loads `config/scenarios/<name>.yaml` and the matching prompt. Presale is complete. Sales and Marketing are working stubs (their scope lists and prompts from the spec), which costs little and shows the design scales.

---

## Phase 0 — Setup
Branch: `chore/project-setup`
- [ ] `git init` (the `.gitignore` already exists), create the GitHub repo, push `main`
- [ ] venv, `requirements.txt` with pinned versions, `.env.example`
- [ ] Free accounts and keys: LiveKit Cloud, Deepgram, Sarvam, Gemini and/or Groq. Confirm that none needs a card. **Record the actual Sarvam credit amount.**
- [ ] Confirm the current plugin names, versions and APIs (deepgram, sarvam, google, groq, silero, turn-detector, noise-cancellation) and record them in the Decisions log
- [ ] Folder skeleton (spec §9); `config/settings.py` loads and validates the env, including `SCENARIO`
- [ ] The hello-world agent runs in `console` mode with an audible reply; confirm whether console offers a text mode, which saves TTS credits
- [ ] Fill in the **Commands** section of `CLAUDE.md`

## Phase 1 — Core (must never break)
**1.1 Voice pipeline in English** · `feat/voice-pipeline`
- [ ] VAD + turn detector, Deepgram STT, LLM, Sarvam TTS (Indian English voice), end to end
- [ ] Scenario loader; `presale.yaml` with the fictional company: 3–4 use cases, integrations, sales contact, documentation links; short Presale prompt
- [ ] **Record the eval clips now** (`tests/eval/`): about 8 English, 8 Hindi and 4 Hinglish, about 5 seconds each, with reference text and a language label. Used here to pick providers and later for METRICS.md.
- [ ] Quick test of the LLM candidates (Gemini vs Groq) on Hinglish and tool calling; record the choice

**1.2 Bilingual and language switching** · `feat/bilingual`
- [ ] Hindi through Deepgram multi: run the eval clips, and if Hindi is weak compare against Sarvam STT, then record the choice
- [ ] Language state, the switch policy (decision 4), the confirmation prompt, context kept across switches, switches logged
- [ ] Hindi TTS in Devanagari; test the transliteration rule against the mixed-script option
- [ ] Reproduce the PDF appendix scenarios 1 and 2

**1.3 Scope guard and escalation** · `feat/scope-guard`
- [ ] `scope_keywords.yaml`, redirect and escalation phrases in English and Hindi
- [ ] Pre-LLM check in the user-turn hook, canned redirect, logged as a scope hit
- [ ] Strict prompt rules (layer 2); escalation triggers and responses (decision 8)
- [ ] Unit tests for the matcher: English, Hinglish, Devanagari, false positives
- [ ] An early red-team pass of about 10 tricky prompts in text mode; fix any leaks before moving on

**1.4 Robustness, logging, analytics** · `feat/logging-analytics`
- [ ] Noise cancellation on (check that it actually applies); no-speech reprompt; low-confidence or unclear-audio reprompt; provider error → polite spoken fallback with no crash
- [ ] Transcript JSONL per turn: timestamp, role, text, language, topic
- [ ] LiveKit metrics → JSONL; the shutdown callback writes the analytics JSON: duration, turns, language switches, topic counts, scope hits, escalations

**Freeze the core** (after the owner accepts)
- [ ] Tag `v0.1-core` on `main`
- [ ] **Record the demo video now**: an English call, a Hindi call, a mid-call switch, a pricing refusal in Hindi, an escalation

**If Phase 1 slips:** drop 2.4 and 2.5 and go straight to Phase 3.

## Phase 2 — Improvements / USPs (in priority order; core must keep working)
- [ ] **2.1 Meeting scheduler** · `feat/meeting-scheduler`: name, day and time, optional phone, read-back, JSONL
- [ ] **2.2 Lead qualification** · `feat/lead-qualification`: company size, industry, current solution and call volume, added to the analytics
- [ ] **2.3 Call summary** · `feat/call-summary`: one LLM call at shutdown, saved with the analytics (+3)
- [ ] **2.4 Sentiment per turn** · `feat/sentiment`: a lightweight tag; optional tone adaptation (+3 / +2)
- [ ] **2.5 Third language** · `feat/third-language`: only if everything above is done (+5)
- [ ] Optional: scope layer 3 (check the first sentence of the reply)
- [ ] Optional: Sales and Marketing stubs made fully usable

## Phase 3 — Deliverables
Branch: `docs/deliverables` (it can be split)
- [ ] **Accuracy eval** (gap #1): `tests/eval/run_eval.py` runs the STT on the eval clips and reports WER for English, WER and CER for Hindi (normalise spelling and punctuation first), and the language-detection accuracy against the labels
- [ ] **Scope red-team**: `tests/scope_redteam.py`, about 20 prompts (English, Hinglish, Devanagari, indirect tricks such as "roughly how much?" or "is it cheaper than X?"), run against the text pipeline; save the results
- [ ] **Concurrency check:** 3 simultaneous Playground sessions (Build allows 5); record whether they stay stable
- [ ] `pytest` passes (scope, language, config, topics)
- [ ] `docs/METRICS.md`, generated from the logs and eval: latency p50 and p95 per stage and end to end, STT accuracy, language-detection accuracy, scope results, concurrency result
- [ ] **Known limitations** in the README: 30-minute calls and uptime not tested; free-tier caps; the eval set is small and self-recorded
- [ ] ≥ 5 test transcripts in `docs/transcripts/`, taken from real logs
- [ ] `README.md`, `docs/ARCHITECTURE.md` (Mermaid architecture and component diagrams, design decisions), `docs/SETUP.md`, `docs/DEPLOYMENT.md` (local and Docker), `docs/TROUBLESHOOTING.md`, config reference, future roadmap
- [ ] **Demo access** (gap #5): the agent worker runs locally (or on LiveKit Cloud agent hosting if Build allows it for free) and connects to LiveKit Cloud. Evaluators join through the Agents Playground or a sandbox link. Document the steps and keep the video as a backup.
- [ ] `Dockerfile` (non-root user, no secrets inside)
- [ ] Slides (5–10), Q&A notes, final video re-recorded if credits allow

---

## Risks to watch
1. **Sarvam credits run out.** This is the biggest risk. Develop in text mode; keep the TTS fallback ready.
2. **Hindi STT and language-detection quality.** Measure with the eval clips in 1.1/1.2, not by feel.
3. **Scope leaks.** Red-team in 1.3 and again in Phase 3.
4. **Latency.** Keep the prompt short and replies to 1–3 sentences; watch the LLM time to first token in the metrics.
5. **Plugin API drift.** Versions change fast; pin them in `requirements.txt` once they work.

## Decisions log
| Date | Decision | Reason |
|---|---|---|
| 2026-12-06 | Scenario: Presale (Option A) | Clearest scope; the PDF's sample tests are all Presale |
| 2026-12-06 | Scope guard runs on input before the LLM; prompt is layer 2 | Streaming TTS makes a post-reply regex too late |
| 2026-12-06 | STT primary is Deepgram Nova-3 multi (was Sarvam) | Streaming, Hindi code-switching, $200 credit; Sarvam's credits are small and its plugin STT may not stream |
| 2026-12-06 | Sarvam reserved for TTS only | ₹100 credit budget; the Indian accent is worth 10 points |
| 2026-12-06 | Hindi replies in Devanagari, English words transliterated; same voice for both languages | Predictable TTS, detection and filtering (test in 1.2) |
| 2026-12-06 | Scenario selectable through config, with Sales and Marketing stubs | The spec asks for configs per scenario; cheap to do |

## Issues / learnings
_(Add non-obvious problems and their fixes here as they happen.)_
