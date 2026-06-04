"""The escalation loop - the agnostic brain.

Ladder (each rung cheaper held longer than the one above):
  PLAN (Opus, optional) -> SCAFFOLD (Sonnet) -> LOCAL LOOP (free) -> RESCUE (Sonnet)

  PLAN     : Opus writes the contract (spec). Skippable for simple tasks.
  SCAFFOLD : Sonnet writes the tests + a skeleton with TODO holes (free context
             - conventions + exemplars - injected here too).
  LOCAL    : the local model fills the holes; the adapter's deterministic ladder
             checks for free; compressed feedback goes back; repeat to the limit.
  RESCUE   : Sonnet gives a short hint; hand back to the local loop.

Only PLAN, SCAFFOLD and RESCUE spend money.
"""

from __future__ import annotations

import os
import re as _re

import skills_runtime as sk
from clients.claude_client import ClaudeAPIClient, ClaudeCLIClient, MockClaudeClient
from clients.local_client import CODE_BLOCK, LocalModel, MockLocalModel, extract_code
from core import git
from core.types import CheckCtx, compress
from metrics import Ledger


def _spec_block(text: str) -> str:
    if "```spec" in text:
        return text.split("```spec", 1)[1].split("```", 1)[0].strip()
    return text.strip()


def _delegate_block(text: str) -> str | None:
    """Extract a ```delegate block. Returns None if not found (i.e. plan chose to plan)."""
    if "```delegate" in text:
        return text.split("```delegate", 1)[1].split("```", 1)[0].strip()
    return None


def _extract_tag(text: str, tag: str) -> str:
    m = _re.search(rf"<{tag}>(.*?)</{tag}>", text, _re.DOTALL)
    return m.group(1).strip() if m else ""


def _strip_fences(text: str) -> str:
    """Remove optional code-fence wrapping from inside an XML tag."""
    m = _re.match(r"```[A-Za-z0-9_+\-]*\n(.*?)```\s*$", text.strip(), _re.DOTALL)
    return m.group(1).strip() if m else text.strip()


_VALID_EXTS = {
    "typescript": (".ts", ".tsx", ".js", ".jsx", ".mjs"),
    "python": (".py",),
}


def _validate_picked_path(path: str, language: str) -> bool:
    if not path or os.path.isabs(path):
        return False
    if ".." in path.split(os.sep):
        return False
    return any(path.endswith(e) for e in _VALID_EXTS.get(language, ()))


def _make_claude(cfg):
    if cfg.mock:
        return MockClaudeClient(cfg)
    return ClaudeCLIClient(cfg) if cfg.claude_backend == "cli" else ClaudeAPIClient(cfg)


class Orchestrator:
    def __init__(self, cfg, adapter):
        self.cfg = cfg
        self.adapter = adapter
        self.ledger = Ledger(
            features={
                "opus_plan": cfg.plan,
                "exemplars": cfg.use_exemplars,
                "conventions": cfg.use_conventions,
                "local": not cfg.baseline,
            }
        )
        self.local = MockLocalModel(cfg) if cfg.mock else LocalModel(cfg)
        self._claude = None
        self._ctx_blocks = ("", "")  # (conventions, exemplars), set in gather_context

    @property
    def claude(self):
        # Lazy: only built when a paid tier is actually called, so the MCP path
        # (which never calls Claude from Python) needs no API key.
        if self._claude is None:
            self._claude = _make_claude(self.cfg)
        return self._claude

    def log(self, msg: str) -> None:
        if self.cfg.verbose:
            print(msg)

    # -- step 1: PLAN (Opus) — gateway + architect -------------------------
    def plan(self, task: str) -> str:
        if not self.cfg.plan:
            return ""
        self.log(f"PLAN     -> Opus: routing ({self.cfg.plan_model})")
        text, usage = self.claude.complete(
            sk.load_role_prompt("plan", self.cfg.repo_root),
            sk.plan_user(task),
            model=self.cfg.plan_model,
        )
        self.ledger.record_claude("plan", usage, self.cfg.plan_model)
        delegate = _delegate_block(text)
        if delegate is not None:
            self.log("PLAN     -> delegated to scaffold (straightforward task)")
            return delegate
        spec = _spec_block(text)
        self.log("PLAN     -> planned. Spec handed to scaffold.")
        return spec

    # -- free knowledge injection -----------------------------------------
    def gather_context(self, task: str) -> None:
        conv_block, exem_block = "", ""
        if self.cfg.use_conventions:
            conv = self.adapter.conventions(self.cfg.repo_root)
            if conv:
                self.ledger.conventions_used = True
                conv_block = f"\nHouse conventions (follow exactly):\n{conv}\n"
                self.log("CTX      -> conventions injected (free)")
        if self.cfg.use_exemplars:
            exs = self.adapter.find_exemplars(
                task, self.cfg.repo_root, self.cfg.exemplar_k
            )
            if exs:
                self.ledger.exemplars_used = len(exs)
                body = "\n".join(
                    f"// from {e.path} ({e.name})\n{e.source}" for e in exs
                )
                exem_block = (
                    f"\nImitate these in-repo exemplars:\n"
                    f"```{self.adapter.code_fence}\n{body}\n```\n"
                )
                self.log(
                    f"CTX      -> {len(exs)} exemplar(s) injected (free): "
                    f"{', '.join(e.name for e in exs)}"
                )
        self._ctx_blocks = (conv_block, exem_block)

    # -- step 2: SCAFFOLD (Sonnet) ----------------------------------------
    def scaffold(self, task: str, spec: str) -> tuple[str, str, str, str]:
        """Returns (spec, test_src, skeleton_code, picked_path)."""
        conv, exem = self._ctx_blocks
        self.log(f"SCAFFOLD -> Sonnet: tests + skeleton ({self.cfg.scaffold_model})")
        system = sk.load_role_prompt("scaffold", self.cfg.repo_root)
        user = sk.scaffold_user(task, spec, conv, exem)
        text, usage = self.claude.complete(system, user, model=self.cfg.scaffold_model)
        self.ledger.record_claude("scaffold", usage, self.cfg.scaffold_model)
        picked_path = _extract_tag(text, "path")
        test_src = _strip_fences(_extract_tag(text, "tests"))
        skeleton = _strip_fences(_extract_tag(text, "skeleton"))
        if not test_src:
            blocks = CODE_BLOCK.findall(text)
            test_src = blocks[0].strip() if blocks else ""
            skeleton = blocks[1].strip() if len(blocks) > 1 else ""
        skeleton = skeleton or "// (no skeleton returned)"
        if not spec:
            spec = f"(derived during scaffolding for: {task})"
        return spec, test_src, skeleton, picked_path

    # -- deterministic ladder (via the adapter) ---------------------------
    def check(
        self, code: str, module_path: str, test_path: str, read_only: bool = False
    ) -> tuple[bool, str, str]:
        open(module_path, "w", encoding="utf-8").write(code)
        ctx = CheckCtx(
            code=code,
            module_path=module_path,
            test_path=test_path,
            repo_root=self.cfg.repo_root,
        )
        results = []
        for step in self.cfg.deterministic_order:
            if step not in self.adapter.supported_steps:
                continue
            if read_only and step in ("fix", "format"):
                continue
            r = self.adapter.run_step(step, ctx)
            self.ledger.record_catch(r.name, len(r.diagnostics))
            if not read_only and r.code_after and r.code_after != code:
                code = r.code_after
                ctx.code = code
                self.ledger.deterministic_fixes += 1
            results.append(r)
            if step == "syntax" and not r.ok:
                break
        ran_test = [r for r in results if r.name == "test" and not r.skipped]
        passed = bool(ran_test) and all(r.ok for r in ran_test)
        feedback = compress(results, self.cfg)
        if not ran_test:
            feedback = (
                feedback + "\nNOTE: no test runner ran - install a runner "
                "(e.g. vitest) in the project so the loop has a verdict."
            ).strip()
        return passed, feedback, code

    # -- run --------------------------------------------------------------
    def run(self, task: str, workdir: str) -> bool:
        a = self.adapter

        spec = self.plan(task)
        self.gather_context(task)
        conv, exem = self._ctx_blocks
        spec, test_src, skeleton, picked_path = self.scaffold(task, spec)

        # Resolve the implementation and test paths.
        if self.cfg.target_file:
            module_path = os.path.join(self.cfg.repo_root, self.cfg.target_file)
            test_path = a.test_path_for(module_path)
            os.makedirs(os.path.dirname(module_path) or ".", exist_ok=True)
            in_place = True
        elif picked_path and _validate_picked_path(picked_path, a.code_fence):
            module_path = os.path.join(self.cfg.repo_root, picked_path)
            test_path = a.test_path_for(module_path)
            os.makedirs(os.path.dirname(module_path) or ".", exist_ok=True)
            in_place = True
            self.log(f"SCAFFOLD -> picked path: {picked_path}")
        else:
            os.makedirs(workdir, exist_ok=True)
            module_path = os.path.join(workdir, a.module_filename)
            test_path = os.path.join(workdir, a.test_filename)
            in_place = False

        open(test_path, "w", encoding="utf-8").write(test_src)
        open(module_path, "w", encoding="utf-8").write(skeleton)

        # Commit the RED baseline (tests + skeleton). Claude wrote the tests, so
        # they're trusted and frozen; the local model edits only the impl after.
        committed = False
        if in_place and self.cfg.use_git and git.is_repo(self.cfg.repo_root):
            ok, detail = git.commit_paths(
                self.cfg.repo_root,
                [test_path, module_path],
                f"test: scaffold for {task[:60]} [sopanza]",
            )
            committed = ok
            self.log(
                f"GIT      -> red baseline commit: {'ok (tests+skeleton)' if ok else detail}"
            )
        test_hash = git.file_hash(test_path)

        ok = self._grind(
            spec,
            skeleton,
            conv,
            exem,
            module_path,
            test_path,
            test_hash=test_hash,
            test_src=test_src,
            committed=committed,
        )

        display_path = (
            self.cfg.target_file or picked_path or os.path.relpath(module_path)
        )
        if in_place:
            self.log(
                f"DONE     -> {'PASS (green)' if ok else 'FAIL (still red)'}. "
                f"Implementation left UNCOMMITTED in {display_path}."
            )
            if committed:
                self.log(
                    f"         -> review `git diff` | keep: git add+commit | "
                    f"revert: git checkout -- {display_path}"
                )
        return ok

    def _grind(
        self,
        spec: str,
        skeleton: str,
        conv: str,
        exem: str,
        module_path: str,
        test_path: str,
        *,
        test_hash: str = "",
        test_src: str = "",
        committed: bool = False,
    ) -> bool:
        a = self.adapter
        mod_label = os.path.basename(module_path)
        laborer_system = sk.load_role_prompt("laborer", self.cfg.repo_root)
        code = skeleton
        feedback = "(first attempt - implement the bodies; do NOT change the tests)"
        rescues, budget = 0, self.cfg.max_local_rounds
        if self.cfg.baseline:
            budget = max(budget, 8)

        while True:
            for _ in range(budget):
                self.ledger.local_rounds += 1
                who = "CLAUDE(base)" if self.cfg.baseline else "LOCAL"
                self.log(
                    f"{who:8.8s} -> round {self.ledger.local_rounds}"
                    f"{'' if self.cfg.baseline else ' (free)'}"
                )
                reply = self._labor(
                    laborer_system,
                    sk.laborer_user(
                        spec, mod_label, a.code_fence, code, feedback, conv, exem
                    ),
                )
                code = extract_code(reply)[: self.cfg.max_code_chars]
                passed, feedback, code = self.check(code, module_path, test_path)
                # Tests are sacred: fail the round if generated code mutated tests.
                if test_hash and git.file_hash(test_path) != test_hash:
                    if committed and git.restore_path(self.cfg.repo_root, test_path):
                        self.log(
                            "WARN     -> tests mutated; restored from git baseline"
                        )
                    elif test_src:
                        open(test_path, "w", encoding="utf-8").write(test_src)
                        self.log("WARN     -> tests mutated; rewrote original")
                    passed = False
                    feedback = (
                        "CRITICAL: your code mutated the test file. "
                        "Tests are frozen. Fix your implementation to "
                        "pass the ORIGINAL tests without side effects."
                    )
                if passed:
                    open(module_path, "w", encoding="utf-8").write(code)
                    self.log(f"PASS     -> tests green. Wrote {module_path}")
                    return True
                self.log(f"         red. feedback:\n{_indent(feedback)}")

            if self.cfg.baseline or rescues >= self.cfg.max_claude_rescues:
                self.log("STOP     -> budget exhausted. Giving up.")
                return False
            rescues += 1
            self.log(
                f"RESCUE   -> Sonnet hint ({self.cfg.rescue_model}, paid #{rescues})"
            )
            hint, usage = self.claude.complete(
                sk.load_role_prompt("rescue", self.cfg.repo_root),
                sk.rescue_user(
                    spec, self.ledger.local_rounds, code, feedback, a.code_fence
                ),
                model=self.cfg.rescue_model,
            )
            self.ledger.record_claude("rescue", usage, self.cfg.rescue_model)
            self.log(f"         hint: {hint.strip()}")
            feedback = f"Senior engineer hint: {hint.strip()}\n\nPrevious feedback:\n{feedback}"
            budget = self.cfg.local_rounds_after_rescue

    # -- who writes the code? --------------------------------------------
    def _labor(self, system: str, user: str) -> str:
        if self.cfg.baseline:
            text, usage = self.claude.complete(
                system, user, model=self.cfg.scaffold_model
            )
            self.ledger.record_claude("laborer", usage, self.cfg.scaffold_model)
            return text
        return self.local.generate(system, user)


def _indent(s: str, pad: str = "         ") -> str:
    return "\n".join(pad + ln for ln in s.splitlines())
