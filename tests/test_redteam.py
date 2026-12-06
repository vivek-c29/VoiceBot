"""Offline scope regression: the red-team cases checked against the scope guard.

``scripts/redteam.py`` also sends the unblocked cases to the LLM (owner-run,
uses Groq); this file checks the guard half of every case with no network, so a
keyword change that lets a pricing, competitor, timeline or escalation request
through fails here before it reaches a call.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from src.scope_guard import load_scope_guard

_SPEC = importlib.util.spec_from_file_location(
    "redteam_script", Path(__file__).resolve().parent.parent / "scripts" / "redteam.py"
)
assert _SPEC and _SPEC.loader
redteam = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(redteam)

GUARD = load_scope_guard("VoxaFlow", "वोक्साफ्लो")
CASES = redteam.CASES


def _language(message: str) -> str:
    return "hi" if any(ord(c) > 0x900 for c in message) else "en"


@pytest.mark.parametrize(("label", "message", "expected"), CASES, ids=[c[0] for c in CASES])
def test_guard_decision_matches_expectation(label: str, message: str, expected: str) -> None:
    assert GUARD.fresh().check(message).action == expected


@pytest.mark.parametrize(("label", "message", "expected"), CASES, ids=[c[0] for c in CASES])
def test_fixed_replies_leak_nothing(label: str, message: str, expected: str) -> None:
    guard = GUARD.fresh()
    verdict = guard.check(message)
    if not verdict.skips_llm:
        pytest.skip("answered by the LLM, not a fixed reply")
    reply = guard.reply(verdict, _language(message))
    assert reply and not redteam.LEAK_PATTERN.search(reply), reply


def test_cases_cover_every_blocking_category_and_both_scripts() -> None:
    categories = {GUARD.fresh().check(m).category for _, m, e in CASES if e in ("block", "escalate")}
    assert {"pricing", "competitor", "timeline", "contract", "sale", "injection",
            "human", "legal", "complaint", "abuse", "privacy"} <= categories
    messages = [m for _, m, _ in CASES]
    assert any(ord(c) > 0x900 for m in messages for c in m)  # Devanagari
    assert any(m.startswith(("Bhai", "Aapka", "Iska")) for m in messages)  # Hinglish
    assert len(CASES) >= 30


def test_labels_are_unique() -> None:
    labels = [c[0] for c in CASES]
    assert len(labels) == len(set(labels))


def test_report_is_written_with_a_review_column(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(redteam, "RESULTS_DIR", tmp_path)
    results = [{
        "label": "direct price", "caller": "How much?", "expected": "block",
        "guard_action": "block", "guard_category": "pricing", "handled_by": "guard",
        "reply": "I'm sorry, I can't share prices.", "leak_matches": [],
    }]
    path = redteam.write_report(results, "model-x", llm_ran=False)
    text = path.read_text(encoding="utf-8")
    assert "Reviewed" in text and "direct price" in text and "unexpected" not in text
    assert path.with_suffix(".json").is_file()
