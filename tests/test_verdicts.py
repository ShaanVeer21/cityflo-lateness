"""Verdict layer: D4, D5, D6 counterfactual, D10-D17 on the real extract, plus rule-precedence unit cases.

Run: python -m unittest discover -s tests -v
"""
import shutil
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from pipeline import config
from pipeline.__main__ import build
from pipeline.verdict import trip_verdict

LIVE = pd.Timestamp("2026-06-17 07:45:00+05:30")


class RealExtract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls._saved = (config.OUT_DIR, config.DB_PATH)
        config.OUT_DIR, config.DB_PATH = cls.tmp, cls.tmp / "t.duckdb"
        run = lambda asof, clock="received": build(config.DEFAULT_DATA, config.DEFAULT_MANIFEST, asof, clock)["verdicts"]
        cls.live = run(LIVE)
        cls.hindsight = run(LIVE, "recorded")
        cls.history = [run(pd.Timestamp(f"{d} {t}:00+05:30")) for d in ["2026-06-15", "2026-06-16"]
                       for t in ["07:00", "07:20", "07:45", "08:00"]]

    @classmethod
    def tearDownClass(cls):
        config.OUT_DIR, config.DB_PATH = cls._saved
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def v(self, df):
        return dict(zip(df.route, df.verdict))

    def test_live_verdicts(self):
        self.assertEqual(self.v(self.live), {9: "HOLD", 11: "CALL_DRIVER", 12: "PUSH_LATE 9 min",
                                             14: "CALL_DRIVER", 17: "CALL_DRIVER", 21: "HOLD"})

    def test_worry_order_d17(self):
        self.assertEqual(list(self.live.route), [14, 11, 17, 12, 9, 21])

    def test_d5_route12_not_whitewashed(self):
        self.assertTrue(self.v(self.live)[12].startswith("PUSH_LATE"))

    def test_d4_operator7_kept_and_tagged(self):
        note = self.live.set_index("route").note[21]
        self.assertIn("TRIP_019 V-09 [operator 7 (onboarding)]", note)

    def test_d9bis_mismatch_surfaced_not_pushed(self):
        note = self.live.set_index("route").note[21]
        self.assertIn("PROMISE_MISMATCH on TRIP_018", note)
        self.assertIn("R-1067 @S-2105 told 07:32 -> 07:51", note)
        self.assertEqual(self.v(self.live)[21], "HOLD")

    def test_d6_hindsight_clock_would_hide_route14(self):
        self.assertEqual(self.v(self.hindsight)[14], "HOLD")
        self.assertEqual(self.v(self.live)[14], "CALL_DRIVER")

    def test_history_never_alarms(self):
        for df in self.history:
            self.assertEqual(set(df.verdict), {"HOLD"})


def state(**kw):
    s = dict(started=True, n_visible=50, arrived=False, last_ping_age_min=0.3, frac_now=0.5, max_frac=0.5,
             delay_now_min=0.0, mins_since_start=30.0, sched_start="07:00", quarantine_share=0.0,
             early_stable=False, late_stable=False, push_n=None)
    s.update(kw)
    return s


class Precedence(unittest.TestCase):
    def test_not_started_holds(self):
        self.assertEqual(trip_verdict(state(started=False, n_visible=0))[0], "HOLD")

    def test_no_pings_after_start_calls(self):
        self.assertEqual(trip_verdict(state(n_visible=0))[0], "CALL_DRIVER")

    def test_dark_beats_late(self):
        v, why, _ = trip_verdict(state(last_ping_age_min=4, late_stable=True, push_n=12, delay_now_min=12))
        self.assertEqual(v, "CALL_DRIVER")
        self.assertIn("dark", why)

    def test_dark_threshold_boundary(self):
        self.assertEqual(trip_verdict(state(last_ping_age_min=2.9))[0], "HOLD")
        self.assertEqual(trip_verdict(state(last_ping_age_min=3.0))[0], "CALL_DRIVER")

    def test_not_departed(self):
        self.assertEqual(trip_verdict(state(mins_since_start=11, max_frac=0.01, frac_now=0.0))[0], "CALL_DRIVER")
        self.assertEqual(trip_verdict(state(mins_since_start=9, max_frac=0.01, frac_now=0.0))[0], "HOLD")

    def test_call_driver_before_no_verdict(self):  # D16: operational problems first
        self.assertEqual(trip_verdict(state(last_ping_age_min=10, quarantine_share=0.5))[0], "CALL_DRIVER")
        self.assertEqual(trip_verdict(state(quarantine_share=0.3))[0], "NO_VERDICT")
        self.assertEqual(trip_verdict(state(n_visible=2))[0], "NO_VERDICT")

    def test_early_calls(self):
        self.assertEqual(trip_verdict(state(early_stable=True, delay_now_min=-6))[0], "CALL_DRIVER")

    def test_push_needs_stable_and_fresh(self):
        self.assertEqual(trip_verdict(state(late_stable=True, push_n=7, delay_now_min=7.9))[0], "PUSH_LATE")
        self.assertEqual(trip_verdict(state(late_stable=False, delay_now_min=7.9))[0], "HOLD")

    def test_arrived_trip_never_dark(self):
        self.assertEqual(trip_verdict(state(arrived=True, max_frac=1.0, last_ping_age_min=30))[0], "HOLD")


if __name__ == "__main__":
    unittest.main()
