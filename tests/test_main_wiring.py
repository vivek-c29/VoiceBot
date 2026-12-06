"""Offline tests for main.py builders. Constructing plugin objects makes no network calls."""

from __future__ import annotations

from livekit.agents import llm

from config.settings import Settings
from src import main


def test_fallback_adapter_wraps_both_llms(monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq")
    monkeypatch.setenv("GOOGLE_API_KEY", "fake-google")
    settings = Settings(
        scenario="presale", llm_provider="groq", llm_model="openai/gpt-oss-120b",
        llm_fallback_provider="google", llm_fallback_model="gemini-3.5-flash-lite",
    )
    built = main.build_llm(settings)
    assert isinstance(built, llm.FallbackAdapter)


def test_single_llm_without_fallback(monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq")
    built = main.build_llm(Settings(scenario="presale", llm_provider="groq"))
    assert not isinstance(built, llm.FallbackAdapter)


def test_noise_cancellation_modes() -> None:
    assert main.build_noise_cancellation("off") is None
    assert main.build_noise_cancellation("nc") is not None
    assert main.build_noise_cancellation("bvc") is not None
