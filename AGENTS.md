# Agent guidance for working on sopanza

## What this project is
A tiered coding agent: expensive models plan and scaffold; a free local model
implements; deterministic tools verify. See README.md for full architecture.

## When modifying
- Changes to `core/` must stay language-agnostic. No imports from `adapters/`.
- New language = new adapter implementing `LanguageAdapter` + entries in the
  `ADAPTERS` dicts in `main.py` and `mcp_server.py` + a stack in `stacks.py`.
- Role prompts live in `skills/*.md`. These are **templates for consumer
  projects**, not prompts for sopanza itself. Changes there affect all new
  consumer project setups via `skills init`.
- `stacks.py` holds placeholder values; `skills_runtime.py` fills them at
  runtime from the target project's `.sopanza/stack.toml`.
- The mock backend (`--mock`) must stay fully offline. Update `MockClaudeClient`
  and `MockLocalModel` when output contracts change (e.g., scaffold tags).

## Do not
- Add sopanza-internal files to `skills/`. That directory is copied to consumer
  projects by `skills_gen.py`.
- Break the adapter seam: agnostic core must never import language-specific code
  directly.
- Remove the ablation flags (`--no-exemplars`, `--no-conventions`, `--baseline`).
  They exist for measurement.
