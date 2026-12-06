"""Offline tests for PresaleAgent's hooks, using fakes instead of providers."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from livekit.agents import StopResponse, llm

from src.language import LanguageState, load_language_config
from src.presale_agent import PresaleAgent
from src.scope_guard import load_scope_guard


class FakeTTS:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def update_options(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)


class FakeSession:
    def __init__(self) -> None:
        self.tts = FakeTTS()
        self.endpointing: list[dict[str, Any]] = []
        self.said: list[str] = []

    def say(self, text: str, **_: Any) -> None:
        self.said.append(text)

    def update_options(self, **kwargs: Any) -> None:
        self.endpointing.append(kwargs["endpointing_opts"])


def make_agent(monkeypatch, guard: bool = True) -> tuple[PresaleAgent, FakeSession]:
    agent = PresaleAgent(
        instructions="test",
        language_state=LanguageState(config=load_language_config()),
        tts_language_codes={"en": "en-IN", "hi": "hi-IN"},
        endpointing_delays={"en": 0.5, "hi": 0.9},
        scope_guard=load_scope_guard("VoxaFlow", "वोक्साफ्लो") if guard else None,
    )
    session = FakeSession()
    monkeypatch.setattr(PresaleAgent, "session", property(lambda self: session))
    return agent, session


async def run_turn(agent: PresaleAgent, text: str) -> llm.ChatContext:
    ctx = llm.ChatContext.empty()
    await agent.on_user_turn_completed(ctx, llm.ChatMessage(role="user", content=[text]))
    return ctx


async def test_hindi_turn_adds_note_and_raises_endpointing(monkeypatch) -> None:
    agent, session = make_agent(monkeypatch)
    ctx = await run_turn(agent, "नमस्ते, मुझे जानकारी चाहिए")
    notes = [m.text_content for m in ctx.messages() if m.role == "system"]
    assert notes and "Devanagari" in notes[0]
    assert session.endpointing == [{"min_delay": 0.9}]
    assert agent.language_state.current == "hi"


async def test_neutral_turn_leaves_context_unchanged(monkeypatch) -> None:
    # No note means LiveKit can reuse its preemptive reply (no second LLM call).
    agent, session = make_agent(monkeypatch)
    await run_turn(agent, "Tell me about the product please")
    ctx = await run_turn(agent, "haan")
    assert session.endpointing == []
    assert ctx.messages() == []


async def test_held_turn_gets_a_stay_note(monkeypatch) -> None:
    agent, _ = make_agent(monkeypatch)
    await run_turn(agent, "Tell me about the product please")
    ctx = await run_turn(agent, "कल मिलते")  # 2 Hindi words: too short to switch
    notes = [m.text_content for m in ctx.messages() if m.role == "system"]
    assert notes == ["Reply in English."]
    assert agent.language_state.current == "en"


def test_tts_language_follows_script_and_skips_repeats(monkeypatch) -> None:
    agent, session = make_agent(monkeypatch)
    agent._set_tts_language("hi")
    agent._set_tts_language("hi")
    agent._set_tts_language("en")
    assert session.tts.calls == [
        {"target_language_code": "hi-IN"},
        {"target_language_code": "en-IN"},
    ]


def test_tts_error_does_not_raise(monkeypatch) -> None:
    agent, session = make_agent(monkeypatch)

    def boom(**_: Any) -> None:
        raise ValueError("bad code")

    session.tts = SimpleNamespace(update_options=boom)
    agent._set_tts_language("hi")  # logged, not raised
    assert agent._tts_language is None


# --- scope guard in the hook ---------------------------------------------------


def history_texts(agent: PresaleAgent) -> list[tuple[str, str]]:
    return [(m.role, m.text_content) for m in agent.chat_ctx.messages()]


async def test_pricing_question_skips_llm_and_speaks_the_fixed_reply(monkeypatch) -> None:
    agent, session = make_agent(monkeypatch)
    ctx = llm.ChatContext.empty()
    with pytest.raises(StopResponse):
        await agent.on_user_turn_completed(
            ctx, llm.ChatMessage(role="user", content=["How much does it cost?"])
        )
    assert len(session.said) == 1
    assert "not able to quote pricing directly" in session.said[0]
    assert ctx.messages() == []  # nothing is sent to the LLM
    assert ("user", "How much does it cost?") in history_texts(agent)


async def test_hindi_pricing_question_gets_a_hindi_reply(monkeypatch) -> None:
    agent, session = make_agent(monkeypatch)
    with pytest.raises(StopResponse):
        await run_turn(agent, "इसकी कीमत क्या है? कुछ छूट मिल सकती है?")
    assert "सेल्स टीम" in session.said[0]
    assert agent.language_state.current == "hi"


async def test_reply_follows_the_current_language_after_a_switch(monkeypatch) -> None:
    agent, session = make_agent(monkeypatch)
    await run_turn(agent, "Tell me about the product please")
    with pytest.raises(StopResponse):
        await run_turn(agent, "Hindi mein baat karo, price kya hai")
    assert "सेल्स टीम" in session.said[-1]


async def test_steer_adds_a_note_and_still_calls_the_llm(monkeypatch) -> None:
    agent, session = make_agent(monkeypatch)
    await run_turn(agent, "Tell me about the product please")
    ctx = await run_turn(agent, "How long will setup take?")
    notes = [m.text_content for m in ctx.messages() if m.role == "system"]
    assert len(notes) == 1 and "Do not commit" in notes[0]
    assert session.said == []


async def test_normal_turn_is_untouched_by_the_guard(monkeypatch) -> None:
    agent, session = make_agent(monkeypatch)
    await run_turn(agent, "Tell me about the product please")
    ctx = await run_turn(agent, "We run a dental clinic")
    assert ctx.messages() == [] and session.said == []


async def test_abuse_is_calm_then_offers_to_end(monkeypatch) -> None:
    agent, session = make_agent(monkeypatch)
    for text in ("you idiot", "you stupid bot"):
        with pytest.raises(StopResponse):
            await run_turn(agent, text)
    assert "respectful" in session.said[0]
    assert "end the call" in session.said[1]


async def test_agent_without_a_guard_still_works(monkeypatch) -> None:
    agent, session = make_agent(monkeypatch, guard=False)
    ctx = await run_turn(agent, "What is the price?")
    assert ctx.messages() == [] or all(m.role == "system" for m in ctx.messages())
    assert session.said == []
