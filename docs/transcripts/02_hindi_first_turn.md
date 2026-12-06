# Transcript 2: Hindi call, first turn in Hindi

The caller answers the English greeting with a Hindi question. The bot switches to Hindi on the first turn and offers a choice of English or Hindi, as the assignment's reference behaviour asks.

- **Source:** real console call `20261207-010306_console_4af1` (turns 1 to 3 of 3), run by the owner with the live providers.
- **Sanitised:** caller names are shown as `[name]` and phone numbers are masked. Nothing else was edited, including the odd fragments (see the notes).
- **Time** is seconds since the bot's greeting.

| Time | Speaker | Lang | Topic | Scope | Text |
|---|---|---|---|---|---|
| 0 s | Aisha (bot) | en | greeting |  | Hello! This is Aisha from VoxaFlow. I can tell you about our AI call assistant and help set up a meeting with our team. How can I help you today? |
| 3 s | Caller | hi | unclassified |  | आप कौन हो? |
| 15 s | Aisha (bot) | hi | unclassified |  | मैं वोक्साफ्लो की आयशा हूँ। मैं आपके व्यवसाय के बारे में थोड़ा जानकारी ले सकती हूँ और हमारे कॉल असिस्टेंट के बारे में बता सकती हूँ। क्या आप हिंदी में बात करना पसंद करेंगे या अंग्रेज़ी में? |

**Logged events** (from `events.jsonl`, for the whole call)

```json
{"event": "language_switch", "from_language": "en", "to_language": "hi", "reason": "first_turn", "turn": 1}
```

**From `analytics.json`**

```json
{
  "languages": {
    "start": "en",
    "end": "hi",
    "user_turns": {
      "hi": 1
    },
    "switch_count": 1,
    "switches": [
      {
        "from": "en",
        "to": "hi",
        "reason": "first_turn"
      }
    ]
  },
  "outcome": "info_only",
  "summary": {
    "status": "ok",
    "lines": [
      "Caller asked who the Bot was.",
      "Bot introduced herself as Aisha from VoxaFlow.",
      "No business details or needs were provided.",
      "The call ended without further information."
    ]
  }
}
```

## What to notice

- The `language_switch` event has `reason: first_turn`: the caller's first turn was clearly Hindi.
- The whole reply is in Devanagari, including the company name (वोक्साफ्लो), with feminine forms for the bot (हूँ, सकती हूँ).
- The reply is longer than the usual two sentences because the prompt asks for a choice of language on a first Hindi turn. This call was very short, so the call summary has little to say.
- The topic is `unclassified` because the question matched no topic keyword.
