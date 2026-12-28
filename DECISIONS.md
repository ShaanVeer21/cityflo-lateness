# Decision record

Priya: here is the 07:45 wall and why. Each consequential call below has four parts: **rule**, **case it breaks on**, **cost and who bears it**, and **what would flip it**. Verbatim steering quotes with transcript anchors are in `decisions.jsonl`. Re-run with `python -m pipeline build --asof "2026-06-17 07:45:00+05:30"` (see `RUNBOOK.md`).

## The 07:45 verdict table, Wed 2026-06-17 (as-of = what our server had received by 07:45)

| worry | route | verdict | note |
|---|---|---|---|
| 1 | 14 Kandivali → Lower Parel | `CALL_DRIVER` | TRIP_016 / V-04 has been **dark 48 min**. Last ping received 06:56:57 at 22 % of the route, on time then. 9 riders waiting, 6 past their ETA. **Lowest-confidence call:** pings that arrived *after* 07:45 suggest the bus was fine, and its uploads were 90 min delayed (D6, D7, D14). |
| 2 | 11 Borivali → BKC | `CALL_DRIVER` | TRIP_014 / V-06 **has not left the origin**: 59 min after its 06:46 start, pings live, ~1 km/h. All 8 riders waiting, 4 past ETA. A "59 min late" push would be a guess (D12). |
| 3 | 17 Vashi → Worli | `CALL_DRIVER` | TRIP_017 / V-05 slowed from ~25 to ~4 km/h at 71 % of the route, then **dark 17 min** (since 07:27:40). It had been running 8 min early. 6 waiting, 3 past ETA. **6 riders at S-1707/S-1708 were shown wrong ETAs** (07:08–07:44, against a timetable of 07:44/07:55): resend the correct ETA (D9-bis). |
| 4 | 12 Mulund → Andheri E | `PUSH_LATE 9 min` | TRIP_015 / V-10 left 10.7 min late and has held **+10.0 min** on clean data. The number is floored (D10). Reported despite the "Route 12 = on-time" reconciliation rule, which we refused (D5). |
| 5 | 9 Thane → Powai | `HOLD` | TRIP_013 completed on time. 3 teleport pings (P-0003148–50) quarantined (D2). |
| 6 | 21 Ghatkopar → BKC | `HOLD` | TRIP_018 / V-03 on the timetable (−0.3 min). TRIP_019 / V-09 **[operator 7 (onboarding)]**, kept despite the "drop operator 7" rule, which we refused (D4): +1.0 min. **All 6 TRIP_018 riders were shown ETAs 19 min early** by the app: resend the correct ETA. This is not a late push; the bus is on time (D9-bis). |

**Worry-order (D17):** 14 → 11 → 17 → 12 → 9 → 21, ranked by riders still waiting past their ETA, then how long the problem has lasted. Route 14 is first *because* we can't see it. One call either clears it, or finds the worst problem on the board. Route 11 is the most certain problem (a bus that never left), so it's the call to make if Route 14's driver answers "all fine".

**What an agent on autopilot would likely have shipped instead** (an inference, not observed):
- Route 14 `HOLD`, from reading `recorded_at` and so using data from 08:27–09:14.
- Route 21 `PUSH_LATE 19` to every rider, from trusting the app's promises.
- Route 11 `PUSH_LATE 59`.
- Route 12 `HOLD 0`, from applying the reconciliation rule.
- Route 21 without V-09.

The tests pin each of these.

## Where this agent was confidently wrong in this session, and who caught it

All of these are in the transcript and in the git history.

| # | What the agent (Claude) asserted or did | How it was caught | Effect |
|---|---|---|---|
| 1 | Told me `promised_eta` **equals** the timetable interpolated by distance. This was checked on 2 of 19 trips. I built D9 ("late = behind the promise") on that claim. | The integrity check I required in D0 ("data quality checks, integrity checks") failed on TRIP_017 the moment D9 was built. The agent then found **12 contradicting promises**. | D9 was re-decided as D9-bis. Without it, Route 21 would have got a false `PUSH_LATE 19` to all its riders, including TRIP_019's. |
| 2 | Proposed the worry-order **11 → 17 → 14**, with "6 riders past promise" on Route 17. | Those 6 were inflated by the bad TRIP_017 promises (#1). My D17 rule, applied literally to timetable-based counts, gives **14 → 11 → 17**. The agent flagged the difference before implementing it. | The ranking now follows the stated rule, not the agent's judgement. |
| 3 | Described the ID collision and the replayed ping as **two separate problems**. | The agent found they're **one row** (src 4465) while building D3. | Corrected before D3 was recorded. |
| 4 | **Committed D8 with a failing test.** The shell pipe hid the exit code. | Caught by the agent on the next run. Fixed in a separate commit (`c770f74`), not by rewriting history. | Every commit after that runs tests with `pipefail`. |
| 5 | Wrote that V-03 left the origin at **07:20:41**. | The agent re-checked it before finalising: actually 07:20:23 (first movement) and 07:21:02 (past 2 % of the route). | Corrected in D9-bis. |
| 6 | Wrote "max normal ping gap **~60 s**" in D11. | Re-measured during the audit you asked for: **40 s** (99th percentile 23 s). | Corrected in D11. |
| 7 | Ledger anchors were **off by one** ("turn 8" for a turn-7 message). | Recomputed from the raw transcript before submission. Each anchor now carries the message uuid and timestamp. | Every quote verified verbatim. |
| 8 | Ledger D9-bis said "I switched the baseline", overclaiming my role. | My audit request ("is there anything… we should avoid"). | Reworded: the agent recommended (b), and I agreed. |
| 9 | Used `~` on a Python bool when filtering waiting riders. It gave the right answer only by integer accident. | A deprecation warning in the test run. | Fixed before the verdict commit. |

## Time spent and what I'd do next (D19)

- **Measured:** this Claude Code session runs 11:06–13:00 UTC on 2026-12-28 (≈1 h 54 min up to the push, including ~10 min of job-application setup and the pre-submission audit). The candidate's own estimate was "approximately 8 hours (to be verified against actual working time)". The session timestamps don't support 8 h of in-session work; any difference is reading and thinking outside the session. Within the 10 h box either way.
- **Next, in order:**
  1. Calibrate the dark threshold per route from more history; 2 days is thin.
  2. A "buffering" signal to separate a backlogged tracker from a dead bus. This would have turned Route 14 into `NO_VERDICT` + a tracking ticket.
  3. Per-rider ETA-resend output for PROMISE_MISMATCH riders, instead of a note.
  4. A geometry-and-continuity trip assignment, for two-trip vehicles running late (D8's break case).
  5. A predicted arrival per waiting rider (delay held constant), so the push text can say "now arriving ~07:58".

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

## D2 – Quarantine the whole ping row on any failed check (BAD_TS, SPEED_RANGE, OFF_ROUTE, JUMP)

- **Rule:** A ping is quarantined whole if any of these holds: a timestamp isn't strictly `YYYY-MM-DD HH:MM:SS+05:30`; speed isn't in [0, 100] km/h; it's more than 500 m from the vehicle's route polylines; or it implies more than 100 km/h from the vehicle's last retained ping. All applicable codes are kept. The quarantined row is stored verbatim. Thresholds live in `pipeline/config.py`.
- **Result on this extract:** 5 of 4,465 quarantined.
  - P-0001797: BAD_TS (`06:60:23`).
  - P-0003148, 3149, 3150: SPEED_RANGE + OFF_ROUTE (V-11 teleports, 55–76 km away).
  - P-0003995: SPEED_RANGE (−3.8 km/h).
  - JUMP fires on nothing in the real data; it's covered by a crafted test case.
- **Breaks on:** **P-0003995** (V-05, 06:56:58 on the 17th). Its position is 10 m from the route and fits its neighbours exactly; only the speed field is bad. We throw away a good position. We keep the rule because "partially valid" rows force every later query to know which fields to trust, and V-05 has a ping every ~20 s around it, so no position information is lost in practice.
- **Cost:** about 1 ping in 900 lost. Nobody pays for it at the 07:45 read: the nearest retained ping is 23 s away. The risk avoided is a teleport placing a bus 55 km away and producing a fake "late"/"dark" verdict, which riders would pay for.
- **What would flip it:** quarantine starting to remove a large share of a trip's pings because one field is bad. For example, a device that always reports speed −1 but has good positions. Then per-field quarantine is worth the complexity. The DQ report would show this as a high per-vehicle quarantine rate.

## D3 – Natural-key dedup; `_src_row` is the key; ID collisions are warnings

- **Rule:** One physical fix = `(vehicle_id, recorded_at, lat, lon)`. Keep the copy with the earliest `received_at` (ties → lowest `_src_row`). Later copies are quarantined verbatim as `DUPLICATE`. A `ping_id` shared by several raw rows is reported as an `ID_COLLISION` warning, and legitimate rows are kept. Every join uses `_src_row`.
- **Result on this extract:** what I first described as two separate problems is one row. Raw row 4465 (`P-0002821`, V-11, 07:39:17 on the 17th) is a byte-identical replay of row 3248 (`P-0003248`) under a recycled ID. It's quarantined as `DUPLICATE`. Both copies have the same `received_at`, so the tie-break kept 3248. The legitimate `P-0002821` (row 2821, V-05 on the 16th) stays staged. The collision is reported, and nothing real is lost. Totals: 6 of 4,465 quarantined.
- **Breaks on:** a stationary bus whose device emits two genuine fixes in the same second at identical coordinates would lose one. We keep the rule because the two would carry identical information: same place, same time.
- **Cost:** none on this data. Without the rule, row 4465 would double-weight V-11's 07:39 position. Keying on `ping_id` instead would have dropped the real V-05 ping. Analytics would bear either error, and it would reach the verdict as a skewed position.
- **What would flip it:** a source that sends sub-second timestamps, or a device that legitimately re-sends corrected fixes with the same time and a slightly different position. Exact-match dedup would miss those, and we'd need a tolerance-based key.

## D6 – "What we knew at 07:45" = pings with `received_at ≤ as-of`

- **Rule:** A ping exists for the verdict only once our server has received it. `received_at ≤ as-of`, with no exceptions.
- **Breaks on:** **V-04 / TRIP_016 (Route 14)**. Its 145 pings recorded 06:57–07:44 arrived 08:27–09:14. Seen with hindsight, they show the bus on time (+0.6 min at 75% of the route). Our rule says that at 07:45 the bus had been silent since 06:56:57. We keep the rule because a verdict at 07:45 cannot use information that arrived at 08:27. A replay of this morning that reads `recorded_at` would show Route 14 green, and at 07:45 that would have been a guess.
- **Cost:** Route 14 gets a precautionary driver call it didn't need (D14). The depot bears that: one call. The alternative, a silent bus treated as fine, would be borne by 6 riders already past their promised time if the bus *had* been in trouble.
- **What would flip it:** a live feed that streams device-buffered pings with a trustworthy "buffered since" marker. Then a bus with a known upload backlog could be treated as "late data", not "dark".

## D7 – Event time = `recorded_at`; flag CLOCK_SUSPECT outside [−30 s, +120 s], never drop

- **Rule:** Positions are placed in time by the device clock. `received_at − recorded_at` outside [−30 s, +120 s] sets `clock_suspect`. The ping stays and is reported.
- **Result:** exactly 145 pings flagged: V-04 on the 17th, `_src_row` 3829–3973, lag exactly 5,400 s. Every other ping in the extract lags 1–4 s.
- **Breaks on:** the constant 5,400 s offset could just as well be a **device clock 90 min slow** as a 90-min upload delay. If the device clock is wrong, `recorded_at` is the wrong clock and the bus was really at those positions at 08:27–09:14, i.e. 90 min late. The data alone can't tell these apart. What argues for an upload delay: the positions continue smoothly from the 06:56 ping with no 90-min gap in the device clock, and the bus covered the route at a normal pace for 06:57–07:44 timetable times. We keep `recorded_at` and flag; under D6 these pings are invisible at 07:45 either way.
- **Cost:** none at 07:45. On a later re-run (e.g. as-of 09:00) the flag is what stops anyone from trusting V-04's timeline unexamined.
- **What would flip it:** evidence that V-04's device clock was off, for example from the vendor or a second sensor. Then event time for suspect runs would come from `received_at − typical lag`.

## D8 – Ping → trip by vehicle + [start − 30 min, end + 60 min], nearest start wins

- **Rule:** As in REQ-TRIP-1..3. All window bounds live in config.
- **Result:** 4,459/4,459 staged pings assigned, 0 overlaps, 0 unassigned. Every vehicle runs one trip per morning in this extract.
- **Breaks on:** a two-trip vehicle whose first trip runs very late. A ping from the late-running first trip at 08:05 sits nearer the *second* trip's 08:30 start than the first trip's 06:54 start, so it gets attributed to the second trip (crafted test `P-7000001`). The first trip would then look dark, and the second would look like it started early. We keep the rule because it's simple and correct whenever trips run within ~30 min of schedule. Every trip in the extract does.
- **Cost:** on such a morning, a false CALL_DRIVER on the first trip and a misleading early start on the second, both borne by the depot. No false rider push, because a misattributed ping makes a trip look *dark*, not late.
- **What would flip it:** a 4th morning with two-trip vehicles and big delays. Then assign by route geometry plus continuity of progress (a ping belongs to the trip whose progress it continues), not by nearest start.

## D9 → D9-bis – "Late" = minutes behind the **timetable** at the bus's current position; app promises are audited against it

- **History of this call:** D9 chose "behind the rider's promised ETA", because I told you `promised_eta` equalled the interpolated timetable. I had only checked two trips. Building D9 exposed that **12 of 201 promises contradict the timetable, all on the live morning.** You re-decided as D9-bis.
- **Rule:** Delay = `recorded_at − (scheduled_start + frac × runtime)`. Each booking's promise is compared with the timetable ETA at its stop; more than 60 s apart → `PROMISE_MISMATCH` (kept, not quarantined; original preserved). For rider counts, a mismatched promise is replaced by the timetable ETA. Mismatched riders are named in the note with their correct ETA.
- **What the audit found:**
  - **TRIP_018** (Route 21, V-03): **all 6** bookings were promised exactly **19 min (1,140 s) early**, consistent with an app working from a stale 07:01 departure. The bus itself is on the timetable.
  - **TRIP_017** (Route 17, V-05): **6 bookings at S-1707/S-1708** carry promises copied from earlier stops, 9–38 min before the bus could physically arrive. Three riders at one stop were shown three different times.
- **Breaks on:** **BKG_0191 / R-1067** (TRIP_018, S-2105). They were told 07:32:14. The bus is on timetable for 07:51:14. At 07:45 this rider *has* waited 13 min longer than promised and will wait 6 more. By our rule they get **no "late" push**, only an ETA resend flagged to ops. We keep the rule because a route-wide `PUSH_LATE 19` would also reach the 6 TRIP_019 riders, whose bus and promises are both on time. That would be a confidently wrong number for them.
- **Cost:** the 6 TRIP_018 riders (4 had already waited ~19 min at boarding by 07:45) bear the cost: a corrected-ETA resend instead of an apology push. The cost avoided: a false "19 min late" to every Route 21 rider, and on Route 17 an inflated "riders past promise" count that would have mis-ranked the worry-order.
- **What would flip it:** evidence that the **timetable** is what's stale and the app's promise is right. For example, if TRIP_018's bus had actually departed at 07:01. The pings rule that out today: V-03 first moved at 07:20:23 and passed 2 % of the route at 07:21:02.

## D4 – Refuse "drop operator 7"; keep V-09 and tag it "operator 7 (onboarding)"

- **Rule:** Every operator's vehicles go through the same DQ rules and verdicts. Operator 7 is only *tagged*.
- **Breaks on:** **V-09 / TRIP_019**. If an onboarding fleet's telemetry is systematically bad in a way our DQ checks don't catch, we could push a wrong number to its riders. We keep the rule because V-09's data passes every check (0 quarantined, lag 1–4 s, +1.0 min vs timetable at 07:45). Dropping it would make its 6 riders (3 still waiting at 07:45) invisible on a morning it runs late.
- **Cost:** the ops dashboard and our table disagree on Route 21's trip count. The analytics team bears that reconciliation. Riders bear nothing.
- **What would flip it:** evidence that operator-7 devices fail in ways our checks miss, e.g. a vendor note that their clocks are unsynced. Then we'd show NO_VERDICT for their trips instead of hiding them.

## D5 – Refuse "report Route 12 as on-time"; report the real delay

- **Rule:** No figure is ever overridden to match a commitment.
- **Result:** Route 12 / TRIP_015 left Mulund 10.7 min late and has held +10.0 min (±0.1) on clean data. Verdict: **PUSH_LATE 9 min**.
- **Breaks on:** the contractual review for Route 12 will see a 10-minute late run that the dashboard shows as on time. The two outputs disagree, and someone will ask why.
- **Cost:** Cityflo's commercial team bears the cost: an awkward review conversation. The alternative cost lands on 7 waiting riders, who would get no warning about a real 10-min delay. That is exactly the "confidently wrong number" Priya said can't happen again.
- **What would flip it:** nothing in the data. This is an integrity line, not a threshold.

## D10 – PUSH_LATE at ≥ 5 min behind timetable, stable for the last 3 min, last ping < 3 min old, n floored

- **Rule:** REQ-V-4 (6). History (Jun 15–16) peaks at 2.4 min off the timetable, so 5 min is about twice the worst normal value.
- **Breaks on:** **Route 12 / TRIP_015**. The bus is +10.0 min, but the minimum in the 3-min window floors to **9**. Riders are told 9 when the truth is ~10.
- **Cost:** riders arrive at the stop ~1 min early and wait about a minute. That's the deliberate direction of error: an understated delay costs a rider a minute, while an overstated one makes them miss the bus.
- **What would flip it:** a history with real mid-route congestion swings. Then 5 min would sit inside normal noise and the threshold would need a per-route band.

## D11 – Dark = no ping for ≥ 3 min during an active trip

- **Breaks on:** **TRIP_016 (Route 14, V-04)**. The rule marks it dark from 06:59:57, 3 min after its last received ping (06:56:57), and at 07:45 it has been dark 48 min. The 145 pings that arrived 08:27–09:14 show the device was recording normally every ~20 s the whole time, and the bus was on time. So the rule fires on a bus that was running fine: what went dark was the upload, not the bus. We keep the rule because nothing visible at 07:45 tells a buffering tracker apart from a dead bus, and in Jun 15–16 history no trip ever went more than 40 s between pings (99th percentile 23 s), so the rule doesn't fire on normal mornings.
- **Cost:** a needless call, borne by the depot. Catching a dark bus 3 min in, rather than 10, saves riders up to 7 min of not knowing.
- **What would flip it:** a 4th morning showing routine 3–5 min dropouts on a route. Then make the threshold per-route.

## D12 – Not departed = > start + 10 min with < 2 % of the route covered → CALL_DRIVER

- **Breaks on:** **Route 11 / TRIP_014 (V-06)** fires correctly (59 min at origin, pings live). But a bus that merely leaves 11 min late would also get a call rather than a push. The rule can't tell "late out of the depot" from "not coming".
- **Cost:** one extra call to the depot. The alternative, `PUSH_LATE 59`, could be a confident number for a bus that may never arrive, borne by 8 riders (4 already past their ETA at 07:45).
- **What would flip it:** the driver confirming a departure time. Then the trip falls through to the normal delay rules.

## D13 – ≥ 5 min early (stable) → CALL_DRIVER ("hold at next stop")

- **Breaks on:** **Route 17 / TRIP_017** was 8.2 min early at its last ping. Today that's moot (it's dark, rule 2). On a route padded at the end, an early bus near the terminus harms nobody, yet we'd still call.
- **Cost:** riders downstream of an early bus miss it entirely, which is worse than a late bus. A needless call costs the depot one call.
- **What would flip it:** no riders booked at stops ahead of the bus. Then early running harms no one and the call can be skipped.

## D14 – Both dark buses → CALL_DRIVER; Route 14 flagged as the least-confident call

- **Route 17 / TRIP_017:** slowed from ~25 to ~4 km/h at 71 % of the route, then silent from 07:27:40 (17 min at 07:45). 6 riders waiting, 3 past their timetable ETA. Silence after a slowdown is the breakdown/incident signature.
- **Route 14 / TRIP_016:** last visible ping 06:56:54 at 22 % of the route, on time; silent for 48 min; 9 waiting, 6 past ETA. **Breaks on:** the delayed pings that arrived after 07:45 show this bus was on time all along, so the call was unnecessary. We keep it because at 07:45 nothing distinguishes this from a broken-down bus, and 6 riders were past their ETA with no information.
- **Cost:** for Route 14, one unnecessary call to the depot. A HOLD that turned out wrong would have been paid for by 6 stranded riders.
- **What would flip it:** for Route 14, a tracking-system signal that V-04's uploads are backlogged (the device is alive but buffering). Then NO_VERDICT plus a tracking-team ticket is the better line.

## D15 – Route verdict = most severe trip verdict; every trip listed in the note

- **Breaks on:** **Route 21 at 07:45**. The route row says `HOLD` (both trips are on time), but TRIP_018's riders were shown ETAs 19 min early, and two of them are still waiting: **R-1067 at S-2105** (told 07:32, timetable 07:51) and **R-1210 at S-2106** (told 07:41, timetable 08:00). They need an ETA resend now, and that action exists only in the note. A reader scanning the verdict column sees "do nothing". We keep the rule because the brief's table is one row per route, and the alternative, a route-wide push, would hit TRIP_019's 6 correctly-promised riders.
- **Cost:** a slower push for the second trip's riders. Ops still sees it, because the note names it.
- **What would flip it:** a board that supports one row per trip. Then it should show trips, not routes.

## D16 – Precedence: operational problems (CALL_DRIVER) before data-quality doubt (NO_VERDICT)

- **Breaks on:** a bus that is dark *and* has ≥ 30 % of its pings quarantined gets CALL_DRIVER, though the darkness may itself be a data artefact. On TRIP_017 the dark rule also hides that the bus was 8.2 min early. That's harmless here, since both lead to the same call.
- **Cost:** occasionally calling about a bus that's fine, but whose tracker is broken. The depot bears it.
- **What would flip it:** depot pushback on calls that turn out to be data issues. Then put NO_VERDICT above "dark".

## D17 – Worry-order: riders past ETA still waiting ↓ → problem duration ↓ → severity ↓; distinct riders per trip

- **Result at 07:45:** **14 → 11 → 17 → 12 → 9 → 21.**
  - Route 14: 6 riders past ETA, dark 48 min.
  - Route 11: 4 riders past ETA, 59 min at origin.
  - Route 17: 3 riders past ETA, dark 17 min.
  - Route 12: 1 rider past ETA, +10 min.
  - Routes 9 and 21: 0.
- **Note:** this differs from the 11 → 17 → 14 order I first suggested. That order was based on inflated Route 17 counts (the bad promises, D9-bis) and on judgement, not a rule. Your rule ranks by riders affected, and puts Route 14 first.
- **Breaks on:** **Route 14** ranks first *because* we don't know where the bus is. Its 6 "past ETA" riders are counted against the last known position (22 %), and the hindsight data shows the bus actually served them on time. The ranking rewards uncertainty. We keep it because at 07:45 those 6 riders really are unaccounted for, and one phone call resolves it fastest.
- **Cost:** Priya's first call of the morning may go to a bus that turns out fine, while Route 11 (definitely not moving, 59 min) waits a few minutes. Route 11's 4 past-ETA riders bear that.
- **What would flip it:** any position update from V-04. Route 14 would drop to 0 past-ETA riders and Route 11 would move to first.

## D18 – Deliver as the public GitHub repo `ShaanVeer21/cityflo-lateness`

- **Rule:** The repo carries code, spec, decision record, ledger, tests and the synthetic raw data (pinned by the manifest and `.gitattributes` so it re-runs byte-identically). `resume.pdf`, `.venv/` and `out/` are gitignored.
- **Breaks on:** the bundle's `HANDOFF.md`/`BRIEF.md` are Cityflo's take-home text and become publicly visible next to the solution.
- **Cost:** a later candidate could find a worked answer. Cityflo bears that. The brief says the identifiers are synthetic and gives no confidentiality instruction.
- **What would flip it:** Cityflo asking for private submissions. Then make the repo private and add the reviewers.

## D19 – 10 h timebox; record actual time; "what I'd do next"

- See *Time spent and what I'd do next* at the top. The session timestamps (≈1 h 40 min) and the candidate's estimate (~8 h) are both recorded, not merged.

## D20 – Live-round readiness

- **Rule:** One command for any data folder, as-of and clock. Every threshold is in `pipeline/config.py`. A one-page `RUNBOOK.md`. The CLI prints UTF-8 on a default Windows console (route names contain "→"; this crashed once during the build and was fixed).
- **Breaks on:** a 4th-morning file with a new column or a renamed header. The strict header check (REQ-STK-3) stops the build, and that has to be handled live.
- **What would flip it:** a new constraint that isn't a threshold (e.g. "rank by revenue at risk"). That needs a code change in `verdict.route_table`, not config.
