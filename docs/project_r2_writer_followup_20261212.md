# R2 writer follow-up — 12 December 2026

PR #78 merged as `eb0f41c21311c3e318ee945166dbaaf41e04fb29`.
The latest 100 Actions runs inspected after this merge contained no production
combi run on that commit. Its reduced production blocking time is **unverified**.
No duplicate run was dispatched. Paper v3 and the blocked v1 scoring markers
were not changed.

## Observed costs

All timestamps below are UTC; lease times come from the runtime diagnostic,
not from the duration of a queued workflow.

| Workflow / run | Lease held | Restore | Application including checkpoint | Evidence |
| --- | ---: | ---: | ---: | --- |
| Old combi / 48881496359 | 2396.681 s | 103.295 s | 2293.386 s | job 150324139420 |
| sel_par / 48913707274 | 1105.890 s | 97.183 s | 1008.707 s | job 150440772731 |
| BeursSignalen / 48929423731 | 1094.624 s | 158.780 s | 935.844 s | job 150487792656 |
| Hoogland / 48922129197 | 904.519 s | 128.518 s | 776.001 s | job 150463699062 |

The sel_par seed took 403.232 seconds, touched 42,724 canonical ticker/day
rows, and processed 64,334 strategy rows. The runner confirmed 155,144 journal
changes across the entire application, then spent 170.890 seconds publishing a
verified checkpoint. Recovery before the application was only 1,334 changes /
10.250 seconds; the checkpoint was triggered by newly published changes.

The run failed its release check: only 3/174 recent technical snapshots were
usable. Committed work was retained, checkpoint publication succeeded, and no
valid scoring input was released. Preserve this quality gate.

## Implemented

The R2 seed uses the existing explicit SQL mapping through change-only DML CTEs.
It retains cutoff, schema, advisory-lock, source-denominator and completed-day
checks. It neither replaces a production SQL function nor changes a schema.
Identical historical rows are skipped, including rows with enriched strategy
snapshots. Source changes still update their mapped fields; entry-price changes
retain the existing label invalidation behavior. The caller retains its scoring
marker preservation and final release checks. Row counts distinguish actual
changes from the number of canonical rows represented.

Checkpoint `inspect` now reports a due/not-due plan, including reasons and
observed workloads. It cannot unexpectedly compact a large journal. Explicit
checkpoint mode and automatic production thresholds remain unchanged pending
fresh measurements after the write reduction.

## Validation and remaining work

Native PostgreSQL 17 tests cover repeat seeds (zero selection/strategy updates),
late additions, entry-price corrections, preserved technical enrichment and
actual forward dates, plus the restricted R2 commit and fresh recovery path.

Next verify one normal combi production run: compare the full writer-job
interval and the lease interval separately, confirm acknowledged publication,
and inspect reporting after release of the writer group. Do not start a second
run or reset scoring markers to obtain this evidence.

BeursSignalen and Hoogland remain long writers. Their preparation/publication
split requires preserving resumable source progress, immutable provenance,
current-head checks and exclusive publication. Those migrations are not part
of this seed change. Re-measure sel_par and checkpoint frequency before tuning
budgets or changing checkpoint scheduling; no historical rows may be discarded.

## Prepared enrichment transaction sizing

Fresh successful run `48961681725` held the writer for 558.571 seconds, including
200.338 seconds restore and 358.233 seconds application time. Its prepared
enrichment processed 1,505 tickers in 76 commits: commits cost 284.981 seconds,
calculation 6.926 seconds and SQL 2.161 seconds. Seed time was 10.725 seconds.
The feature gate released 185/196 latest-date tickers (94.4%).

The prepared-only ticker cap is now 100 instead of 20. The existing 200-row and
15-second flush triggers remain unchanged, as do per-ticker savepoints, final
flush, error handling, acknowledgement requirements and the exclusive writer.
The unprepared provider route still commits each ticker. Dense history still
flushes at the row bound instead of waiting for 100 tickers. A crash can discard
only unacknowledged work, which the next plan selects again; no stored history
is removed. Model definitions and paper protocol hashes are unchanged.

A fixed-clock, 1,505-ticker/single-row workload goes from 76 commits to 16.
This is a test workload, not a production speedup measurement; real history can
reach the row or time bound earlier. Native R2 recovery now exercises 100
confirmed rows, an isolated duplicate-key ticker failure and a subsequent
unacknowledged row lost on connection close. The next valid production refresh
must provide the actual commit count and blocking time; no duplicate model
scoring is needed for this change.


## Journal-only checkpoint planning

The checkpoint workflow now defaults to `plan`. A separate job reads the
current head and immutable transaction metadata without PostgreSQL, a writer
lease or `project-r2-writer` concurrency. It counts inline changes or the
verified transaction's declared batch count without hydrating large values.
The report is advisory: actual batch contents, replay time and database health
are not verified by this route. Below the volume threshold, a nonempty journal
with an enabled recovery-time limit reports `requires_recovery_measurement`,
not `not_due`. No replay-time estimate is invented from download duration.

The planner validates each sequence/checkpoint link, transaction identity and
payload shape, then rereads the head and ETag. Movement reports `stale` and fails
without a current recommendation. Publication must always restore and recheck
the actual current head under the existing exclusive writer. Explicit
`checkpoint` and database-health `inspect` retain that protected route; no
threshold, historical row or scoring marker changes.

The earlier health inspection `48941022178` failed before Dec 11 feature inputs
were ready; it was not a checkpoint-publication failure. Its 159.453-second
lease was mostly restore (156.065 seconds). The subsequent successful feature,
model and paper chain supersedes that old quality result. A new journal-only
production plan still needs separate verification after deployment; it cannot
stand in for a database health check.
