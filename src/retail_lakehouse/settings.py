"""Environment-specific settings (account and tenant identifiers), kept out of Git.

Values come from the environment, or from a `.env` file at the repository root (git-ignored; see `.env.example`).
"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path = ROOT / ".env") -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


def require(name: str) -> str:
    _load_dotenv()
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} is not set: add it to the environment or to .env (see .env.example)")
    return value
