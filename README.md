# sopanza

A tiered coding agent. The expensive models set up the work; a free local model
does it. Roles, cheapest held longest:

```
PLAN (Opus, gateway)  ──▶  SCAFFOLD (Sonnet)  ──▶  LABORER (local, loops)  ──▶  RESCUE (Sonnet)
cost ladder:  deterministic tools  <  local model  <  Claude
```

- **PLAN** — Opus acts as a **smart gateway**. It routes every task: plans
  complex work (architecture, tech choices, design patterns, security) and
  delegates simple, well-specified tasks straight to scaffold. On by default;
  skip with `--no-plan`.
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
#    or pin it:  --stack ts | py | ts-supabase
#    add integrations:  --with supabase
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
  Plan runs by default (Opus gateway); `--no-plan` skips straight to scaffold.

## Skills generator

`uv run main.py skills init --dir DIR [--stack NAME] [--with INTEGRATION ...]`

Generates `DIR/.sopanza/skills/*.md` and `DIR/.sopanza/stack.toml`. Placeholders
are **pre-filled** at generation time (stack values, detected Ollama models), so
the skill files are immediately readable. The runtime re-fills from `stack.toml`
on every run, so editing that file retargets every role.

Stacks are **decoupled**: a language axis (tooling) composes with integrations
(domain libraries). Auto-detection reads `package.json`/`requirements.txt` to
pick both.

```bash
uv run main.py skills init --dir ~/app                          # auto-detect
uv run main.py skills init --dir ~/app --stack ts               # pin language
uv run main.py skills init --dir ~/app --stack ts --with supabase  # language + integration
uv run main.py skills init --dir ~/app --stack ts-supabase      # preset (shorthand)
```

Languages today: `ts`, `py`. Integrations: `supabase`. Presets: `ts-supabase`.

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
stacks.py              decoupled stack registry (languages × integrations)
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
- Better cmd style (`sopanza cmd --flag` style)
- Learned escalation from the `(task, signals, outcome, cost)` data the ledger logs.
- A real LSP session (richer signals than batch `tsc --noEmit`).
- Exemplar/snippet library for the local grinder: curated, per-stack code
  snippets (common patterns, idiomatic solutions, framework recipes) injected
  alongside in-repo exemplars. The local model imitates better than it recalls
  — a maintained snippet bank could significantly reduce rounds for common
  patterns. Still in idea phase; questions: format (standalone files vs a
  single JSONL?), curation (hand-picked vs auto-harvested from green runs?),
  injection strategy (always vs task-similarity gated?).

### Future integrations

Integrations compose with any language via `--with`. Each adds role-specific
notes (plan constraints, scaffold patterns, laborer hints). Candidates:

- **ORMs**: Prisma, Drizzle, SQLAlchemy, Django ORM
- **Databases**: PostgreSQL, Redis, DynamoDB
- **Auth**: NextAuth/Auth.js, Clerk, Lucia
- **Frameworks**: Next.js, FastAPI, Express, Hono
- **Message buses**: SQS, RabbitMQ, Kafka
- **Infrastructure**: Docker, Terraform, Pulumi
- **Testing**: Playwright, Cypress
- **Observability**: OpenTelemetry, Sentry

Add an integration: define its entry in `stacks.INTEGRATIONS` with
`SCAFFOLD_NOTES`, `LABORER_NOTES`, and optionally `PLAN_NOTES`.
