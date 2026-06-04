"""Tiny git helper (agnostic). Used to commit the red baseline (tests + skeleton)
and to restore tests if generated code ever tampers with them.

Pathspec commits (`git commit -- <paths>`) touch ONLY the named files, so the
user's other working-tree changes are never swept up.
"""

from __future__ import annotations

import hashlib
import os

from core.types import safe_run


def is_repo(root: str) -> bool:
    proc, err = safe_run(
        ["git", "rev-parse", "--is-inside-work-tree"], cwd=root, timeout=15
    )
    return bool(proc) and proc.returncode == 0 and proc.stdout.strip() == "true"


def commit_paths(root: str, paths: list[str], message: str) -> tuple[bool, str]:
    """Stage + commit ONLY these paths. Returns (ok, detail)."""
    rel = [os.path.relpath(p, root) for p in paths]
    add, e1 = safe_run(["git", "add", "--", *rel], cwd=root, timeout=30)
    if e1 or (add and add.returncode != 0):
        return False, "git add failed"
    com, e2 = safe_run(
        ["git", "commit", "-m", message, "--", *rel], cwd=root, timeout=30
    )
    if e2:
        return False, "git commit timed out / missing"
    if com.returncode != 0:
        # most common: "nothing to commit" - not fatal
        return False, (com.stdout + com.stderr).strip().splitlines()[-1] if (
            com.stdout + com.stderr
        ).strip() else "nothing to commit"
    return True, "committed"


def restore_path(root: str, path: str) -> bool:
    """Restore a path to its last committed state (used to undo test tampering)."""
    rel = os.path.relpath(path, root)
    proc, err = safe_run(["git", "checkout", "--", rel], cwd=root, timeout=30)
    return bool(proc) and not err and proc.returncode == 0


def file_hash(path: str) -> str:
    try:
        return hashlib.sha256(open(path, "rb").read()).hexdigest()
    except OSError:
        return ""
