# refactor — Actuele evaluatie en productieacceptatie

**Laatste gerichte controle — 22 december 2026:** zie de
[productiecontrole](production_review_20261222.md) voor de huidige bronblokkade,
overgeslagen V4-training, gemeten MR ORB-publicatie en vervolgcorrecties.
De volledige keten blijft niet geaccepteerd. De oudere tabellen hieronder
blijven bij hun eigen peildatum; ze beschrijven geen nieuwe training vandaag.

**Vervolgcontrole 18 december 2026:** zie [concrete correcties en afzonderlijke
datablokkades](stability_followup_20261218.md) en de bijbehorende
[bewijsregistratie](stability_evidence_20261218.json). Die controle onderscheidt
codecorrecties, terechte invoerblokkades en nog ontbrekend ketenbewijs.
De onderstaande metingen en centrale statuslijst zijn de historische controle
van 13 december; zij worden niet stilzwijgend aan nieuwe commits toegeschreven.

Statuscontrole: **13 december 2026**. Codebasis: `1624590` (na PR #96).
Dit document bevat de centrale statuslijst. De hoofdhandleiding verwijst
hiernaar; gedateerde rapporten leveren het bewijs. Een nieuwe geslaagde run
wijzigt een oudere incidentstatus niet met terugwerkende kracht.

**Broncyclusvervolg na PR #139:** zie [diagnose, verlopen bronstarts en CAN SLIM-schrijfbezetting](source_cycle_recovery_20261218.md). Deze correcties zijn geen bewijs dat de ontbrekende bronnen of de Hoogland-providerlimiet hersteld zijn.

**Hoogland-vervolg na PR #140:** de [expliciete dagelijkse hervatroute](hoogland_daily_resume.md) bewaart same-day waarnemingen vóór publicatie. Dit is geen bewijs dat Yahoo weer beschikbaar is of dat historische bronnen zijn hersteld.

## Huidig oordeel

**De R2-productieketen is technisch uitgevoerd; volledige productieacceptatie
blijft gedeeltelijk open.** Featurebouw, parameter-, meta- en XGBoost-scoring,
modelbeoordeling en paperopvolging zijn op 13 december geslaagd. De keten gebruikte
gecontroleerde maar gedeeltelijke brondekking. XGBoost en het parameterrapport
hebben bevestigde bezorging.

De eerdere wachtlijst voor meta-uitvoering, nieuwe featurebouw en paperopvolging
is geen actuele takenlijst meer. De [historische evaluatie](EVALUATION_history_20261204_13.md)
bewaart die momentopnamen. De oude incidentroutes voor 2 december zijn verwijderd;
dat bewijst geen volledig herstel van die oude selectiedag.

## Centrale statuslijst

| Onderdeel | Status | Bewijs of resterende beperking |
| --- | --- | --- |
| Productieopslag op R2 | Bevestigd geconfigureerd en uitgevoerd | [Runtimeconfiguratie](../config/project_runtime.json) en onderstaande productieruns; PostgreSQL 17 blijft de SQL-engine |
| Featurebouw en drie productiescorers | Bevestigd uitgevoerd | Nachtelijke keten op `921ddf6`; brondekking gedeeltelijk |
| Modelbeoordeling en paperopvolging | Bevestigd uitgevoerd | Geslaagde workflows; uitvoering zegt niets over modelkwaliteit of portefeuillerendement |
| XGBoost- en parameterbezorging | Bevestigd | Verzendbewijzen in het [meetrapport](project_r2_production_measurements_20261213.md); niet iedere onderzoekstaak of meta-notificatie is hiermee geverifieerd |
| Volledige actuele brondekking | Nog te verifiëren | `a_trade.yml` en `a_trade_q.yml` ontbraken in het gecontroleerde manifest; daarna één aansluitende keten met complete bronnen aantonen |
| Schrijfplek en herstel | Geïmplementeerd; effect deels gemeten | PR #92 en #93 gebruikt door de nachtelijke codebasis; geen gelijkwaardige vóór/nameting en geen gemeten checkpointpublicatie met #93 |
| Herstelmeting per fase | Geïmplementeerd; productie-uitvoer nog te beoordelen | PR #94 voegt fasetijden toe; de laatst gecontroleerde productieketen draaide vóór die wijziging |
| Workflowconsolidatie | Eerste twee opruimrondes afgerond | PR #95 en #96 verwijderen vijf oude routes: 114 → 109 bestanden; overige controles behouden |
| Onderzoeks- en paperhistorie | Databeperkingen afzonderlijk beoordelen | Eerdere controles meldden onvoldoende historie/koersen; huidige geschiktheid moet per horizon en paperprotocol uit resultaten blijken |
| Supabase uitschakelen/wissen | Niet aangetoond | R2-activering is geen bewijs van uitschakeling of verwijdering van Supabase |

## Actueel uitvoeringsbewijs

De onderstaande productieruns gebruiken commit `921ddf6`. Dit is de laatste
productieketen die voor deze evaluatie is gecontroleerd; latere codewijzigingen
hebben hun eigen CI-bewijs en worden niet aan deze runs toegeschreven.

| Onderdeel | Uitvoering | Vastgesteld |
| --- | --- | --- |
| Featurebouw | [49044286860](https://github.com/Ronnyvdb2000/refactor/actions/runs/49044286860) | Geslaagd; selecties t/m 12 december, met expliciete waarschuwing voor ontbrekende bronnen |
| XGBoost | [49046552718](https://github.com/Ronnyvdb2000/refactor/actions/runs/49046552718) | Geslaagd; Telegram-verzending gelogd |
| Meta | [49046552667](https://github.com/Ronnyvdb2000/refactor/actions/runs/49046552667) | Geslaagd; waarschuwing over gedeeltelijke bronnen behouden |
| Parameter | [49046552665](https://github.com/Ronnyvdb2000/refactor/actions/runs/49046552665) | Geslaagd; metrics voor 5/10/20/30/60d met run-datum 11 december; afzonderlijke rapportjob bevestigt bezorging |
| Modelbeoordeling | [49048008601](https://github.com/Ronnyvdb2000/refactor/actions/runs/49048008601) | Geslaagd; geen conclusie over voorspellende meerwaarde |
| Paperopvolging | [49048008446](https://github.com/Ronnyvdb2000/refactor/actions/runs/49048008446) | Geslaagd; geen conclusie over voldoende historie of rendement |
| PostgreSQL 17-opslagtests na PR #94 | [49069351026](https://github.com/Ronnyvdb2000/refactor/actions/runs/49069351026) | Geslaagd; omvat runtime- en opslagcontroles |
| Repository-CI na PR #96 | [49072822787](https://github.com/Ronnyvdb2000/refactor/actions/runs/49072822787) | Geslaagd op `1624590`; vervangt geen productierun |

De precieze jobmetingen en bezorgbewijzen staan in het
[productiemeetrapport](project_r2_production_measurements_20261213.md).
`WAIT_DATA`, `insufficient_data`, `insufficient_history` en een geslaagde workflow
moeten afzonderlijk worden gelezen: technisch succes bewijst geen modelkwaliteit.

## Schrijfplek en herstel

Alle schrijvende projectruntimes publiceren onder de exclusieve
`project-r2-writer`-wachtrij en een gecontroleerde R2-lease. Downloads,
indicatorberekeningen en rapportage zijn voor verschillende routes buiten die
schrijfplek geplaatst. Dat verwijdert de exclusieve publicatiegrens niet.

| Laatst gemeten taak | Schrijflease | Herstel | Applicatie |
| --- | ---: | ---: | ---: |
| Featurebouw | 472,322 s | 209,921 s | 262,401 s |
| XGBoost | 196,933 s | 162,916 s | 34,017 s |
| Meta | 181,187 s | 149,995 s | 31,191 s |
| Parameter | 347,638 s | 132,131 s | 215,507 s |

De featurevoorbereiding duurde buiten de exclusieve publicatiejob 14m49s.
Van de start van die featureworkflow tot bevestigde parameterbezorging verliep
40m48s. Dit is geen totale bron-tot-paperdoorlooptijd. De meetrapporten
onderscheiden jobduur, wachttijd en leasebezetting; verschillen in werkvolume
staan een directe procentuele vergelijking met oudere runs in de weg.

PR #92 vermijdt een extra SQL-aanroep bij iedere ingevoegde/gewijzigde herstelrij.
PR #93 hergebruikt de geverifieerde checkpointdownload voor proefherstel.
PR #94 onderscheidt checkpointdownload, herstel/verificatie, capture-installatie,
journalherstel, ANALYZE en rolconfiguratie. Een volgende normale uitvoering moet
aantonen welke fase nog de grootste kostenpost is. De productiewinst van de
andere voorbereidings-/publicatiesplitsingen is evenmin overal afzonderlijk gemeten.

## Wat nog nodig is

Dit zijn de resterende acceptatiepunten; de hierboven bevestigde uitvoeringen
worden niet opnieuw als openstaand opgenomen.

| Soort | Resterend punt | Wanneer af te ronden |
| --- | --- | --- |
| Verificatie | Ontbrekende bronnen beoordelen en complete actuele brondekking aantonen | Manifest, peildatums en model-/paperuitvoer sluiten in één keten op elkaar aan |
| Verificatie | Herstelfasen en effecten van de splitsingen beoordelen | Normale productie-uitvoer met PR #94, plus een gemeten checkpointpublicatie met PR #93; vergelijkbare werkvolumes gebruiken |
| Acceptatie | Totale bron-tot-paperdoorlooptijd toetsen | Wachttijden en verwerking samen meten en beoordelen tegen een nog vast te leggen grens |
| Verificatie | Dekking van minder gebruikte onderzoeks-/onderhoudsroutes en hun vereiste notificaties bepalen | Gericht uitvoeringsbewijs per relevante route; de inventaris van 5 december is geen actuele wachtlijst |
| Data/onderzoek | Geschikte historie en koersen per modelhorizon en paperprotocol beoordelen | De betreffende resultaten onderbouwen geschiktheid; ontbrekende historie kan niet door een technische herstart worden opgelost |

Supabase uitschakelen of wissen blijft een afzonderlijke operationele beslissing
na controle van resterende afhankelijkheden en bewaarbehoeften. Er is in deze
evaluatie geen uitschakeling vastgesteld of uitgevoerd.

## Architectuur en bediening

Tickerlijsten voeden de bronbots. Featurebouw koppelt selecties aan technicals,
fundamentals en later beschikbare rendementen. Een bevestigd manifest bindt
vrijgegeven invoer en peildatums aan de bronrun. Scorers bewaken datum en dekking;
modelbeoordeling, paperopvolging en rapportage volgen hun eigen workflows.

PostgreSQL 17 draait tijdelijk op de runner. Gecontroleerde checkpoints en
transactiejournalen in R2 bewaren de duurzame stand. De legacy variabelenaam
`SUPABASE_DB_URL` kan binnen de R2-runtime een lokale PostgreSQL-verbinding
bevatten. De bronplanning gaat na afronding verder binnen de vastgelegde
cyclusgrenzen; losse crontijden garanderen geen complete keten.

| Onderwerp | Actuele technische documentatie |
| --- | --- |
| Runtime, herstel en leases | [PostgreSQL-runner](project_postgres_runner.md) |
| Bronplanning en cyclusgrenzen | [Pipelinebediening](pipeline_control.md), [avondvoortgang](pipeline_progression_20261212.md) |
| Dagdataketen en modelinvoer | [Featurepipeline](feature_pipeline.md), [invoercontroles](model_inputs.md) |
| Publicatiekwaliteit en paperprotocol | [Modelpublicatie](model_publication.md), [paperproef](paper_trial.md) |
| Verwijderde routes en behouden hulpmiddelen | [Workflowconsolidatie](workflow_consolidation.md) |

Yahoo-beschikbaarheid, historische fundamentals, overlappende rendementen,
selectie-effecten, meervoudige toetsen en aannames over kosten/liquiditeit blijven
inhoudelijke aandachtspunten. De opslagmigratie lost deze niet op.

## Historisch bewijs

De [vorige evaluatie](EVALUATION_history_20261204_13.md) bewaart de controles van
4 t/m 13 december, oude incidenten en toenmalige wachtrijen. De
[inventaris van 5 december](project_r2_complete_inventory_20261205.md) en
[eerdere statische routecontrole](project_r2_workflow_inventory.md) zijn eveneens
historische rapporten. Hun oude takenlijsten worden hier niet als huidige
planning herhaald. De historische MRA- en herstelbevindingen blijven in het
archief beschikbaar.
