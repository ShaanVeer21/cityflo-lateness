"""As-of state, trip verdicts, route roll-up and worry-order (D4-D6, D10-D17).

Everything here is a pure function of the model tables, the as-of time and
the clock mode; nothing reads the wall clock.
"""
from __future__ import annotations

import math

import duckdb
import pandas as pd

from . import config as C


def trip_states(con: duckdb.DuckDBPyConnection, asof: pd.Timestamp, clock: str) -> pd.DataFrame:
    T = asof.timestamp()
    vis_col = {"received": "received_at", "recorded": "recorded_at"}[clock]  # D6 (recorded = counterfactual only)
    trips = con.execute("""
        SELECT t.trip_id, t.route_id, r.route_name, t.vehicle_id, epoch(t.scheduled_start) start_s,
               epoch(t.scheduled_end) end_s, strftime(t.scheduled_start, '%H:%M') sched_start
        FROM stg_trips t JOIN stg_routes r USING (route_id)
        WHERE t.service_date = CAST(? AS DATE) ORDER BY t.trip_id""", [asof.date()]).df()
    pings = con.execute(f"""
        SELECT m.trip_id, p._src_row, p.operator_id, epoch(p.recorded_at) rec_s, p.clock_suspect,
               x.frac, x.delay_s
        FROM stg_gps_pings p JOIN model_ping_trip m USING (_src_row) JOIN model_ping_position x USING (_src_row)
        WHERE epoch(p.{vis_col}) <= ? ORDER BY m.trip_id, rec_s, p._src_row""", [T]).df()
    # Quarantined pings that were already received by as-of, per vehicle and day (D16 rule 4).
    quar = con.execute("""
        SELECT vehicle_id, substr(received_at, 1, 10) d, count(*) n FROM quarantine_gps_pings
        WHERE try_strptime(received_at, '%Y-%m-%d %H:%M:%S%z') IS NULL
           OR epoch(try_strptime(received_at, '%Y-%m-%d %H:%M:%S%z')) <= ?
        GROUP BY ALL""", [T]).df()
    qmap = {(r.vehicle_id, r.d): r.n for r in quar.itertuples()}
    ops = dict(con.execute("SELECT DISTINCT vehicle_id, operator_id FROM stg_gps_pings").fetchall())
    books = con.execute("""
        SELECT trip_id, rider_id, booking_id, boarding_stop_id, stop_dist_m / route_len_m stop_frac,
               epoch(effective_eta) eff_s, promise_mismatch,
               strftime(promised_eta, '%H:%M') promised, strftime(timetable_eta, '%H:%M') timetable
        FROM model_booking ORDER BY trip_id, booking_id""").df()

    rows = []
    for t in trips.itertuples():
        g = pings[pings.trip_id == t.trip_id]
        s = dict(trip_id=t.trip_id, route_id=t.route_id, route_name=t.route_name, vehicle_id=t.vehicle_id,
                 operator_id=ops.get(t.vehicle_id), sched_start=t.sched_start, n_visible=len(g),
                 started=T >= t.start_s)
        n_q = qmap.get((t.vehicle_id, str(asof.date())), 0)
        s["quarantine_share"] = n_q / (n_q + len(g)) if (n_q + len(g)) else 0.0
        if len(g):
            last = g.iloc[-1]
            s.update(last_ping_age_min=(T - last.rec_s) / 60, frac_now=float(last.frac),
                     max_frac=float(g.frac.max()), delay_now_min=float(last.delay_s) / 60,
                     clock_suspect_visible=int(g.clock_suspect.sum()))
            win = g[g.rec_s >= last.rec_s - C.STABLE_WINDOW_MIN * 60]
            mid = win[(win.frac > C.NOT_DEPARTED_FRAC) & (win.frac < C.ARRIVED_FRAC)]
            covers = len(mid) and (mid.rec_s.max() - mid.rec_s.min()) >= (C.STABLE_WINDOW_MIN * 60 - 30)
            s["late_stable"] = bool(covers and (mid.delay_s >= C.PUSH_MIN_LATE_MIN * 60).all())
            s["early_stable"] = bool(covers and (mid.delay_s <= -C.EARLY_MIN * 60).all())
            s["push_n"] = math.floor(mid.delay_s.min() / 60) if s["late_stable"] else None
        else:
            s.update(last_ping_age_min=None, frac_now=0.0, max_frac=0.0, delay_now_min=None,
                     clock_suspect_visible=0, late_stable=False, early_stable=False, push_n=None)
        s["arrived"] = s["max_frac"] >= C.ARRIVED_FRAC
        s["mins_since_start"] = (T - t.start_s) / 60
        # Riders (D17): distinct riders per trip still waiting (stop ahead of the bus) and past effective ETA.
        b = books[books.trip_id == t.trip_id]
        waiting = b[b.stop_frac > s["frac_now"]] if s["started"] and not s["arrived"] else b.iloc[0:0]
        s["riders"] = b.rider_id.nunique()
        s["riders_waiting"] = waiting.rider_id.nunique()
        s["riders_past_eta"] = waiting[waiting.eff_s <= T].rider_id.nunique()
        mm = b[b.promise_mismatch]
        s["promise_mismatch"] = [(r.rider_id, r.boarding_stop_id, r.promised, r.timetable) for r in mm.itertuples()]
        rows.append(s)
    return pd.DataFrame(rows)


def trip_verdict(s: dict) -> tuple[str, str, float]:
    """D16 precedence; returns (verdict, reason, problem_minutes)."""
    if not s["started"]:
        return "HOLD", f"not due until {s['sched_start']}", 0.0
    if s["n_visible"] == 0:
        return "CALL_DRIVER", f"no telemetry since scheduled start {s['sched_start']}", s["mins_since_start"]
    if not s["arrived"] and s["last_ping_age_min"] >= C.DARK_MIN:
        return ("CALL_DRIVER", f"dark {s['last_ping_age_min']:.0f} min (last ping at {s['frac_now']:.0%} of route, "
                f"{s['delay_now_min']:+.1f} min vs timetable then)", s["last_ping_age_min"])
    if s["mins_since_start"] > C.NOT_DEPARTED_GRACE_MIN and s["max_frac"] < C.NOT_DEPARTED_FRAC:
        return ("CALL_DRIVER", f"not departed: at origin {s['mins_since_start']:.0f} min after {s['sched_start']}, pings live",
                s["mins_since_start"])
    if s["n_visible"] < C.MIN_VALID_PINGS or s["quarantine_share"] >= C.MAX_QUARANTINE_SHARE:
        return "NO_VERDICT", f"too little trustworthy telemetry ({s['n_visible']} pings, {s['quarantine_share']:.0%} quarantined)", 0.0
    if s["early_stable"]:
        return "CALL_DRIVER", f"running {-s['delay_now_min']:.0f} min early: hold at next stop", -s["delay_now_min"]
    if s["late_stable"] and s["last_ping_age_min"] < C.FRESH_MAX_MIN:
        return "PUSH_LATE", f"{s['delay_now_min']:+.1f} min vs timetable, stable", float(s["push_n"])
    if s["arrived"]:
        return "HOLD", "trip completed", 0.0
    d = s["delay_now_min"]
    return "HOLD", f"{d:+.1f} min vs timetable" if d is not None else "running", 0.0


def route_table(states: pd.DataFrame) -> pd.DataFrame:
    out = []
    for rid, g in states.groupby("route_id", sort=True):
        trips = []
        for s in g.to_dict("records"):
            v, why, mins = trip_verdict(s)
            s.update(verdict=v, reason=why, problem_min=mins)
            trips.append(s)
        worst = max(trips, key=lambda s: (C.SEVERITY[s["verdict"]], s["problem_min"]))  # D15
        if worst["verdict"] == "PUSH_LATE":  # several late trips: never overstate -> smallest n
            n = min(s["push_n"] for s in trips if s["verdict"] == "PUSH_LATE")
            label = f"PUSH_LATE {int(n)} min"
        else:
            label = worst["verdict"]
        notes = []
        for s in trips:
            tag = f" [{C.OPERATOR_TAGS[s['operator_id']]}]" if s["operator_id"] in C.OPERATOR_TAGS else ""  # D4
            notes.append(f"{s['trip_id']} {s['vehicle_id']}{tag}: {s['verdict']} - {s['reason']}; "
                         f"{s['riders_waiting']} waiting, {s['riders_past_eta']} past ETA")
            if s["promise_mismatch"]:
                fix = ", ".join(f"{r} @{st} told {p} -> {tt}" for r, st, p, tt in s["promise_mismatch"])
                notes.append(f"PROMISE_MISMATCH on {s['trip_id']} ({len(s['promise_mismatch'])} riders shown wrong ETA; "
                             f"resend timetable ETA, not a late push): {fix}")
            if s["clock_suspect_visible"]:
                notes.append(f"{s['trip_id']}: {s['clock_suspect_visible']} clock-suspect pings visible")
        out.append(dict(route=int(rid), route_name=g.route_name.iloc[0], verdict=label,
                        note=" | ".join(notes), riders_past_eta=int(sum(s["riders_past_eta"] for s in trips)),
                        problem_min=round(max(s["problem_min"] for s in trips), 1),
                        severity=C.SEVERITY[worst["verdict"]], trips=trips))
    df = pd.DataFrame(out)
    # D17: riders past ETA still waiting, then problem duration, then severity (all descending); route id for ties.
    df = df.sort_values(["riders_past_eta", "problem_min", "severity", "route"],
                        ascending=[False, False, False, True]).reset_index(drop=True)
    df.insert(0, "worry_rank", range(1, len(df) + 1))
    return df
