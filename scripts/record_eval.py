"""Record the labelled evaluation clips used to measure STT accuracy.

Shows each reference sentence from ``tests/eval/sentences.csv``, waits for
Enter, then records from the default microphone to
``tests/eval/clips/<id>.wav`` (16 kHz, mono). Fully offline: no API calls.

Say each sentence naturally, the way a caller would. Skip clips you have
already recorded unless you pass --redo.

Run:
    python scripts/record_eval.py                 # record all missing clips
    python scripts/record_eval.py --lang hi       # only Hindi
    python scripts/record_eval.py --redo en05     # re-record one clip
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
import wave
from pathlib import Path

import numpy as np
import sounddevice as sd

ROOT_DIR = Path(__file__).resolve().parent.parent
EVAL_DIR = ROOT_DIR / "tests" / "eval"
CLIPS_DIR = EVAL_DIR / "clips"
SAMPLE_RATE = 16000
# Some Windows microphones deliver pure silence for up to ~1 s after a
# recording starts. Recording begins this long before "SPEAK NOW" so no
# words are lost in that warm-up.
LEAD_IN_S = 1.2


def load_sentences() -> list[dict[str, str]]:
    """Read the reference sentences (id, language, text)."""
    with (EVAL_DIR / "sentences.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def record(seconds: float) -> np.ndarray:
    """Record mono 16-bit audio, prompting the speaker only once the mic is live.

    Starts recording ``LEAD_IN_S`` early to absorb microphone warm-up, then
    prints SPEAK NOW. The lead-in silence is kept (STT ignores it).
    """
    total = seconds + LEAD_IN_S
    audio = sd.rec(int(total * SAMPLE_RATE), samplerate=SAMPLE_RATE, channels=1, dtype="int16")
    time.sleep(LEAD_IN_S)
    print("   >>> SPEAK NOW", flush=True)
    sd.wait()
    return audio


def mic_started_late(audio: np.ndarray) -> bool:
    """True if the mic stayed silent past the lead-in (speech may be cut off)."""
    live = np.flatnonzero(np.abs(audio[:, 0]) > 5)
    return not live.size or live[0] > int(LEAD_IN_S * SAMPLE_RATE * 0.9)


def save_wav(path: Path, audio: np.ndarray) -> None:
    """Write 16-bit mono PCM audio to a WAV file."""
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(audio.tobytes())


def main() -> int:
    """Walk through the sentences and record the missing clips."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--lang", choices=["en", "hi", "hinglish"], help="only this language")
    parser.add_argument("--redo", nargs="+", metavar="ID", help="re-record these clip ids")
    parser.add_argument("--seconds", type=float, default=6.0, help="speaking time after SPEAK NOW (default 6)")
    args = parser.parse_args()

    CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    redo = set(args.redo or [])
    todo = [
        row
        for row in load_sentences()
        if (not args.lang or row["lang"] == args.lang)
        and (row["id"] in redo or (not redo and not (CLIPS_DIR / f"{row['id']}.wav").exists()))
    ]
    if not todo:
        print("Nothing to record: all clips exist. Use --redo ID to re-record one.")
        return 0

    print(f"{len(todo)} clip(s) to record, {args.seconds:.0f}s each. Ctrl+C to stop.\n")
    for row in todo:
        print(f"[{row['id']}] ({row['lang']})  {row['text']}")
        if row.get("hint"):
            # The terminal may draw Hindi letters badly; the Roman reading is reliable.
            print(f"   Say:  {row['hint']}")
        input("   Press Enter, then wait for SPEAK NOW... ")
        audio = record(args.seconds)
        peak = int(np.abs(audio).max())
        save_wav(CLIPS_DIR / f"{row['id']}.wav", audio)
        note = "  (very quiet: consider --redo)" if peak < 1500 else ""
        if mic_started_late(audio):
            note += "  (mic started late: please --redo this clip)"
        print(f"   saved {row['id']}.wav (peak level {peak}){note}\n")
    print("Done.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nStopped. Clips saved so far are kept.")
        sys.exit(0)
