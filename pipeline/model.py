"""Model layer: ping -> trip (D8).

Built once per data set, independent of the as-of time. As-of filtering
(D6) happens in verdict.py so the same model serves any as-of.
"""
from __future__ import annotations

import duckdb

from . import config as C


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


def build_model(con: duckdb.DuckDBPyConnection) -> dict:
    return {"trip_assignment": assign_trips(con)}
