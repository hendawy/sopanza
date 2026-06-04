"""The local 'laborer' model, served by Ollama.

Real implementation talks to Ollama's HTTP API. The mock simulates a small
model that improves across rounds once it's shown deterministic feedback - so
you can exercise the whole loop with no network, no GPU, and no API key.
"""

from __future__ import annotations

import json
import re
import urllib.request

CODE_BLOCK = re.compile(r"```[A-Za-z0-9_+\-]*\n(.*?)```", re.DOTALL)


def extract_code(text: str) -> str:
    m = CODE_BLOCK.search(text)
    return (m.group(1) if m else text).strip()


class LocalModel:
    def __init__(self, cfg):
        self.cfg = cfg

    def generate(self, system: str, user: str) -> str:
        payload = {
            "model": self.cfg.local_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "options": {"temperature": 0.1},
        }
        req = urllib.request.Request(
            f"{self.cfg.ollama_url}/api/chat",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=600) as resp:
            data = json.loads(resp.read())
        return data["message"]["content"]


class MockLocalModel:
    """Simulates a flaky 3-4B model. To make ablation visible offline, it
    converges FASTER when exemplars are present in the prompt (imitation is a
    small model's strength) and flails an extra round without them. With a real
    model this behaviour is emergent; here it's simulated, but the measurement
    machinery exercised is identical."""

    def __init__(self, cfg):
        self.cfg = cfg
        self._round = 0

    def generate(self, system: str, user: str) -> str:
        self._round += 1
        has_exemplars = "in-repo exemplars" in user
        fix_round = 2 if has_exemplars else 4  # no example -> flails longer
        if self._round < fix_round:
            return "```python\ndef add(a, b):\n    return a - b  # oops\n```"
        return "```python\ndef add(a, b):\n    return a + b\n```"
