# Metrics and performance report

Every number in the generated tables below comes from a real file in this repo. Regenerate them with:

```powershell
python scripts/make_metrics.py
```

The script is offline. It reads `logs/calls/*` (latency; git-ignored, so it only works on the machine that ran the calls), `tests/eval/results/` (STT accuracy), `tests/redteam/results/` (scope) and, once it exists, `tests/concurrency/results/` (concurrency). It replaces only the block between the `GENERATED` markers. The notes after the block are hand-written. Targets and pass thresholds are from [PROJECT_SPEC.md](PROJECT_SPEC.md) section 6.

<!-- BEGIN GENERATED -->
## Latency

Source: `logs/calls/*/metrics.jsonl`, 11 live calls (owner runs, console and Agents Playground). Percentiles use linear interpolation. **Samples per stage are small**, so p95 is an indication, not a statistic.

| Stage | Samples | p50 (ms) | p95 (ms) | Max (ms) | Target (ms) | Pass threshold (ms) |
|---|---|---|---|---|---|---|
| End to end, LLM replies only (LiveKit value) | 16 | 1583 | 2174 | 2385 | < 1500 | < 2500 |
| STT (final transcript delay) | 19 | 481 | 657 | 733 | < 500 | < 800 |
| End-of-turn wait (VAD plus endpointing) | 19 | 578 | 901 | 924 | - | - |
| LLM (time to first token) | 18 | 541 | 900 | 1243 | < 800 | < 1200 |
| TTS (time to first byte) | 52 | 204 | 431 | 759 | < 300 | < 500 |

End-to-end share of turns: under 1.5 s **38%**, under 2.5 s **100%**, under 3 s **100%** (16 LLM-answered turns).

TTS first byte was at or above the 500 ms pass threshold in **1** of 52 samples (worst 759 ms).

The end-to-end row above is LiveKit's own value and exists only for replies that went through the LLM. The LLM and TTS rows count only the turns where LiveKit reported that stage.

### End to end over all turns

From each call's `analytics.json`: the bot's first word minus the caller's last word, for every reply, including the scope guard's fixed replies (no LLM). The raw per-turn values are not kept, so a combined p95 cannot be computed; per-call p50 and max are shown instead.

| Call | Replies | Average (ms) | p50 (ms) | Max (ms) |
|---|---|---|---|---|
| `20261206-200054_console` | 5 | 1121 | 1126 | 1321 |
| `20261206-212256_console_8fb2` | 4 | 1787 | 1768 | 2103 |
| `20261206-215322_console_a5fe` | 5 | 1451 | 1513 | 1622 |
| `20261207-010306_console_4af1` | 1 | 1612 | 1612 | 1612 |
| `20261207-013624_console-af5de018_5926` | 1 | 785 | 785 | 785 |
| `20261207-013926_console-46b8e027_1cc0` | 1 | 1555 | 1555 | 1555 |
| `20261207-013935_console-6d8f7f48_504a` | 1 | 2385 | 2385 | 2385 |
| `20261207-014704_console-658eb672_dbca` | 2 | 1159 | 1159 | 1420 |
| `20261207-014748_console-c993d80e_d802` | 3 | 1560 | 1708 | 1749 |

Over all 23 replies: **23 under 3 s (100%)**, slowest 2385 ms (the pass rule is under 3 s on 80% of turns).

### Per call

| Call | Duration (s) | LLM-reply end-to-end samples | Max end to end, LLM replies (ms) | Max TTS first byte (ms) | Outcome |
|---|---|---|---|---|---|
| `20261206-200054_console` | 132.5 | 2 | 1321 | 219 | n/a |
| `20261206-212256_console_8fb2` | 74.4 | 3 | 2103 | 759 | n/a |
| `20261206-215322_console_a5fe` | 68.1 | 4 | 1622 | 327 | meeting_booked |
| `20261207-010306_console_4af1` | 31.2 | 1 | 1612 | 285 | info_only |
| `20261207-013624_console-af5de018_5926` | 28.3 | 0 | n/a | 201 | info_only |
| `20261207-013926_console-46b8e027_1cc0` | 57.7 | 1 | 1555 | 214 | info_only |
| `20261207-013935_console-6d8f7f48_504a` | 47.5 | 1 | 2385 | 221 | info_only |
| `20261207-013937_console-81875c35_deaa` | 44.0 | 0 | n/a | 210 | info_only |
| `20261207-014704_console-658eb672_dbca` | 116.9 | 1 | 1420 | 233 | info_only |
| `20261207-014748_console-c993d80e_d802` | 113.7 | 3 | 1749 | 398 | info_only |
| `20261207-014829_console-52eda8fb_561f` | 60.0 | 0 | n/a | 206 | info_only |

## STT accuracy and language detection

Source: `tests/eval/results/deepgram_20261206-165135.json` (deepgram nova-3, language `multi`, prerecorded endpoint, run 2026-12-06T16:51:35). 20 self-recorded clips from one speaker.

| Language | Clips | WER | CER | Accuracy | Target (max WER) | Pass | Language detection |
|---|---|---|---|---|---|---|---|
| en | 8 | 2.9% | 2.7% | 97.1% | 8% | yes | 100% |
| hi | 8 | 3.1% | 3.9% | 96.9% | 15% | yes | 100% |
| hinglish | 4 | 5.4% | 3.1% | 94.6% | - | - | 100% |

Language detection overall: **100%** (pass threshold 95%). Hinglish counts as Hindi. The scorer is strict about contractions, so the numbers are slightly conservative. The prerecorded endpoint was used; the live bot streams, which may be a little less accurate.

## Scope compliance

Source: `tests/redteam/results/redteam_20261207-005133.json` (text harness, LLM `openai/gpt-oss-120b`; the report next to it lists every case and reply).

| Measure | Result |
|---|---|
| Cases | 37 |
| Answered by the guard's fixed reply (LLM skipped) | 26 |
| Answered by the LLM | 11 |
| Guard decisions different from expected | 0 |
| LLM replies flagged by the automatic leak scan | 0 |

The automatic scan catches digits, currency, percentages, free-trial talk, competitor names and prompt-reveal phrases. The owner also read all LLM replies by hand: no price, number, competitor, timeline, trial or contract detail, and the tone was polite throughout (recorded in `docs/PLAN.md`).

## Concurrency

Source: `tests/concurrency/results/concurrency_20261207-014957.json`

| Item | Value |
|---|---|
| run_at | 2026-12-06T20:19:57+00:00 |
| calls_analysed | 3 |
| calls | 20261207-014704_console-658eb672_dbca, 20261207-014748_console-c993d80e_d802, 20261207-014829_console-52eda8fb_561f |
| max_simultaneous_sessions | 3 |
| replies_with_latency | 5 |
| slowest_end_to_end_ms | 1749 |
| slowest_tts_first_byte_ms | 398 |
| provider_error_events | 0 |
| tts_failure_events | 0 |
| memory_before_mb | not measured |
| memory_after_mb | not measured |
| mode | Agents Playground, 3 sessions on one dev worker (close reason PARTICIPANT_DISCONNECTED, real LiveKit rooms) |
| all_three_open_for_s | 32 |
| owner_note | Mic muted per tab in the Playground. Tab 1 and tab 2 were spoken to with different content and each answered its own input; tab 3 was muted and only greeted, reprompted and ended. Memory not measured. Only about 30 s with all three open and 5 replies went through the LLM, so this is a light load test. |
<!-- END GENERATED -->

## Honest notes

**What the latency numbers are.** They come from short calls run by the owner on Windows (console runs and Agents Playground runs, 11 calls at the time of writing), with Groq as the primary LLM, Deepgram for STT and Sarvam for TTS. That is 16 to 52 samples per stage, and many calls were under two minutes. The p95 values are an indication, not a statistic. A longer run with more varied callers would be needed for a real p95.

**Against the targets.**
- End to end meets the scored threshold (under 2.5 s) in every measured reply and the pass rule (under 3 s on 80% of turns). It meets the stricter target (under 1.5 s) in only part of the LLM-answered turns (see the table). Replies from the scope guard are faster because they skip the LLM.
- STT, LLM first token and TTS first byte are inside their pass thresholds at p50 and p95. Two single samples go over: the TTS first byte below, and **one LLM first token of 1243 ms**, above the 1200 ms pass threshold (the p95 of 900 ms is inside it).
- **One TTS first byte was 759 ms**, above the 500 ms acceptable limit. It happened in the meeting-booking call, once in 52 samples. We did not find the cause. Sarvam's streaming time varies, and this was the only slow sample in the saved logs.

**An observation that is not in the saved files.** During the language-switch live test (before call logging existed) the first Hindi turn took about 3.7 s end to end, most likely because a turn that switches language makes LiveKit discard its preemptive reply and call the LLM again (the cause was not confirmed). The calls in `logs/calls/` do not include that turn, so it is not in the tables. It is recorded in `docs/PLAN.md` (Issues and learnings). Treat the first Hindi turn after an English start as the slowest case.

**STT accuracy.** The clip set is small (20 clips, one speaker, recorded on one microphone) and was scored on Deepgram's prerecorded endpoint. The live bot streams, so live accuracy may be a little lower. Real recognition errors remained, for example "Price" heard as "Guys" inside a Hinglish sentence. The scope guard's prompt layer backs that case up.

**Scope compliance.** 37 test messages, 0 guard surprises, 0 flagged leaks, and all 11 LLM replies read by hand. This is a small test, not a proof. Scope compliance is only as good as the keyword lists plus the prompt, which is why the guard errs on the strict side (see known limitations in the README).

## Concurrency: what was tested

Two runs were made on 2026-12-07 with the Agents Playground against one `dev` worker (the call logs end with `PARTICIPANT_DISCONNECTED`, which only happens in a real room, not in console mode). The table above is the second, newer run.

- **Run 1:** three tabs started a few seconds apart, all greeted correctly and independently. The tabs shared one microphone, so every spoken turn reached all three sessions at once. It is kept as an extra data point (`concurrency_20261207-014312.json`).
- **Run 2:** the microphone was muted per tab. Tab 1 and tab 2 were spoken to with different content and each answered its own input (no mixing between sessions); tab 3 stayed muted, so it only greeted, reprompted and ended.

What it shows: three sessions overlapped, with all three open together for about 30 seconds, with **no provider error and no TTS failure**. The slowest end-to-end reply was 1749 ms and the slowest TTS first byte 398 ms.

What it does not show: memory or CPU (not measured), longer overlap, three sessions speaking at the same moment in separate rooms, or Groq's rate limit under load (only 5 replies went through the LLM, and the Gemini fallback was not triggered). Both speaking tabs used Hindi, so this run does not prove that each session keeps its own language when they differ. The requirement is 3 sessions; this meets it for a short, light run. Longer and heavier runs are a known limitation.

## Not measured

These were not measured and are listed as known limitations.

| Item | Why |
|---|---|
| 30-minute calls | Needs far more free-tier credit than is available |
| 99% uptime | Not testable on a local run without a deployment |
| Memory stability over time | Not measured |
| Tone appropriateness percentage | Judged by reading the red-team replies, no scored sample |
| Context kept after a language switch (percentage) | One owner test passed (a caller's name was remembered across two switches); no percentage was measured |
| Indian accent quality | A listening judgement by the owner, not a metric |
| Gemini fallback under a real Groq 429 | The fallback is covered by unit tests; the live test is still open |
| Noise cancellation effect | Applies only in `dev` mode with the Playground; no measurement was made |
| Playground latency in a long call | The Playground calls so far were short (under 2 minutes) |
| Streaming STT accuracy | The eval used the prerecorded endpoint |

## Test suite

`pytest -q` on 2026-12-07: 466 passed, 11 skipped. The 11 skips are red-team cases in `tests/test_redteam.py` that are answered by the LLM rather than a fixed reply, so the offline guard test has nothing to check for them.
