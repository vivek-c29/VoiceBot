"""Offline tests for phone masking, the call log writer and the analytics summary."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.call_log import CallLog, build_analytics, mask_phone, new_call_id


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("my number is 9876543210", "my number is [phone ***10]"),
        ("call +91 98765 43210 please", "call [phone ***10] please"),
        ("98765-43210", "[phone ***10]"),
        ("मेरा नंबर ९८७६५४३२१० है", "मेरा नंबर [phone ***१०] है"),
        ("meet at 4 pm on 12 March", "meet at 4 pm on 12 March"),  # short numbers stay
        ("we get 500 calls a day", "we get 500 calls a day"),
    ],
)
def test_mask_phone(text: str, expected: str) -> None:
    assert mask_phone(text) == expected


def test_call_id_is_folder_safe_and_unique() -> None:
    first, second = new_call_id("console room/1"), new_call_id("console room/1")
    assert "_console-room-1_" in first and "/" not in first and " " not in first
    assert first != second  # same room, same second: the random suffix separates them


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


async def test_turns_events_and_analytics_are_written(tmp_path: Path) -> None:
    clock = Clock()
    log = CallLog(tmp_path / "call", "c1", "presale", clock=clock)
    log.start()
    log.user_turn(
        "नमस्ते, मेरा नंबर 9876543210 है", language="hi", topic="greeting",
        message_id="u1", metrics={"stopped_speaking_at": 1000.0, "end_of_turn_delay": 0.9},
    )
    log.event("language_switch", from_language="en", to_language="hi", reason="first_turn")
    log.assistant_turn(
        "नमस्ते! मैं आपकी क्या मदद करूँ?", language="hi", message_id="a1",
        metrics={"started_speaking_at": 1001.2, "llm_node_ttft": 0.3, "tts_node_ttfb": 0.2},
    )
    log.user_turn(
        "What is the price?", language="en", topic="pricing_request", message_id="u2",
        action="block", category="pricing", metrics={"stopped_speaking_at": 1010.0},
    )
    log.assistant_turn(
        "I'm sorry, I can't quote prices.", language="en", message_id="a2",
        metrics={"started_speaking_at": 1013.5}, interrupted=True,
    )
    log.event("unclear_audio", confidence=0.2)
    clock.now = 1060.0
    analytics = build_analytics(
        log, ended_at=1060.0, start_language="en", end_language="en",
        language_switches=[("en", "hi", "first_turn"), ("hi", "en", "explicit")],
        scope_counts={"block:pricing": 1, "steer:timeline": 2, "escalate:human": 1},
    )
    path = await log.aclose(analytics)

    transcript = read_jsonl(tmp_path / "call" / "transcript.jsonl")
    assert [t["role"] for t in transcript] == ["user", "assistant", "user", "assistant"]
    assert "9876543210" not in transcript[0]["text"] and "[phone ***10]" in transcript[0]["text"]
    assert transcript[1]["topic"] == "greeting"  # a reply takes the topic of its question
    assert transcript[2]["action"] == "block"
    assert {"ts", "role", "text", "language", "topic"} <= set(transcript[0])
    assert (tmp_path / "call" / "metrics.jsonl").is_file()
    events = read_jsonl(tmp_path / "call" / "events.jsonl")
    assert [e["event"] for e in events] == ["language_switch", "unclear_audio"]

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved == json.loads(json.dumps(analytics, ensure_ascii=False))
    assert saved["duration_s"] == 60.0
    assert saved["turns"] == {"user": 2, "assistant": 2}
    assert saved["languages"]["switch_count"] == 2
    assert saved["languages"]["user_turns"] == {"hi": 1, "en": 1}
    assert saved["topics"] == {"greeting": 1, "pricing_request": 1}
    assert saved["scope"]["blocked"] == {"pricing": 1}
    assert saved["scope"]["escalations"] == {"human": 1}
    assert saved["scope"]["steered"] == {"timeline": 2}
    assert saved["robustness"]["unclear_audio_reprompts"] == 1
    assert saved["robustness"]["interrupted_replies"] == 1
    e2e = saved["latency"]["e2e"]
    assert e2e["count"] == 2 and e2e["max_ms"] == 3500 and e2e["share_under_3s"] == 0.5
    assert saved["latency"]["llm_ttft"]["avg_ms"] == 300


async def test_metrics_arriving_later_are_merged(tmp_path: Path) -> None:
    log = CallLog(tmp_path / "c", "c2", "presale")
    log.start()
    log.user_turn("hello", language="en", topic="greeting", message_id="u1")
    log.message_metrics("user", "u1", {"stopped_speaking_at": 5.0, "end_of_turn_delay": 0.5})
    log.assistant_turn("Hi!", language="en", message_id="a1", metrics={"started_speaking_at": 6.0})
    analytics = build_analytics(
        log, ended_at=log.started_at + 1, start_language="en", end_language="en",
        language_switches=[], scope_counts={},
    )
    await log.aclose(analytics)
    assert analytics["latency"]["e2e"]["avg_ms"] == 1000
    assert analytics["latency"]["end_of_turn"]["avg_ms"] == 500


async def test_empty_call_still_writes_analytics(tmp_path: Path) -> None:
    log = CallLog(tmp_path / "c", "c3", "presale")
    analytics = build_analytics(
        log, ended_at=log.started_at, start_language="en", end_language="en",
        language_switches=[], scope_counts={},
    )
    path = await log.aclose(analytics)
    assert json.loads(path.read_text(encoding="utf-8"))["turns"] == {"user": 0, "assistant": 0}
    assert analytics["latency"]["e2e"] == {"count": 0}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("write to me at rahul.k+test@example.co.in please", "write to me at [email] please"),
        ("my number is nine eight seven six five four three two one zero", "my number is [phone]"),
        ("मेरा नंबर नौ आठ सात छह पांच चार तीन दो एक है", "मेरा नंबर [phone] है"),
        ("one two three", "one two three"),  # fewer than seven digit words stay
        ("I have two or three clinics", "I have two or three clinics"),
    ],
)
def test_email_and_spoken_digits_are_masked(text: str, expected: str) -> None:
    assert mask_phone(text) == expected


async def test_unwritable_folder_still_yields_analytics_in_the_log(tmp_path: Path, caplog) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")  # a file where the call folder should be
    log = CallLog(blocker / "call", "c4", "presale")
    log.start()
    log.user_turn("hello", language="en", topic="greeting")
    analytics = build_analytics(
        log, ended_at=log.started_at + 1, start_language="en", end_language="en",
        language_switches=[], scope_counts={},
    )
    with caplog.at_level("INFO", logger="voicebot.calllog"):
        await log.aclose(analytics)  # must not raise
    assert "call analytics (not saved)" in caplog.text


async def test_late_lines_after_close_are_still_written(tmp_path: Path) -> None:
    log = CallLog(tmp_path / "late", "c5", "presale")
    log.start()
    analytics = build_analytics(
        log, ended_at=log.started_at, start_language="en", end_language="en",
        language_switches=[], scope_counts={},
    )
    await log.aclose(analytics)
    log.event("session_closed", reason="late")
    assert read_jsonl(tmp_path / "late" / "events.jsonl")[0]["event"] == "session_closed"
