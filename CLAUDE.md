# ai-voice-assistant-windows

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
