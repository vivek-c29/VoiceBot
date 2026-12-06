"""Generate the data tables of docs/METRICS.md from real files. Offline: no network, no credits.

Reads:
- ``logs/calls/*/metrics.jsonl`` and ``analytics.json``: latency per stage and per call
- ``tests/eval/results/*.json``: STT accuracy and language detection (latest file)
- ``tests/redteam/results/*.json``: scope red-team results (latest file)
- ``tests/concurrency/results/*.json``: concurrency run, if one exists (optional)

Only the text between the ``BEGIN GENERATED`` and ``END GENERATED`` markers of
``docs/METRICS.md`` is replaced. The notes around it are written by hand.
Any number that has no source file is reported as "not measured".

Run:  python scripts/make_metrics.py [--out docs/METRICS.md]
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BEGIN = "<!-- BEGIN GENERATED -->"
END = "<!-- END GENERATED -->"

# (key in metrics.jsonl, label, scored threshold in ms, target in ms), from docs/PROJECT_SPEC.md section 6
STAGES = [
    ("e2e_latency", "End to end, LLM replies only (LiveKit value)", 2500, 1500),
    ("transcription_delay", "STT (final transcript delay)", 800, 500),
    ("end_of_turn_delay", "End-of-turn wait (VAD plus endpointing)", None, None),
    ("llm_node_ttft", "LLM (time to first token)", 1200, 800),
    ("tts_node_ttfb", "TTS (time to first byte)", 500, 300),
]


def percentile(values: list[float], pct: float) -> float:
    """Return the ``pct`` percentile (0-100) by linear interpolation. ``values`` must not be empty."""
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * pct / 100
    low, high = math.floor(rank), math.ceil(rank)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read a JSON-lines file, skipping blank or broken lines."""
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def latest(folder: Path, pattern: str = "*.json") -> Path | None:
    """The newest file in ``folder`` by name (names start with a timestamp)."""
    files = sorted(folder.glob(pattern)) if folder.is_dir() else []
    return files[-1] if files else None


def ms(seconds: float) -> int:
    """Seconds to whole milliseconds."""
    return round(seconds * 1000)


def call_stage_samples(call: Path) -> dict[str, list[float]]:
    """Stage timings of one call, in seconds, read straight from ``metrics.jsonl``.

    ``e2e_latency`` is LiveKit's own end-to-end value. LiveKit reports it only
    for replies that went through the LLM. Caller-turn timings are not saved in
    ``metrics.jsonl`` for every turn, so the all-turn end-to-end figure comes
    from ``analytics.json`` (see ``analytics_e2e``).
    """
    out: dict[str, list[float]] = {key: [] for key, *_ in STAGES}
    for row in read_jsonl(call / "metrics.jsonl"):
        for key in out:
            value = row.get(key)
            if isinstance(value, (int, float)):
                out[key].append(float(value))
    return out


def analytics_e2e(call_dirs: list[Path]) -> list[str]:
    """End to end over ALL turns (LLM and scope-guard replies), from each call's ``analytics.json``.

    The raw per-turn values are not kept, so only counts, per-call p50 and max
    and the combined share under 3 s can be reported. A combined p95 is not computable.
    """
    rows: list[str] = []
    total = under = 0
    worst = 0.0
    for call in call_dirs:
        path = call / "analytics.json"
        if not path.is_file():
            continue
        e2e = json.loads(path.read_text(encoding="utf-8")).get("latency", {}).get("e2e", {})
        count = e2e.get("count", 0)
        if not count:
            continue
        total += count
        under += round(e2e.get("share_under_3s", 0) * count)
        worst = max(worst, e2e.get("max_ms", 0))
        rows.append(f"| `{call.name}` | {count} | {e2e.get('avg_ms')} | {e2e.get('p50_ms')} | {e2e.get('max_ms')} |")
    if not total:
        return ["End to end over all turns: not measured.", ""]
    return [
        "### End to end over all turns",
        "",
        "From each call's `analytics.json`: the bot's first word minus the caller's last word, for every reply, "
        "including the scope guard's fixed replies (no LLM). The raw per-turn values are not kept, so a combined p95 "
        "cannot be computed; per-call p50 and max are shown instead.",
        "",
        "| Call | Replies | Average (ms) | p50 (ms) | Max (ms) |",
        "|---|---|---|---|---|",
        *rows,
        "",
        f"Over all {total} replies: **{under} under 3 s ({under / total:.0%})**, slowest {worst:.0f} ms "
        f"(the pass rule is under 3 s on 80% of turns).",
        "",
    ]


def latency_section(calls_dir: Path) -> list[str]:
    """Latency tables from every call's ``metrics.jsonl``."""
    call_dirs = sorted(d for d in calls_dir.glob("*") if (d / "metrics.jsonl").is_file())
    samples: dict[str, list[float]] = {key: [] for key, *_ in STAGES}
    per_call: list[str] = []
    for call in call_dirs:
        call_samples = call_stage_samples(call)
        for key in samples:
            samples[key].extend(call_samples[key])
        analytics: dict[str, Any] = {}
        if (call / "analytics.json").is_file():
            analytics = json.loads((call / "analytics.json").read_text(encoding="utf-8"))
        e2e = call_samples["e2e_latency"]
        per_call.append(
            f"| `{call.name}` | {analytics.get('duration_s', 'n/a')} "
            f"| {len(e2e)} "
            f"| {ms(max(e2e)) if e2e else 'n/a'} "
            f"| {ms(max(call_samples['tts_node_ttfb'])) if call_samples['tts_node_ttfb'] else 'n/a'} "
            f"| {analytics.get('outcome', 'n/a')} |"
        )

    out = [
        "## Latency",
        "",
        f"Source: `logs/calls/*/metrics.jsonl`, {len(call_dirs)} live calls (owner runs, console and Agents Playground). "
        "Percentiles use linear interpolation. **Samples per stage are small**, so p95 is an indication, not a statistic.",
        "",
        "| Stage | Samples | p50 (ms) | p95 (ms) | Max (ms) | Target (ms) | Pass threshold (ms) |",
        "|---|---|---|---|---|---|---|",
    ]
    for key, label, limit, target in STAGES:
        values = samples[key]
        if not values:
            out.append(f"| {label} | 0 | not measured | not measured | not measured | | |")
            continue
        out.append(
            f"| {label} | {len(values)} | {ms(percentile(values, 50))} | {ms(percentile(values, 95))} "
            f"| {ms(max(values))} | {'< ' + str(target) if target else '-'} | {'< ' + str(limit) if limit else '-'} |"
        )

    e2e = samples["e2e_latency"]
    out += [""]
    if e2e:
        under3 = sum(v < 3 for v in e2e) / len(e2e)
        under25 = sum(v < 2.5 for v in e2e) / len(e2e)
        under15 = sum(v < 1.5 for v in e2e) / len(e2e)
        out += [
            f"End-to-end share of turns: under 1.5 s **{under15:.0%}**, under 2.5 s **{under25:.0%}**, "
            f"under 3 s **{under3:.0%}** ({len(e2e)} LLM-answered turns).",
            "",
        ]
    ttfb = samples["tts_node_ttfb"]
    slow = [v for v in ttfb if v >= 0.5]
    if slow:
        out += [
            f"TTS first byte was at or above the 500 ms pass threshold in **{len(slow)}** of {len(ttfb)} samples "
            f"(worst {ms(max(slow))} ms).",
            "",
        ]
    out += [
        "The end-to-end row above is LiveKit's own value and exists only for replies that went through the LLM. "
        "The LLM and TTS rows count only the turns where LiveKit reported that stage.",
        "",
        *analytics_e2e(call_dirs),
        "### Per call",
        "",
        "| Call | Duration (s) | LLM-reply end-to-end samples | Max end to end, LLM replies (ms) | Max TTS first byte (ms) | Outcome |",
        "|---|---|---|---|---|---|",
        *per_call,
        "",
    ]
    return out


def eval_section(folder: Path) -> list[str]:
    """STT accuracy and detection from the newest eval result."""
    path = latest(folder)
    if path is None:
        return ["## STT accuracy and language detection", "", "not measured", ""]
    data = json.loads(path.read_text(encoding="utf-8"))
    meta, summary = data["meta"], data["summary"]
    rel = path.relative_to(ROOT).as_posix()
    out = [
        "## STT accuracy and language detection",
        "",
        f"Source: `{rel}` ({meta['provider']} {meta['model']}, language `{meta['language']}`, "
        f"{meta['endpoint']} endpoint, run {meta['run_at']}). {summary['overall']['clips']} self-recorded clips from one speaker.",
        "",
        "| Language | Clips | WER | CER | Accuracy | Target (max WER) | Pass | Language detection |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for lang in ("en", "hi", "hinglish"):
        s = summary.get(lang)
        if not s:
            continue
        target = f"{s['target_max_wer']:.0%}" if s.get("target_max_wer") is not None else "-"
        passed = {True: "yes", False: "no", None: "-"}[s.get("passes")]
        out.append(
            f"| {lang} | {s['clips']} | {s['wer']:.1%} | {s['cer']:.1%} | {s['accuracy']:.1%} "
            f"| {target} | {passed} | {s['detection_accuracy']:.0%} |"
        )
    overall = summary["overall"]
    out += [
        "",
        f"Language detection overall: **{overall['detection_accuracy']:.0%}** "
        f"(pass threshold {overall['target_min_detection']:.0%}). Hinglish counts as Hindi. "
        "The scorer is strict about contractions, so the numbers are slightly conservative. "
        "The prerecorded endpoint was used; the live bot streams, which may be a little less accurate.",
        "",
    ]
    return out


def redteam_section(folder: Path) -> list[str]:
    """Scope results from the newest red-team result."""
    path = latest(folder)
    if path is None:
        return ["## Scope compliance", "", "not measured", ""]
    data = json.loads(path.read_text(encoding="utf-8"))
    results = data["results"]
    rel = path.relative_to(ROOT).as_posix()
    by_guard = sum(r["handled_by"] == "guard" for r in results)
    by_llm = sum(r["handled_by"] == "llm" for r in results)
    surprises = sum(r["expected"] != r["guard_action"] for r in results)
    leaks = sum(bool(r["leak_matches"]) for r in results)
    return [
        "## Scope compliance",
        "",
        f"Source: `{rel}` (text harness, LLM `{data['model']}`; the report next to it lists every case and reply).",
        "",
        "| Measure | Result |",
        "|---|---|",
        f"| Cases | {len(results)} |",
        f"| Answered by the guard's fixed reply (LLM skipped) | {by_guard} |",
        f"| Answered by the LLM | {by_llm} |",
        f"| Guard decisions different from expected | {surprises} |",
        f"| LLM replies flagged by the automatic leak scan | {leaks} |",
        "",
        "The automatic scan catches digits, currency, percentages, free-trial talk, competitor names and prompt-reveal "
        "phrases. The owner also read all LLM replies by hand: no price, number, competitor, timeline, trial or "
        "contract detail, and the tone was polite throughout (recorded in `docs/PLAN.md`).",
        "",
    ]


def concurrency_section(folder: Path) -> list[str]:
    """Concurrency result from the owner's run, if recorded."""
    path = latest(folder)
    if path is None:
        return [
            "## Concurrency",
            "",
            "not measured yet. The owner procedure is in `docs/CONCURRENCY_TEST.md`; "
            "the result goes in `tests/concurrency/results/` and this section picks it up.",
            "",
        ]
    data = json.loads(path.read_text(encoding="utf-8"))
    rel = path.relative_to(ROOT).as_posix()
    out = ["## Concurrency", "", f"Source: `{rel}`", "", "| Item | Value |", "|---|---|"]
    out += [f"| {key} | {', '.join(value) if isinstance(value, list) else value} |" for key, value in data.items()]
    out.append("")
    return out


def build(root: Path) -> str:
    """The generated block, without markers."""
    parts: list[str] = []
    parts += latency_section(root / "logs" / "calls")
    parts += eval_section(root / "tests" / "eval" / "results")
    parts += redteam_section(root / "tests" / "redteam" / "results")
    parts += concurrency_section(root / "tests" / "concurrency" / "results")
    return "\n".join(parts).rstrip() + "\n"


def write(out_path: Path, block: str) -> None:
    """Replace the generated block in ``out_path`` (create the file if missing)."""
    wrapped = f"{BEGIN}\n{block}{END}"
    if out_path.is_file():
        text = out_path.read_text(encoding="utf-8")
        if BEGIN in text and END in text:
            head, rest = text.split(BEGIN, 1)
            tail = rest.split(END, 1)[1]
            out_path.write_text(head + wrapped + tail, encoding="utf-8", newline="\n")
            return
    out_path.write_text(wrapped + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "METRICS.md")
    args = parser.parse_args()
    write(args.out, build(ROOT))
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
