# R2 production measurements — 13 December 2026

The nightly feature/model/paper runs below completed on `921ddf6`, which includes
PRs #92 (row verification in replay DML) and #93 (one checkpoint readback).
Successful execution verifies compatibility, not a controlled speed comparison.
The inspected feature and scoring logs do not show checkpoint publication;
PR #93's production checkpoint transfer saving remains unmeasured.

| Task | Run | Writer lease (s) | Restore (s) | Application (s) |
| --- | --- | ---: | ---: | ---: |
| Feature publication | [49044286860](https://github.com/Ronnyvdb2000/refactor/actions/runs/49044286860) | 472.322 | 209.921 | 262.401 |
| XGBoost | [49046552718](https://github.com/Ronnyvdb2000/refactor/actions/runs/49046552718) | 196.933 | 162.916 | 34.017 |
| Meta | [49046552667](https://github.com/Ronnyvdb2000/refactor/actions/runs/49046552667) | 181.187 | 149.995 | 31.191 |
| Parameter | [49046552665](https://github.com/Ronnyvdb2000/refactor/actions/runs/49046552665) | 347.638 | 132.131 | 215.507 |

Times come from each job's runtime diagnostic, not queued workflow durations.
Feature preparation ran separately for 14m49s; its exclusive publication job
ran 9m21s including job setup/teardown. Total feature workflow to completion of
parameter report delivery was 40m48s (00:11:39–00:52:27 UTC).

Feature recovery replayed 1,552 changes in 173 transactions: history traversal
68.976s, forward replay 11.958s, total journal recovery 81.413s. The rest of the
209.921s restore includes checkpoint transfer/verification and runtime setup.
The prepared enrichment used 25 commits. These workloads differ from earlier
measurements, so no percentage speedup is inferred.

## Release and delivery limits

Source coverage was explicitly partial: `a_trade.yml@2026-12-12T19:15:00+00:00`
and `a_trade_q.yml@2026-12-12T19:20:00+00:00` were missing. The scorers retained
that warning. Parameter metrics were stored for 5/10/20/30/60d with run date
2026-12-11. A green run is not proof of complete current source coverage.

XGBoost logged successful Telegram delivery; the separate parameter reporting
job logged `Parameter report delivery confirmed`. No resend was dispatched.
[Model evaluation](https://github.com/Ronnyvdb2000/refactor/actions/runs/49048008601)
and [paper follow-up](https://github.com/Ronnyvdb2000/refactor/actions/runs/49048008446)
completed successfully on the same commit; no portfolio quality claim follows.

## Next diagnostic

The writer timing JSON now adds `restore_phases` for checkpoint download,
checkpoint restore/verification, capture installation, journal recovery, ANALYZE
and application-role configuration. Completed and failed phases are timed; phases
not reached are absent. Existing aggregate fields keep their meaning. These
subtotals exclude head/manifest/locale checks and miscellaneous setup/cleanup,
so they need not sum to the aggregate. They do not measure queue wait or job
setup. The journal's own history/replay metrics remain available separately.

This adds no recovery cache, changes no threshold, skips no verification and
moves no publication outside the writer lease. Next normal production runs
should identify the largest measured restore phase before choosing another
performance change.
