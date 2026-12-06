
"""Hello-world voice agent (Phase 0).

A minimal LiveKit voice pipeline used only to prove the stack works end to
end: Silero VAD -> Deepgram STT -> LLM -> Sarvam TTS. The real Presale
agent replaces this in Phase 1.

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

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("voicebot")

HELLO_INSTRUCTIONS = (
    "You are a friendly voice assistant. Reply in one or two short sentences. "
    "Be polite and respectful at all times."
)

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
    proc.userdata["vad"] = silero.VAD.load()
    proc.userdata["llm"] = build_llm(settings)


server.setup_fnc = prewarm


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    """Start a voice session in the room that LiveKit assigned to this job."""
    settings: Settings = ctx.proc.userdata["settings"]
    logger.info("Starting hello-world session (scenario=%s)", settings.scenario)

    session = AgentSession(
        stt=deepgram.STT(model="nova-3", language="multi"),
        llm=ctx.proc.userdata["llm"],
        tts=sarvam.TTS(target_language_code="en-IN"),
        vad=ctx.proc.userdata["vad"],
        turn_handling={
            # Local VAD turn detection and interruption handling. The defaults
            # ("adaptive") call LiveKit's hosted gateway and may use its credits.
            "turn_detection": "vad",
            "interruption": {"mode": "vad"},
        },
    )
    await session.start(agent=Agent(instructions=HELLO_INSTRUCTIONS), room=ctx.room)
    # Fixed greeting spoken straight through the TTS (no LLM call), so the
    # voice output can be tested on its own and cannot be cut off by a barge-in.
    await session.say(
        "Hello! Welcome. I am your assistant. How can I help you today?",
        allow_interruptions=False,
    )


if __name__ == "__main__":
    cli.run_app(server)
