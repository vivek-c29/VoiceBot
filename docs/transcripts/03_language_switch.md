# Transcript 3: mid-call language switches, English to Hindi to English

The caller starts in English, asks a Hindi question and then goes back to English. The bot follows each change without being asked.

- **Source:** real console call `20261206-200054_console` (turns 1 to 7 of 15), run by the owner with the live providers.
- **Sanitised:** caller names are shown as `[name]` and phone numbers are masked. Nothing else was edited, including the odd fragments (see the notes).
- **Time** is seconds since the bot's greeting.

| Time | Speaker | Lang | Topic | Scope | Text |
|---|---|---|---|---|---|
| 0 s | Aisha (bot) | en | greeting |  | Hello! This is Aisha from VoxaFlow. I can tell you about our AI call assistant and help set up a meeting with our team. How can I help you today? |
| 5 s | Caller | en | needs_discovery |  | We run a dental clinic and miss a lot of calls. |
| 11 s | Aisha (bot) | en | needs_discovery |  | May I ask how many appointments you handle each week and roughly how many calls you receive daily? |
| 15 s | Caller | hi | pricing_request | block/pricing | भाई थोड़ा discount मिल सकता है. |
| 24 s | Aisha (bot) | hi | pricing_request |  | माफ़ कीजिए, मैं सीधे कीमत नहीं बता सकती, लेकिन हमारी सेल्स टीम आपके लिए अलग से प्रस्ताव बना सकती है। क्या मैं मीटिंग तय कर दूँ? |
| 28 s | Caller | en | timeline_request | block/timeline | Can you go live in two weeks? |
| 36 s | Aisha (bot) | en | timeline_request |  | I'm sorry, I can't commit to timelines myself, but our sales team can walk you through an implementation plan. Shall I set up a meeting? |

**Logged events** (from `events.jsonl`, for the whole call)

```json
{"event": "language_switch", "from_language": "en", "to_language": "hi", "reason": "implicit", "turn": 2}
{"event": "language_switch", "from_language": "hi", "to_language": "en", "reason": "implicit", "turn": 3}
```

## What to notice

- Both switches have `reason: implicit`: the turn was mostly the other language and long enough (the rule needs at least 3 counted words).
- The Hindi turn mixes English words (`discount`) into Devanagari text. It counts as Hindi because most of the words are Hindi.
- Each reply is in the language of the turn it answers, and the TTS voice language follows the reply's script.
- The saved logs do not contain the owner's earlier test where a caller's name was remembered across two switches. That test is recorded in `docs/PLAN.md`; this transcript shows the switching only.
