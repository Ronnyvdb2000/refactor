# R2-workflowacceptatie — 1 december 2026

De routes zijn voorbereid; de volledige productieacceptatie en omschakeling zijn
nog niet uitgevoerd. Productie blijft Supabase.

## Routes en controles

De inventaris bevat 58 voorbereide R2-routes met elk een expliciet gekozen
Supabase-terugvalroute. Alle geplande of door een andere workflow gestarte
applicatietaken met Supabase-credentials hebben nu een R2-tegenhanger. Dit omvat
de bronbots, combinatiebots, featureverversing, productie- en kandidaatmodellen,
modelbeoordelingen, rapporten, onderzoeksmandjes en de paperworkflow. Vijf van
de 58 routes zijn handmatige modelcontroles: gecontroleerde LightGBM en XGBoost
en drie meta/parametervergelijkingen.

Een regressiecontrole weigert ontbrekende automatische routes, ontbrekende
schrijversloten of Supabase-credentials op een R2-route. Marktregio-timing en
workflow_run-herkomstcontroles blijven behouden. De R2-modelcycli houden het
oplossen van het vertrouwde manifest en de databasevrijgavecontrole in dezelfde
voorbereide runtime. De bestaande notificatie-instellingen en numerieke
requirements blijven behouden.

De resterende statische inventaris bevat ook handmatige historische onderzoeken,
bronexport-/migratieproeven en uitgeschakelde legacy-jobs. Die zijn afzonderlijk
van de automatisch actieve productieketen. Een voorbereide route is geen bewijs
dat iedere applicatiefase al op echte invoer is uitgevoerd.

De XGBoost- en onderzoeksjournalen controleerden tijdens gewone runs hun schema
met CREATE/ALTER. Op R2 controleren zij nu de bestaande tabel, kolomtypen en
primaire sleutel zonder DDL. Een ontbrekend of afwijkend schema weigert verdere
verwerking. De oorspronkelijke Supabase-initialisatie blijft bestaan.

## Werkelijk gevonden blokkade en correctie

De geïsoleerde refresh op een gecontroleerde bronkopie produceerde 136.078
rijwijzigingen met 1.786.594.077 tekens aan oude/nieuwe rijgegevens. De eerste
opslagpoging overschreed de limiet van één onveranderlijk object. De commit werd
niet bevestigd; de werkkopie werd ongeldig en productie bleef ongemoeid.

Grote transacties worden nu verdeeld over begrensde onveranderlijke objecten.
De head wordt pas gepubliceerd nadat alle delen zijn opgeslagen en teruggelezen.
Het blijft één oorspronkelijke transactie en één bevestigingsgrens. Herstel
leest de delen opeenvolgend, valideert de volledige oude rij en gebruikt waar
beschikbaar de primaire sleutel om een tabelscan per wijziging te voorkomen.
De normale triggers blijven tijdens herstel onderdrukt en alle referentiële
controles blijven behouden. Een fout in een later deel maakt de hele werkkopie
ongeldig; er wordt geen gedeeltelijke database aan de applicatie gebonden.

Native regressies op PostgreSQL controleren meerdere delen, exacte numerieke
waarden, herstart, dubbele-publicatiepreventie en afwijzing van een beschadigd
laatste deel. De echte herhaling op dezelfde invoer is run
[46637128253](https://github.com/Ronnyvdb2000/refactor/actions/runs/46637128253).
De proef is geslaagd: na het verwijderen van de lokale database zijn alle drie
volledige tabelvingerafdrukken exact hersteld: 63.445 selecties, 38.712 sel_par-rijen
en zes dagregistraties. De schrijffase duurde ongeveer 7m40s; beide runnerfasen
inclusief herstel en vergelijking duurden samen ongeveer 19m05s. Dit is een
historische volledige overzetting, geen verrijkte en vrijgegeven dagelijkse keten.

## Acceptatie die nog ontbreekt

- Volledige praktische uitvoering van de betrokken dagelijkse routes met actuele,
  volledig vrijgegeven brongegevens, correcte resultaten en gemeten doorlooptijd.
- Volledige paperacceptatie inclusief echte Telegram-aflevering. De eerdere
  opslag/herstelproef bevestigde 236 transacties, maar meldde ontbrekende koersen
  en onvoldoende historie, zonder nieuw mandje of NAV-rijen. Er zijn daarbij geen
  externe berichten verzonden.
- Aanvullend werkelijk uitvoeringsbewijs voor de modelcontroles. Groene unit- en
  opslagsuites vervangen geen geslaagde live modelcyclus met vrijgegeven invoer.
- Gecontroleerde productieovergang, controle van de productieresultaten en een
  bewezen terugval naar Supabase.

De eerste live broncontrole voor 30 november vond twintig ontbrekende geplande
bronruns. Bij de geslaagde herhaling ontbraken er nog twee en waren negen andere
bronruns mislukt. Alle negen onderzochte fouten kwamen door Yahoo-rate limits
(HTTP 429). De invoer blijft daarom niet vrijgegeven. De twee grote
volledige scans waren wel voltooid. De historische datum-, bron- en vrijgavecontroles worden niet
versoepeld om deze blokkade te omzeilen. Er is geen R2-productiehead geactiveerd,
geen productieomschakeling uitgevoerd en niets uit Supabase verwijderd.


## Candidate inference and Supabase capacity follow-up

A separate read-only equivalence request now includes CatBoost 1.2.8 and production LightGBM 4.6.0. Eligible, purged snapshot cohorts fit one frozen pair per family/horizon and reuse those exact weights after restoration. Insufficient history remains WAIT_DATA and is not acceptance. This does not publish models, qualify candidate quality, send notifications, or activate production. Nine focused local tests passed.

A fresh read-only Supabase capacity check on 2026-12-01 measured 657,075,347 database bytes (626.64 MiB). Largest relations including indexes: sel_par 340,328,448 bytes; selecties_onderzoek_strategie_bron 178,970,624; selecties 41,787,392; source_bot_items 19,685,376. Health checks reported no current findings. Catalog row estimates are stale: selecties estimated 516 but exact count was 63,815; several nonempty model/research tables estimated zero. Never use these estimates to authorize truncation. No source data was deleted or compacted. Space reclamation still requires verified retained copies and inspection of payload/bloat; database size is not the same as provisioned disk size.


### Data-preserving source compaction

Supabase `VACUUM (FULL, ANALYZE, SKIP_LOCKED)` reclaimed 100,573,184 bytes from `selecties_onderzoek_strategie_bron`: 178,970,624 -> 78,397,440 bytes. Database size measured 657,075,347 -> 556,502,163 bytes (626.64 -> 530.72 MiB). No rows, columns, or indexes were deleted. `sel_par` compaction was skipped while the read-only equivalence snapshot held an AccessShareLock; no session was terminated.

Before and after the research-table compaction, exact ordered row-content MD5 checks and counts matched:

| Table | Rows | Ordered row-content MD5 |
| --- | ---: | --- |
| sel_par | 38,615 | 2f2136a70192541b73320b9c9fbf849f |
| selecties_onderzoek_strategie_bron | 58,555 | bdca83b40a7afc633288041f7998022f |

Checks use `md5(string_agg(md5(row_to_json(t)::text), '' ORDER BY id))`; this operational equality check supplements the independent R2 checkpoint verification and is not a cryptographic archival guarantee. After that snapshot released its lock, `sel_par` was successfully compacted as well: 340,328,448 -> 131,825,664 bytes. Final database size: **347,999,379 bytes (331.88 MiB)**, a reduction of **309,075,968 bytes (47.04%)**. Both exact counts and ordered content checksums above matched again after both operations. No application session was terminated and no data was deleted. The additional candidate proof is run [46705890518](https://github.com/Ronnyvdb2000/refactor/actions/runs/46705890518); all five code check workflows for commit `52ad143` passed.


### Candidate proof outcome

Run 46705890518 completed successfully and verified a full source snapshot against its R2-restored database, including existing frozen-model observations. Verified checkpoint SHA: `7c741b98f4bf22e5534b3eb06da2fcd393397b51608f7addf376f694732f0633`. **All six new CatBoost/LightGBM family/horizon cases remain WAIT_DATA**, so no candidate was trained and no candidate inference acceptance is claimed. The exact rejection reasons matched before/after restoration; labels, history and embargo requirements were not weakened. Artifact 15519676212 contains the full scoped proof. This closes the execution of the additional check, not its data-dependent production acceptance.


## Delivery and label-history follow-up

A guarded transport/recovery rehearsal is running in [46709128359](https://github.com/Ronnyvdb2000/refactor/actions/runs/46709128359). It reuses the already verified paper journal, requests exactly one clearly labelled technical migration message, commits its R2 claim before transport, refuses automatic retry of any existing uncertain/failed claim, and verifies all six paper tables after a fresh R2 restore. A separate native-adapter read uses only a validated disposable localhost database; it is not an actual production Supabase rollback or a completed paper investment period. Production tables and frozen paper engines remain unchanged.

The historical label issue has a concrete code cause: `labels()` skipped completed close/return pairs even when their actual end dates were absent, and the enrichment selector did not request missing end dates. The repair now selects missing dates and records them only from observed provider sessions after both the stored close and stored return match the downloaded history and preserved split basis. Existing price/return values and dates are never rewritten. Conflicting split basis, prices or returns do not acquire a guessed date. Three new regression cases cover observed sessions with a missing trading day, a conflicting stored return, and preservation of an existing date. The focused label/delivery suite passes 28 tests. This is a tested code repair, not evidence that the historical production data has already been backfilled.


Transport attempt 46709128359 recovered all 236 paper transactions successfully, but failed before claiming or sending any external message because the new v2 trial has no batch. The helper now uses the existing historical v1 trial for the explicitly labelled migration event, without changing its protocol or creating any synthetic basket/result. The next attempt omits a redundant restore and verifies the expected paper baseline in the same R2 context before transport. Existing ambiguous claims still block automatic retries. Source-label selection also includes JSON-null/empty end dates. The combined focused suite passes 39 tests; all five GitHub checks for 7361d39 passed.

The Supabase paper workflow no longer suppresses a failed legacy stage with continue-on-error. The live main run 46707963988 looked green despite a legacy protocol error and zero Telegram deliveries; it is not acceptance evidence. The prepared R2 paper cycle already stops on any failed stage.


### Confirmed transport/recovery and native-adapter rehearsal

[Run 46711016615](https://github.com/Ronnyvdb2000/refactor/actions/runs/46711016615), artifact 15522798004, completed successfully. Exactly one clearly labelled migration test was confirmed by Telegram. Its claim and acknowledgement added two durable transactions; a fresh restore recovered all 238 transactions and exactly matched all six paper-table fingerprints, including two notice rows. A fresh process selected the native Supabase adapter against a validated disposable localhost database and read the exact same recovered state. `production_fallback_tested=false`: this is not a switch back on the live Supabase service. There are still zero NAV rows and no newly completed investment period. No source rows or production R2 head changed. The delivery request is paused, with the verified updated baseline retained; no further external delivery is requested.

Five checks for 168e651 passed. The label probe's first attempt stopped on the global writer lease while the delivery rehearsal was active, before provider calls or data changes. It was retried only after the delivery rehearsal finished. Both probe workflows now use the same GitHub job concurrency group as production R2 writers, retaining the underlying lease enforcement.


## Preparation deployed and verified label repair expanded

PR #36 was merged as `e83d38bd0b9ea3aeac4df8084f110a49a2765915` after all five checks for 22dda18 passed. The deployed config remains Supabase, with R2 production activation blocked and no production checkpoint selected. Production backend selection selected the Supabase paper job and skipped the R2 job as expected.

Label-repair run 46711371535 attempt 2 succeeded, artifact 15521778736: 20/1,950 pending tickers processed, 542 label rows enriched, zero errors and zero review items. Observed end dates increased by 498 for 10d, 296 for 30d and 71 for 60d (865 total), while all 38,615 rows remained. The repaired sel_par fingerprint `626c18d2ab59b1baebba3cec24b88e04e22c1f3c4d0e05cca7068271feb31605` matched after a fresh R2 restore. This was an intentionally partial repair; 1,930 tickers were deferred. Supabase and the production R2 head were unchanged.

The continuation explicitly resumes that isolated confirmed journal, verifies its checkpoint and exact repaired baseline before any provider call, and permits at most 2,000 tickers/150 minutes of provider work. Progress is committed per ticker through R2. A fresh restore checks the entire repaired table plus the same frozen model/query observations. Eligible CatBoost/LightGBM cases fit once and retain the same weights in a private local cache for restored inference; weights are not published. Insufficient history remains WAIT_DATA under unchanged temporal rules. The production versions are asserted (CatBoost 1.2.8, LightGBM 4.6.0). The continuation does not release production input or activate R2. The focused continuation/label/workflow tests pass 34 cases.

The 11 December paper investment-period endpoint is not a storage-cutover prerequisite. Correct daily pending/data-wait outcomes and durable transport/recovery must be distinguished from accepting investment performance or experimental candidate quality.


### Post-deployment paper quote handling

The first production paper run on the preparation merge (46714142872) correctly selected Supabase and skipped its R2 job. The earlier protocol mismatch was resolved, exposing a separate provider issue: Yahoo raised `YFPricesMissingError` for DV (2026-11-27 through 2026-12-01), before the frozen engine could record its normal missing-price outcome. The operational dispatchers now inject a provider adapter that converts only this explicit missing-quote exception into absent bars/currency. Remaining instruments can be processed and the unchanged frozen engine retains its missing-price/cash/blocked-period rules. Throttling, transport, protocol, database and durability failures still propagate. No price, currency, position, outcome or frozen engine bytes are fabricated or changed. The 41 focused paper/notification tests pass.

The larger isolated repair is running in [46715961435](https://github.com/Ronnyvdb2000/refactor/actions/runs/46715961435) from verified prior progress, with the explicit 150-minute provider budget.


## Cutover source-write fence under native verification

The preparation and missing-quote dispatch fix are deployed by PRs #36 and #37; production remains Supabase. An actual Supabase no-op write transaction was explicitly rolled back under 2-second lock/5-second statement timeouts. Its notice count (1) and full ordered content MD5 (`3f59135adaece8480341c63cd8605223`) were identical before/after. This confirms service write availability without committing a data change; it is not a full live failover.

A separate, unused control helper prepares an explicit reversible source DML fence. It requires authorization and a caller-owned transaction, matches the expected source database name, refuses prepared R2 database names, acquires all plain public table locks without waiting, refuses inherited/partitioned tables and unknown existing guards, and installs a statement trigger against source INSERT/UPDATE/DELETE/TRUNCATE. A receipt nonce is required to remove exactly that fence. The source database name is carried in the trigger arguments so a verified restore into the differently named isolated R2 database remains writable. No source production DDL has been applied.

This fence does not handle administrative DDL or standalone sequence calls; old jobs still have to be drained. It does not bootstrap production, reconcile a fresh source snapshot with historical repair metadata, activate R2, or restore a latest R2 checkpoint into Supabase. Those cutover operations still require their own checked implementation and execution. Native tests verify source DML rejection, unchanged source rows, full checkpoint restore with writable R2 copy, stale-receipt rejection, and transactional reversibility.
