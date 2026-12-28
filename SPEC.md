# SPEC: Cityflo 07:45 lateness slice

Each requirement traces to a decision in `DECISIONS.md` (Dn). Code must satisfy every requirement listed here; anything not specified here is out of scope until a decision adds it.

## §0 Engineering rules (D0)

| id | requirement |
|---|---|
| REQ-ENG-1 | Raw input files are **never modified** by the pipeline. The data is the source of truth. |
| REQ-ENG-2 | Every raw file's SHA-256 is pinned in a manifest. A run **fails hard** if any file is missing, extra, or has a different hash. |
| REQ-ENG-3 | Bad or suspect rows are **flagged and quarantined with a reason code, never repaired**. Every exclusion is traceable to its source row. |
| REQ-ENG-4 | **Idempotent:** outputs are a pure function of (raw files, as-of, config). No wall-clock reads, deterministic ordering, and every run rebuilds from scratch. Two runs on the same inputs produce byte-identical reports. |
| REQ-ENG-5 | **Data-quality** checks (schema, types, ranges, uniqueness) and **integrity** checks (foreign keys, cross-table consistency) run on every build and are written to a report. A hard failure stops the run. |
| REQ-ENG-6 | Every threshold lives in one config object, never inline. |
| REQ-ENG-7 | One change per decision. Each decision is recorded in `DECISIONS.md` and `decisions.jsonl` before or with its code. |

## §1 Stack and data model (D1)

| id | requirement |
|---|---|
| REQ-STK-1 | DuckDB is the compute and storage layer. Python is used only for orchestration and geometry. |
| REQ-STK-2 | Layers are named DuckDB tables: `raw_*` → `stg_*` / `quarantine` → `model_*` → `out_*`. |
| REQ-STK-3 | `raw_*` = the CSV loaded **as-is, every column VARCHAR**, plus `_src_row` (1-based data row in the file). No parsing, no filtering. |
| REQ-STK-4 | The database file `out/cityflo.duckdb` is deleted and rebuilt on every run, and can be opened afterwards for ad-hoc SQL. |
| REQ-STK-5 | Single entry point: `python -m pipeline build --data <dir>`. It works on any data folder of the same shape (e.g. the live-round 4th morning). |

## §2 Ping validation and quarantine (D2)

| id | requirement |
|---|---|
| REQ-DQ-1 | A ping row that fails **any** check is quarantined **whole**; partially valid rows are not kept. |
| REQ-DQ-2 | `BAD_TS`: `recorded_at` or `received_at` does not match `YYYY-MM-DD HH:MM:SS+05:30` **and** parse as a real time. |
| REQ-DQ-3 | `SPEED_RANGE`: `speed_kmph` is not a number in [0, 100]. |
| REQ-DQ-4 | `OFF_ROUTE`: position is more than 500 m from every stop polyline of the routes the vehicle is scheduled on, or lat/lon is not numeric. |
| REQ-DQ-5 | `JUMP`: implied speed from the vehicle's last *retained* ping (device-clock order) is above 100 km/h, or the time step is zero with a position change. Only rows passing REQ-DQ-2..4 are considered, and a flagged row never becomes the anchor. |
| REQ-DQ-6 | A row carries **every** reason code that applies (array). |
| REQ-DQ-7 | `quarantine_gps_pings` holds the raw row **verbatim** (VARCHAR columns + `_src_row`) plus `reasons` and `off_route_m`. Nothing is edited or deleted. |
| REQ-DQ-8 | Conservation: raw = staged + quarantined, with no row in both and no quarantined value differing from raw. Otherwise the build fails. |
| REQ-DQ-9 | Reference tables (routes, stops, trips, bookings) are strictly typed. Any cast failure fails the build (a timetable can't be partially trusted). |

## §3 Identity and duplicates (D3)

| id | requirement |
|---|---|
| REQ-ID-1 | `_src_row` is the unique internal key for pings in every layer. **Downstream joins never use `ping_id`.** |
| REQ-ID-2 | `DUPLICATE`: among pings passing REQ-DQ-2..4, rows sharing the natural key `(vehicle_id, recorded_at, lat, lon)` are one physical fix. Keep the earliest `received_at`, tie-breaking on the lowest `_src_row`; quarantine the others verbatim with `DUPLICATE`. Dedup runs before the JUMP check. |
| REQ-ID-3 | `ID_COLLISION` (warning, not quarantine): every raw row whose `ping_id` appears more than once is listed in the DQ report with its staged/quarantined status. Legitimate rows sharing an ID are both kept. |
| REQ-ID-4 | Integrity: staging has unique `_src_row` and no natural-key duplicates. Otherwise the build fails. |

## §4 Clocks (D6, D7)

| id | requirement |
|---|---|
| REQ-CLK-1 | (D6) A ping is **visible at as-of T** only if `received_at ≤ T`. `--clock recorded` exists only as a labelled counterfactual (`recorded_at ≤ T`) for showing the future-leak. |
| REQ-CLK-2 | (D7) Event time (where the bus was, and when) is `recorded_at`. |
| REQ-CLK-3 | (D7) `clock_lag_s = received_at − recorded_at`. `clock_suspect` = lag outside [−30 s, +120 s]. Suspect pings are **flagged, never dropped or modified**, and reported as `CLOCK_SUSPECT` runs per vehicle and day. |

## §5 Ping → trip (D8)

| id | requirement |
|---|---|
| REQ-TRIP-1 | A staged ping belongs to a trip of the same `vehicle_id` when `recorded_at` ∈ [scheduled_start − 30 min, scheduled_end + 60 min]. |
| REQ-TRIP-2 | If several windows match, the trip with the nearest `scheduled_start` wins (tie → lowest `trip_id`). Each ping maps to at most one trip. |
| REQ-TRIP-3 | Unassigned pings are kept in staging and listed in the report. Counts of assigned, unassigned and overlap-resolved pings are reported. |

## §6 Lateness baseline and promise audit (D9 → D9-bis)

| id | requirement |
|---|---|
| REQ-LATE-1 | Each assigned ping gets `along_m` (projection on the route's stop polyline), `frac = along_m / route length`, and `timetable_s = scheduled_start + frac × (scheduled_end − scheduled_start)`. |
| REQ-LATE-2 | **Delay = `recorded_at − timetable_s`** (minutes behind the timetable at the bus's current position). The timetable is the source of truth for verdicts. |
| REQ-LATE-3 | Every booking gets `timetable_eta` at its boarding stop. `PROMISE_MISMATCH` = \|promised_eta − timetable_eta\| > 60 s. Mismatched bookings are **kept unchanged** (not quarantined) and listed in the report. |
| REQ-LATE-4 | `effective_eta` = `timetable_eta` when the promise mismatches, otherwise `promised_eta`. The original `promised_eta` is preserved in `model_booking` for audit. |
| REQ-LATE-5 | A mismatched promise never drives a lateness push. Affected riders and their correct timetable ETA appear in the route note so ops can resend it. |

## §7 Verdicts (D4, D5, D10–D17)

| id | requirement |
|---|---|
| REQ-V-1 | (D4) No operator is filtered. Vehicles of operators in `OPERATOR_TAGS` (operator 7) are tagged in the note. |
| REQ-V-2 | (D5) Lateness figures are never overridden. No route-specific "on-time" convention is applied. |
| REQ-V-3 | Trip state at as-of T uses only visible pings (REQ-CLK-1): last ping age, current `frac`, max `frac`, current delay, and stability over the last 3 min of pings. |
| REQ-V-4 | (D16) Per trip, first match wins: (0) not started → HOLD; (1) no visible ping after start → CALL_DRIVER; (2) not arrived and last ping ≥ 3 min old (D11) → CALL_DRIVER; (3) > start + 10 min and max frac < 2 % (D12) → CALL_DRIVER; (4) < 3 visible pings or ≥ 30 % quarantined → NO_VERDICT; (5) every ping of the last 3 min ≥ 5 min early (D13) → CALL_DRIVER; (6) every ping of the last 3 min ≥ 5 min late and last ping < 3 min old (D10) → PUSH_LATE n, n = floor(min delay in window); (7) otherwise HOLD. |
| REQ-V-5 | (D15) Route verdict = most severe trip verdict (CALL_DRIVER > NO_VERDICT > PUSH_LATE > HOLD). Several late trips → smallest n. The note lists every trip plus PROMISE_MISMATCH riders (with correct ETA) and visible clock-suspect pings. |
| REQ-V-6 | (D17) Riders are counted as distinct `rider_id` per trip. *Waiting* = boarding stop ahead of the bus's last known position on a started, unfinished trip. *Past ETA* = waiting and `effective_eta ≤ T` (REQ-LATE-4). |
| REQ-V-7 | (D17) Worry-order: riders past ETA (sum over the route's trips) ↓, then problem duration ↓, then severity ↓, then route id ↑. |
| REQ-V-8 | Outputs `out/verdicts_<asof>_<clock>.csv` and `out/trip_state_<asof>_<clock>.csv` are deterministic. A re-run gives byte-identical files. |

## §8 CLI scope (audit fix 4)

| id | requirement |
|---|---|
| REQ-STK-6 | `--route N` (repeatable) limits the printed table to those routes. Worry ranks stay board-wide, and the CSV outputs always hold every route. An unknown route for that service date fails with a message (non-zero exit). |
