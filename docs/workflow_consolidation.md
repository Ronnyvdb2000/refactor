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

## Verdere consolidatie

De eerstvolgende beoordeling betreft historische migratie-/probe-workflows:
welke zijn nog nodig voor herstel of verificatie, en welke zijn alleen bewijs
van de uitgevoerde omschakeling? Die inventaris moet rekening houden met hun
specifieke privilege-, opslag- en datacontroles voordat routes verdwijnen.
Verschillende veiligheidscontroles alleen samenvoegen om het bestandenaantal
te verlagen zou hun functie onduidelijk maken.
