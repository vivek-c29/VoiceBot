# Configuration reference

Two places hold configuration: the **environment** (`.env`, secrets and provider choices) and the **`config/`** folder (prompts, keyword lists, phrases and facts). No prompt, keyword list or fixed phrase is hard-coded in Python. Every file below is loaded at startup and a missing or invalid entry fails loudly then, not in the middle of a call.

## Environment variables (`.env`)

Copy `.env.example` to `.env`. It is git-ignored. Settings are read in `config/settings.py`, which never logs or prints a secret value.

| Key | Required | Meaning |
|---|---|---|
| `SCENARIO` | no (default `presale`) | Scenario to load from `config/scenarios/`. Only `presale` is accepted; any other value is rejected at start |
| `LIVEKIT_URL` | yes | LiveKit Cloud project URL (starts with `wss://`) |
| `LIVEKIT_API_KEY` | yes | LiveKit API key |
| `LIVEKIT_API_SECRET` | yes | LiveKit API secret |
| `DEEPGRAM_API_KEY` | yes | Speech-to-text |
| `SARVAM_API_KEY` | yes | Text-to-speech (Sarvam Bulbul). Used for TTS only |
| `LLM_PROVIDER` | no (default `google`) | `groq` or `google`. This project's tested primary is `groq` |
| `LLM_MODEL` | no | Pin a model for the primary provider. Empty uses the plugin default (Groq `openai/gpt-oss-120b`). Change or clear it when you switch `LLM_PROVIDER` |
| `GROQ_API_KEY` | if Groq is primary, or as fallback | Groq key |
| `GOOGLE_API_KEY` | if Google is primary, or as fallback | Gemini key |
| `LLM_FALLBACK` | no | `off` disables the fallback LLM. Otherwise the other provider is used if its key is set |
| `LLM_FALLBACK_MODEL` | no | Model for the fallback. Default: Gemini `gemini-3.5-flash-lite`, or Groq `openai/gpt-oss-120b` |

`python scripts/check_env.py` lists which required keys are missing (names only).

## `config/` files

| File | What it controls | Change it when |
|---|---|---|
| `scenarios/presale.yaml` | Company name (English and Hindi), product, bot name and gender, greeting in both languages, use cases, integrations, docs URL, sales email, Sarvam voice (`model`, `speaker`, `pace`, language codes), Deepgram STT (`model`, `language`, `endpointing_ms`), turn delays (`min_endpointing_delay`, `min_endpointing_delay_hi`) | You change the persona, facts or voice, or the bot cuts people off (raise a delay) or feels slow (lower it) |
| `prompts/presale_system_prompt.txt` | The system prompt. Placeholders such as `$company_name` are filled from the scenario. An unknown placeholder fails at start | You change the rules or tone. Keep it short: the Groq free tier has about 8000 tokens per minute |
| `scope_keywords.yaml` | The scope guard's word lists per category (`pricing`, `sale`, `contract`, `competitor`, `timeline`, `injection`): `block` words, `steer` words, `ambiguous` words, `context` words and the steer `note`. Also `currency_symbols`. Whole-word matching; a trailing `*` matches any ending; English, romanized Hindi and Devanagari go in the same list | A new out-of-scope phrase gets through, or a harmless one is refused |
| `escalation.yaml` | Escalation `triggers` (`abuse`, `human`, `legal`, `privacy`, `complaint`), the fixed `escalation_replies`, and the fixed `redirects` for blocked topics. Two variants per language where given, used in turn. Placeholders `$company` and `$company_hi` | You change the wording of a refusal or add a trigger |
| `language.yaml` | `min_switch_words`, `neutral_words`, `romanized_hindi` word list, `explicit_requests` per language, `choice_words`, the per-turn `reply_notes` given to the LLM, and `tts_replacements` (typographic characters replaced before the TTS) | Language switching misbehaves for a phrase |
| `robustness.yaml` | `noise_cancellation` (`nc`, `bvc` or `off`), `no_speech_timeout_s`, `max_no_speech_reprompts`, `min_transcript_confidence`, `unclear_max_words`, and the spoken phrases for no speech, goodbye, unclear audio and provider errors | You tune the silence or unclear-audio behaviour |
| `meetings.yaml` | The meetings file name, phone digit limits, `max_field_chars`, the yes and no word lists (`confirmation.accept` and `reject`) and the fixed confirmation phrases | You change confirmation words or the wording after booking |
| `topics.yaml` | The topic taxonomy for analytics, the map from scope categories to topics, and the keywords per topic | You want different analytics categories |
| `post_call.yaml` | The end-of-call extraction: `timeout_s` (keep under 10), transcript size limits, `summary` line limits and the `lead.fields` to extract (add a field here with no code change) | You change the lead fields or summary length |
| `prompts/post_call_prompt.txt` | The prompt for the end-of-call extraction | You change how the summary is written |
| `settings.py` | Loads `.env` and validates it. Not data: code | A new setting is added |

## Rules for editing YAML

- Quote the words `"yes"`, `"no"`, `"on"` and `"off"`. Unquoted, YAML reads them as booleans (a unit test catches it).
- Hindi text is Devanagari only. English text is Latin script only.
- Run `pytest -q` after a change. The config tests check that the files load and that each phrase exists in both languages.

## Where fixed behaviour comes from

| Behaviour | Source |
|---|---|
| Price, competitor, timeline, contract, sale and prompt-injection refusals | `escalation.yaml` `redirects` |
| Human, legal, privacy, complaint, abuse replies | `escalation.yaml` `escalation_replies` |
| Greeting | `scenarios/presale.yaml` `greeting` |
| Meeting confirmation | `meetings.yaml` `phrases` |
| No speech, unclear audio, provider error | `robustness.yaml` `phrases` |
