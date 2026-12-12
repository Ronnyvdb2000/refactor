# Daily BeursSignalen and Hoogland publication

PR #79 was merged as `7d92fcdf1ef48e75ee21123e2c5c1b5e1e36e953`.
The daily x-list routes for BeursSignalen and Hoogland now use three jobs:

| Stage | Shared R2 writer | Work |
| --- | --- | --- |
| Prepare | No | Original live engine, Yahoo analysis/backoff, ranking and report construction |
| Publish | Yes | Restore latest durable head, check current inputs and atomically publish a bounded batch |
| Report | No | Deliver reports only after matching durable acknowledgement |

Only preparation uses the Yahoo daily lane. The original source scan algorithms,
market timing, backend selector, dependencies and notification configuration are
retained. The weekly/full resumable source-bot routes are unchanged.

## Publication checks

The prepared artifact is bound to the code SHA, run, attempt and bot. It contains
a digest, UTC preparation interval, source configuration, active ticker universe,
corporate-event policy, selections and reports. Publication checks these again
against current files and the current UTC day. Six-hour age and same-day limits
prevent yesterday's prepared observations becoming today's scan.

Selections must still belong to an active exchange/ticker, use the expected
strategy, have a valid positive price and satisfy the publication-size bound.
The original quote-date and other provider-quality checks remain in the engines.
The source's actual signal date is retained; no observation is backdated.

Publication executes in the existing fenced R2 runtime on the latest head. All
selections share one transaction. A conflicting immutable existing snapshot
rejects the whole batch. Identical repeats insert nothing. A receipt is written
only after the durable commit has acknowledged success. Reports require the
matching receipt; email and Telegram secrets are available only to reporting.
No historical rows, scoring markers or paper protocols are removed or reset.

## Incomplete scans and the next day

The engines previously retained valid selections gathered before a scan error.
Preparation captures those rows and records the error. Publication can retain
that valid partial batch, and reporting still fails the workflow as incomplete.
This preserves evidence without declaring a failed scan successful. Nonfatal
data limitations remain explicitly incomplete in the prepared result and receipt,
while retaining the engines' existing warning-versus-error behavior.

The central planner does not automatically retry only failed jobs in these two
split workflows. Such a retry could reuse an old successful preparation or
publication job and cannot safely repeat uncertain delivery. Their failed runs
remain visible for diagnosis. A later normal daily time slot starts a new scan
with current observations. An active old run still prevents a duplicate start.
This is a new daily scan, not a reconstruction or silent completion of yesterday.
Directed recovery of an incomplete historical day remains a separate reviewed
action; its existing scoring markers stay intact.

## Verification

Native PostgreSQL 17 tests cover both bots: real restricted-role R2 publication,
repeat publication without duplicate rows, fresh recovery, atomic rollback on
conflicts and absence of an acknowledgement after failed publication. Other tests
cover changed configuration/universe/policy, expiry, attempt isolation, reporting
before acknowledgement, partial failures and next-day planner behavior.

Production blocking-time reductions remain unverified until normal production
runs use these routes. Compare writer-job start/end separately from runtime lease
seconds. The previous baselines were 1094.624 lease seconds for BeursSignalen and
904.519 for Hoogland. No additional production scans were dispatched for this
change. The new combi production timing also remains unverified.
