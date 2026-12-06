"""Per-call transcript, metrics and analytics files (spec Tier 1: logging, analytics).

One folder per call under ``logs/calls/<call_id>/`` (git-ignored):

- ``transcript.jsonl``: one line per turn: timestamp, role, text, language, topic
  (plus the scope action for caller turns).
- ``metrics.jsonl``: LiveKit's per-turn latency metrics for each message.
- ``events.jsonl``: language switches, scope hits, reprompts and provider errors.
- ``analytics.json``: written once at shutdown by ``build_analytics``.

Phone numbers are masked before anything is written. File writes run in a
background task through ``asyncio.to_thread`` so the audio loop never blocks.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import statistics
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("voicebot.calllog")

# 7 or more digits (ASCII or Devanagari), optionally separated by spaces,
# hyphens, dots or brackets, with an optional leading "+".
_PHONE = re.compile(r"\+?(?:[0-9०-९][\s\-.()]*){6,}[0-9०-९]")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Seven or more digit words in a row ("nine eight seven six ..."), English or Hindi.
_DIGIT_WORDS = (
    r"(?:zero|oh|one|two|three|four|five|six|seven|eight|nine|"
    r"\u0936\u0942\u0928\u094d\u092f|\u090f\u0915|\u0926\u094b|\u0924\u0940\u0928|\u091a\u093e\u0930|"
    r"\u092a\u093e\u0902\u091a|\u092a\u093e\u0901\u091a|\u091b\u0939|\u091b\u0903|\u0938\u093e\u0924|"
    r"\u0906\u0920|\u0928\u094c)"
)
_SPOKEN_PHONE = re.compile(rf"(?<!\w){_DIGIT_WORDS}(?:[\s,.-]+{_DIGIT_WORDS}(?!\w)){{6,}}", re.IGNORECASE)

# Spec latency rule: e2e under 3 s on 80% of turns (pass/fail).
E2E_PASS_S = 3.0


def mask_phone(text: str) -> str:
    """Mask phone numbers and e-mail addresses before text is logged.

    Digit runs become ``[phone ***NN]`` (last two digits kept); seven or more
    spoken digit words in a row become ``[phone]``; e-mail addresses become
    ``[email]``. Names are not masked (see PLAN.md, known limitations).
    """

    def _mask(match: re.Match[str]) -> str:
        digits = [ch for ch in match.group(0) if ch.isdigit()]
        return f"[phone ***{''.join(digits[-2:])}]"

    text = _EMAIL.sub("[email]", text)
    text = _PHONE.sub(_mask, text)
    return _SPOKEN_PHONE.sub("[phone]", text)


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="milliseconds")


def new_call_id(room: str, now: float | None = None) -> str:
    """Return a folder-safe call id such as ``20261206-181530_console-room``."""
    stamp = datetime.fromtimestamp(now or time.time()).strftime("%Y%m%d-%H%M%S")
    safe_room = re.sub(r"[^A-Za-z0-9_-]+", "-", room).strip("-") or "room"
    # A short random suffix keeps two calls in the same room and second apart.
    return f"{stamp}_{safe_room}_{secrets.token_hex(2)}"


class CallLog:
    """Collects one call's turns and events and writes them as JSONL."""

    def __init__(self, call_dir: Path, call_id: str, scenario: str, clock=time.time) -> None:
        self.call_dir = call_dir
        self.call_id = call_id
        self.scenario = scenario
        self._clock = clock
        self.started_at = clock()
        self.turns: list[dict[str, Any]] = []
        self.events: list[dict[str, Any]] = []
        self._metrics_by_id: dict[str, dict[str, Any]] = {}
        self._queue: asyncio.Queue[tuple[str, str] | None] = asyncio.Queue()
        self._writer: asyncio.Task[None] | None = None
        self._closed = False

    def start(self) -> None:
        """Start the background writer (needs a running event loop)."""
        if self._writer is None:
            self._writer = asyncio.create_task(self._write_loop())

    # -- recording ---------------------------------------------------------------

    def user_turn(
        self,
        text: str,
        *,
        language: str,
        topic: str,
        message_id: str | None = None,
        action: str = "none",
        category: str | None = None,
        confidence: float | None = None,
        metrics: dict[str, Any] | None = None,
    ) -> None:
        """Record one caller turn."""
        entry = {
            "ts": _iso(self._clock()),
            "role": "user",
            "text": mask_phone(text),
            "language": language,
            "topic": topic,
            "action": action,
            "category": category,
            "confidence": confidence,
            "id": message_id,
        }
        self.turns.append(entry)
        if message_id is not None:
            self._metrics_by_id[message_id] = dict(metrics or {})
        self._emit("transcript.jsonl", entry)

    def assistant_turn(
        self,
        text: str,
        *,
        language: str,
        interrupted: bool = False,
        message_id: str | None = None,
        metrics: dict[str, Any] | None = None,
    ) -> None:
        """Record one bot reply. Its topic is the topic of the caller turn it answers."""
        last_user = next((t for t in reversed(self.turns) if t["role"] == "user"), None)
        entry = {
            "ts": _iso(self._clock()),
            "role": "assistant",
            "text": mask_phone(text),
            "language": language,
            "topic": last_user["topic"] if last_user else "greeting",
            "interrupted": interrupted,
            "id": message_id,
        }
        self.turns.append(entry)
        if message_id is not None:
            self._metrics_by_id[message_id] = dict(metrics or {})
        self._emit("transcript.jsonl", entry)
        self.message_metrics("assistant", message_id, metrics)

    def message_metrics(self, role: str, message_id: str | None, metrics: dict[str, Any] | None) -> None:
        """Record LiveKit's per-turn metrics for a message (and keep them for analytics)."""
        if not metrics:
            return
        clean = {k: v for k, v in metrics.items() if isinstance(v, (int, float, str))}
        if message_id is not None:
            self._metrics_by_id.setdefault(message_id, {}).update(clean)
        self._emit("metrics.jsonl", {"ts": _iso(self._clock()), "role": role, "id": message_id, **clean})

    def event(self, kind: str, **data: Any) -> None:
        """Record a call event (language switch, scope hit, reprompt, error...)."""
        entry = {"ts": _iso(self._clock()), "event": kind, **data}
        self.events.append(entry)
        self._emit("events.jsonl", entry)

    def metrics_for(self, message_id: str | None) -> dict[str, Any]:
        """The metrics recorded so far for a message id."""
        return self._metrics_by_id.get(message_id or "", {})

    # -- writing -----------------------------------------------------------------

    def _emit(self, filename: str, entry: dict[str, Any]) -> None:
        line = json.dumps(entry, ensure_ascii=False, default=str)
        if self._closed:
            # The writer task has finished; a late line (for example a metric that
            # arrives during shutdown) is appended directly. It is one small write.
            try:
                _append_line(self.call_dir / filename, line)
            except OSError:
                logger.exception("could not write late line to %s", filename)
            return
        self._queue.put_nowait((filename, line))

    async def _write_loop(self) -> None:
        try:
            await asyncio.to_thread(self.call_dir.mkdir, parents=True, exist_ok=True)
        except OSError:
            logger.exception("could not create the call log folder %s", self.call_dir)
            # Keep draining the queue so it cannot grow without limit; lines are lost.
            while (await self._queue.get()) is not None:
                pass
            return
        while True:
            item = await self._queue.get()
            if item is None:
                return
            filename, line = item
            try:
                await asyncio.to_thread(_append_line, self.call_dir / filename, line)
            except OSError:
                logger.exception("could not write %s", filename)

    async def aclose(self, analytics: dict[str, Any]) -> Path:
        """Flush every pending line, write ``analytics.json`` and stop the writer."""
        self.start()
        self._queue.put_nowait(None)
        assert self._writer is not None
        try:
            await self._writer
        except Exception:  # a dead writer must not stop the analytics
            logger.exception("the call log writer failed")
        self._closed = True
        path = self.call_dir / "analytics.json"
        text = json.dumps(analytics, ensure_ascii=False, indent=2, default=str)
        try:
            await asyncio.to_thread(self.call_dir.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(path.write_text, text, "utf-8")
            logger.info("call analytics written to %s", path)
        except OSError:
            logger.exception("could not write %s; analytics follow in the log", path)
            logger.info("call analytics (not saved): %s", text.replace("\n", " "))
        return path


def _append_line(path: Path, line: str) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def _summary(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"count": 0}
    ms = [round(v * 1000) for v in values]
    return {
        "count": len(ms),
        "avg_ms": round(statistics.fmean(ms)),
        "p50_ms": round(statistics.median(ms)),
        "max_ms": max(ms),
    }


OUTCOME_MEETING = "meeting_booked"
OUTCOME_ESCALATED = "escalated"
OUTCOME_INFO = "info_only"


def decide_outcome(events: list[dict[str, Any]]) -> str:
    """How the call ended, from the call's events (never from the LLM).

    ``meeting_booked`` if a meeting was saved, else ``escalated`` if the scope
    guard escalated (a human, legal, privacy, complaint or abuse), else
    ``info_only``. A booked meeting wins over an earlier escalation.
    """
    kinds = [(e.get("event"), e.get("action")) for e in events]
    if any(kind == "meeting_booked" for kind, _ in kinds):
        return OUTCOME_MEETING
    if any(kind == "scope_hit" and action == "escalate" for kind, action in kinds):
        return OUTCOME_ESCALATED
    return OUTCOME_INFO


def _meeting_section(booked: list[dict[str, Any]], failed: int) -> dict[str, Any]:
    """Meeting summary for the analytics. Never contains the phone number."""
    if not booked:
        return {"booked": False, "failed_saves": failed}
    last = booked[-1]
    return {
        "booked": True,
        "meeting_id": last.get("meeting_id"),
        "language": last.get("language"),
        "preferred_day": last.get("day"),
        "preferred_time": last.get("time"),
        "has_phone": bool(last.get("phone")),
        "saves": len(booked),
        "corrections": sum(1 for e in booked if e.get("updates")),
        "failed_saves": failed,
    }


def build_analytics(
    log: CallLog,
    *,
    ended_at: float,
    start_language: str,
    end_language: str,
    language_switches: list[tuple[str, str, str]],
    scope_counts: dict[str, int],
    lead: dict[str, Any] | None = None,
    summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Summarise one call: duration, turns, languages, topics, scope, latency."""
    users = [t for t in log.turns if t["role"] == "user"]
    bots = [t for t in log.turns if t["role"] == "assistant"]

    e2e: list[float] = []
    ttft: list[float] = []
    ttfb: list[float] = []
    eot: list[float] = []
    last_user_stop: float | None = None
    for turn in log.turns:
        m = log.metrics_for(turn.get("id"))
        if turn["role"] == "user":
            last_user_stop = m.get("stopped_speaking_at")
            if isinstance(m.get("end_of_turn_delay"), (int, float)):
                eot.append(m["end_of_turn_delay"])
            continue
        started = m.get("started_speaking_at")
        if last_user_stop is not None and isinstance(started, (int, float)) and started >= last_user_stop:
            e2e.append(started - last_user_stop)
        last_user_stop = None
        if isinstance(m.get("llm_node_ttft"), (int, float)):
            ttft.append(m["llm_node_ttft"])
        if isinstance(m.get("tts_node_ttfb"), (int, float)):
            ttfb.append(m["tts_node_ttfb"])

    events = Counter(e["event"] for e in log.events)
    scope: dict[str, dict[str, int]] = {"block": {}, "steer": {}, "escalate": {}}
    for key, count in scope_counts.items():
        action, _, category = key.partition(":")
        scope.setdefault(action, {})[category] = count

    e2e_summary = _summary(e2e)
    if e2e:
        e2e_summary["share_under_3s"] = round(sum(v < E2E_PASS_S for v in e2e) / len(e2e), 2)

    meetings = [e for e in log.events if e["event"] == "meeting_booked"]
    return {
        "call_id": log.call_id,
        "scenario": log.scenario,
        "started_at": _iso(log.started_at),
        "ended_at": _iso(ended_at),
        "duration_s": round(ended_at - log.started_at, 1),
        "turns": {"user": len(users), "assistant": len(bots)},
        "languages": {
            "start": start_language,
            "end": end_language,
            "user_turns": dict(Counter(t["language"] for t in users)),
            "switch_count": len(language_switches),
            "switches": [
                {"from": src, "to": dst, "reason": reason} for src, dst, reason in language_switches
            ],
        },
        "topics": dict(Counter(t["topic"] for t in users)),
        "scope": {
            "blocked": scope["block"],
            "steered": scope["steer"],
            "escalations": scope["escalate"],
            "total_blocked": sum(scope["block"].values()),
            "total_escalations": sum(scope["escalate"].values()),
        },
        "outcome": decide_outcome(log.events),
        "summary": summary if summary is not None else {"status": "not_run", "lines": None},
        "lead": lead if lead is not None else {"status": "not_run"},
        "meeting": _meeting_section(meetings, events.get("meeting_failed", 0)),
        "robustness": {
            "no_speech_reprompts": events.get("no_speech_reprompt", 0),
            "no_speech_hangups": events.get("no_speech_hangup", 0),
            "unclear_audio_reprompts": events.get("unclear_audio", 0),
            "provider_errors": events.get("provider_error", 0),
            "interrupted_replies": sum(1 for t in bots if t.get("interrupted")),
        },
        "latency": {
            "e2e": e2e_summary,
            "end_of_turn": _summary(eot),
            "llm_ttft": _summary(ttft),
            "tts_ttfb": _summary(ttfb),
        },
    }
