"""Load the project's .env into os.environ, so `python run.py` works from any
terminal (IntelliJ, plain zsh, cron) without `set -a && source .env` first.

- The file is always the project root's .env, whatever the working directory.
- Variables already set (non-empty) in the environment win (GitHub Actions secrets, a value
  exported by hand for one run).
- Format: KEY=VALUE per line; blank lines and `#` comments skipped; an optional
  `export ` prefix and matching quotes around the value are removed.
- Values are never printed.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def parse(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = LINE_RE.match(line)
        if not m:
            continue
        key, value = m.groups()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        out[key] = value
    return out


def load_env(path: Path | None = None, environ: dict | None = None) -> list[str]:
    """Set variables from .env that are not set yet. Returns the names set."""
    path = path or ENV_FILE
    environ = os.environ if environ is None else environ
    if not path.exists():
        return []
    added = []
    for key, value in parse(path.read_text(encoding="utf-8")).items():
        if not environ.get(key):  # unset or empty
            environ[key] = value
            added.append(key)
    return added
