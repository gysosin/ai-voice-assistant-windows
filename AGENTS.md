# Repository Guidelines — DeskFlux AI

This repo hosts DeskFlux AI — a Windows desktop assistant that chats, understands intents, and performs local actions (like opening installed apps) with a fast SQLite index and a minimal Perplexity client.

## Project Structure & Module Organization

Use a Windows-first layout that keeps code, tests, and assets separate:

```
/src/       core app modules (ui, settings, nlu, actions)
/tests/     test suites and fixtures (pytest)
/assets/    audio prompts, icons, small samples
/scripts/   PowerShell helpers for setup/dev (*.ps1)
/docs/      design notes and ADRs
```

Prefer `src/` layout for imports (e.g., `python -m src.app`). Keep modules small and cohesive.

## Build, Test, and Development Commands

- Setup env (example): `py -3.11 -m venv .venv; .\.venv\Scripts\Activate.ps1; pip install -U pip`
- Install deps: `pip install -r requirements.txt`
- Run locally: `python -m src.app` (or `scripts/run.ps1`)
- Run tests: `pytest -q`
- Coverage (if configured): `pytest --cov=src --cov-report=term-missing`

Prefer PowerShell wrappers in `scripts/` when available; keep commands idempotent and Windows-friendly.

## Coding Style & Naming Conventions

- Language: Python 3.11+ recommended. Indentation: 4 spaces.
- Formatting: Black (line length 100). Linting: Ruff. Typing: mypy (strict on new code).
- Names: `snake_case` functions/vars, `PascalCase` classes, `UPPER_SNAKE_CASE` constants, `kebab-case` files only for assets.
- Docstrings: concise one-liners; public modules/classes/methods should explain purpose and side-effects.

## Testing Guidelines

- Framework: pytest. Place tests under `tests/` mirroring `src/` (e.g., `tests/test_actions.py`).
- Conventions: `test_<unit>.py`, fixtures in `tests/conftest.py`.
- Coverage: target ≥80% overall; focus on app index scan, intent parsing, and action routing with fakes/mocks.

## Commit & Pull Request Guidelines

- Commits: Conventional Commits (e.g., `feat: add app index scanner`). Keep changes scoped and atomic.
- PRs: clear description, linked issues, before/after screenshots or terminal output, updated tests, and notes on user impact.
- Quality gate: formatting/lint pass and all tests green before review (`black --check .`, `ruff .`, `pytest`).

## Security & Configuration Tips

- Secrets: use `.env` or Windows user secrets; never commit keys (e.g., `PERPLEXITY_API_KEY`).
- Permissions: local actions only open whitelisted apps or executables found via the index. Consider a Settings toggle to disable.
- Data: store user cache/config under `%APPDATA%/ai-voice-assistant/`. Avoid logging PII; redact tokens in logs.

## Components Snapshot

- `src/app.py`: Tkinter UI, chat loop, intent routing, confirmation flow
- `src/perplexity_client.py`: minimal client for Perplexity chat completions
- `src/settings.py`: config load/save (env + `%APPDATA%`), Preferences
- `src/actions.py`: safe app launching helpers
- `src/app_index.py`: SQLite index + Windows registry scan + fuzzy search

<!-- global-tooling:v1 -->
## Global tooling (from ~/.claude/CLAUDE.md — that file wins on any conflict)
- Claude main session orchestrates only: plan, spec, review/verify (re-read diff, re-run tests), UI design, talk to Abhishek.
- Hands-on work goes to Codex: `~/.claude/bin/codex-job NAME MODEL EFFORT DIR PROMPT_FILE` (Bash run_in_background),
  then immediately `Monitor(command: "~/.claude/bin/codex-monitor NAME", timeout_ms: 1800000)` and re-arm until it ends;
  react to failures/STALL at once. Models: gpt-6.1-sol medium (coding), gpt-6.1-sol high / gpt-6-astra high (hard
  debugging, security), gpt-6-luna medium (look-ups). Prompt file = full spec ending with "short report".
- Claude subagents only for Claude-only tools or design taste; always pass an explicit model; TaskStop them as soon as
  their result is verified.
- Task board: `~/.claude/taskboard/tb start|update|done ... --project <repo name>` for every task; no secrets in notes.
- Safety: never print secrets; never kill parent PIDs / `kill -1` / `pkill -u` / `loginctl terminate*`; heavy compute
  on the dev VM; no AI attribution in commits or PRs; never use the Workflow tool.
- UIs: full width and height, panels scroll inside (no long pages), work on mobile; money-dash/task-board stack.
<!-- /global-tooling -->
