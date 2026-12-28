"""CLI entry point (REQ-STK-5).

    python -m pipeline init-manifest [--data DIR] [--manifest FILE]
    python -m pipeline build         [--data DIR] [--manifest FILE]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import duckdb

from . import config
from .raw import IntegrityError, load_raw, table_fingerprint, verify_manifest, write_manifest
from .model import build_model
from .staging import check_conservation, check_keys, clock_suspects, id_collisions, stage_pings, stage_reference


def build(data: Path, manifest: Path) -> dict:
    pinned = verify_manifest(data, manifest)
    config.OUT_DIR.mkdir(exist_ok=True)
    if config.DB_PATH.exists():
        config.DB_PATH.unlink()  # rebuild from scratch every run (REQ-STK-4)
    con = duckdb.connect(str(config.DB_PATH))
    try:
        con.execute("SET TimeZone = 'Asia/Kolkata'")  # deterministic rendering of TIMESTAMPTZ
        load_raw(con, data)
        stage_reference(con)
        reason_counts = stage_pings(con)
        conservation = check_conservation(con)
        check_keys(con)
        collisions = id_collisions(con)
        suspects = clock_suspects(con)
        model_report = build_model(con)
        quarantined = [dict(zip(["src_row", "ping_id", "vehicle_id", "reasons", "off_route_m"], r)) for r in con.execute(
            "SELECT _src_row, ping_id, vehicle_id, reasons, round(off_route_m, 1) FROM quarantine_gps_pings ORDER BY _src_row").fetchall()]
        tables = [r[0] for r in con.execute("SELECT table_name FROM duckdb_tables() ORDER BY table_name").fetchall()]
        report = {
            "raw_manifest": pinned,
            "dq": {"ping_conservation": conservation, "quarantine_reason_counts": reason_counts,
                   "quarantined_pings": quarantined, "warnings": {"ID_COLLISION": collisions, "CLOCK_SUSPECT": suspects}},
            "model": model_report,
            "tables": {t: {"rows": con.execute(f"SELECT count(*) FROM {t}").fetchone()[0],
                           "fingerprint": table_fingerprint(con, t)} for t in tables},
        }
    finally:
        con.close()
    verify_manifest(data, manifest)  # raw untouched after the run (REQ-ENG-1)
    (config.OUT_DIR / "build_report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline")
    ap.add_argument("command", choices=["init-manifest", "build"])
    ap.add_argument("--data", type=Path, default=config.DEFAULT_DATA)
    ap.add_argument("--manifest", type=Path, default=config.DEFAULT_MANIFEST)
    a = ap.parse_args(argv)
    try:
        if a.command == "init-manifest":
            print(json.dumps(write_manifest(a.data, a.manifest), indent=2))
        else:
            r = build(a.data, a.manifest)
            print(json.dumps(r["dq"], indent=2, default=str))
            for t, v in r["tables"].items():
                print(f"{t:20s} {v['rows']:>6} rows  {v['fingerprint']}")
    except IntegrityError as e:
        print(f"INTEGRITY FAILURE: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
