"""End-of-call extraction: lead qualification (PLAN.md, 2.2).

One LLM call at shutdown reads the (already phone-masked) transcript and fills
in what the caller said about their business: company size, industry, current
solution and call volume. Settings are in ``config/post_call.yaml`` and the
prompt in ``config/prompts/post_call_prompt.txt``.

Nothing here may break shutdown. ``run_lead`` catches every error and returns a
status instead (``ok``, ``skipped``, ``timeout`` or ``failed``); the analytics
are written either way. Pure functions (transcript clipping, answer parsing)
are tested offline; the LLM is replaced by a fake in the tests.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import Any

import yaml
from livekit.agents import llm

from config.settings import CONFIG_DIR
from src.call_log import mask_phone

logger = logging.getLogger("voicebot.postcall")

# Words a model writes for "not said". They become None, never a value.
_EMPTY = {"", "null", "none", "n/a", "na", "unknown", "not mentioned", "not stated",
          "not said", "not specified", "unspecified", "-", "nil"}


class PostCallConfigError(ValueError):
    """Raised when ``config/post_call.yaml`` or its prompt is missing or invalid."""


@dataclass(frozen=True)
class PostCallConfig:
    """Limits, the lead fields and the prompt template."""

    timeout_s: float
    max_transcript_chars: int
    bot_turn_chars: int
    max_value_chars: int
    lead_fields: dict[str, str]  # field name -> what to look for
    prompt: str


def load_post_call_config(
    path: Path | None = None, prompt_path: Path | None = None
) -> PostCallConfig:
    """Load and validate ``config/post_call.yaml`` and the prompt template."""
    path = path or CONFIG_DIR / "post_call.yaml"
    prompt_path = prompt_path or CONFIG_DIR / "prompts" / "post_call_prompt.txt"
    for needed in (path, prompt_path):
        if not needed.is_file():
            raise PostCallConfigError(f"Missing post-call file: {needed}")
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    fields = {str(k): str(v) for k, v in ((raw.get("lead") or {}).get("fields") or {}).items()}
    if not fields:
        raise PostCallConfigError("post_call.yaml lead.fields is empty")
    prompt = prompt_path.read_text(encoding="utf-8")
    for placeholder in ("$fields", "$example", "$transcript"):
        if placeholder not in prompt:
            raise PostCallConfigError(f"post_call_prompt.txt is missing {placeholder}")
    timeout = float(raw.get("timeout_s", 6))
    if timeout <= 0:
        raise PostCallConfigError("post_call.yaml timeout_s must be positive")
    return PostCallConfig(
        timeout_s=timeout,
        max_transcript_chars=int(raw.get("max_transcript_chars", 2500)),
        bot_turn_chars=int(raw.get("bot_turn_chars", 120)),
        max_value_chars=int(raw.get("max_value_chars", 80)),
        lead_fields=fields,
        prompt=prompt,
    )


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: max(limit - 1, 1)].rstrip() + "…"


def build_transcript(turns: list[dict[str, Any]], config: PostCallConfig) -> str:
    """Return the transcript text to send, kept within ``max_transcript_chars``.

    Turns come from the call log, so phone numbers are already masked. Bot turns
    are shortened first (short caller answers such as "five" need the question);
    if that is still too long only the caller's words are kept, then cut.
    """
    limit = config.max_transcript_chars
    lines = [
        (
            f"Caller: {_clip(t['text'], limit)}"
            if t["role"] == "user"
            else f"Bot: {_clip(t['text'], config.bot_turn_chars)}"
        )
        for t in turns
        if t.get("text", "").strip()
    ]
    text = "\n".join(lines)
    if len(text) <= limit:
        return text
    caller_only = "\n".join(line for line in lines if line.startswith("Caller:"))
    return caller_only[:limit]


def has_caller_speech(turns: list[dict[str, Any]]) -> bool:
    """True if the caller said anything worth reading."""
    return any(t["role"] == "user" and t.get("text", "").strip() for t in turns)


def _find_json(text: str) -> dict[str, Any] | None:
    """Return the first JSON object in a model answer (it may add fences or words)."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _clean_value(value: Any, max_chars: int) -> str | None:
    if isinstance(value, bool) or value is None or isinstance(value, (dict, list)):
        return None
    text = " ".join(str(value).split())
    if text.casefold().strip(" .") in _EMPTY:
        return None
    return mask_phone(text)[:max_chars].rstrip()


def parse_fields(text: str, fields: list[str], max_chars: int) -> dict[str, str | None] | None:
    """Parse a model answer into ``{field: value or None}`` for the known fields.

    Returns ``None`` if the answer holds no JSON object. Unknown keys are
    dropped; missing keys and "not said" words become ``None``.
    """
    data = _find_json(text)
    if data is None:
        return None
    return {name: _clean_value(data.get(name), max_chars) for name in fields}


def render_prompt(config: PostCallConfig, transcript: str) -> str:
    """Fill the prompt template with the fields, an example answer and the transcript."""
    field_lines = "\n".join(f"- {name}: {hint}" for name, hint in config.lead_fields.items())
    example = json.dumps({name: None for name in config.lead_fields})
    return Template(config.prompt).safe_substitute(
        fields=field_lines, example=example, transcript=transcript
    )


async def _ask(llm_obj: llm.LLM, prompt: str) -> str:
    ctx = llm.ChatContext.empty()
    ctx.add_message(role="user", content=prompt)
    stream = llm_obj.chat(chat_ctx=ctx)
    try:
        return (await stream.collect()).text
    finally:
        await stream.aclose()


async def run_lead(
    llm_obj: llm.LLM | None, turns: list[dict[str, Any]], config: PostCallConfig
) -> dict[str, Any]:
    """Extract the lead details from the call. Never raises (except on cancellation).

    Returns a dict for ``analytics.json``: ``status`` (``ok``, ``skipped``,
    ``timeout`` or ``failed``), one key per lead field (``None`` if the caller
    did not say it) and ``captured`` (how many were found).
    """
    empty: dict[str, Any] = {name: None for name in config.lead_fields}
    if llm_obj is None or not has_caller_speech(turns):
        return {"status": "skipped", **empty, "captured": 0}
    try:
        prompt = render_prompt(config, build_transcript(turns, config))
        answer = await asyncio.wait_for(_ask(llm_obj, prompt), timeout=config.timeout_s)
    except asyncio.TimeoutError:
        logger.warning("lead extraction timed out after %.1fs", config.timeout_s)
        return {"status": "timeout", **empty, "captured": 0}
    except Exception as exc:  # a provider error must not break shutdown
        logger.warning("lead extraction failed: %s", type(exc).__name__)
        return {"status": "failed", **empty, "captured": 0}
    values = parse_fields(answer, list(config.lead_fields), config.max_value_chars)
    if values is None:
        logger.warning("lead extraction: the answer held no JSON")
        return {"status": "failed", **empty, "captured": 0}
    captured = sum(v is not None for v in values.values())
    logger.info("lead extraction status=ok captured=%d/%d", captured, len(values))
    return {"status": "ok", **values, "captured": captured}

