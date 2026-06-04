"""PythonAdapter: every Python-specific thing, sealed behind the seam.

This is where ecosystem knowledge concentrates - the tools, how to parse their
output, how to find exemplars, where conventions live. The agnostic core imports
nothing from here except through the LanguageAdapter interface.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess

from adapters.base import LanguageAdapter
from core.types import (
    CheckCtx,
    Diagnostic,
    Exemplar,
    StepResult,
    safe_run,
    tail,
    tool_available,
)


class PythonAdapter(LanguageAdapter):
    name = "python"
    language_label = "Python"
    code_fence = "python"
    module_filename = "solution.py"
    test_filename = "test_solution.py"
    planner_instructions = (
        "Write a pytest test file that imports from `solution` "
        "(e.g. `from solution import foo`)."
    )
    supported_steps = ("syntax", "fix", "format", "type", "arch", "test")

    def test_path_for(self, module_path: str) -> str:
        d = os.path.dirname(module_path)
        base, _ = os.path.splitext(os.path.basename(module_path))
        return os.path.join(d, f"test_{base}.py")

    # -- dispatch ---------------------------------------------------------
    def run_step(self, step: str, ctx: CheckCtx) -> StepResult:
        fn = {
            "syntax": lambda: self._syntax(ctx.code),
            "fix": lambda: self._ruff_fix(ctx.module_path, ctx.code),
            "format": lambda: self._format(ctx.module_path, ctx.code),
            "type": lambda: self._pyright(ctx.module_path),
            "arch": lambda: self._arch(ctx.repo_root),
            "test": lambda: self._test(ctx.test_path),
        }.get(step)
        return fn() if fn else StepResult(step, ok=True, skipped=True)

    # -- steps ------------------------------------------------------------
    def _syntax(self, code: str) -> StepResult:
        """stdlib, instant, always available. If it doesn't parse, that's the bug."""
        try:
            ast.parse(code)
            return StepResult("syntax", ok=True)
        except SyntaxError as e:
            d = Diagnostic(e.lineno or 0, e.offset or 0, "SyntaxError", e.msg)
            return StepResult("syntax", ok=False, diagnostics=[d])

    def _ruff_fix(self, path: str, code: str) -> StepResult:
        if not tool_available("ruff"):
            return StepResult("fix", ok=True, skipped=True)
        subprocess.run(
            ["ruff", "check", "--fix", "--quiet", path], capture_output=True, text=True
        )
        fixed = open(path, encoding="utf-8").read()
        proc = subprocess.run(
            ["ruff", "check", "--output-format", "concise", path],
            capture_output=True,
            text=True,
        )
        diags = _parse_ruff(proc.stdout)
        return StepResult(
            "fix",
            ok=not diags,
            diagnostics=diags,
            code_after=fixed if fixed != code else None,
        )

    def _format(self, path: str, code: str) -> StepResult:
        if tool_available("ruff"):
            subprocess.run(
                ["ruff", "format", "--quiet", path], capture_output=True, text=True
            )
        elif tool_available("black"):
            subprocess.run(["black", "--quiet", path], capture_output=True, text=True)
        else:
            return StepResult("format", ok=True, skipped=True)
        out = open(path, encoding="utf-8").read()
        return StepResult("format", ok=True, code_after=out if out != code else None)

    def _pyright(self, path: str) -> StepResult:
        """The big lever for 'fixed libs': checks against the REAL installed deps,
        so hallucinated APIs and wrong signatures die here for free."""
        if not tool_available("pyright"):
            return StepResult("type", ok=True, skipped=True)
        proc = subprocess.run(
            ["pyright", "--outputjson", path], capture_output=True, text=True
        )
        diags = _parse_pyright(proc.stdout)
        return StepResult("type", ok=not diags, diagnostics=diags)

    def _arch(self, repo_root: str) -> StepResult:
        """Your design pattern as a passing/failing check. import-linter reads its
        contract from .importlinter / setup.cfg in the repo."""
        if not tool_available("lint-imports"):
            return StepResult("arch", ok=True, skipped=True)
        proc = subprocess.run(
            ["lint-imports"], capture_output=True, text=True, cwd=repo_root
        )
        ok = proc.returncode == 0
        return StepResult(
            "arch", ok=ok, raw_tail="" if ok else tail(proc.stdout + proc.stderr, 20)
        )

    def _test(self, test_path: str) -> StepResult:
        workdir = os.path.dirname(os.path.abspath(test_path)) or "."
        if tool_available("pytest"):
            proc, err = safe_run(
                ["pytest", "-q", "--no-header", os.path.basename(test_path)],
                cwd=workdir,
                timeout=120,
            )
            if err == "timeout":
                return StepResult(
                    "test",
                    ok=False,
                    raw_tail="tests timed out (possible infinite loop)",
                )
            return StepResult(
                "test",
                ok=proc.returncode == 0,
                raw_tail=tail(proc.stdout + proc.stderr),
            )
        return _stdlib_test_fallback(test_path)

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
        """Rank in-repo definitions by lexical overlap with the task, using the
        AST to pull clean top-level functions/classes (not whole noisy files).
        A small model imitates far better than it recalls - this is high leverage."""
        wanted = _tokens(task)
        scored: list[tuple[int, Exemplar]] = []
        for path in _py_files(repo_root):
            try:
                src = open(path, encoding="utf-8").read()
                tree = ast.parse(src)
            except (OSError, SyntaxError):
                continue
            lines = src.splitlines()
            for node in tree.body:
                if not isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                ):
                    continue
                doc = ast.get_docstring(node) or ""
                score = len(wanted & _tokens(f"{node.name} {doc}"))
                if score == 0:
                    continue
                seg = "\n".join(
                    lines[node.lineno - 1 : getattr(node, "end_lineno", node.lineno)]
                )
                scored.append(
                    (
                        score,
                        Exemplar(
                            node.name, os.path.relpath(path, repo_root), seg[:1200]
                        ),
                    )
                )
        scored.sort(key=lambda t: t[0], reverse=True)
        return [e for _, e in scored[:k]]


# -- module-level helpers (Python-specific, so they live here) -------------


def _tokens(s: str) -> set[str]:
    import re

    return {w.lower() for w in re.findall(r"[A-Za-z_]{3,}", s)}


def _py_files(root: str):
    ignore = {".git", "__pycache__", "_work", ".venv", "venv", "node_modules"}
    for dirpath, dirnames, files in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in ignore]
        for f in files:
            if f.endswith(".py") and not f.startswith("test_"):
                yield os.path.join(dirpath, f)


def _parse_ruff(out: str) -> list[Diagnostic]:
    diags: list[Diagnostic] = []
    for ln in out.splitlines():
        parts = ln.split(":", 3)
        if len(parts) < 4:
            continue
        try:
            line, col = int(parts[1]), int(parts[2])
        except ValueError:
            continue
        rest = parts[3].strip().split(" ", 1)
        diags.append(
            Diagnostic(
                line, col, rest[0] if rest else "", rest[1] if len(rest) > 1 else ""
            )
        )
    return diags


def _parse_pyright(out: str) -> list[Diagnostic]:
    diags: list[Diagnostic] = []
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return diags
    for d in data.get("generalDiagnostics", []):
        if d.get("severity") != "error":
            continue
        rng = d.get("range", {}).get("start", {})
        diags.append(
            Diagnostic(
                rng.get("line", 0) + 1,
                rng.get("character", 0) + 1,
                d.get("rule", ""),
                d.get("message", "").splitlines()[0],
            )
        )
    return diags


def _stdlib_test_fallback(test_path: str) -> StepResult:
    """Minimal pytest stand-in so the project runs before `pip install pytest`.
    Guarded by a SIGALRM timeout (Unix/macOS) so a generated infinite loop in a
    test can't hang the whole agent."""
    import importlib
    import importlib.util
    import signal
    import sys
    import traceback
    from contextlib import contextmanager

    @contextmanager
    def _time_limit(seconds: int):
        def _raise(signum, frame):
            raise TimeoutError("test execution timed out")

        has_alarm = hasattr(signal, "SIGALRM")
        if has_alarm:
            signal.signal(signal.SIGALRM, _raise)
            signal.alarm(seconds)
        try:
            yield
        finally:
            if has_alarm:
                signal.alarm(0)

    workdir = os.path.dirname(os.path.abspath(test_path)) or "."
    sys.dont_write_bytecode = True  # don't litter the user's repo with __pycache__
    if workdir not in sys.path:
        sys.path.insert(0, workdir)
    # Drop ANY cached module whose file lives in the work dir (not just
    # "solution") so each round re-imports the freshly written source. Without
    # this, an arbitrary module name (e.g. add.py) would serve a stale version.
    wd_abs = os.path.abspath(workdir)
    for name, m in list(sys.modules.items()):
        f = getattr(m, "__file__", None)
        if f and os.path.abspath(f).startswith(wd_abs):
            sys.modules.pop(name, None)
    sys.modules.pop("_under_test", None)
    importlib.invalidate_caches()

    spec = importlib.util.spec_from_file_location("_under_test", test_path)
    mod = importlib.util.module_from_spec(spec)
    try:
        with _time_limit(30):
            spec.loader.exec_module(mod)  # type: ignore[union-attr]
    except Exception:
        return StepResult("test", ok=False, raw_tail=traceback.format_exc())

    tests = [
        getattr(mod, n)
        for n in dir(mod)
        if n.startswith("test_") and callable(getattr(mod, n))
    ]
    if not tests:
        return StepResult("test", ok=False, raw_tail="no test_* functions found")
    failures: list[str] = []
    for fn in tests:
        try:
            with _time_limit(30):
                fn()
        except Exception:
            failures.append(f"{fn.__name__} FAILED\n{traceback.format_exc()}")
    return StepResult("test", ok=not failures, raw_tail="\n".join(failures))
