"""TsAdapter: TypeScript/JavaScript ecosystem knowledge behind the same seam.

Proof the abstraction works: the agnostic core, loop, ledger, and prompts don't
change at all - only this file is new.

Tools are resolved from the TARGET PROJECT'S node_modules/.bin (falling back to a
global install on PATH). So you type-check against the project's REAL installed
deps and use its eslint/prettier config - and if a tool isn't installed, the step
cleanly SKIPS instead of trying to download anything. There is no stdlib test
fallback for TS (it needs a real runtime): no runner installed => `test` skips,
and the loop tells you so.
"""

from __future__ import annotations

import json
import os
import re
import shutil

from adapters.base import LanguageAdapter
from core.types import CheckCtx, Diagnostic, Exemplar, StepResult, safe_run, tail

_EXPORT_RE = re.compile(
    r"^export\s+(?:default\s+)?(?:async\s+)?"
    r"(?:function|const|let|var|class|interface|type)\s+([A-Za-z_$][\w$]*)",
    re.MULTILINE,
)


class TsAdapter(LanguageAdapter):
    name = "typescript"
    language_label = "TypeScript"
    code_fence = "typescript"
    module_filename = "solution.ts"
    test_filename = "solution.test.ts"
    planner_instructions = (
        "Write a Vitest test file: `import { describe, it, expect } from 'vitest'` "
        "and import the unit under test from './solution'."
    )
    supported_steps = ("fix", "format", "type", "arch", "test")  # tsc covers syntax

    def test_path_for(self, module_path: str) -> str:
        d = os.path.dirname(module_path)
        base, ext = os.path.splitext(os.path.basename(module_path))
        return os.path.join(d, f"{base}.test{ext}")

    # -- tool resolution: project-local first, then global, else skip -----
    def _bin(self, tool: str, ctx: CheckCtx) -> str | None:
        local = os.path.join(ctx.repo_root, "node_modules", ".bin", tool)
        return local if os.path.exists(local) else shutil.which(tool)

    def _run_tool(self, tool: str, args: list[str], ctx: CheckCtx, timeout: int = 120):
        exe = self._bin(tool, ctx)
        if not exe:
            return None, "missing"
        return safe_run([exe, *args], cwd=ctx.repo_root, timeout=timeout)

    # -- dispatch ---------------------------------------------------------
    def run_step(self, step: str, ctx: CheckCtx) -> StepResult:
        fn = {
            "fix": lambda: self._eslint(ctx),
            "format": lambda: self._prettier(ctx),
            "type": lambda: self._tsc(ctx),
            "arch": lambda: self._depcruise(ctx),
            "test": lambda: self._vitest(ctx),
        }.get(step)
        return fn() if fn else StepResult(step, ok=True, skipped=True)

    # -- steps ------------------------------------------------------------
    def _eslint(self, ctx: CheckCtx) -> StepResult:
        _, err = self._run_tool("eslint", ["--fix", ctx.module_path], ctx)
        if err:
            return StepResult("fix", ok=True, skipped=True)
        fixed = open(ctx.module_path, encoding="utf-8").read()
        proc2, err2 = self._run_tool(
            "eslint", ["--format", "json", ctx.module_path], ctx
        )
        diags = _parse_eslint(proc2.stdout) if proc2 and not err2 else []
        return StepResult(
            "fix",
            ok=not diags,
            diagnostics=diags,
            code_after=fixed if fixed != ctx.code else None,
        )

    def _prettier(self, ctx: CheckCtx) -> StepResult:
        _, err = self._run_tool("prettier", ["--write", ctx.module_path], ctx)
        if err:
            return StepResult("format", ok=True, skipped=True)
        out = open(ctx.module_path, encoding="utf-8").read()
        return StepResult(
            "format", ok=True, code_after=out if out != ctx.code else None
        )

    def _tsc(self, ctx: CheckCtx) -> StepResult:
        """The big lever: type-check against the project's real installed deps,
        so hallucinated imports and wrong signatures die here for free."""
        proc, err = self._run_tool(
            "tsc",
            [
                "--noEmit",
                "--skipLibCheck",
                "--moduleResolution",
                "bundler",
                "--target",
                "es2022",
                ctx.module_path,
            ],
            ctx,
        )
        if err == "timeout":
            return StepResult("type", ok=False, raw_tail="tsc timed out")
        if err:
            return StepResult("type", ok=True, skipped=True)
        diags = _parse_tsc(proc.stdout + proc.stderr)
        return StepResult("type", ok=not diags, diagnostics=diags)

    def _depcruise(self, ctx: CheckCtx) -> StepResult:
        proc, err = self._run_tool(
            "depcruise", ["--validate", ".dependency-cruiser.js", ctx.module_path], ctx
        )
        if err:
            return StepResult("arch", ok=True, skipped=True)
        ok = proc.returncode == 0
        return StepResult(
            "arch", ok=ok, raw_tail="" if ok else tail(proc.stdout + proc.stderr, 20)
        )

    def _vitest(self, ctx: CheckCtx) -> StepResult:
        proc, err = self._run_tool(
            "vitest", ["run", ctx.test_path, "--no-color"], ctx, timeout=180
        )
        if err == "timeout":
            return StepResult(
                "test", ok=False, raw_tail="tests timed out (possible infinite loop)"
            )
        if err == "missing":
            return StepResult("test", ok=True, skipped=True)
        return StepResult(
            "test", ok=proc.returncode == 0, raw_tail=tail(proc.stdout + proc.stderr)
        )

    # -- knowledge ports --------------------------------------------------
    def conventions(self, repo_root: str) -> str:
        parts: list[str] = []
        for fname in ("CONVENTIONS.md", "AGENTS.md", ".conventions.md"):
            p = os.path.join(repo_root, fname)
            if os.path.exists(p):
                content = open(p, encoding="utf-8").read().strip()
                if content:
                    parts.append(content)
        return "\n\n".join(parts)

    def find_exemplars(self, task: str, repo_root: str, k: int) -> list[Exemplar]:
        """Heuristic (regex, not a full TS AST) extraction of exported decls,
        ranked by token overlap with the task. A true TS parse would need a Node
        helper; for surfacing imitatable examples, this is enough."""
        wanted = _tokens(task)
        scored: list[tuple[int, Exemplar]] = []
        for path in _ts_files(repo_root):
            try:
                src = open(path, encoding="utf-8").read()
            except OSError:
                continue
            lines = src.splitlines()
            for m in _EXPORT_RE.finditer(src):
                name = m.group(1)
                start = src.count("\n", 0, m.start())
                score = len(wanted & _tokens(name))
                if score == 0:
                    continue
                seg = "\n".join(lines[start : start + 40])
                scored.append(
                    (
                        score,
                        Exemplar(name, os.path.relpath(path, repo_root), seg[:1200]),
                    )
                )
        scored.sort(key=lambda t: t[0], reverse=True)
        seen, out = set(), []
        for _, e in scored:
            if e.name in seen:
                continue
            seen.add(e.name)
            out.append(e)
            if len(out) >= k:
                break
        return out


# -- helpers ----------------------------------------------------------------


def _tokens(s: str) -> set[str]:
    parts = re.findall(r"[A-Za-z][a-z]+|[A-Z]+(?![a-z])|\d+", re.sub(r"[_\-]", " ", s))
    return {p.lower() for p in parts if len(p) >= 3}


def _ts_files(root: str):
    ignore = {
        ".git",
        "node_modules",
        ".next",
        "dist",
        "build",
        "coverage",
        ".sopanza/work",
    }
    for dirpath, dirnames, files in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in ignore]
        for f in files:
            if (
                re.search(r"\.(ts|tsx|js|jsx|mjs)$", f)
                and ".test." not in f
                and ".spec." not in f
            ):
                yield os.path.join(dirpath, f)


def _parse_eslint(out: str) -> list[Diagnostic]:
    diags: list[Diagnostic] = []
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return diags
    for file in data:
        for m in file.get("messages", []):
            if m.get("severity", 0) >= 2:
                diags.append(
                    Diagnostic(
                        m.get("line", 0),
                        m.get("column", 0),
                        m.get("ruleId") or "",
                        m.get("message", ""),
                    )
                )
    return diags


def _parse_tsc(out: str) -> list[Diagnostic]:
    diags: list[Diagnostic] = []
    for ln in out.splitlines():
        m = re.match(r".*?\((\d+),(\d+)\):\s+error\s+(TS\d+):\s+(.*)", ln)
        if m:
            diags.append(
                Diagnostic(int(m.group(1)), int(m.group(2)), m.group(3), m.group(4))
            )
    return diags
