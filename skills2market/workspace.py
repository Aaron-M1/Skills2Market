"""The folder the agents work in: DATA_DIR, holding a working copy of the kit and its helpers.

Claude Code runs there, not in the program's folder, so it only sees the user's own files and the
rules it needs. After an update, files the user hasn't changed are replaced and the rest are kept.
"""
from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

from skills2market.config import DATA_DIR, REPO_ROOT
from skills2market.store import read_json, write_json

SHIPPED = ("kit", "tools", "briefs", ".claude/agents")
SKIP = {"__pycache__", ".pytest_cache"}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(root: Path | None = None, source: Path = REPO_ROOT) -> Path:
    """Create or update the working folder. Returns it."""
    root = root or DATA_DIR
    record = root / "state" / "shipped.json"
    installed = read_json(record, {})            # {file: hash of the version put there last}
    now = dict(installed)
    for part in SHIPPED:
        for src in sorted((source / part).rglob("*")):
            if not src.is_file() or SKIP & set(src.parts):
                continue
            rel = src.relative_to(source).as_posix()
            new, target = _sha(src), root / rel
            if target.exists() and _sha(target) not in (installed.get(rel), new):
                continue                         # the user changed it
            if not target.exists() or _sha(target) != new:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, target)
            now[rel] = new
    if now != installed:
        write_json(record, now)
    return root
