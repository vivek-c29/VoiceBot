"""Measure speech-to-text accuracy on the recorded evaluation clips.

Sends each clip in ``tests/eval/clips/`` to Deepgram with the same model and
language settings the live bot uses (from the scenario config), then scores
the transcripts against ``tests/eval/sentences.csv``.

Cost: about 2 minutes of audio in total (a few cents of Deepgram credit).
Key values are never printed.

Note: this uses Deepgram's prerecorded endpoint; the live bot streams. The
streaming model can be slightly less accurate, so treat these numbers as an
upper bound and confirm with live calls.

Writes a JSON file and a readable Markdown report to ``tests/eval/results/``.
Open the .md file in VS Code to read Hindi text properly.

Run:
    python scripts/run_eval.py               # all 20 clips
    python scripts/run_eval.py --only hi03   # just some clips
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from config.settings import load_settings  # noqa: E402
from src.scenario import load_scenario  # noqa: E402
from src.stt_eval import ClipResult, parse_deepgram, score_clip, summarize  # noqa: E402

EVAL_DIR = ROOT_DIR / "tests" / "eval"
CLIPS_DIR = EVAL_DIR / "clips"
RESULTS_DIR = EVAL_DIR / "results"
DEEPGRAM_URL = "https://api.deepgram.com/v1/listen"


def transcribe(path: Path, key: str, model: str, language: str) -> dict:
    """Send one WAV file to Deepgram's prerecorded endpoint; return the JSON."""
    response = httpx.post(
        DEEPGRAM_URL,
        params={"model": model, "language": language, "punctuate": "true", "smart_format": "false"},
        headers={"Authorization": f"Token {key}", "Content-Type": "audio/wav"},
        content=path.read_bytes(),
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


def write_reports(results: list[ClipResult], summary: dict, meta: dict) -> tuple[Path, Path]:
    """Save the results as JSON and as a Markdown report; return both paths."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    json_path = RESULTS_DIR / f"deepgram_{stamp}.json"
    md_path = RESULTS_DIR / f"deepgram_{stamp}.md"

    json_path.write_text(
        json.dumps(
            {"meta": meta, "summary": summary, "clips": [r.__dict__ for r in results]},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    lines = [
        f"# STT evaluation: Deepgram {meta['model']} ({meta['language']})",
        "",
        f"Run: {meta['run_at']} · clips: {len(results)} · endpoint: prerecorded",
        "",
        "## Summary",
        "",
        "| Language | Clips | WER | CER | Accuracy | Target | Pass | Detection |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for label, row in summary.items():
        if label == "overall":
            continue
        target = "-" if row["target_max_wer"] is None else f"WER ≤ {row['target_max_wer']:.0%}"
        passed = "-" if row["passes"] is None else ("yes" if row["passes"] else "**no**")
        lines.append(
            f"| {label} | {row['clips']} | {row['wer']:.1%} | {row['cer']:.1%} | "
            f"{row['accuracy']:.1%} | {target} | {passed} | {row['detection_accuracy']:.0%} |"
        )
    overall = summary.get("overall")
    if overall:
        lines += [
            "",
            f"Language detection overall: **{overall['detection_accuracy']:.0%}** "
            f"(target ≥ {overall['target_min_detection']:.0%}, "
            f"{'pass' if overall['passes'] else 'FAIL'}). Hinglish counts as Hindi.",
        ]
    lines += [
        "",
        "## Clips",
        "",
        "| ID | Label | Detected | WER raw | WER clean | Reference | Heard |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in results:
        mark = "" if r.detection_correct else " ⚠"
        lines.append(
            f"| {r.clip_id} | {r.label} | {r.detected or '?'}{mark} | {r.wer_raw:.0%} | "
            f"{r.wer:.0%} | {r.reference} | {r.hypothesis} |"
        )
    lines += [
        "",
        "WER raw ignores only case and punctuation. WER clean also unifies Hindi spelling "
        "variants, spells out numbers and folds English loanwords to one script.",
    ]
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, md_path


def main() -> int:
    """Transcribe the clips, score them and print a summary."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    load_dotenv(ROOT_DIR / ".env")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--only", nargs="+", metavar="ID", help="only these clip ids")
    args = parser.parse_args()

    key = os.environ.get("DEEPGRAM_API_KEY", "").strip().strip("\"'")
    if not key:
        print("FAIL  DEEPGRAM_API_KEY is empty")
        return 1
    stt_cfg = load_scenario(load_settings().scenario).config["stt"]
    model, language = stt_cfg["model"], stt_cfg["language"]

    with (EVAL_DIR / "sentences.csv").open(encoding="utf-8", newline="") as handle:
        rows = [r for r in csv.DictReader(handle) if not args.only or r["id"] in args.only]

    print(f"Deepgram {model} / {language}: {len(rows)} clip(s)\n")
    results: list[ClipResult] = []
    for row in rows:
        clip = CLIPS_DIR / f"{row['id']}.wav"
        if not clip.exists():
            print(f"SKIP  {row['id']}: clip not recorded")
            continue
        try:
            transcript, detected = parse_deepgram(transcribe(clip, key, model, language))
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            print(f"FAIL  {row['id']}: HTTP {code}")
            if code in (401, 402, 403):
                print("      Stopping: key rejected or out of credit.")
                return 1
            continue
        except httpx.HTTPError as exc:
            print(f"FAIL  {row['id']}: network error ({type(exc).__name__})")
            continue
        result = score_clip(row["id"], row["lang"], row["text"], transcript, detected)
        results.append(result)
        flag = "" if result.detection_correct else "  <- language"
        print(f"{row['id']}  {row['lang']:<8} detected={detected or '?':<3} WER={result.wer:>4.0%}{flag}")

    if not results:
        print("\nNo clips were scored.")
        return 1

    summary = summarize(results)
    print("\nSummary (cleaned scores):")
    for label, row in summary.items():
        if label == "overall":
            print(f"  language detection: {row['detection_accuracy']:.0%} "
                  f"(target >= 95%) {'PASS' if row['passes'] else 'FAIL'}")
            continue
        verdict = "" if row["passes"] is None else ("PASS" if row["passes"] else "FAIL")
        print(f"  {label:<8} WER {row['wer']:.1%}  CER {row['cer']:.1%}  "
              f"accuracy {row['accuracy']:.1%}  {verdict}")

    meta = {"provider": "deepgram", "model": model, "language": language,
            "endpoint": "prerecorded", "run_at": datetime.now().isoformat(timespec="seconds")}
    json_path, md_path = write_reports(results, summary, meta)
    print(f"\nReport: {md_path.relative_to(ROOT_DIR)}  (open in VS Code to read Hindi)")
    print(f"Data:   {json_path.relative_to(ROOT_DIR)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
