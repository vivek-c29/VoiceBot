"""Offline tests for the meeting scheduler (config, checks, store, tool, analytics)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest
from livekit.agents import llm

from src.call_log import CallLog, build_analytics
from src.language import LanguageState, load_language_config
from src.meetings import (
    MeetingConfigError,
    MeetingError,
    MeetingStore,
    clean_meeting,
    load_meeting_config,
)
from src.presale_agent import PresaleAgent

CONFIG = load_meeting_config()


class FakeSession:
    def __init__(self) -> None:
        self.said: list[str] = []

    def say(self, text: str, **_: Any) -> None:
        self.said.append(text)


def make_agent(monkeypatch, tmp_path: Path, language: str = "en"):
    state = LanguageState(config=load_language_config())
    state.current = language
    log = CallLog(tmp_path / "call", "call-1", "presale")
    store = MeetingStore(tmp_path / "meetings.jsonl")
    agent = PresaleAgent(
        instructions="test",
        language_state=state,
        tts_language_codes={"en": "en-IN", "hi": "hi-IN"},
        endpointing_delays={"en": 0.5, "hi": 0.9},
        call_log=log,
        meeting_store=store,
        meeting_config=CONFIG,
    )
    agent.last_user_text = "Yes."  # tests that need a different turn set it themselves
    session = FakeSession()
    monkeypatch.setattr(PresaleAgent, "session", property(lambda self: session))
    return agent, session, log, store


def saved(store: MeetingStore) -> list[dict[str, Any]]:
    return [json.loads(line) for line in store.path.read_text(encoding="utf-8").splitlines()]


# -- config and checks -------------------------------------------------------------


def test_config_loads_with_every_phrase() -> None:
    for key in ("confirmed", "updated", "save_failed"):
        for lang in ("en", "hi"):
            assert CONFIG.phrases[key][lang]


def test_config_rejects_missing_phrase(tmp_path: Path) -> None:
    bad = tmp_path / "m.yaml"
    bad.write_text("phrases:\n  confirmed:\n    en: [hi]\n", encoding="utf-8")
    with pytest.raises(MeetingConfigError):
        load_meeting_config(bad)


def test_config_rejects_path_in_file_name(tmp_path: Path) -> None:
    text = (Path("config") / "meetings.yaml").read_text(encoding="utf-8")
    bad = tmp_path / "m.yaml"
    bad.write_text(text.replace("file: meetings.jsonl", "file: ../x.jsonl"), encoding="utf-8")
    with pytest.raises(MeetingConfigError):
        load_meeting_config(bad)


def test_hindi_phrases_are_devanagari_only() -> None:
    for key in ("confirmed", "updated", "save_failed"):
        for phrase in CONFIG.phrases[key]["hi"]:
            plain = phrase.replace("$name", "").replace("$day", "").replace("$time", "")
            assert not any("a" <= ch.lower() <= "z" for ch in plain), phrase


def test_phrases_promise_no_slot() -> None:
    # The sales team confirms the slot; the bot never commits to it.
    for phrase in CONFIG.phrases["confirmed"]["en"]:
        assert "confirm" in phrase.lower()


def test_clean_meeting_tidies_fields() -> None:
    meeting = clean_meeting(CONFIG, name="  Rahul \n Sharma ", day="Tuesday", time_text="4 pm")
    assert (meeting.name, meeting.day, meeting.time, meeting.phone) == (
        "Rahul Sharma", "Tuesday", "4 pm", None,
    )


@pytest.mark.parametrize("field", ["name", "day", "time_text"])
def test_clean_meeting_requires_fields(field: str) -> None:
    values = {"name": "Rahul", "day": "Tuesday", "time_text": "4 pm", field: "  "}
    with pytest.raises(MeetingError):
        clean_meeting(CONFIG, **values)


def test_clean_meeting_rejects_long_text() -> None:
    with pytest.raises(MeetingError):
        clean_meeting(CONFIG, name="x" * 200, day="Tuesday", time_text="4 pm")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("98765 43210", "9876543210"),
        ("+91 98765-43210", "+919876543210"),
        ("९८७६५ ४३२१०", "9876543210"),
    ],
)
def test_clean_meeting_phone_numbers(raw: str, expected: str) -> None:
    assert clean_meeting(CONFIG, name="A", day="Mon", time_text="3", phone=raw).phone == expected


@pytest.mark.parametrize("raw", ["12345", "1234567890123456789"])
def test_clean_meeting_rejects_bad_phone(raw: str) -> None:
    with pytest.raises(MeetingError):
        clean_meeting(CONFIG, name="A", day="Mon", time_text="3", phone=raw)


def test_masked_phone_hides_the_number() -> None:
    meeting = clean_meeting(CONFIG, name="A", day="Mon", time_text="3", phone="98765 43210")
    assert meeting.masked_phone == "[phone ***10]"
    assert "98765" not in meeting.masked_phone


# -- the tool ----------------------------------------------------------------------


def test_tool_is_registered_with_a_valid_schema(monkeypatch, tmp_path: Path) -> None:
    agent, *_ = make_agent(monkeypatch, tmp_path)
    tools = agent.tools
    assert [t.info.name for t in tools] == ["schedule_meeting"]
    schema = llm.ToolContext(tools).parse_function_tools("openai")[0]["function"]
    # Strict mode lists every field as required; phone may be null (it is optional).
    assert set(schema["parameters"]["required"]) == {"name", "preferred_day", "preferred_time", "phone"}
    assert "null" in schema["parameters"]["properties"]["phone"]["type"]
    # Keep the tool definition small: it is sent with every LLM call (Groq token limit).
    assert len(json.dumps(schema)) < 1200


async def test_tool_saves_speaks_and_needs_no_llm_reply(monkeypatch, tmp_path, caplog) -> None:
    agent, session, log, store = make_agent(monkeypatch, tmp_path)
    caplog.set_level(logging.INFO)
    result = await agent.schedule_meeting("Rahul", "Tuesday", "4 pm", "98765 43210")
    assert result is None  # None = LiveKit makes no second LLM call
    [record] = saved(store)
    assert record["phone"] == "9876543210"  # the real number is kept here ...
    assert (record["name"], record["preferred_day"], record["preferred_time"]) == (
        "Rahul", "Tuesday", "4 pm",
    )
    assert record["language"] == "en" and record["call_id"] == "call-1" and record["ts"]
    assert record["updates"] is None
    assert session.said and "Rahul" in session.said[0] and "Tuesday" in session.said[0]
    # ... and nowhere in the general logs or events.
    assert "9876543210" not in caplog.text and "[phone ***10]" in caplog.text
    event = next(e for e in log.events if e["event"] == "meeting_booked")
    assert event["phone"] == "[phone ***10]" and "9876543210" not in json.dumps(log.events)


async def test_tool_without_phone(monkeypatch, tmp_path) -> None:
    agent, _, _, store = make_agent(monkeypatch, tmp_path)
    assert await agent.schedule_meeting("Rahul", "Monday", "10 am") is None
    assert saved(store)[0]["phone"] is None


async def test_tool_speaks_hindi_confirmation(monkeypatch, tmp_path) -> None:
    agent, session, _, store = make_agent(monkeypatch, tmp_path, language="hi")
    await agent.schedule_meeting("राहुल", "मंगलवार", "शाम चार बजे")
    assert "राहुल" in session.said[0] and "सेल्स टीम" in session.said[0]
    assert saved(store)[0]["language"] == "hi"


async def test_missing_detail_goes_back_to_the_model(monkeypatch, tmp_path) -> None:
    agent, session, _, store = make_agent(monkeypatch, tmp_path)
    result = await agent.schedule_meeting("Rahul", "", "4 pm")
    assert isinstance(result, str) and "day" in result
    assert not store.path.exists() and not session.said


async def test_bad_phone_goes_back_to_the_model(monkeypatch, tmp_path) -> None:
    agent, _, _, store = make_agent(monkeypatch, tmp_path)
    result = await agent.schedule_meeting("Rahul", "Monday", "4 pm", "12345")
    assert isinstance(result, str) and "phone" in result
    assert not store.path.exists()


async def test_correction_writes_an_update_record(monkeypatch, tmp_path) -> None:
    agent, session, log, store = make_agent(monkeypatch, tmp_path)
    await agent.schedule_meeting("Rahul", "Tuesday", "4 pm")
    await agent.schedule_meeting("Rahul", "Wednesday", "4 pm")
    first, second = saved(store)
    assert second["updates"] == first["meeting_id"] and first["updates"] is None
    assert "updated" in session.said[1] or "Wednesday" in session.said[1]
    assert [e["updates"] for e in log.events if e["event"] == "meeting_booked"] == [
        None, first["meeting_id"],
    ]


async def test_identical_repeat_is_not_saved_twice(monkeypatch, tmp_path) -> None:
    agent, session, _, store = make_agent(monkeypatch, tmp_path)
    await agent.schedule_meeting("Rahul", "Tuesday", "4 pm")
    result = await agent.schedule_meeting("Rahul", "Tuesday", "4 pm")
    assert isinstance(result, str) and "already saved" in result
    assert len(saved(store)) == 1 and len(session.said) == 1


async def test_write_failure_speaks_fallback_and_does_not_crash(monkeypatch, tmp_path) -> None:
    agent, session, log, store = make_agent(monkeypatch, tmp_path)
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    store.path = blocker / "meetings.jsonl"  # parent is a file: the write fails
    assert await agent.schedule_meeting("Rahul", "Tuesday", "4 pm") is None
    assert "sales team" in session.said[0] and "sorry" in session.said[0].lower()
    assert any(e["event"] == "meeting_failed" for e in log.events)
    # A later try with a good path still works (nothing was marked as saved).
    store.path = tmp_path / "ok.jsonl"
    await agent.schedule_meeting("Rahul", "Tuesday", "4 pm")
    assert len(saved(store)) == 1


async def test_tool_without_store_is_safe(monkeypatch, tmp_path) -> None:
    agent, *_ = make_agent(monkeypatch, tmp_path)
    agent.meeting_store = None
    assert isinstance(await agent.schedule_meeting("Rahul", "Tuesday", "4 pm"), str)


async def test_session_say_failure_is_swallowed(monkeypatch, tmp_path) -> None:
    agent, session, _, store = make_agent(monkeypatch, tmp_path)

    def boom(*_: Any, **__: Any) -> None:
        raise RuntimeError("tts down")

    session.say = boom  # type: ignore[method-assign]
    assert await agent.schedule_meeting("Rahul", "Tuesday", "4 pm") is None
    assert len(saved(store)) == 1


async def test_store_handles_parallel_saves(tmp_path) -> None:
    import asyncio

    store = MeetingStore(tmp_path / "m.jsonl")
    meeting = clean_meeting(CONFIG, name="A", day="Mon", time_text="3")
    await asyncio.gather(*(store.save(meeting, call_id=f"c{i}", language="en") for i in range(20)))
    assert len({r["meeting_id"] for r in saved(store)}) == 20


# -- analytics ---------------------------------------------------------------------


def _analytics(log: CallLog) -> dict[str, Any]:
    return build_analytics(
        log, ended_at=log.started_at + 5, start_language="en", end_language="en",
        language_switches=[], scope_counts={},
    )


def test_analytics_without_meeting() -> None:
    log = CallLog(Path("unused"), "c", "presale")
    assert _analytics(log)["meeting"] == {"booked": False, "failed_saves": 0}


async def test_analytics_meeting_section_has_no_phone(monkeypatch, tmp_path) -> None:
    agent, _, log, _ = make_agent(monkeypatch, tmp_path)
    await agent.schedule_meeting("Rahul", "Tuesday", "4 pm", "98765 43210")
    await agent.schedule_meeting("Rahul", "Wednesday", "4 pm", "98765 43210")
    meeting = _analytics(log)["meeting"]
    assert meeting["booked"] is True and meeting["has_phone"] is True
    assert (meeting["preferred_day"], meeting["saves"], meeting["corrections"]) == ("Wednesday", 2, 1)
    assert "9876543210" not in json.dumps(meeting) and "phone ***" not in json.dumps(meeting)


def test_prompt_tells_the_model_the_meeting_flow() -> None:
    text = Path("config/prompts/presale_system_prompt.txt").read_text(encoding="utf-8")
    assert "schedule_meeting" in text and "Do not ask for an email" in text


@pytest.mark.parametrize(
    "text",
    [
        "My name is Rahul, Tuesday at 4 pm",
        "tomorrow evening at five",
        "yes that is correct, my number is 98765 43210",
        "Make it Wednesday please",
        "Friday afternoon, around 2",
        "मेरा नाम राहुल है, मंगलवार शाम चार बजे",
        "कल सुबह दस बजे",
        "हाँ सही है",
        "haan theek hai",
    ],
)
def test_meeting_details_do_not_trigger_the_scope_guard(text: str) -> None:
    from src.scope_guard import load_scope_guard

    assert load_scope_guard("VoxaFlow", "वोक्साफ्लो").check(text).action == "none"


# -- the confirmation gate (the live test saved before the caller said yes) -------


@pytest.mark.parametrize(
    "text",
    ["Yes.", "yes, that is correct", "Yeah", "That's right", "ok go ahead", "Sure",
     "haan theek hai", "जी हाँ", "हाँ, सही है", "बिल्कुल", "Yes, my number is 98765 43210"],
)
def test_yes_is_a_confirmation(text: str) -> None:
    assert CONFIG.is_confirmation(text)


@pytest.mark.parametrize(
    "text",
    ["No. Make it Wednesday.", "My name is Rahul. Tuesday at four PM.", "Number is one one one",
     "No, that is not right", "नहीं, बुधवार कर दीजिए", "nahi galat hai", "I would like to schedule a meeting.",
     "yes but change the day", ""],
)
def test_other_turns_are_not_a_confirmation(text: str) -> None:
    assert not CONFIG.is_confirmation(text)


async def test_tool_refuses_before_the_caller_says_yes(monkeypatch, tmp_path) -> None:
    agent, session, log, store = make_agent(monkeypatch, tmp_path)
    agent.last_user_text = "My name is Rahul. Tuesday at four PM. Number is one one one one one nine eight seven six."
    result = await agent.schedule_meeting("Rahul", "Tuesday", "4 PM", "111119876")
    assert isinstance(result, str) and "not confirmed" in result
    assert not store.path.exists() and not session.said
    assert any(e["event"] == "meeting_unconfirmed" for e in log.events)
    # The caller then says yes: the same call now saves.
    agent.last_user_text = "Yes."
    assert await agent.schedule_meeting("Rahul", "Tuesday", "4 PM", "111119876") is None
    assert len(saved(store)) == 1


async def test_tool_refuses_a_no_with_a_correction(monkeypatch, tmp_path) -> None:
    agent, _, _, store = make_agent(monkeypatch, tmp_path)
    agent.last_user_text = "No. Make it Wednesday."
    assert isinstance(await agent.schedule_meeting("Rahul", "Wednesday", "4 PM"), str)
    assert not store.path.exists()


async def test_hook_records_the_latest_caller_turn(monkeypatch, tmp_path) -> None:
    agent, *_ = make_agent(monkeypatch, tmp_path)
    ctx = llm.ChatContext.empty()
    await agent.on_user_turn_completed(ctx, llm.ChatMessage(role="user", content=["Yes, that is correct."]))
    assert agent.last_user_text == "Yes, that is correct."
