"""Generate per-project skill files.

Writes pre-filled skill files into `<project>/.sopanza/skills/` — placeholders
are substituted at generation time, so the files are immediately readable and
usable. A `<project>/.sopanza/stack.toml` is also written as the source of
truth; re-run `skills init` to regenerate after editing it.

Env detection runs at generation time to fill values we can infer without asking:
  LOCAL_MODEL    : queries Ollama for installed models; picks the best coder match.
  integrations   : detected from package.json / pyproject.toml markers.
  (language-level values like LANGUAGE / TEST_FRAMEWORK come from stacks.py)
"""

from __future__ import annotations

import json
import os
import urllib.request

import stacks
from skills_runtime import _strip_frontmatter, _substitute

_PKG_SKILLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skills")


# ---------------------------------------------------------------------------
# Env detection
# ---------------------------------------------------------------------------


def _detect_ollama_model(fallback: str) -> str:
    """Query Ollama for installed models; prefer the best qwen-coder match."""
    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=2) as r:
            names = [m["name"] for m in json.loads(r.read()).get("models", [])]
        if not names:
            return fallback
        if fallback in names:
            return fallback
        coders = [n for n in names if "qwen" in n.lower() and "coder" in n.lower()]
        if coders:
            return coders[0]
        return names[0]
    except Exception:
        return fallback


def _augment_with_env(stack: dict, project_dir: str) -> dict:
    """Return a copy of stack with env-detected values substituted in."""
    augmented = dict(stack)
    augmented["LOCAL_MODEL"] = _detect_ollama_model(stack.get("LOCAL_MODEL", ""))
    return augmented


# ---------------------------------------------------------------------------
# TOML writer
# ---------------------------------------------------------------------------


def _toml_escape(v: str) -> str:
    return v.replace("\\", "\\\\").replace('"', '\\"')


def _write_stack_toml(
    path: str, stack: dict, language: str, integrations: list[str]
) -> None:
    lines = [
        f"# sopanza stack: language={language}"
        + (f"  integrations={','.join(integrations)}" if integrations else ""),
        "# edit any value, then re-run `skills init` to regenerate the skill files",
        "",
        f'language = "{language}"',
        f"integrations = [{', '.join(repr(i) for i in integrations)}]",
        "",
    ]
    skip = {"name", "integrations"}
    for k, v in stack.items():
        if k in skip:
            continue
        lines.append(f'{k} = "{_toml_escape(str(v))}"')
    open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")


# ---------------------------------------------------------------------------
# Generator
# ---------------------------------------------------------------------------


def generate(
    project_dir: str,
    stack_name: str | None = None,
    extra_integrations: list[str] | None = None,
) -> dict:
    language, detected_integrations = stacks.resolve_from_preset(
        stack_name, project_dir
    )
    all_integrations = list(
        dict.fromkeys(detected_integrations + (extra_integrations or []))
    )
    stack = stacks.resolve(language, all_integrations)
    filled = _augment_with_env(stack, project_dir)

    base = os.path.join(project_dir, ".sopanza")
    skills_dir = os.path.join(base, "skills")
    os.makedirs(skills_dir, exist_ok=True)

    written: list[str] = []
    for fname in sorted(os.listdir(_PKG_SKILLS)):
        if not fname.endswith(".md") or fname.lower() == "readme.md":
            continue
        raw = open(os.path.join(_PKG_SKILLS, fname), encoding="utf-8").read()
        content = _substitute(_strip_frontmatter(raw), filled).strip() + "\n"
        open(os.path.join(skills_dir, fname), "w", encoding="utf-8").write(content)
        written.append(f".sopanza/skills/{fname}")

    _write_stack_toml(
        os.path.join(base, "stack.toml"), filled, language, all_integrations
    )
    written.append(".sopanza/stack.toml")

    detected: list[str] = []
    if filled.get("LOCAL_MODEL") != stack.get("LOCAL_MODEL"):
        detected.append(f"LOCAL_MODEL={filled['LOCAL_MODEL']} (from Ollama)")
    if detected_integrations:
        detected.append(
            f"integrations={','.join(detected_integrations)} (from project files)"
        )

    return {
        "language": language,
        "integrations": all_integrations,
        "written": written,
        "detected": detected,
    }
