"""Scoring helpers for the speech-to-text accuracy evaluation.

Pure functions only: no network, no audio. ``scripts/run_eval.py`` calls the
STT provider and uses these to clean text, score it and summarise results.

Text is cleaned before scoring so that harmless differences (case,
punctuation, Hindi spelling variants, "500" versus "five hundred", or an
English loanword written in Latin versus Devanagari) are not counted as
recognition errors. Raw scores are always reported next to cleaned ones.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Any

import jiwer

# PDF targets: accuracy = 1 - WER. English > 92%, Hindi > 85%, detection > 95%.
TARGET_MAX_WER = {"en": 0.08, "hi": 0.15}
TARGET_MIN_DETECTION = 0.95

# Clip label -> language the bot should treat it as. Hinglish is answered in Hindi.
EXPECTED_LANGUAGE = {"en": "en", "hi": "hi", "hinglish": "hi"}

# Numbers that appear in our test sentences, per language.
_NUMBER_WORDS = {
    "en": {"500": "five hundred", "50": "fifty", "200": "two hundred"},
    "hi": {"500": "पांच सौ", "200": "दो सौ", "50": "पचास"},
}

# English loanwords: Devanagari spelling -> one canonical Latin token, so the
# same word scores equal in either script. Plurals fold to the singular.
_LOANWORDS = {
    "प्रोडक्ट": "product", "products": "product",
    "कॉल": "call", "कॉल्स": "call", "calls": "call",
    "गूगल": "google", "कैलेंडर": "calendar",
    "सेल्स": "sales", "टीम": "team", "मीटिंग": "meeting",
    "अपॉइंटमेंट": "appointment", "बुक": "book", "बुकिंग": "booking",
    "क्लिनिक": "clinic", "व्हाट्सएप": "whatsapp", "व्हाट्सऐप": "whatsapp",
    "इंटीग्रेट": "integrate", "प्राइस": "price", "डेमो": "demo",
    "कंपनी": "company", "अराउंड": "around", "ऑटोमेट": "automate",
    "एम्प्लॉइज": "employees", "एम्प्लॉयीज": "employees", "एम्प्लॉयज": "employees",
}

_NUKTA = "़"
_CHANDRABINDU, _ANUSVARA = "ँ", "ं"
_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff"), None)


def strip_punctuation(text: str) -> str:
    """Replace punctuation and symbols with spaces, keeping "%".

    Works by Unicode category rather than a word-character regex, because
    Python's regex does not treat Devanagari vowel signs as word characters.
    The danda "।" is punctuation (Po) and is removed.
    """
    return "".join(
        " " if unicodedata.category(ch)[0] in "PS" and ch != "%" else ch for ch in text
    )


def normalize(text: str, language: str) -> str:
    """Return ``text`` cleaned for fair scoring.

    ``language`` is the clip label ("en", "hi" or "hinglish") and selects the
    number words. Lowercases, strips punctuation (including "।"), unifies
    Hindi spelling variants (nukta, chandrabindu), spells out the known
    numbers and folds loanwords to one script.
    """
    text = unicodedata.normalize("NFC", text).translate(_INVISIBLE).lower()
    text = text.replace(_NUKTA, "").replace(_CHANDRABINDU, _ANUSVARA)
    text = text.replace("‑", "-").replace("-", " ")
    text = text.replace("%", " percent ")
    text = strip_punctuation(text)

    numbers = _NUMBER_WORDS["en" if language == "en" else "hi"]
    tokens = []
    for token in text.split():
        token = numbers.get(token, token)
        tokens.extend(_LOANWORDS.get(part, part) for part in token.split())
    return " ".join(tokens)


def error_rates(reference: str, hypothesis: str) -> tuple[float, float]:
    """Return (WER, CER) for one pair of already-normalised strings."""
    if not reference:
        return (0.0, 0.0) if not hypothesis else (1.0, 1.0)
    if not hypothesis:
        return 1.0, 1.0
    return jiwer.wer(reference, hypothesis), jiwer.cer(reference, hypothesis)


def base_language(code: str | None) -> str:
    """Reduce a language code such as "hi-IN" or "en-US" to "hi" or "en"."""
    return (code or "").split("-")[0].strip().lower()


def detected_language(alternative: dict[str, Any]) -> str:
    """Read the detected language from a Deepgram alternative.

    Uses ``languages[0]`` first, the same rule as the LiveKit Deepgram plugin
    for ``language=multi``; falls back to the majority of per-word tags.
    """
    languages = alternative.get("languages") or []
    if languages:
        return base_language(languages[0])
    word_tags = [base_language(w.get("language")) for w in alternative.get("words", [])]
    word_tags = [tag for tag in word_tags if tag]
    return Counter(word_tags).most_common(1)[0][0] if word_tags else ""


def parse_deepgram(response: dict[str, Any]) -> tuple[str, str]:
    """Return (transcript, detected language) from a prerecorded response."""
    alternative = response["results"]["channels"][0]["alternatives"][0]
    return alternative.get("transcript", "").strip(), detected_language(alternative)


@dataclass(frozen=True)
class ClipResult:
    """Scores for one evaluation clip."""

    clip_id: str
    label: str
    reference: str
    hypothesis: str
    detected: str
    wer_raw: float
    wer: float
    cer: float

    @property
    def detection_correct(self) -> bool:
        """True when the detected language matches the expected one."""
        return self.detected == EXPECTED_LANGUAGE[self.label]


def score_clip(clip_id: str, label: str, reference: str, hypothesis: str, detected: str) -> ClipResult:
    """Score one clip: raw WER (case and punctuation only) and cleaned WER/CER."""
    raw_ref = strip_punctuation(reference.lower()).split()
    raw_hyp = strip_punctuation(hypothesis.lower()).split()
    wer_raw, _ = error_rates(" ".join(raw_ref), " ".join(raw_hyp))
    wer, cer = error_rates(normalize(reference, label), normalize(hypothesis, label))
    return ClipResult(clip_id, label, reference, hypothesis, detected, wer_raw, wer, cer)


def summarize(results: list[ClipResult]) -> dict[str, dict[str, Any]]:
    """Corpus-level scores per label, plus overall language detection.

    Corpus WER (total errors over total words) is used rather than the mean of
    per-clip WERs, so short sentences do not dominate.
    """
    summary: dict[str, dict[str, Any]] = {}
    for label in ("en", "hi", "hinglish"):
        group = [r for r in results if r.label == label]
        if not group:
            continue
        refs = [normalize(r.reference, label) or "-" for r in group]
        hyps = [normalize(r.hypothesis, label) for r in group]
        wer = jiwer.wer(refs, hyps)
        target = TARGET_MAX_WER.get(label)
        summary[label] = {
            "clips": len(group),
            "wer": wer,
            "cer": jiwer.cer(refs, hyps),
            "accuracy": 1 - wer,
            "target_max_wer": target,
            "passes": None if target is None else wer <= target,
            "detection_accuracy": sum(r.detection_correct for r in group) / len(group),
        }
    if results:
        detection = sum(r.detection_correct for r in results) / len(results)
        summary["overall"] = {
            "clips": len(results),
            "detection_accuracy": detection,
            "target_min_detection": TARGET_MIN_DETECTION,
            "passes": detection >= TARGET_MIN_DETECTION,
        }
    return summary
