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
