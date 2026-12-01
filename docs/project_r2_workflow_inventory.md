# R2-workflowcontrole

Statische controle; dit rapport geeft geen productieacceptatie.

| Workflow | Job | Route | Rechtstreeks databasecontact |
|---|---|---|---|
| a__meta_model_production.yml | run | supabase_or_unprepared_database_route | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| a__meta_model_production.yml | run-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| a__parameter_model_production.yml | run-par-model | supabase_or_unprepared_database_route | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| a__parameter_model_production.yml | run-par-model-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| a_meta_labeling_classifier.yml | classifier | supabase_or_unprepared_database_route | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| a_meta_labeling_classifier.yml | classifier-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| a_meta_model.yml | run | supabase_or_unprepared_database_route | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| a_meta_model.yml | run-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| a_trade.yml | beste-signaal | supabase_or_unprepared_database_route | — |
| a_trade.yml | beste-signaal-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| a_trade_combi.yml | bot-combi-volatiel | supabase_or_unprepared_database_route | — |
| a_trade_q.yml | vers-signaal | supabase_or_unprepared_database_route | — |
| a_trade_q.yml | vers-signaal-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| a_voorl.yml | analyse-forward-returns | supabase_or_unprepared_database_route | — |
| analyse_correlatie_parameters.yml | analyse | supabase_or_unprepared_database_route | — |
| analyse_correlaties_weeklytop.yml | correlatie-analyse | supabase_or_unprepared_database_route | — |
| analyse_forward_correlaties.yml | forward-correlatie-analyse | supabase_or_unprepared_database_route | — |
| analyse_parameter_ic.yml | analyse-ic | supabase_or_unprepared_database_route | — |
| backfill.yml | backfill | supabase_or_unprepared_database_route | — |
| backfill_rank_kolommen.yml | backfill-rank-kolommen | supabase_or_unprepared_database_route | — |
| backtest_archive.yml | backup | supabase_or_unprepared_database_route | maintenance.archive_backtest_duplicates |
| backtest_diagnostic.yml | diagnostic | supabase_or_unprepared_database_route | analyses.paper_trial, common.research_r2, maintenance.migrate_research_tables |
| backtest_elastic_net.yml | comparison | supabase_or_unprepared_database_route | analyses.paper_trial, common.research_r2, maintenance.migrate_research_tables |
| backtest_europe.yml | europe | supabase_or_unprepared_database_route | analyses.paper_trial, common.research_r2, maintenance.migrate_research_tables |
| backtest_europe_horizons.yml | comparison | supabase_or_unprepared_database_route | analyses.paper_trial, common.research_r2, maintenance.migrate_research_tables |
| backtest_europe_ml.yml | comparison | supabase_or_unprepared_database_route | analyses.paper_trial, common.research_r2, maintenance.migrate_research_tables |
| backtest_extra_trees.yml | comparison | supabase_or_unprepared_database_route | analyses.paper_trial, common.research_r2, maintenance.migrate_research_tables |
| backtest_ml.yml | comparison | supabase_or_unprepared_database_route | analyses.paper_trial, common.research_r2, maintenance.migrate_research_tables |
| backtest_parameter.yml | backtest | supabase_or_unprepared_database_route | analyses.paper_trial, common.research_r2, maintenance.migrate_research_tables |
| backtest_storage.yml | migrate | supabase_or_unprepared_database_route | maintenance.migrate_backtest_storage |
| catboostV1_gecontroleerd.yml | evaluate | supabase_or_unprepared_database_route | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| evaluate_models.yml | evaluate | supabase_or_unprepared_database_route | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| evaluate_xgboost.yml | evaluate | supabase_or_unprepared_database_route | — |
| factor_evaluation.yml | evaluate | supabase_or_unprepared_database_route | common.research_r2 |
| filter_ab.yml | observe | supabase_or_unprepared_database_route | analyses.paper_trial |
| lightgbmV2_gecontroleerd.yml | proefrun | supabase_or_unprepared_database_route | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| model_archive_checks.yml | test | manual_review_required | — |
| model_layout_checks.yml | offline-model-checks | manual_review_required | — |
| paper_trial.yml | paper | supabase_or_unprepared_database_route | analyses.paper_trial, analyses.paper_trial_legacy |
| paper_trial.yml | paper-r2 | prepared_r2_route_requires_runtime_proof | analyses.paper_trial, analyses.paper_trial_legacy, common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| project_cutover_readiness.yml | inspect | supabase_or_unprepared_database_route | common.project_checkpoint, common.research_r2 |
| project_r2_bootstrap_probe.yml | verify | r2_runner_route_requires_review | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| project_r2_equivalence.yml | verify | supabase_or_unprepared_database_route | common.project_checkpoint, common.research_r2 |
| project_r2_paper_probe.yml | verify | r2_runner_route_requires_review | analyses.paper_trial, analyses.paper_trial_legacy, common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2, maintenance.project_r2_paper_probe |
| project_r2_progress.yml | inspect | manual_review_required | — |
| project_r2_refresh_probe.yml | verify | r2_runner_route_requires_review | analyses.paper_trial, analyses.paper_trial_legacy, common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2, maintenance.project_r2_paper_probe |
| project_r2_runtime_probe.yml | verify | supabase_or_unprepared_database_route | common.project_checkpoint, common.research_r2, maintenance.project_r2_runtime_probe |
| project_r2_shadow.yml | verify | supabase_or_unprepared_database_route | — |
| project_r2_tests.yml | test | manual_review_required | — |
| r2_migration_batch.yml | migrate | supabase_or_unprepared_database_route | maintenance.migrate_backtest_storage, maintenance.run_backtest_storage_batch |
| r2_storage_probe.yml | copy-probe | supabase_or_unprepared_database_route | — |
| refresh_sel_par.yml | refresh | supabase_or_unprepared_database_route | — |
| refresh_sel_par.yml | refresh-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| research_checks.yml | offline | manual_review_required | — |
| research_evaluation.yml | evaluate | supabase_or_unprepared_database_route | — |
| research_r2_migration.yml | migrate | supabase_or_unprepared_database_route | — |
| research_r2_smoke.yml | smoke | supabase_or_unprepared_database_route | analyses.paper_trial, common.research_r2, maintenance.migrate_research_tables |
| research_r2_tests.yml | migrate | manual_review_required | — |
| research_simulation.yml | simulate | supabase_or_unprepared_database_route | — |
| run_00cs.yml | bot-00cs | supabase_or_unprepared_database_route | — |
| run_00cs.yml | bot-00cs-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_00db.yml | bot-00db | supabase_or_unprepared_database_route | — |
| run_00db.yml | bot-00db-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_00dm.yml | bot-00dm | supabase_or_unprepared_database_route | — |
| run_00dm.yml | bot-00dm-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_00fisher.yml | bot-01fisher | supabase_or_unprepared_database_route | — |
| run_00fisher.yml | bot-01fisher-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_00graham.yml | bot-01graham | supabase_or_unprepared_database_route | — |
| run_00graham.yml | bot-01graham-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_00greenblatt.yml | bot-00greenblatt | supabase_or_unprepared_database_route | — |
| run_00greenblatt.yml | bot-00greenblatt-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_00kr.yml | bot-00kr | supabase_or_unprepared_database_route | — |
| run_00kr.yml | bot-00kr-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_00mail.yml | run_trading_bot | manual_review_required | — |
| run_00mrEOD.yml | bot-00mr-eod | supabase_or_unprepared_database_route | — |
| run_00mrEOD.yml | bot-00mr-eod-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_00mrORB.yml | bot-00mr-orb | supabase_or_unprepared_database_route | — |
| run_00mrORB.yml | bot-00mr-orb-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_00ms.yml | bot-00ms | supabase_or_unprepared_database_route | — |
| run_00ms.yml | bot-00ms-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_00oshaughnessy.yml | bot-00oshaughnessy | supabase_or_unprepared_database_route | — |
| run_00oshaughnessy.yml | bot-00oshaughnessy-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_00supervar.yml | bot-00super-eu | supabase_or_unprepared_database_route | — |
| run_00supervar.yml | bot-00super-na | supabase_or_unprepared_database_route | — |
| run_00supervar.yml | bot-00super-eu-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_00supervar.yml | bot-00super-na-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_00ultmail.yml | run_trading_bot | manual_review_required | — |
| run_00ultxxxV2.yml | run_global | supabase_or_unprepared_database_route | — |
| run_00ultxxxV2.yml | run_global-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_00vcp.yml | bot-00vcp | supabase_or_unprepared_database_route | — |
| run_00vcp.yml | bot-00vcp-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_01beurssign.yml | bot-01beurssig | supabase_or_unprepared_database_route | — |
| run_01beurssign.yml | bot-01beurssig-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_01beurssignfull.yml | bot-01beurssig-full | supabase_or_unprepared_database_route | — |
| run_01beurssignfull.yml | bot-01beurssig-full-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_01cointr.yml | run-bot | supabase_or_unprepared_database_route | — |
| run_01cointr.yml | run-bot-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_01hoogl.yml | bot-01hoogl | supabase_or_unprepared_database_route | — |
| run_01hoogl.yml | bot-01hoogl-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_01hoogl_full.yml | bot-01hoogl-full | supabase_or_unprepared_database_route | — |
| run_01hoogl_full.yml | bot-01hoogl-full-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_01kasstr.yml | bot-01kasstr | supabase_or_unprepared_database_route | — |
| run_01kasstr.yml | bot-01kasstr-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_01marktsent.yml | bot-01marktsent | supabase_or_unprepared_database_route | — |
| run_01marktsent.yml | bot-01marktsent-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_01repititief.yml | seizoensbot | supabase_or_unprepared_database_route | — |
| run_01repititief.yml | seizoensbot-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_01volatieledipscan.yml | bot-01volhunter | supabase_or_unprepared_database_route | — |
| run_01volatieledipscan.yml | bot-01volhunter-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_02XLightGBM V2 Trading.yml | run-lightgbm | supabase_or_unprepared_database_route | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_02XLightGBM V2 Trading.yml | run-lightgbm-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_02xgboostV3.yml | train-and-update | supabase_or_unprepared_database_route | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_02xgboostV3.yml | train-and-update-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_02xgboostV4.yml | train-xgboostv4 | supabase_or_unprepared_database_route | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run_02xgboostV4.yml | train-xgboostv4-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| run__filtertickersmungerV2.yml | filter_tickers | supabase_or_unprepared_database_route | analyses.paper_trial |
| run_analyse_selecties.yml | analyse | supabase_or_unprepared_database_route | — |
| run_forward_returns.yml | bouw-forward-returns | supabase_or_unprepared_database_route | — |
| run_generieke_fundamentals.yml | bouw-generieke-fundamentals | supabase_or_unprepared_database_route | — |
| run_generieke_technicals.yml | bouw-generieke-technicals | supabase_or_unprepared_database_route | — |
| run_top_dist_sma50.yml | top-dist-sma50 | supabase_or_unprepared_database_route | — |
| score_xgboost.yml | score-selecties | supabase_or_unprepared_database_route | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| score_xgboost.yml | score-selecties-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| sel_par_recovery.yml | recover | supabase_or_unprepared_database_route | — |
| source_bot_controller.yml | resume | supabase_or_unprepared_database_route | — |
| source_bot_controller.yml | resume-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| source_bot_tests.yml | test | manual_review_required | — |
| tradingagentsbridge.yml | run-bridge | supabase_or_unprepared_database_route | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| vergelijk_meta_par_10d.yml | vergelijk | supabase_or_unprepared_database_route | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| vergelijk_meta_par_horizons.yml | vergelijk | supabase_or_unprepared_database_route | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| vergelijk_meta_par_horizons_diagnose.yml | vergelijk | supabase_or_unprepared_database_route | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| weekly_run.yml | report | supabase_or_unprepared_database_route | — |
| weekly_run.yml | report-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| weekly_run_x.yml | report-x | supabase_or_unprepared_database_route | — |
| weekly_run_x.yml | report-x-r2 | prepared_r2_route_requires_runtime_proof | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |
| xgboostV3_gecontroleerd.yml | proefrun | supabase_or_unprepared_database_route | common.project_checkpoint, common.project_compaction, common.project_runtime, common.research_r2 |

Dynamische imports en shell-wrappers vereisen uitvoeringsbewijs. Ook een voorbereide R2-route moet nog een volledige cyclus doorlopen.
