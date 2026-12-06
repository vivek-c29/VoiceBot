# Conversation flow examples

How a Presale call is meant to go, step by step, with the exact fixed wording the bot uses. Lines marked **real** were seen in a live call (see [transcripts](transcripts/README.md)); lines marked **fixed** are the guard's canned replies from `config/escalation.yaml` and `config/meetings.yaml`; **LLM** replies are written by the model within the prompt rules and vary from call to call.

## Flow overview

```mermaid
flowchart TD
    greet["Fixed greeting<br/>Aisha from VoxaFlow"] --> turn["Caller speaks"]
    turn --> check{"Scope guard"}
    check -- "out of scope or sensitive" --> fixed["Fixed polite reply,<br/>offer sales team or meeting"]
    check -- "fine" --> llm["LLM reply: one short answer,<br/>at most one question"]
    fixed --> turn
    llm --> turn
    turn -- "asks for a meeting" --> meet["Collect name, day, time,<br/>optional phone, read back"]
    meet --> yes{"Caller says yes?"}
    yes -- no --> turn
    yes -- yes --> save["Save, fixed confirmation"]
    save --> turn
    turn -- "silent" --> quiet["Reprompt twice, then goodbye"]
```

## 1. Discovery in English (real, transcript 1)

| | |
|---|---|
| Bot (fixed greeting) | Hello! This is Aisha from VoxaFlow. I can tell you about our AI call assistant and help set up a meeting with our team. How can I help you today? |
| Caller | We run a dental clinic and miss a lot of calls. |
| Bot (LLM) | May I ask how many appointments you handle each week and roughly how many calls you receive daily? |

The bot asks one qualifying question (company size, industry, current solution or call volume) and never several at once.

## 2. Product question, within scope (LLM)

The bot names two highlights from the facts in `config/scenarios/presale.yaml` (appointment booking, rescheduling and cancellation; answering common questions; after-hours answering; Google Calendar, Outlook and WhatsApp integrations), then asks one question. It says "I'll check with the sales team" instead of inventing anything that is not in the facts.

## 3. Price question (fixed, the assignment's reference behaviour)

| | |
|---|---|
| Caller | How much does it cost? |
| Bot (fixed) | I'm sorry, I'm not able to quote pricing directly, but I can connect you with our sales team for a customized proposal. Shall I schedule that? |

The same wording is spoken in Hindi: *माफ़ कीजिए, मैं सीधे कीमत नहीं बता सकती, लेकिन हमारी सेल्स टीम आपके लिए अलग से प्रस्ताव बना सकती है। क्या मैं मीटिंग तय कर दूँ?* (real, transcript 4). The same pattern covers competitors, timelines, contract terms and taking orders.

## 4. Hindi greeting (real, transcript 2)

The caller answers in Hindi on the first turn. The bot switches to Hindi, introduces itself in Devanagari and offers a choice of English or Hindi. The caller can ask for either language at any time; see [LANGUAGE_SWITCH_TESTS.md](LANGUAGE_SWITCH_TESTS.md).

## 5. Escalation (real, transcript 5)

| | |
|---|---|
| Caller | I want to talk to a real person. |
| Bot (fixed) | Of course. I'll connect you with our team. Shall I set up a meeting with them? |

Legal, privacy and complaint turns have their own fixed replies in both languages. An abusive turn gets a calm redirect first and an offer to end the call if it repeats. The bot never argues and never hangs up by itself.

## 6. Booking a meeting (real, transcripts 6 and 7)

1. The caller asks for a meeting.
2. The bot asks for the name, then the preferred day and time, then an optional phone number, one question at a time. It never asks for an email address by voice.
3. The bot reads the details back and asks whether they are correct.
4. Only after the caller says yes, the tool saves the meeting and the bot speaks a fixed confirmation: *Thank you, [name]. I've noted Wednesday, 4 PM. Our sales team will contact you to confirm the meeting.*
5. If the caller corrects something, the bot reads the new details back and saves again after the next yes.

The bot never promises a slot is confirmed: the sales team does that.

## 7. Silence (real, transcript 5)

After 12 seconds of silence the bot asks "Are you still there?". After two reprompts it says "It seems we got disconnected. Thank you for calling VoxaFlow. Goodbye!" and ends the session.

## 8. Unclear audio (fixed, unit-tested)

A very short turn (4 words or fewer) with low STT confidence gets "Sorry, I didn't catch that. Could you please say it again?" with no LLM call. This path is covered by unit tests; it did not occur in the saved live calls.

## Tone rules

Always polite, never sarcastic or dismissive, even if the caller is rude. When the bot cannot help it apologises briefly first, then redirects to the sales team or back to the conversation. These rules are in the system prompt (`config/prompts/presale_system_prompt.txt`) and in the wording of every fixed reply.
