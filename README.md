# sopanza

A tiered coding agent. The expensive models set up the work; a free local model
does it. Roles, cheapest held longest:

```
PLAN (Opus, you talk to it)  ──▶  SCAFFOLD (Sonnet)  ──▶  LABORER (local, loops)  ──▶  RESCUE (Sonnet)
cost ladder:  deterministic tools  <  local model  <  Claude
```

- **PLAN** — an Opus **advisor you talk to** at the start: it challenges the
  idea, asks about scale/security, and pushes usability + simplicity. It only
  hands a task onward when you tell it to. Not part of the automated pipeline.
- **SCAFFOLD** — Sonnet writes the **interface + full tests** (code to an
  interface, decouple, red/green): real names and signatures with placeholder
  bodies, plus a failing test suite. It chooses the file path.
- **LABORER** — the free local model fills the bodies and iterates against your
  real type-checker / linter / formatter / tests until green.
- **RESCUE** — if the local model is stuck after N rounds, Sonnet gives one short
  hint and hands back.

The role prompts live in **`skills/*.md`** and are loaded at runtime, filled from
a per-project stack file — so they're the single source of truth, customizable
per project. There is no `prompts.py`.

## Quickstart on an existing project

```bash
# 1) install uv, then generate per-project skills (auto-detects the stack):
uv run main.py skills init --dir ~/code/my-app
#    or pin it:  --stack ts-supabase | ts | py
#    -> writes ~/code/my-app/.sopanza/skills/*.md and .sopanza/stack.toml

# 2) make the deterministic gate real IN the project (TS example):
#    npm i -D typescript eslint prettier vitest

# 3) run a task. The scaffolder picks the file; you don't pass one:
uv run main.py run --claude-cli --repo-root ~/code/my-app \
  "add a formatRelativeTime(date) helper in lib/"
```

- No file argument: the scaffolder picks the implementation path from the task
  and project structure. Pass `--target lib/x.ts` to force a specific file.
- In-place + git red/green: the tests + skeleton are committed as the red
  baseline; the implementation is left **uncommitted** (`git diff` to review,
  `git checkout -- <file>` to revert). `--no-git` to skip. Tests are the oracle
  and are never edited by the local model.
- `--claude-cli` routes paid tiers through `claude -p`; drop it for the API
  backend (`ANTHROPIC_API_KEY`, run with `uv run --group api ...`).
- Models per tier: `--scaffold-model` / `--rescue-model` (default `sonnet`).
  `--plan` runs a one-shot Opus plan stage (off by default; plan is normally
  interactive).

### Talking to PLAN

PLAN is conversational. Open Claude Code (or the API) with the `plan` skill as
the system prompt and argue about the design; when ready, tell it "hand task X
to scaffold", then run that task through `sopanza run`.

## Skills generator

`uv run main.py skills init --dir DIR [--stack NAME]` copies the placeholder role
files into `DIR/.sopanza/skills/` and writes `DIR/.sopanza/stack.toml` with the
chosen/detected values. The MDs keep their `{{PLACEHOLDER}}`s; the runtime fills
them from `stack.toml`, so editing one file retargets every role. Stacks today:
`ts-supabase`, `ts`, `py` (add more in `stacks.py`).

## Offline dry run (no models, no network)

```bash
uv run main.py skills init --dir /tmp/demo --stack py
uv run main.py run --mock --lang py --repo-root /tmp/demo "implement add(a, b)"
```

## Two topologies

- **sopanza-orchestrator** (above): a cheap loop drives; Claude is touched rarely.
- **Claude-Code-orchestrator** (MCP): Claude Code drives and delegates the grind
  to the local model via the `implement_locally` / `run_quality_gate` tools in
  `mcp_server.py`. Register with `claude mcp add` (see that file's header). Claude
  is "on" the whole task, so smaller savings; same adapters + gate underneath.

## Layout

```
config.py              knobs + feature flags
main.py                CLI: `run` and `skills init`
metrics.py             token + USD ledger with per-component contribution  [agnostic]
core/types.py          Diagnostic, StepResult, Exemplar, compress, safe_run [agnostic]
core/git.py            red-baseline commit + test protection               [agnostic]
agent/loop.py          the escalation loop                                 [agnostic]
skills_runtime.py      loads role prompts from skills/*.md, fills the stack
skills_gen.py          the `skills init` generator
stacks.py              stack registry (placeholder values + per-role notes)
skills/                role templates: plan / scaffold / laborer / rescue
adapters/base.py       LanguageAdapter — the seam
adapters/python_adapter.py   ast / ruff / pyright / import-linter / pytest
adapters/ts_adapter.py       tsc / eslint / prettier / dependency-cruiser / vitest
clients/               Ollama + Claude (API, CLI, mock) clients
mcp_server.py          Claude-Code-as-orchestrator bridge (MCP tools)
```

## Notes / limits

- Owns one implementation file per run and rewrites that whole file (not a
  patch). Multi-file + patch edits are future work.
- TS needs a test runner installed in the project (e.g. vitest) or the `test`
  step has no verdict. Whatever isn't installed is skipped.
- Generated code runs under timeouts but is not sandboxed beyond that — fine for
  an early-stage project; containerize if you scale it up.
- Add `.sopanza/work/` to `.gitignore` (isolated-mode scratch).

## Roadmap

- Multi-file scope and patch-style edits.
- Learned escalation from the `(task, signals, outcome, cost)` data the ledger logs.
- A real LSP session (richer signals than batch `tsc --noEmit`).
- Exemplar/snippet library for the local grinder: curated, per-stack code
  snippets (common patterns, idiomatic solutions, framework recipes) injected
  alongside in-repo exemplars. The local model imitates better than it recalls
  -- a maintained snippet bank could significantly reduce rounds for common
  patterns. Still in idea phase; questions: format (standalone files vs a
  single JSONL?), curation (hand-picked vs auto-harvested from green runs?),
  injection strategy (always vs task-similarity gated?).
