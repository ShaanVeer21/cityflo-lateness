# SPEC: Cityflo 07:45 lateness slice

Each requirement traces to a decision in `DECISIONS.md` (Dn). Code must satisfy every requirement listed here; anything not specified here is out of scope until a decision adds it.

## §0 Engineering rules (D0)

| id | requirement |
|---|---|
| REQ-ENG-1 | Raw input files are **never modified** by the pipeline. The data is the source of truth. |
| REQ-ENG-2 | Every raw file's SHA-256 is pinned in a manifest. A run **fails hard** if any file is missing, extra, or has a different hash. |
| REQ-ENG-3 | Bad or suspect rows are **flagged and quarantined with a reason code, never repaired**. Every exclusion is traceable to its source row. |
| REQ-ENG-4 | **Idempotent:** outputs are a pure function of (raw files, as-of, config). No wall-clock reads, deterministic ordering, and every run rebuilds from scratch. Two runs on the same inputs produce byte-identical reports. |
| REQ-ENG-5 | **Data-quality** checks (schema, types, ranges, uniqueness) and **integrity** checks (foreign keys, cross-table consistency) run on every build and are written to a report. A hard failure stops the run. |
| REQ-ENG-6 | Every threshold lives in one config object, never inline. |
| REQ-ENG-7 | One change per decision. Each decision is recorded in `DECISIONS.md` and `decisions.jsonl` before or with its code. |

## §1 Stack and data model (D1)

| id | requirement |
|---|---|
| REQ-STK-1 | DuckDB is the compute and storage layer. Python is used only for orchestration and geometry. |
| REQ-STK-2 | Layers are named DuckDB tables: `raw_*` → `stg_*` / `quarantine` → `model_*` → `out_*`. |
| REQ-STK-3 | `raw_*` = the CSV loaded **as-is, every column VARCHAR**, plus `_src_row` (1-based data row in the file). No parsing, no filtering. |
| REQ-STK-4 | The database file `out/cityflo.duckdb` is deleted and rebuilt on every run, and can be opened afterwards for ad-hoc SQL. |
| REQ-STK-5 | Single entry point: `python -m pipeline build --data <dir>`. It works on any data folder of the same shape (e.g. the live-round 4th morning). |
