"""Check that API keys are accepted, using free calls that use no credits.

Each check calls a read-only "list models/projects" endpoint. These do not
generate text, transcribe audio or synthesize speech, so they consume no
tokens, minutes or characters. Key values are never printed.

Sarvam and LiveKit have no free auth-only endpoint, so they are not checked
here; a first real voice test is the only way to verify them.

Run:  python scripts/check_keys.py [--models]
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent

CHECKS = {
    "GOOGLE_API_KEY": (
        "Gemini",
        "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
        lambda key: {"x-goog-api-key": key},
    ),
    "GROQ_API_KEY": (
        "Groq",
        "https://api.groq.com/openai/v1/models",
        lambda key: {"Authorization": f"Bearer {key}"},
    ),
    "DEEPGRAM_API_KEY": (
        "Deepgram",
        "https://api.deepgram.com/v1/projects",
        lambda key: {"Authorization": f"Token {key}"},
    ),
}


def check_one(env_name: str) -> bool:
    """Check one key and print a single OK/FAIL line. Returns True on success."""
    label, url, make_headers = CHECKS[env_name]
    raw = os.environ.get(env_name, "")
    key = raw.strip()
    if not key:
        print(f"SKIP  {label}: {env_name} is empty")
        return True
    if key != raw or key[0] in "\"'" or key[-1] in "\"'":
        print(f"WARN  {label}: {env_name} has spaces or quotes around it in .env")
    try:
        response = httpx.get(url, headers=make_headers(key.strip("\"'")), timeout=15)
    except httpx.HTTPError as exc:
        print(f"FAIL  {label}: network error ({type(exc).__name__})")
        return False
    if response.status_code == 200:
        print(f"OK    {label}: key accepted")
        return True
    print(f"FAIL  {label}: HTTP {response.status_code} (key rejected or no access)")
    return False


def list_gemini_models() -> None:
    """Print the Gemini model names that support streaming text (free call)."""
    key = os.environ.get("GOOGLE_API_KEY", "").strip().strip("\"'")
    response = httpx.get(
        "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
        headers={"x-goog-api-key": key},
        timeout=15,
    )
    if response.status_code != 200:
        print(f"Could not list models: HTTP {response.status_code}")
        return
    print("\nGemini models that can generate text:")
    for model in response.json().get("models", []):
        if "generateContent" in model.get("supportedGenerationMethods", []):
            print("  " + model["name"].removeprefix("models/"))


def main() -> int:
    """Run all key checks and return a process exit code (0 = none failed).

    Pass ``--models`` to also list the usable Gemini model names.
    """
    load_dotenv(ROOT_DIR / ".env")
    results = [check_one(name) for name in CHECKS]
    if "--models" in sys.argv:
        list_gemini_models()
    print("\nNote: Sarvam and LiveKit keys cannot be checked for free.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
