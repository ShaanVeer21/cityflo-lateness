"""D8: ping -> trip assignment on a temp copy with a crafted second trip for V-11.

Run: python -m unittest discover -s tests -v
"""
import shutil
import tempfile
import unittest
from pathlib import Path

import duckdb

from pipeline import config
from pipeline.__main__ import build
from pipeline.raw import write_manifest

PING = "{pid},V-11,5,{lat},{lon},0,{rec},{rcv}\n"


class D8Assignment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        data = cls.tmp / "data"
        shutil.copytree(config.DEFAULT_DATA, data)
        # Second morning trip for V-11 on the 15th: windows of TRIP_001 (06:54-07:49, +60 -> 08:49)
        # and TRIP_900 (08:30 start, -30 -> 08:00) overlap between 08:00 and 08:49.
        with open(data / "trips.csv", "a", encoding="utf-8", newline="") as f:
            f.write("TRIP_900,9,V-11,2026-06-15,2026-06-15 08:30:00+05:30,2026-06-15 09:25:00+05:30,inbound\n")
        # Park each crafted ping at V-11's real fix just before it, so JUMP (D2) doesn't fire.
        import csv
        with open(data / "gps_pings.csv", encoding="utf-8") as f:
            v11 = [r for r in csv.DictReader(f) if r["vehicle_id"] == "V-11" and r["recorded_at"].startswith("2026-06-15")]

        def at(rec):
            prev = [r for r in v11 if r["recorded_at"] < rec][-1]
            return dict(lat=prev["lat"], lon=prev["lon"])

        with open(data / "gps_pings.csv", "a", encoding="utf-8", newline="") as f:
            # 08:05 is in both windows; |08:05-06:54| = 71 min vs |08:05-08:30| = 25 min -> TRIP_900
            f.write(PING.format(pid="P-7000001", **at("2026-06-15 08:05:00"), rec="2026-06-15 08:05:00+05:30", rcv="2026-06-15 08:05:02+05:30"))
            # 11:00 is outside every window
            f.write(PING.format(pid="P-7000002", **at("2026-06-15 11:00:00"), rec="2026-06-15 11:00:00+05:30", rcv="2026-06-15 11:00:02+05:30"))
        cls.manifest = cls.tmp / "manifest.json"
        write_manifest(data, cls.manifest)
        cls._saved = (config.OUT_DIR, config.DB_PATH)
        config.OUT_DIR, config.DB_PATH = cls.tmp / "out", cls.tmp / "out" / "t.duckdb"
        cls.report = build(data, cls.manifest)
        con = duckdb.connect(str(config.DB_PATH), read_only=True)
        cls.trip = dict(con.execute(
            "SELECT p.ping_id, m.trip_id FROM stg_gps_pings p LEFT JOIN model_ping_trip m USING (_src_row) "
            "WHERE p.ping_id LIKE 'P-7%'").fetchall())
        con.close()

    @classmethod
    def tearDownClass(cls):
        config.OUT_DIR, config.DB_PATH = cls._saved
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_overlap_goes_to_nearest_start(self):
        self.assertEqual(self.trip["P-7000001"], "TRIP_900")

    def test_outside_window_unassigned_and_reported(self):
        self.assertIsNone(self.trip["P-7000002"])
        self.assertEqual(len(self.report["model"]["trip_assignment"]["unassigned_src_rows"]), 1)

    def test_each_ping_at_most_one_trip(self):
        a = self.report["model"]["trip_assignment"]
        self.assertGreaterEqual(a["in_overlapping_windows"], 1)
        self.assertEqual(a["assigned"] + len(a["unassigned_src_rows"]), a["staged"])


if __name__ == "__main__":
    unittest.main()
