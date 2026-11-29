# R2 projectmigratie — fase 1 geverifieerd

Verificatierun: https://github.com/Ronnyvdb2000/refactor/actions/runs/46269115441
PR: https://github.com/Ronnyvdb2000/refactor/pull/30

Alle 31 public-projecttabellen zijn vanuit één consistente alleen-lezen
Supabase-snapshot naar R2 geëxporteerd, opnieuw gedownload en op een lege
PostgreSQL 17-runner hersteld. Alle 328.979 rijen zijn gecontroleerd met
volledige decimale inhoudshashes. Kolommen, defaults, constraints, indexes,
functies, triggers, RLS, policies en sequentiedefinities komen overeen.

Het gecomprimeerde pg_dump-bestand is 48.537.665 bytes (48,5 MB).
Het geverifieerde manifest heeft SHA-256:
`5f17783a8856ff73ec4fdbb65b5b1d5b3e3a67edec2cc439d94917a19274cda3`.
Het staat privé onder project/v1/manifests in de bestaande R2-bucket.
De bestaande backtestobjecten blijven onder hun afzonderlijke prefix.

12 opslagtests, inclusief native pg_dump/pg_restore en herstel van een mislukte
controle uit een bestaand immutable object, zijn geslaagd. De complete offline
repositorysuite is eveneens geslaagd. De pooler-regressie controleert dat
startupopties die worden genegeerd niet tot afgeronde floatvergelijkingen leiden:
precisie en UTC worden binnen de daadwerkelijke transactie ingesteld.

De bron is niet gewijzigd. Productiebackend blijft Supabase. Deze proef heeft
geen workflow naar R2 omgeschakeld en geen brontabellen verwijderd.
De eenmalige schaduwexport staat na voltooiing op pauze.

## Nog nodig vóór productie

De gedeelde connection factory en duurzame commits, alle workflowlezers en
-schrijvers, herstarts/conflicten, planning en R2-bewaarbeleid moeten nog worden
uitgewerkt en getest. De bron gebruikt ICU en-US met collationversie 153.121;
de standaard runner gebruikt libc. Het herstel van data en definities is bewezen,
maar dezelfde tekstsortering en dezelfde model/portefeuille-uitkomsten zijn in
deze fase niet bewezen. Dit is een expliciet criterium vóór omschakeling.
Supabase Auth/Storage en eventuele externe gebruikers vallen buiten deze
public-schema-kopie en moeten vóór een projectsluiting apart worden uitgesloten.

## Gecontroleerde rijen

| Tabel | Rijen |
| --- | ---: |
| evaluation_logs | 0 |
| meta_label_scores | 24,525 |
| meta_model_models | 12 |
| meta_model_scores | 14,289 |
| ml_compare | 0 |
| ml_eval | 170 |
| ml_outcomes | 31,968 |
| ml_params | 1,410 |
| ml_runs | 155 |
| ml_scores | 21,138 |
| model_metrics | 99 |
| paper_batches | 1 |
| paper_nav | 0 |
| paper_notices | 1 |
| paper_prices | 0 |
| paper_reports | 5 |
| paper_trials | 2 |
| research_basket_log | 7 |
| research_filter_ab_cycles | 12 |
| research_filter_ab_notices | 4 |
| research_filter_ab_observations | 5,192 |
| sel_par | 36,483 |
| sel_par_runs | 3 |
| selecties | 63,299 |
| selecties_onderzoek_strategie_bron | 54,583 |
| weekly_topper_parameters | 26,995 |
| weekly_toppers | 5,838 |
| xgboost_prediction_log | 8,142 |
| xgboost_runs | 226 |
| xgboost_scores | 34,420 |
| xlightgbm_signalen | 0 |
