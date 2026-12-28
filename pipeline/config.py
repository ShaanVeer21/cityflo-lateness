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
