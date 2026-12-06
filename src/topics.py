"""Deterministic topic tagging for call analytics (PLAN.md, decision 7).

Each caller turn gets exactly one topic from ``config/topics.yaml``. A scope
guard hit tags itself (for example ``pricing_request``); otherwise the first
topic in config order with a matching keyword wins; otherwise the turn is
``unclassified``. Pure logic, tested offline.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from config.settings import CONFIG_DIR
from src.language import normalize
from src.scope_guard import Pattern, Verdict, compile_pattern, find_matches

UNCLASSIFIED = "unclassified"


class TopicConfigError(ValueError):
    """Raised when ``config/topics.yaml`` is missing or invalid."""


@dataclass(frozen=True)
class TopicTagger:
    """Assigns one topic to each caller turn."""

    topics: tuple[tuple[str, tuple[Pattern, ...]], ...]
    scope_topics: dict[str, str]

    def tag(self, text: str, verdict: Verdict | None = None) -> str:
        """Return the topic for one caller turn."""
        if verdict is not None and verdict.action != "none" and verdict.category:
            return self.scope_topics.get(verdict.category, verdict.category)
        tokens = normalize(text).split()
        for name, patterns in self.topics:
            if find_matches(list(patterns), tokens):
                return name
        return UNCLASSIFIED

    @property
    def names(self) -> list[str]:
        """Every topic name this tagger can return."""
        names = [name for name, _ in self.topics]
        names += [t for t in dict.fromkeys(self.scope_topics.values()) if t not in names]
        return names + [UNCLASSIFIED]


def load_topic_tagger(path: Path | None = None) -> TopicTagger:
    """Load the topic taxonomy (``config/topics.yaml`` by default)."""
    path = path or CONFIG_DIR / "topics.yaml"
    if not path.is_file():
        raise TopicConfigError(f"Missing topic config: {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if "topics" not in raw or "scope_topics" not in raw:
        raise TopicConfigError(f"{path.name} needs 'topics' and 'scope_topics'")
    topics = tuple(
        (str(name), tuple(compile_pattern(p) for p in (patterns or [])))
        for name, patterns in raw["topics"].items()
    )
    return TopicTagger(topics=topics, scope_topics={str(k): str(v) for k, v in raw["scope_topics"].items()})
