
"""Presale voice agent (steps 1.1-1.2: English and Hindi voice pipeline).

LiveKit voice pipeline: Silero VAD -> Deepgram STT -> LLM -> Sarvam TTS.
The persona, prompt, voice and facts come from the selected scenario in
``config/`` (``SCENARIO`` in ``.env``). Language switching (English/Hindi)
follows ``config/language.yaml``; see ``src/presale_agent.py``.

Run (this makes real, credit-using provider calls, so the owner runs it):
    python src/main.py dev        # connect to LiveKit Cloud, test in the Playground
    python src/main.py console    # talk through the local mic and speaker
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from livekit.agents import (  # noqa: E402
    AgentServer,
    AgentSession,
    JobContext,
    JobProcess,
    UserInputTranscribedEvent,
    cli,
)
from livekit.plugins import deepgram, google, groq, sarvam, silero  # noqa: E402

from config.settings import Settings, load_settings  # noqa: E402
from src.language import (  # noqa: E402
    LanguageConfig,
    LanguageState,
    load_language_config,
    make_replacer,
)
from src.presale_agent import PresaleAgent  # noqa: E402
from src.scenario import Scenario, load_scenario  # noqa: E402
from src.scope_guard import load_scope_guard  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("voicebot")

server = AgentServer()


def build_llm(settings: Settings):
    """Return the LLM for ``LLM_PROVIDER``, using ``LLM_MODEL`` if it is set."""
    kwargs = {"model": settings.llm_model} if settings.llm_model else {}
    if settings.llm_provider == "groq":
        return groq.LLM(**kwargs)
    return google.LLM(**kwargs)


def prewarm(proc: JobProcess) -> None:
    """Load heavy, reusable objects once per worker process.

    Doing this here (not inside the session) keeps blocking work, such as
    model loading and SSL setup, off the live audio event loop.
    """
    settings = load_settings()
    proc.userdata["settings"] = settings
    proc.userdata["scenario"] = load_scenario(settings.scenario)
    proc.userdata["language"] = load_language_config()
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
    voice = scenario.config["voice"]
    stt_cfg = scenario.config["stt"]
    turn_cfg = scenario.config["turn"]
    delays = {
        "en": turn_cfg["min_endpointing_delay"],
        "hi": turn_cfg.get("min_endpointing_delay_hi", turn_cfg["min_endpointing_delay"]),
    }
    logger.info("Starting %s session", scenario.name)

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
    )
    agent = PresaleAgent(
        instructions=scenario.system_prompt,
        language_state=LanguageState(config=language),
        tts_language_codes=voice["language_codes"],
        endpointing_delays=delays,
        scope_guard=ctx.proc.userdata["scope_guard"].fresh(),
    )

    @session.on("user_input_transcribed")
    def _remember_stt_language(ev: UserInputTranscribedEvent) -> None:
        # Deepgram's detected language breaks ties in the switch policy.
        if ev.is_final and ev.language:
            agent.last_stt_language = str(ev.language)

    await session.start(agent=agent, room=ctx.room)
    # Fixed greeting spoken straight through the TTS (no LLM call), so the
    # first words are instant and cannot be cut off by a barge-in.
    await session.say(scenario.greeting("en"), allow_interruptions=False)


if __name__ == "__main__":
    cli.run_app(server)
