"""Offline tests for settings validation. No network, no credentials needed."""

from __future__ import annotations

import pytest

from config.settings import SettingsError, load_settings, missing_keys

FULL_ENV = {
    "LIVEKIT_URL": "wss://example.livekit.cloud",
    "LIVEKIT_API_KEY": "k",
    "LIVEKIT_API_SECRET": "s",
    "DEEPGRAM_API_KEY": "d",
    "SARVAM_API_KEY": "sv",
    "GOOGLE_API_KEY": "g",
}


def test_complete_env_has_no_missing_keys() -> None:
    assert missing_keys(FULL_ENV) == []


def test_missing_required_key_is_reported_by_name() -> None:
    env = {k: v for k, v in FULL_ENV.items() if k != "DEEPGRAM_API_KEY"}
    assert missing_keys(env) == ["DEEPGRAM_API_KEY"]


def test_blank_value_counts_as_missing() -> None:
    env = dict(FULL_ENV, SARVAM_API_KEY="   ")
    assert "SARVAM_API_KEY" in missing_keys(env)


def test_llm_key_must_match_chosen_provider() -> None:
    env = dict(FULL_ENV, LLM_PROVIDER="groq")  # only GOOGLE_API_KEY is set
    assert missing_keys(env) == ["GROQ_API_KEY"]


def test_unknown_llm_provider_is_rejected() -> None:
    env = dict(FULL_ENV, LLM_PROVIDER="nope")
    assert any(m.startswith("LLM_PROVIDER") for m in missing_keys(env))


def test_load_settings_rejects_bad_scenario(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    for key, value in FULL_ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("SCENARIO", "banking")
    with pytest.raises(SettingsError):
        load_settings(env_file=tmp_path / "missing.env")


def test_load_settings_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    for key, value in FULL_ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("SCENARIO", raising=False)
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    settings = load_settings(env_file=tmp_path / "missing.env")
    assert settings.scenario == "presale"
    assert settings.llm_provider == "google"
