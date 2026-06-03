# sopanza development

## Stack
Python 3.11+, managed with uv. Zero runtime deps in core; optional groups:
`api` (Anthropic SDK), `py-tools` (ruff/pyright/pytest), `mcp` (MCP server).

## Running
```bash
# offline dry run (no models, no network):
uv run main.py run --mock --repo-root sample_repo "implement add(a, b)"
uv run main.py run --mock --lang py --repo-root sample_repo "implement add(a, b)"

# real run (needs Ollama + claude CLI):
uv run main.py run --claude-cli --repo-root ~/code/target "task description"

# MCP server (Claude-Code-as-orchestrator topology):
uv run --group mcp mcp_server.py
```

## Architecture
Cost ladder: deterministic tools < local model < Claude.

- `core/` -- agnostic types and utilities. No language-specific imports.
- `adapters/` -- language-specific implementations behind the `LanguageAdapter` seam.
- `agent/loop.py` -- the escalation loop (PLAN > SCAFFOLD > LABORER > RESCUE).
- `clients/` -- model clients (Ollama local, Claude API, Claude CLI, mocks).
- `skills/` -- role prompt templates **for consumer projects** (copied by `skills_gen.py`).
- `mcp_server.py` -- MCP bridge for the Claude-Code-as-orchestrator topology.
- `stacks.py` -- placeholder values that fill `{{PLACEHOLDERS}}` in skill templates.

## Key invariants
- Tests are the oracle. Never edited downstream of scaffold.
- The adapter seam is the only import boundary between language-specific and agnostic code.
- Every `open()` call uses `encoding="utf-8"`.
- Paths from external input (MCP tools) are validated against repo root.
- `skills/` contains consumer-facing templates, not sopanza-internal files.

## Adding a new language adapter
1. Create `adapters/<lang>_adapter.py` implementing `LanguageAdapter`.
2. Add it to the `ADAPTERS` dicts in `main.py` and `mcp_server.py`.
3. Add a stack entry in `stacks.py`.
4. Add a sample_repo_<lang> directory for dry-run testing.

## Testing
No test suite yet. Use the mock dry run to exercise the full pipeline:
```bash
uv run main.py run --mock --repo-root sample_repo "implement add(a, b)"
```
