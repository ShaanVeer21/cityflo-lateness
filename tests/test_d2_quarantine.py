"""D2 checks on a temp copy of the data with crafted bad rows appended.

Raw bundle files are never touched; the copy lives in a temp dir.
Run: python -m unittest discover -s tests -v
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from pipeline import config
from pipeline.__main__ import build
from pipeline.raw import write_manifest

BASE = "P-9{n:06d},V-11,5,{lat},{lon},{spd},{rec},{rcv}\n"


class D2Quarantine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        data = cls.tmp / "data"
        shutil.copytree(config.DEFAULT_DATA, data)
        # V-11 on route 9 near Ghodbunder Rd (S-0901 = 19.2183, 72.9781), 2026-06-15 after its trip.
        rows = [
            # 1 good anchor, 2 jump ~1.3 km in 20 s (on-route, sane speed field), 3 good again
            BASE.format(n=1, lat=19.2183, lon=72.9781, spd=10, rec="2026-06-15 09:00:00+05:30", rcv="2026-06-15 09:00:02+05:30"),
            BASE.format(n=2, lat=19.2074, lon=72.9716, spd=10, rec="2026-06-15 09:00:20+05:30", rcv="2026-06-15 09:00:22+05:30"),
            BASE.format(n=3, lat=19.2182, lon=72.9780, spd=10, rec="2026-06-15 09:00:40+05:30", rcv="2026-06-15 09:00:42+05:30"),
            # 4 UTC offset instead of +05:30 -> BAD_TS (strict)
            BASE.format(n=4, lat=19.2183, lon=72.9781, spd=10, rec="2026-06-15 03:31:00+00:00", rcv="2026-06-15 09:01:02+05:30"),
            # 5 non-numeric speed -> SPEED_RANGE ; 6 exactly 100 km/h is allowed
            BASE.format(n=5, lat=19.2183, lon=72.9781, spd="abc", rec="2026-06-15 09:01:20+05:30", rcv="2026-06-15 09:01:22+05:30"),
            BASE.format(n=6, lat=19.2183, lon=72.9781, spd=100, rec="2026-06-15 09:01:40+05:30", rcv="2026-06-15 09:01:42+05:30"),
        ]
        with open(data / "gps_pings.csv", "a", encoding="utf-8", newline="") as f:
            f.writelines(rows)
        cls.manifest = cls.tmp / "manifest.json"
        write_manifest(data, cls.manifest)
        cls._saved = (config.OUT_DIR, config.DB_PATH)
        config.OUT_DIR, config.DB_PATH = cls.tmp / "out", cls.tmp / "out" / "t.duckdb"
        cls.report = build(data, cls.manifest)
        cls.report2 = build(data, cls.manifest)
        cls.q = {d["ping_id"]: d["reasons"] for d in cls.report["dq"]["quarantined_pings"]}

    @classmethod
    def tearDownClass(cls):
        config.OUT_DIR, config.DB_PATH = cls._saved
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_real_anomalies(self):
        self.assertEqual(self.q["P-0001797"], ["BAD_TS"])
        for pid in ["P-0003148", "P-0003149", "P-0003150"]:
            self.assertEqual(self.q[pid], ["SPEED_RANGE", "OFF_ROUTE"])
        self.assertEqual(self.q["P-0003995"], ["SPEED_RANGE"])

    def test_crafted(self):
        self.assertEqual(self.q.get("P-9000002"), ["JUMP"])
        self.assertNotIn("P-9000001", self.q)
        self.assertNotIn("P-9000003", self.q)  # anchor stayed on #1, so #3 is not a false jump
        self.assertEqual(self.q.get("P-9000004"), ["BAD_TS"])
        self.assertEqual(self.q.get("P-9000005"), ["SPEED_RANGE"])
        self.assertNotIn("P-9000006", self.q)  # boundary inclusive

    def test_conservation_and_idempotency(self):
        c = self.report["dq"]["ping_conservation"]
        self.assertEqual(c["raw"], c["staged"] + c["quarantined"])
        self.assertEqual(json.dumps(self.report, sort_keys=True, default=str),
                         json.dumps(self.report2, sort_keys=True, default=str))


if __name__ == "__main__":
    unittest.main()
