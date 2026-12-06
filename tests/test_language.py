"""Offline tests for language detection, the switch policy and TTS helpers."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from src.language import (
    LanguageConfigError,
    LanguageState,
    count_words,
    explicit_request,
    load_language_config,
    make_replacer,
    peek_language,
    script_language,
)

CONFIG = load_language_config()


def new_state() -> LanguageState:
    return LanguageState(config=CONFIG)


async def stream(*chunks: str) -> AsyncIterator[str]:
    for chunk in chunks:
        yield chunk


async def collect(it: AsyncIterator[str]) -> str:
    return "".join([chunk async for chunk in it])


# --- word counting -----------------------------------------------------------

def test_devanagari_words_count_as_hindi() -> None:
    counts = count_words("मुझे मीटिंग बुक करनी है।", CONFIG)
    assert counts.hindi == 5 and counts.english == 0
    assert counts.dominant == "hi"


def test_romanized_hindi_and_hinglish_lean_hindi() -> None:
    assert count_words("Mujhe pricing batao", CONFIG).dominant == "hi"
    assert count_words("aapka product kya karta hai", CONFIG).dominant == "hi"


def test_english_with_one_hindi_word_stays_english() -> None:
    assert count_words("Can you tell me kya features you have", CONFIG).dominant == "en"


def test_neutral_words_are_not_counted() -> None:
    counts = count_words("Ok, haan, ठीक", CONFIG)
    assert counts.counted == 0 and counts.neutral == 3
    assert counts.dominant is None


def test_english_words_that_look_hindi_are_not_in_the_lexicon() -> None:
    # "me", "to" and "main" are common English words and must stay English.
    assert count_words("send it to me main office", CONFIG).hindi == 0


# --- explicit requests --------------------------------------------------------

@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Can you speak in Hindi please?", "hi"),
        ("Hindi mein baat karo", "hi"),
        ("हिंदी में बात कीजिए", "hi"),
        ("English please.", "en"),
        ("अंग्रेज़ी में बोलिए", "en"),
        ("Does it work in Hindi?", None),  # a question, not a request
        ("We use Google Calendar", None),
    ],
)
def test_explicit_request(text: str, expected: str | None) -> None:
    assert explicit_request(text, CONFIG) == expected


# --- switch policy ------------------------------------------------------------

def test_first_turn_in_hindi_switches_even_if_short() -> None:
    state = new_state()
    decision = state.update("नमस्ते")
    assert decision.switched and decision.language == "hi"
    assert decision.reason == "first_turn" and decision.first_switch
    assert "offer" in state.note(decision)  # PDF scenario 2: offer the choice


def test_first_turn_in_english_keeps_english() -> None:
    decision = new_state().update("I want to know about your product")
    assert not decision.switched and decision.language == "en"


def test_ambiguous_first_turn_asks_and_accepts_one_word_answer() -> None:
    state = new_state()
    first = state.update("Hello")
    assert first.ask_choice and not first.switched
    assert "English or Hindi" in state.note(first)
    second = state.update("Hindi")
    assert second.switched and second.language == "hi" and second.reason == "explicit"


def test_choice_word_alone_is_not_a_request_later() -> None:
    state = new_state()
    state.update("Tell me about the product please")
    assert not state.update("Hindi").switched


def test_short_hindi_words_never_switch_mid_call() -> None:
    state = new_state()
    state.update("Tell me about the product please")
    for text in ("haan", "ok", "जी हाँ"):
        decision = state.update(text)
        assert not decision.switched and not decision.note_needed
    assert state.current == "en"


def test_implicit_switch_needs_three_words() -> None:
    state = new_state()
    state.update("Tell me about the product please")
    held = state.update("कल मिलते")  # 2 Hindi words
    assert not held.switched and held.reason == "held" and held.note_needed
    decision = state.update("मुझे कल मीटिंग चाहिए")
    assert decision.switched and decision.reason == "implicit"


def test_explicit_request_switches_immediately_and_back() -> None:
    state = new_state()
    state.update("नमस्ते, मुझे जानकारी चाहिए")
    decision = state.update("English please")
    assert decision.switched and decision.language == "en"
    assert state.switches == [("en", "hi", "first_turn"), ("hi", "en", "explicit")]
    back = state.update("हिंदी में बात करो")
    assert back.switched and not back.first_switch  # offer the choice only once
    assert state.note(back) == CONFIG.reply_notes["hi"]


def test_stt_language_breaks_a_tie() -> None:
    state = new_state()
    state.update("Tell me about the product please")
    decision = state.update("demo price kab bataiye", stt_language="hi")
    assert decision.language == "hi"
    tie = new_state()
    tie.update("Tell me about the product please")
    assert tie.update("demo price kya hai", stt_language="en").language == "en"


def test_empty_turn_is_ignored() -> None:
    state = new_state()
    decision = state.update("  ...  ")
    assert decision.reason == "empty" and state.turns == 0


# --- TTS helpers --------------------------------------------------------------

@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("नमस्ते! मैं आपकी क्या मदद करूँ?", "hi"),
        ("Hello! How can I help?", "en"),
        ("वोक्साफ्लो Google Calendar से जुड़ता है", "hi"),
        ("", "en"),
    ],
)
def test_script_language(text: str, expected: str) -> None:
    assert script_language(text) == expected


async def test_peek_language_replays_the_full_stream() -> None:
    language, replay = await peek_language(stream("नम", "स्ते! मैं ", "आयशा हूँ।", " और"))
    assert language == "hi"
    assert await collect(replay) == "नमस्ते! मैं आयशा हूँ। और"


async def test_peek_language_handles_short_and_empty_streams() -> None:
    language, replay = await peek_language(stream("Hi"))
    assert language == "en" and await collect(replay) == "Hi"
    language, replay = await peek_language(stream())
    assert language == "en" and await collect(replay) == ""


async def test_replacer_cleans_typographic_characters() -> None:
    transform = make_replacer(CONFIG.tts_replacements)
    out = await collect(transform(stream("follow‑up “demo”", " it’s…")))
    assert out == 'follow-up "demo" it\'s...'


def test_replacer_rejects_multi_character_keys() -> None:
    with pytest.raises(LanguageConfigError):
        make_replacer({"--": "-"})


def test_missing_config_keys_raise(tmp_path: Path) -> None:
    path = tmp_path / "language.yaml"
    path.write_text("min_switch_words: 3\n", encoding="utf-8")
    with pytest.raises(LanguageConfigError):
        load_language_config(path)


def test_yaml_booleans_are_kept_as_words() -> None:
    # Unquoted yes/no in YAML would load as True/False and never match.
    assert {"yes", "no", "ok"} <= CONFIG.neutral_words
    assert "true" not in CONFIG.neutral_words and "false" not in CONFIG.neutral_words


def test_non_breaking_space_is_replaced() -> None:
    assert CONFIG.tts_replacements[" "] == " "
