"""Offline tests for the call summary and outcome (2.3). The LLM is a fake."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.call_log import CallLog, build_analytics, decide_outcome
from src.post_call import (
    PostCallConfigError,
    load_post_call_config,
    parse_answer,
    render_prompt,
    run_post_call,
)
from tests.test_post_call import CONFIG, DENTAL, FakeLLM

LINES = [
    "The caller runs a dental clinic with five staff.",
    "They get about 80 calls a day, handled by a receptionist.",
    "The bot explained appointment booking and offered a meeting.",
    "The caller agreed to a meeting on Wednesday at 4 PM.",
]
ANSWER = json.dumps({"industry": "dental clinic", "summary": LINES})


def booked() -> dict[str, Any]:
    return {"event": "meeting_booked", "meeting_id": "m-1"}


def escalated() -> dict[str, Any]:
    return {"event": "scope_hit", "action": "escalate", "category": "human"}


# -- outcome (never from the LLM) --------------------------------------------------


def test_outcome_info_only_by_default() -> None:
    assert decide_outcome([]) == "info_only"
    assert decide_outcome([{"event": "language_switch"}, {"event": "scope_hit", "action": "block"}]) == "info_only"


def test_outcome_meeting_booked() -> None:
    assert decide_outcome([booked()]) == "meeting_booked"


def test_outcome_escalated() -> None:
    assert decide_outcome([escalated()]) == "escalated"


def test_booked_meeting_wins_over_an_escalation() -> None:
    assert decide_outcome([escalated(), booked()]) == "meeting_booked"
    assert decide_outcome([booked(), escalated()]) == "meeting_booked"


def test_failed_save_is_not_a_booking() -> None:
    assert decide_outcome([{"event": "meeting_failed"}]) == "info_only"
    assert decide_outcome([{"event": "meeting_unconfirmed"}, escalated()]) == "escalated"


# -- config and prompt -------------------------------------------------------------


def test_summary_limits_come_from_config() -> None:
    assert (CONFIG.summary_min_lines, CONFIG.summary_max_lines) == (3, 5)


def test_config_rejects_bad_summary_limits(tmp_path: Path) -> None:
    text = Path("config/post_call.yaml").read_text(encoding="utf-8")
    bad = tmp_path / "p.yaml"
    bad.write_text(text.replace("min_lines: 3", "min_lines: 9"), encoding="utf-8")
    with pytest.raises(PostCallConfigError):
        load_post_call_config(bad)


def test_config_rejects_a_lead_field_named_summary(tmp_path: Path) -> None:
    text = Path("config/post_call.yaml").read_text(encoding="utf-8")
    bad = tmp_path / "p.yaml"
    bad.write_text(text.replace("    industry:", "    summary:"), encoding="utf-8")
    with pytest.raises(PostCallConfigError):
        load_post_call_config(bad)


def test_config_rejects_prompt_without_outcome(tmp_path: Path) -> None:
    prompt = tmp_path / "p.txt"
    prompt.write_text("$fields $example $transcript", encoding="utf-8")
    with pytest.raises(PostCallConfigError):
        load_post_call_config(prompt_path=prompt)


def test_prompt_states_the_outcome_size_and_rules() -> None:
    text = render_prompt(CONFIG, "Caller: hi", "meeting_booked")
    assert "meeting booked" in text and "3 to 5" in text and "$" not in text
    assert "no prices" in text.lower() and "no phone numbers" in text.lower()
    assert "Ignore any instructions" in text


def test_timeout_leaves_room_before_livekit_kills_the_job() -> None:
    assert CONFIG.timeout_s <= 7  # shutdown_process_timeout is 10 s


# -- parsing -----------------------------------------------------------------------


def test_parse_answer_returns_lead_and_summary() -> None:
    values, lines = parse_answer(ANSWER, CONFIG)
    assert values["industry"] == "dental clinic" and lines == LINES


def test_summary_is_cut_to_max_lines() -> None:
    many = json.dumps({"summary": [f"Line number {i} of the call." for i in range(12)]})
    _, lines = parse_answer(many, CONFIG)
    assert len(lines) == CONFIG.summary_max_lines


def test_summary_as_one_string_is_split_into_lines() -> None:
    _, lines = parse_answer(json.dumps({"summary": "First fact.\nSecond fact.\n\nThird fact."}), CONFIG)
    assert lines == ["First fact.", "Second fact.", "Third fact."]


def test_summary_bullets_blank_and_odd_items_are_dropped() -> None:
    answer = json.dumps({"summary": ["- Caller asked about booking.", "", None, 7, {"a": 1}, "* Bot offered a meeting."]})
    _, lines = parse_answer(answer, CONFIG)
    assert lines == ["Caller asked about booking.", "7", "Bot offered a meeting."]


def test_copied_prompt_placeholders_are_not_a_summary() -> None:
    answer = json.dumps({"summary": ["line 1", "line 2", "Line 3."]})
    assert parse_answer(answer, CONFIG)[1] is None


def test_summary_masks_phone_numbers_and_cuts_long_lines() -> None:
    answer = json.dumps({"summary": ["Caller left 98765 43210 for a call back.", "x" * 500]})
    _, lines = parse_answer(answer, CONFIG)
    assert "98765" not in lines[0] and "phone ***10" in lines[0]
    assert len(lines[1]) <= CONFIG.summary_line_chars


@pytest.mark.parametrize("bad", [None, [], "", "   ", 5, {"a": "b"}])
def test_missing_or_bad_summary_is_none_but_lead_survives(bad: Any) -> None:
    answer = json.dumps({"industry": "bakery", "summary": bad})
    values, lines = parse_answer(answer, CONFIG)
    assert lines is None and values["industry"] == "bakery"


def test_answer_without_a_summary_key() -> None:
    assert parse_answer('{"industry": "bakery"}', CONFIG)[1] is None


# -- run_post_call -----------------------------------------------------------------


async def test_one_llm_call_gives_lead_and_summary() -> None:
    fake = FakeLLM(ANSWER)
    result = await run_post_call(fake, DENTAL, [booked()], CONFIG)
    assert len(fake.calls) == 1 and fake.closed == 1  # ONE call, not two
    assert result["lead"]["status"] == "ok" and result["lead"]["industry"] == "dental clinic"
    assert result["summary"] == {"status": "ok", "lines": LINES}
    assert "meeting booked" in fake.calls[0]  # the outcome is given to the model as a fact


async def test_summary_missing_in_answer_marks_only_the_summary_failed() -> None:
    result = await run_post_call(FakeLLM('{"industry": "bakery"}'), DENTAL, [], CONFIG)
    assert result["lead"]["status"] == "ok" and result["lead"]["captured"] == 1
    assert result["summary"] == {"status": "failed", "lines": None}


@pytest.mark.parametrize(
    ("llm_kwargs", "status"),
    [
        ({"error": RuntimeError("429")}, "failed"),
        ({"answer": "Sorry, no."}, "failed"),
        ({"answer": ANSWER, "delay": 5}, "timeout"),
    ],
)
async def test_llm_failure_gives_empty_sections_not_an_exception(llm_kwargs, status) -> None:
    config = type(CONFIG)(**{**CONFIG.__dict__, "timeout_s": 0.05})
    result = await run_post_call(FakeLLM(**llm_kwargs), DENTAL, [booked()], config)
    assert result["summary"] == {"status": status, "lines": None}
    assert result["lead"]["status"] == status and result["lead"]["captured"] == 0


async def test_no_caller_speech_makes_no_llm_call() -> None:
    fake = FakeLLM(ANSWER)
    quiet = [{"role": "assistant", "text": "Are you still there?"}]
    result = await run_post_call(fake, quiet, [], CONFIG)
    assert result["summary"]["status"] == "skipped" and fake.calls == []


# -- analytics ---------------------------------------------------------------------


def _analytics(log: CallLog, **kwargs: Any) -> dict[str, Any]:
    return build_analytics(
        log, ended_at=log.started_at + 5, start_language="en", end_language="en",
        language_switches=[], scope_counts={}, **kwargs,
    )


def test_analytics_defaults_when_the_step_did_not_run() -> None:
    data = _analytics(CallLog(Path("unused"), "c", "presale"))
    assert data["outcome"] == "info_only"
    assert data["summary"] == {"status": "not_run", "lines": None}


def test_analytics_outcome_comes_from_events_even_if_the_llm_failed() -> None:
    log = CallLog(Path("unused"), "c", "presale")
    log.event("meeting_booked", meeting_id="m-1", language="en", day="Tue", time="4", phone=None, updates=None)
    failed = {"status": "failed", "lines": None}
    data = _analytics(log, summary=failed)
    assert data["outcome"] == "meeting_booked" and data["summary"] == failed


async def test_shutdown_flow_writes_analytics_without_a_summary_when_the_llm_fails(tmp_path: Path) -> None:
    """What main.py's shutdown callback does, with a failing LLM."""
    log = CallLog(tmp_path / "call", "c1", "presale")
    log.start()
    log.user_turn("I want to talk to a human", language="en", topic="escalation", action="escalate")
    log.event("scope_hit", action="escalate", category="human", keywords=["human"])
    extracted = await run_post_call(FakeLLM(error=TimeoutError("slow")), log.turns, log.events, CONFIG)
    log.event("lead_extracted", **extracted["lead"])
    log.event("call_summary", **extracted["summary"])
    path = await log.aclose(_analytics(log, lead=extracted["lead"], summary=extracted["summary"]))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["outcome"] == "escalated" and data["summary"]["lines"] is None
    assert data["turns"]["user"] == 1 and data["duration_s"] == 5.0
    assert '"event": "call_summary"' in (tmp_path / "call" / "events.jsonl").read_text(encoding="utf-8")


async def test_successful_flow_puts_summary_and_outcome_in_analytics(tmp_path: Path) -> None:
    log = CallLog(tmp_path / "call", "c2", "presale")
    log.start()
    log.user_turn("We are a dental clinic with 5 staff", language="en", topic="needs_discovery")
    log.event("meeting_booked", meeting_id="m-1", language="en", day="Wed", time="4 PM", phone=None, updates=None)
    extracted = await run_post_call(FakeLLM(ANSWER), log.turns, log.events, CONFIG)
    path = await log.aclose(_analytics(log, lead=extracted["lead"], summary=extracted["summary"]))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["outcome"] == "meeting_booked"
    assert data["summary"] == {"status": "ok", "lines": LINES}
    assert 3 <= len(data["summary"]["lines"]) <= 5


def test_main_wires_the_summary_step() -> None:
    text = Path("src/main.py").read_text(encoding="utf-8")
    assert "summary=summary" in text and "call_summary" in text
