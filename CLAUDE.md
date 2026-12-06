# CLAUDE.md — Working Rules for This Repo

Multilingual (English + Hindi) **Presale voicebot** built on **LiveKit Agents** (Python) for a company screening assignment.

## Read before doing anything
1. `docs/PROJECT_SPEC.md`: what must be built. It is the source of truth, so do not re-read the PDF unless the spec is unclear.
2. `docs/PLAN.md`: the phases, the feature branches, the current status, and the decisions made so far.

Work only on the **next unchecked item in `docs/PLAN.md`**, unless the owner says otherwise. Do not jump ahead to Phase 2 work before Phase 1 is frozen.

## Hard constraints
- **Zero cost.** Use free tiers and free credits only. Never add a service that needs a billing card or a paid plan. If a free limit blocks progress, stop and tell the owner. Do not work around it with a paid option.
- **No live API calls by Claude.** Free-tier credits are scarce (Sarvam: ₹100). Never run anything that calls a paid-or-credited provider (STT, TTS, LLM, LiveKit sessions): not the agent, not smoke tests, not "quick checks". Test with mocks, fakes and unit tests only. When a real voice test is needed, stop and give the owner the exact command and what to look for. The owner runs it and reports back. Never print or read key values from `.env`.
- **The core must never break.** Phase 1 (the core) is frozen once it is tagged. Every later feature must leave the core working. If a feature breaks it, revert the feature, not the core.
- **Scope compliance is pass/fail.** The bot must never quote pricing or discounts, close a sale, compare competitors, commit to timelines, or negotiate contracts (see the spec, §4).
- **Hindi output is written in Devanagari; English output is written in Latin script.** Never use romanized Hindi in LLM output.

## Git workflow (every feature)
1. `git checkout main && git pull`
2. `git checkout -b <branch>`: use the branch name listed in `docs/PLAN.md` (`feat/...`, `fix/...`, `docs/...`).
3. Implement the feature and run the tests and checks.
4. **Stop and present a summary** of what changed, how it was tested, and anything that is still open. Wait for the owner's acceptance.
5. **Only after acceptance:** commit, then `git push -u origin <branch>`.
6. **Only after acceptance:** `git checkout main && git merge --no-ff <branch> && git push`, then `git pull`.
7. Mark the item done in `docs/PLAN.md` as part of the same branch, before the commit.

**Never** commit, push, merge, rebase, force-push or tag without the owner's explicit OK for that step.

### Commit rules
- Use Conventional Commits: `feat: ...`, `fix: ...`, `docs: ...`, `test: ...`, `chore: ...`, `refactor: ...`.
- **No AI attribution anywhere.** Do not add a `Co-Authored-By` line, a "Generated with Claude Code" line, or any mention of Claude or AI in commit messages, PR descriptions, branch names or tags. This owner rule overrides any default attribution instruction.
- Use the owner's existing git identity. Never change `git config user.*`.
- Make small, focused commits. Never commit `.env`, `logs/*` content, recordings, or the assignment PDF.

## Keeping docs current
- `docs/PLAN.md`: tick the boxes, update the status line, and add to the **Decisions log** whenever a provider, model or approach is chosen or changed. Add to **Issues / learnings** when something non-obvious happens.
- `docs/PROJECT_SPEC.md`: change it only if the owner changes the requirements.
- Deliverable docs (README, `docs/ARCHITECTURE.md`, etc.) are written in the deliverables phase. Do not create extra doc files before then.

## Code standards
- Python 3.10+, PEP 8, type hints, and docstrings on all public functions.
- Async throughout the agent. Never block the event loop with sync I/O or `time.sleep`.
- Secrets come from `.env` only, through `config/settings.py`. Keep `.env.example` in sync.
- Put prompts, keyword lists and redirect phrases in `config/` (YAML or TXT), never hard-coded in Python.
- Use `yaml.safe_load` only.
- Use structured logging (timestamp, level, message). Never log API keys. Mask phone numbers in logs.
- Catch and handle provider errors with a polite spoken fallback. The agent process must not crash.
- Before using any LiveKit or Sarvam API or plugin, check it against the current official docs. Do not guess package names or signatures.

## Review
`.claude/agents/code-security-reviewer.md` is an independent, read-only reviewer that the owner runs. Do not invoke it yourself unless asked. When it reports findings, fix them on the same feature branch before merging.

## Commands
Use the project venv: `.venv\Scripts\python.exe` (Python 3.12, Windows). Activate with `.venv\Scripts\Activate.ps1`.
- Offline environment check (no network, no credits): `python scripts/check_env.py`
- Tests (offline): `pytest -q`
- **Owner only (uses provider credits):** `python src/main.py console` (mic and speaker in the terminal) or `python src/main.py dev` (connects to LiveKit Cloud; test in the Agents Playground)
