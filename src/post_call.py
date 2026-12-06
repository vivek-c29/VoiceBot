"""End-of-call extraction: lead qualification (2.2) and call summary (2.3).

ONE LLM call at shutdown reads the (already phone-masked) transcript and returns
the caller's business details (company size, industry, current solution, call
volume) and a short summary of the call. Settings are in
``config/post_call.yaml`` and the prompt in ``config/prompts/post_call_prompt.txt``.

The call outcome (``meeting_booked``, ``escalated`` or ``info_only``) is decided
from the call's events by ``call_log.decide_outcome``, never by the LLM, so it is
written even when the LLM fails; it is passed to the prompt as a fact.

Nothing here may break shutdown. ``run_post_call`` catches every error and
returns a status instead (``ok``, ``skipped``, ``timeout`` or ``failed``); the
analytics are written either way. Pure functions (transcript clipping, answer
parsing) are tested offline; the LLM is replaced by a fake in the tests.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import Any

import yaml
from livekit.agents import llm

from config.settings import CONFIG_DIR
from src.call_log import decide_outcome, mask_phone

logger = logging.getLogger("voicebot.postcall")

SUMMARY_KEY = "summary"
PLACEHOLDERS = ("$fields", "$example", "$transcript", "$outcome")
# Words a model writes for "not said". They become None, never a value.
_EMPTY = {"", "null", "none", "n/a", "na", "unknown", "not mentioned", "not stated",
          "not said", "not specified", "unspecified", "-", "nil"}
# The example in the prompt uses "line 1"...; a model that copies it has said nothing.
_PLACEHOLDER_LINE = re.compile(r"^(?:summary\s+)?line\s*\d+\.?$", re.IGNORECASE)


class PostCallConfigError(ValueError):
    """Raised when ``config/post_call.yaml`` or its prompt is missing or invalid."""


@dataclass(frozen=True)
class PostCallConfig:
    """Limits, the lead fields, the summary size and the prompt template."""

    timeout_s: float
    max_transcript_chars: int
    bot_turn_chars: int
    max_value_chars: int
    lead_fields: dict[str, str]  # field name -> what to look for
    summary_min_lines: int
    summary_max_lines: int
    summary_line_chars: int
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
    if SUMMARY_KEY in fields:
        raise PostCallConfigError(f"post_call.yaml lead.fields cannot use the name {SUMMARY_KEY!r}")
    prompt = prompt_path.read_text(encoding="utf-8")
    for placeholder in PLACEHOLDERS:
        if placeholder not in prompt:
            raise PostCallConfigError(f"post_call_prompt.txt is missing {placeholder}")
    timeout = float(raw.get("timeout_s", 6))
    if timeout <= 0:
        raise PostCallConfigError("post_call.yaml timeout_s must be positive")
    summary = raw.get("summary") or {}
    low, high = int(summary.get("min_lines", 3)), int(summary.get("max_lines", 5))
    if not 0 < low <= high:
        raise PostCallConfigError("post_call.yaml summary line limits are invalid")
    return PostCallConfig(
        timeout_s=timeout,
        max_transcript_chars=int(raw.get("max_transcript_chars", 2500)),
        bot_turn_chars=int(raw.get("bot_turn_chars", 120)),
        max_value_chars=int(raw.get("max_value_chars", 80)),
        lead_fields=fields,
        summary_min_lines=low,
        summary_max_lines=high,
        summary_line_chars=int(summary.get("max_line_chars", 160)),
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


def _fields_from(data: dict[str, Any], fields: list[str], max_chars: int) -> dict[str, str | None]:
    return {name: _clean_value(data.get(name), max_chars) for name in fields}


def parse_fields(text: str, fields: list[str], max_chars: int) -> dict[str, str | None] | None:
    """Parse a model answer into ``{field: value or None}`` for the known fields.

    Returns ``None`` if the answer holds no JSON object. Unknown keys are
    dropped; missing keys and "not said" words become ``None``.
    """
    data = _find_json(text)
    return None if data is None else _fields_from(data, fields, max_chars)


def _summary_from(data: dict[str, Any], config: PostCallConfig) -> list[str] | None:
    """Clean the ``summary`` entry into 1..max_lines masked lines, or ``None``."""
    raw = data.get(SUMMARY_KEY)
    if isinstance(raw, str):
        raw = re.split(r"[\r\n]+", raw)
    if not isinstance(raw, list):
        return None
    lines: list[str] = []
    for item in raw:
        if isinstance(item, (dict, list)) or item is None:
            continue
        line = _clip(mask_phone(str(item)), config.summary_line_chars).lstrip("-*• ").strip()
        if line and not _PLACEHOLDER_LINE.match(line) and line.casefold() not in _EMPTY:
            lines.append(line)
    return lines[: config.summary_max_lines] or None


def parse_answer(
    text: str, config: PostCallConfig
) -> tuple[dict[str, str | None], list[str] | None] | None:
    """Parse the model's answer into ``(lead values, summary lines or None)``.

    Returns ``None`` if the answer holds no JSON object at all.
    """
    data = _find_json(text)
    if data is None:
        return None
    values = _fields_from(data, list(config.lead_fields), config.max_value_chars)
    return values, _summary_from(data, config)


def render_prompt(config: PostCallConfig, transcript: str, outcome: str = "info_only") -> str:
    """Fill the prompt template: fields, an example answer, the outcome and the transcript."""
    field_lines = "\n".join(f"- {name}: {hint}" for name, hint in config.lead_fields.items())
    example: dict[str, Any] = {name: None for name in config.lead_fields}
    example[SUMMARY_KEY] = [f"line {i}" for i in range(1, config.summary_min_lines + 1)]
    return Template(config.prompt).safe_substitute(
        fields=field_lines,
        example=json.dumps(example),
        transcript=transcript,
        outcome=outcome.replace("_", " "),
        min_lines=config.summary_min_lines,
        max_lines=config.summary_max_lines,
    )


async def _ask(llm_obj: llm.LLM, prompt: str) -> str:
    ctx = llm.ChatContext.empty()
    ctx.add_message(role="user", content=prompt)
    stream = llm_obj.chat(chat_ctx=ctx)
    try:
        return (await stream.collect()).text
    finally:
        await stream.aclose()


def _failed(config: PostCallConfig, status: str) -> dict[str, Any]:
    """The lead and summary sections for a call where nothing could be extracted."""
    return {
        "lead": {"status": status, **{name: None for name in config.lead_fields}, "captured": 0},
        SUMMARY_KEY: {"status": status, "lines": None},
    }


async def run_post_call(
    llm_obj: llm.LLM | None,
    turns: list[dict[str, Any]],
    events: list[dict[str, Any]],
    config: PostCallConfig,
) -> dict[str, Any]:
    """Run the one end-of-call LLM call. Never raises (except on cancellation).

    Returns ``{"lead": {...}, "summary": {...}}`` for ``analytics.json``. Each
    section has a ``status`` (``ok``, ``skipped``, ``timeout`` or ``failed``).
    ``lead`` holds one key per field (``None`` if the caller did not say it) and
    ``captured``; ``summary`` holds ``lines`` (a list of 1 to ``max_lines``
    strings, or ``None``). With no caller speech no LLM call is made.
    """
    if llm_obj is None or not has_caller_speech(turns):
        return _failed(config, "skipped")
    try:
        prompt = render_prompt(config, build_transcript(turns, config), decide_outcome(events))
        answer = await asyncio.wait_for(_ask(llm_obj, prompt), timeout=config.timeout_s)
    except asyncio.TimeoutError:
        logger.warning("post-call LLM call timed out after %.1fs", config.timeout_s)
        return _failed(config, "timeout")
    except Exception as exc:  # a provider error must not break shutdown
        logger.warning("post-call LLM call failed: %s", type(exc).__name__)
        return _failed(config, "failed")
    parsed = parse_answer(answer, config)
    if parsed is None:
        logger.warning("post-call answer held no JSON")
        return _failed(config, "failed")
    values, lines = parsed
    captured = sum(v is not None for v in values.values())
    logger.info(
        "post-call extraction ok: lead %d/%d, summary %s",
        captured, len(values), f"{len(lines)} lines" if lines else "missing",
    )
    return {
        "lead": {"status": "ok", **values, "captured": captured},
        SUMMARY_KEY: {"status": "ok" if lines else "failed", "lines": lines},
    }
