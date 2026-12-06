"""Robustness helpers: unclear-audio check, no-speech reprompts and fixed phrases.

Settings and phrases live in ``config/robustness.yaml``. Pure logic plus one
small asyncio watcher; everything is tested offline with fakes.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from config.settings import CONFIG_DIR

logger = logging.getLogger("voicebot.robustness")

LANGUAGES = ("en", "hi")
PHRASE_KEYS = ("no_speech", "goodbye_no_speech", "unclear_audio", "provider_error")
NOISE_MODES = ("nc", "bvc", "off")


class RobustnessConfigError(ValueError):
    """Raised when ``config/robustness.yaml`` is missing or invalid."""


@dataclass
class RobustnessConfig:
    """Thresholds and fixed phrases for error and silence handling."""

    noise_cancellation: str
    no_speech_timeout_s: float
    max_no_speech_reprompts: int
    min_transcript_confidence: float
    unclear_max_words: int
    phrases: dict[str, dict[str, list[str]]]
    _used: dict[tuple[str, str], int] = field(default_factory=dict)

    def phrase(self, key: str, language: str, index: int | None = None) -> str:
        """Return a phrase in ``language`` (English fallback).

        With ``index`` the variant is chosen directly (clamped to the last one);
        without it the variants are used in turn.
        """
        lang = language if language in LANGUAGES else "en"
        variants = self.phrases[key][lang]
        if index is None:
            index = self._used.get((key, lang), 0)
            self._used[(key, lang)] = index + 1
            return variants[index % len(variants)]
        return variants[min(index, len(variants) - 1)]


def load_robustness_config(path: Path | None = None) -> RobustnessConfig:
    """Load and validate ``config/robustness.yaml``."""
    path = path or CONFIG_DIR / "robustness.yaml"
    if not path.is_file():
        raise RobustnessConfigError(f"Missing robustness config: {path}")
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    mode = str(raw.get("noise_cancellation", "nc")).lower()
    if mode not in NOISE_MODES:
        raise RobustnessConfigError(f"noise_cancellation must be one of {NOISE_MODES}")
    phrases: dict[str, dict[str, list[str]]] = {}
    for key in PHRASE_KEYS:
        per_lang = (raw.get("phrases") or {}).get(key) or {}
        for lang in LANGUAGES:
            variants = per_lang.get(lang)
            if not variants:
                raise RobustnessConfigError(f"robustness.yaml phrases.{key}.{lang} is empty")
            phrases.setdefault(key, {})[lang] = [str(v) for v in variants]
    return RobustnessConfig(
        noise_cancellation=mode,
        no_speech_timeout_s=float(raw.get("no_speech_timeout_s", 12)),
        max_no_speech_reprompts=int(raw.get("max_no_speech_reprompts", 2)),
        min_transcript_confidence=float(raw.get("min_transcript_confidence", 0.35)),
        unclear_max_words=int(raw.get("unclear_max_words", 4)),
        phrases=phrases,
    )


def is_unclear(text: str, confidence: float | None, config: RobustnessConfig) -> bool:
    """True for a short turn whose STT confidence is below the threshold.

    Longer turns are always passed on: a low confidence on a long sentence
    usually still carries the meaning, and refusing it would annoy the caller.
    A missing confidence never counts as unclear.
    """
    if confidence is None:
        return False
    return confidence < config.min_transcript_confidence and len(text.split()) <= config.unclear_max_words


class NoSpeechWatcher:
    """Asks "are you still there?" when the caller goes silent, then ends the call.

    Driven by LiveKit's ``user_state_changed`` event: "away" starts the
    reprompts, "speaking" cancels them and resets the count.
    """

    def __init__(
        self,
        config: RobustnessConfig,
        say: Callable[[str], Awaitable[None]],
        end_call: Callable[[], Awaitable[None]],
        language: Callable[[], str],
        on_event: Callable[[str], None] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._config = config
        self._say = say
        self._end_call = end_call
        self._language = language
        self._on_event = on_event or (lambda _kind: None)
        self._sleep = sleep
        self._task: asyncio.Task[None] | None = None

    @property
    def active(self) -> bool:
        """True while reprompting."""
        return self._task is not None and not self._task.done()

    def on_user_state(self, new_state: str) -> None:
        """Feed a new LiveKit user state ("speaking", "listening" or "away")."""
        if new_state == "away" and not self.active:
            self._task = asyncio.create_task(self._run())
        elif new_state == "speaking" and self.active:
            assert self._task is not None
            self._task.cancel()
            self._task = None

    async def aclose(self) -> None:
        """Stop any reprompt in progress."""
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            # return_exceptions keeps the inner task's cancellation or error from
            # raising here, while a cancellation of the caller still propagates.
            await asyncio.gather(task, return_exceptions=True)

    async def _run(self) -> None:
        try:
            for attempt in range(self._config.max_no_speech_reprompts):
                logger.info("no speech: reprompt %d", attempt + 1)
                self._on_event("no_speech_reprompt")
                await self._say(self._config.phrase("no_speech", self._language(), attempt))
                await self._sleep(self._config.no_speech_timeout_s)
            logger.info("no speech after %d reprompts: ending the call", self._config.max_no_speech_reprompts)
            self._on_event("no_speech_hangup")
            await self._say(self._config.phrase("goodbye_no_speech", self._language(), 0))
            await self._end_call()
        except asyncio.CancelledError:
            raise
        except Exception:  # never let a reprompt failure crash the agent
            logger.exception("no-speech reprompt failed")
