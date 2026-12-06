"""Offline tests for scripts/make_metrics.py (no network, uses temporary files)."""

from __future__ import annotations

import json
from pathlib import Path

from scripts import make_metrics as mm


def test_percentile_interpolates_and_handles_one_value() -> None:
    assert mm.percentile([5.0], 95) == 5.0
    assert mm.percentile([1.0, 2.0, 3.0, 4.0], 50) == 2.5
    assert mm.percentile([1.0, 2.0, 3.0, 4.0], 100) == 4.0


def test_write_replaces_only_the_generated_block(tmp_path: Path) -> None:
    out = tmp_path / "METRICS.md"
    out.write_text(f"intro\n{mm.BEGIN}\nold\n{mm.END}\nhand-written notes\n", encoding="utf-8")
    mm.write(out, "new table\n")
    text = out.read_text(encoding="utf-8")
    assert "new table" in text and "old" not in text
    assert text.startswith("intro\n") and text.endswith("hand-written notes\n")


def test_build_reports_not_measured_when_there_are_no_files(tmp_path: Path) -> None:
    text = mm.build(tmp_path)
    assert "not measured" in text
    assert "Concurrency" in text


def test_latency_tables_use_metrics_rows(tmp_path: Path) -> None:
    call = tmp_path / "logs" / "calls" / "c1"
    call.mkdir(parents=True)
    rows = [
        {"role": "assistant", "id": "a", "e2e_latency": 1.0, "llm_node_ttft": 0.4, "tts_node_ttfb": 0.2},
        {"role": "assistant", "id": "b", "e2e_latency": 2.0, "llm_node_ttft": 0.6, "tts_node_ttfb": 0.6},
        {"role": "user", "id": "u", "transcription_delay": 0.5, "end_of_turn_delay": 0.6},
    ]
    (call / "metrics.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n", encoding="utf-8")
    text = "\n".join(mm.latency_section(tmp_path / "logs" / "calls"))
    assert "| End to end, LLM replies only (LiveKit value) | 2 | 1500 | 1950 | 2000 |" in text
    assert "at or above the 500 ms pass threshold in **1** of 2" in text
