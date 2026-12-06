"""Meeting scheduler: validation, phrases and the ``meetings.jsonl`` store (PLAN.md, 2.1).

The LiveKit tool itself is ``PresaleAgent.schedule_meeting``; this module holds
the parts that need no LiveKit and are tested offline:

- ``MeetingConfig`` (``config/meetings.yaml``): limits and fixed phrases.
- ``clean_meeting`` checks and tidies the details the model passes to the tool.
- ``MeetingStore`` appends one JSON line per meeting to ``logs/meetings.jsonl``.

The real phone number is kept only in ``meetings.jsonl``. Everything that goes
to the general logs uses ``masked_phone``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from string import Template
from typing import Any

import yaml

from config.settings import CONFIG_DIR, LOGS_DIR
from src.call_log import mask_phone
from src.language import normalize
from src.scope_guard import Pattern, compile_pattern, find_matches

logger = logging.getLogger("voicebot.meetings")

LANGUAGES = ("en", "hi")
PHRASE_KEYS = ("confirmed", "updated", "save_failed")
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


class MeetingConfigError(ValueError):
    """Raised when ``config/meetings.yaml`` is missing or invalid."""


class MeetingError(ValueError):
    """Raised for meeting details that cannot be saved. The message is for the model."""


@dataclass
class MeetingConfig:
    """Limits and fixed phrases for the meeting tool."""

    file: str
    min_digits: int
    max_digits: int
    max_field_chars: int
    yes: tuple[Pattern, ...]
    no: tuple[Pattern, ...]
    phrases: dict[str, dict[str, list[str]]]
    _used: dict[tuple[str, str], int] = field(default_factory=dict)

    def phrase(self, key: str, language: str, **values: str) -> str:
        """Return a phrase in ``language`` (English fallback) with placeholders filled."""
        lang = language if language in LANGUAGES else "en"
        variants = self.phrases[key][lang]
        index = self._used.get((key, lang), 0)
        self._used[(key, lang)] = index + 1
        return Template(variants[index % len(variants)]).safe_substitute(values)

    def is_confirmation(self, text: str) -> bool:
        """True if ``text`` is a "yes" to the read-back (a yes word and no "no" word)."""
        tokens = normalize(text).split()
        return bool(find_matches(list(self.yes), tokens)) and not find_matches(list(self.no), tokens)


def load_meeting_config(path: Path | None = None) -> MeetingConfig:
    """Load and validate ``config/meetings.yaml``."""
    path = path or CONFIG_DIR / "meetings.yaml"
    if not path.is_file():
        raise MeetingConfigError(f"Missing meeting config: {path}")
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    file_name = str(raw.get("file", "meetings.jsonl"))
    if Path(file_name).name != file_name:
        raise MeetingConfigError("meetings.yaml 'file' must be a plain file name")
    phone = raw.get("phone") or {}
    min_digits, max_digits = int(phone.get("min_digits", 7)), int(phone.get("max_digits", 15))
    if not 0 < min_digits <= max_digits:
        raise MeetingConfigError("meetings.yaml phone digit limits are invalid")
    phrases: dict[str, dict[str, list[str]]] = {}
    for key in PHRASE_KEYS:
        per_lang = (raw.get("phrases") or {}).get(key) or {}
        for lang in LANGUAGES:
            variants = per_lang.get(lang)
            if not variants:
                raise MeetingConfigError(f"meetings.yaml phrases.{key}.{lang} is empty")
            phrases.setdefault(key, {})[lang] = [str(v) for v in variants]
    confirmation = raw.get("confirmation") or {}
    yes = tuple(compile_pattern(w) for w in confirmation.get("accept") or [])
    no = tuple(compile_pattern(w) for w in confirmation.get("reject") or [])
    if not yes:
        raise MeetingConfigError("meetings.yaml confirmation.accept is empty")
    return MeetingConfig(
        file=file_name,
        min_digits=min_digits,
        max_digits=max_digits,
        max_field_chars=int(raw.get("max_field_chars", 80)),
        yes=yes,
        no=no,
        phrases=phrases,
    )


@dataclass(frozen=True)
class Meeting:
    """Checked meeting details."""

    name: str
    day: str
    time: str
    phone: str | None  # digits with an optional leading "+"

    @property
    def masked_phone(self) -> str | None:
        """The phone number as it may appear in general logs."""
        return mask_phone(self.phone) if self.phone else None


def _tidy(value: str | None) -> str:
    """Collapse whitespace and drop control and line-break characters."""
    cleaned = "".join(ch if ch.isprintable() else " " for ch in str(value or ""))
    return " ".join(cleaned.split())


def clean_meeting(
    config: MeetingConfig,
    *,
    name: str | None,
    day: str | None,
    time_text: str | None,
    phone: str | None = None,
) -> Meeting:
    """Check and tidy the details the model passes to the tool.

    Raises:
        MeetingError: a required detail is missing or too long, or the phone
            number has the wrong number of digits. The message tells the model
            what to ask the caller.
    """
    fields = {"name": _tidy(name), "day": _tidy(day), "time": _tidy(time_text)}
    for label, value in fields.items():
        if not value:
            raise MeetingError(f"The caller's {label} is missing. Ask for it before saving.")
        if len(value) > config.max_field_chars:
            raise MeetingError(f"The {label} is too long. Ask the caller to repeat it briefly.")
    phone_text = _tidy(phone)
    number: str | None = None
    if phone_text:
        digits = phone_text.translate(_DEVANAGARI_DIGITS)
        plus = "+" if digits.startswith("+") else ""
        digits = re.sub(r"\D", "", digits)
        if not config.min_digits <= len(digits) <= config.max_digits:
            raise MeetingError(
                "The phone number does not look complete. Ask the caller to say it again, "
                "or to skip it (a phone number is optional)."
            )
        number = plus + digits
    return Meeting(fields["name"], fields["day"], fields["time"], number)


def _iso_now() -> str:
    return datetime.fromtimestamp(time.time(), tz=timezone.utc).isoformat(timespec="seconds")


class MeetingStore:
    """Appends meetings to a JSONL file without blocking the event loop."""

    def __init__(self, path: Path | None = None, *, file_name: str = "meetings.jsonl") -> None:
        self.path = path or LOGS_DIR / file_name
        self._lock: asyncio.Lock | None = None

    async def save(
        self, meeting: Meeting, *, call_id: str, language: str, updates: str | None = None
    ) -> dict[str, Any]:
        """Append one meeting and return the saved record.

        Raises:
            OSError: the file could not be written.
        """
        record = {
            "meeting_id": "m-" + secrets.token_hex(4),
            "call_id": call_id,
            "ts": _iso_now(),
            "name": meeting.name,
            "preferred_day": meeting.day,
            "preferred_time": meeting.time,
            "phone": meeting.phone,
            "language": language,
            "updates": updates,
        }
        line = json.dumps(record, ensure_ascii=False)
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            await asyncio.to_thread(self._append, line)
        return record

    def _append(self, line: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
