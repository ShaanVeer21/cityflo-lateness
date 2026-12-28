"""CLI entry point (REQ-STK-5).

    python -m pipeline init-manifest [--data DIR] [--manifest FILE]
    python -m pipeline build         [--data DIR] [--manifest FILE] [--asof "YYYY-MM-DD HH:MM:SS+05:30"] [--clock received|recorded]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import duckdb
import pandas as pd

from . import config
from .raw import IntegrityError, load_raw, table_fingerprint, verify_manifest, write_manifest
from .model import build_model
from .verdict import route_table, trip_states
from .staging import check_conservation, check_keys, clock_suspects, id_collisions, stage_pings, stage_reference


def build(data: Path, manifest: Path, asof: pd.Timestamp | None = None, clock: str = config.DEFAULT_CLOCK) -> dict:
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
        verdicts = None
        if asof is not None:
            states = trip_states(con, asof, clock)
            verdicts = route_table(states)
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
    if verdicts is not None:
        stem = f"{asof.strftime('%Y-%m-%dT%H%M')}_{clock}"
        verdicts.drop(columns=["trips"]).to_csv(config.OUT_DIR / f"verdicts_{stem}.csv", index=False, lineterminator="\n")
        trips = pd.DataFrame([s for ts in verdicts.trips for s in ts]).drop(columns=["promise_mismatch"])
        trips.round(3).to_csv(config.OUT_DIR / f"trip_state_{stem}.csv", index=False, lineterminator="\n")
        report["verdicts"] = verdicts
    return report


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # route names contain "→"; Windows consoles default to cp1252
    ap = argparse.ArgumentParser(prog="pipeline")
    ap.add_argument("command", choices=["init-manifest", "build"])
    ap.add_argument("--data", type=Path, default=config.DEFAULT_DATA)
    ap.add_argument("--manifest", type=Path, default=config.DEFAULT_MANIFEST)
    ap.add_argument("--asof", help='e.g. "2026-06-17 07:45:00+05:30" (offset required)')
    ap.add_argument("--route", type=int, action="append",
                    help="show only this route (repeatable); ranks stay board-wide, CSVs keep every route")
    ap.add_argument("--clock", choices=["received", "recorded"], default=config.DEFAULT_CLOCK,
                    help="received = what the system knew (D6); recorded = hindsight counterfactual only")
    a = ap.parse_args(argv)
    try:
        if a.command == "init-manifest":
            print(json.dumps(write_manifest(a.data, a.manifest), indent=2))
        else:
            asof = None
            if a.asof:
                asof = pd.Timestamp(a.asof)
                if asof.tzinfo is None:
                    raise SystemExit("--asof needs an explicit offset, e.g. +05:30")
            r = build(a.data, a.manifest, asof, a.clock)
            dq = r["dq"]
            print(f"pings: {dq['ping_conservation']}  quarantine: {dq['quarantine_reason_counts']}")
            print(f"warnings: ID_COLLISION={len(dq['warnings']['ID_COLLISION'])} "
                  f"CLOCK_SUSPECT={sum(w['pings'] for w in dq['warnings']['CLOCK_SUSPECT'])} "
                  f"PROMISE_MISMATCH={len(r['model']['PROMISE_MISMATCH'])}")
            if "verdicts" in r:
                print(f"\nAs of {asof} (clock={a.clock})")
                shown = r["verdicts"]
                if a.route:
                    unknown = sorted(set(a.route) - set(shown.route))
                    if unknown:
                        raise SystemExit(f"no trips on {asof.date()} for route(s) {unknown}")
                    shown = shown[shown.route.isin(a.route)]
                for v in shown.itertuples():
                    print(f"{v.worry_rank}. Route {v.route} {v.route_name}: {v.verdict}  "
                          f"[{v.riders_past_eta} riders past ETA, {v.problem_min} min]\n   {v.note}")
    except IntegrityError as e:
        print(f"INTEGRITY FAILURE: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
