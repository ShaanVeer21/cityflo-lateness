"""--route filter (fix 4): shows only the asked routes, keeps board-wide ranks, rejects unknown routes.

Run: python -m unittest discover -s tests -v
"""
import subprocess
import sys
import unittest

ASOF = "2026-06-17 07:45:00+05:30"


def run(*args):
    return subprocess.run([sys.executable, "-m", "pipeline", "build", "--asof", ASOF, *args],
                          capture_output=True, text=True, encoding="utf-8")


class RouteFilter(unittest.TestCase):
    def test_filter_keeps_global_rank(self):
        r = run("--route", "12")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = [l for l in r.stdout.splitlines() if l[:1].isdigit()]
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("4. Route 12"))
        self.assertIn("PUSH_LATE 9 min", lines[0])

    def test_unknown_route_rejected(self):
        r = run("--route", "99")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("route(s) [99]", r.stderr)


if __name__ == "__main__":
    unittest.main()
