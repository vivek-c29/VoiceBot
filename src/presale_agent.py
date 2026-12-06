"""The presale agent: language switching and the scope guard in the LiveKit pipeline.

- ``on_user_turn_completed`` applies the switch policy, logs switches, adds a
  one-turn reply-language note to the LLM context, and sets the per-language
  endpointing delay. It then runs the scope guard: a clear out-of-scope or
  escalation request gets a fixed reply and the LLM is skipped; an unclear hint
  adds a one-turn note for the LLM.
- Before both, a short turn with very low STT confidence gets a fixed
  "please say that again" (``config/robustness.yaml``).
- Every caller turn is tagged with a topic and written to the call log.
- ``schedule_meeting`` is the LLM tool that saves a confirmed meeting to
  ``logs/meetings.jsonl`` (``src/meetings.py``) and speaks a fixed confirmation.
- ``tts_node`` reads the start of each reply and sets the Sarvam language code
  ("hi-IN" or "en-IN") from its script before synthesis starts.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterable

from livekit import rtc
from livekit.agents import Agent, ModelSettings, StopResponse, function_tool, llm

from src.call_log import CallLog
from src.language import LanguageState, peek_language
from src.meetings import (
    Meeting,
    MeetingConfig,
    MeetingError,
    MeetingStore,
    clean_meeting,
)
from src.robustness import RobustnessConfig, is_unclear
from src.scope_guard import ScopeGuard, Verdict
from src.topics import UNCLASSIFIED, TopicTagger

logger = logging.getLogger("voicebot.language")
scope_logger = logging.getLogger("voicebot.scope")
meeting_logger = logging.getLogger("voicebot.meetings")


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
        meeting_store: MeetingStore | None = None,
        meeting_config: MeetingConfig | None = None,
    ) -> None:
        super().__init__(instructions=instructions)
        self.language_state = language_state
        self._tts_codes = tts_language_codes
        self._delays = endpointing_delays
        self.scope_guard = scope_guard
        self.robustness = robustness
        self.topics = topics
        self.call_log = call_log
        self.meeting_store = meeting_store
        self.meeting_config = meeting_config
        self._last_meeting: tuple[str, Meeting] | None = None  # (meeting id, details)
        self._tts_language: str | None = None
        self.last_stt_language: str | None = None
        self.last_user_text = ""  # the caller's latest turn (the meeting tool needs a "yes")

    async def on_user_turn_completed(
        self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage
    ) -> None:
        """Check audio clarity, update the language, run the scope guard, log the turn."""
        text = new_message.text_content or ""
        state = self.language_state
        confidence = new_message.transcript_confidence
        if not text.strip():
            return
        self.last_user_text = text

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

    @function_tool
    async def schedule_meeting(
        self,
        name: str,
        preferred_day: str,
        preferred_time: str,
        phone: str | None = None,
    ) -> str | None:
        """Save a follow-up meeting with the sales team.

        Call this only after reading the details back and the caller said yes.
        Call it again only if the caller corrects a detail afterwards.

        Args:
            name: The caller's name.
            preferred_day: The preferred day, as the caller said it.
            preferred_time: The preferred time, as the caller said it.
            phone: The caller's phone number, or null if they gave none.
        """
        store, config = self.meeting_store, self.meeting_config
        if store is None or config is None:
            return "Meeting booking is not available. Say the sales team will contact them."
        language = self.language_state.current
        try:
            meeting = clean_meeting(
                config, name=name, day=preferred_day, time_text=preferred_time, phone=phone
            )
        except MeetingError as exc:
            return str(exc)  # the model asks the caller again

        if not config.is_confirmation(self.last_user_text):
            # The model saved in the same reply as the read-back, or before a yes.
            self._log_event("meeting_unconfirmed")
            meeting_logger.info("meeting not saved: the caller has not said yes yet")
            return (
                "Not saved: the caller has not confirmed yet. Read the details back "
                "in one short sentence, ask if they are correct, and call this tool "
                "only in your reply to their yes."
            )
        previous = self._last_meeting
        if previous is not None and previous[1] == meeting:
            return "These details are already saved. Do not save them again."
        try:
            record = await store.save(
                meeting,
                call_id=self.call_log.call_id if self.call_log else "unknown",
                language=language,
                updates=previous[0] if previous else None,
            )
        except OSError:
            meeting_logger.exception("could not save the meeting")
            self._log_event("meeting_failed")
            self._say_fixed(config.phrase("save_failed", language))
            return None

        self._last_meeting = (record["meeting_id"], meeting)
        # General logs get the masked number only; the real one is in meetings.jsonl.
        meeting_logger.info(
            "meeting saved id=%s day=%s time=%s phone=%s language=%s updates=%s",
            record["meeting_id"], meeting.day, meeting.time, meeting.masked_phone,
            language, record["updates"],
        )
        self._log_event(
            "meeting_booked", meeting_id=record["meeting_id"], language=language,
            day=meeting.day, time=meeting.time, phone=meeting.masked_phone,
            updates=record["updates"],
        )
        key = "updated" if previous else "confirmed"
        self._say_fixed(
            config.phrase(key, language, name=meeting.name, day=meeting.day, time=meeting.time)
        )
        # Returning None tells LiveKit that no reply is needed, so the LLM is not
        # called a second time and the fixed confirmation is the only reply.
        return None

    def _say_fixed(self, text: str) -> None:
        """Queue a fixed reply from inside a tool call.

        Not awaited on purpose: the current speech is waiting for this tool, and
        LiveKit plays speech one at a time, so awaiting here would never finish.
        """
        try:
            self.session.say(text)
        except Exception:
            logger.exception("could not speak the meeting confirmation")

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
