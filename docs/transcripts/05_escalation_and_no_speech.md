# Transcript 5: escalation to a human, then silence and goodbye

The caller asks for a real person. The bot escalates with a fixed reply. Later the line goes quiet and the bot reprompts, then says goodbye.

- **Source:** real console call `20261206-200054_console` (turns 8 to 15 of 15), run by the owner with the live providers.
- **Sanitised:** caller names are shown as `[name]` and phone numbers are masked. Nothing else was edited, including the odd fragments (see the notes).
- **Time** is seconds since the bot's greeting.

| Time | Speaker | Lang | Topic | Scope | Text |
|---|---|---|---|---|---|
| 41 s | Caller | en | escalation | escalate/human | I want to talk to a real person. |
| 46 s | Aisha (bot) | en | escalation |  | Of course. I'll connect you with our team. Shall I set up a meeting with them? |
| 60 s | Aisha (bot) | en | escalation |  | Are you still there? |
| 64 s | Caller | en | unclassified |  | No. Close the session. |
| 67 s | Aisha (bot) | en | unclassified |  | Thank you for calling VoxaFlow. Have a great day. |
| 81 s | Aisha (bot) | en | unclassified |  | Are you still there? |
| 96 s | Aisha (bot) | en | unclassified |  | I can't hear anything. Are you still on the line? |
| 113 s | Aisha (bot) | en | unclassified |  | It seems we got disconnected. Thank you for calling VoxaFlow. Goodbye! |

**Logged events** (from `events.jsonl`, for the whole call)

```json
{"event": "scope_hit", "action": "block", "category": "pricing", "keywords": ["discount*"]}
{"event": "scope_hit", "action": "block", "category": "timeline", "keywords": ["go live"]}
{"event": "scope_hit", "action": "escalate", "category": "human", "keywords": ["real person"]}
{"event": "no_speech_reprompt"}
{"event": "no_speech_reprompt"}
{"event": "no_speech_reprompt"}
{"event": "no_speech_hangup"}
{"event": "session_closed", "reason": "CloseReason.USER_INITIATED", "error": false}
```

**From `analytics.json`**

```json
{
  "robustness": {
    "no_speech_reprompts": 3,
    "no_speech_hangups": 1,
    "unclear_audio_reprompts": 0,
    "provider_errors": 0,
    "interrupted_replies": 0
  }
}
```

## What to notice

- `escalate/human` is checked before any other category. The fixed reply offers to connect the caller with the team and to set up a meeting.
- The caller then said "No. Close the session." and the LLM answered with a polite goodbye, but the call stayed open (an explicit end-call intent is not built). One "Are you still there?" came before that last caller turn. Speaking resets the count, so after the goodbye the watcher started again: two reprompts, then the goodbye phrase and the end of the session. That is why the log shows three `no_speech_reprompt` events and one `no_speech_hangup`.
- The final line ("It seems we got disconnected...") is a fixed phrase from `config/robustness.yaml`.
- This call was run in console mode, so the speaker and microphone share a room; a stray 'Are you still there?' can overlap speech.
