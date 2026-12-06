
"""Presale voice agent (step 1.1: English voice pipeline).

LiveKit voice pipeline: Silero VAD -> Deepgram STT -> LLM -> Sarvam TTS.
The persona, prompt, voice and facts come from the selected scenario in
``config/`` (``SCENARIO`` in ``.env``). Hindi switching is added in 1.2.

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
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    JobProcess,
    cli,
)
from livekit.plugins import deepgram, google, groq, sarvam, silero  # noqa: E402

from config.settings import Settings, load_settings  # noqa: E402
from src.scenario import Scenario, load_scenario  # noqa: E402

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
    proc.userdata["vad"] = silero.VAD.load()
    proc.userdata["llm"] = build_llm(settings)


server.setup_fnc = prewarm


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    """Start a voice session in the room that LiveKit assigned to this job."""
    scenario: Scenario = ctx.proc.userdata["scenario"]
    voice = scenario.config["voice"]
    stt_cfg = scenario.config["stt"]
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
            "endpointing": {"min_delay": scenario.config["turn"]["min_endpointing_delay"]},
        },
    )
    await session.start(
        agent=Agent(instructions=scenario.system_prompt), room=ctx.room
    )
    # Fixed greeting spoken straight through the TTS (no LLM call), so the
    # first words are instant and cannot be cut off by a barge-in.
    await session.say(scenario.greeting("en"), allow_interruptions=False)


if __name__ == "__main__":
    cli.run_app(server)
