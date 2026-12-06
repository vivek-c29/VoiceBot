"""Offline tests for the end-of-call lead extraction (fake LLM, no provider calls)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from src.call_log import CallLog, build_analytics
from src.post_call import (
    PostCallConfigError,
    build_transcript,
    has_caller_speech,
    load_post_call_config,
    parse_fields,
    render_prompt,
    run_post_call,
)

CONFIG = load_post_call_config()
FIELDS = list(CONFIG.lead_fields)


class FakeResponse:
    def __init__(self, text: str) -> None:
        self.text = text


class FakeStream:
    def __init__(self, owner: "FakeLLM") -> None:
        self.owner = owner
        self.closed = False

    async def collect(self) -> FakeResponse:
        self.owner.collected += 1
        if self.owner.delay:
            await asyncio.sleep(self.owner.delay)
        if self.owner.error:
            raise self.owner.error
        return FakeResponse(self.owner.answer)

    async def aclose(self) -> None:
        self.closed = True
        self.owner.closed += 1


class FakeLLM:
    """Stands in for the real LLM: answers, fails or hangs on demand."""

    def __init__(self, answer: str = "", *, error: Exception | None = None, delay: float = 0.0) -> None:
        self.answer, self.error, self.delay = answer, error, delay
        self.calls: list[str] = []
        self.collected = 0
        self.closed = 0

    def chat(self, *, chat_ctx: Any, **_: Any) -> FakeStream:
        self.calls.append(chat_ctx.messages()[0].text_content or "")
        return FakeStream(self)


async def run_lead(llm_obj: Any, turn_list: list[dict[str, Any]], config: Any) -> dict[str, Any]:
    """The lead section of the one post-call LLM call (2.3 added the summary to it)."""
    return (await run_post_call(llm_obj, turn_list, [], config))["lead"]


def turns(*pairs: tuple[str, str]) -> list[dict[str, Any]]:
    return [{"role": role, "text": text} for role, text in pairs]


DENTAL = turns(
    ("assistant", "Hello! This is Aisha from VoxaFlow. How can I help you today?"),
    ("user", "We are a dental clinic with 5 staff."),
    ("assistant", "Nice. How many calls do you get?"),
    ("user", "About 80 calls a day, a receptionist answers them."),
)
GOOD = json.dumps({
    "company_size": "5 staff", "industry": "dental clinic",
    "current_solution": "receptionist", "call_volume": "80 per day",
})


# -- config ------------------------------------------------------------------------


def test_config_loads() -> None:
    assert FIELDS == ["company_size", "industry", "current_solution", "call_volume"]
    assert CONFIG.timeout_s > 0 and CONFIG.max_transcript_chars > 0


def test_config_rejects_empty_fields(tmp_path: Path) -> None:
    bad = tmp_path / "p.yaml"
    bad.write_text("lead:\n  fields: {}\n", encoding="utf-8")
    with pytest.raises(PostCallConfigError):
        load_post_call_config(bad)


def test_config_rejects_prompt_without_transcript(tmp_path: Path) -> None:
    prompt = tmp_path / "p.txt"
    prompt.write_text("$fields $example", encoding="utf-8")
    with pytest.raises(PostCallConfigError):
        load_post_call_config(prompt_path=prompt)


def test_prompt_lists_fields_example_and_transcript() -> None:
    text = render_prompt(CONFIG, "Caller: hi")
    for name in FIELDS:
        assert name in text
    assert "Caller: hi" in text and '"industry": null' in text and "$" not in text
    assert "null" in text and "Never guess" in text and '"summary"' in text


# -- transcript --------------------------------------------------------------------


def test_transcript_has_both_sides_and_clips_bot_turns() -> None:
    long_bot = turns(("assistant", "word " * 200), ("user", "five staff"))
    text = build_transcript(long_bot, CONFIG)
    assert "Caller: five staff" in text
    bot_line = next(line for line in text.splitlines() if line.startswith("Bot:"))
    assert len(bot_line) <= CONFIG.bot_turn_chars + len("Bot: ") + 2


def test_transcript_stays_under_the_cap() -> None:
    many = turns(*[("assistant", "x " * 100), ("user", "y " * 100)] * 60)
    assert len(build_transcript(many, CONFIG)) <= CONFIG.max_transcript_chars


def test_over_long_transcript_keeps_caller_words_only() -> None:
    many = turns(*[("assistant", "bot says something here"), ("user", "caller says a bit")] * 120)
    text = build_transcript(many, CONFIG)
    assert text and "Bot:" not in text


def test_transcript_skips_empty_turns() -> None:
    assert build_transcript(turns(("user", "  "), ("assistant", "")), CONFIG) == ""


def test_has_caller_speech() -> None:
    assert has_caller_speech(DENTAL)
    assert not has_caller_speech(turns(("assistant", "Hello")))
    assert not has_caller_speech(turns(("user", "   ")))


# -- parsing -----------------------------------------------------------------------


def test_parse_good_answer() -> None:
    assert parse_fields(GOOD, FIELDS, 80) == {
        "company_size": "5 staff", "industry": "dental clinic",
        "current_solution": "receptionist", "call_volume": "80 per day",
    }


def test_parse_accepts_fences_and_extra_words() -> None:
    fenced = "Here you go:\n```json\n" + GOOD + "\n```"
    assert parse_fields(fenced, FIELDS, 80)["industry"] == "dental clinic"


@pytest.mark.parametrize("empty", ["null", "None", "unknown", "Not mentioned", "N/A", "", "-", " "])
def test_not_said_words_become_none(empty: str) -> None:
    answer = json.dumps({"company_size": empty, "industry": None})
    parsed = parse_fields(answer, FIELDS, 80)
    assert parsed is not None and all(v is None for v in parsed.values())


def test_parse_missing_keys_unknown_keys_and_odd_types() -> None:
    answer = json.dumps({"industry": "bakery", "extra": "x", "company_size": ["a"],
                         "call_volume": 40, "current_solution": True})
    assert parse_fields(answer, FIELDS, 80) == {
        "company_size": None, "industry": "bakery", "current_solution": None, "call_volume": "40",
    }


def test_parse_cuts_long_values_and_masks_phone_numbers() -> None:
    answer = json.dumps({"industry": "x" * 300, "current_solution": "call 98765 43210"})
    parsed = parse_fields(answer, FIELDS, 80)
    assert len(parsed["industry"]) == 80
    assert "98765" not in parsed["current_solution"] and "phone ***10" in parsed["current_solution"]


@pytest.mark.parametrize("bad", ["", "no json here", "{not json}", "[1, 2]", "{"])
def test_parse_returns_none_without_a_json_object(bad: str) -> None:
    assert parse_fields(bad, FIELDS, 80) is None


# -- run_lead ----------------------------------------------------------------------


async def test_run_lead_ok() -> None:
    fake = FakeLLM(GOOD)
    lead = await run_lead(fake, DENTAL, CONFIG)
    assert lead["status"] == "ok" and lead["captured"] == 4
    assert lead["industry"] == "dental clinic" and lead["call_volume"] == "80 per day"
    assert len(fake.calls) == 1 and fake.closed == 1  # one call, stream closed
    assert "dental clinic with 5 staff" in fake.calls[0]


async def test_run_lead_counts_only_what_was_said() -> None:
    lead = await run_lead(FakeLLM('{"industry": "bakery"}'), DENTAL, CONFIG)
    assert lead["status"] == "ok" and lead["captured"] == 1 and lead["company_size"] is None


async def test_run_lead_skips_without_caller_speech_or_llm() -> None:
    fake = FakeLLM(GOOD)
    silent = turns(("assistant", "Hello"), ("assistant", "Are you there?"))
    assert (await run_lead(fake, silent, CONFIG))["status"] == "skipped"
    assert (await run_lead(None, DENTAL, CONFIG))["status"] == "skipped"
    assert fake.calls == []  # no tokens spent


async def test_run_lead_provider_error_does_not_raise() -> None:
    lead = await run_lead(FakeLLM(error=RuntimeError("429 rate limit")), DENTAL, CONFIG)
    assert lead["status"] == "failed" and lead["captured"] == 0 and lead["industry"] is None


async def test_run_lead_bad_answer_is_a_failure_not_a_crash() -> None:
    lead = await run_lead(FakeLLM("Sorry, I cannot do that."), DENTAL, CONFIG)
    assert lead["status"] == "failed"


async def test_run_lead_times_out() -> None:
    quick = type(CONFIG)(**{**CONFIG.__dict__, "timeout_s": 0.05})
    fake = FakeLLM(GOOD, delay=5)
    lead = await run_lead(fake, DENTAL, quick)
    assert lead["status"] == "timeout" and fake.closed == 1  # the stream is still closed


async def test_run_lead_survives_malformed_turns() -> None:
    lead = await run_lead(FakeLLM(GOOD), [{"role": "user"}, {"role": "user", "text": "hello"}], CONFIG)
    assert lead["status"] in ("ok", "failed")  # no exception either way


async def test_run_lead_sends_masked_text_only() -> None:
    log = CallLog(Path("unused"), "c", "presale")
    log.user_turn("my number is 98765 43210, we are a clinic", language="en", topic="x")
    fake = FakeLLM(GOOD)
    await run_lead(fake, log.turns, CONFIG)
    assert "98765" not in fake.calls[0] and "[phone ***10]" in fake.calls[0]


# -- analytics ---------------------------------------------------------------------


def _analytics(log: CallLog, **kwargs: Any) -> dict[str, Any]:
    return build_analytics(
        log, ended_at=log.started_at + 5, start_language="en", end_language="en",
        language_switches=[], scope_counts={}, **kwargs,
    )


def test_analytics_has_a_lead_section() -> None:
    log = CallLog(Path("unused"), "c", "presale")
    assert _analytics(log)["lead"] == {"status": "not_run"}
    lead = {"status": "ok", "industry": "bakery", "captured": 1}
    assert _analytics(log, lead=lead)["lead"] == lead


async def test_analytics_still_written_when_the_llm_fails(tmp_path: Path) -> None:
    """What main.py's shutdown callback does: failure leaves the analytics intact."""
    log = CallLog(tmp_path / "call", "c1", "presale")
    log.start()
    log.user_turn("hello there", language="en", topic="greeting")
    lead = await run_lead(FakeLLM(error=RuntimeError("down")), log.turns, CONFIG)
    log.event("lead_extracted", **lead)
    path = await log.aclose(_analytics(log, lead=lead))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["lead"]["status"] == "failed" and data["turns"]["user"] == 1
    events = (tmp_path / "call" / "events.jsonl").read_text(encoding="utf-8")
    assert '"event": "lead_extracted"' in events


def test_main_wires_the_lead_step() -> None:
    text = Path("src/main.py").read_text(encoding="utf-8")
    assert "run_post_call(" in text and "lead=lead" in text and "lead_extracted" in text
