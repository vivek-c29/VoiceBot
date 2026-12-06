"""Offline environment check. Makes NO network calls and uses NO API credits.

Verifies that the Python version is supported, that the LiveKit packages
import, and that every required setting is present (names only, never values).

Run:  python scripts/check_env.py
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
warnings.filterwarnings("ignore", category=DeprecationWarning)

from dotenv import load_dotenv  # noqa: E402

from config.settings import ROOT_DIR, missing_keys  # noqa: E402


def main() -> int:
    """Run all checks and return a process exit code (0 = all passed)."""
    ok = True

    version = sys.version_info
    print(f"Python {version.major}.{version.minor}.{version.micro}")
    if version < (3, 10):
        print("FAIL  Python 3.10 or newer is required")
        ok = False

    try:
        from livekit.agents import Agent, AgentSession  # noqa: F401
        from livekit.plugins import deepgram, google, groq, sarvam, silero  # noqa: F401

        print("OK    LiveKit agents and plugins import")
    except Exception as exc:  # noqa: BLE001 - report any import failure
        print(f"FAIL  import error: {type(exc).__name__}: {exc}")
        ok = False

    load_dotenv(ROOT_DIR / ".env")
    missing = missing_keys()
    if missing:
        print("FAIL  missing settings: " + ", ".join(missing))
        ok = False
    else:
        print("OK    all required settings are present")

    print("\nAll checks passed." if ok else "\nSome checks failed.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
