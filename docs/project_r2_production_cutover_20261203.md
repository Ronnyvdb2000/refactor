# R2-productie geactiveerd — 3 december 2026

[Productie-omschakeling 47170397564](https://github.com/Ronnyvdb2000/refactor/actions/runs/47170397564)
is geslaagd. Artifact: `15758108475`; status: `r2_production_activated`.
De actie voltooide op 3 december om 19:24 Belgische tijd. De bevestigde
configuratie staat op `backend=r2`, `namespace=project/v1` en
`production_activation=approved` (commit `ac824bc42e0584491acd396aeb3407a991ca1fd2`).

Alle 36 tabellen en 367.748 rijen zijn gecontroleerd overgezet. De oude
schrijftaken zijn gepauzeerd en afgerond; de bron heeft een DML-fence op alle
36 tabellen. De laatste checkpointkopie en de voorbereide productie-runtime
zijn gecontroleerd vóór het aanpassen van de backend. Er zijn geen bronrijen
verwijderd en Supabase is niet gewist of uitgeschakeld.

De actuele R2-productiehead is geïnitialiseerd met checkpoint
`9efc8a1ff97de5ec51650c8731ad902b272239caaa7f9ee776f3e4a145b9eb70`.
De afzonderlijk geverifieerde originele eigenaars en rechten zijn bewaard onder
`project/v1/privileges/76/76b4c2e6675e807ccace39944fe13cfcd59765f3b29f01c823a449231d3b8332.json.gz`.
De private cutoverreceipt en workflowinventaris staan in R2; geen receipt staat
in het openbare Actions-artifact of dit document.

De gekoppelde R2-productieworkflows zijn hervat. De echte
[paper-run 47173368161](https://github.com/Ronnyvdb2000/refactor/actions/runs/47173368161)
heeft de R2-route geselecteerd en voert `paper-r2` uit; het Supabase-paperjob is
overgeslagen. Het [parametermodel 47173372427](https://github.com/Ronnyvdb2000/refactor/actions/runs/47173372427)
heeft eveneens R2 geselecteerd; zijn R2-job staat achter paper in de gedeelde
schrijverswachtrij. Deze registratie claimt nog geen voltooide resultaten van
die nieuwe dagelijkse productieruns of aanvaarding van beleggingsprestaties.

Na activering mag de bronfence niet blind worden verwijderd: terugschakelen
vereist behoud van alle inmiddels bevestigde R2-transacties. De bronkopie is
behouden; automatisch terugrollen van productiegegevens is niet uitgevoerd.

## Oude workflow opgeruimd

Na expliciete toestemming zijn uitsluitend de 77 oude mislukte runs van
`.github/workflows/tradingagents_workflow_addition.yml` verwijderd. Het bestand
was al weg; de verouderde workflowregistratie geeft nu HTTP 404. Andere
uitvoeringsgeschiedenis is behouden.
[Opruimrun 47170286313](https://github.com/Ronnyvdb2000/refactor/actions/runs/47170286313)
is geslaagd; artifact `15757142605` bevat het overzicht van de verwijderde runs.

## Niet hervatte handmatige Supabase-routes

Deze 31 workflows hebben geen gekoppelde productie-R2-route en blijven
gepauzeerd. Dit omvat oude proeven, historisch herstel en handmatige analyses.
Ze zijn niet als werkende R2-productietaken aangemerkt.

- `a_voorl.yml`
- `analyse_correlaties_weeklytop.yml`
- `backfill.yml`
- `backfill_rank_kolommen.yml`
- `backtest_archive.yml`
- `backtest_elastic_net.yml`
- `backtest_europe.yml`
- `backtest_europe_horizons.yml`
- `backtest_europe_ml.yml`
- `backtest_extra_trees.yml`
- `backtest_ml.yml`
- `backtest_parameter.yml`
- `backtest_storage.yml`
- `factor_evaluation.yml`
- `project_cutover_readiness.yml`
- `project_r2_cutover_probe.yml`
- `project_r2_equivalence.yml`
- `project_r2_paper_probe.yml`
- `project_r2_privilege_probe.yml`
- `project_r2_refresh_probe.yml`
- `project_r2_runtime_probe.yml`
- `project_r2_shadow.yml`
- `r2_migration_batch.yml`
- `r2_storage_probe.yml`
- `research_r2_migration.yml`
- `research_r2_smoke.yml`
- `run_forward_returns.yml`
- `run_generieke_fundamentals.yml`
- `run_generieke_technicals.yml`
- `run_top_dist_sma50.yml`
- `sel_par_recovery.yml`
