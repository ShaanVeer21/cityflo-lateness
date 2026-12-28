"""Route geometry: distance along a stop-to-stop polyline, and distance off it."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

EARTH_R_M = 6_371_000.0


def _xy(lat, lon, lat0):
    """Equirectangular projection to metres; accurate enough at city scale."""
    return (np.radians(lon) * EARTH_R_M * math.cos(math.radians(lat0)), np.radians(lat) * EARTH_R_M)


def haversine_m(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(np.asarray(lon2) - np.asarray(lon1))
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * EARTH_R_M * np.arcsin(np.sqrt(a))


def route_geometry(stops: pd.DataFrame) -> dict[int, dict]:
    """stops: route_id, stop_id, seq, lat, lon -> per-route polyline."""
    geo = {}
    for rid, s in stops.sort_values(["route_id", "seq"]).groupby("route_id"):
        lat0 = float(s.lat.mean())
        x, y = _xy(s.lat.to_numpy(float), s.lon.to_numpy(float), lat0)
        cum = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])
        geo[int(rid)] = dict(lat0=lat0, x=x, y=y, cum=cum, length=float(cum[-1]),
                             stop_dist=dict(zip(s.stop_id, cum)))
    return geo


def project(g: dict, lat, lon):
    """Return (distance_along_m, off_route_m) of each point against route polyline g."""
    px, py = _xy(np.asarray(lat, float), np.asarray(lon, float), g["lat0"])
    ax, ay, bx, by = g["x"][:-1], g["y"][:-1], g["x"][1:], g["y"][1:]
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = np.clip(((px[:, None] - ax) * dx + (py[:, None] - ay) * dy) / L2, 0, 1)
    d = np.hypot(px[:, None] - (ax + t * dx), py[:, None] - (ay + t * dy))
    k = d.argmin(axis=1)
    i = np.arange(len(px))
    return g["cum"][k] + t[i, k] * np.sqrt(L2[k]), d[i, k]
