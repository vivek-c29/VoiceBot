"""Language detection, switch policy and TTS text helpers (PLAN.md, decision 4).

Pure logic with no provider calls, so it is fully unit-tested offline. Word
lists, request phrases and LLM notes live in ``config/language.yaml``.

Policy:
- An explicit request ("speak in Hindi", "English please") switches at once.
- Otherwise a turn switches only if the other language dominates it with at
  least ``min_switch_words`` words. Neutral words ("ok", "haan") never count.
- On the first caller turn a clear language is followed even if the turn is
  short. If it is unclear (only neutral words, or a tie), the bot asks
  "English or Hindi?" once, and a one-word answer is accepted next turn.
"""

from __future__ import annotations

import unicodedata
from collections.abc import AsyncIterable, AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from config.settings import CONFIG_DIR

LANGUAGES = ("en", "hi")
_DEVANAGARI = range(0x0900, 0x0980)


class LanguageConfigError(ValueError):
    """Raised when ``config/language.yaml`` is missing or incomplete."""


@dataclass(frozen=True)
class LanguageConfig:
    """Word lists and phrases that drive detection and switching."""

    min_switch_words: int
    neutral_words: frozenset[str]
    romanized_hindi: frozenset[str]
    explicit_requests: dict[str, tuple[str, ...]]
    choice_words: dict[str, frozenset[str]]
    reply_notes: dict[str, str]
    tts_replacements: dict[str, str]


def load_language_config(path: Path | None = None) -> LanguageConfig:
    """Load and validate the language config (``config/language.yaml`` by default)."""
    path = path or CONFIG_DIR / "language.yaml"
    if not path.is_file():
        raise LanguageConfigError(f"Missing language config: {path}")
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    required = (
        "min_switch_words", "neutral_words", "romanized_hindi",
        "explicit_requests", "choice_words", "reply_notes",
    )
    missing = [key for key in required if key not in raw]
    if missing:
        raise LanguageConfigError(f"{path.name} is missing keys: {', '.join(missing)}")

    def words(items: list[Any]) -> frozenset[str]:
        return frozenset(normalize(str(item)) for item in items)

    return LanguageConfig(
        min_switch_words=int(raw["min_switch_words"]),
        neutral_words=words(raw["neutral_words"]),
        romanized_hindi=words(raw["romanized_hindi"]),
        explicit_requests={
            lang: tuple(normalize(str(p)) for p in raw["explicit_requests"].get(lang, []))
            for lang in LANGUAGES
        },
        choice_words={lang: words(raw["choice_words"].get(lang, [])) for lang in LANGUAGES},
        reply_notes={k: " ".join(str(v).split()) for k, v in raw["reply_notes"].items()},
        tts_replacements={str(k): str(v) for k, v in (raw.get("tts_replacements") or {}).items()},
    )


def normalize(text: str) -> str:
    """Lower-case, NFC-normalise and replace punctuation with single spaces.

    Punctuation is found by Unicode category, because Python's ``\\w`` does not
    treat Devanagari vowel signs as word characters.
    """
    text = unicodedata.normalize("NFC", text).lower()
    cleaned = "".join(" " if unicodedata.category(ch)[0] in "PS" else ch for ch in text)
    return " ".join(cleaned.split())


def is_devanagari_word(word: str) -> bool:
    """Return True if ``word`` contains any Devanagari character."""
    return any(ord(ch) in _DEVANAGARI for ch in word)


@dataclass(frozen=True)
class WordCounts:
    """How many words of a turn are Hindi, English or neutral."""

    hindi: int = 0
    english: int = 0
    neutral: int = 0

    @property
    def counted(self) -> int:
        """Hindi plus English words (neutral words excluded)."""
        return self.hindi + self.english

    @property
    def dominant(self) -> str | None:
        """"hi", "en", or None when there are no counted words or it is a tie."""
        if self.hindi > self.english:
            return "hi"
        if self.english > self.hindi:
            return "en"
        return None


def count_words(text: str, config: LanguageConfig) -> WordCounts:
    """Classify each word of ``text`` as Hindi, English or neutral.

    Digits and other non-letter tokens are ignored.
    """
    hindi = english = neutral = 0
    for word in normalize(text).split():
        if word in config.neutral_words:
            neutral += 1
        elif is_devanagari_word(word) or word in config.romanized_hindi:
            hindi += 1
        elif any(ch.isalpha() for ch in word):
            english += 1
    return WordCounts(hindi=hindi, english=english, neutral=neutral)


def explicit_request(text: str, config: LanguageConfig) -> str | None:
    """Return the language the caller explicitly asked for, or None.

    A phrase must start at a word boundary but may end inside a word, so the
    stem "बोल" matches "बोलिए" and "बोलो".
    """
    padded = f" {normalize(text)}"
    for lang in LANGUAGES:
        if any(f" {phrase}" in padded for phrase in config.explicit_requests[lang]):
            return lang
    return None


def script_language(text: str) -> str:
    """Return "hi" if most letters in ``text`` are Devanagari, else "en".

    Used to pick the TTS language code from the reply text itself, so the
    voice is right even if the LLM ignored the reply-language note.
    """
    letters = [ch for ch in text if ch.isalpha() or unicodedata.category(ch) == "Mn"]
    if not letters:
        return "en"
    devanagari = sum(1 for ch in letters if ord(ch) in _DEVANAGARI)
    return "hi" if devanagari * 2 >= len(letters) else "en"


@dataclass(frozen=True)
class Decision:
    """The outcome of one caller turn."""

    language: str
    switched: bool
    reason: str
    ask_choice: bool = False
    first_switch: bool = False

    @property
    def note_needed(self) -> bool:
        """True when the LLM needs a reply-language note for this turn.

        Only switches, the first-turn question and held turns need one. Other
        turns add nothing, so the chat context is unchanged and LiveKit can
        keep its preemptive reply instead of calling the LLM a second time.
        """
        return self.switched or self.ask_choice or self.reason == "held"


@dataclass
class LanguageState:
    """Tracks the conversation language across turns and applies the policy."""

    config: LanguageConfig
    current: str = "en"
    turns: int = 0
    awaiting_choice: bool = False
    switches: list[tuple[str, str, str]] = field(default_factory=list)

    def update(self, text: str, stt_language: str | None = None) -> Decision:
        """Apply the switch policy to one caller turn and return the decision.

        ``stt_language`` is the STT's detected language ("hi", "en", "hi-IN"...)
        and is used only to break a tie between Hindi and English words.
        """
        counts = count_words(text, self.config)
        if counts.counted == 0 and counts.neutral == 0:
            return Decision(self.current, False, "empty")  # noise, not a real turn
        self.turns += 1
        first_turn = self.turns == 1

        requested = explicit_request(text, self.config)
        if requested is None and self.awaiting_choice:
            requested = self._choice(text)
        if requested is not None:
            self.awaiting_choice = False
            return self._set(requested, "explicit")
        self.awaiting_choice = False

        dominant = counts.dominant
        if dominant is None and counts.counted > 0 and stt_language:
            hint = stt_language.lower().split("-")[0]
            dominant = hint if hint in LANGUAGES else None

        if first_turn:
            if dominant is None:
                self.awaiting_choice = True
                return Decision(self.current, False, "ambiguous", ask_choice=True)
            return self._set(dominant, "first_turn")

        if (
            dominant is not None
            and dominant != self.current
            and counts.counted >= self.config.min_switch_words
        ):
            return self._set(dominant, "implicit")
        if dominant is not None and dominant != self.current:
            # Too short to switch: tell the LLM to stay in the current language.
            return Decision(self.current, False, "held")
        return Decision(self.current, False, "kept")

    def note(self, decision: Decision) -> str:
        """Return the per-turn LLM note for ``decision``."""
        notes = self.config.reply_notes
        if decision.ask_choice:
            return notes["ask_choice"]
        if decision.language == "hi":
            return notes["hi_first"] if decision.first_switch else notes["hi"]
        return notes["en"]

    def _choice(self, text: str) -> str | None:
        words = set(normalize(text).split())
        for lang in LANGUAGES:
            if words & self.config.choice_words[lang]:
                return lang
        return None

    def _set(self, language: str, reason: str) -> Decision:
        if language == self.current:
            return Decision(language, False, reason)
        first_hindi = language == "hi" and not any(to == "hi" for _, to, _ in self.switches)
        self.switches.append((self.current, language, reason))
        self.current = language
        return Decision(language, True, reason, first_switch=first_hindi)


def make_replacer(
    replacements: dict[str, str],
) -> Callable[[AsyncIterable[str]], AsyncIterator[str]]:
    """Return a TTS text transform that swaps single characters, e.g. U+2011 to "-".

    Keys must be single characters, so a key can never be split across chunks.
    """
    for key in replacements:
        if len(key) != 1:
            raise LanguageConfigError(f"tts_replacements key must be one character: {key!r}")
    table = str.maketrans(replacements)

    async def transform(text: AsyncIterable[str]) -> AsyncIterator[str]:
        async for chunk in text:
            yield chunk.translate(table)

    return transform


async def peek_language(
    text: AsyncIterable[str], min_letters: int = 12
) -> tuple[str, AsyncIterator[str]]:
    """Read the start of a text stream, decide its script language, and replay it.

    Returns the language ("hi" or "en") and an iterator that yields the whole
    stream again, starting with the chunks that were read to decide.
    """
    iterator = text.__aiter__()
    head: list[str] = []
    letters = 0
    while letters < min_letters:
        try:
            chunk = await iterator.__anext__()
        except StopAsyncIteration:
            break
        head.append(chunk)
        letters += sum(1 for ch in chunk if ch.isalpha())
    language = script_language("".join(head))

    async def replay() -> AsyncIterator[str]:
        for chunk in head:
            yield chunk
        async for chunk in iterator:
            yield chunk

    return language, replay()
