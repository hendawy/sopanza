"""Agnostic core types. These know nothing about Python, ruff, or pytest -
they're the neutral currency every LanguageAdapter speaks back to the core.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field


@dataclass
class Diagnostic:
    line: int
    col: int
    code: str
    message: str

    def short(self) -> str:
        loc = f"{self.line}:{self.col}" if self.line else "?"
        head = f"[{self.code}] " if self.code else ""
        return f"{loc} {head}{self.message}".strip()


@dataclass
class StepResult:
    """The outcome of one rung on the deterministic ladder."""

    name: str
    ok: bool  # True == nothing more to fix at this step
    diagnostics: list[Diagnostic] = field(default_factory=list)
    code_after: str | None = None  # set if the step rewrote the code (a free fix)
    raw_tail: str = ""  # truncated raw output (e.g. a pytest traceback)
    skipped: bool = False  # tool not installed / step unsupported


@dataclass
class Exemplar:
    """A real in-repo snippet the local model should imitate. The cheapest way
    to give a small model your conventions is an example it can copy."""

    name: str
    path: str
    source: str


@dataclass
class CheckCtx:
    """Everything an adapter step might need, passed by the agnostic core."""

    code: str
    module_path: str
    test_path: str
    repo_root: str


def tool_available(name: str) -> bool:
    return shutil.which(name) is not None


def safe_run(cmd, cwd=None, timeout=120):
    """Run a subprocess with a hard timeout. Returns (proc, err) where err is
    None | 'timeout' | 'missing'. Generated code can hang or loop forever, so
    nothing the agent runs is allowed to block indefinitely."""
    import subprocess

    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, cwd=cwd, timeout=timeout
        )
        return proc, None
    except subprocess.TimeoutExpired:
        return None, "timeout"
    except FileNotFoundError:
        return None, "missing"


def tail(s: str, n: int = 60) -> str:
    return "\n".join(s.splitlines()[-n:])


def compress(results: list[StepResult], cfg) -> str:
    """Turn raw step output into the SMALLEST useful prompt fragment. This is the
    function standing between verbose tool spew and your token bill."""
    lines: list[str] = []
    for r in results:
        if r.skipped or (r.ok and not r.diagnostics and not r.raw_tail):
            continue
        if r.diagnostics:
            shown = r.diagnostics[: cfg.max_diagnostics]
            lines.append(f"{r.name}: {len(r.diagnostics)} issue(s)")
            lines += [f"  {d.short()}" for d in shown]
            if len(r.diagnostics) > cfg.max_diagnostics:
                lines.append(
                    f"  ... (+{len(r.diagnostics) - cfg.max_diagnostics} more)"
                )
        if r.raw_tail:
            t = "\n".join(r.raw_tail.splitlines()[-cfg.max_traceback_lines :])
            lines.append(f"{r.name} output (tail):\n{t}")
    return "\n".join(lines).strip()
