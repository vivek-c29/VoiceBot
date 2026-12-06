# Language-switch test cases

How the bot decides the reply language and how each rule is tested. The rules are in `config/language.yaml`; the logic is in `src/language.py`. "Automated" means an offline unit test in `tests/test_language.py` (no credits). "Live" means the owner ran it with the real providers.

## Rules in short

- The reply language follows the dominant language of the caller's latest turn. Mostly Hindi or Hinglish gets a Hindi reply.
- An explicit request ("English please", "हिंदी में बोलिए") switches at once.
- An implicit switch needs a turn that is mostly the other language and has at least 3 counted words.
- Neutral words ("ok", "yes", "haan", "ji") are not counted and never switch.
- On the first turn, a clear language is set at once. An unclear one gets the question "English or Hindi?".
- The STT's detected language only breaks a tie.
- The chat history is never cleared, so earlier details survive a switch.

## Test cases

| ID | Caller says (in order) | Expected | Automated test | Live |
|---|---|---|---|---|
| L1 | First turn: "नमस्ते" | Switch to Hindi, reason `first_turn`, offer English or Hindi | `test_first_turn_in_hindi_switches_even_if_short` | Yes: transcript 2 and the owner's switch test |
| L2 | First turn: "I want to know about your product" | Stay English, no switch | `test_first_turn_in_english_keeps_english` | Yes: transcripts 1 and 7 |
| L3 | First turn: "Hello", then "Hindi" | Ask English or Hindi, then switch to Hindi (explicit) | `test_ambiguous_first_turn_asks_and_accepts_one_word_answer` | Not run live |
| L4 | English call, later just "Hindi" | No switch: a choice word counts only right after the question | `test_choice_word_alone_is_not_a_request_later` | Not run live |
| L5 | English call, then "haan", "ok", "जी हाँ" | No switch, no note | `test_short_hindi_words_never_switch_mid_call` | Not run live |
| L6 | English call, then "कल मिलते" (2 words) | Held: stay English, tell the LLM to keep the language | `test_implicit_switch_needs_three_words` | Not run live |
| L7 | English call, then "मुझे कल मीटिंग चाहिए" (3+ words) | Switch to Hindi, reason `implicit` | `test_implicit_switch_needs_three_words` | Yes: transcript 3 (Hindi turn with `discount`) |
| L8 | Hindi call, then "Can you go live in two weeks?" | Switch to English, reason `implicit` | covered by the implicit-switch tests | Yes: transcript 3 |
| L9 | Hindi call, then "English please" | Switch to English at once, reason `explicit` | `test_explicit_request_switches_immediately_and_back` | Yes (owner switch test) |
| L10 | After L9, "हिंदी में बात करो" | Switch back to Hindi, no second offer of the choice | `test_explicit_request_switches_immediately_and_back` | Yes (owner switch test) |
| L11 | "Can you speak in Hindi please?", "Hindi mein baat karo", "हिंदी में बात कीजिए", "अंग्रेज़ी में बोलिए" | Recognised as explicit requests | `test_explicit_request` | Some phrasings, in the owner's switch test |
| L12 | "Does it work in Hindi?" | Not a request: no switch | `test_explicit_request` | Not run live |
| L13 | Mixed turn "demo price kab bataiye" with the STT saying `hi` | Hindi (tie broken by the STT) | `test_stt_language_breaks_a_tie` | Not run live |
| L14 | A turn with no words ("Rs 5000", "...") | Ignored by the language step; the scope guard still sees it | `test_empty_turn_is_ignored` | Not run live |
| L15 | A name given before a switch, asked about after | The name is remembered | Not a unit test (needs the LLM) | Yes: the owner's test name was remembered across two switches (recorded in `docs/PLAN.md`; not in the saved logs) |
| L16 | Reply script vs TTS voice | A Devanagari reply uses `hi-IN`, a Latin one `en-IN`, even if the LLM ignored the note | `test_script_language`, `test_peek_language_replays_the_full_stream` | Yes: log lines `tts language set to hi-IN/en-IN` after each switch |

## Measured results

- **Language detection (STT):** 20 of 20 labelled clips detected correctly (100%). See `docs/METRICS.md`.
- **Switch events in the saved calls:** transcript 2 has one switch (`first_turn`), transcript 3 has two (`implicit`, `implicit`). The owner's earlier live test fired all three switch reasons.
- **Context kept after a switch:** passed in one owner test (a caller's name remembered across both switches). No percentage was measured, so the target of more than 90% is **not measured**.

## Known weak spots

- The first-turn decision is fragile when the opening words are misheard. In one run the STT's tie-break chose Hindi (4 English words against 4 Hindi).
- The first Hindi turn after an English start can be slow. A turn that switches language makes LiveKit discard its preemptive reply and call the LLM again. One earlier test showed about 3.7 s end to end for that turn.
- Hindi callers often pause mid-sentence. The endpointing delay is 0.9 s in Hindi (0.5 s in English) and applies only after the first switch, so a first Hindi turn can still be split in two.
