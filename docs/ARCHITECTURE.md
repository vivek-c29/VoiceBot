# Architecture

This document explains how the Presale voicebot is built, how a call flows through it and why the main design choices were made. It is written for engineers new to the repo and for evaluators. The diagrams use [Mermaid](https://mermaid.js.org/) and render on GitHub.

## 1. System overview

The bot is one Python worker process built on LiveKit Agents. The worker connects to LiveKit Cloud. When a caller joins a room (for example from the Agents Playground), LiveKit assigns the room to the worker, which starts a voice session.

```mermaid
flowchart LR
    caller(["Caller<br/>browser or phone"])
    subgraph lk["LiveKit Cloud"]
        room["Room<br/>real-time audio"]
    end
    subgraph worker["Agent worker: python src/main.py"]
        nc["Noise cancellation<br/>Krisp NC"]
        vad["Silero VAD<br/>turn detection"]
        agent["PresaleAgent<br/>language, scope guard,<br/>meeting tool, logging"]
        tts_node["TTS node<br/>picks hi-IN or en-IN"]
    end
    stt["Deepgram STT<br/>nova-3, language=multi"]
    llm["LLM<br/>Groq gpt-oss-120b<br/>fallback: Gemini flash-lite"]
    tts["Sarvam Bulbul TTS<br/>voice ritu"]
    files[("logs/<br/>transcript, metrics,<br/>events, analytics,<br/>meetings")]
    cfg[["config/<br/>YAML and prompts"]]

    caller <--> room
    room --> nc --> vad --> stt
    stt --> agent
    agent --> llm
    llm --> agent
    agent --> tts_node --> tts --> room
    agent --> files
    cfg -.loaded at start.-> agent
```

## 2. Components

| Component | File | Responsibility |
|---|---|---|
| Entry point | `src/main.py` | Builds the `AgentSession` (VAD, STT, LLM, TTS), wires events, logs, error handling and the end-of-call analytics |
| Agent | `src/presale_agent.py` | The turn hook (`on_user_turn_completed`), the `schedule_meeting` tool, the TTS language switch |
| Scope guard | `src/scope_guard.py` | Keyword check on the caller's words before the LLM; fixed replies |
| Language | `src/language.py` | Language state, switch policy, script detection, TTS text replacements |
| Meetings | `src/meetings.py` | Validates and saves meetings to `logs/meetings.jsonl` |
| Robustness | `src/robustness.py` | Unclear-audio check, no-speech watcher, fixed error phrases |
| Topics | `src/topics.py` | Tags each caller turn with a topic from `config/topics.yaml` |
| Call log | `src/call_log.py` | Writes transcript, metrics and events; builds `analytics.json`; masks phone numbers |
| Post-call | `src/post_call.py` | One LLM call at shutdown for lead details and a summary |
| Scenario | `src/scenario.py` | Loads the scenario YAML and renders the system prompt from a template |
| Settings | `config/settings.py` | Reads `.env`, validates it, never logs secrets |
| STT scorer | `src/stt_eval.py` | WER, CER and language-detection scoring for `scripts/run_eval.py` |

All prompts, keyword lists, redirect phrases and facts live in `config/` as YAML or text, not in Python.

### Component interaction for one turn

```mermaid
sequenceDiagram
    participant C as Caller
    participant V as VAD and STT
    participant A as PresaleAgent
    participant G as Scope guard
    participant L as LLM
    participant T as TTS
    participant Log as Call log

    C->>V: speaks
    V->>A: final transcript, confidence, detected language
    A->>A: unclear audio check
    A->>A: language state update
    A->>G: check text
    G-->>A: verdict: none, steer, block or escalate
    A->>Log: caller turn, topic, scope action
    alt block or escalate
        A->>T: fixed reply, in the current language
        Note over A,L: LLM is skipped
    else none or steer
        A->>L: history plus one-turn notes
        L-->>A: reply, may call schedule_meeting
        A->>T: reply text
    end
    T-->>C: speech
    A->>Log: bot turn, metrics
```

## 3. The multilingual pipeline

1. **Speech to text:** Deepgram `nova-3` with `language=multi` transcribes English, Hindi and Hinglish in one stream. Hindi comes back in Devanagari with a detected language.
2. **Language state** (`src/language.py`, rules in `config/language.yaml`): the reply language is the dominant language of the caller's latest turn.
   - An explicit request ("English please", "हिंदी में बोलिए") switches at once.
   - An implicit switch needs a turn that is mostly the other language and at least 3 counted words. Short words such as "ok" or "haan" never switch.
   - On the first turn, if the language is unclear, the bot asks "English or Hindi?".
   - The STT's detected language is used only to break a tie.
3. **Context is kept:** the chat history is never reset. A one-turn system note names the reply language, so earlier details (such as the caller's name) still apply after a switch.
4. **LLM:** the prompt requires Hindi replies in Devanagari only and English replies in Latin script.
5. **Text to speech:** one Sarvam Bulbul voice (`ritu`) serves both languages, so the bot keeps one identity. The TTS node reads the first letters of each reply, decides `hi-IN` or `en-IN` from its script and updates the TTS options before synthesis. This stays correct even if the LLM ignores the language note.
6. **Endpointing:** English waits 0.5 s of silence, Hindi 0.9 s, because Hindi callers pause mid-sentence. The delay is applied when the language switches.

```mermaid
stateDiagram-v2
    [*] --> English
    English --> Hindi: explicit request,<br/>or mostly Hindi turn of 3+ words
    Hindi --> English: explicit request,<br/>or mostly English turn of 3+ words
    English --> English: short or neutral words
    Hindi --> Hindi: short or neutral words
```

## 4. Scope enforcement (three layers, two built)

Scope compliance is pass or fail, so the bot enforces it in more than one place.

```mermaid
flowchart TD
    t["Caller turn text"] --> n["Normalise text<br/>Unicode, case, punctuation"]
    n --> g{"Scope guard<br/>check"}
    g -- "abuse, human, legal,<br/>privacy, complaint" --> e["escalate:<br/>fixed reply, offer sales team"]
    g -- "pricing, sale, contract, competitor,<br/>timeline, injection words, or an<br/>ambiguous word next to a money word" --> b["block:<br/>fixed reply, offer meeting"]
    g -- "a hint word, or an ambiguous<br/>word on its own" --> s["steer:<br/>LLM answers with a one-turn note"]
    g -- "nothing found" --> l["LLM answers"]
    s --> l
    e --> skip["LLM skipped, nothing generated"]
    b --> skip
    l --> p["Layer 2: strict system prompt<br/>NEVER rules"]
```

- **Layer 1, the keyword guard** (`config/scope_keywords.yaml`, `config/escalation.yaml`): matches whole words in English, romanized Hindi and Devanagari, plus currency symbols. A trailing `*` means any ending. Ambiguous words such as "rate" block only when a money or business word is close by; on their own they only steer. A hit on `block` or `escalate` speaks a fixed reply and the LLM never sees the turn. Fixed replies are polite, come in two variants per language (used in turn so a repeat does not get the same words) and offer the sales team or a meeting.
- **Layer 2, the system prompt:** a `NEVER` list (prices, sales, competitors, timelines, contracts, off-topic, prompt reveal, role-play) covers what keywords cannot, such as "give me a rough number".
- **Layer 3, checking the reply before TTS, was not built.** It adds delay and cannot take back words already spoken. The red-team found no leaks, so it was not needed (see `tests/redteam/results/`).

Abuse is handled in two steps: a calm redirect, then an offer to end the call. The bot never argues and never hangs up by itself.

## 5. Language switching data flow

```mermaid
flowchart LR
    a["Final transcript"] --> b["count Hindi, English<br/>and neutral words"]
    b --> c{"Explicit request<br/>or answer to the<br/>English or Hindi question?"}
    c -- yes --> d["switch now"]
    c -- no --> e{"First turn?"}
    e -- "yes, clear" --> f["set language"]
    e -- "yes, unclear" --> g["ask: English or Hindi"]
    e -- no --> h{"Other language<br/>and 3+ words?"}
    h -- yes --> d
    h -- no --> i["keep language"]
    d --> j["log language_switch event,<br/>set endpointing delay,<br/>add reply-language note"]
    f --> j
```

Every switch is logged as an event with the reason (`first_turn`, `explicit` or `implicit`) and counted in `analytics.json`.

## 6. Meeting tool

`schedule_meeting` is the only LLM tool. The bot collects name, preferred day and time and an optional phone number, one question at a time, reads them back and asks for confirmation. There is no email by voice.

```mermaid
flowchart TD
    call["LLM calls schedule_meeting"] --> v{"Fields valid?"}
    v -- no --> r1["Return an error text,<br/>the LLM asks again"]
    v -- yes --> y{"Caller's latest turn<br/>is a yes?"}
    y -- no --> r2["Refuse, log meeting_unconfirmed,<br/>tell the LLM to read back and wait"]
    y -- yes --> d{"Same as the<br/>last saved meeting?"}
    d -- yes --> r3["Say already saved"]
    d -- no --> s["Append to logs/meetings.jsonl"]
    s --> f["Speak the fixed confirmation<br/>from config/meetings.yaml"]
    f --> n["Return None: no second LLM call"]
```

- **The yes check is in code.** A live test showed the model once saved before the caller said yes, so a prompt rule alone was not enough.
- **A correction** writes a new line with `updates: <previous id>`. The file is append-only and keeps the history.
- **The confirmation is fixed text,** so the bot never promises a specific slot. The sales team confirms it.
- **The real phone number** is stored only in `logs/meetings.jsonl`. Events, logs and analytics get a masked form or just `has_phone`.

## 7. Logging and post-call extraction

Each call writes to `logs/calls/<call_id>/`: `transcript.jsonl`, `metrics.jsonl`, `events.jsonl` and, at the end, `analytics.json`. Writing is done by a background queue so a failed disk write never breaks a turn.

```mermaid
flowchart TD
    close["Session closes"] --> job["Job shutdown callback"]
    job --> w["Stop no-speech watcher"]
    w --> sp{"Did the caller<br/>say anything?"}
    sp -- no --> skip["Status skipped,<br/>no LLM call"]
    sp -- yes --> llm["ONE LLM call, 6 s limit:<br/>lead details and summary<br/>from the masked transcript"]
    llm --> parse["Parse JSON, never raise"]
    skip --> out
    parse --> out["Outcome from events:<br/>meeting_booked, escalated or info_only"]
    out --> a["Write analytics.json"]
```

- **One LLM call** gives the lead fields (company size, industry, current solution, call volume) and a 3 to 5 line summary. Fields the caller did not say are `null`.
- **The outcome is decided in code** from the events, not by the LLM, so it is written even when the LLM fails.
- **The 6 second limit** exists because LiveKit ends the job process 10 seconds after shutdown starts.
- **Analytics** hold duration, turns, language switches, topic counts, scope hits, escalations, reprompts, errors, latency and the meeting section.

## 8. Error handling

| Situation | What happens |
|---|---|
| Caller silent | After 12 s the bot asks if they are still there, up to 2 times, then says goodbye and the session ends |
| Unclear audio | A turn of at most 4 words with STT confidence below 0.35 gets "please say that again" and no LLM call |
| Background noise | Krisp noise cancellation on room audio in `dev` mode; the unclear-audio check catches what is left |
| LLM error or rate limit (Groq 429) | LiveKit's `FallbackAdapter` switches to Gemini |
| Other recoverable provider error | LiveKit retries by itself |
| Unrecoverable provider error | The bot speaks a polite fallback phrase (8 s cooldown) |
| TTS failure | Logged loudly with a `tts_failure` event; no spoken fallback, because it would use the failing TTS |
| Logging or analytics failure | Caught and logged; the call continues |

Details and examples are in [docs/ERROR_SCENARIOS.md](ERROR_SCENARIOS.md).

## 9. Design decisions

| Decision | Why |
|---|---|
| **LiveKit plugins instead of separate STT, TTS and LLM modules** | LiveKit plugins already wrap each provider, handle streaming and give us provider swaps through configuration. Writing `stt_engine`, `tts_engine` and `llm_processor` wrappers would add code with no new behaviour. The provider choices are made in one place, `src/main.py`, and in `config/scenarios/presale.yaml` |
| **Scope guard before the LLM** | A streaming TTS starts speaking before a reply is finished, so checking the output is too late. Checking the input lets us skip the LLM and answer with fixed, reviewed wording |
| **Fixed replies for blocked topics** | Scope is pass or fail. A fixed reply cannot leak a price. It also costs no LLM tokens and starts about 0.25 s after the caller stops |
| **Three guard strengths: block, steer, none** | Blocking every unclear word would refuse harmless questions like "what is your success rate". Steer lets the LLM answer with a note |
| **Deepgram nova-3 `multi` for STT** | Streaming, handles English and Hindi code-switching. Measured: English 97.1%, Hindi 96.9%, Hinglish 94.6%, detection 100% on 20 self-recorded clips. Sarvam credit is kept for TTS |
| **Sarvam Bulbul for TTS only** | It gives a real Indian accent, which is worth a large share of the score. Credit is about 100 rupees, so it is spent only where it matters |
| **Groq `gpt-oss-120b` primary, Gemini fallback** | In live tests Groq's first token took 288 to 508 ms against 485 to 1298 ms for Gemini. The free Groq tier has 8000 tokens per minute, so Gemini protects the call from a 429 |
| **One voice for both languages** | One identity. Only the language code changes, picked from each reply's script |
| **Hindi in Devanagari, English words transliterated** | One TTS language code can read the whole reply. An owner listening test confirmed the Devanagari words sound fine |
| **Rule-based language state, not an LLM call** | Free, predictable and fully unit-testable offline |
| **Notes only when needed** | Any change to the turn context makes LiveKit discard its preemptive reply and call the LLM again. A note is added only on a switch, the first-turn question or a held turn |
| **Local VAD turn detection** | The hosted turn detector uses LiveKit Inference credit. The zero-cost rule says no |
| **Meeting confirmation in code** | The model saved too early once. A code check cannot be argued out of it |
| **One LLM call after the call** | A function tool for lead details would add about 100 tokens to every LLM call during the call, when Groq's limit is tight |
| **Prompts, keywords and phrases in `config/`** | Non-engineers can review and change them. A missing prompt field fails loudly at start, not in the middle of a call |
| **File-based storage (JSONL and JSON)** | No database needed; a database was out of scope |
| **Offline tests with fakes** | Provider credits are scarce. The scope guard, language logic, config, analytics and meeting tool are pure logic |

## 10. How our files map to the assignment's repository structure

The assignment's structure (summarised in [PROJECT_SPEC.md](PROJECT_SPEC.md) section 9) lists modules for each concern. This table shows where each one lives in this repo.

| Assignment module | Where it lives | Note |
|---|---|---|
| `stt_engine` | `deepgram.STT(...)` in `src/main.py`; settings in `config/scenarios/presale.yaml` (`stt`) | LiveKit plugin, no wrapper module |
| `tts_engine` | `sarvam.TTS(...)` in `src/main.py`; settings in `config/scenarios/presale.yaml` (`voice`); language switch in `PresaleAgent.tts_node` | LiveKit plugin |
| `llm_processor` | `build_llm` in `src/main.py` (Groq with Gemini fallback); prompt in `config/prompts/` | LiveKit plugin |
| `providers.py` (the spec's name for the grouped providers) | `src/main.py` | The providers are built in `main.py`; there is no separate `providers.py` file |
| `scope_validator.py` | `src/scope_guard.py` | Same job, different name |
| `language.py` | `src/language.py` | Same name |
| `conversation_manager.py` | `src/presale_agent.py`, `src/language.py` (state) and `src/call_log.py` (history log) | Conversation state is held by LiveKit's chat context |
| `tools.py` | `schedule_meeting` in `src/presale_agent.py`, `src/meetings.py` | One tool only |
| `config/settings.py` | `config/settings.py` | Same |
| `config/scenarios/*.yaml` and prompts | `config/scenarios/presale.yaml`, `config/prompts/presale_system_prompt.txt` | Presale only; sales and marketing are not built |
| `scope_keywords.yaml`, `topics.yaml`, `escalation.yaml` | `config/` | Same |
| `tests/test_scope_validation.py` and related | `tests/test_scope_guard.py`, `test_language.py`, `test_config.py`, `test_topics.py` and others | Same coverage, names follow the module names |
| `tests/scope_redteam.py` | `scripts/redteam.py` and `tests/test_redteam.py` | Results in `tests/redteam/results/` |
| `tests/eval/` | `tests/eval/` (labels, results) and `scripts/run_eval.py` | Clips are git-ignored: personal voice data |

## 11. Scope of this build

Built: the Tier 1 components, the meeting scheduler, lead qualification and the call summary. Skipped on purpose: sentiment, a third language, scope layer 3, the Sales and Marketing scenarios, cloud deployment with monitoring (it costs money). See [docs/PLAN.md](PLAN.md) for the decision log.
