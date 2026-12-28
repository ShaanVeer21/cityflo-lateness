"""D3 checks on a temp copy of the data with crafted replays / ID reuse appended.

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

ROW = "{pid},V-11,5,{lat},{lon},10,{rec},{rcv}\n"


class D3Dedup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        data = cls.tmp / "data"
        shutil.copytree(config.DEFAULT_DATA, data)
        rows = [
            # A: replay where the LATER row in the file arrived FIRST -> keep P-8000002
            ROW.format(pid="P-8000001", lat=19.2183, lon=72.9781, rec="2026-06-15 09:00:00+05:30", rcv="2026-06-15 09:00:09+05:30"),
            ROW.format(pid="P-8000002", lat=19.2183, lon=72.9781, rec="2026-06-15 09:00:00+05:30", rcv="2026-06-15 09:00:02+05:30"),
            # B: replay with identical received_at -> lowest _src_row (P-8000003) kept
            ROW.format(pid="P-8000003", lat=19.2182, lon=72.9780, rec="2026-06-15 09:00:20+05:30", rcv="2026-06-15 09:00:22+05:30"),
            ROW.format(pid="P-8000004", lat=19.2182, lon=72.9780, rec="2026-06-15 09:00:20+05:30", rcv="2026-06-15 09:00:22+05:30"),
            # C: reused id P-8000003 on a genuinely different fix -> staged, reported as ID_COLLISION
            ROW.format(pid="P-8000003", lat=19.2181, lon=72.9779, rec="2026-06-15 09:00:40+05:30", rcv="2026-06-15 09:00:42+05:30"),
        ]
        with open(data / "gps_pings.csv", "a", encoding="utf-8", newline="") as f:
            f.writelines(rows)
        cls.manifest = cls.tmp / "manifest.json"
        write_manifest(data, cls.manifest)
        cls._saved = (config.OUT_DIR, config.DB_PATH)
        config.OUT_DIR, config.DB_PATH = cls.tmp / "out", cls.tmp / "out" / "t.duckdb"
        cls.report = build(data, cls.manifest)
        cls.report2 = build(data, cls.manifest)
        cls.dq = cls.report["dq"]
        cls.q = {(d["ping_id"], d["src_row"]): d["reasons"] for d in cls.dq["quarantined_pings"]}

    @classmethod
    def tearDownClass(cls):
        config.OUT_DIR, config.DB_PATH = cls._saved
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def reasons(self, pid):
        return [r for (p, _), r in self.q.items() if p == pid]

    def test_real_replay(self):
        self.assertEqual(self.q[("P-0002821", 4465)], ["DUPLICATE"])
        self.assertNotIn(("P-0003248", 3248), self.q)
        self.assertNotIn(("P-0002821", 2821), self.q)  # legit V-05 ping kept

    def test_earliest_received_wins(self):
        self.assertEqual(self.reasons("P-8000001"), [["DUPLICATE"]])
        self.assertEqual(self.reasons("P-8000002"), [])

    def test_tie_breaks_on_src_row(self):
        self.assertEqual(self.reasons("P-8000004"), [["DUPLICATE"]])
        self.assertEqual(self.reasons("P-8000003"), [])  # neither P-8000003 row quarantined

    def test_id_collision_warned_not_dropped(self):
        ids = {w["ping_id"] for w in self.dq["warnings"]["ID_COLLISION"]}
        self.assertEqual(ids, {"P-0002821", "P-8000003"})
        statuses = [w["status"] for w in self.dq["warnings"]["ID_COLLISION"] if w["ping_id"] == "P-8000003"]
        self.assertEqual(statuses, ["staged", "staged"])

    def test_deterministic(self):
        self.assertEqual(json.dumps(self.report, sort_keys=True, default=str),
                         json.dumps(self.report2, sort_keys=True, default=str))


if __name__ == "__main__":
    unittest.main()
