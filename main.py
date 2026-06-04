"""sopanza — a tiered coding agent (Sonnet scaffolds, a local model implements).

Commands
--------
  # generate per-project skill files (detects or pick the stack):
  uv run main.py skills init --dir ~/code/my-next-app
  uv run main.py skills init --dir ~/code/my-next-app --stack ts-supabase

  # run a task (the scaffolder chooses the file unless you pass --target):
  uv run main.py run --claude-cli --repo-root ~/code/my-next-app \
      "add a formatRelativeTime(date) helper in lib/"

  # offline dry run:
  uv run main.py run --mock --repo-root sample_repo "implement add(a, b)"
"""

from __future__ import annotations

import argparse
import os
import sys

import skills_gen
import stacks
from adapters.python_adapter import PythonAdapter
from adapters.ts_adapter import TsAdapter
from agent.loop import Orchestrator
from config import Config

ADAPTERS = {"py": PythonAdapter, "ts": TsAdapter}


def _cmd_skills(args) -> int:
    if args.skills_cmd != "init":
        print("usage: skills init [--dir DIR] [--stack NAME]")
        return 2
    known = set(stacks.PRESETS) | set(stacks.LANGUAGES)
    if args.stack and args.stack not in known:
        print(f"unknown stack '{args.stack}'. choices: {', '.join(sorted(known))}")
        return 2
    bad = [i for i in (args.integrations or []) if i not in stacks.INTEGRATIONS]
    if bad:
        print(
            f"unknown integration(s): {', '.join(bad)}. "
            f"choices: {', '.join(stacks.INTEGRATIONS)}"
        )
        return 2
    res = skills_gen.generate(args.dir, args.stack, args.integrations)
    label = res["language"]
    if res["integrations"]:
        label += f" + {', '.join(res['integrations'])}"
    print(f"sopanza: wrote [{label}] to {args.dir}/.sopanza/")
    for w in res["written"]:
        print(f"  + {w}")
    for d in res.get("detected", []):
        print(f"  * detected: {d}")
    print(
        "Skill files are pre-filled. Edit .sopanza/stack.toml and re-run to regenerate."
    )
    return 0


def _cmd_run(args) -> int:
    workdir = args.workdir or os.path.join(args.repo_root, ".sopanza", "work")
    cfg = Config(
        mock=args.mock,
        verbose=not args.quiet,
        baseline=args.baseline,
        repo_root=args.repo_root,
        target_file=args.target or "",
        use_git=not args.no_git,
        claude_backend="cli" if args.claude_cli else "api",
        plan=not args.no_plan,
        use_exemplars=not args.no_exemplars,
        use_conventions=not args.no_conventions,
    )
    if args.local_model:
        cfg.local_model = args.local_model
    if args.scaffold_model:
        cfg.scaffold_model = args.scaffold_model
    if args.rescue_model:
        cfg.rescue_model = args.rescue_model
    if args.max_local_rounds is not None:
        cfg.max_local_rounds = args.max_local_rounds
    if args.baseline:
        cfg.max_claude_rescues = 0
    orch = Orchestrator(cfg, adapter=ADAPTERS[args.lang]())
    ok = orch.run(args.task, workdir)
    print()
    print(orch.ledger.summary())
    return 0 if ok else 1


def main() -> int:
    p = argparse.ArgumentParser(prog="sopanza", description="tiered coding agent")
    sub = p.add_subparsers(dest="cmd", required=True)

    sk = sub.add_parser("skills", help="generate per-project skill files")
    sksub = sk.add_subparsers(dest="skills_cmd", required=True)
    ski = sksub.add_parser("init", help="write .sopanza/skills + stack.toml")
    ski.add_argument("--dir", default=".", help="target project directory")
    ski.add_argument(
        "--stack",
        default=None,
        help=f"language or preset: {', '.join(sorted(set(stacks.PRESETS) | set(stacks.LANGUAGES)))} (else auto-detect)",
    )
    ski.add_argument(
        "--with",
        dest="integrations",
        nargs="*",
        default=[],
        help=f"integrations to add: {', '.join(stacks.INTEGRATIONS)}",
    )

    r = sub.add_parser("run", help="run a task through the pipeline")
    r.add_argument("task")
    r.add_argument("--lang", choices=ADAPTERS, default="ts")
    r.add_argument("--repo-root", default=".")
    r.add_argument(
        "--target",
        default=None,
        help="OVERRIDE: edit this specific file (relative). Omit and the scaffolder picks the path.",
    )
    r.add_argument("--no-git", action="store_true")
    r.add_argument("--workdir", default=None)
    r.add_argument(
        "--claude-cli", action="store_true", help="paid tiers via `claude -p`"
    )
    r.add_argument(
        "--no-plan",
        action="store_true",
        help="skip the Opus plan/routing stage (on by default)",
    )
    r.add_argument("--scaffold-model", default=None)
    r.add_argument("--rescue-model", default=None)
    r.add_argument("--local-model", default=None)
    r.add_argument("--max-local-rounds", type=int, default=None)
    r.add_argument("--no-exemplars", action="store_true")
    r.add_argument("--no-conventions", action="store_true")
    r.add_argument("--baseline", action="store_true")
    r.add_argument("--mock", action="store_true")
    r.add_argument("--quiet", action="store_true")

    args = p.parse_args()
    if args.cmd == "skills":
        return _cmd_skills(args)
    return _cmd_run(args)


if __name__ == "__main__":
    sys.exit(main())
