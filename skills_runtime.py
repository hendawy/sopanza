"""Load role prompts from the skill MD files at runtime (no more prompts.py).

System prompts live in `skills/<role>.md` (placeholder templates). Resolution:
  1. project override:  <repo>/.sopanza/skills/<role>.md  + <repo>/.sopanza/stack.toml
  2. bundled fallback:   <pkg>/skills/<role>.md            + stacks.resolve("ts")

The MD body (frontmatter stripped) becomes the system prompt; `{{PLACEHOLDER}}`s
are filled from the resolved stack. The dynamic USER messages are pure data, so
they're assembled here too - this module fully replaces the old prompts.py.
"""

from __future__ import annotations

import os

import stacks

_PKG_SKILLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skills")
ROLES = ("plan", "scaffold", "laborer", "rescue")


def _read_stack(repo_root: str) -> dict:
    path = os.path.join(repo_root, ".sopanza", "stack.toml")
    if os.path.exists(path):
        try:
            import tomllib

            data = tomllib.load(open(path, "rb"))
            language = data.get("language", data.get("name", "ts"))
            raw_integ = data.get("integrations", [])
            if isinstance(raw_integ, str):
                integrations = [s.strip() for s in raw_integ.split(",") if s.strip()]
            else:
                integrations = list(raw_integ)
            merged = stacks.resolve(language, integrations)
            merged.update({k: str(v) for k, v in data.items() if isinstance(v, str)})
            return merged
        except Exception:
            pass
    return stacks.resolve("ts")


def _skill_path(role: str, repo_root: str) -> str:
    proj = os.path.join(repo_root, ".sopanza", "skills", f"{role}.md")
    return proj if os.path.exists(proj) else os.path.join(_PKG_SKILLS, f"{role}.md")


def _strip_frontmatter(text: str) -> str:
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            return text[end + 4 :].lstrip("\n")
    return text


def _substitute(text: str, stack: dict) -> str:
    for k, v in stack.items():
        text = text.replace("{{" + k + "}}", str(v))
    return text


def load_role_prompt(role: str, repo_root: str = ".") -> str:
    """Return the system prompt for a role: skill MD body with stack filled in."""
    stack = _read_stack(repo_root)
    raw = open(_skill_path(role, repo_root), encoding="utf-8").read()
    return _substitute(_strip_frontmatter(raw), stack).strip()


# --- USER messages (pure data slotting; formerly prompts.*_USER) ------------


def plan_user(task: str) -> str:
    return f"Task: {task}\n\nRoute: emit a ```spec block (needs planning) or a ```delegate block (straightforward, pass to scaffold)."


def scaffold_user(task: str, spec: str, conventions: str, exemplars: str) -> str:
    spec_txt = spec or f"(no separate spec - derive the contract from the task: {task})"
    return (
        f"Spec:\n{spec_txt}\n{conventions}{exemplars}\n"
        f"Produce the test file, then the skeleton."
    )


def laborer_user(
    spec: str,
    module_filename: str,
    fence: str,
    code: str,
    feedback: str,
    conventions: str,
    exemplars: str,
) -> str:
    return (
        f"Spec:\n{spec}\n{conventions}{exemplars}\n"
        f"Module to complete ({module_filename}) - implement the bodies only, "
        f"do NOT change signatures or tests:\n```{fence}\n{code}\n```\n\n"
        f"Deterministic feedback (authoritative):\n{feedback}\n\n"
        f"Return the full module with bodies implemented."
    )


def rescue_user(spec: str, rounds: int, code: str, feedback: str, fence: str) -> str:
    return (
        f"Spec:\n{spec}\n\nStuck after {rounds} local attempts. Latest module:\n"
        f"```{fence}\n{code}\n```\n\nLatest deterministic feedback:\n{feedback}\n\n"
        f"What is the local model missing?"
    )
