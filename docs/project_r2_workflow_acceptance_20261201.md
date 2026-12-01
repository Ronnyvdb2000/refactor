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
