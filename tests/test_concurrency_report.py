"""Offline tests for scripts/concurrency_report.py (temporary files only)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from scripts import concurrency_report as cr


def dt(minute: int, second: int = 0) -> datetime:
    return datetime(2026, 12, 8, 10, minute, second, tzinfo=timezone.utc)


def test_max_overlap_counts_simultaneous_windows() -> None:
    windows = [(dt(0), dt(5)), (dt(1), dt(4)), (dt(2), dt(3))]
    assert cr.max_overlap(windows) == 3
    assert cr.max_overlap([(dt(0), dt(1)), (dt(2), dt(3))]) == 1
    assert cr.max_overlap([(dt(0), dt(1)), (dt(1), dt(2))]) == 1  # touching is not overlapping
    assert cr.max_overlap([]) == 0


def make_call(root: Path, name: str, start: datetime, end: datetime, events: list[str]) -> Path:
    call = root / name
    call.mkdir(parents=True)
    analytics = {
        "started_at": start.isoformat(),
        "ended_at": end.isoformat(),
        "latency": {"e2e": {"count": 2, "max_ms": 1500}, "tts_ttfb": {"max_ms": 300}},
    }
    (call / "analytics.json").write_text(json.dumps(analytics), encoding="utf-8")
    (call / "events.jsonl").write_text("\n".join(json.dumps({"event": e}) for e in events), encoding="utf-8")
    return call


def test_summarise_counts_errors_and_overlap(tmp_path: Path) -> None:
    calls = [
        make_call(tmp_path, "a", dt(0), dt(5), ["provider_error"]),
        make_call(tmp_path, "b", dt(1), dt(6), []),
        make_call(tmp_path, "c", dt(2), dt(7), ["tts_failure", "provider_error"]),
    ]
    result = cr.summarise(calls)
    assert result["max_simultaneous_sessions"] == 3
    assert result["provider_error_events"] == 2 and result["tts_failure_events"] == 1
    assert result["slowest_end_to_end_ms"] == 1500
    assert result["calls_analysed"] == 3


def test_summarise_handles_a_call_without_analytics(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    result = cr.summarise([tmp_path / "empty"])
    assert result["calls_analysed"] == 0 and result["slowest_end_to_end_ms"] == "not measured"
