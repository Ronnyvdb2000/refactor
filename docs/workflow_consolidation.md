# Workflowconsolidatie

## Eerste verwijdering — 13 december 2026

De twee eenmalige herstelroutes voor selectiedag **2 december 2026** zijn uit de
huidige code verwijderd. Dit brengt het aantal workflowbestanden van 114 naar
112 op deze basiscommit. Dit is een telling van bestanden, geen telling van
actieve of dagelijks uitgevoerde workflows.

| Verwijderde workflow | Oorspronkelijk doel | Historische code |
| --- | --- | --- |
| `project_r2_model_recovery.yml` | Alleen de geannuleerde parameterpoging `47229964519` beoordelen en zo nodig de registratie herstellen | [Uitvoermodule vóór verwijdering](https://github.com/Ronnyvdb2000/refactor/tree/ccd7cff20cfd1fa2b06f7a2db4e27b30287142e6/maintenance/project_r2_model_recovery.py) |
| `project_r2_meta_recovery.yml` | Alleen de mislukte metapoging `47281665412` beoordelen en zo nodig de registratie herstellen | [Uitvoermodule vóór verwijdering](https://github.com/Ronnyvdb2000/refactor/tree/ccd7cff20cfd1fa2b06f7a2db4e27b30287142e6/maintenance/project_r2_meta_recovery.py) |

Ook de twee vaste verzoekconfiguraties, twee uitvoermodules en twee testbestanden
die uitsluitend deze verwijderde modules testten, zijn verwijderd. Er is geen
generieke resetroute voor in de plaats gekomen. De incidentcode, tests en oude
uitvoeringsbewijzen blijven in de Git-geschiedenis beschikbaar.

Het [gerichte parameterherstel](https://github.com/Ronnyvdb2000/refactor/actions/runs/47271711350)
slaagde op 4 december. De gecontroleerde oude meta-herstelpogingen
[47281665412](https://github.com/Ronnyvdb2000/refactor/actions/runs/47281665412) en
[47335508543](https://github.com/Ronnyvdb2000/refactor/actions/runs/47335508543)
faalden. Verwijdering van de incidentele tools verklaart die oude selectiedag
niet alsnog volledig hersteld. De [latere productieketen](project_r2_production_measurements_20261213.md)
heeft afzonderlijk uitvoeringsbewijs voor de actuele modelroutes.

## Routes die beschikbaar blijven

| Situatie | Bestaande route |
| --- | --- |
| Normale parameter-/metascoring | Bestaande productieworkflows via `score_once`/`run_ready`, met manifest- en eenmaal-per-dagcontroles |
| Parameterberekening geslaagd, bezorging mislukt | [Rapportbezorging herstellen](../.github/workflows/parameter_report_recovery.yml) vanuit opgeslagen picks, zonder scoring of R2-herstel |
| Onvolledige featurebouw | [Gerichte featureherstelroute](../.github/workflows/sel_par_recovery.yml), met bestaande invoercontroles |
| Registratie onzeker of gedeeltelijke modeluitvoer | Diagnose en beoordeling van het concrete incident; geen automatische registratie-reset |
| R2-opslagherstel | Bestaande checkpoint-, journal- en runtimecode |

Geen databasegegevens, scoringregistraties, historische resultaten of
Telegram-bezorgbewijzen worden door deze broncodeverwijdering aangepast.
Er zijn geen workflowruns gestart of geannuleerd. Een bestaande run op een oude
commit kan zijn oorspronkelijke code blijven uitvoeren; verwijderen op main
annuleert of deactiveert historische runs niet.

## Tweede verwijdering — 13 december 2026

Drie historische backtest-overgangsroutes zijn verwijderd. Het aantal
workflowbestanden daalt in deze wijziging van **112 naar 109**; samen met de
eerste opruiming verdwijnen vijf workflows ten opzichte van de 114-bestandenbasis.

| Verwijderde workflow | Reden |
| --- | --- |
| `backtest_archive.yml` | Job was al expliciet uitgeschakeld; beperkte back-up van acht duplicaten hoorde bij de omschakeling van november |
| `r2_migration_batch.yml` | Job was al expliciet uitgeschakeld en verzoek gepauzeerd; oude begrensde batchroute naast de volledige tabelmigratie |
| `delete_backtest_archive.yml` | Inline opruimscript was uitsluitend gebonden aan artifact `15295633269` van run `46226409516` |

Ook de drie bijbehorende vaste verzoekbestanden, twee specifieke hulpprogramma's
en hun twee testbestanden zijn verwijderd. De [code vóór verwijdering](https://github.com/Ronnyvdb2000/refactor/tree/2ac3589a004c637e341b263e3275b712a95faa1b)
blijft beschikbaar. Deze verwijdering leest, herstelt of verwijdert zelf geen
artifact, databasegegevens of R2-objecten; er wordt geen nieuwe back-up of
migratie gestart. De toestand van het oude artifact is hiermee niet vastgesteld.

De algemene [backtest-opslagbediening](../.github/workflows/backtest_storage.yml),
[volledige research-tabelmigratie](../.github/workflows/research_r2_migration.yml),
[R2-opslagproef](../.github/workflows/r2_storage_probe.yml), en de bestaande
research-/project-opslagtests blijven beschikbaar. Hun gedeelde migratiecode
wordt nog aangeroepen en wordt daarom behouden. De [research-omschakeling van
29 november](research_r2_cutover_20261129.md) bevat het historische uitvoeringsbewijs.

## Behouden verificatie- en herstelroutes

De project-checkpoint-, runtime-, privilege-, equivalence- en andere proefroutes
hebben verschillende controlefuncties. Alleen een historische naam maakt een
route niet overbodig. Deze ronde verwijdert daarom geen unieke
verificatiecontrole en introduceert geen brede alles-in-één migratieworkflow.
