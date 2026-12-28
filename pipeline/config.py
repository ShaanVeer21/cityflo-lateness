"""Single home for every threshold and setting (REQ-ENG-6)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA = ROOT / "bundle" / "data"
DEFAULT_MANIFEST = ROOT / "data_manifest.json"
OUT_DIR = ROOT / "out"
DB_PATH = OUT_DIR / "cityflo.duckdb"

# Raw files the pipeline expects, and the exact header each must carry.
RAW_FILES = {
    "routes": ["route_id", "route_name", "origin_stop", "dest_stop", "scheduled_runtime_min", "stops_count"],
    "stops": ["stop_id", "stop_name", "lat", "lon", "route_id", "seq"],
    "trips": ["trip_id", "route_id", "vehicle_id", "service_date", "scheduled_start", "scheduled_end", "direction"],
    "bookings": ["booking_id", "trip_id", "rider_id", "boarding_stop_id", "booked_at", "promised_eta"],
    "gps_pings": ["ping_id", "vehicle_id", "operator_id", "lat", "lon", "speed_kmph", "recorded_at", "received_at"],
}

# --- D2: ping validation (quarantine whole row on any failure) ---
TS_REGEX = r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\+05:30$"  # strict: IST offset required
TS_FORMAT = "%Y-%m-%d %H:%M:%S%z"
SPEED_MIN_KMPH = 0.0
SPEED_MAX_KMPH = 100.0
OFF_ROUTE_MAX_M = 500.0
JUMP_MAX_KMPH = 100.0
REASON_CODES = ["BAD_TS", "SPEED_RANGE", "OFF_ROUTE", "DUPLICATE", "JUMP"]

# --- D6/D7: clocks ---
DEFAULT_CLOCK = "received"            # visibility: ping known iff received_at <= as-of (D6)
CLOCK_SUSPECT_MIN_S = -30             # recorded_at drives event time (D7); flag (not drop) when
CLOCK_SUSPECT_MAX_S = 120             # received_at - recorded_at falls outside [-30 s, +120 s]

# --- D8: ping -> trip assignment window ---
TRIP_WINDOW_BEFORE_MIN = 30
TRIP_WINDOW_AFTER_MIN = 60

# --- D9-bis: lateness is measured against the timetable curve; promises are audited against it ---
PROMISE_MISMATCH_S = 60                # |promised_eta - timetable ETA at that stop| above this -> PROMISE_MISMATCH

# --- D10-D16: verdict rules (evaluated top-down, first match wins; D16) ---
PUSH_MIN_LATE_MIN = 5.0          # D10: push only at >= 5 min behind timetable ...
STABLE_WINDOW_MIN = 3.0          # ... held across every ping of the last 3 min ...
FRESH_MAX_MIN = 3.0              # ... and the latest ping is < 3 min old; pushed n is floored
DARK_MIN = 3.0                   # D11: no ping for >= 3 min during an active trip
NOT_DEPARTED_GRACE_MIN = 10.0    # D12: past start + 10 min ...
NOT_DEPARTED_FRAC = 0.02         # ... with < 2 % of the route covered
EARLY_MIN = 5.0                  # D13: >= 5 min ahead of timetable (stable, same window)
MIN_VALID_PINGS = 3              # D16 rule 4: fewer visible pings than this -> NO_VERDICT
MAX_QUARANTINE_SHARE = 0.30      # D16 rule 4: >= 30 % of the vehicle's pings quarantined -> NO_VERDICT
ARRIVED_FRAC = 0.98              # trip counts as completed once a ping reaches 98 % of the route
SEVERITY = {"CALL_DRIVER": 3, "NO_VERDICT": 2, "PUSH_LATE": 1, "HOLD": 0}   # D15

# --- D4: operators shown with a visibility tag (never filtered) ---
OPERATOR_TAGS = {7: "operator 7 (onboarding)"}
