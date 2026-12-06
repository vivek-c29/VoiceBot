"""The presale agent: language switching and the scope guard in the LiveKit pipeline.

- ``on_user_turn_completed`` applies the switch policy, logs switches, adds a
  one-turn reply-language note to the LLM context, and sets the per-language
  endpointing delay. It then runs the scope guard: a clear out-of-scope or
  escalation request gets a fixed reply and the LLM is skipped; an unclear hint
  adds a one-turn note for the LLM.
- Before both, a short turn with very low STT confidence gets a fixed
  "please say that again" (``config/robustness.yaml``).
- Every caller turn is tagged with a topic and written to the call log.
- ``tts_node`` reads the start of each reply and sets the Sarvam language code
  ("hi-IN" or "en-IN") from its script before synthesis starts.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterable

from livekit import rtc
from livekit.agents import Agent, ModelSettings, StopResponse, llm

from src.call_log import CallLog
from src.language import LanguageState, peek_language
from src.robustness import RobustnessConfig, is_unclear
from src.scope_guard import ScopeGuard, Verdict
from src.topics import UNCLASSIFIED, TopicTagger

logger = logging.getLogger("voicebot.language")
scope_logger = logging.getLogger("voicebot.scope")


class PresaleAgent(Agent):
    """Agent that keeps one conversation language state across turns."""

    def __init__(
        self,
        *,
        instructions: str,
        language_state: LanguageState,
        tts_language_codes: dict[str, str],
        endpointing_delays: dict[str, float],
        scope_guard: ScopeGuard | None = None,
        robustness: RobustnessConfig | None = None,
        topics: TopicTagger | None = None,
        call_log: CallLog | None = None,
    ) -> None:
        super().__init__(instructions=instructions)
        self.language_state = language_state
        self._tts_codes = tts_language_codes
        self._delays = endpointing_delays
        self.scope_guard = scope_guard
        self.robustness = robustness
        self.topics = topics
        self.call_log = call_log
        self._tts_language: str | None = None
        self.last_stt_language: str | None = None

    async def on_user_turn_completed(
        self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage
    ) -> None:
        """Check audio clarity, update the language, run the scope guard, log the turn."""
        text = new_message.text_content or ""
        state = self.language_state
        confidence = new_message.transcript_confidence
        if not text.strip():
            return

        # Unclear audio is checked first, so noise cannot switch the language.
        if self.robustness is not None and is_unclear(text, confidence, self.robustness):
            logger.info("unclear audio (confidence %.2f): asking the caller to repeat", confidence)
            self._log_user(new_message, text, UNCLASSIFIED, action="unclear")
            self._log_event("unclear_audio", confidence=confidence)
            self.session.say(
                self.robustness.phrase("unclear_audio", state.current), add_to_chat_ctx=False
            )
            raise StopResponse()

        previous = state.current
        decision = state.update(text, stt_language=self.last_stt_language)
        # "empty" means no words (for example "Rs 5000", "$500" or "50,000"): there
        # is nothing to decide about the language, but the scope guard and the
        # log must still see the turn.
        if decision.switched:
            logger.info(
                "language switch %s->%s reason=%s turn=%d",
                previous, decision.language, decision.reason, state.turns,
            )
            self._log_event(
                "language_switch", from_language=previous, to_language=decision.language,
                reason=decision.reason, turn=state.turns,
            )
            self._apply_endpointing(decision.language)
        elif decision.ask_choice:
            logger.info("language unclear on first turn; asking English or Hindi")

        verdict = self.scope_guard.check(text) if self.scope_guard else None
        topic = self.topics.tag(text, verdict) if self.topics else UNCLASSIFIED
        self._log_user(
            new_message, text, topic,
            action=verdict.action if verdict else "none",
            category=verdict.category if verdict else None,
        )
        if verdict is not None and verdict.action != "none":
            scope_logger.info(
                "scope hit action=%s category=%s lang=%s keywords=%s",
                verdict.action, verdict.category, state.current, list(verdict.matches),
            )
            self._log_event(
                "scope_hit", action=verdict.action, category=verdict.category,
                keywords=list(verdict.matches),
            )
            if verdict.skips_llm:
                await self._speak_fixed_reply(text, verdict)
                raise StopResponse()

        # Notes live in this turn's temporary context only, so the chat
        # history (and every detail the caller gave) is kept unchanged. They are
        # added only when needed: any change to turn_ctx makes LiveKit discard
        # its preemptive reply and call the LLM again.
        notes: list[str] = []
        if decision.note_needed and decision.reason != "empty":
            notes.append(state.note(decision))
        if verdict is not None and verdict.action == "steer":
            notes.extend(verdict.notes)
        for note in notes:
            turn_ctx.add_message(role="system", content=note)

    def _log_user(
        self, message: llm.ChatMessage, text: str, topic: str, *,
        action: str, category: str | None = None,
    ) -> None:
        if self.call_log is None:
            return
        try:
            self.call_log.user_turn(
                text, language=self.language_state.current, topic=topic,
                message_id=message.id, action=action, category=category,
                confidence=message.transcript_confidence,
                metrics=dict(message.metrics) if message.metrics else None,
            )
        except Exception:  # logging must never break the call
            logger.exception("could not log the user turn")

    def _log_event(self, kind: str, **data: object) -> None:
        if self.call_log is None:
            return
        try:
            self.call_log.event(kind, **data)
        except Exception:
            logger.exception("could not log event %s", kind)

    async def _speak_fixed_reply(self, text: str, verdict: Verdict) -> None:
        """Speak the fixed reply for ``verdict`` and keep the exchange in the history.

        Skipping the LLM also skips LiveKit's own history update, so the
        caller's message is added here and ``say`` adds the reply.
        """
        assert self.scope_guard is not None
        reply = self.scope_guard.reply(verdict, self.language_state.current)
        history = self.chat_ctx.copy()
        history.add_message(role="user", content=text)
        await self.update_chat_ctx(history)
        self.session.say(reply)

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
