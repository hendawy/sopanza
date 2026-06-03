"""Generate per-project skill files.

Writes the placeholder skill templates into `<project>/.sopanza/skills/` and a
`<project>/.sopanza/stack.toml` holding the chosen/detected stack values. The MDs
KEEP their `{{PLACEHOLDER}}`s; the runtime fills them from stack.toml, so editing
stack.toml retargets every role at once.
"""
from __future__ import annotations

import os
import shutil

import stacks

_PKG_SKILLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skills")


def _toml_escape(v: str) -> str:
    return v.replace("\\", "\\\\").replace('"', '\\"')


def _write_stack_toml(path: str, stack: dict) -> None:
    lines = [f'# sopanza stack: {stack.get("name", "?")}',
             '# edit any value; the runtime substitutes these into skills/*.md', ""]
    for k, v in stack.items():
        lines.append(f'{k} = "{_toml_escape(str(v))}"')
    open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")


def generate(project_dir: str, stack_name: str | None = None) -> dict:
    stack = stacks.resolve(stack_name, project_dir)
    base = os.path.join(project_dir, ".sopanza")
    skills_dir = os.path.join(base, "skills")
    os.makedirs(skills_dir, exist_ok=True)

    written = []
    for fname in sorted(os.listdir(_PKG_SKILLS)):
        if not fname.endswith(".md") or fname.lower() == "readme.md":
            continue
        shutil.copyfile(os.path.join(_PKG_SKILLS, fname), os.path.join(skills_dir, fname))
        written.append(f".sopanza/skills/{fname}")
    _write_stack_toml(os.path.join(base, "stack.toml"), stack)
    written.append(".sopanza/stack.toml")
    return {"stack": stack["name"], "written": written}
