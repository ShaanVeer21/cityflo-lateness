"""D9-bis on the real extract: timetable is the lateness baseline; promises are audited, never altered.

Run: python -m unittest discover -s tests -v
"""
import shutil
import tempfile
import unittest
from pathlib import Path

import duckdb

from pipeline import config
from pipeline.__main__ import build


class D9Timetable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls._saved = (config.OUT_DIR, config.DB_PATH)
        config.OUT_DIR, config.DB_PATH = cls.tmp, cls.tmp / "t.duckdb"
        cls.report = build(config.DEFAULT_DATA, config.DEFAULT_MANIFEST)
        cls.con = duckdb.connect(str(config.DB_PATH), read_only=True)

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        config.OUT_DIR, config.DB_PATH = cls._saved
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def q(self, sql):
        return self.con.execute(sql).fetchall()

    def test_exactly_the_twelve_mismatches(self):
        ids = {m["booking_id"] for m in self.report["model"]["PROMISE_MISMATCH"]}
        self.assertEqual(ids, {f"BKG_0{n}" for n in range(184, 196)})

    def test_all_bookings_kept_and_promise_preserved(self):
        self.assertEqual(self.q("SELECT count(*) FROM model_booking")[0][0], 201)
        altered = self.q("""SELECT count(*) FROM model_booking m JOIN raw_bookings r USING (_src_row)
                            WHERE strftime(m.promised_eta, '%Y-%m-%d %H:%M:%S') || '+05:30' <> r.promised_eta""")[0][0]
        self.assertEqual(altered, 0)

    def test_effective_eta_uses_timetable_only_on_mismatch(self):
        bad = self.q("""SELECT count(*) FROM model_booking WHERE
                        (promise_mismatch AND effective_eta <> timetable_eta) OR
                        (NOT promise_mismatch AND effective_eta <> promised_eta)""")[0][0]
        self.assertEqual(bad, 0)

    def test_history_within_normal_band(self):
        # Jun 15-16 mid-route delay vs timetable stays within +/-3 min on every trip
        worst = self.q("""SELECT max(abs(p.delay_s)) FROM model_ping_position p JOIN stg_trips t USING (trip_id)
                          WHERE t.service_date < DATE '2026-06-17' AND p.frac BETWEEN 0.02 AND 0.98""")[0][0]
        self.assertLess(worst, 180)

    def test_route12_is_ten_minutes_behind_timetable(self):
        med = self.q("""SELECT median(delay_s) FROM model_ping_position
                        WHERE trip_id = 'TRIP_015' AND frac BETWEEN 0.02 AND 0.98""")[0][0]
        self.assertAlmostEqual(med / 60, 10.0, delta=0.5)


if __name__ == "__main__":
    unittest.main()
