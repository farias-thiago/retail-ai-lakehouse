"""Manifest of every landing file and its row count; RAW loads are reconciled against it."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import duckdb


@dataclass(frozen=True)
class ManifestEntry:
    path: str
    table: str
    kind: str  # seed | batch
    batch_date: str | None
    rows: int


def scan(landing_dir: Path) -> list[ManifestEntry]:
    con = duckdb.connect()
    entries = []
    for f in sorted(landing_dir.glob("*/**/*.parquet")):
        rel = f.relative_to(landing_dir)
        kind = {"seed": "seed", "batches": "batch"}[rel.parts[0]]
        batch_date = rel.parts[1] if kind == "batch" else None
        rows = con.execute(f"select count(*) from '{f}'").fetchone()[0]
        entries.append(ManifestEntry(str(rel), f.stem, kind, batch_date, rows))
    return entries


def write_manifest(landing_dir: Path) -> list[ManifestEntry]:
    entries = scan(landing_dir)
    (landing_dir / "manifest.json").write_text(json.dumps([asdict(e) for e in entries], indent=1))
    return entries
