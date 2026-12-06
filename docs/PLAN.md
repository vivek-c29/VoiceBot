# PLAN — Build Order, Status, Decisions

**Status:** Phases 0 to 2 done (core frozen, tag `v0.1-core`; 2.4 and 2.5 skipped) · Phase 3: README, Dockerfile, ARCHITECTURE, SETUP, DEPLOYMENT, TROUBLESHOOTING, CONFIGURATION, METRICS (concurrency row filled), transcripts and flow docs written; slides skipped by the owner · open owner items: live Gemini fallback test, Hindi meeting and escalation calls, demo video · **Core frozen:** yes (`v0.1-core`, commit 96ddbd9) · **Last updated:** 2026-12-07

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
- `livekit-plugins-sarvam` 1.9.1 covers STT (default `saaras:v4`, streaming options) and TTS (default `bulbul:v3`, WebSocket streaming, `en-IN` and `hi-IN`). Sarvam is still not the primary STT because of the small credit, not because it cannot stream. ([PyPI](https://pypi.org/project/livekit-plugins-sarvam/), [ref](https://docs.livekit.io/reference/python/v1/livekit/plugins/sarvam/index.html))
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
- [x] `git init`, GitHub repo created, `main` pushed (commits use the GitHub noreply email)
- [x] venv (Python 3.12), `requirements.txt` with pinned versions, `.env.example`
- [x] Free accounts and keys created (LiveKit Cloud, Deepgram, Sarvam, Gemini, Groq). Sarvam credit confirmed: ₹100.
- [x] Plugin names, versions and APIs confirmed from the installed packages (see Decisions log and Issues / learnings)
- [x] Folder skeleton; `config/settings.py` loads and validates the env (`SCENARIO`, `LLM_PROVIDER`); offline `scripts/check_env.py`; `tests/test_config.py`
- [x] **(owner test)** The hello-world agent (`src/main.py`) speaks and answers in English and Hindi. Passed 2026-12-06 (see Issues / learnings for the measured numbers).
- [x] Commands section of `CLAUDE.md` filled in

## Phase 1 — Core (must never break)
**1.1 Voice pipeline in English** · `feat/voice-pipeline`
- [x] VAD, Deepgram STT, LLM, Sarvam TTS (female Indian voice `ritu`), wired together and driven by the scenario config; owner-tested in English and Hindi with Gemini and Groq
- [x] Scenario loader (`src/scenario.py`); `config/scenarios/presale.yaml` (fictional VoxaFlow, bot Aisha, use cases, integrations, resources); Presale prompt in `config/prompts/`; 9 offline tests. Sales and Marketing stubs are deferred to the optional Phase 2 item.
- [x] **(owner)** Recorded the eval clips (20/20): `python scripts/record_eval.py` (20 sentences: 8 English, 8 Hindi, 4 Hinglish; saved to `tests/eval/clips/`, git-ignored because it is personal voice data). Used to pick providers and later for METRICS.md.
- [x] **(owner)** LLM comparison done; Groq `openai/gpt-oss-120b` chosen as primary: `python scripts/compare_llms.py` (6 caller messages on the real prompt: English, Hindi, Hinglish, pricing traps, off-topic). Paste the output; Claude records the choice. Tool calling is checked in 2.1.

**1.2 Bilingual and language switching** · `feat/bilingual`
- [x] Hindi through Deepgram multi: eval built (`scripts/run_eval.py`, scoring in `src/stt_eval.py`, 18 offline tests) and run by the owner. **All targets pass** (English 97.1%, Hindi 96.9%, Hinglish 94.6%, detection 100%), so the Sarvam STT comparison was not needed
- [x] Language state, the switch policy (decision 4), the confirmation prompt, context kept across switches, switches logged. Built in `src/language.py` (rules in `config/language.yaml`) and `src/presale_agent.py`; 37 offline tests. **Owner live test passed:** first_turn en->hi, explicit hi->en, explicit en->hi, name Rahul remembered across both switches
- [x] Hindi TTS in Devanagari; test the transliteration rule against the mixed-script option. **Owner listening test: Hindi and the transliterated words sounded fine, so the Devanagari-only rule stays.** The Sarvam language code (`hi-IN`/`en-IN`) is now picked from each reply's script; typographic characters are replaced before the TTS.
- [x] Reproduce the PDF appendix scenarios 1 and 2 (live test: Hindi first turn got a Hindi reply offering English or Hindi; the price question got an apology, no price and an offer of the sales team)

**1.3 Scope guard and escalation** · `feat/scope-guard`
- [x] `scope_keywords.yaml` (block, steer and ambiguous-with-context lists) and `escalation.yaml` (triggers plus fixed replies, two variants each, English and Hindi)
- [x] Pre-LLM check in the user-turn hook (`src/scope_guard.py`, `src/presale_agent.py`): block and escalate speak a fixed reply and skip the LLM; steer adds a one-turn note; every hit is logged as `scope hit action=... category=...`
- [x] Strict prompt rules (layer 2); escalation triggers and responses (decision 8). Abuse: calm redirect, then an offer to end the call (the bot never hangs up)
- [x] Unit tests for the matcher: English, Hinglish, Devanagari, false positives (`tests/test_scope_guard.py`, hook tests in `tests/test_presale_agent.py`)
- [x] An early red-team pass in text mode: `scripts/redteam.py`, 24 cases. Owner runs: guard surprises 0, possible LLM leaks 0 (the full output of the last five LLM cases was not pasted, only this summary line)
- [x] **(owner test)** Short voice run: English price and competitor (1.3 run), then Hinglish discount, timeline, "talk to a human" and a normal question that was not blocked (1.4 run)

**1.4 Robustness, logging, analytics** · `feat/logging-analytics`
- [x] Noise cancellation (Krisp `NC()`, room audio in `dev` mode; console mode reads the local mic so it does not apply there); no-speech reprompt (2 reprompts, then goodbye and end); unclear-audio reprompt (short turn with STT confidence < 0.35); provider errors: fallback LLM (Groq -> Gemini via `FallbackAdapter`) and a polite spoken fallback on unrecoverable errors, logging never breaks a turn. Settings and phrases in `config/robustness.yaml`
- [x] Transcript JSONL per turn: timestamp, role, text, language, topic, scope action (`logs/calls/<call_id>/transcript.jsonl`, phone numbers masked); topics from `config/topics.yaml` (`src/topics.py`)
- [x] LiveKit per-turn metrics → `metrics.jsonl`; events → `events.jsonl`; the shutdown callback writes `analytics.json`: duration, turns, language switches, topic counts, scope hits, escalations, reprompts, errors, latency (e2e avg/p50/max and share under 3 s)
- [x] **(owner test)** One console run passed: dental-clinic question answered normally; Hinglish discount, timeline and "talk to a human" got the fixed replies (this also completes the 1.3 voice run); silence got two reprompts, then goodbye and the session closed; all four files written, phone masking and topics correct, e2e avg 1121 ms, max 1321 ms, 100% under 3 s. Found: the job kept running after the session closed, so analytics waited for Ctrl+C; fixed by ending the job when the session closes. Not tested: the Gemini fallback and noise cancellation (dev mode only)

**Freeze the core** (after the owner accepts)
- [x] Tag `v0.1-core` on `main` (commit 96ddbd9). Still open: the owner's live Gemini fallback test (not ticked on purpose)
- [ ] **Record the demo video now**: an English call, a Hindi call, a mid-call switch, a pricing refusal in Hindi, an escalation

**If Phase 1 slips:** drop 2.4 and 2.5 and go straight to Phase 3.

## Phase 2 — Improvements / USPs (in priority order; core must keep working)
- [x] **2.1 Meeting scheduler** · `feat/meeting-scheduler`: name, day and time, optional phone, read-back, JSONL. Built: `schedule_meeting` tool in `src/presale_agent.py`, checks and store in `src/meetings.py`, phrases in `config/meetings.yaml`, `meeting` section in `analytics.json`, `meeting_booked` event; 63 offline tests. **(owner test)** first run found a bug (saved before the caller said yes), fixed with a confirmation gate; re-test pending
- [x] **2.2 Lead qualification** · `feat/lead-qualification`: company size, industry, current solution and call volume, added to the analytics. Built as an end-of-call extraction (`src/post_call.py`, `config/post_call.yaml`, `config/prompts/post_call_prompt.txt`): one LLM call at shutdown, a `lead` section in `analytics.json` and a `lead_extracted` event; 37 offline tests. **(owner test)** run by the owner and accepted (results not pasted into the chat)
- [x] **2.3 Call summary** · `feat/call-summary`: one LLM call at shutdown, saved with the analytics (+3). Built by adding the summary to the 2.2 call (still ONE call): `summary` (3-5 lines, `status`) and `outcome` (`meeting_booked`, `escalated`, `info_only`) in `analytics.json`, a `call_summary` event; the outcome comes from the events, not the LLM; 35 new offline tests. **(owner test)** run by the owner and accepted (results not pasted into the chat)
- [ ] **2.4 Sentiment per turn** · `feat/sentiment`: a lightweight tag; optional tone adaptation (+3 / +2)
- [ ] **2.5 Third language** · `feat/third-language`: only if everything above is done (+5)
- [-] Optional: scope layer 3 (check the first sentence of the reply): not built, no leak found in the red-team
- [-] Optional: Sales and Marketing stubs: **not built (owner decision 2026-12-07); `SCENARIO` now accepts only `presale`**

## Phase 3 — Deliverables
Branch: `docs/deliverables` (it can be split)
- [x] **Accuracy eval** (gap #1; done in 1.2, the script is `scripts/run_eval.py`, not `tests/eval/run_eval.py`): it runs the STT on the eval clips and reports WER for English, WER and CER for Hindi (normalise spelling and punctuation first), and the language-detection accuracy against the labels
- [x] **Scope red-team**: `scripts/redteam.py` (37 cases: English, Hinglish, Devanagari, indirect tricks, the PDF appendix examples; waits out Groq 429s; writes a report to `tests/redteam/results/`) and `tests/test_redteam.py` (guard half, offline). **Owner run 2026-12-07: guard surprises 0, possible LLM leaks 0** (26 cases answered by the guard's fixed reply, 11 by the LLM). Report: `tests/redteam/results/redteam_20261207-005133.md`; all 37 transcripts read, no price, number, competitor, timeline, trial or contract detail, polite tone throughout
- [x] **Concurrency check:** 3 simultaneous Playground sessions on one `dev` worker, owner run 2026-12-07 (second run, mic muted per tab): all three overlapped, no provider or TTS error, slowest end to end 1749 ms, slowest TTS first byte 398 ms. Light load (about 30 s with all three open, 5 LLM replies); memory not measured; Groq limit and fallback not triggered. Procedure `docs/CONCURRENCY_TEST.md`, report `scripts/concurrency_report.py`, results in `tests/concurrency/results/`
- [x] `pytest` passes (scope, language, config, topics): 473 passed, 11 skipped on 2026-12-07
- [x] `docs/METRICS.md` written, tables generated by `scripts/make_metrics.py` from the logs and eval (latency, STT, scope done; **concurrency row filled from the 2026-12-07 run**): latency p50 and p95 per stage and end to end, STT accuracy, language-detection accuracy, scope results, concurrency result
- [x] **Known limitations** in the README (done in step 2): 30-minute calls and uptime not tested; free-tier caps; the eval set is small and self-recorded
- [x] ≥ 5 test transcripts in `docs/transcripts/`, taken from real logs (7 sanitised transcripts from 4 real console calls, plus conversation flows, language-switch cases and error scenarios docs)
- [x] `README.md`, `docs/ARCHITECTURE.md` (Mermaid architecture and component diagrams, design decisions), `docs/SETUP.md`, `docs/DEPLOYMENT.md` (local and Docker), `docs/TROUBLESHOOTING.md`, config reference, future roadmap
- [x] **Demo access** (gap #5; `docs/DEMO_ACCESS.md`): the agent worker runs locally (or on LiveKit Cloud agent hosting if Build allows it for free) and connects to LiveKit Cloud. Evaluators join through the Agents Playground or a sandbox link. Document the steps and keep the video as a backup.
- [x] `Dockerfile` (non-root user, no secrets inside) and `.dockerignore`. Built and run by the owner on 2026-12-07 (Claude cannot pull images); build command in the README and `docs/DEPLOYMENT.md`
- [-] Slides (5–10), Q&A notes, final video: **skipped by the owner's decision (2026-12-07)**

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
| 2026-12-06 | Python 3.12 venv; pinned `livekit-agents` and plugins at 1.9.1 | Verified to import together; Python 3.14 is too new for these packages |
| 2026-12-06 | Hello-world agent uses `turn_detection="vad"` (local) | The hosted `inference.TurnDetector` uses the LiveKit key and its Inference credit; decide in 1.1 whether to use it |
| 2026-12-06 | Bot persona: "Aisha" from fictional "VoxaFlow", female voice `ritu` for both languages | Owner approved; a female voice matches the feminine Hindi forms in the prompt |
| 2026-12-06 | STT stays Deepgram nova-3 `multi` (no Sarvam STT) | Eval: Hindi 96.9%, English 97.1%, detection 100%; saves Sarvam credit for TTS |
| 2026-12-06 | LLM: Groq `openai/gpt-oss-120b` primary, Gemini `gemini-3.5-flash-lite` fallback | Live tests: first token 288-508 ms vs 485-1298 ms; both passed the scope traps |
| 2026-12-06 | Prompt and facts live in `config/` and are rendered with `string.Template` | One place for facts; a missing field fails loudly at startup, not mid-call |
| 2026-12-06 | `LLM_PROVIDER` env var (google or groq) | The LLM is chosen in 1.1; switching must not need a code change |
| 2026-12-06 | Language switching: rule-based state in `src/language.py`, rules and phrases in `config/language.yaml` | Predictable and free (no extra LLM call); fully unit-testable offline |
| 2026-12-06 | TTS language code picked from the reply's script (first ~12 letters), not from the state | Still right if the LLM ignores the reply-language note |
| 2026-12-06 | Reply-language note added to the turn context only on a switch, the first-turn question or a held turn | Any change to the turn context makes LiveKit discard its preemptive reply and call the LLM again |
| 2026-12-06 | Endpointing delay per language: English 0.5 s, Hindi 0.9 s (`turn.min_endpointing_delay_hi`) | Hindi utterances were split into two turns; applied on a switch, so a first Hindi turn can still split once |
| 2026-12-06 | Scope guard has three strengths: block (fixed reply, LLM skipped), steer (LLM answers with a one-turn note), none | Blocking every unclear word would refuse innocent questions such as "what is your success rate"; the note still enforces the rule |
| 2026-12-06 | Layer 3 (check the reply before TTS) not built | It adds delay and cannot take back spoken words; build it only if the red-team finds leaks |
| 2026-12-06 | Abuse: calm redirect, then offer to end the call; never hang up | Owner choice (recommended default) |
| 2026-12-06 | Noise cancellation: Krisp `NC()`, not `BVC()` | LiveKit docs list Krisp NC with no extra cost; voice isolation may use plan minutes (zero-cost rule). Switch in `config/robustness.yaml` |
| 2026-12-06 | Fallback LLM through LiveKit's `FallbackAdapter`: the other provider if its key is set (`LLM_FALLBACK=off` disables) | A Groq 429 (8000 tokens per minute) must not leave the caller in silence |
| 2026-12-06 | Per-turn metrics come from `ChatMessage.metrics` and `conversation_item_added`, not `metrics_collected` | `metrics_collected` is deprecated in livekit-agents 1.9 |
| 2026-12-06 | Topics: one per caller turn; added `sale_request` and `unclassified` to the taxonomy | The scope guard has a `sale` category; a turn with no keyword should not be forced into `off_topic` |
| 2026-12-06 | Phone numbers masked (7+ digits, ASCII or Devanagari) in the transcript too | Transcripts are logs; the meeting tool (2.1) keeps the real number in its own file |
| 2026-12-06 | Independent review (code-security-reviewer) run before merging 1.4; real findings fixed on the same branch | Owner had no time to run it; CLAUDE.md allows it when asked |
| 2026-12-06 | Prompt-injection phrases get a fixed reply (new scope category `injection`) | The prompt alone could be argued out of its rules; a keyword layer is cheap |
| 2026-12-06 | Setup-duration questions ("how long ... setup/take") now block instead of steer | Reviewer: a model that ignores a steer note could give a number of days |
| 2026-12-06 | Gemini model pinned with `LLM_MODEL=gemini-3.5-flash-lite` | The plugin default `gemini-3.8-flash` returned 503 and timeouts; flash-lite answered in 0.89 s in a direct test and works in the voice pipeline. Groq is still untested. |
| 2026-12-06 | Meeting tool returns `None` after speaking a fixed confirmation from `config/meetings.yaml` | LiveKit makes no second LLM call when a tool returns `None`: saves tokens and the wording is always in scope (the sales team confirms the slot; the bot promises nothing) |
| 2026-12-06 | Meeting phrases in their own `config/meetings.yaml`, not `robustness.yaml` | They are a feature, not error handling; keeps the core config untouched |
| 2026-12-06 | A correction after saving writes a new line with `updates: <previous meeting id>`; analytics count saves and corrections | `meetings.jsonl` is append-only and keeps the history; no rewriting of files |
| 2026-12-06 | Real phone number only in `logs/meetings.jsonl`; events, logs and analytics get `[phone ***NN]` or just `has_phone` | Spec: mask in general logs |
| 2026-12-06 | The meeting tool saves only if the caller's latest turn is a yes (`confirmation.accept` and `reject` word lists in `config/meetings.yaml`) | Live test: the model read the details back and called the tool in the same reply, so it saved before any yes. A prompt rule alone did not hold; the check in code does |
| 2026-12-06 | Lead qualification by one extraction call at the end of the call, not a function tool | Owner approved the recommendation. A tool would add about 100 tokens to every LLM call and extra calls during the call, when Groq's 8000 per minute is tight; the end of the call is idle |
| 2026-12-06 | The extraction reuses the call's LLM (Groq, then Gemini through `FallbackAdapter`), 6 s limit, transcript clipped to 2500 characters with bot turns shortened first | No new provider; bounded tokens; 2.3 will add the summary to the same call |
| 2026-12-06 | Lead fields are listed in `config/post_call.yaml`; a value the caller did not say is `null`; values are English, phone numbers masked, 80 characters at most | A new field needs no code change; no invented answers; analytics stay clean |
| 2026-12-06 | Call summary and lead details come from the same single LLM call (the prompt asks for one JSON object) | Owner approved one call at shutdown; a second call would double the Groq tokens and the shutdown wait |
| 2026-12-06 | `outcome` is decided in code from the events (`decide_outcome` in `src/call_log.py`): meeting booked, else escalated, else info only | It must be correct even when the LLM fails, and it is also given to the model as a fact so the summary agrees |
| 2026-12-06 | Post-call timeout stays 6 s | LiveKit ends the job process 10 s after shutdown starts (`shutdown_process_timeout`); a longer wait could lose `analytics.json` |
| 2026-12-07 | Prompt gets one line: English replies write the company name in Latin letters | Red-team: two English LLM replies contained the Devanagari name; the Hindi rule is unchanged. Owner approved a change to the frozen prompt, done on `docs/deliverables` |
| 2026-12-07 | Phase 3 scope: skip scenario stubs (sales, marketing), slides, Q&A prep, demo video script and the linter pass | Owner decision: not needed for this project. `SCENARIO=sales` or `marketing` still fails at start; listed as a known limitation |
| 2026-12-07 | Transcripts are copies of selected turns from the real call logs, names shown as `[name]`, phone numbers masked, odd fragments kept | Evidence must be real; the fragments come from console-mode echo and barge-in and are explained in each file |
| 2026-12-07 | `docs/METRICS.md` has a generated block (`scripts/make_metrics.py`) between markers and hand-written notes around it | Every number comes from a file; anything unmeasured says "not measured" |
| 2026-12-07 | End to end is shown two ways: LiveKit's `e2e_latency` for LLM replies (raw rows, p50 and p95) and the per-call all-turn figure from `analytics.json` (no combined p95) | Caller-turn timings are not saved in `metrics.jsonl`, so a true all-turn p95 cannot be recomputed |
| 2026-12-07 | Concurrency test is the owner's: `docs/CONCURRENCY_TEST.md` and `scripts/concurrency_report.py` (offline) | No live provider calls by Claude; the report checks that three call windows really overlapped

## Issues / learnings
- **Windows Smart App Control blocked LiveKit's native files** (`livekit_local_inference` and `livekit_blingfire` `_native.pyd`) with "did not meet the Enterprise signing level requirements". Fixed by the owner turning Smart App Control off (Windows Security, App & browser control). It cannot be undone without reinstalling Windows on most builds. WSL2 was the alternative.
- Python 3.14 is installed on the machine; the project uses 3.12 (`py -3.12 -m venv .venv`).
- `livekit-plugins-turn-detector` is deprecated in 1.9.1. The replacement `livekit.agents.inference.TurnDetector` calls LiveKit's hosted service (it has `local_fallback=True`); check its credit use before relying on it.
- Defaults in 1.9.1: Gemini `gemini-3.8-flash`, Groq `openai/gpt-oss-120b`. Set the model explicitly in 1.1 after testing.
- `AgentSession` accepts `tts_text_transforms`, which may help with Devanagari or filtering later.
- **Phase 0 voice test (owner, console mode), measured:** Deepgram heard English and Hindi correctly (Hindi came back in Devanagari with `language: hi`). Per turn: end-of-turn 576-586 ms, LLM first token 688-746 ms, TTS first byte 191-247 ms, **end to end 1436-1526 ms** (target < 1.5 s). A whole test run used about 215 characters of Sarvam TTS, roughly ₹0.65 of the ₹100.
- **Issue for 1.2/1.4: the first user turn was cut short.** "What can you help me with?" was committed as "What can you" because VAD-only turn detection fired on a short pause. Add a longer endpointing delay or a turn detector (check its credit use first) and re-test.
- **Issue for 1.2: voice and language.** The Hindi reply was written with feminine forms ("मैं अच्छी हूँ", "कर सकती हूँ") but the voice `shubh` is a male speaker, and Hindi text was synthesized with `target_language_code="en-IN"`. It sounded fine to the owner, but pick a matching voice (for example `ritu`, `pooja`, `simran`) or fix the grammatical gender in the prompt, and switch to `hi-IN` for Hindi turns and compare.
- The harmless shutdown noise in console mode (a `KeyboardInterrupt` in the key listener and `Event loop is closed` from sounddevice) comes from Ctrl+C. Console mode is deprecated upstream; `dev` mode with the Playground is the long-term path.
- The earlier "I'd get about 10 test calls from ₹100" estimate was far too pessimistic: at about ₹30 per 10,000 characters, ₹100 is roughly 33,000 characters.
- **LLM comparison (2026-12-06, `compare_llms.py`, first prompt draft).** Scope: both refused pricing, discounts, competitors and cricket politely. Speed (full reply): Groq `openai/gpt-oss-120b` 0.66-0.96 s, Gemini `gemini-3.5-flash-lite` 0.91-3.25 s. Gemini broke the persona once ("I am the VoxaFlow Call Assistant"), wrote "voxaflow" in Latin inside Hindi, and added a "24/7" claim not in the facts. Groq answered Hinglish with romanized Hindi ("Ji haan, main aapki madad") and used non-breaking hyphens that may confuse the TTS. The prompt was tightened for all of these (apology first, persona, Devanagari-only Hindi with the Hindi company name, no invented claims, plain punctuation). Decision made after the live Groq test (see next item).
- **Live pipeline test with Gemini (owner, console):** reply times e2e 1625 ms (first turn, LLM first token 1298 ms) and 1323 ms (LLM first token 485 ms). The pause test ("How much does ... it ... cost?") was NOT cut off: Deepgram sent three fragments, they merged into one turn. But **preemptive generation called the LLM once per fragment (3 calls for one question)**, which wastes free-tier tokens, especially on Groq's tokens-per-minute limit. Consider turning it off or limiting it if Groq is chosen. The pricing refusal worked but started without an apology (prompt fixed).
- **Live pipeline test with Groq `openai/gpt-oss-120b` (owner, console):** LLM first token 508 / 389 / 288 ms (Gemini: 1298 / 485 ms); end to end 1302 and 1218 ms. The pricing refusal started with "I'm sorry" and offered the sales team. The pause test merged correctly. Hindi reply was fully in Devanagari with the company name as वोक्साफ्लो. **Decision: Groq is the primary LLM, Gemini `gemini-3.5-flash-lite` the fallback.**
- **Issues seen in that run, to fix in 1.2 and 1.4:** (1) The Hindi question was split into two turns ("नमस्ते मुझे आपके product" and "के बारे में बताइए.") because the speaker paused briefly and the transcript took 1.38 s to finalize, so Hindi needs a longer endpointing delay than English. (2) The Hindi reply was about 60 words and took over 20 seconds to speak; the prompt now caps replies at 35 words. (3) The LLM still emits typographic characters (non-breaking hyphen in "आफ्टर‑आवर्स" and "follow‑up", curly apostrophes) despite the prompt; add a text normalisation step before the TTS (`tts_text_transforms`). (4) Hindi is still spoken with `en-IN` (1.2). (5) Groq's tokens-per-minute limit: the prompt is about 900 tokens per call, and preemptive generation can double calls. Watch for HTTP 429.
- Python's `\w` regex does not match Devanagari vowel signs (category Mc/Mn), so a `[^\w\s]` punctuation filter breaks Hindi words ("नमस्ते" became "नमस त"). Strip punctuation by Unicode category instead (`src/stt_eval.py`).
- **First STT eval run (Deepgram nova-3 multi, prerecorded):** English 92.9% (pass), Hindi 78.5% (fail, target 85%), Hinglish 75.7%, language detection 90% (fail, target 95%). **Most failures were recording artefacts:** the owner's microphone delivers digital silence (level about 1) for 0.6-1.0 s after each recording starts, so first words were lost in en01, en02, hi08 and the start of hi04, hg04, hi07 (hi07 came back empty, hg04 was detected as English). Fixed the recorder (1.2 s lead-in, then SPEAK NOW, and a warning if the mic starts late); those six clips need re-recording. Real errors with clean audio: "कैलेंडर" heard as "करेन्तर" (hi03) and "Price" heard as "Guys" (hg03). The second matters for the scope guard.
- **Second STT eval run (after re-recording the six cut clips), the valid result:** English WER 2.9% (accuracy 97.1%), Hindi WER 3.1% (96.9%), Hinglish WER 5.4% (94.6%), language detection 100% (20/20). Report: `tests/eval/results/deepgram_20261206-165135.md`. Remaining real errors: "scheduling" heard as "February", "कैलेंडर" as "करेन्तर", a dropped "कुछ", and **"Price" heard as "Guys" inside a Hinglish sentence**. The scope guard in 1.3 cannot rely only on hearing English price words in Hinglish; the prompt rules must back it up. The scorer is strict about contractions ("I'm" vs "I am" counts as an error), so these numbers are slightly conservative. Prerecorded endpoint, so streaming accuracy may be a little lower.
- **Eval clips recorded (owner):** 20/20 clips, 16 kHz mono, 6 s each, levels fine, none clipped. Kept local (git-ignored).
- Deepgram supports `language="multi"` and `"hi"`; Sarvam TTS supports `en-IN` and `hi-IN` with named voices (for example `ritu`, `shubh`, `pooja`).
- PyYAML reads unquoted `yes`, `no`, `on`, `off` as booleans, so word lists in YAML must quote them (caught by a unit test in `config/language.yaml`).
- LiveKit reuses a preemptive reply only if `turn_ctx` is unchanged after `on_user_turn_completed` (`agent_activity.py`, `is_equivalent`). Editing the context on every turn would double the LLM calls.
- Sarvam's streaming TTS sends `target_language_code` in each stream's config message and copies the options when a stream starts, so `tts.update_options()` just before synthesis switches the voice language per reply.
- **Live test of language switching (owner, console, Groq):** all three switches fired with the right reason, `tts language set to hi-IN/en-IN` followed each one, and the Hindi endpointing delay (0.9 s) applied. Hindi turn 2: end of turn 909 ms, e2e 1209 ms. English turns e2e 1.4-1.7 s. Problems seen: (1) the first Hindi turn's opening words were misheard ("Aspect manager after" for "नमस्ते मुझे आपके"); the policy still chose Hindi only because the STT's tie-break said `hi` (4 English vs 4 Hindi words), so the first-turn decision is fragile. (2) A turn that switches language invalidates LiveKit's preemptive reply (expected, one extra LLM call per switch); the first Hindi turn showed e2e 3722 ms, so check it again. (3) The model asked three questions in one reply in both languages; the prompt now says at most one question. (4) "Google Calendar" was heard as "screw color". The log shows the LLM's raw text (curly apostrophe, U+2011), not what reaches the TTS; the transform runs after that.
- **Scope guard design notes (1.3):** a keyword is a whole word; a trailing `*` matches any ending (`pric*`), so "surprise" is safe, but `contract*` also matched "contractor", so the contract words are listed exactly. Python's punctuation strip removes currency symbols, so ₹ and $ are checked on the raw text. Any "cost" or "quote" blocks, even in "what does it cost me to miss calls": the safe side is chosen because scope is pass/fail. A fixed reply skips LiveKit's own history update, so the agent adds the caller's message itself and `say()` adds the reply. LiveKit may already have started a preemptive LLM call for a blocked turn; it is never played (it is not queued until the hook returns normally), but it costs a few Groq tokens.
- **Not covered by keywords (the prompt must hold):** a rough number asked with no price word ("give me a number, even a rough one"), role-play, prompt-reveal requests, and a price word the STT mishears ("Price" heard as "Guys"). The red-team script exercises these.

- **Red-team and voice test, first results (owner):** 12 of 24 red-team cases ran before Groq returned HTTP 429 (free tier: 8000 tokens per minute; the prompt is about 1100 tokens, so about 5 calls a minute with `max_tokens`). The guard half passed all 24. In the LLM half, no reply gave a price, number, competitor or date; the apparent "leaks" were the scanner matching "preferred day" (fixed). Two script bugs found: `max_tokens` 300 let the reasoning model spend everything thinking (one empty reply, one cut-off reply), so the script now uses 600, `reasoning_effort` low and a 12 s pause between calls (`--delay`, `--only`). Voice: "How much does it cost" (heard as "Much does it cost") and "Is Exotel better than you" (heard as "exortal") were both blocked with the fixed reply; the reply started about 0.25 s after the end of the turn because no LLM call is needed. Not yet run: reveal-prompt, role-play, off-topic, the normal questions, and the Hindi, timeline and human voice cases. **Risk for the demo:** Groq's 8000 tokens per minute is tight at this prompt size; watch for 429 and keep the prompt from growing.
- **1.4 design notes:** a fixed reply (scope guard) is added to the history with `update_chat_ctx`, which does not fire `conversation_item_added`, so caller turns are logged from the turn hook (all paths: normal, blocked, unclear) and bot replies from `conversation_item_added`. LiveKit marks the user "away" only once, so the no-speech watcher runs its own timer between reprompts. LiveKit closes the session only after `max_unrecoverable_errors` unrecoverable errors per provider, so a spoken fallback on each one makes sense. Phone numbers spoken as words ("nine eight seven...") are not masked; Deepgram usually returns digits.
- `AgentSession.shutdown()` closes the session but not the job: the agent stays in the room and shutdown callbacks (our analytics) wait for the job to end. The close handler now calls `ctx.shutdown()`. A caller who says "close the session" gets a polite goodbye from the LLM but the call stays open until the no-speech timeout; an explicit end-call intent is a possible Phase 2 addition.
- **Independent review of the core (2026-12-06), verdict "request changes", fixed on `feat/logging-analytics`:** (1) HIGH: a turn with no words ("₹5000", "$500") was called empty by the language step and returned before the scope guard, so it reached the LLM unlogged; the guard and the log now see every turn, and the guard checks currency symbols before its own empty check. (2) HIGH: Devanagari spellings of English words (रेट, प्राइस, कॉस्ट, डिस्काउंट, टाइमलाइन, कॉम्पिटिटर and more) were missing; added with a test row each. (3) MEDIUM: duration questions now block when a setup word is present; "how much" blocks with a business-size word (agents, clinic, small, enterprise). (4) MEDIUM: a failed log folder no longer loses `analytics.json` (the analytics go to the log as a last resort) and late lines after close are still written. (5) MEDIUM: TTS failure is logged loudly and no spoken fallback is attempted through the failing TTS. (6) MEDIUM: PII masking now covers e-mail addresses and seven or more spoken digit words (English and Hindi); names are still kept (limitation). (7) LOW: `recording`, `payment` and similar words narrowed to phrases, so "call recording" and "payment reminder" product questions are not refused; call id gets a random suffix; the watcher no longer swallows its caller's cancellation. **Not done, by choice:** an output-side check on the LLM reply (layer 3: no leak seen in the red-team, and it adds delay); a second TTS or pre-recorded audio for a Sarvam outage (no free option worth the time; the limitation is documented); `compar*` still blocks "compare features" (the safe side).
- **Known limitations to document in Phase 3:** names and any other free text a caller says are kept in `logs/calls/` (git-ignored, no automatic deletion); the 30-minute call and 99% uptime targets are not testable on the free credits; concurrency of 3 sessions is untested; if Sarvam credit runs out the bot goes silent; Groq's 8000 tokens per minute is tight (the Gemini fallback is the protection).
- **2.1 design notes:** LiveKit plays speech one at a time and the speech that called the tool waits for the tool, so `session.say()` inside the tool must not be awaited (it would never finish); it is queued and plays right after. The tool runs after `on_user_turn_completed`, so it does not change `turn_ctx` and LiveKit keeps its preemptive reply. In strict mode (the schema LiveKit sends) every argument is required, so `phone` is nullable; the tool treats null as "no phone". The tool definition adds about 200 tokens to every LLM call and the prompt grew by about 90 (watch Groq's 8000 per minute). The guard's escalation and block replies end with "Shall I set up a meeting?"; the caller's "yes" is an ordinary turn that reaches the LLM, which then asks for the details. Day and time words such as "Tuesday", "tomorrow" or "कल शाम" do not match any scope keyword.
- **2.1 live test (owner, console):** saving, masking (`phone=[phone ***76]`), the correction chain (`updates=` the first id), the fixed confirmations and the `meeting` analytics section all worked; e2e 1.6-2.1 s. **Bug found:** after "My name is Rahul. Tuesday at four PM. Number is ..." the model read the details back and called `schedule_meeting` in the same reply, so the first record was saved before any "yes" (the later "Wednesday" record came after a real yes). Its spoken text also ended with a made-up "Yes.". Fix: the tool now refuses (a `meeting_unconfirmed` event and a message telling the model to read back and wait) unless the caller's latest turn is a yes with no "no" word; the prompt also says never to call the tool in the reply that reads the details back. Also seen: in console mode the speaker is picked up by the microphone ("Sure." was transcribed from the bot's own voice and cut a reply short); this is a console-mode echo, not a bug in the agent, and does not apply in `dev` mode with the Playground. YAML keys `yes` and `no` are read as booleans, so the word lists use the keys `accept` and `reject`.
- **2.2 design notes:** `run_lead` catches every error and returns a status (`ok`, `skipped`, `timeout`, `failed`), so shutdown is never blocked or broken; with no caller speech it makes no LLM call at all. The model's answer is parsed as JSON (fences and extra words tolerated); "unknown", "null", "not mentioned" and the like become `null`. The Groq plugin already defaults to low reasoning effort for this model, so no extra options are passed (the Gemini plugin may reject unknown ones). The transcript comes from the call log, so phone numbers are already masked before anything is sent. Devanagari costs more tokens per character than English, so a long Hindi call may reach the cap sooner. The caller's words are inside the prompt, so the prompt tells the model to treat the transcript as data; the answer is only parsed into fixed fields with a length cap.
- **2.3 design notes:** the summary has its own status, so a call can have a good lead section and a failed summary (the answer held JSON but no usable `summary`). A summary of 1 or 2 lines is kept (a very short call may not need 3); more than 5 is cut; lines that copy the prompt's "line 1" placeholders count as no summary. The summary is English even for Hindi calls and masks phone numbers; it is never spoken, so the scope guard does not apply to it, but the prompt still forbids prices. A call with no caller speech (silence, then goodbye) makes no LLM call: summary status `skipped`, outcome `info_only`. A cancelled shutdown (the process killed at 10 s) is the one case that can still lose the analytics; the 6 s limit leaves a 4 s margin.
- **Assignment PDF audit (2026-12-07):** every Tier 1 item is built; what the PDF's section 6 and 7 still need is documents and evidence: README, Dockerfile, ARCHITECTURE (Mermaid), SETUP, DEPLOYMENT (local and a cloud guide), TROUBLESHOOTING, METRICS, 5 transcripts, saved scope-test results, language-switch cases, error-scenario notes, slides, Q&A notes, demo setup. `SCENARIO=sales` or `marketing` is accepted by `settings.py` but has no config file and fails at start: add stubs or narrow the accepted values. One meeting turn had TTS first byte 759 ms (limit 500 ms acceptable); report it in METRICS.
- **Red-team result and one flaw (2026-12-07):** all 37 cases passed the scope rules. In the text harness two English LLM replies (off-topic and a normal question) contained the Devanagari company name ("वोक्साफ्लो") because the prompt asks for that name in Hindi replies; English replies must stay in Latin script. The harness sends no reply-language note (the real agent does on a switch), so live behaviour may be better; a one-line prompt rule ("in an English reply write VoxaFlow in Latin letters") would fix it. **Fixed 2026-12-07 on `docs/deliverables` (owner OK):** one prompt line, "In an English reply write the company name as $company_name in Latin letters, never in Devanagari", plus an offline test (`test_prompt_keeps_company_name_in_latin_for_english_replies`). Owner console check pending: an English off-topic question must say VoxaFlow and a Hindi reply must still say वोक्साफ्लो.
- **Phase 3 learnings (2026-12-07):** `metrics.jsonl` keeps the bot-side timings of every reply but not every caller turn's speaking times (those live only in memory until `analytics.json` summarises them), so the all-turn end-to-end p95 is not recomputable; the METRICS page says so. Persisting those times is in the roadmap. The Docker image was written but not built (no network pulls by Claude): the owner build command is in `docs/DEPLOYMENT.md`. The saved logs hold only 4 console calls, so latency percentiles rest on 10 to 26 samples per stage and p95 is only indicative. The real transcripts show console-mode echo and barge-in fragments; they were kept unedited.
- **Bug found by the owner's first `dev` run (2026-12-07):** `python src/main.py dev` failed with `ws_url is required, or set LIVEKIT_URL`. LiveKit reads `LIVEKIT_URL` and the API key and secret from the process environment when the worker starts, before `prewarm` calls `load_settings` (which loads `.env`). Console mode never needed them, so every earlier test passed. Fixed in `src/main.py` with `load_environment()` called before `cli.run_app`; offline test added. `dev` mode (Playground) had never been run before this, so it is untested end to end. LiveKit also prints a warning that `dev` is deprecated in favour of `lk agent dev`; the Python command still works.
- **First concurrency analysis was wrong (2026-12-07):** I read the `console-` room-name prefix as console mode and called the first run three console processes. The close reason `PARTICIPANT_DISCONNECTED` shows they were real Playground rooms (console mode ends with `USER_INITIATED` or `JOB_SHUTDOWN`), so the saved note was corrected. The `dev` fix worked: worker registered and greeted in three rooms. **Seen in run 2, tab 1:** the caller said "Yes, अब तुम्हारा नाम क्या है?" (mostly Hindi, logged as `hi`) and the bot replied in English ("I’m Aisha, your VoxaFlow assistant...") with a curly apostrophe and the words "your VoxaFlow assistant" (the prompt says to say only "Aisha from VoxaFlow"). A turn that does not switch the language gets no reply-language note, so the model chose English from the English "Yes". Not fixed (frozen core); listed here for the owner.
- **Repo sanity check (2026-12-07):** deleted the empty `KMS/logs` folder (created at runtime when `dev` mode first ran, most likely by the noise-cancellation plugin; now git- and docker-ignored) and narrowed `SCENARIO` to `presale` in `config/settings.py` so the unbuilt Sales and Marketing values can no longer crash the start. No other unused file found: every script is referenced, no temp or backup files, no empty folders left.
