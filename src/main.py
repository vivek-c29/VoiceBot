"""Presale voice agent: English and Hindi voice pipeline (steps 1.1-1.4).

LiveKit voice pipeline: Silero VAD -> Deepgram STT -> LLM -> Sarvam TTS.
The persona, prompt, voice and facts come from the selected scenario in
``config/`` (``SCENARIO`` in ``.env``). Language switching follows
``config/language.yaml`` and the scope guard ``config/scope_keywords.yaml``
and ``config/escalation.yaml`` (see ``src/presale_agent.py``).

Robustness (``config/robustness.yaml``): fallback LLM, noise cancellation,
no-speech reprompts, unclear-audio reprompts and a spoken fallback on provider
errors. Every call writes a transcript, metrics, events and analytics to
``logs/calls/<call_id>/`` (``src/call_log.py``).

Run (this makes real, credit-using provider calls, so the owner runs it):
    python src/main.py dev        # connect to LiveKit Cloud, test in the Playground
    python src/main.py console    # talk through the local mic and speaker
"""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from livekit.agents import (  # noqa: E402
    AgentServer,
    AgentSession,
    CloseEvent,
    ConversationItemAddedEvent,
    ErrorEvent,
    JobContext,
    JobProcess,
    UserInputTranscribedEvent,
    UserStateChangedEvent,
    cli,
    llm,
    room_io,
)
from livekit.plugins import (  # noqa: E402
    deepgram,
    google,
    groq,
    noise_cancellation,
    sarvam,
    silero,
)

from dotenv import load_dotenv  # noqa: E402

from config.settings import LOGS_DIR, ROOT_DIR, Settings, load_settings  # noqa: E402
from src.call_log import CallLog, build_analytics, new_call_id  # noqa: E402
from src.language import (  # noqa: E402
    LanguageConfig,
    LanguageState,
    load_language_config,
    make_replacer,
    script_language,
)
from src.meetings import MeetingStore, load_meeting_config  # noqa: E402
from src.post_call import load_post_call_config, run_post_call  # noqa: E402
from src.presale_agent import PresaleAgent  # noqa: E402
from src.robustness import (  # noqa: E402
    NoSpeechWatcher,
    RobustnessConfig,
    load_robustness_config,
)
from src.scenario import Scenario, load_scenario  # noqa: E402
from src.scope_guard import load_scope_guard  # noqa: E402
from src.topics import load_topic_tagger  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("voicebot")

server = AgentServer()

# Do not repeat the spoken provider-error fallback more often than this.
ERROR_FALLBACK_COOLDOWN_S = 8.0


def _make_llm(provider: str, model: str | None):
    kwargs = {"model": model} if model else {}
    if provider == "groq":
        return groq.LLM(**kwargs)
    return google.LLM(**kwargs)


def build_llm(settings: Settings):
    """Return the LLM for ``LLM_PROVIDER``, wrapped with the fallback LLM if one is set.

    LiveKit's ``FallbackAdapter`` switches to the next LLM when a call fails or
    times out (for example a Groq 429 rate limit), so the caller still gets a reply.
    """
    primary = _make_llm(settings.llm_provider, settings.llm_model)
    if not settings.llm_fallback_provider:
        logger.info("LLM: %s (no fallback)", settings.llm_provider)
        return primary
    fallback = _make_llm(settings.llm_fallback_provider, settings.llm_fallback_model)
    logger.info(
        "LLM: %s, fallback %s (%s)",
        settings.llm_provider, settings.llm_fallback_provider, settings.llm_fallback_model,
    )
    return llm.FallbackAdapter([primary, fallback])


def build_noise_cancellation(mode: str):
    """Return LiveKit's noise-cancellation options for ``mode`` ("nc", "bvc", "off")."""
    if mode == "nc":
        return noise_cancellation.NC()
    if mode == "bvc":
        return noise_cancellation.BVC()
    return None


def prewarm(proc: JobProcess) -> None:
    """Load heavy, reusable objects once per worker process.

    Doing this here (not inside the session) keeps blocking work, such as
    model loading, file reads and SSL setup, off the live audio event loop.
    """
    settings = load_settings()
    proc.userdata["settings"] = settings
    proc.userdata["scenario"] = load_scenario(settings.scenario)
    proc.userdata["language"] = load_language_config()
    proc.userdata["robustness"] = load_robustness_config()
    proc.userdata["topics"] = load_topic_tagger()
    proc.userdata["post_call"] = load_post_call_config()
    meeting_config = load_meeting_config()
    proc.userdata["meeting_config"] = meeting_config
    proc.userdata["meeting_store"] = MeetingStore(LOGS_DIR / meeting_config.file)
    company = proc.userdata["scenario"].config["company"]
    proc.userdata["scope_guard"] = load_scope_guard(
        company=company["name"], company_hi=company.get("name_hi", company["name"])
    )
    proc.userdata["vad"] = silero.VAD.load()
    proc.userdata["llm"] = build_llm(settings)


server.setup_fnc = prewarm


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    """Start a voice session in the room that LiveKit assigned to this job."""
    scenario: Scenario = ctx.proc.userdata["scenario"]
    language: LanguageConfig = ctx.proc.userdata["language"]
    robustness: RobustnessConfig = ctx.proc.userdata["robustness"]
    voice = scenario.config["voice"]
    stt_cfg = scenario.config["stt"]
    turn_cfg = scenario.config["turn"]
    delays = {
        "en": turn_cfg["min_endpointing_delay"],
        "hi": turn_cfg.get("min_endpointing_delay_hi", turn_cfg["min_endpointing_delay"]),
    }
    call_id = new_call_id(ctx.room.name)
    call_log = CallLog(LOGS_DIR / "calls" / call_id, call_id, scenario.name)
    call_log.start()
    logger.info("Starting %s session, call id %s", scenario.name, call_id)

    session = AgentSession(
        stt=deepgram.STT(
            model=stt_cfg["model"],
            language=stt_cfg["language"],
            endpointing_ms=stt_cfg["endpointing_ms"],
        ),
        llm=ctx.proc.userdata["llm"],
        tts=sarvam.TTS(
            target_language_code=voice["language_codes"]["en"],
            model=voice["model"],
            speaker=voice["speaker"],
            pace=voice["pace"],
        ),
        vad=ctx.proc.userdata["vad"],
        turn_handling={
            # Local VAD turn detection and interruption handling. The defaults
            # ("adaptive") call LiveKit's hosted gateway and may use its credits.
            "turn_detection": "vad",
            "interruption": {"mode": "vad"},
            "endpointing": {"min_delay": delays["en"]},
        },
        # Keep the default markdown/emoji filters and also replace typographic
        # characters (non-breaking hyphens, curly quotes) that the TTS misreads.
        tts_text_transforms=[
            "filter_markdown",
            "filter_emoji",
            make_replacer(language.tts_replacements),
        ],
        # The caller counts as "away" after this much silence (no-speech reprompt).
        user_away_timeout=robustness.no_speech_timeout_s,
    )
    language_state = LanguageState(config=language)
    scope_guard = ctx.proc.userdata["scope_guard"].fresh()
    agent = PresaleAgent(
        instructions=scenario.system_prompt,
        language_state=language_state,
        tts_language_codes=voice["language_codes"],
        endpointing_delays=delays,
        scope_guard=scope_guard,
        robustness=robustness,
        topics=ctx.proc.userdata["topics"],
        call_log=call_log,
        meeting_store=ctx.proc.userdata["meeting_store"],
        meeting_config=ctx.proc.userdata["meeting_config"],
    )

    async def say_and_wait(text: str) -> None:
        await session.say(text)

    async def end_call() -> None:
        session.shutdown()

    watcher = NoSpeechWatcher(
        robustness,
        say=say_and_wait,
        end_call=end_call,
        language=lambda: language_state.current,
        on_event=lambda kind: call_log.event(kind),
    )
    last_error_fallback = 0.0

    @session.on("user_input_transcribed")
    def _remember_stt_language(ev: UserInputTranscribedEvent) -> None:
        # Deepgram's detected language breaks ties in the switch policy.
        if ev.is_final and ev.language:
            agent.last_stt_language = str(ev.language)

    @session.on("conversation_item_added")
    def _log_item(ev: ConversationItemAddedEvent) -> None:
        item = ev.item
        if not isinstance(item, llm.ChatMessage):
            return
        try:
            metrics = dict(item.metrics) if item.metrics else None
            if item.role == "assistant":
                text = item.text_content or ""
                call_log.assistant_turn(
                    text,
                    language=script_language(text),
                    interrupted=bool(item.interrupted),
                    message_id=item.id,
                    metrics=metrics,
                )
            elif item.role == "user":
                call_log.message_metrics("user", item.id, metrics)
        except Exception:  # logging must never break the call
            logger.exception("could not log a conversation item")

    @session.on("user_state_changed")
    def _on_user_state(ev: UserStateChangedEvent) -> None:
        watcher.on_user_state(ev.new_state)

    @session.on("error")
    def _on_error(ev: ErrorEvent) -> None:
        nonlocal last_error_fallback
        error = ev.error
        kind = getattr(error, "type", type(error).__name__)
        recoverable = bool(getattr(error, "recoverable", False))
        logger.warning("provider error type=%s recoverable=%s", kind, recoverable)
        call_log.event("provider_error", error_type=kind, recoverable=recoverable)
        if recoverable:
            return  # LiveKit retries by itself
        if kind == "tts_error":
            # The fallback phrase would be spoken by the same failing TTS, so do not
            # try. Most likely cause on the free tier: Sarvam credits used up.
            logger.error(
                "TTS provider failing: the caller can hear nothing. Check the Sarvam "
                "credit balance and key (HTTP 402/429 means the free credit or rate limit is used up)."
            )
            call_log.event("tts_failure")
            return
        now = time.monotonic()
        if now - last_error_fallback < ERROR_FALLBACK_COOLDOWN_S:
            return
        last_error_fallback = now
        try:
            session.say(
                robustness.phrase("provider_error", language_state.current),
                add_to_chat_ctx=False,
            )
        except Exception:  # the TTS itself may be the failing provider
            logger.exception("could not speak the provider-error fallback")

    @session.on("close")
    def _on_close(ev: CloseEvent) -> None:
        logger.info("session closed reason=%s error=%s", ev.reason, bool(ev.error))
        call_log.event("session_closed", reason=str(ev.reason), error=bool(ev.error))
        # Closing the session does not end the job: without this the agent would
        # stay in the room and the analytics would wait for Ctrl+C. Repeated
        # calls are safe (LiveKit ignores a second shutdown request).
        ctx.shutdown(reason=f"session closed: {ev.reason}")

    async def write_analytics() -> None:
        await watcher.aclose()
        # One short LLM call for the lead details and the summary. run_post_call
        # never raises and has its own timeout, so the analytics are always written.
        extracted = await run_post_call(
            ctx.proc.userdata["llm"],
            call_log.turns,
            call_log.events,
            ctx.proc.userdata["post_call"],
        )
        lead, summary = extracted["lead"], extracted["summary"]
        call_log.event("lead_extracted", **lead)
        call_log.event("call_summary", **summary)
        analytics = build_analytics(
            call_log,
            ended_at=time.time(),
            start_language="en",
            end_language=language_state.current,
            language_switches=list(language_state.switches),
            scope_counts=dict(scope_guard.counts),
            lead=lead,
            summary=summary,
        )
        await call_log.aclose(analytics)

    ctx.add_shutdown_callback(write_analytics)

    nc = build_noise_cancellation(robustness.noise_cancellation)
    logger.info(
        "noise cancellation: %s (applies to room audio in dev mode; console mode uses the local mic)",
        robustness.noise_cancellation,
    )
    await session.start(
        agent=agent,
        room=ctx.room,
        room_options=room_io.RoomOptions(
            audio_input=room_io.AudioInputOptions(noise_cancellation=nc)
        ),
    )
    # Fixed greeting spoken straight through the TTS (no LLM call), so the
    # first words are instant and cannot be cut off by a barge-in.
    await session.say(scenario.greeting("en"), allow_interruptions=False)


def load_environment(env_file: Path | None = None) -> None:
    """Load ``.env`` into the process environment before the worker starts.

    LiveKit reads ``LIVEKIT_URL``, ``LIVEKIT_API_KEY`` and ``LIVEKIT_API_SECRET``
    from the environment as soon as ``dev`` or ``start`` runs, which is before
    ``prewarm`` loads the settings. Values already set in the shell are kept.
    Job processes inherit the environment, so this is done once, here.
    """
    load_dotenv(env_file or ROOT_DIR / ".env")


if __name__ == "__main__":
    load_environment()
    cli.run_app(server)
