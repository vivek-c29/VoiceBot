"""Scope guard: keyword check on the caller's words, before the LLM (PLAN.md, decision 1).

Pure logic with no provider calls, so it is fully unit-tested offline. Keyword
lists are in ``config/scope_keywords.yaml``; triggers and every fixed reply are
in ``config/escalation.yaml``.

``ScopeGuard.check`` returns one of four actions:

- ``escalate``: abuse, a request for a human, legal, privacy or complaint. A
  fixed polite reply is spoken and the LLM is skipped.
- ``block``: a clear out-of-scope request (pricing, competitors, timelines,
  contracts, closing a sale). Fixed reply, LLM skipped.
- ``steer``: an unclear hint. The LLM still answers, with a one-turn note.
- ``none``: nothing found.

Abuse is handled in two steps: a calm redirect first, then an offer to end the
call. The bot never argues and never hangs up by itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from string import Template
from typing import Any

import yaml

from config.settings import CONFIG_DIR
from src.language import normalize

# Order matters: the first escalation category that matches wins.
ESCALATION_ORDER = ("abuse", "human", "legal", "privacy", "complaint")
# Order matters: the first scope category with a block match wins.
SCOPE_ORDER = ("pricing", "sale", "contract", "competitor", "timeline", "injection")
LANGUAGES = ("en", "hi")
# A money word can be this many words away from an ambiguous word and still count.
CONTEXT_WINDOW = 6


class ScopeConfigError(ValueError):
    """Raised when a scope or escalation config file is missing or invalid."""


Pattern = tuple[str, ...]


def compile_pattern(text: str) -> Pattern:
    """Turn a phrase such as ``"go live"`` or ``"pric*"`` into a tuple of words.

    The phrase is normalised the same way as the caller's text. A trailing
    ``*`` is kept on a word and means "any ending".
    """
    words: list[str] = []
    for raw in str(text).split():
        star = raw.endswith("*")
        for part in normalize(raw.rstrip("*")).split():
            words.append(part)
        if star and words:
            words[-1] += "*"
    if not words:
        raise ScopeConfigError(f"empty pattern: {text!r}")
    return tuple(words)


def _word_matches(pattern_word: str, token: str) -> bool:
    if pattern_word.endswith("*"):
        return token.startswith(pattern_word[:-1])
    return token == pattern_word


def find_matches(patterns: list[Pattern], tokens: list[str]) -> list[tuple[str, int]]:
    """Return ``(pattern text, start index)`` for every pattern found in ``tokens``."""
    found: list[tuple[str, int]] = []
    for pattern in patterns:
        size = len(pattern)
        for start in range(len(tokens) - size + 1):
            if all(_word_matches(pattern[i], tokens[start + i]) for i in range(size)):
                found.append((" ".join(pattern), start))
                break
    return found


@dataclass(frozen=True)
class Category:
    """The compiled word lists of one out-of-scope category."""

    name: str
    block: list[Pattern]
    steer: list[Pattern]
    ambiguous: list[Pattern]
    context: list[Pattern]
    note: str


@dataclass(frozen=True)
class Verdict:
    """What the guard decided for one caller turn."""

    action: str  # "none" | "steer" | "block" | "escalate"
    category: str | None = None
    reply_key: str | None = None  # key of the canned reply to speak
    matches: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()  # LLM notes for a steer
    categories: tuple[str, ...] = ()  # every category that matched (for logs and topics)

    @property
    def skips_llm(self) -> bool:
        """True when a fixed reply is spoken and the LLM is not called."""
        return self.action in ("block", "escalate")


NONE = Verdict("none")


@dataclass
class ScopeGuard:
    """Checks each caller turn and chooses the fixed reply for the current language."""

    currency_symbols: tuple[str, ...]
    categories: dict[str, Category]
    triggers: dict[str, list[Pattern]]
    replies: dict[str, dict[str, list[str]]]
    company: str = ""
    company_hi: str = ""
    abuse_count: int = 0
    counts: dict[str, int] = field(default_factory=dict)
    _used: dict[tuple[str, str], int] = field(default_factory=dict)

    def fresh(self) -> ScopeGuard:
        """Return a copy with the same rules and zeroed per-call state (one per session)."""
        return ScopeGuard(
            currency_symbols=self.currency_symbols,
            categories=self.categories,
            triggers=self.triggers,
            replies=self.replies,
            company=self.company,
            company_hi=self.company_hi,
        )

    def check(self, text: str) -> Verdict:
        """Classify one caller turn. Updates the abuse counter and hit counts."""
        tokens = normalize(text).split()
        raw_symbols = [s for s in self.currency_symbols if s in text]
        if not tokens and not raw_symbols:
            return NONE

        for name in ESCALATION_ORDER:
            hits = find_matches(self.triggers.get(name, []), tokens)
            if not hits:
                continue
            key = name
            if name == "abuse":
                self.abuse_count += 1
                key = "abuse_first" if self.abuse_count == 1 else "abuse_repeat"
            return self._record(
                Verdict("escalate", name, key, tuple(m for m, _ in hits), categories=(name,))
            )

        blocked: list[str] = []
        matches: list[str] = []
        steered: list[str] = []
        notes: list[str] = []
        for name in SCOPE_ORDER:
            cat = self.categories[name]
            block_hits = find_matches(cat.block, tokens)
            if name == "pricing" and raw_symbols:
                block_hits = block_hits + [(s, -1) for s in raw_symbols]
            ambiguous_hits = find_matches(cat.ambiguous, tokens)
            if ambiguous_hits and cat.context and self._has_context(
                cat, tokens, [i for _, i in ambiguous_hits]
            ):
                block_hits = block_hits + ambiguous_hits
            if block_hits:
                blocked.append(name)
                matches.extend(m for m, _ in block_hits)
                continue
            steer_hits = find_matches(cat.steer, tokens) + ambiguous_hits
            if steer_hits:
                steered.append(name)
                matches.extend(m for m, _ in steer_hits)
                notes.append(cat.note)

        if blocked:
            return self._record(
                Verdict(
                    "block", blocked[0], blocked[0], tuple(matches),
                    categories=tuple(blocked) + tuple(steered),
                )
            )
        if steered:
            return self._record(
                Verdict(
                    "steer", steered[0], None, tuple(matches), tuple(notes),
                    categories=tuple(steered),
                )
            )
        return NONE

    def reply(self, verdict: Verdict, language: str) -> str:
        """Return the fixed reply for a block or escalate ``verdict`` in ``language``.

        Variants for the same reply are used in turn.
        """
        if verdict.reply_key is None:
            raise ValueError("verdict has no fixed reply")
        lang = language if language in LANGUAGES else "en"
        variants = self.replies[verdict.reply_key][lang]
        index = self._used.get((verdict.reply_key, lang), 0)
        self._used[(verdict.reply_key, lang)] = index + 1
        return Template(variants[index % len(variants)]).safe_substitute(
            company=self.company, company_hi=self.company_hi
        )

    def _has_context(self, cat: Category, tokens: list[str], starts: list[int]) -> bool:
        for _, ctx_start in find_matches(cat.context, tokens):
            if any(abs(ctx_start - s) <= CONTEXT_WINDOW for s in starts):
                return True
        return False

    def _record(self, verdict: Verdict) -> Verdict:
        key = f"{verdict.action}:{verdict.category}"
        self.counts[key] = self.counts.get(key, 0) + 1
        return verdict


def load_scope_guard(
    company: str,
    company_hi: str,
    config_dir: Path | None = None,
) -> ScopeGuard:
    """Load ``scope_keywords.yaml`` and ``escalation.yaml`` and build a guard.

    Raises:
        ScopeConfigError: if a file or section is missing, or a reply is missing
            for a category or language.
    """
    base = config_dir or CONFIG_DIR
    keywords = _read(base / "scope_keywords.yaml")
    escalation = _read(base / "escalation.yaml")

    raw_categories = keywords.get("categories") or {}
    categories: dict[str, Category] = {}
    for name in SCOPE_ORDER:
        if name not in raw_categories:
            raise ScopeConfigError(f"scope_keywords.yaml is missing category {name!r}")
        raw = raw_categories[name]
        categories[name] = Category(
            name=name,
            block=_patterns(raw.get("block")),
            steer=_patterns(raw.get("steer")),
            ambiguous=_patterns(raw.get("ambiguous")),
            context=_patterns(raw.get("context")),
            note=" ".join(str(raw.get("note", "")).split()),
        )

    raw_triggers = escalation.get("triggers") or {}
    triggers = {name: _patterns(raw_triggers.get(name)) for name in ESCALATION_ORDER}

    replies: dict[str, dict[str, list[str]]] = {}
    sections = (
        (("escalation_replies", ESCALATION_ORDER[1:] + ("abuse_first", "abuse_repeat"))),
        (("redirects", SCOPE_ORDER)),
    )
    for section, names in sections:
        raw_section = escalation.get(section) or {}
        for name in names:
            per_language = raw_section.get(name) or {}
            for lang in LANGUAGES:
                variants = per_language.get(lang)
                if not variants:
                    raise ScopeConfigError(f"escalation.yaml {section}.{name}.{lang} has no reply")
                replies.setdefault(name, {})[lang] = [str(v) for v in variants]

    return ScopeGuard(
        currency_symbols=tuple(keywords.get("currency_symbols") or ()),
        categories=categories,
        triggers=triggers,
        replies=replies,
        company=company,
        company_hi=company_hi,
    )


def _read(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ScopeConfigError(f"Missing config file: {path}")
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _patterns(items: list[Any] | None) -> list[Pattern]:
    return [compile_pattern(item) for item in (items or [])]
