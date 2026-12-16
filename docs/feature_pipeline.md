# Dagelijkse invoer voor scoring

De centrale workflow `refresh_sel_par.yml` zet selecties over en vult daarna
technische kenmerken, fundamentele waarnemingen en vervolgkoersen rechtstreeks
in `sel_par` aan. De oorspronkelijke drie featurebuilder-crons zijn uitgeschakeld.

Alleen na een afgeronde verrijking en voldoende correct gedateerde technische
dekking ontstaat `feature-build-manifest`. De bestaande manifestcontroles blijven
actief: bronrun, poging, commit, selectiegrens, maximale leeftijd en dekking.
Nieuwe modelinvoer wordt daarna vrijgegeven via `invoer_vrijgegeven` in `sel_par`.

XGBoost-scoring en Ridge-meta-scoring volgen uitsluitend geslaagde centrale runs
uit main van dezelfde repository. Ze checken de broncommit uit en downloaden het
manifest van exact die run. Hun eigen invoercontroles blijven actief; een manifest
maakt ontbrekende of onbruikbare kenmerken niet geldig.

Alle modelinvoer komt via `common.sel_par_inputs` uit `sel_par`. De oorspronkelijke
kolomnamen blijven beschikbaar als queryprojecties; er worden geen kopieën van de
oude tabellen gemaakt en er is geen terugval naar die tabellen. Lees
[sel_par.md](sel_par.md) voor herkomst, historische beschikbaarheid, strategieën,
herstarts en de grenzen van de koersopvolging.


## Gedeeltelijke brondekking

Nieuwe vrijgaven gebruiken `available_valid_selections_v1`. Ontbrekende of
mislukte geplande bots blokkeren beschikbare gecontroleerde selecties niet.
Actieve bronruns en ontbrekende/ongeldige bronrapporten blokkeren wel.
Er geldt geen percentage geslaagde bots: de ongewijzigde kwaliteitsgrens is
minstens 80% bruikbare technische snapshots op de nieuwste selectiedatum,
berekend over de daadwerkelijk opgeslagen canonieke selecties. Dit percentage
is geen maat voor de volledigheid van alle geplande bots.

Het gehashte manifest bewaart `readiness.source_coverage`, inclusief de status
`partial` of `complete` en de exacte lijsten ontbrekende/mislukte bronnen.
Consumenten vergelijken die lijsten opnieuw met de databasevrijgave. Oude
manifesten zonder dit veld blijven de volledige bronbevestiging vereisen.
Peildatum, herkomst, bevroren bronbewijzen en kenmerkencontroles blijven gelden.
Modelberichten vermelden gedeeltelijke dekking en de betreffende bots.


## Meta-model: sources without a raw bot score

The stored ridge model requires all seven features, including the original bot
score. The production audit on 4 December 2026 confirmed that `bot_00mr_orb`,
`bot_00supervar` and `bot_combi_volatiel` do not populate that feature. A missing
score from these sources makes the selection inapplicable to this model, and
excludes it from the coverage denominator. It is never imputed or scored.
Missing scores from other strategies still count against the 80% minimum.
Every scored row still requires all features and the correct technical date.

Percentile ranks remain calculated over the full original date cohort before
dropping incomplete rows, exactly as in training. Source exclusions, the total
cohort, eligible cohort and scored count are reported explicitly. For the
reviewed 2 December input: 317 total, 117 without an applicable source score,
200 eligible, 198 complete (99%). The model and its coefficients are unchanged.


## Onderzoek 10 december 2026: negen openstaande tickers

Run 48430952104, job 148767192042, blokkeerde terecht op de selectiedag
2026-12-08: 116 verwacht, 107 geldig, 0 uitgesloten en 9 openstaand.
Het artifact `project-r2-refresh-48430952104-1`, bestand
`sel_par_input_diagnostics.json`, noemt APN.L, BCG.L, CEPU, CMP.WA, CXM,
GRDN, PARR, PAS.WA en PNTG. Alle negen hebben `selection_not_seeded`,
geen technische datum en een lege verrijkingsstatus. De canonieke selectie
bestond dus wel, maar de bijbehorende `sel_par`-rij ontbrak bij vrijgave.
De foutstack in job 148767192042 wijst naar de `completed_refresh`-tak
(regel 238 van die versie): de opgeslagen vrijgave werd geldig bevonden en
het programma sprong rechtstreeks naar `release_input`, zonder nieuwe seed
of verrijking. De negen canonieke selecties ontbraken in de eerder vrijgegeven
subset. De dagelijkse marker controleerde geen nieuw ontbrekende seedrijen.
Daarnaast retourneert `zaai_sel_par` zonder force `al_ververst` zodra er een
dagregistratie bestaat; opnieuw proberen alleen lost die situatie dus niet op.
Het exacte tijdstip waarop de negen bronselecties verschenen is hiermee niet
vastgesteld; het foutieve overslaan bij deze afwijking is wel aangetoond.

`completed_refresh` controleert nu ook de actuele canonieke selecties tegenover
`sel_par`. Ontbrekende ticker/datum-rijen laten de volledige keten hervatten.
Zowel voorbereiding als publicatie gebruiken dezelfde `seed_selections`-helper:
alleen bij ontbrekende rijen (of expliciet force) omzeilt die de bestaande
dagmarker. Een tweede vergelijking moet na zaaien leeg zijn; anders stopt de
transactie vóór verrijking. De bestaande upsert bewaart technische verrijking
en bewaart labels bij een ongewijzigde selectiekoers. De controle gebruikt
dezelfde recente datums en uitsluiting van pairs als de vrijgave.

De parameterworkflow heeft al een preflight vóór `maintenance.project_r2_run`.
Deze controleert nu ook inhoud, ouderdom, peildatum, aantallen en het
vrijgavecontract via dezelfde pure validatie als `load_feature_context`.
Een vertrouwde succesvolle GitHub-run met een inmiddels verouderd of
ongeldig manifest start daardoor geen duur R2-herstel. De bindende
databasecontrole na herstel blijft nodig. De negen rijen worden opnieuw overgezet en moeten daarna de bestaande
verrijkings- en vrijgavecontroles doorlopen; ze worden niet automatisch goedgekeurd.

## Checkpoints op herstelwerk

De runner vernieuwt het geverifieerde checkpoint na het werk zodra één grens
bereikt is: 1.000 journaltransacties, 100.000 herstelde rijwijzigingen of
120 seconden journalherstel. De laatste twee metingen komen uit het huidige,
succesvol geverifieerde herstel in het geheugen, met dezelfde checkpoint-hash.
Ze omvatten het journal, niet de tijd voor het downloaden van de basisdump.
Een leeg journal lokt geen nieuw checkpoint uit. De bestaande export,
onafhankelijke herstelverificatie, lease- en publicatiecontroles blijven actief.
Fatale opslag-, lease- en herstelfouten starten geen checkpoint.

De handmatige checkpointworkflow voert eerst een alleen-lezen databasehercontrole
uit van actuele canonieke selecties, ontbrekende seedrijen, snapshotkwaliteit en
de opgeslagen vrijgave. Het artifact bevat `project_r2_health.json`,
`project_r2_recovery.json` en de checkpointbeslissing in
`project_r2_compaction.json`. Onbruikbare snapshots staan expliciet in het
rapport en worden door deze controle niet goedgekeurd of aangepast.

## Resultaatbezorging en overgang na broncontrole

Superbot-run 48639026002 sloeg twee selecties op, maar meldde
`Telegram uitgeschakeld (geen configuratie)`. De voorbereide R2-stappen voor
Superbot EU/NA en GARP/Hoogland dagelijks krijgen daarom nu de bestaande
Telegram-secrets mee. Bij geconfigureerde Telegrambezorging maakt een
niet-bevestigd resultaatbericht de run onvolledig; succesvolle databaseopslag
en e-mail blijven behouden. Een scan zonder kandidaten verstuurt ook zijn
resultaatmelding.

De broncontroller hervat bestaande verzamelcycli; `completed` voor oude cycli
bewijst geen nieuwe dagverzameling. Na een geslaagde R2-broncontrole roept een
aparte afhankelijke job nu de centrale planning als herbruikbare workflow aan.
De R2-writerjob is dan afgerond. De centrale planning houdt haar bestaande
concurrencygroep en controles op actieve bronruns, datatijden en herpogingen.
Dit levert een directe vervolgroute naast de bestaande cron- en
`workflow_run`-triggers. De precieze reden waarom de Superbot-afronding geen
nieuwe centrale run opleverde is hiermee niet vastgesteld.


## Voorrang voor handmatige featurehercontrole

Een handmatig aangevraagde featurehercontrole krijgt voorrang zodra de lopende
bronrun is afgerond. De centrale planner start of herhaalt geen nieuwe bronnen
zolang die hercontrole op main actief is. De lopende bron wordt niet geannuleerd.
De handmatige preflight wacht alleen op actieve bronnen; ontbrekende scans
blijven zichtbaar en worden niet als voltooid aangemerkt. Geplande featurebouw
blijft op de volledige bronplanning wachten. Na voltooiing, fout of annulering
vervalt de voorrang. De nulwachttijd onder de R2-writer, duurzame broncontrole,
featuredekking en model-/papergrenzen blijven gelden.

## Checkpoint vóór de volgende zware herstelronde

De volumeregel telt ook wijzigingen die de huidige schrijver al bevestigd naar
R2 heeft gepubliceerd. De som van herstelde en nieuw bevestigde wijzigingen
kan zo bij het afsluiten van dezelfde run de grens van 100.000 bereiken.
Dit voorkomt dat eerst een volgende runner al die nieuwe rijen moet herstellen
voordat het volumecheckpoint wordt gekozen. Dit geldt ook als de toepassing na
eerdere bevestigde commits een gewone fout meldt; die run blijft dan mislukt.

De teller blijft in het geheugen, hoort bij hetzelfde checkpoint en neemt alleen
publicaties mee waarvan de head is teruggelezen. Identieke retries tellen eenmaal;
een mislukte head-publicatie telt niet mee. De journal-head en het opslagformaat
veranderen niet. Het compaction-artifact bewaart de publicatiemeting en vermeldt
`journal_changes` wanneer de gecombineerde omvang de grens bereikt.

De nachtelijke feature-run 48691545141 heeft 13 seedrijen aangevuld, met 13/13
bruikbare snapshots voor 9 december. Voor 10 december zijn ECO en PDEX geweigerd:
het voorbereide providerbestand bevat 464 koersdagen per ticker maar een ontbrekende
slotkoers op 10 december. De kwaliteitsgrens is behouden; dit is geen geslaagde
featurevrijgave of volledige actuele keten.


## Vroege featurecontrole voor alle verplichte consumers

De algemene R2-runner voert bij `FEATURE_BUILD_REQUIRED=1` de databasevrije
featurepreflight uit vóór opslaginspectie, lease of herstel. Dit dekt ook routes
zoals modelbeoordeling die geen afzonderlijke preflightstap in hun workflow hadden.
Een ontbrekende of mislukte featurebouw stopt zo zonder kostbaar databaseherstel.
Bronbots en featureproducenten zonder deze verplichte-consumervlag blijven buiten
deze controle. De bindende manifest- en databasecontrole binnen de worker blijft
actief; een geslaagde preflight is geen vrijgave van modelinvoer.

## Productiecontrole van 11 december 2026

Feature-run [48775625453](https://github.com/Ronnyvdb2000/refactor/actions/runs/48775625453)
verwerkte alle 1.593 voorbereide tickers buiten provider-I/O onder de writer,
met 199 technische rijen, 2.434 labelrijen en nul uitvoeringsfouten of uitgestelde
tickers. De manifestdiagnose bevestigt 10 december 2/2 (ECO en PDEX),
9 december 13/13 en 8 december 113/116; de drie oorspronkelijke ongeldige
selectieprijzen blijven uitgesloten. Historische splitbasis-review is niet opgelost.

De automatische parameter-run
[48779205823](https://github.com/Ronnyvdb2000/refactor/actions/runs/48779205823)
slaagde, schreef per horizon twee picks en bevestigde Telegram om 12:42:41 UTC.
XGBoost-run [48779205672](https://github.com/Ronnyvdb2000/refactor/actions/runs/48779205672)
slaagde en bevestigde Telegram om 12:28:24 UTC. Meta-run
[48779205734](https://github.com/Ronnyvdb2000/refactor/actions/runs/48779205734)
stopte op de bestaande grens: 0/0 modelgeschikte snapshots, minimaal tien vereist.
Technisch bruikbare snapshots zijn dus niet automatisch geschikt voor ieder model.

De daaropvolgende paper-run
[48785035348](https://github.com/Ronnyvdb2000/refactor/actions/runs/48785035348)
en de latere run [48830208965](https://github.com/Ronnyvdb2000/refactor/actions/runs/48830208965)
slaagden als uitvoering. Beide melden `insufficient_history`, geen nieuw mandje,
geen gesloten batches en nul nieuwe Telegramberichten; proef v1 meldt bovendien
`missing_prices`. Dit bewijst een actuele feature → parameter → paper-uitvoering
met bevestigde modelnotificatie, geen complete nieuwe paperportefeuille of bewezen
rendement en geen nieuwe paper-Telegrammelding.

De lokale PostgreSQL-opruiming staat op één plek in
`.github/actions/project-postgres-stop`. Aanroepers behouden hun eigen
`always()`- en verzoekvoorwaarden. De actie stopt alleen een cluster met een
bestaand `postmaster.pid`, gebruikt dezelfde PostgreSQL 17-opdracht en laat
stopfouten zichtbaar. Dit wijzigt geen R2-journal, model- of paperprotocol.

## Paperuitvoering en blokkades afzonderlijk rapporteren

Het R2-paperartifact bewaart `execution_status`, `measurement_status`, de laatste
proefrapporten en exacte opgeslagen blokkades (mandje, reden, ticker, datum).
Een afgeronde uitvoering kan dus `measurement_status=blocked` of `waiting` hebben.
Onvoldoende historie blijft wachten; het is geen bewijs van rendement.

Ontbrekende prijzen en corporate-action-review krijgen een operationele
Telegrammelding voor zowel bestaande v1-mandjes als de huidige proef. Een stabiele
sleutel per mandje en blokkadedetail gebruikt de bestaande duurzame claim en
bezorgregistratie: bevestigde berichten worden niet opnieuw gestuurd, gewijzigde
blokkades krijgen een nieuwe sleutel, onzekere bezorging wordt niet blind herhaald.
De oorspronkelijke meetengine, prijzen en bevroren beslissingen blijven intact.

## Gedateerde uitsluiting van bekende corporate events

`config/corporate_events.json` is het gecontroleerde register met event-id,
issuer-CIK, reden, publicatiedatum, ingangsdatum, eventuele einddatum en bronnen.
Het register is geen automatische volledige overnamefeed. Nieuwe gevallen vereisen
geverifieerd bewijs; intrekkingen en tickerhergebruik vereisen expliciete review.
Bij alleen een publicatiedag gaat de regel de volgende kalenderdag in.

DV is opgenomen wegens de op 6 augustus 2026 gepubliceerde contante overname,
met `known_from=2026-08-07`; de handelsstop na 27 november en voltooiing op
30 november zijn afzonderlijk onderbouwd. Er wordt geen willekeurig venster vóór
de aankondiging verwijderd. Een vóór die kennis geselecteerde positie blijft
historisch zichtbaar, ook wanneer het latere rendement door de overname verandert.

De vier gedeelde sel_par-invoerprojecties weren geregistreerde ticker/datum-rijen
vanaf `known_from` voor nieuwe training en scoring. De fysieke selecties, koersen,
labels en archieven blijven staan. De health-inspectie rapporteert de markering en
het aantal bewaarde uitgesloten rijen. De regel en het register tellen mee in de
implementatiehash; nieuwe modelarchieven bevatten ook de policyhash. Bestaande
modelbestanden worden hierdoor niet automatisch opnieuw getraind.

Evaluatie van een reeds gearchiveerd cohort met zo'n toen al bekend event krijgt
`corporate_event_excluded`, zonder de winnaar te verwijderen en de overige rijen
stilletjes opnieuw te rangschikken. Oude voorspellingen en meetwaarnemingen blijven
bewaard. Een bestaande backtest met een andere implementatiehash wordt niet onder
zijn oude run-key overschreven.

Een operationele poort controleert nieuwe paperbeslissingen ook bij oudere
modelarchieven op wat bij de nieuwe beslissing bekend is. Een uitgesloten
kandidaat weigert de hele nieuwe beslissing; er wordt niet ongemerkt een andere
kandidaat ingevuld. Follow-only van bevroren proeven omzeilt deze nieuwe-beslissings-
poort en behoudt de oorspronkelijke meetengine. Activering van nieuwe beslissingen
onder de gewijzigde modeldefinitie vereist de bestaande afzonderlijke proefversie.

## Actieve scanlijsten en historische universa

Actieve strategieën gebruiken `load_active_tickers_from_file`; de oorspronkelijke
`load_tickers_from_file` blijft een ruwe, niet-schrijvende lezer voor historische
invoer, featureherstel en metadata. De 22 strategie-ingangen gebruiken de actieve
adapter vóór hun providerwerk. De 14 oude `run_backtest`-ingangen behouden via een
begrensde context de ruwe lijsten, ook in gedeelde hulpfuncties; de context wordt
na succes of fout hersteld. Dit verandert hun historische meetcode niet en is geen
claim dat die oude backtests opnieuw onder een gewijzigde methodiek zijn berekend.

De weekrapporten normaliseren eerst de beurssymbolen en gebruiken de vrijdag van
de gerapporteerde week als kennisdatum. De tickerlijstgenerator filtert vóór het
providerwerk en bij het schrijven van actieve x-exporten. Bron-a-lijsten en
masterhistorie blijven bewaard. Bestaande A/B-masterleden worden voor de huidige
scan aan beide kanten gelijk geblokkeerd; nieuwe censuswaarnemingen registreren
een uitsluiting zonder prijs- of fundamentele aanvraag. De policyhash hoort bij
het nieuwe observatieprotocol; bestaande observaties worden niet overschreven.

Het log vermeldt de bronlijst, kennisdatum, event-id en policyhash wanneer een
ticker wordt geweerd. Gewone ontbrekende data worden hiermee niet stilletjes als
een corporate event behandeld. Op de gecontroleerde NYSE-lijsten blijft DV fysiek
in de bron staan, maar verdwijnt hij uit het actieve scanuniversum.

## Afzonderlijke paperproef v3

`paper_10d_usd_v3` registreert een eigen prospectieve proef met dezelfde v2-
meetengine, kosten, horizon en minimumomvang. Elke versie krijgt een afzonderlijke
module-namespace uit de bewaarde v2-bron; het bronbestand en de bevroren v1/v2-
protocollen worden niet gewijzigd. De registratie gebruikt alleen INSERT met
conflictbehoud en controleert het opgeslagen protocol; er is geen runtime-DDL.
V1 en v2 volgen uitsluitend bestaande mandjes. V3 bindt de actuele model-,
corporate-event- en nieuwe-beslissingsherkomst.

Bij alleen gewijzigde model/eligibility-herkomst kan een bestaand protocol zijn
oude mandjes blijven volgen, maar geen nieuwe beslissingen nemen. Economische
of meetenginewijzigingen blijven geweigerd. Nieuwe beslissingen vereisen scores
na registratie van de proef, de juiste herkomst en minimaal tien gezamenlijke
USD-kandidaten. Een lege of te kleine gemeenschappelijke kandidatenlijst wordt
vóór providerwerk expliciet als wachtend gerapporteerd. De USD- en overige
protocolcontroles blijven daarna intact. Een registratie is geen geopend mandje;
een start-Telegrammelding volgt pas op een werkelijk bevroren beslissing.

Het R2-paperartifact bewaart de registratie, de actieve beslissingscontrole,
scoringsstatus en ruwe bronverdeling van de gesloten dag en de lopende dag.
Die lopende-dagverdeling is diagnostiek, geen vrijgegeven modelinvoer. Het
uitsluiten van oude paperblokkades of het leegmaken van scoring-once-markers is
geen onderdeel van activering.


### Kortere schrijfwachtrij: volatiliteitscombinatie

De R2-route van `a_trade_combi.yml` bestaat uit drie afhankelijke jobs:

| Stap | Exclusieve R2-schrijver | Werk |
|---|---|---|
| `prepare-combi-r2` | Nee | Herstel van een vastgelegde, onveranderlijke journalgrens; alleen-lezen gewichten; providerwerk en volledige selectie |
| `bot-combi-volatiel-r2` | Ja | Actueel herstel, hercontrole gewichten en selectieconflicten, één begrensde duurzame publicatie |
| `report-combi-r2` | Nee | Rapportage uitsluitend met een passend publicatiebewijs |

Voorbereiding wijzigt geen productiegegevens en heeft geen berichtcredentials.
Een gewijzigde journalgrens is op zichzelf toegestaan: de actuele relevante
gewichten worden opnieuw berekend. Gewijzigde gewichten, andere code/run/poging,
configuratie, verlopen voorbereiding (maximaal zes uur en dezelfde UTC-dag),
corporate-eventuitsluiting of een conflicterende bestaande selectie blokkeren
publicatie. Een conflict rolt de volledige selectie terug. De payload is aan een
SHA-256 gekoppeld; het publicatiebewijs ontstaat pas na bevestigde R2-commit.
Een identieke herpublicatie schrijft geen nieuwe selectierijen. De bestaande
strategieregels, dynamische gewichten en fallback bij onvoldoende historie blijven
gelijk; databasefouten worden bij deze route niet als ontbrekende historie behandeld.

De publicatie is begrensd tot 500 rijen; daarboven volgt expliciete weigering,
geen gedeeltelijke selectie. De job heeft een limiet van 30 minuten; databaseherstel,
installatie en eventuele bestaande automatische compactie blijven binnen de
GitHub-schrijfwachtrij vallen. De verwachte winst is het verwijderen van de lange
provider-/rekentijd, niet het wegnemen van die vaste kosten. `prepare_seconds`,
`restore_seconds`, `publication_seconds`, `rows_written` en de bestaande
`project_r2_writer_timing.json` maken dat onderscheid controleerbaar.

Artifacts zijn per workflowrun én poging gescheiden. Na een mislukte of verlopen
publicatie moet de volledige workflow opnieuw voorbereiden; een oude payload
wordt niet blind hervat. Berichten worden niet in de schrijflease verstuurd.
Externe berichtaflevering heeft nog geen nieuwe duurzame outbox: handmatig herhalen
van een reeds verzonden rapport kan opnieuw verzenden; er is geen exactly-onceclaim.
De bestaande Telegramconfiguratie van deze bot blijft ongewijzigd.

Dit is de eerste omgezette lange schrijver. Andere model-/paper-/brontaken en het
apart plannen van checkpoints blijven vervolgwerk. Ook de onvoorwaardelijke
`zaai_sel_par`-updates zijn een apart probleem: die vereisen een geverifieerde
incrementele vervanging of migratie van de opgeslagen functie, niet alleen het
bewerken van het historische SQL-bestand.

### Gedeelde kern voor horizonvergelijkingen

`common/meta_par_comparison.py` bevat de gedeelde invoerquery, factor-/strategie-
selectie, IC-gewichten en parameter-/metascores voor
`vergelijk_meta_par_horizons` en `vergelijk_meta_par_horizons_diagnose`.
De vier functies waren inhoudelijk identiek en blijven via beide entrypoints
beschikbaar. De diagnosevariant behoudt zijn eigen aanvullende rapporten.
Embargo, labelzuivering, minimumaantallen, IC-afkapping, factorwhitelist,
shrinkage, rangschikking en de rapportbestanden zijn ongewijzigd.
Deze consolidatie raakt alleen de alleen-lezen vergelijking, geen modelpromotie,
bevroren paperdefinitie, opgeslagen voorspelling of productieparameter.
