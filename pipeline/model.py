"""Model layer: ping -> trip (D8); position, timetable delay and promise audit (D9-bis).

Built once per data set, independent of the as-of time. As-of filtering
(D6) happens in verdict.py so the same model serves any as-of.
"""
from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from . import config as C
from .geometry import project, route_geometry
from .raw import IntegrityError


def assign_trips(con: duckdb.DuckDBPyConnection) -> dict:
    """D8: vehicle + [start - 30 min, end + 60 min] on recorded_at; overlap -> nearest scheduled_start."""
    con.execute(f"""
        CREATE TABLE model_ping_trip AS
        SELECT p._src_row, t.trip_id
        FROM stg_gps_pings p JOIN stg_trips t
          ON p.vehicle_id = t.vehicle_id
         AND p.recorded_at BETWEEN t.scheduled_start - INTERVAL {C.TRIP_WINDOW_BEFORE_MIN} MINUTE
                               AND t.scheduled_end + INTERVAL {C.TRIP_WINDOW_AFTER_MIN} MINUTE
        QUALIFY row_number() OVER (PARTITION BY p._src_row
                 ORDER BY abs(epoch(p.recorded_at) - epoch(t.scheduled_start)), t.trip_id) = 1
        ORDER BY p._src_row""")
    stats = con.execute("""
        SELECT (SELECT count(*) FROM stg_gps_pings),
               (SELECT count(*) FROM model_ping_trip),
               (SELECT count(*) FROM stg_gps_pings p JOIN stg_trips t ON p.vehicle_id = t.vehicle_id
                  AND p.recorded_at BETWEEN t.scheduled_start - INTERVAL {b} MINUTE AND t.scheduled_end + INTERVAL {a} MINUTE)
    """.format(b=C.TRIP_WINDOW_BEFORE_MIN, a=C.TRIP_WINDOW_AFTER_MIN)).fetchone()
    unassigned = [r[0] for r in con.execute(
        "SELECT _src_row FROM stg_gps_pings WHERE _src_row NOT IN (SELECT _src_row FROM model_ping_trip) ORDER BY 1").fetchall()]
    return {"staged": stats[0], "assigned": stats[1], "in_overlapping_windows": stats[2] - stats[1],
            "unassigned_src_rows": unassigned}


def _route_len(geo: dict) -> pd.DataFrame:
    return pd.DataFrame([(k, v["length"]) for k, v in sorted(geo.items())], columns=["route_id", "route_len_m"])


def audit_bookings(con: duckdb.DuckDBPyConnection, geo: dict) -> list[dict]:
    """D9-bis: timetable ETA at each booking's stop; PROMISE_MISMATCH when the app promise strays > 60 s.

    The original promised_eta is preserved; effective_eta (used for rider counts, D17) is the
    timetable ETA when the promise mismatches, else the promise itself.
    """
    stop_dist = pd.DataFrame([(s, d) for g in geo.values() for s, d in g["stop_dist"].items()],
                             columns=["stop_id", "stop_dist_m"])
    con.register("_sd", stop_dist)
    con.register("_rl", _route_len(geo))
    con.execute(f"""
        CREATE TABLE model_booking AS
        WITH b AS (
          SELECT b._src_row, b.booking_id, b.trip_id, b.rider_id, b.boarding_stop_id, b.booked_at, b.promised_eta,
                 t.route_id, sd.stop_dist_m, rl.route_len_m,
                 t.scheduled_start + to_microseconds(CAST(round(sd.stop_dist_m / rl.route_len_m
                     * (epoch(t.scheduled_end) - epoch(t.scheduled_start)) * 1e6) AS BIGINT)) AS timetable_eta
          FROM stg_bookings b JOIN stg_trips t USING (trip_id)
          JOIN _sd sd ON sd.stop_id = b.boarding_stop_id JOIN _rl rl ON rl.route_id = t.route_id)
        SELECT *, epoch(promised_eta) - epoch(timetable_eta) AS promise_minus_timetable_s,
               abs(promise_minus_timetable_s) > {C.PROMISE_MISMATCH_S} AS promise_mismatch,
               CASE WHEN promise_mismatch THEN timetable_eta ELSE promised_eta END AS effective_eta
        FROM b ORDER BY _src_row""")
    con.unregister("_sd")
    con.unregister("_rl")
    missing = con.execute("SELECT count(*) FROM stg_bookings WHERE _src_row NOT IN (SELECT _src_row FROM model_booking)").fetchone()[0]
    if missing:
        raise IntegrityError(f"{missing} bookings could not be placed on their route")
    rows = con.execute("""
        SELECT booking_id, trip_id, rider_id, boarding_stop_id, strftime(promised_eta, '%H:%M:%S'),
               strftime(timetable_eta, '%H:%M:%S'), round(promise_minus_timetable_s)
        FROM model_booking WHERE promise_mismatch ORDER BY _src_row""").fetchall()
    return [dict(zip(["booking_id", "trip_id", "rider_id", "stop_id", "promised", "timetable", "diff_s"], r)) for r in rows]


def position_and_delay(con: duckdb.DuckDBPyConnection, geo: dict) -> None:
    """D9-bis: distance along route per assigned ping; delay = recorded_at - timetable time at that distance."""
    p = con.execute("""
        SELECT p._src_row, m.trip_id, t.route_id, p.lat, p.lon, epoch(p.recorded_at) rec_s,
               epoch(t.scheduled_start) start_s, epoch(t.scheduled_end) end_s
        FROM stg_gps_pings p JOIN model_ping_trip m USING (_src_row) JOIN stg_trips t USING (trip_id)
        ORDER BY p._src_row""").df()
    p["along_m"] = np.nan
    for rid, idx in p.groupby("route_id").groups.items():
        p.loc[idx, "along_m"], _ = project(geo[int(rid)], p.loc[idx, "lat"], p.loc[idx, "lon"])
    p["route_len_m"] = p.route_id.map({k: v["length"] for k, v in geo.items()})
    p["frac"] = p.along_m / p.route_len_m
    p["timetable_s"] = p.start_s + p.frac * (p.end_s - p.start_s)
    p["delay_s"] = p.rec_s - p.timetable_s
    con.register("_pos", p[["_src_row", "trip_id", "along_m", "frac", "timetable_s", "delay_s"]])
    con.execute("CREATE TABLE model_ping_position AS SELECT * FROM _pos ORDER BY _src_row")
    con.unregister("_pos")


def build_model(con: duckdb.DuckDBPyConnection) -> dict:
    geo = route_geometry(con.execute("SELECT route_id, stop_id, seq, lat, lon FROM stg_stops").df())
    assignment = assign_trips(con)
    mismatches = audit_bookings(con, geo)
    position_and_delay(con, geo)
    return {"trip_assignment": assignment, "PROMISE_MISMATCH": mismatches}
