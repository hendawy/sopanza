"""The seam.

`LanguageAdapter` is the ONE interface the agnostic core talks to. Everything
that knows what Python (or TypeScript, or Go) is lives behind an implementation
of this class. Add a language => write one new adapter; the core never changes.

The core walks a ladder of named steps (config.deterministic_order) and asks the
adapter to run each. Steps are generic on purpose:

    syntax  -> does it even parse?
    fix     -> auto-repair what can be auto-repaired (FREE fixes)
    format  -> normalise style (never spend a token on whitespace)
    type    -> type/usage check against the REAL installed deps
    arch    -> architectural/layering rules (your design pattern, enforced)
    test    -> behavioural ground truth

Plus two knowledge ports the core injects into the laborer's prompt:

    conventions(repo)        -> the house rules a small model can't infer
    find_exemplars(task,repo)-> real files that already do the thing, to imitate
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from core.types import CheckCtx, Exemplar, StepResult


class LanguageAdapter(ABC):
    #: human-readable, e.g. "python"
    name: str = "abstract"
    #: shown to the models, e.g. "Python" / "TypeScript"
    language_label: str = "code"
    #: markdown fence language for code blocks, e.g. "python" / "typescript"
    code_fence: str = ""
    #: filename the laborer writes, e.g. "solution.py" / "solution.ts"
    module_filename: str = "solution.txt"
    #: test filename, e.g. "test_solution.py" / "solution.test.ts"
    test_filename: str = "test_solution.txt"
    #: framework-specific instruction for the planner's test block
    planner_instructions: str = "Write a test file for the module."
    #: which ladder steps this adapter implements; the core skips the rest
    supported_steps: tuple[str, ...] = ()

    @abstractmethod
    def run_step(self, step: str, ctx: CheckCtx) -> StepResult:
        """Run one named ladder step and report a neutral StepResult."""

    @abstractmethod
    def conventions(self, repo_root: str) -> str:
        """House rules to drop verbatim into the laborer system context."""

    @abstractmethod
    def find_exemplars(self, task: str, repo_root: str, k: int) -> list[Exemplar]:
        """Up to `k` in-repo snippets most relevant to the task."""

    def test_path_for(self, module_path: str) -> str:
        """Conventional test path next to an implementation file. Override per
        language. Default: `<dir>/<base>_test<ext>`."""
        import os

        d = os.path.dirname(module_path)
        base, ext = os.path.splitext(os.path.basename(module_path))
        return os.path.join(d, f"{base}_test{ext}")
