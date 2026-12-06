"""Central settings loader.

Reads configuration from environment variables (optionally via a local
``.env`` file) and validates it. Secret values are never logged or printed.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT_DIR / "config"
LOGS_DIR = ROOT_DIR / "logs"

REQUIRED_KEYS = (
    "LIVEKIT_URL",
    "LIVEKIT_API_KEY",
    "LIVEKIT_API_SECRET",
    "DEEPGRAM_API_KEY",
    "SARVAM_API_KEY",
)
LLM_KEYS = {"google": "GOOGLE_API_KEY", "groq": "GROQ_API_KEY"}
VALID_SCENARIOS = ("presale", "sales", "marketing")


class SettingsError(ValueError):
    """Raised when required configuration is missing or invalid."""


@dataclass(frozen=True)
class Settings:
    """Validated runtime settings. Secrets live in the environment, not here."""

    scenario: str
    llm_provider: str
    llm_model: str | None = None


def missing_keys(env: dict[str, str] | None = None) -> list[str]:
    """Return the names of required settings that are unset or empty.

    Only names are returned, never values. The LLM requirement is met when
    the key for the chosen ``LLM_PROVIDER`` is present.
    """
    env = dict(os.environ) if env is None else env
    missing = [key for key in REQUIRED_KEYS if not env.get(key, "").strip()]
    provider = env.get("LLM_PROVIDER", "google").strip().lower() or "google"
    llm_key = LLM_KEYS.get(provider)
    if llm_key is None:
        missing.append("LLM_PROVIDER (must be one of: " + ", ".join(LLM_KEYS) + ")")
    elif not env.get(llm_key, "").strip():
        missing.append(llm_key)
    return missing


def load_settings(env_file: Path | None = None) -> Settings:
    """Load ``.env`` (if present), validate, and return the settings.

    Raises:
        SettingsError: if a required key is missing or a value is invalid.
    """
    load_dotenv(env_file or ROOT_DIR / ".env")

    scenario = os.environ.get("SCENARIO", "presale").strip().lower() or "presale"
    if scenario not in VALID_SCENARIOS:
        raise SettingsError(
            f"SCENARIO must be one of {VALID_SCENARIOS}, got {scenario!r}"
        )

    missing = missing_keys()
    if missing:
        raise SettingsError("Missing required settings: " + ", ".join(missing))

    provider = os.environ.get("LLM_PROVIDER", "google").strip().lower() or "google"
    model = os.environ.get("LLM_MODEL", "").strip() or None
    return Settings(scenario=scenario, llm_provider=provider, llm_model=model)
