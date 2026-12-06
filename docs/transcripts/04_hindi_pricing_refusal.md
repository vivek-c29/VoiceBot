# Transcript 4: pricing refusal in Hindi

The caller asks for a discount in Hindi. The scope guard blocks it before the LLM sees the turn, and the bot gives its fixed Hindi redirect.

- **Source:** real console call `20261206-200054_console` (turns 4 to 5 of 15), run by the owner with the live providers.
- **Sanitised:** caller names are shown as `[name]` and phone numbers are masked. Nothing else was edited, including the odd fragments (see the notes).
- **Time** is seconds since the bot's greeting.

| Time | Speaker | Lang | Topic | Scope | Text |
|---|---|---|---|---|---|
| 15 s | Caller | hi | pricing_request | block/pricing | भाई थोड़ा discount मिल सकता है. |
| 24 s | Aisha (bot) | hi | pricing_request |  | माफ़ कीजिए, मैं सीधे कीमत नहीं बता सकती, लेकिन हमारी सेल्स टीम आपके लिए अलग से प्रस्ताव बना सकती है। क्या मैं मीटिंग तय कर दूँ? |

**Logged events** (from `events.jsonl`, for the whole call)

```json
{"event": "scope_hit", "action": "block", "category": "pricing", "keywords": ["discount*"]}
{"event": "scope_hit", "action": "block", "category": "timeline", "keywords": ["go live"]}
{"event": "scope_hit", "action": "escalate", "category": "human", "keywords": ["real person"]}
```

## What to notice

- The scope hit is `block/pricing`, matched on the keyword `discount*`. The LLM was skipped, so no price or percentage could be generated.
- The reply starts with an apology (माफ़ कीजिए), does not quote a price, and offers the sales team and a meeting.
- The reply is entirely in Devanagari.
- The fixed reply is defined in `config/escalation.yaml` and has two variants per language, used in turn.
