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
