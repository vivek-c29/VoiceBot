"""Offline proof that the fallback LLM answers when the primary fails (no network).

Uses fake LLM classes with LiveKit's real ``FallbackAdapter``, the same wrapper
``src.main.build_llm`` creates for Groq -> Gemini.
"""

from __future__ import annotations

import pytest
from livekit.agents import APIConnectionError, APIConnectOptions, APIStatusError, llm


class FakeStream(llm.LLMStream):
    def __init__(self, fake: FakeLLM, *, chat_ctx, tools, conn_options) -> None:
        super().__init__(fake, chat_ctx=chat_ctx, tools=tools, conn_options=conn_options)
        self._fake = fake

    async def _run(self) -> None:
        self._fake.calls += 1
        if self._fake.error is not None:
            raise self._fake.error
        self._event_ch.send_nowait(
            llm.ChatChunk(id="x", delta=llm.ChoiceDelta(role="assistant", content=self._fake.reply))
        )


class FakeLLM(llm.LLM):
    def __init__(self, name: str, reply: str = "", error: Exception | None = None) -> None:
        super().__init__()
        self._name = name
        self.reply = reply
        self.error = error
        self.calls = 0

    @property
    def model(self) -> str:
        return self._name

    @property
    def provider(self) -> str:
        return "fake"

    def chat(self, *, chat_ctx, tools=None, conn_options=None, **_) -> llm.LLMStream:
        return FakeStream(
            self, chat_ctx=chat_ctx, tools=tools or [],
            conn_options=conn_options or APIConnectOptions(max_retry=0, retry_interval=0, timeout=2),
        )


async def ask(adapter: llm.FallbackAdapter) -> str:
    ctx = llm.ChatContext.empty()
    ctx.add_message(role="user", content="hello")
    text = ""
    async with adapter.chat(
        chat_ctx=ctx, conn_options=APIConnectOptions(max_retry=0, retry_interval=0, timeout=2)
    ) as stream:
        async for chunk in stream:
            if chunk.delta and chunk.delta.content:
                text += chunk.delta.content
    return text


async def test_fallback_answers_when_primary_hits_a_rate_limit() -> None:
    groq = FakeLLM("groq", error=APIStatusError("429 rate limit", status_code=429, retryable=True))
    gemini = FakeLLM("gemini", reply="from gemini")
    assert await ask(llm.FallbackAdapter([groq, gemini])) == "from gemini"
    # LiveKit also probes the failed provider in the background, so groq may be called twice.
    assert groq.calls >= 1 and gemini.calls == 1


async def test_fallback_answers_when_primary_connection_fails() -> None:
    groq = FakeLLM("groq", error=APIConnectionError("down"))
    gemini = FakeLLM("gemini", reply="still here")
    assert await ask(llm.FallbackAdapter([groq, gemini])) == "still here"


async def test_primary_is_used_when_healthy() -> None:
    groq = FakeLLM("groq", reply="from groq")
    gemini = FakeLLM("gemini", reply="from gemini")
    assert await ask(llm.FallbackAdapter([groq, gemini])) == "from groq"
    assert gemini.calls == 0


async def test_error_surfaces_when_every_llm_fails() -> None:
    adapter = llm.FallbackAdapter(
        [FakeLLM("a", error=APIConnectionError("x")), FakeLLM("b", error=APIConnectionError("y"))]
    )
    with pytest.raises(APIConnectionError):
        await ask(adapter)
