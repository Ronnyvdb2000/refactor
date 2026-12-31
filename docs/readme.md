# Documentatie refactor

Zie de [hoofdhandleiding](../readme.md) voor installatie en dataflow.

## Startpunten

- [Gedateerde productiestatus en openstaande acceptatiecriteria](EVALUATION.md)
- [Productiecontrole en bronherstel van 22 december](production_review_20261222.md)
- [Dependencyprofielen en versiebeheer](dependencies.md)
- [R2-opruiming: vast retentiebewijs en actuele metadatatijd](cleanup_time_boundary.md)
- [Centrale pipelinebediening](pipeline_control.md)
- [Pipelinecontract](pipeline_contract.md)
- [Broncyclus: diagnose en eerste correcties op 18 december](source_cycle_recovery_20261218.md)
- [Hoogland dagelijks hervatten na een providerpauze](hoogland_daily_resume.md)
- [Workflowplanning](workflow_planning.md)
- [Featurebouw en modelvervolging](feature_pipeline.md)
- [Herstel van sel_par](sel_par_recovery.md)
- [Modelinvoer en dekkingscontroles](model_inputs.md)
- [Indeling van modelmodules en regressiecontroles](model_modules.md)
- [Kwaliteitscontrole vóór modelpublicatie](model_publication.md)
- [Paperproeven](paper_trial.md)
- [Centraal dashboard](central_dashboard.md)
- [Samenhangende stabiliteitscontrole en vaste bevindingenlijst](stability_audit_20261217.md)
- [Dashboardrapporten ophalen](dashboard_artifact_sync.md)

## Handleidingen en technische referenties

Dit is een navigatie-indeling, geen bevestiging dat iedere beschrijving overeenkomt met de huidige productie. Controleer bij uitvoering de code, workflow en vermelde peildatum.

- [backtest_r2_storage.md](backtest_r2_storage.md)
- [catboost.md](catboost.md)
- [combiners.md](combiners.md)
- [elastic_net.md](elastic_net.md)
- [europe_ml_comparison.md](europe_ml_comparison.md)
- [europe_parameter_backtest.md](europe_parameter_backtest.md)
- [extra_trees.md](extra_trees.md)
- [factor_evaluation.md](factor_evaluation.md)
- [filter_ab.md](filter_ab.md)
- [maintenance.md](maintenance.md)
- [missing_quotes.md](missing_quotes.md)
- [ml_portfolio_backtest.md](ml_portfolio_backtest.md)
- [model_evaluation.md](model_evaluation.md)
- [model_training_handoff.md](model_training_handoff.md)
- [opslag_integriteit.md](opslag_integriteit.md)
- [parameter_backtest.md](parameter_backtest.md)
- [parameter_cards.md](parameter_cards.md)
- [pipeline_routes.json](pipeline_routes.json)
- [project_postgres_runner.md](project_postgres_runner.md)
- [project_r2_migration.md](project_r2_migration.md)
- [project_r2_workflow_inventory.md](project_r2_workflow_inventory.md)
- [quantify_principles.md](quantify_principles.md)
- [research_followup.md](research_followup.md)
- [research_r2_tables.md](research_r2_tables.md)
- [scantempo.md](scantempo.md)
- [sel_par.md](sel_par.md)
- [shared_definitions.md](shared_definitions.md)
- [source_bot_progress.md](source_bot_progress.md)
- [source_cycle_release.md](source_cycle_release.md)
- [ticker_correcties_00mail.md](ticker_correcties_00mail.md)
- [tradingagents.md](tradingagents.md)
- [weekly.md](weekly.md)
- [workflow_consolidation.md](workflow_consolidation.md)
- [xgboost_evaluation.md](xgboost_evaluation.md)

## Historische rapporten en inventarissen

Deze bestanden leggen een controle of uitvoering op een bepaalde datum vast. Ze zijn geen actuele instructies of bewijs dat een probleem vandaag nog bestaat. Ze blijven op hun bestaande pad staan, zodat verwijzingen en uitvoeringsbewijs behouden blijven.

- [EVALUATION_history_20261204_13.md](EVALUATION_history_20261204_13.md)
- [paper_follow_reuse_20261212.md](paper_follow_reuse_20261212.md)
- [pipeline_progression_20261212.md](pipeline_progression_20261212.md)
- [project_r2_acceptance_20261203.md](project_r2_acceptance_20261203.md)
- [project_r2_bootstrap_report_20261130.md](project_r2_bootstrap_report_20261130.md)
- [project_r2_cleanup_report_20261201.md](project_r2_cleanup_report_20261201.md)
- [project_r2_compaction_report_20261130.md](project_r2_compaction_report_20261130.md)
- [project_r2_complete_inventory_20261205.json](project_r2_complete_inventory_20261205.json)
- [project_r2_complete_inventory_20261205.md](project_r2_complete_inventory_20261205.md)
- [project_r2_cutover_rehearsal_20261203.md](project_r2_cutover_rehearsal_20261203.md)
- [project_r2_daily_routes_20261201.md](project_r2_daily_routes_20261201.md)
- [project_r2_daily_source_publication_20261212.md](project_r2_daily_source_publication_20261212.md)
- [project_r2_equivalence_report_20261130.md](project_r2_equivalence_report_20261130.md)
- [project_r2_extended_model_report_20261130.md](project_r2_extended_model_report_20261130.md)
- [project_r2_paper_probe_report_20261201.md](project_r2_paper_probe_report_20261201.md)
- [project_r2_paper_route_20261130.md](project_r2_paper_route_20261130.md)
- [project_r2_phase1_20261129.md](project_r2_phase1_20261129.md)
- [project_r2_privilege_recovery_20261203.md](project_r2_privilege_recovery_20261203.md)
- [project_r2_production_cutover_20261203.md](project_r2_production_cutover_20261203.md)
- [project_r2_production_measurements_20261213.md](project_r2_production_measurements_20261213.md)
- [project_r2_queue_optimization_20261205.md](project_r2_queue_optimization_20261205.md)
- [project_r2_remaining_acceptance_20261204.md](project_r2_remaining_acceptance_20261204.md)
- [project_r2_runtime_report_20261130.md](project_r2_runtime_report_20261130.md)
- [project_r2_source_report_20261203.md](project_r2_source_report_20261203.md)
- [project_r2_workflow_acceptance_20261201.md](project_r2_workflow_acceptance_20261201.md)
- [project_r2_writer_followup_20261212.md](project_r2_writer_followup_20261212.md)
- [r2_migration_status_20261129.md](r2_migration_status_20261129.md)
- [r2_replay_verification_20261212.md](r2_replay_verification_20261212.md)
- [research_r2_cutover_20261129.md](research_r2_cutover_20261129.md)
- [sel_par_recovery_20261203.md](sel_par_recovery_20261203.md)

## Afzonderlijke botcontroles

De [controlerapporten](controles/) beschrijven bevindingen op hun eigen controledatum; ook een rapport zonder datum in de bestandsnaam kan historisch zijn. Gebruik voor de huidige productiestatus de centrale evaluatie en recent uitvoeringsbewijs.

## Omvang en onderhoud

Inventaris van 16 december 2026: 77 bestanden direct onder `docs/`, 111 inclusief submappen. Dit omvat naast Markdown ook JSON-inventarissen en routegegevens. Er zijn 112 workflowbestanden en 20 requirementsbestanden in de hoofdmap: 19 `requirements-*.txt` plus `requirements.txt`.

Aantallen zijn een momentopname. Tel bij een volgende controle de bestanden opnieuw; behandel een historische inventaris niet als actuele waarheid. Verwijder technische referenties of rapporten pas na controle van inkomende links en gebruik door scripts/tests. Dependencyprofielen zijn toegelicht in [dependencybeheer](dependencies.md).
