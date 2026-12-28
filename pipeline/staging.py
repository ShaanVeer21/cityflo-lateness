"""Staging layer (D2).

Reference tables (routes, stops, trips, bookings) are cast strictly; any cast
failure is a hard stop, since nothing downstream is safe on a broken timetable.

Pings are validated row by row. A row failing any check goes to
quarantine_gps_pings verbatim (raw VARCHAR columns + _src_row) with every
reason code that applies; only fully valid rows reach stg_gps_pings.
"""
from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from . import config as C
from .geometry import haversine_m, project, route_geometry
from .raw import IntegrityError

def _ts(col: str) -> str:
    """Strict IST timestamp cast: NULL unless it matches the pattern AND parses."""
    return (f"CASE WHEN regexp_full_match({col}, '{C.TS_REGEX}') "
            f"THEN try_strptime({col}, '{C.TS_FORMAT}') END")


REF_SQL = {
    "stg_routes": """
        SELECT _src_row, try_cast(route_id AS INTEGER) route_id, route_name, origin_stop, dest_stop,
               try_cast(scheduled_runtime_min AS INTEGER) scheduled_runtime_min,
               try_cast(stops_count AS INTEGER) stops_count
        FROM raw_routes""",
    "stg_stops": """
        SELECT _src_row, stop_id, stop_name, try_cast(lat AS DOUBLE) lat, try_cast(lon AS DOUBLE) lon,
               try_cast(route_id AS INTEGER) route_id, try_cast(seq AS INTEGER) seq
        FROM raw_stops""",
    "stg_trips": f"""
        SELECT _src_row, trip_id, try_cast(route_id AS INTEGER) route_id, vehicle_id,
               try_cast(service_date AS DATE) service_date,
               {_ts('scheduled_start')} scheduled_start, {_ts('scheduled_end')} scheduled_end, direction
        FROM raw_trips""",
    "stg_bookings": f"""
        SELECT _src_row, booking_id, trip_id, rider_id, boarding_stop_id,
               {_ts('booked_at')} booked_at, {_ts('promised_eta')} promised_eta
        FROM raw_bookings""",
}


def stage_reference(con: duckdb.DuckDBPyConnection) -> None:
    for name, sql in REF_SQL.items():
        con.execute(f"CREATE TABLE {name} AS {sql} ORDER BY _src_row")
        cols = [r[0] for r in con.execute(f"DESCRIBE {name}").fetchall() if r[0] != "_src_row"]
        bad = con.execute(
            f"SELECT _src_row FROM {name} WHERE " + " OR ".join(f"{c} IS NULL" for c in cols) + " ORDER BY _src_row"
        ).fetchall()
        if bad:
            raise IntegrityError(f"{name}: rows failed strict typing (src rows {[b[0] for b in bad][:10]})")


def stage_pings(con: duckdb.DuckDBPyConnection) -> dict[str, int]:
    p = con.execute(f"""
        SELECT _src_row, ping_id, vehicle_id,
               try_cast(operator_id AS INTEGER) operator_id,
               try_cast(lat AS DOUBLE) lat, try_cast(lon AS DOUBLE) lon,
               try_cast(speed_kmph AS DOUBLE) speed_kmph,
               epoch({_ts('recorded_at')}) rec_s, epoch({_ts('received_at')}) rcv_s
        FROM raw_gps_pings ORDER BY _src_row""").df()

    reasons: list[list[str]] = [[] for _ in range(len(p))]

    def flag(mask, code):
        for i in np.flatnonzero(np.asarray(mask, bool)):
            reasons[i].append(code)

    # BAD_TS: both clocks must match the strict IST pattern and parse.
    flag(p.rec_s.isna() | p.rcv_s.isna(), "BAD_TS")
    # SPEED_RANGE: unparseable speed counts as out of range.
    flag(~p.speed_kmph.between(C.SPEED_MIN_KMPH, C.SPEED_MAX_KMPH), "SPEED_RANGE")
    # OFF_ROUTE: nearest distance to any route this vehicle is scheduled on.
    geo = route_geometry(con.execute("SELECT route_id, stop_id, seq, lat, lon FROM stg_stops").df())
    veh_routes = (con.execute("SELECT DISTINCT vehicle_id, route_id FROM stg_trips ORDER BY ALL").df()
                  .groupby("vehicle_id").route_id.apply(list).to_dict())
    off = np.full(len(p), np.inf)
    has_pos = p.lat.notna() & p.lon.notna()
    for veh, idx in p[has_pos].groupby("vehicle_id").groups.items():
        for rid in veh_routes.get(veh, []):
            _, d = project(geo[int(rid)], p.loc[idx, "lat"], p.loc[idx, "lon"])
            off[np.asarray(idx)] = np.minimum(off[np.asarray(idx)], d)
    p["off_route_m"] = off
    flag(~(off <= C.OFF_ROUTE_MAX_M), "OFF_ROUTE")
    # DUPLICATE (D3): same physical fix = natural key (vehicle_id, recorded_at, lat, lon), among rows
    # that passed the checks above. Keep earliest received_at, tie-break lowest _src_row.
    ok = np.array([not r for r in reasons])
    ranked = p[ok].sort_values(["vehicle_id", "rec_s", "lat", "lon", "rcv_s", "_src_row"])
    flag(p.index.isin(ranked.index[ranked.duplicated(["vehicle_id", "rec_s", "lat", "lon"], keep="first")]), "DUPLICATE")
    # JUMP: implied speed from the last retained ping of the same vehicle (device-clock order).
    # Only rows that passed the other checks take part; a flagged row never becomes the anchor.
    ok = np.array([not r for r in reasons])
    for _, g in p[ok].sort_values(["vehicle_id", "rec_s", "_src_row"]).groupby("vehicle_id", sort=True):
        anchor = None
        for i, row in g.iterrows():
            if anchor is not None:
                a = p.loc[anchor]
                dt = row.rec_s - a.rec_s
                dist = float(haversine_m(a.lat, a.lon, row.lat, row.lon))
                if (dt <= 0 and dist > 0) or (dt > 0 and dist / dt * 3.6 > C.JUMP_MAX_KMPH):
                    reasons[i].append("JUMP")
                    continue
            anchor = i

    p["reasons"] = reasons
    p["n_reasons"] = p.reasons.map(len)
    p["off_route_m"] = p.off_route_m.where(np.isfinite(p.off_route_m))
    con.register("_checks", p[["_src_row", "reasons", "off_route_m", "n_reasons"]])
    con.execute("""
        CREATE TABLE quarantine_gps_pings AS
        SELECT r.*, c.reasons, c.off_route_m
        FROM raw_gps_pings r JOIN _checks c USING (_src_row)
        WHERE c.n_reasons > 0 ORDER BY r._src_row""")
    con.execute(f"""
        CREATE TABLE stg_gps_pings AS
        SELECT r._src_row, r.ping_id, r.vehicle_id, CAST(r.operator_id AS INTEGER) operator_id,
               CAST(r.lat AS DOUBLE) lat, CAST(r.lon AS DOUBLE) lon, CAST(r.speed_kmph AS DOUBLE) speed_kmph,
               {_ts('r.recorded_at')} recorded_at, {_ts('r.received_at')} received_at, c.off_route_m,
               epoch({_ts('r.received_at')}) - epoch({_ts('r.recorded_at')}) AS clock_lag_s,
               NOT (clock_lag_s BETWEEN {C.CLOCK_SUSPECT_MIN_S} AND {C.CLOCK_SUSPECT_MAX_S}) AS clock_suspect
        FROM raw_gps_pings r JOIN _checks c USING (_src_row)
        WHERE c.n_reasons = 0 ORDER BY r._src_row""")
    con.unregister("_checks")
    return {code: int(sum(code in r for r in reasons)) for code in C.REASON_CODES}


def check_conservation(con: duckdb.DuckDBPyConnection) -> dict:
    """Integrity: every raw ping lands in exactly one of stg / quarantine, and quarantine is verbatim raw."""
    raw, stg, q = (con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                   for t in ["raw_gps_pings", "stg_gps_pings", "quarantine_gps_pings"])
    overlap = con.execute("SELECT count(*) FROM stg_gps_pings s JOIN quarantine_gps_pings q USING (_src_row)").fetchone()[0]
    altered = con.execute("""
        SELECT count(*) FROM quarantine_gps_pings q JOIN raw_gps_pings r USING (_src_row)
        WHERE (q.ping_id, q.vehicle_id, q.operator_id, q.lat, q.lon, q.speed_kmph, q.recorded_at, q.received_at)
           IS DISTINCT FROM (r.ping_id, r.vehicle_id, r.operator_id, r.lat, r.lon, r.speed_kmph, r.recorded_at, r.received_at)
    """).fetchone()[0]
    if raw != stg + q or overlap or altered:
        raise IntegrityError(f"ping conservation failed: raw={raw} stg={stg} quarantine={q} overlap={overlap} altered={altered}")
    return {"raw": raw, "staged": stg, "quarantined": q}


def id_collisions(con: duckdb.DuckDBPyConnection) -> list[dict]:
    """Warning (D3): ping_id values carried by more than one raw row. Not an error; _src_row is the key."""
    rows = con.execute("""
        SELECT r.ping_id, r._src_row, r.vehicle_id, r.recorded_at,
               CASE WHEN q._src_row IS NULL THEN 'staged' ELSE 'quarantined:' || array_to_string(q.reasons, '+') END
        FROM raw_gps_pings r LEFT JOIN quarantine_gps_pings q USING (_src_row)
        WHERE r.ping_id IN (SELECT ping_id FROM raw_gps_pings GROUP BY ping_id HAVING count(*) > 1)
        ORDER BY r.ping_id, r._src_row""").fetchall()
    return [dict(zip(["ping_id", "src_row", "vehicle_id", "recorded_at", "status"], r)) for r in rows]


def check_keys(con: duckdb.DuckDBPyConnection) -> None:
    """Integrity (D3): _src_row is unique in staging, and no natural-key duplicates survive."""
    dup_src = con.execute("SELECT count(*) - count(DISTINCT _src_row) FROM stg_gps_pings").fetchone()[0]
    dup_nat = con.execute("""SELECT count(*) FROM (SELECT 1 FROM stg_gps_pings
        GROUP BY vehicle_id, recorded_at, lat, lon HAVING count(*) > 1)""").fetchone()[0]
    if dup_src or dup_nat:
        raise IntegrityError(f"key integrity failed: duplicate _src_row={dup_src}, natural-key groups={dup_nat}")


def clock_suspects(con: duckdb.DuckDBPyConnection) -> list[dict]:
    """Warning (D7): runs of clock-suspect pings per vehicle and day (flagged, never dropped)."""
    rows = con.execute("""
        SELECT vehicle_id, CAST(CAST(recorded_at AS DATE) AS VARCHAR) d, count(*) n, min(_src_row), max(_src_row),
               min(clock_lag_s), max(clock_lag_s)
        FROM stg_gps_pings WHERE clock_suspect GROUP BY ALL ORDER BY ALL""").fetchall()
    return [dict(zip(["vehicle_id", "date", "pings", "first_src_row", "last_src_row", "min_lag_s", "max_lag_s"], r)) for r in rows]
