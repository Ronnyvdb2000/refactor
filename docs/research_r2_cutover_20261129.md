# Backtest R2 cutover — 2026-11-29

PR: https://github.com/Ronnyvdb2000/refactor/pull/29

All three research tables are stored in the private R2 bucket `refactor-backtests`.
The GitHub backtest and evaluation workflows now restore native PostgreSQL on the runner,
route research queries there, and publish committed changes to R2.

| Table | Preserved rows |
| --- | ---: |
| research_backtests | 45 |
| research_backtest_cache | 85,228 |
| research_backtest_notices | 43 |

Verification:
- Full archive and native PostgreSQL restore: run 46258601583.
- 14 pure/native storage tests and repository workflow checks passed.
- Full frozen portfolio reports from Supabase and R2 were identical:
  run 46259852674, source `a_par_10d:46069327922`, 1,980 cached tickers,
  34,900 input rows and 36,483 metadata rows.
- Source tables were compared again under locks, then dropped without CASCADE.
- Cutover and post-deletion normal-reader verification: run 46260602740.

Supabase database size before: 1,376,414,867 bytes.
Supabase database size after: 623,840,403 bytes.
Freed: 752,574,464 bytes (about 753 MB).
All three source table names resolve to NULL after deletion.

The remaining database is still about 124 MB above the 500 MB Free-plan quota.
This migration does not remove selection, training or live-scoring data.
The migration request is paused after successful completion.
