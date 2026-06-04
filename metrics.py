"""Token accounting + per-component contribution.

A 'token saver' you can't measure is just a vibe. Beyond counting the only thing
that costs money (Claude), this ledger records what each FREE component actually
caught or fixed, so you can answer the question that makes the packaging honest:

    does every piece pay for itself, or is one just along for the ride?

Two complementary views:
  - within a run: `caught` shows which deterministic step surfaced each error,
    and `deterministic_fixes` counts free repairs.
  - across runs: flip a feature flag off (e.g. --no-exemplars), rerun, and diff
    `claude_tokens` / `local_rounds`. That delta is that component's contribution.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ClaudeCall:
    role: str  # "plan" | "scaffold" | "rescue" | "laborer"(baseline)
    input_tokens: int
    output_tokens: int
    cost_usd: float = 0.0
    model: str = ""


@dataclass
class Ledger:
    calls: list[ClaudeCall] = field(default_factory=list)
    local_rounds: int = 0
    deterministic_fixes: int = 0  # free repairs that changed the code
    caught: dict[str, int] = field(default_factory=dict)  # step -> issues surfaced
    exemplars_used: int = 0
    conventions_used: bool = False
    features: dict[str, bool] = field(default_factory=dict)  # what was enabled

    def record_claude(self, role: str, usage: dict, model: str = "") -> None:
        self.calls.append(
            ClaudeCall(
                role,
                usage.get("input_tokens", 0),
                usage.get("output_tokens", 0),
                usage.get("cost_usd", 0.0),
                _short_model(model),
            )
        )

    def record_catch(self, step: str, n: int) -> None:
        if n:
            self.caught[step] = self.caught.get(step, 0) + n

    @property
    def claude_tokens(self) -> int:
        return sum(c.input_tokens + c.output_tokens for c in self.calls)

    @property
    def claude_cost(self) -> float:
        return sum(c.cost_usd for c in self.calls)

    def summary(self) -> str:
        feats = " ".join(
            f"{k}={'on' if v else 'OFF'}" for k, v in self.features.items()
        )
        caught = ", ".join(f"{s}:{n}" for s, n in self.caught.items()) or "none"
        call_lines = []
        for c in self.calls:
            unit = (
                f"${c.cost_usd:.4f}"
                if c.cost_usd
                else f"{c.input_tokens + c.output_tokens} tok"
            )
            call_lines.append(f"    - {c.role:<10} {c.model:<8}: {unit:>10}")
        if self.claude_cost > 0:
            bill = f"  Claude cost (total)   : ${self.claude_cost:.4f}   <- the bill"
        else:
            bill = f"  Claude tokens (total) : {self.claude_tokens}   <- the bill"
        lines = [
            "-" * 52,
            "TOKEN LEDGER",
            f"  features              : {feats}",
            f"  Claude calls          : {len(self.calls)}",
            *call_lines,
            bill,
            "  - free work -",
            f"  Local model rounds    : {self.local_rounds}",
            f"  Deterministic fixes   : {self.deterministic_fixes}",
            f"  Issues caught by step : {caught}",
            f"  Exemplars injected    : {self.exemplars_used}",
            f"  Conventions injected  : {self.conventions_used}",
            "-" * 52,
        ]
        return "\n".join(lines)


def _short_model(m: str) -> str:
    m = (m or "").lower()
    if "opus" in m:
        return "opus"
    if "sonnet" in m:
        return "sonnet"
    if "haiku" in m:
        return "haiku"
    return m[:8]
