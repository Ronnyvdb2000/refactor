# refactor

Python-repository voor aandelenscreening, technische en fundamentele features, forward returns, modeltraining en rapportage via GitHub Actions.

Deze handleiding beschrijft de code op `main`. De repository `Ronnyvdb2000/refactor-lab` is een afzonderlijk project; gebruik daarvoor eigen code, configuratie en documentatie.

## Productiestatus — 13 december 2026

De productieconfiguratie gebruikt **R2**. PostgreSQL 17 draait tijdelijk op de
Actions-runner; checkpoints en transactiejournalen worden duurzaam in R2 bewaard.

De nachtelijke keten van 13 december is technisch geslaagd: featurebouw,
parameter-, meta- en XGBoost-scoring, modelbeoordeling en paperopvolging.
XGBoost en het parameterrapport hebben verzendbevestigingen. De brondekking was
expliciet gedeeltelijk: `a_trade` en `a_trade_q` ontbraken in het vrijgegeven
manifest. Daarmee is volledige productieacceptatie nog niet aangetoond.

De [actuele evaluatie](docs/EVALUATION.md) bevat de centrale statuslijst,
uitvoeringsbewijzen en resterende verificatie- en datapunten. Deze handleiding
vat die status samen. Succesvolle uitvoering bewijst geen voorspellende meerwaarde.

De [workflowconsolidatie](docs/workflow_consolidation.md) verwijderde vijf oude
routes. De inventaris van 16 december 2026 telt 111 workflowbestanden; dit aantal
zegt niets over de ingeschakelde status of recente uitvoer. De [inventaris van 5 december](docs/project_r2_complete_inventory_20261205.md)
is historisch en bepaalt niet de huidige planning. Schrijfplek en herstel zijn
verbeterd; de productiewinst moet nog met vergelijkbare werkvolumes worden gemeten.

## Dataflow

1. Tickerlijsten (`data/tickers_*.txt`) vormen het universum voor de scanners.
2. Strategieën (`strats/bot_*.py`) produceren selecties en rapporten.
3. `refresh_sel_par.yml` bereidt de invoer voor en verrijkt `sel_par` via `maintenance/sel_par_direct.py`; productieopslag loopt via de voorbereide PostgreSQL-runtime en R2.
4. `sel_par_direct.labels()` berekent gerijpte rendementlabels binnen dezelfde keten. De drie losse feature-storeworkflows zijn uitgefaseerd en hebben geen cron.
5. Analyse- en modelscripts gebruiken deze gegevens voor evaluatie, training en scoring.
6. Workflows bewaren, afhankelijk van het script, CSV-bestanden, modelresultaten of andere rapporten en sturen notificaties.

De precieze invoer, uitvoer en eventuele schrijfacties verschillen per script. Lees vóór uitvoering de bijbehorende workflow en scriptopties.

## Structuur

Alle aanvullende documentatie staat in [docs/](docs/readme.md), met een overzicht van evaluaties, controlerapporten en tickercorrecties.

| Pad | Functie |
| --- | --- |
| [models/](models/) | XGBoost/LightGBM-training, scoring en opgeslagen modellen met metadata |
| [common/](common/) | Gedeelde indicatoren, koersdownloads, notificaties, tekst- en positiegroottefuncties |
| [tests/](tests/) | Tests voor gedeelde functies en verschillende bots |
| [strats/](strats/README.md) | Alle `bot_00*`- en `bot_01*`-strategieën en scanners |
| [combiners/](combiners/) | Combineerders van strategische signalen |
| [meta_models/](meta_models/) | Parameter- en meta-modellen, training, scoring en vergelijkingen |
| `scripts/bouw_*.py` | Feature-stores en forward returns |
| [weekly/](weekly/) | Weekrapporten a/x met gedeelde winnaaropslag, winnaarsanalyse en weekly-correlaties |
| [data/](data/) | Tickeruniversums, filter-masterlijsten, actieve lijsten en delisted-caches |
| [scripts/](scripts/) | Uitvoerbare tools voor tickerlijstvoorbereiding |
| [maintenance/](maintenance/) | Handmatige backfills en onderhoud |
| [analyses/](analyses/) | Rendements-, parameter-, portefeuille- en correlatieanalyses |
| [.github/workflows/](.github/workflows/) | Planning, dependencies, secrets en uitvoercommando's per taak |
| [EVALUATION.md](docs/EVALUATION.md) | Actuele architectuur, R2-uitvoeringsbewijs en openstaande acceptatiecriteria |
| [docs/controles/](docs/controles/) | Gerichte controlerapporten van afzonderlijke bots |

### Gedeelde functies

Importeer gedeelde functies via `from common import ...`. Deze exports worden pas bij gebruik geladen; `import common` laadt geen koersprovider of notificatiebibliotheek. De publieke exports staan in [common/__init__.py](common/__init__.py).

- [indicators.py](common/indicators.py): onder meer RSI, ATR, ADX, MACD, Bollinger Bands, stochastic, IBS en voortschrijdende gemiddelden.
- [io.py](common/io.py): tickerlijsten en `download_history`.
- [notify.py](common/notify.py): Telegram en e-mail.
- [sizing.py](common/sizing.py): positiegrootte, ATR-stops en transactiekosten.
- [features.py](common/features.py): gedeelde featurelijsten, modelhorizon en doelkolom voor analyses en meta-modellen.
- [db_logger.py](common/db_logger.py): gedeelde opslag van selecties via de projectdatabase, inclusief controles tegen dubbele invoer.
- [fundamentals.py](common/fundamentals.py): beschikbaarheidscontrole voor opgeslagen fundamentals.
- [horizons.py](common/horizons.py): horizons en kalenderembargo.
- [reports.py](common/reports.py): JSON-rapporten en optionele CSV-export.
- [text.py](common/text.py): veilige conversies, opmaak en links.

Niet ieder script gebruikt uitsluitend deze package. Controleer bij aanpassingen ook lokale implementaties en constanten. Het gedeelde kostenmodel gebruikt momenteel `max(15.0, bedrag * 0.0035)` voor een positief bedrag; dit is geen vaste kost plus percentage. Slippage is een afzonderlijke constante en wordt door `trade_cost` niet toegevoegd.

De combineerders staan in [combiners/](combiners/) en starten als Python-modules vanuit de hoofdmap. Zie [de controle en uitvoerinstructies](docs/combiners.md).

De weekly scripts starten eveneens als modules vanuit de hoofdmap. Zie [weekly: uitvoering en controle](docs/weekly.md). Beide rapporten bewaren hun eigen topvijf-stijgers boven 10% met historische parameters; overlap krijgt bronselectie `a,x`. De losse opvolgscan is vervallen. Telegram blijft behouden.

## Strategieën en modellen

De scanners omvatten onder meer CAN SLIM, Darvas Box, Dual Momentum, Minervini, Graham, Greenblatt, O'Shaughnessy, Fisher, VCP, mean reversion, Beurssignalen, co-integratie en verschillende XGBoost-varianten.

Belangrijke vervolgstappen in de pipeline:

| Script | Rol |
| --- | --- |
| [bot_041mV2.py](scripts/bot_041mV2.py) | Tickerselectie V2 |
| [a_trade.py](combiners/a_trade.py), [a_trade_q.py](combiners/a_trade_q.py), [a_trade_combi.py](combiners/a_trade_combi.py) | Combineren en rangschikken van signalen |
| [a_par_model.py](meta_models/a_par_model.py) | Parametermodel |
| [a_meta_model.py](meta_models/a_meta_model.py) | Evaluatie van het meta-model |
| [a_meta_model_train.py](meta_models/a_meta_model_train.py), [a_meta_model_score.py](meta_models/a_meta_model_score.py) | Training en scoring van het meta-model |
| [score_xgboost.py](models/score_xgboost.py) | XGBoost-scoring |
| [xLightgbmV2.py](models/xLightgbmV2.py) | LightGBM V2-training |
| [vergelijk_meta_par_horizons.py](meta_models/vergelijk_meta_par_horizons.py) | Vergelijking over rendementshorizonten |

De meta-modellen en hun vergelijkingsscripts staan in [meta_models/](meta_models/). Start ze vanuit de hoofdmap met `python -m meta_models.<scriptnaam>`; de workflows gebruiken deze moduleaanroep.

De handmatige technische opzoektool [A Top tickers](analyses/a_top_dist_sma50.py) staat in [analyses/](analyses/README.md). De workflow `run_top_dist_sma50.yml` start deze met `python -m analyses.a_top_dist_sma50`.

### Experimentele vergelijking van forward-returntoetsing

[forward_cohort_shadow.py](analyses/forward_cohort_shadow.py) vergelijkt de naïeve rijgewogen analyse met een proef op datumcohorten. Iedere unieke ticker krijgt één stem binnen een strategie/selectiedatum; daarna krijgt iedere waargenomen selectiedatum hetzelfde gewicht. Dit is een andere weging en kan dus een ander gemiddelde geven.

Handmatig binnen een geconfigureerde projectdatabase-runtime:

```bash
python -m analyses.forward_cohort_shadow --min-dates 30
```

De module opent een read-only verbinding en schrijft alleen JSON naar stdout. Er is geen nieuwe automatische workflow, Telegramverzending of koppeling aan scoring, modelpublicatie of selecties. De uitvoer vermeldt `shadow_only` en `validated_for_decisions=false`.

De proef gebruikt werkelijke kalenderafstanden en labeleinddatums voor een experimentele Bartlett-HAC-variantie. Zonder voldoende datumcohorten, minimaal drie niet-overlappende houdintervallen of geldige einddatums is de toets niet beschikbaar. Onbekende rendementen blijven onbekend en tellen mee in de dekkingscijfers; kalendergaten worden niet als nulrendement ingevuld. Conflicterende kopieën worden zichtbaar afgewezen.

BY-correctie geldt in deze proef gezamenlijk voor alle waargenomen strategieën en de vooraf vastgelegde horizons 5/10/20 dagen. Dit valideert de onderliggende p-waarden niet. De eerste simulatiekalibratie hieronder wijst invoering voor beslissingen af. De bestaande analyse blijft de huidige route; ontbrekende uitkomsten en benchmarkmeerwaarde zijn hiermee niet opgelost.

Offline herhalen zonder database of Telegram:

```bash
python -m analyses.calibrate_forward_cohorts --replicates 500 --seed 1729
```

**Eerste kalibratie: onvoldoende betrouwbaar voor beslissingen.** Zeven vooraf vastgelegde synthetische scenario's gebruiken twee strategieën met elk tien aandelen en horizons 5/10/20. Onderstaande cijfers gelden voor strategie 0, horizon 20, 240 selectiedagen en 500 herhalingen onder de nulhypothese. Het bedoelde ongecorrigeerde foutniveau is 5%; de intervallen zijn 95%-Wilsonintervallen voor de simulatiefrequentie.

| Scenario | Gewone rij-t-toets | Datumcohortprototype | 95%-interval prototype |
| --- | ---: | ---: | ---: |
| Onafhankelijke datumcohorten | 39,8% | 6,8% | 4,9–9,4% |
| Overlap en gedeelde marktschokken | 87,4% | 13,2% | 10,5–16,4% |
| Overlap en aanhoudende marktschokken | 88,0% | 15,0% | 12,1–18,4% |
| Willekeurig ontbrekende selectiedatums | 82,2% | 15,2% | 12,3–18,6% |

Bij aanhoudende marktschokken geeft ook gezamenlijke BY over de zes toetsen in 8,4% van de herhalingen minstens één valse melding (95%-interval 6,3–11,2%). Onder deze gezamenlijke nulhypothese is dat tevens de geschatte FDR. BY herstelt ongeldige p-waarden dus niet. Het scenario met echte effecten rapporteert de gemiddelde false discovery proportion apart; dit is niet hetzelfde als de kans op minstens één fout.

Met twintig selectiedagen is de kandidaat in alle herhalingen niet beschikbaar; dat wordt niet als geslaagde foutcontrole geteld. Verliesafhankelijke ontbrekende datums zijn een afzonderlijke selectiebiasproef, geen nulhypothesetoets op de resterende steekproef. De simulatie gebruikt Gaussische, opgetelde dagincrementen en bewijst niets over werkelijk aandelenrendement. Een andere onzekerheidsmethode, onafhankelijke vervolgkalibratie en vergelijking op echte gegevens zijn nog nodig. De prototypeformule is na deze uitkomst niet bijgesteld.

#### Tweede proef: vaste kalenderblokken

[forward_calendar_blocks.py](analyses/forward_calendar_blocks.py) is een afzonderlijke, uitsluitend via de simulatie onderzochte kandidaat. De blokken zijn verankerd op 1970-01-01 en hebben vooraf vastgelegde breedte `max(28, 4 × horizon)` kalenderdagen (28/40/80 dagen). Alleen labels waarvan selectie- en einddatum in hetzelfde blok liggen tellen mee. De uitvoer telt verwijderde grensoverschrijdende labels, behouden datums en waargenomen blokken. Er zijn minstens 30 behouden datums en vier waargenomen blokken vereist.

De toets gebruikt het gemiddelde van de blokgemiddelden en een t-verdeling met aantal blokken minus één vrijheidsgraden. Dit verandert de weging opnieuw: ieder waargenomen blok weegt even zwaar. Er is geen bewijs dat blokken bij werkelijke marktdata onafhankelijk zijn; ontbrekende uitkomsten, dun bezette blokken en regimeveranderingen blijven beperkingen.

```bash
python -m analyses.calibrate_forward_cohorts --estimator calendar-blocks --replicates 500 --seed 982451653
```

Deze tweede vaste seed verschilt van de eerste HAC-proef; dit is geen gepaarde methodevergelijking. Bij strategie 0 / 20 dagen zijn de ongecorrigeerde foutfrequenties:

| Nulscenario | Vaste blokken | 95%-Wilsoninterval |
| --- | ---: | ---: |
| Onafhankelijke datumcohorten | 4,2% | 2,8–6,3% |
| Overlap en gedeelde marktschokken | 4,2% | 2,8–6,3% |
| Overlap en aanhoudende marktschokken | 5,4% | 3,7–7,7% |
| Willekeurig ontbrekende selectiedatums | 4,4% | 2,9–6,6% |

Zonder ontbrekende datums blijven bij 20 dagen 160 van de 240 selectiedatums over, verdeeld over slechts vijf waargenomen blokken. Dat beperkte aantal blokken vraagt extra voorzichtigheid. Voor deze vier scenario's is iedere toets beschikbaar; de korte-historieproef blijft volledig onbeschikbaar. Gezamenlijke BY geeft bij aanhoudende marktschokken in 2,4% van de herhalingen minstens één valse melding (95%-interval 1,4–4,1%). Dit is bemoedigend, geen certificering van het foutniveau. Bij het vooraf vastgelegde synthetische effect van 3 procentpunt over 20 dagen detecteert de ongecorrigeerde toets slechts 34,6%: de robuustere onzekerheid heeft een duidelijke gevoeligheidskost. Verliesafhankelijke uitval blijft ook hier veel meldingen opleveren en wordt niet opgelost door de onzekerheidstoets.

De instellingen zijn na deze proef niet aangepast. Beide kandidaten blijven `validated_for_decisions=false`; er is geen wijziging aan de databasevergelijking of productieanalyse. De volgende stresstest onderzoekt extra staarten, afhankelijkheid en regimes; vergelijking op echte gegevens blijft nodig.

#### Stresstest: ook de vaste blokken zijn niet voldoende betrouwbaar

De derde vaste seed (`32452843`) onderzoekt vijf extra scenario's, elk 500 keer. De blokbreedtes, uitsluiting van grensoverschrijdende labels en minimumaantallen zijn niet gewijzigd.

```bash
python -m analyses.calibrate_forward_cohorts --estimator calendar-blocks --suite stress --replicates 500 --seed 32452843
```

| Scenario | Valse meldingen strategie 0 / 20d | 95%-Wilsoninterval | Minstens één valse BY-melding in zes toetsen |
| --- | ---: | ---: | ---: |
| Student-t(3)-schokken, gestandaardiseerd | 3,8% | 2,4–5,9% | 0,4% |
| Langdurige marktafhankelijkheid, AR(1) φ=0,98 | 15,0% | 12,1–18,4% | 20,8% |
| Volatiliteitssprong van schaal 0,3 naar 3 | 0,6% | 0,2–1,7% | 0,0% |
| Willekeurige driftregimes van 60 sessies | 13,8% | 11,1–17,1% | 15,8% |
| Dezelfde langdurige afhankelijkheid, 1.260 selectiedagen | 18,4% | 15,2–22,0% | 23,2% |

Het bedoelde ongecorrigeerde foutniveau blijft 5%. Over alle zes toetsen bereikt het scenario met langdurige afhankelijkheid 41,2% bij strategie 0 / 5d; uitsluitend de 20d-kolom bekijken zou die zwakte verhullen. Bij 1.260 selectiedagen blijven voor 20d 820 datums en 23 blokken over, maar het foutniveau blijft te hoog. Meer historie alleen repareert de afhankelijkheidsaanname niet. Ook gezamenlijke BY biedt hier geen oplossing.

De driftregimes hebben nul verwachte drift over de gesimuleerde ensembleverdeling, maar individuele histories kunnen lang een lokale drift houden. De volatiliteitsproef heeft nul conditioneel gemiddelde in beide regimes. De zeer lage meldingsfrequentie bij de volatiliteitssprong bewijst geen bruikbare detectiekracht; nul meldingen in 500 herhalingen bewijst evenmin een werkelijk foutniveau van nul.

**Conclusie: beide kandidaten zijn ongeschikt voor beslissingen op basis van deze kalibratie.** De blokkenmodule vermeldt daarom ook `calibration_status=stress_tests_failed`. Ze blijft een geïsoleerd onderzoeksexperiment. Een vervangende methode vereist expliciete aannames over afhankelijkheid en stationariteit, nieuwe vooraf vastgelegde kalibratie en onderzoek van echte data; blokbreedtes bijstellen op deze uitkomsten zou geen onafhankelijke validatie zijn.

### Feature-stores

De actieve route is [refresh_sel_par.yml](.github/workflows/refresh_sel_par.yml), met voorbereiding in [prepare_sel_par.py](maintenance/prepare_sel_par.py) en verrijking/labelbouw in [sel_par_direct.py](maintenance/sel_par_direct.py). Modellen lezen deze invoer uit `sel_par` via [sel_par_inputs.py](common/sel_par_inputs.py).

De losse workflows `run_generieke_technicals.yml`, `run_generieke_fundamentals.yml` en `run_forward_returns.yml` hebben alleen `workflow_dispatch`. Ze voeren [retired_feature_builder.py](maintenance/retired_feature_builder.py) uit, stoppen bewust met een foutmelding en verwijzen naar de dagelijkse keten. Ze vullen de oude featuretabellen niet meer aan.

De modules [bouw_generieke_technicals.py](scripts/bouw_generieke_technicals.py) en [bouw_generieke_fundamentals.py](scripts/bouw_generieke_fundamentals.py) bevatten nog rekenfuncties die de actieve keten importeert. Hun zelfstandige bouwroutes zijn uitgefaseerd. [bouw_forward_returns.py](scripts/bouw_forward_returns.py) behoort tot de oude route; de actuele labels komen uit `sel_par_direct.labels()`.

Forward returns zijn pas beschikbaar nadat de betreffende horizon verstreken is. Veel tickers op weinig datums vervangen geen langere historie. Controleer ook dat koersaanpassingen, peildatums en rendementseenheden overeenkomen tussen builders en modellen.

V3- en V4-training gebruiken een [kwaliteitsblokkade vóór modelpublicatie](docs/model_publication.md). Een zwakke of niet eerlijk vergelijkbare kandidaat krijgt `HOLD`; het bestaande model blijft behouden.

## LightGBM V2

De workflow [XLightGBM V2 Trading Model](.github/workflows/run_02XLightGBM%20V2%20Trading.yml) start `models.xLightgbmV2` met Python 3.11. Deze workflow wordt wekelijks vanaf zondag 02:15 UTC toegelaten en kan ook handmatig worden gestart. Een latere afgeronde featurebouw activeert een nieuwe poging zolang die week geen modeljob is geslaagd. De broncontrole loopt vóór de schrijfqueue en het R2-herstel; de geaccepteerde bronrun, poging en commit blijven vastgezet voor de bindende databasecontrole. De bestaande Telegram- en e-mailrapportage blijft actief.

Het model:

- gebruikt standaard de horizons `10d,30d,60d`;
- koppelt `generieke_technicals` en gededupliceerde `forward_returns` op ticker en datum;
- gebruikt elf technische features;
- voorspelt standaard of het rendement boven de mediaan van dezelfde datum ligt (`--target excess`);
- ondersteunt `--target abs` voor een positief absoluut rendement;
- splitst chronologisch, met standaard een embargo van `ceil(horizon * 7 / 5) + 2` kalenderdagen;
- rapporteert onder meer AUC, IC en top-20%-rendementen.

De rendementsopmaak in dit script verwacht forward returns in procentpunten: `2.5` wordt `2.5%`. Fracties zoals accuracy worden afzonderlijk met 100 vermenigvuldigd.

### Eerst databeschikbaarheid controleren

[lightgbm_v2_preflight.py](common/lightgbm_v2_preflight.py) controleert de buitenste train/test-split zonder training of databasewijzigingen:

```bash
python -m common.lightgbm_v2_preflight --database --output preflight.json
```

Of met een CSV met `ticker`, `datum`, de elf features en de drie forward-returnkolommen:

```bash
python -m common.lightgbm_v2_preflight --csv trainingsdata.csv
```

`WAIT_DATA` betekent dat meer bruikbare historie nodig is. `READY` betekent alleen dat de gecontroleerde buitenste split uitvoerbaar is; interne validatie en modelkwaliteit moeten daarna nog worden beoordeeld. Een geslaagde workflow bewijst op zichzelf niet dat alle horizons een model hebben opgeleverd.

### Training uitvoeren

Gebruik voor productie de R2-route in de V2-workflow. Die bereidt PostgreSQL, herstel uit R2 en duurzame commits voor. Onderstaande modulecommando's beschrijven de applicatie-opties; start ze alleen binnen een daarvoor voorbereide databaseomgeving. Alleen een `SUPABASE_DB_URL` instellen activeert geen R2-runtime.

```bash
python -m models.xLightgbmV2 --horizons 10d --geen-notify
python -m models.xLightgbmV2 --geen-notify
```

Modelbundels komen in `models/`; rapporten standaard in `results/` (rapportmap aanpasbaar via `RESULTS_DIR`):

- `models/lightgbmV2_<h>_model.pkl`
- `lightgbmV2_<h>_feature_importance.json`
- `lightgbmV2_<h>_correlations.json`
- `lightgbmV2_<h>_test_predictions.json`
- `lightgbmV2_summary.txt`

Een modelbundel bevat `model` voor evaluatie en `model_full` voor productie. De workflow uploadt de rapporten uit `results/` en de modelbundels uit `models/` als Actions-artifact met een bewaartermijn van 30 dagen. Controleer de samenvatting en bestanden per horizon.

## CatBoost

De wekelijkse [CatBoost V1-proef](docs/catboost.md) evalueert kandidaten voor 10/30/60 handelsdagen met chronologisch embargo, een relatief controlemodel en kwaliteitsadvies. De proef wordt wekelijks vanaf zondag 03:15 UTC toegelaten en blijft handmatig startbaar. Na een geblokkeerde poging kan een latere featurebouw de proef opnieuw activeren. Een geslaagde modeljob sluit de automatische weekuitvoering af; handmatige starts blijven expliciet mogelijk. JSON-rapporten en toegelaten kandidaatmodellen worden als Actions-artifact bewaard; Telegram rapporteert de uitkomst. De proef vervangt de bestaande productie-scorer niet.

Een vroege blokkade of technische fout bij LightGBM/CatBoost krijgt een afzonderlijke Telegram-foutmelding buiten de R2-schrijfqueue. De melding verwijst naar de Actions-run; ontbrekende verzendbevestiging blijft daar als fout zichtbaar. Een week zonder nieuwe training start geen extra modelbeoordeling. Deze regeling bewijst geen modelkwaliteit: `WAIT_DATA` en `HOLD` blijven inhoudelijke uitkomsten die in het modelrapport moeten worden gelezen.

Handmatige LightGBM-/CatBoost-proeven tellen niet als automatische weekuitvoering, omdat zij een afwijkende horizon of doelinstelling kunnen gebruiken. De automatische weekcontrole gebruikt de bewaarde GitHub-run- en jobhistorie; verwijdering van die historie kan een nieuwe uitvoering toelaten.

## Automatische modelvervolging

Ook XGBoost V3/V4-training, meta-walk-forward en de meta-labelingclassifier volgen nu featurebouw. Een latere featurebouw kan een geblokkeerde poging alsnog activeren; na een geslaagde automatische modeljob wordt dezelfde periode overgeslagen. De bestaande dag-/weekfrequentie, handmatige opties, invoercontroles en foutmeldingen blijven behouden. De vroege controle staat vóór de R2-schrijfqueue. Zie [modeltraining na featurebouw](docs/model_training_handoff.md) voor de UTC-grenzen, peildatums en beperkingen.

## Onderzoekslaag

De [onderzoekslaag](docs/quantify_principles.md) scheidt signalen van fictieve portefeuille-allocatie, met ATR-stops, kosten en blootstellingslimieten. De dagelijkse USD-simulatie leest selecties alleen-lezen, bewaart mandjes in een apart logboek en rapporteert naar Telegram om 07:17 UTC. [Opvolging na 10/30/60 handelsdagen](docs/research_followup.md) draait dagelijks om 07:47 UTC. Code, configuratie en tests staan op `main`; er is geen afhankelijkheid meer van de onderzoeksbranch. Er worden geen orders uitgevoerd.

## Installatie en configuratie

Voer scripts vanuit de repository-root uit, zodat relatieve ticker- en uitvoerpaden kloppen. Python 3.11 wordt onder meer door de V2- en feature-storeworkflows gebruikt.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

Kies daarna het dependencyprofiel van de specifieke workflow. `python -m pip install -r requirements.txt` installeert de standaard botomgeving. Gedeelde versies voor bots, analyse en CI staan in [requirements-runtime-constraints.txt](requirements-runtime-constraints.txt); de numerieke versies staan in [requirements-numerical.txt](requirements-numerical.txt). De profielbestanden includeren deze constraints. Ook losse workflow-installaties gebruiken ze. Modelprofielen behouden hun eigen estimatorversies; TradingAgents draait afzonderlijk met pandas 3. Zie [dependencybeheer](docs/dependencies.md) voor de profielen en de updateprocedure.

Veelgebruikte omgevingsvariabelen:

| Variabele | Gebruik |
| --- | --- |
| `PROJECT_DB_BACKEND` | Expliciete backendkeuze; productie gebruikt `r2` |
| `R2_ENDPOINT_URL`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` | R2-opslagcredentials voor de voorbereide runtime |
| `SUPABASE_DB_URL` | Legacy verbindingsnaam die sommige modules intern behouden; bij R2 verwijst de voorbereide runtime naar tijdelijke lokale PostgreSQL |
| `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID` | Telegram-notificaties waar ingeschakeld |
| `EMAIL_USER`, `EMAIL_PASS`, `EMAIL_RECEIVER` | E-mailrapporten waar ingeschakeld |
| `RUN_URL` | Link naar de Actions-run, onder meer in V2 |
| `RESULTS_DIR` | Alternatieve resultaatmap voor LightGBM V2 |

De vereiste variabelen en extra providerconfiguratie verschillen per workflow. Bewaar geheime waarden in GitHub Actions Secrets of de lokale omgeving, niet in broncode.

## GitHub Actions

De [centrale pipelinebediening](docs/pipeline_control.md) neemt de losse crons van 29 bronbots over. Na afronding van een bronrun start hij de volgende, met één beheerde bronrun tegelijk; een kwartiercontrole dient als vangnet. De avondketen gaat na de gezamenlijke toelatingsgrens door op afronding; afzonderlijke oude avondtijdstippen veroorzaken geen extra wachttijd. Ochtend- en intraday-datamomenten blijven behouden. Actieve en wachtende runs tellen mee. `status` toont alleen het overzicht, `next` bedient een handmatige volgende batch. Featurebouw en model/paper-vervolgtriggers blijven behouden. De featurebouw wacht buiten het exclusieve R2-schrijfslot en controleert daarna de duurzame bronmanifests opnieuw.


Zie het [volledige workflowoverzicht](docs/workflow_planning.md) en de [controle van runbeveiliging, planning en Git-publicatie](docs/controles/controle_workflow_planning_20261115.md).

De repository bevat zowel geplande als handmatig startbare workflows. De YAML-bestanden beschrijven de triggers; de feitelijke ingeschakelde status en recente uitkomsten controleer je op de [Actions-pagina](https://github.com/Ronnyvdb2000/refactor/actions).

Voorbeelden van de huidige YAML-configuratie:

| Taak | Planning / uitvoering |
| --- | --- |
| Dagelijkse featurebouw (`refresh_sel_par`) | Dagelijks 02:45 UTC; herstelpogingen 08:15, 12:15 en 16:15 UTC; handmatig startbaar |
| Losse generieke technicals/fundamentals | Uitgefaseerd; geen cron. Handmatige start stopt met uitleg over `refresh_sel_par.yml` |
| Losse forward returns | Uitgefaseerd; geen cron. Labelbouw gebeurt binnen de `sel_par`-keten |
| Kritische selectie | Maandag–vrijdag 19:45 UTC en handmatig; commando `python -m strats.bot_00kr live` |
| LightGBM V2 | Zondag 02:15 UTC en handmatig |
| CatBoost V1 kandidaat-evaluatie | Zondag 03:15 UTC en handmatig; Telegram-rapport |

Naast de Yahoo-wachtrijen gebruiken R2-schrijftaken de gedeelde exclusieve wachtrij `project-r2-writer`. Die kan bronbots, featurebouw en modellen alsnog achter elkaar laten wachten. De gedeelde koersdownloader gebruikt maximaal vier workers.

Het parametermodel, productie-XGBoost- en Ridge-meta-scoring starten automatisch na een geslaagde `sel_par - dagelijkse onderzoekstabel`-run op `main`, met het manifest en de peildatum van die bronrun. Nieuwere selecties wachten op een volgende bouwrun; per toegelaten datum blijven de bestaande dekkingscontroles vereist. De zondagse meta-hertraining blijft apart. Zie [de dagdataketen](docs/feature_pipeline.md).

Ridge-meta- en productie-XGBoost-scoring controleren [datum en invoerdekking vóór publicatie](docs/model_inputs.md). Voor weekendselecties wordt uitsluitend de voorafgaande vrijdag als koersdatum gebruikt; beide datums worden vermeld. Op werkdagen blijft dezelfde datum vereist.

Cron-tijden zijn UTC; de Belgische lokale tijd verschilt met zomer- en wintertijd. Losse tijdschema's garanderen geen afhankelijkheidsvolgorde: controleer voltooiing van de benodigde databouw vóór een modelrun.

Sommige workflows schrijven CSV-bestanden terug naar GitHub en hebben daarom `contents: write`; andere gebruiken alleen leestoegang. Vermijd gelijktijdige runs die dezelfde bestanden of databasegegevens wijzigen.

## Tests en onderhoud

Installeer `pytest` en de dependencies voor de te testen modules.

```bash
python -m pytest tests/ -v
python -m pytest tests/test_lightgbm_v2_preflight.py -v
```

De testverzameling groeit; deze handleiding legt geen vast aantal geslaagde tests vast. Een import of een live-run is geen vervanging voor tests en kan bij scripts met uitvoer op moduleniveau neveneffecten hebben.

Bij verdere wijzigingen:

- Controleer eerst het concrete script én de bijbehorende workflow.
- Beoordeel modelresultaten per horizon, datumbereik, embargo en hoeveelheid onafhankelijke historie.
- Houd rekening met ontbrekende of gewijzigde Yahoo Finance-data.
- Controleer per analyse hoe overlappende rendementen en meerdere toetsen worden behandeld.
- Controleer database- en bestandsgebruik voordat dezelfde pipeline vanuit een andere repository wordt gestart.
- Gebruik `docs/controles/controle_*.md` voor gerichte controles en `docs/EVALUATION.md` voor de gedateerde productiestatus; actuele code en uitvoeringsbewijs bepalen de huidige status.

De centrale bronplanning gebruikt nu een vaste volgorde (`config/pipeline_policy.json`), één bot tegelijk en maximaal drie pogingen (eerste + twee herpogingen). Na uitputting gaat de onafhankelijke bronplanning verder; duurzame featurecontroles blijven vereist. Nieuwe R2-bronjobs stoppen na maximaal 90 minuten per poging; oude wachtende runs behouden hun oude code en limieten.

De centrale sturing meldt langdurige bronblokkades, overgeslagen mislukte runs en stuurfouten via Telegram. Verzendbewijzen in een Actions-cache beperken herhaalde meldingen; `pipeline_alerts.json` bewaart de bezorgstatus. Een Telegram-storing blokkeert geen bronstarts.

De centrale workflow heeft nu `restart_day` met een verplichte UTC-`selection_date`: behoud van geslaagde slots, opnieuw starten van geannuleerde/ontbrekende slots en automatische voortzetting via expliciete GitHub-slotlabels. Bestaande mislukte slots vragen gericht herstel; de herstart vervalst geen historische beschikbaarheid. GARP/Hoogland dagelijks (`run_01hoogl.yml`) blijft de eerste avondbron.
