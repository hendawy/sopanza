"""Stack registry — decoupled into LANGUAGES and INTEGRATIONS.

A resolved stack = one language (the tooling axis: type-checker, linter,
formatter, test runner) + zero or more integrations (the domain axis: DB, auth,
message bus, etc.). Notes from each active integration are concatenated into the
role-specific NOTE placeholders.

PRESETS map convenience names like "ts-supabase" to (language, [integrations]).

Add a language  → add to LANGUAGES.
Add a framework → add to INTEGRATIONS.
No combinatorial explosion.
"""

from __future__ import annotations

import os

# ---------------------------------------------------------------------------
# Languages — the tooling axis (exactly one per project)
# ---------------------------------------------------------------------------

LANGUAGES: dict[str, dict] = {
    "ts": {
        "LANGUAGE": "TypeScript",
        "LANG_CODE": "ts",
        "TYPE_CHECKER": "tsc --noEmit",
        "LINTER": "eslint --fix",
        "FORMATTER": "prettier --write",
        "TEST_FRAMEWORK": "Vitest",
        "TEST_IMPORT": "import { describe, it, expect, vi } from 'vitest'",
        "TEST_FILE": "<base>.test.ts",
        "MODULE_IMPORT": "import { fn } from './<base>'",
        "IMPLEMENT_MARKER": "throw new Error('implement')",
    },
    "py": {
        "LANGUAGE": "Python",
        "LANG_CODE": "py",
        "TYPE_CHECKER": "pyright",
        "LINTER": "ruff --fix",
        "FORMATTER": "ruff format",
        "TEST_FRAMEWORK": "pytest",
        "TEST_IMPORT": "import pytest  # if needed",
        "TEST_FILE": "test_<base>.py",
        "MODULE_IMPORT": "from <base> import fn",
        "IMPLEMENT_MARKER": "raise NotImplementedError",
    },
}

# ---------------------------------------------------------------------------
# Integrations — the domain axis (zero or more, composable)
#
# Each integration only carries the notes it adds to each role prompt.
# Keys: PLAN_NOTES, SCAFFOLD_NOTES, RESCUE_NOTES (concatenated when composing).
# ---------------------------------------------------------------------------

INTEGRATIONS: dict[str, dict] = {
    "supabase": {
        "PLAN_NOTES": (
            "Supabase: weigh RLS vs service-role, where auth happens, and which "
            "tables a feature really needs. Favour the publishable/secret key "
            "split and least privilege."
        ),
        "SCAFFOLD_NOTES": (
            "Supabase rules: code to an interface - functions that touch the DB "
            "take a `SupabaseClient<Database>` parameter (dependency injection) so "
            "tests inject a vi-mocked client and never hit the network. Mock the "
            "query builder by chaining vi.fn()s that resolve to { data, error }; "
            "cover both the success and the error branch. Type against generated "
            "`Database` types so tsc catches wrong table/column names. Use "
            "@supabase/ssr (getAll/setAll only); never @supabase/auth-helpers-*."
        ),
        "RESCUE_NOTES": (
            "Common Supabase misses: forgot to await; unhandled `error`; wrong "
            "table/column (a TS#### from generated types); .single() vs "
            ".maybeSingle() mismatch; returned { data, error } when unwrapped data "
            "was expected."
        ),
    },
}

# ---------------------------------------------------------------------------
# Presets — convenience aliases for (language, [integrations])
# ---------------------------------------------------------------------------

PRESETS: dict[str, tuple[str, list[str]]] = {
    "ts": ("ts", []),
    "ts-supabase": ("ts", ["supabase"]),
    "py": ("py", []),
}

# Defaults shared across all stacks (overridable in stack.toml).
_DEFAULTS: dict[str, str] = {
    "LOCAL_MODEL": "qwen2.5-coder:3b-instruct-q4_K_M",
    "MAX_LOCAL_ROUNDS": "6",
    "PLAN_NOTES": "",
    "SCAFFOLD_NOTES": "",
    "RESCUE_NOTES": "",
}

_NOTE_KEYS = ("PLAN_NOTES", "SCAFFOLD_NOTES", "RESCUE_NOTES")


# ---------------------------------------------------------------------------
# Resolution
# ---------------------------------------------------------------------------


def resolve(language: str, integrations: list[str] | None = None) -> dict:
    """Compose a full stack dict from a language + integrations."""
    stack = dict(_DEFAULTS)
    lang = LANGUAGES.get(language)
    if not lang:
        lang = LANGUAGES["ts"]
    stack.update(lang)

    for name in integrations or []:
        integ = INTEGRATIONS.get(name)
        if not integ:
            continue
        for key in _NOTE_KEYS:
            existing = stack.get(key, "")
            addition = integ.get(key, "")
            if addition:
                stack[key] = f"{existing}\n{addition}".strip() if existing else addition

    stack["name"] = language
    stack["integrations"] = ",".join(integrations or [])
    return stack


def detect_language(project_dir: str) -> str:
    if os.path.exists(os.path.join(project_dir, "package.json")):
        return "ts"
    if os.path.exists(os.path.join(project_dir, "pyproject.toml")) or os.path.exists(
        os.path.join(project_dir, "setup.py")
    ):
        return "py"
    return "ts"


def detect_integrations(project_dir: str) -> list[str]:
    found: list[str] = []
    pj = os.path.join(project_dir, "package.json")
    if os.path.exists(pj):
        try:
            txt = open(pj, encoding="utf-8").read()
        except OSError:
            txt = ""
        if "@supabase/supabase-js" in txt or "@supabase/ssr" in txt:
            found.append("supabase")
    return found


def resolve_from_preset(
    preset_or_lang: str | None, project_dir: str = "."
) -> tuple[str, list[str]]:
    """Turn a CLI --stack value into (language, integrations).

    Accepts a preset name ("ts-supabase"), a bare language ("ts", "py"),
    or None (auto-detect from project files).
    """
    if preset_or_lang and preset_or_lang in PRESETS:
        return PRESETS[preset_or_lang]
    if preset_or_lang and preset_or_lang in LANGUAGES:
        return preset_or_lang, detect_integrations(project_dir)
    language = detect_language(project_dir)
    return language, detect_integrations(project_dir)
