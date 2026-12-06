"""Offline tests for the STT evaluation scoring. No network, no audio."""

from __future__ import annotations

import pytest

from src.stt_eval import (
    base_language,
    detected_language,
    error_rates,
    normalize,
    parse_deepgram,
    score_clip,
    summarize,
)


# --- normalisation -----------------------------------------------------------

def test_hindi_vowel_signs_survive_punctuation_removal() -> None:
    # Regression: a \w regex used to split "नमस्ते" into "नमस त".
    assert normalize("नमस्ते, आप कैसे हैं?", "hi") == "नमस्ते आप कैसे हैं"


def test_danda_and_case_and_punctuation_are_removed() -> None:
    assert normalize("Hello, World! क्या हाल है।", "hinglish") == "hello world क्या हाल है"


def test_hindi_spelling_variants_are_unified() -> None:
    assert normalize("चाहता हूँ", "hi") == normalize("चाहता हूं", "hi")  # chandrabindu
    assert normalize("रोज़", "hi") == normalize("रोज", "hi")  # nukta


def test_numbers_are_spelled_out_per_language() -> None:
    assert normalize("about 500 calls", "en") == "about five hundred call"
    assert normalize("a 50% discount", "en") == "a fifty percent discount"
    assert normalize("लगभग 500 कॉल", "hi") == normalize("लगभग पाँच सौ कॉल", "hi")


def test_loanwords_match_in_either_script() -> None:
    assert normalize("आपके प्रोडक्ट के बारे में", "hi") == normalize("आपके product के बारे में", "hi")
    assert normalize("Google Calendar", "hi") == normalize("गूगल कैलेंडर", "hi")


def test_typographic_hyphen_is_handled() -> None:
    assert normalize("follow‑up", "en") == "follow up"


# --- error rates ---------------------------------------------------------------

def test_identical_text_scores_zero() -> None:
    assert error_rates("a b c", "a b c") == (0.0, 0.0)


def test_empty_hypothesis_is_a_full_error() -> None:
    assert error_rates("a b c", "") == (1.0, 1.0)


def test_one_substitution_in_four_words() -> None:
    wer, _ = error_rates("we use google calendar", "we use goggle calendar")
    assert wer == pytest.approx(0.25)


# --- language detection ----------------------------------------------------------

def test_language_from_languages_list_like_the_plugin() -> None:
    assert detected_language({"languages": ["hi", "en"], "words": []}) == "hi"


def test_language_falls_back_to_word_majority() -> None:
    words = [{"language": "en"}, {"language": "hi"}, {"language": "hi-IN"}]
    assert detected_language({"words": words}) == "hi"


def test_language_missing_returns_empty() -> None:
    assert detected_language({"words": []}) == ""


def test_base_language_strips_region() -> None:
    assert base_language("en-US") == "en" and base_language(None) == ""


def test_parse_fake_deepgram_response() -> None:
    fake = {"results": {"channels": [{"alternatives": [
        {"transcript": " इसकी कीमत क्या है? ", "languages": ["hi"], "words": []}
    ]}]}}
    assert parse_deepgram(fake) == ("इसकी कीमत क्या है?", "hi")


# --- clip scoring and summary ------------------------------------------------------

def test_loanword_in_latin_is_not_an_error_after_cleaning() -> None:
    result = score_clip(
        "hi01", "hi",
        "नमस्ते मैं आपके प्रोडक्ट के बारे में जानना चाहता हूँ।",
        "नमस्ते, मैं आपके product के बारे में जानना चाहता हूं.",
        "hi",
    )
    assert result.wer == 0.0
    assert result.wer_raw > 0.0  # the raw score still shows the script difference


def test_hinglish_counts_as_hindi_for_detection() -> None:
    assert score_clip("hg03", "hinglish", "Price क्या है", "price क्या है", "hi").detection_correct
    assert not score_clip("hg03", "hinglish", "Price क्या है", "price क्या है", "en").detection_correct


def test_summary_passes_and_fails_against_targets() -> None:
    results = [
        score_clip("en01", "en", "we use google calendar", "we use google calendar", "en"),
        score_clip("hi04", "hi", "इसकी कीमत क्या है", "इसकी कीमत कया है", "hi"),  # 1 of 4 wrong
    ]
    summary = summarize(results)
    assert summary["en"]["passes"] is True
    assert summary["hi"]["wer"] == pytest.approx(0.25)
    assert summary["hi"]["passes"] is False  # 25% > 15% target
    assert summary["overall"]["detection_accuracy"] == 1.0


def test_hinglish_has_no_pass_fail_target() -> None:
    summary = summarize([score_clip("hg01", "hinglish", "demo कब", "demo कब", "hi")])
    assert summary["hinglish"]["passes"] is None
