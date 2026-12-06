"""Send ONE tiny prompt to the configured LLM, outside LiveKit, and time it.

Use this to tell a provider/network problem apart from a LiveKit problem.
It costs about 20 tokens (free tier). Key values are never printed.

Run:  python scripts/test_llm.py [--provider google|groq] [--model NAME]
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
PROMPT = "Say hello in five words."
TIMEOUT_S = 30.0
DEFAULT_MODELS = {"groq": "openai/gpt-oss-120b"}


def call_google(model: str, key: str) -> str:
    """Call Gemini's generateContent endpoint and return the reply text."""
    response = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": key},
        json={
            "contents": [{"parts": [{"text": PROMPT}]}],
            "generationConfig": {"maxOutputTokens": 30},
        },
        timeout=TIMEOUT_S,
    )
    response.raise_for_status()
    parts = response.json()["candidates"][0]["content"]["parts"]
    return "".join(part.get("text", "") for part in parts).strip()


def call_groq(model: str, key: str) -> str:
    """Call Groq's chat completions endpoint and return the reply text."""
    response = httpx.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={
            "model": model,
            "messages": [{"role": "user", "content": PROMPT}],
            "max_tokens": 30,
        },
        timeout=TIMEOUT_S,
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"].strip()


def main() -> int:
    """Run the single timed call and print the outcome."""
    load_dotenv(ROOT_DIR / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["google", "groq"])
    parser.add_argument("--model")
    args = parser.parse_args()

    configured = os.environ.get("LLM_PROVIDER", "google").strip().lower()
    provider = args.provider or configured
    # LLM_MODEL belongs to the configured provider only; another provider
    # needs --model or falls back to its own default.
    env_model = os.environ.get("LLM_MODEL", "").strip() if provider == configured else ""
    model = args.model or env_model or DEFAULT_MODELS.get(provider)
    key_name = {"google": "GOOGLE_API_KEY", "groq": "GROQ_API_KEY"}[provider]
    key = os.environ.get(key_name, "").strip().strip("\"'")
    if not key or not model:
        print(f"FAIL  need {key_name} and a model (set LLM_MODEL or pass --model)")
        return 1

    call = call_google if provider == "google" else call_groq
    print(f"Calling {provider} / {model} (timeout {TIMEOUT_S:.0f}s) ...")
    started = time.perf_counter()
    try:
        reply = call(model, key)
    except httpx.TimeoutException:
        print(f"FAIL  timed out after {time.perf_counter() - started:.1f}s (no response)")
        return 1
    except httpx.HTTPStatusError as exc:
        print(f"FAIL  HTTP {exc.response.status_code} after {time.perf_counter() - started:.1f}s")
        print(exc.response.text[:300])
        return 1
    except httpx.HTTPError as exc:
        print(f"FAIL  network error: {type(exc).__name__}")
        return 1

    print(f"OK    {time.perf_counter() - started:.2f}s  reply: {reply!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
