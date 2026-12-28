"""Raw layer: manifest integrity (REQ-ENG-2) and verbatim load (REQ-STK-3)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import duckdb
import pandas as pd

from .config import RAW_FILES


class IntegrityError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_manifest(data: Path) -> dict[str, str]:
    return {f"{name}.csv": sha256(data / f"{name}.csv") for name in sorted(RAW_FILES)}


def write_manifest(data: Path, manifest: Path) -> dict[str, str]:
    m = compute_manifest(data)
    manifest.write_text(json.dumps(m, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return m


def verify_manifest(data: Path, manifest: Path) -> dict[str, str]:
    """Fail hard on a missing, extra or altered raw file."""
    if not manifest.exists():
        raise IntegrityError(f"no manifest at {manifest}; run `python -m pipeline init-manifest` once for this data")
    pinned = json.loads(manifest.read_text(encoding="utf-8"))
    present = {p.name for p in data.glob("*.csv")}
    problems = []
    for fname, digest in pinned.items():
        if fname not in present:
            problems.append(f"missing {fname}")
        elif sha256(data / fname) != digest:
            problems.append(f"hash mismatch {fname}")
    problems += [f"unexpected {f}" for f in sorted(present - set(pinned))]
    if problems:
        raise IntegrityError("raw data integrity check failed: " + "; ".join(problems))
    return pinned


def load_raw(con: duckdb.DuckDBPyConnection, data: Path) -> dict[str, int]:
    """Create raw_<name> tables: every column VARCHAR, verbatim, plus _src_row."""
    counts = {}
    for name, header in RAW_FILES.items():
        df = pd.read_csv(data / f"{name}.csv", dtype=str, keep_default_na=False, na_filter=False)
        if list(df.columns) != header:
            raise IntegrityError(f"{name}.csv header {list(df.columns)} != expected {header}")
        df.insert(0, "_src_row", range(1, len(df) + 1))
        con.register("_df", df)
        con.execute(f"CREATE TABLE raw_{name} AS SELECT * FROM _df ORDER BY _src_row")
        con.unregister("_df")
        counts[f"raw_{name}"] = len(df)
    return counts


def table_fingerprint(con: duckdb.DuckDBPyConnection, table: str) -> str:
    """Order-stable content hash of a table, for idempotency checks."""
    return con.execute(
        f"SELECT md5(coalesce(string_agg(CAST(t AS VARCHAR), chr(10) ORDER BY CAST(t AS VARCHAR)), '')) FROM {table} t"
    ).fetchone()[0]
