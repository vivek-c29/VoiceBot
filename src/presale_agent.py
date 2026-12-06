"""The presale agent: language switching wired into the LiveKit pipeline.

- ``on_user_turn_completed`` applies the switch policy, logs switches, adds a
  one-turn reply-language note to the LLM context, and sets the per-language
  endpointing delay.
- ``tts_node`` reads the start of each reply and sets the Sarvam language code
  ("hi-IN" or "en-IN") from its script before synthesis starts.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterable

from livekit import rtc
from livekit.agents import Agent, ModelSettings, llm

from src.language import LanguageState, peek_language

logger = logging.getLogger("voicebot.language")


class PresaleAgent(Agent):
    """Agent that keeps one conversation language state across turns."""

    def __init__(
        self,
        *,
        instructions: str,
        language_state: LanguageState,
        tts_language_codes: dict[str, str],
        endpointing_delays: dict[str, float],
    ) -> None:
        super().__init__(instructions=instructions)
        self.language_state = language_state
        self._tts_codes = tts_language_codes
        self._delays = endpointing_delays
        self._tts_language: str | None = None
        self.last_stt_language: str | None = None

    async def on_user_turn_completed(
        self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage
    ) -> None:
        """Update the language state and steer this turn's reply language."""
        text = new_message.text_content or ""
        state = self.language_state
        previous = state.current
        decision = state.update(text, stt_language=self.last_stt_language)
        if decision.reason == "empty":
            return
        if decision.switched:
            logger.info(
                "language switch %s->%s reason=%s turn=%d",
                previous, decision.language, decision.reason, state.turns,
            )
            self._apply_endpointing(decision.language)
        elif decision.ask_choice:
            logger.info("language unclear on first turn; asking English or Hindi")
        # The note lives in this turn's temporary context only, so the chat
        # history (and every detail the caller gave) is kept unchanged. It is
        # added only when needed: any change to turn_ctx makes LiveKit discard
        # its preemptive reply and call the LLM again.
        if decision.note_needed:
            turn_ctx.add_message(role="system", content=state.note(decision))

    async def tts_node(
        self, text: AsyncIterable[str], model_settings: ModelSettings
    ) -> AsyncIterable[rtc.AudioFrame]:
        """Pick the TTS language from the reply's script, then synthesize."""
        language, replay = await peek_language(text)
        self._set_tts_language(language)
        async for frame in Agent.default.tts_node(self, replay, model_settings):
            yield frame

    def _set_tts_language(self, language: str) -> None:
        if language == self._tts_language:
            return
        code = self._tts_codes.get(language)
        tts = self.session.tts
        if code is None or tts is None or not hasattr(tts, "update_options"):
            return
        try:
            tts.update_options(target_language_code=code)
        except Exception:  # keep speaking with the current voice rather than fail
            logger.exception("could not set TTS language to %s", code)
            return
        self._tts_language = language
        logger.info("tts language set to %s", code)

    def _apply_endpointing(self, language: str) -> None:
        delay = self._delays.get(language)
        if delay is None:
            return
        try:
            self.session.update_options(endpointing_opts={"min_delay": delay})
        except Exception:
            logger.exception("could not set endpointing delay for %s", language)
            return
        logger.info("endpointing min_delay set to %.2fs for %s", delay, language)
