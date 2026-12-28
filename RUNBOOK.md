# Runbook: lateness slice on any morning

## Setup (once)
```bash
python -m venv .venv
.venv/Scripts/activate            # Windows (Git Bash); on Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt   # duckdb 2.0.1, pandas 3.1.2, numpy 2.5.5
```

## The 07:45 verdict on the extract
```bash
python -m pipeline build --asof "2026-06-17 07:45:00+05:30"
```
This prints the DQ summary, then the ranked route table with notes. It writes:
- `out/verdicts_2026-06-17T0745_received.csv`: the route table (worry-ordered)
- `out/trip_state_2026-06-17T0745_received.csv`: per-trip evidence (ping age, position, delay, riders)
- `out/build_report.json`: manifest, quarantine, warnings (ID_COLLISION, CLOCK_SUSPECT, PROMISE_MISMATCH) and table fingerprints
- `out/cityflo.duckdb`: every layer, ready for ad-hoc SQL

## A new morning (live round)
```bash
# 1. Pin the new raw files. This is the only time the manifest is written; the data is never edited.
python -m pipeline init-manifest --data path/to/day4 --manifest day4_manifest.json
# 2. Verdicts at the requested as-of (the offset is required)
python -m pipeline build --data path/to/day4 --manifest day4_manifest.json --asof "YYYY-MM-DD HH:MM:SS+05:30"
# 3. Optional hindsight counterfactual: what a recorded_at reader would wrongly conclude
python -m pipeline build --data path/to/day4 --manifest day4_manifest.json --asof "..." --clock recorded
```
A changed, missing or extra raw file stops the build (exit 2) before anything is computed.

One route only (the rank stays board-wide): add `--route 12` (repeatable).

## Applying a new constraint
Every threshold lives in `pipeline/config.py`: push threshold, stability window, dark and not-departed limits, the early band, the trip window, the clock tolerance, and promise-mismatch tolerance. Change it there, re-run, and record the change in `DECISIONS.md` / `decisions.jsonl`.

## Inspecting the evidence
```bash
python -c "import duckdb; c=duckdb.connect('out/cityflo.duckdb', read_only=True); print(c.sql('SELECT * FROM quarantine_gps_pings'))"
```
Layers: `raw_*` (verbatim) → `stg_*` + `quarantine_gps_pings` → `model_ping_trip`, `model_ping_position`, `model_booking`.

## Checks
```bash
python -m unittest discover -s tests -v
```
These cover quarantine rules, dedup, trip assignment, the timetable/promise audit, verdict precedence, the live 07:45 table, history staying all-HOLD, and idempotency.
