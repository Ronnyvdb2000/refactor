# R2 production verification — 4 December 2026

The production backend remains `r2`. A green test or a queued job does not
constitute completion of a model's production calculation.

## Confirmed execution evidence

| Component | Evidence | Result |
| --- | --- | --- |
| Feature release | [47217406244](https://github.com/Ronnyvdb2000/refactor/actions/runs/47217406244) | Released selections through 2 December with explicit partial source coverage. |
| XGBoost scoring | [47229964490](https://github.com/Ronnyvdb2000/refactor/actions/runs/47229964490) | 282 instruments; 846 scores durably stored across 10d/30d/60d; Telegram and email confirmed. |
| Model evaluation | [47238755531, attempt 2](https://github.com/Ronnyvdb2000/refactor/actions/runs/47238755531/attempts/2) | Successful R2 execution; 21,984 scores, 176 cohorts, 140 complete cohorts, 0 comparisons; 20 bps cost scenario. |
| Real paper cycle | [47173368161](https://github.com/Ronnyvdb2000/refactor/actions/runs/47173368161) | `paper-r2` succeeded; Supabase job skipped. Scientific output remains `insufficient_history`; v1 also reports missing quotes for DV. No invented NAV or profitability claim. |
| Native storage tests | [47271844476](https://github.com/Ronnyvdb2000/refactor/actions/runs/47271844476) | 211 tests passed with PostgreSQL 17, including restore/replay and planner statistics. |
| Repository CI | [47271844114](https://github.com/Ronnyvdb2000/refactor/actions/runs/47271844114) | Succeeded on the production branch. |

## Outstanding production evidence

- [Five model checks](https://github.com/Ronnyvdb2000/refactor/actions/runs/47270301927): controlled LightGBM, controlled XGBoost, 10d comparison, all-horizon comparison and diagnosis. Inspect each scientific report; an executed check may legitimately report `WAIT_DATA`.
- [Parameter recovery and meta-input audit](https://github.com/Ronnyvdb2000/refactor/actions/runs/47271711350): restricted to the cancelled parameter attempt `47229964519` for 2 December. The recovery preserves its previous registration in an audit record and refuses to reset if picks, metrics or an archive from that attempt exist. It does not generally bypass `score_once`.
- Meta-model: the previous run rejected 198/317 complete snapshots (62.5%, minimum 80%). The input audit reports missing features by strategy and raw source score availability. Missing bot scores must not be fabricated or silently imputed.

The parameter retry `47268813914` restored all 2,044 journal transactions but
correctly stopped on the unresolved registration. It checked out `e4a8474`;
rerunning it alone cannot test later query/runtime corrections. The targeted
recovery is a new execution using those corrections.

After parameter recovery, model comparisons and the paper portfolio still
require their normal data/history checks. R2 execution proof is separate from
research validity or investment performance.
