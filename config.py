"""Central configuration.

Asymmetric two-tier system:
  - a small LOCAL model does the high-volume grind (free tokens, local compute)
  - CLAUDE is consulted rarely, for planning and rescues only
  - DETERMINISTIC tools run before any model call (a model call is the most
    expensive way to fix anything)
  - KNOWLEDGE (conventions + in-repo exemplars) is injected into the local
    model's prompt, turning "recall" (its weakness) into "imitation" (its strength)

Every knob shifts work *down* the cost ladder:  tools < local model < Claude.

The feature flags exist for ABLATION: turn a component off, rerun, and the
change in the ledger is that component's measured contribution.
"""

from dataclasses import dataclass, field


@dataclass
class Config:
    # --- models ----------------------------------------------------------
    local_model: str = "qwen2.5-coder:3b-instruct-q4_K_M"
    ollama_url: str = "http://localhost:11434"
    claude_backend: str = "api"  # "api" (SDK + key) or "cli" (claude -p)

    # Per-role Claude tiers. Opus plans (architecture), Sonnet scaffolds (tests +
    # skeleton) and rescues. Full ids work for both backends; for --claude-cli you
    # can also pass aliases like "opus"/"sonnet".
    plan_model: str = "claude-opus-4-8"
    scaffold_model: str = "claude-sonnet-4-6"
    rescue_model: str = "claude-sonnet-4-6"
    # Plan is on by default: Opus evaluates the task and either plans (for
    # architectural/design decisions) or delegates directly to scaffold.
    # --no-plan skips it entirely.
    plan: bool = True

    # --- where the codebase lives (for exemplars + conventions) ----------
    repo_root: str = "."
    # Implementation file to create/edit, relative to repo_root. If set, the
    # agent edits this REAL file in place (and git-commits the tests+skeleton as
    # the red baseline). If empty, it runs in isolated-workdir mode.
    target_file: str = ""
    use_git: bool = True  # commit the red baseline; protect/restore tests

    # --- escalation thresholds -------------------------------------------
    max_local_rounds: int = 6
    max_claude_rescues: int = 2
    local_rounds_after_rescue: int = 4

    # --- knowledge injection (ablatable) ---------------------------------
    use_exemplars: bool = True
    use_conventions: bool = True
    exemplar_k: int = 2

    # --- prompt-compression caps -----------------------------------------
    max_diagnostics: int = 12
    max_traceback_lines: int = 25
    max_code_chars: int = 8000

    # --- behaviour -------------------------------------------------------
    mock: bool = False
    verbose: bool = True
    baseline: bool = False  # Claude does every round (measurement only)

    # Generic, language-neutral ladder names. The adapter maps each to a tool.
    # Cheapest -> most expensive.
    deterministic_order: tuple = field(
        default=("syntax", "fix", "format", "type", "arch", "test")
    )
