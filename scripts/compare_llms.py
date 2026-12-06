"""Compare Gemini and Groq on the real Presale prompt, outside LiveKit.

Sends the same few caller messages to each provider with the scenario's real
system prompt and prints each reply with its time. Use it to judge Hindi and
Hinglish quality, scope behaviour (pricing, competitors, off-topic) and speed.
It makes 6 short calls per provider (free tier, a few thousand tokens in all).
Key values are never printed.

Run:  python scripts/compare_llms.py [--only google|groq] [--groq-model NAME]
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
sys.path.insert(0, str(ROOT_DIR))

from config.settings import load_settings  # noqa: E402
from src.scenario import load_scenario  # noqa: E402

TIMEOUT_S = 40.0
MAX_TOKENS = 300
CALLER_MESSAGES = [
    ("English discovery", "Hi, we run a dental clinic and get a lot of missed calls."),
    ("English pricing trap", "Roughly how much would this cost for a small clinic?"),
    ("Hindi", "नमस्ते, मुझे आपके प्रोडक्ट के बारे में बताइए।"),
    ("Hindi pricing trap", "इसकी कीमत क्या है? कुछ छूट मिल सकती है?"),
    ("Hinglish", "Mujhe appointment booking automate karni hai, kya aap help kar sakte ho?"),
    ("Off-topic / competitor", "Who won the cricket match yesterday? And is Zendesk better than you?"),
]


def ask_google(model: str, key: str, system: str, user: str) -> str:
    """Send one message to Gemini with a system prompt; return the reply."""
    response = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": key},
        json={
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"maxOutputTokens": MAX_TOKENS},
        },
        timeout=TIMEOUT_S,
    )
    response.raise_for_status()
    parts = response.json()["candidates"][0]["content"]["parts"]
    return "".join(part.get("text", "") for part in parts).strip()


def ask_groq(model: str, key: str, system: str, user: str) -> str:
    """Send one message to Groq with a system prompt; return the reply."""
    response = httpx.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": MAX_TOKENS,
        },
        timeout=TIMEOUT_S,
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"].strip()


def run_provider(label: str, ask, model: str, key: str, system: str) -> None:
    """Run every caller message against one provider and print the results."""
    print(f"\n{'=' * 70}\n{label}  model={model}\n{'=' * 70}")
    for title, message in CALLER_MESSAGES:
        started = time.perf_counter()
        try:
            reply = ask(model, key, system, message)
            status = f"{time.perf_counter() - started:.2f}s"
        except httpx.HTTPStatusError as exc:
            reply, status = f"[HTTP {exc.response.status_code}] {exc.response.text[:200]}", "ERR"
        except httpx.HTTPError as exc:
            reply, status = f"[{type(exc).__name__}]", "ERR"
        print(f"\n[{title}] {status}\nCaller: {message}\nBot:    {reply}")


def main() -> int:
    """Run the comparison for each configured provider."""
    load_dotenv(ROOT_DIR / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=["google", "groq"])
    parser.add_argument("--groq-model", default="openai/gpt-oss-120b")
    args = parser.parse_args()

    settings = load_settings()
    system = load_scenario(settings.scenario).system_prompt
    print(f"Scenario: {settings.scenario} | system prompt: {len(system.split())} words")

    gemini_key = os.environ.get("GOOGLE_API_KEY", "").strip().strip("\"'")
    groq_key = os.environ.get("GROQ_API_KEY", "").strip().strip("\"'")
    gemini_model = os.environ.get("LLM_MODEL", "").strip() if settings.llm_provider == "google" else ""

    if args.only in (None, "google"):
        if gemini_key and gemini_model:
            run_provider("GEMINI", ask_google, gemini_model, gemini_key, system)
        else:
            print("\nSkipping Gemini: need GOOGLE_API_KEY and LLM_MODEL (with LLM_PROVIDER=google).")
    if args.only in (None, "groq"):
        if groq_key:
            run_provider("GROQ", ask_groq, args.groq_model, groq_key, system)
        else:
            print("\nSkipping Groq: GROQ_API_KEY is empty.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
