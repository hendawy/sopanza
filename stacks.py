"""Stack registry: the values that fill the skill-file placeholders.

A stack maps every `{{PLACEHOLDER}}` used in skills/*.md to a concrete value,
plus per-role NOTES (free-text guidance specific to that stack, e.g. how to mock
Supabase). The generator writes the chosen stack to `.sopanza/stack.toml`; the
runtime loader substitutes it into the skill templates. Add a stack = add a dict.
"""
from __future__ import annotations

import os

STACKS: dict[str, dict] = {
    "ts": {
        "name": "ts",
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
        "LOCAL_MODEL": "qwen2.5-coder:3b-instruct-q4_K_M",
        "MAX_LOCAL_ROUNDS": "6",
        "PLAN_NOTES": "",
        "SCAFFOLD_NOTES": "",
        "RESCUE_NOTES": "",
    },
    "ts-supabase": {
        "name": "ts-supabase",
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
        "LOCAL_MODEL": "qwen2.5-coder:3b-instruct-q4_K_M",
        "MAX_LOCAL_ROUNDS": "6",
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
    "py": {
        "name": "py",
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
        "LOCAL_MODEL": "qwen2.5-coder:3b-instruct-q4_K_M",
        "MAX_LOCAL_ROUNDS": "6",
        "PLAN_NOTES": "",
        "SCAFFOLD_NOTES": (
            "Code to an interface: depend on protocols/abstractions and inject "
            "collaborators so units test without real IO."
        ),
        "RESCUE_NOTES": "",
    },
}

DEFAULT_STACK = "ts-supabase"


def detect(project_dir: str) -> str:
    """Best-effort stack detection from project files."""
    pj = os.path.join(project_dir, "package.json")
    if os.path.exists(pj):
        try:
            txt = open(pj, encoding="utf-8").read()
        except OSError:
            txt = ""
        if "@supabase/supabase-js" in txt or "@supabase/ssr" in txt:
            return "ts-supabase"
        return "ts"
    if os.path.exists(os.path.join(project_dir, "pyproject.toml")) or \
       os.path.exists(os.path.join(project_dir, "setup.py")):
        return "py"
    return DEFAULT_STACK


def resolve(name: str | None, project_dir: str = ".") -> dict:
    if name and name in STACKS:
        return dict(STACKS[name])
    return dict(STACKS[detect(project_dir)])
