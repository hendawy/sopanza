"""The Claude tiers - the only components that cost money.

Each call specifies WHICH model to use, so the orchestrator can route per role:
Opus to plan, Sonnet to scaffold and rescue. Same interface everywhere:
    complete(system, user, model) -> (text, usage)

Backends:
  - ClaudeAPIClient : Anthropic SDK + ANTHROPIC_API_KEY. usage = real token counts.
  - ClaudeCLIClient : `claude -p ... --model <m> --output-format json` (Claude
                      Code). usage = {cost_usd}. Runs from a throwaway temp cwd.
  - MockClaudeClient: canned plan/scaffold/hint, fully offline.
"""

from __future__ import annotations

import json
import os
import tempfile


class ClaudeAPIClient:
    def __init__(self, cfg):
        self.cfg = cfg
        from anthropic import Anthropic

        self.client = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    def complete(self, system: str, user: str, model: str, max_tokens: int = 2000):
        msg = self.client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        text = "".join(b.text for b in msg.content if b.type == "text")
        return text, {
            "input_tokens": msg.usage.input_tokens,
            "output_tokens": msg.usage.output_tokens,
        }


class ClaudeCLIClient:
    """Routes paid calls through the Claude Code CLI (`claude -p`)."""

    def __init__(self, cfg):
        self.cfg = cfg
        self._tmpdir = tempfile.TemporaryDirectory(prefix="sopanza_cli_")

    def complete(self, system: str, user: str, model: str, max_tokens: int = 2000):
        import subprocess

        prompt = f"{system}\n\n{user}"
        cmd = ["claude", "-p", prompt, "--output-format", "json", "--model", model]
        proc = subprocess.run(
            cmd, capture_output=True, text=True, cwd=self._tmpdir.name, timeout=300
        )
        if proc.returncode != 0:
            raise RuntimeError(f"claude CLI failed: {proc.stderr.strip()[:300]}")
        data = json.loads(proc.stdout)
        return data.get("result", ""), {
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": float(data.get("total_cost_usd", 0.0)),
        }


class MockClaudeClient:
    def __init__(self, cfg):
        self.cfg = cfg
        self._labor_round = 0

    def complete(self, system: str, user: str, model: str, max_tokens: int = 2000):
        s = system.lower()
        if "gateway" in s:  # PLAN (Opus) — gateway
            text = (
                "```delegate\nadd(a, b) — returns the arithmetic sum of two "
                "numbers. Works for ints and floats. Straightforward utility.\n```"
            )
            usage = {"input_tokens": 160, "output_tokens": 60}
        elif "implementer" in s:  # baseline laborer (Claude implements)
            self._labor_round += 1
            text = (
                "```python\ndef add(a, b):\n    return a - b  # oops\n```"
                if self._labor_round == 1
                else "```python\ndef add(a, b):\n    return a + b\n```"
            )
            usage = {"input_tokens": 240, "output_tokens": 120}
        elif "scaffold" in s:  # SCAFFOLD (Sonnet): tests + skeleton
            text = (
                "<path>solution.py</path>\n\n"
                "<tests>\n"
                "from solution import add\n\n"
                "def test_add_ints():\n    assert add(2, 3) == 5\n\n"
                "def test_add_floats():\n    assert add(1.5, 2.5) == 4.0\n"
                "</tests>\n\n"
                "<skeleton>\n"
                "def add(a, b):\n"
                '    """Return the sum of a and b."""\n'
                "    raise NotImplementedError\n"
                "</skeleton>"
            )
            usage = {"input_tokens": 220, "output_tokens": 150}
        else:  # RESCUE (Sonnet)
            text = "Your add() subtracts instead of adding. Use `a + b`."
            usage = {"input_tokens": 220, "output_tokens": 18}
        return text, usage
