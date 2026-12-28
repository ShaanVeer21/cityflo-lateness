# Decision record

Each decision has four parts: **rule**, **case it breaks on**, **cost and who bears it**, and **what would flip it**. Verbatim steering quotes with transcript anchors are in `decisions.jsonl`.

---

## D0 – Working method: spec-driven, raw data immutable, one change at a time

- **Rule:** Every change starts as a decision, which becomes a SPEC requirement, which becomes code, then a check. Raw CSVs are never edited. Bad rows are quarantined with a reason, never repaired. Every build is idempotent and runs data-quality and integrity checks (SPEC §0).
- **Breaks on:** `P-0001797` has `recorded_at = 06:60:23`. A repair to 07:00:23 is almost certainly right (`received_at` is 06:42:24, so the true time is probably 06:42:23). Even so, we quarantine the ping instead of fixing it, and lose one ping on V-06 on the 16th. We keep the rule because a pipeline that "fixes" data in one place will fix it in others too. On the live 4th morning that would mean silent guesses on data nobody has seen.
- **Cost:** a small loss of signal on rows that could have been repaired, borne by analytics (a few dropped pings). The benefit is that nothing on Priya's wall rests on a value we invented.
- **What would flip it:** a source-side correction feed (e.g. a device clock-offset table from the telematics vendor). Then repairs would come from data, not from us.

## D1 – DuckDB as the local compute layer, with Python only for orchestration and geometry

- **Rule:** All tables live in a DuckDB file rebuilt from scratch on each run. Layers are `raw_*` (verbatim VARCHAR) → `stg_*` + `quarantine` → `model_*` → `out_*`. Python does only the route-geometry projection and orchestration.
- **Breaks on:** the ping → distance-along-route projection (polyline math) is done in numpy, not SQL. That one step can't be read as a view; its result is written back as a table so it can still be queried.
- **Cost:** one dependency (`duckdb` 2.0.1). If it's missing at the live round, nothing runs. Mitigated by a pinned `requirements.txt`.
- **What would flip it:** much more data, or concurrent users (→ Postgres), or a requirement for zero dependencies (→ pandas only).
