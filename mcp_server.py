"""MCP server: makes Claude Code the orchestrator.

Run `claude` in your project root (Opus/Sonnet). Claude plans and writes the
tests itself, then delegates the IMPLEMENTATION grind to a free local model
through the `implement_locally` tool, and verifies with `run_quality_gate`.

This is the INVERTED topology: Claude drives; the local model + deterministic
gate are tools it calls. It reuses the exact same adapters, local client, and
deterministic ladder as the Python-orchestrator mode - only the controller flips.

Register it (from your project root):
    claude mcp add --scope project --transport stdio \
        --env SOPANZA_LOCAL_MODEL=qwen2.5-coder:3b-instruct-q4_K_M \
        sopanza -- uv run --group mcp /ABS/PATH/to/mcp_server.py

IMPORTANT: an MCP stdio server must keep stdout clean for the protocol, so this
process never prints; orchestrator logging is disabled (verbose=False).
"""

from __future__ import annotations

import os

from mcp.server.fastmcp import FastMCP

import skills_runtime as sk
from adapters.python_adapter import PythonAdapter
from adapters.ts_adapter import TsAdapter
from agent.loop import Orchestrator
from clients.local_client import extract_code
from config import Config
from core import git

mcp = FastMCP("sopanza")

ADAPTERS = {"ts": TsAdapter, "py": PythonAdapter}
REPO_ROOT = os.environ.get("SOPANZA_REPO_ROOT", os.getcwd())
LOCAL_MODEL = os.environ.get("SOPANZA_LOCAL_MODEL", "qwen2.5-coder:3b-instruct-q4_K_M")


def _safe_path(relative: str) -> str | None:
    """Resolve a relative path under REPO_ROOT. Returns None if it escapes."""
    resolved = os.path.realpath(os.path.join(REPO_ROOT, relative))
    root = os.path.realpath(REPO_ROOT)
    if not resolved.startswith(root + os.sep) and resolved != root:
        return None
    return resolved


def _cfg() -> Config:
    # claude_backend="cli" avoids needing an API key at construction; we never
    # call a Claude tier from here anyway (Claude Code is the orchestrator).
    return Config(
        repo_root=REPO_ROOT,
        local_model=LOCAL_MODEL,
        claude_backend="cli",
        verbose=False,
    )


def _test_path_for(target_path: str, language: str) -> str:
    return ADAPTERS[language]().test_path_for(target_path)


@mcp.tool()
def implement_locally(
    spec: str,
    target_file: str,
    test_code: str,
    language: str = "ts",
    skeleton: str = "",
    max_rounds: int = 6,
) -> str:
    """Delegate implementation grunt-work to a FREE local model.

    You (Claude) provide the spec and the test file you wrote. The tool:
      1. writes your tests + a skeleton and git-commits them as the RED baseline
         (your tests are then frozen - the local model can't edit them),
      2. has the local model write/iterate `target_file` IN PLACE against the
         project's real tsc/eslint/vitest (or ruff/pyright/pytest) until green
         or max_rounds,
      3. leaves the implementation UNCOMMITTED for you to review.

    Returns PASS + final code, or FAIL + diagnostics so you can fix the tests,
    sharpen the spec, or take over. Never edit tests to force green.

    Args:
        spec: the contract the code must satisfy (your plan).
        target_file: path relative to repo root, e.g. "lib/time.ts".
        test_code: the full test file source you wrote (the red/green oracle).
        language: "ts" or "py".
        skeleton: optional starting module (signatures + TODO holes).
        max_rounds: local iteration cap.
    """
    if language not in ADAPTERS:
        return f"ERROR: unknown language '{language}'."
    target_path = _safe_path(target_file)
    if not target_path:
        return f"ERROR: target_file '{target_file}' escapes repo root."
    cfg = _cfg()
    adapter = ADAPTERS[language]()
    orch = Orchestrator(cfg, adapter)

    os.makedirs(os.path.dirname(target_path) or ".", exist_ok=True)
    test_path = adapter.test_path_for(target_path)
    skel = skeleton or f"// TODO: implement {os.path.basename(target_file)}"
    open(test_path, "w", encoding="utf-8").write(test_code)
    open(target_path, "w", encoding="utf-8").write(skel)

    committed = False
    if cfg.use_git and git.is_repo(REPO_ROOT):
        committed, _ = git.commit_paths(
            REPO_ROOT,
            [test_path, target_path],
            f"test: scaffold for {spec[:60]} [sopanza]",
        )
    test_hash = git.file_hash(test_path)

    orch.gather_context(spec)
    conv, exem = orch._ctx_blocks
    mod_label = os.path.basename(target_file)
    laborer_system = sk.load_role_prompt("laborer", REPO_ROOT)

    code = skel
    feedback = "(first attempt - implement from the spec and the provided tests; do NOT change the tests)"
    passed = False
    for i in range(max(1, min(max_rounds, 12))):
        reply = orch.local.generate(
            laborer_system,
            sk.laborer_user(
                spec, mod_label, adapter.code_fence, code, feedback, conv, exem
            ),
        )
        code = extract_code(reply)[: cfg.max_code_chars]
        passed, feedback, code = orch.check(code, target_path, test_path)
        if passed:
            break

    # tests are sacred: restore them if generated code mutated them
    if test_hash and git.file_hash(test_path) != test_hash:
        if not (committed and git.restore_path(REPO_ROOT, test_path)):
            open(test_path, "w", encoding="utf-8").write(test_code)

    rel_test = os.path.relpath(test_path, REPO_ROOT)
    git_note = (
        f"\nRed baseline committed (tests+skeleton). Implementation is "
        f"UNCOMMITTED - review `git diff`, or `git checkout -- {target_file}` to revert."
        if committed
        else ""
    )
    if passed:
        return (
            f"PASS after {i + 1} local round(s). Wrote {target_file} in place "
            f"(tests: {rel_test}).{git_note}\n\n```{adapter.code_fence}\n{code}\n```"
        )
    return (
        f"FAIL after {max_rounds} round(s); best attempt left in {target_file} "
        f"(uncommitted). Latest feedback:\n{feedback}{git_note}\n\n"
        f"Decide: adjust the tests, sharpen the spec, or implement it yourself."
    )


@mcp.tool()
def run_quality_gate(
    target_file: str, test_file: str = "", language: str = "ts"
) -> str:
    """Run the deterministic gate on an existing file and return a compact report.

    Cheaper and more consistent than reading raw tsc/eslint/vitest output. Use it
    to verify code you wrote yourself, or to re-check after an edit.

    Args:
        target_file: path relative to repo root.
        test_file: optional test path (relative); enables the test step.
        language: "ts" or "py".
    """
    if language not in ADAPTERS:
        return f"ERROR: unknown language '{language}'."
    target_path = _safe_path(target_file)
    if not target_path:
        return f"ERROR: target_file '{target_file}' escapes repo root."
    if not os.path.exists(target_path):
        return f"ERROR: {target_file} not found under repo root."
    if test_file:
        test_path = _safe_path(test_file)
        if not test_path:
            return f"ERROR: test_file '{test_file}' escapes repo root."
    else:
        test_path = target_path + ".__none__"
    cfg = _cfg()
    adapter = ADAPTERS[language]()
    orch = Orchestrator(cfg, adapter)
    code = open(target_path, encoding="utf-8").read()
    passed, feedback, _ = orch.check(code, target_path, test_path, read_only=True)
    verdict = "ALL CHECKS PASS" if passed else "ISSUES FOUND"
    return f"{verdict}\n{feedback or '(no issues)'}"


if __name__ == "__main__":
    mcp.run()  # stdio transport
