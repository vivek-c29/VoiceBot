"""Offline tests for PresaleAgent's hooks, using fakes instead of providers."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from livekit.agents import llm

from src.language import LanguageState, load_language_config
from src.presale_agent import PresaleAgent


class FakeTTS:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def update_options(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)


class FakeSession:
    def __init__(self) -> None:
        self.tts = FakeTTS()
        self.endpointing: list[dict[str, Any]] = []

    def update_options(self, **kwargs: Any) -> None:
        self.endpointing.append(kwargs["endpointing_opts"])


def make_agent(monkeypatch) -> tuple[PresaleAgent, FakeSession]:
    agent = PresaleAgent(
        instructions="test",
        language_state=LanguageState(config=load_language_config()),
        tts_language_codes={"en": "en-IN", "hi": "hi-IN"},
        endpointing_delays={"en": 0.5, "hi": 0.9},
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
