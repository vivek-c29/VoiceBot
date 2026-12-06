"""Offline tests for robustness config, the unclear-audio check and no-speech reprompts."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from src.robustness import (
    NoSpeechWatcher,
    RobustnessConfigError,
    is_unclear,
    load_robustness_config,
)


def test_config_loads_with_zero_cost_noise_cancellation() -> None:
    cfg = load_robustness_config()
    assert cfg.noise_cancellation == "nc"  # Krisp NC: no extra cost; BVC may use plan minutes
    assert cfg.max_no_speech_reprompts >= 1 and cfg.no_speech_timeout_s > 0


def test_phrases_exist_in_both_scripts() -> None:
    cfg = load_robustness_config()
    for key in cfg.phrases:
        hi = cfg.phrase(key, "hi", 0)
        assert any("ऀ" <= ch <= "ॿ" for ch in hi), key
        assert not any("a" <= ch.lower() <= "z" for ch in hi), hi
        assert cfg.phrase(key, "fr", 0) == cfg.phrase(key, "en", 0)


def test_phrase_index_is_clamped_and_rotation_works() -> None:
    cfg = load_robustness_config()
    assert cfg.phrase("no_speech", "en", 99) == cfg.phrases["no_speech"]["en"][-1]
    first, second = cfg.phrase("unclear_audio", "en"), cfg.phrase("unclear_audio", "en")
    assert first != second


def test_bad_noise_mode_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "r.yaml"
    path.write_text("noise_cancellation: loud\n", encoding="utf-8")
    with pytest.raises(RobustnessConfigError):
        load_robustness_config(path)


@pytest.mark.parametrize(
    ("text", "confidence", "expected"),
    [
        ("uh hmm", 0.2, True),
        ("price", 0.3, True),
        ("I want to know about your booking feature please", 0.2, False),  # long: pass on
        ("price", 0.9, False),
        ("price", None, False),  # no confidence never counts as unclear
    ],
)
def test_is_unclear(text: str, confidence: float | None, expected: bool) -> None:
    assert is_unclear(text, confidence, load_robustness_config()) is expected


class Recorder:
    def __init__(self) -> None:
        self.said: list[str] = []
        self.ended = False
        self.events: list[str] = []

    async def say(self, text: str) -> None:
        self.said.append(text)

    async def end(self) -> None:
        self.ended = True


async def no_sleep(_: float) -> None:
    await asyncio.sleep(0)


async def test_silence_reprompts_then_says_goodbye_and_ends() -> None:
    cfg = load_robustness_config()
    rec = Recorder()
    watcher = NoSpeechWatcher(cfg, rec.say, rec.end, lambda: "en", rec.events.append, sleep=no_sleep)
    watcher.on_user_state("away")
    for _ in range(20):
        await asyncio.sleep(0)
    assert rec.said[: cfg.max_no_speech_reprompts] == cfg.phrases["no_speech"]["en"][: cfg.max_no_speech_reprompts]
    assert rec.said[-1] == cfg.phrases["goodbye_no_speech"]["en"][0]
    assert rec.ended
    assert rec.events.count("no_speech_reprompt") == cfg.max_no_speech_reprompts
    assert rec.events[-1] == "no_speech_hangup"


async def test_speaking_cancels_the_reprompts() -> None:
    cfg = load_robustness_config()
    rec = Recorder()
    gate = asyncio.Event()

    async def wait_forever(_: float) -> None:
        await gate.wait()

    watcher = NoSpeechWatcher(cfg, rec.say, rec.end, lambda: "hi", sleep=wait_forever)
    watcher.on_user_state("away")
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert rec.said == [cfg.phrases["no_speech"]["hi"][0]]
    watcher.on_user_state("speaking")
    await asyncio.sleep(0)
    assert not watcher.active and not rec.ended
    await watcher.aclose()


async def test_say_failure_does_not_crash() -> None:
    cfg = load_robustness_config()

    async def broken_say(_: str) -> None:
        raise RuntimeError("tts down")

    async def end() -> None:
        raise AssertionError("must not end the call after a failed reprompt")

    watcher = NoSpeechWatcher(cfg, broken_say, end, lambda: "en", sleep=no_sleep)
    watcher.on_user_state("away")
    for _ in range(5):
        await asyncio.sleep(0)
    assert not watcher.active
