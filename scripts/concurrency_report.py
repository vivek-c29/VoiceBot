"""Summarise a concurrency run from the call logs. Offline: no network, no credits.

Run the agent (``python src/main.py dev``), open 3 Agents Playground sessions at
the same time (see docs/CONCURRENCY_TEST.md), end them, then run:

    python scripts/concurrency_report.py --last 3 --memory-before-mb 450 --memory-after-mb 520

It reads the newest ``--last`` call folders in ``logs/calls/`` and works out how
many sessions overlapped, how many provider or TTS errors were logged and the
slowest replies. The result is written to ``tests/concurrency/results/`` where
``scripts/make_metrics.py`` picks it up. Memory is not logged by the agent, so
read it from Task Manager (the python processes) and pass it in.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read a JSON-lines file, skipping blank or broken lines."""
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def max_overlap(windows: list[tuple[datetime, datetime]]) -> int:
    """The largest number of (start, end) windows that were open at the same moment."""
    points = [(start, 1) for start, _ in windows] + [(end, -1) for _, end in windows]
    # An end sorts before a start at the same instant, so touching windows do not overlap.
    points.sort(key=lambda p: (p[0], p[1]))
    current = best = 0
    for _, delta in points:
        current += delta
        best = max(best, current)
    return best


def summarise(call_dirs: list[Path]) -> dict[str, Any]:
    """Build the result dictionary for the given call folders."""
    windows: list[tuple[datetime, datetime]] = []
    provider_errors = tts_failures = fallback_phrases = 0
    e2e_max: list[float] = []
    ttfb_max: list[float] = []
    reply_counts = 0
    for call in call_dirs:
        path = call / "analytics.json"
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        windows.append(
            (datetime.fromisoformat(data["started_at"]), datetime.fromisoformat(data["ended_at"]))
        )
        latency = data.get("latency", {})
        reply_counts += latency.get("e2e", {}).get("count", 0)
        if latency.get("e2e", {}).get("max_ms") is not None:
            e2e_max.append(latency["e2e"]["max_ms"])
        if latency.get("tts_ttfb", {}).get("max_ms") is not None:
            ttfb_max.append(latency["tts_ttfb"]["max_ms"])
        for event in read_jsonl(call / "events.jsonl"):
            kind = event.get("event")
            provider_errors += kind == "provider_error"
            tts_failures += kind == "tts_failure"
    return {
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "calls_analysed": len(windows),
        "calls": [c.name for c in call_dirs],
        "max_simultaneous_sessions": max_overlap(windows) if windows else 0,
        "replies_with_latency": reply_counts,
        "slowest_end_to_end_ms": max(e2e_max) if e2e_max else "not measured",
        "slowest_tts_first_byte_ms": max(ttfb_max) if ttfb_max else "not measured",
        "provider_error_events": provider_errors,
        "tts_failure_events": tts_failures,
    }


def main() -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--last", type=int, default=3, help="how many of the newest calls to analyse")
    parser.add_argument("--calls-dir", type=Path, default=ROOT / "logs" / "calls")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "tests" / "concurrency" / "results")
    parser.add_argument("--memory-before-mb", type=float, help="python process memory before the run (Task Manager)")
    parser.add_argument("--memory-after-mb", type=float, help="python process memory after the run (Task Manager)")
    parser.add_argument("--note", default="", help="what you saw, in one sentence")
    args = parser.parse_args()

    folders = sorted(d for d in args.calls_dir.glob("*") if d.is_dir())[-args.last :]
    if not folders:
        print("no call folders found")
        return 1
    result = summarise(folders)
    result["memory_before_mb"] = args.memory_before_mb if args.memory_before_mb is not None else "not measured"
    result["memory_after_mb"] = args.memory_after_mb if args.memory_after_mb is not None else "not measured"
    if args.note:
        result["owner_note"] = args.note
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result["max_simultaneous_sessions"] < args.last:
        print(
            f"\nWARNING: only {result['max_simultaneous_sessions']} sessions overlapped; "
            f"the test needs {args.last} open at the same time. Not saving the result."
        )
        return 2
    args.out_dir.mkdir(parents=True, exist_ok=True)
    out = args.out_dir / f"concurrency_{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
