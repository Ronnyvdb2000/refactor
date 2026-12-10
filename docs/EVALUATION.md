# refactor — Evaluatie en productieacceptatie

Statuscontrole: **4 december 2026**. Dit document vervangt de eerdere globale fase-inschatting. Runstatussen hieronder zijn een momentopname; controleer de gekoppelde uitvoeringen voor latere wijzigingen.

## Aanvulling — workflowinventaris 5 december 2026

De [volledige inventaris](project_r2_complete_inventory_20261205.md) omvat alle 111 workflowbestanden en 300 recente Actions-runs. De vier handmatige tools `a_voorl`, `backfill_rank_kolommen`, `run_top_dist_sma50` en `backfill` bereiden nu een R2-runtime voor. Hun dry-rundefaults en bestaande notificatieopties blijven behouden. Ze zijn in deze wijziging niet live uitgevoerd. De volgende controleronde heeft deze 12 punten behandeld: 10 actieve workflows kregen een voorbereide R2-route en 2 workflows bleken al uitgeschakeld. Voor de 10 nieuwe routes ontbreekt nog live-uitvoeringsbewijs; 10 andere workflows vereisen nog afzonderlijke beoordeling. Zie de inventaris voor de concrete namen en beperkingen. De oudere momentopname hieronder blijft historisch uitvoeringsbewijs.

## Wachtrij en bediening — aanvulling 5 december

Het [GitHub-bedieningspunt](pipeline_control.md) neemt nu de crons van 29 bronworkflows over met sturing na elke bronafronding, een kwartiercontrole als vangnet en één actieve/wachtende beheerde bronrun. De oorspronkelijke datatijden staan in `config/pipeline_sources.json`. Ochtend- en avondslots blijven onderscheiden; Superbot ontvangt zijn EU/NA-regio. Featurebouw en model/paper-triggers blijven behouden. Oude wachtrij-items worden meegeteld en niet geannuleerd. De featurebouw wacht buiten het exclusieve R2-schrijfslot en controleert daarna de duurzame bronstatus opnieuw. Minder wachtrij en een volledige keten vóór de ochtend moeten nog in productie worden aangetoond.

## R2-schrijfplek — controle 6 december 2026

**Gedeeltelijk uitgevoerd; het acceptatiecriterium blijft open.** Gecontroleerd op productiecommit `b2de97a7d87e3302673ae4eeda05ba4647cb5f42`.

| Onderdeel | Vastgestelde status |
| --- | --- |
| Wachten op bronbots buiten de schrijfplek | Aanwezig: `source-preflight` gaat vooraf aan `refresh-r2`; alleen die laatste job vraagt `project-r2-writer` aan. [Run 47607120805](https://github.com/Ronnyvdb2000/refactor/actions/runs/47607120805) wachtte bij deze controle in de preflight, zonder de schrijfplek aan te vragen. |
| Verrijking zelf versnellen | De nieuwe route bereidt providerdata en indicatoren buiten de exclusieve schrijfplek voor, met maximaal twee tickers tegelijk. De schrijfjob past resultaten toe op de opnieuw herstelde actuele database, zonder providerdownloads of pauze per ticker. De productierun hieronder bevestigt dat providerverkeer uit de schrijfplek is gehaald, maar nog geen korte verwerking. |
| Herstelkosten beperken | De checkpointgrens is verlaagd van 5000 naar 1000 transacties. De runner maakt ook na een gewone applicatiefout een verschuldigd, geverifieerd checkpoint van veilig opgeslagen voortgang; fatale opslagfouten en annuleringen blijven uitgesloten. Dit vereist nog productiebevestiging. In [refresh-poging 2](https://github.com/Ronnyvdb2000/refactor/actions/runs/47546066943/attempts/2) kostte journaalherstel van 2405 transacties circa 19 minuten. |
| Kortere bezetting in productie bewezen | Nee: de genoemde refresh verwerkte daarna 984 tickers in circa 68 minuten en blokkeerde de vrijgave op 706/1181 bruikbare technische snapshots. Dit was geen geslaagde keten. |

Beperkt parallel ophalen van providerdata en berekenen van indicatoren zijn nu geïmplementeerd in `prepare-r2`, voorafgaand aan de exclusieve `refresh-r2`-job; productieacceptatie volgt pas na een geslaagde uitvoering. Actuele technische verrijking scheiden van historische labels blijft open. Een afzonderlijke handmatige workflow `project_r2_checkpoint.yml` kan onder de bestaande exclusieve schrijflock het actuele journaal omzetten in een nieuw, volledig geverifieerd checkpoint. Oude herstelpunten worden behouden. Na een geslaagde checkpointpublicatie start de nieuwe journaalketen op nul; dit maakt een mislukte applicatietaak niet geslaagd. De runner volgt ook een nieuw checkpoint dat tijdens het wachten op de lease is gepubliceerd. De nieuwe voorbereiding herstelt daarnaast een tijdelijke, vastgelegde databasekopie buiten de schrijflock. Dit voegt voorbereidingswerk toe maar laat andere R2-schrijftaken ondertussen doorstromen. De schrijfjob herstelt de actuele productiestand opnieuw: een voorbereidingskopie wordt nooit teruggepubliceerd. Ontbrekende tickers of onvoldoende historie in het voorbereidingsartifact blokkeren de vrijgave; onder de schrijflock volgt geen providerfallback. `results/sel_par_prepare.json` en `results/project_r2_writer_timing.json` maken voorbereiding, herstel en schrijfplekbezetting meetbaar. De technische datumreparatie uit [PR 51](https://github.com/Ronnyvdb2000/refactor/pull/51) is wel samengevoegd, maar bewijst geen kortere bezettingsduur.

[Run 47613572194](https://github.com/Ronnyvdb2000/refactor/actions/runs/47613572194) op commit `beeeb7b` hield de schrijfplek 9504,746 seconden bezet: 1821,619 seconden herstel en 7683,127 seconden applicatieverwerking. De 1635 tickers zijn verwerkt zonder providerverkeer onder de schrijflock. De vrijgave faalde daarna op de tweede, geaggregeerde dekkingscontrole; dit is geen geslaagde keten.

De nieuwe optimalisatie bundelt uitsluitend voorbereide tickers in transacties van maximaal 20 tickers, met een flush na 200 rijen of 15 seconden verwerking tussen tickergrenzen. Eén grote ticker blijft één transactie, zoals voorheen. Savepoints draaien bij een gewone tickerfout alleen die ticker terug; eerdere geslaagde tickers in de batch worden alsnog opgeslagen. Bij een procescrash moet alleen de nog niet bevestigde batch opnieuw worden verwerkt. Fatale opslagfouten blijven fataal. De planning leest alleen benodigde kolommen, zonder de grote strategie-JSON. Een identieke status zonder nieuwe data wordt binnen dezelfde UTC-dag niet opnieuw geschreven; een nieuwe dag houdt de retryvolgorde actueel. `sel_par_refresh.json` rapporteert planning, lezen van voorbereide data, berekeningen, SQL en commits; iedere batch meldt voortgang. De checkpointregeling uit PR 55 blijft behouden.

Bij een v2-manifest bepaalt de nieuwste selectiedag de minimale dekking van 80%. Oudere dagen onder 80% geven een waarschuwing en blijven volledig in de dekkingsdiagnostiek staan. Onbruikbare snapshots tellen niet als geschreven rijen; openstaande verwerking, onjuiste totalen, ontbrekende onderdelen en ongeldige herkomst blijven blokkerend. Het oudere manifestcontract behoudt zijn geaggregeerde grens. Productiewinst en een geslaagde vrijgave moeten nog worden aangetoond.

Voor afronding zijn afzonderlijke metingen nodig van wachten, herstel, verrijking en publiceren, gevolgd door een geslaagde dagelijkse keten binnen een vastgelegde tijdsgrens. Minder wachten buiten de schrijfplek is op zichzelf onvoldoende bewijs dat de bezettingsduur is verkort.

## MRA-tickerfilter: voorbereiding buiten de R2-schrijfplek

De wekelijkse MRA-filter gebruikt een afzonderlijke `prepare-r2`-job voor koersdownloads, fundamentals, filterberekeningen en A/B-waarnemingen. Deze job heeft geen databaseverbinding, R2-sleutels of Telegram-sleutels en gebruikt de Yahoo-full-wachtrij. Fundamentals worden in vaste volgorde met maximaal twee gelijktijdige opvragingen voorbereid; bij een 429 stopt de voorbereiding vóór de volgende batch. Filtercriteria en de drie-wekenregel blijven behouden.

Alleen `filter_tickers-r2` vraagt de exclusieve schrijfplek aan. Die job valideert herkomst, run/poging, protocol, bronbestanden, controlesommen en ouderdom van het voorbereidingsartifact en publiceert de oorspronkelijke waarnemingen in batches van 100. Providers en indicatorberekeningen worden niet opnieuw aangeroepen. Bestaande immutable observaties moeten bij een herpoging exact dezelfde hash hebben. A/B-fouten blijven als gedeeltelijke dekking zichtbaar en veranderen de actieve filter niet; fatale R2-publicatiefouten stoppen de workflow. De observatiedatums blijven die van de voorbereiding, ook wanneer publicatie later plaatsvindt.

Een derde job past de voorbereide tickerbestanden toe, publiceert ze via de bestaande conflictbewuste Git-helper en verstuurt daarna het oorspronkelijke filterrapport. Deze job bezet de R2-schrijfplek niet. Bij een mislukte voorbereiding of fatale publicatiefout worden geen voorbereide tickerbestanden vrijgegeven. De succesvolle voorbereidingspoging levert de artifactnaam en poging door, zodat een failed-jobs-herstart hetzelfde artifact valideert.

Automatische tests controleren equivalente filterbestanden, maximaal twee providerworkers en stop op throttling, afwijzing van gewijzigde/stale artifacts en een echte PostgreSQL/R2-herstart met exact behouden observaties. Kortere totale doorlooptijd en kortere schrijfplekbezetting zijn nog niet in productie bevestigd. De wijziging werkt pas voor nieuw gestarte runs op de samengevoegde code; een al lopende run blijft zijn oorspronkelijke code uitvoeren.

### MRA: begrensd wachten en hervatten bij Yahoo-beperking

De voorbereiding bewaart geslaagde koersbatches, fundamentals, suffixcontroles en berekende A/B-waarnemingen direct als checksummed JSON. Bij een 429 volgen maximaal drie herpogingen, na 60, 180 en 600 seconden. Herpogingen gebruiken één fundamentals-worker. Een stop tijdens suffixcontrole, koersdownload of fundamentals mag geen afwijzing of delisting veroorzaken. Andere API-fouten blokkeren de voorbereiding eveneens, zonder ze als aandelenbeoordeling te gebruiken.

Iedere herpoging herstelt eerst de oorspronkelijke bron- en masterbestanden. Daardoor wordt de drie-wekenregel niet opnieuw toegepast op de reeds gewijzigde tijdelijke master. De berekening wordt uit die uitgangsstand hernomen met de eerder geslaagde inputs, zonder die tickers opnieuw bij Yahoo op te vragen; oorspronkelijke A/B-observatietijden blijven behouden. De voortgang wordt ook na een mislukte poging als artifact bewaard en bij een herstart van dezelfde Actions-run teruggeladen. Deze voortgang is alleen geldig voor dezelfde run, code, protocol en UTC-brondag, maximaal 24 uur. Bij onjuiste herkomst, corruptie of ouderdom stopt de verwerking. Na uitgeputte herpogingen wordt geen succesvol voorbereidingsartifact of gewijzigd tickerbestand vrijgegeven.

Dit beperkt herhaald werk en foutieve uitsluitingen; Yahoo kan aanvragen nog steeds tijdelijk weigeren. Bestaande, al gepubliceerde resultaten van oude code worden door deze wijziging niet automatisch gecorrigeerd.

De oude Nitro-run `47636429029` is op 6 december om 16:08 UTC geannuleerd. De oude `if: always()`-stap publiceerde daarna toch de gedeeltelijke filterupdate `d1fd214`. De live-log bevatte Yahoo-beperkingen die als afwijzing of verwijdering werden verwerkt. De gegenereerde tickerbestanden worden daarom hersteld naar de voorafgaande stand `a771b8d`; de geannuleerde update blijft in de Git-geschiedenis bewaard. Ook de legacy publicatiestap vereist voortaan een geslaagde scan. Dit herstel wijzigt geen opgeslagen R2-onderzoekswaarnemingen en claimt geen succesvolle nieuwe filterrun.

## Oordeel

**R2 is de actieve productiebackend; de volledige dagelijkse keten is nog niet afgevinkt.** Er is uitvoeringsbewijs voor meerdere productietaken, inclusief een echte paper-cyclus en de vijf resterende modelcontroles. Meta-herstel, actuele brondekking en een aanvaardbare totale doorlooptijd blijven open.

Een groene workflow betekent dat de taak technisch is uitgevoerd. `WAIT_DATA`, `insufficient_data` en `insufficient_history` zijn beperkingen van de beschikbare data; ze bewijzen geen modelkwaliteit of winstgevendheid.

## Architectuur en gegevensstroom

1. Tickerlijsten in `data/` vormen het universum.
2. Bronbots in `strats/` produceren selecties en bijbehorende parameters.
3. Featurebouw verrijkt de gegevens met technicals, fundamentals en forward returns.
4. Een bevestigd featuremanifest koppelt de vrijgegeven selectiedag aan de gebruikte bronrun.
5. Parameter-, meta- en XGBoost-modellen lezen deze invoer met hun dekkings- en datumcontroles.
6. Modelbeoordeling, paper-opvolging en Telegram-/e-mailrapportage volgen via de bijbehorende workflows.

[De productieconfiguratie](../config/project_runtime.json) gebruikt `backend=r2`, namespace `project/v1` en goedgekeurde productieactivering. PostgreSQL 17 draait tijdelijk op de runner; checkpoints en transactiejournalen worden duurzaam naar R2 geschreven. SQL-bewaking en een exclusieve schrijver beschermen deze opslagroute. Sommige modules behouden de legacy variabelenaam `SUPABASE_DB_URL`; binnen de voorbereide R2-runtime is dit een lokale PostgreSQL-verbinding.

De gecontroleerde backendgestuurde R2-uitvoeringen slaan hun Supabase-job over. Dit is geen bewijs dat iedere historische, onderzoeks- of onderhoudsworkflow al afzonderlijk in productie is gevalideerd. Supabase is hiermee ook niet aantoonbaar uitgeschakeld of gewist.

## Bevestigd uitvoeringsbewijs

| Onderdeel | Bewijs | Uitkomst en beperking |
| --- | --- | --- |
| Featurebouw | [47217406244](https://github.com/Ronnyvdb2000/refactor/actions/runs/47217406244) | Selecties t/m 2 december vrijgegeven; gedeeltelijke brondekking expliciet vermeld. |
| XGBoost-scoring | [47229964490](https://github.com/Ronnyvdb2000/refactor/actions/runs/47229964490) | 282 instrumenten, 846 scores voor 10d/30d/60d opgeslagen; Telegram en e-mail bevestigd. |
| Parameterherstel | [47271711350](https://github.com/Ronnyvdb2000/refactor/actions/runs/47271711350) | 50 picks over vijf horizons opgeslagen; Telegram bevestigd. Herstel was gericht op de eerder geannuleerde poging. |
| Modelbeoordeling | [47238755531, poging 2](https://github.com/Ronnyvdb2000/refactor/actions/runs/47238755531/attempts/2) | R2-uitvoering geslaagd; 21.984 scores, 176 cohorten, 140 complete cohorten, 0 vergelijkingen; kostenscenario 20 basispunten. |
| Vijf resterende modelcontroles | [47270301927](https://github.com/Ronnyvdb2000/refactor/actions/runs/47270301927) | Gecontroleerde LightGBM, gecontroleerde XGBoost, 10d-vergelijking, alle-horizonsvergelijking en diagnose uitgevoerd. Onder meer 60d meldt onvoldoende data/geen folds. |
| Echte paper-cyclus | [47173368161](https://github.com/Ronnyvdb2000/refactor/actions/runs/47173368161) | `paper-r2` geslaagd; Supabase-job overgeslagen. Uitvoer blijft `insufficient_history`; v1 meldt ook ontbrekende koersen voor DV. Geen aangetoond portefeuillerendement. |
| Native opslagtests | [47271844476](https://github.com/Ronnyvdb2000/refactor/actions/runs/47271844476) | 211 tests met PostgreSQL 17 geslaagd, inclusief herstel/replay en plannerstatistieken. Nieuwere opslagrun [47405284460](https://github.com/Ronnyvdb2000/refactor/actions/runs/47405284460) eveneens geslaagd. |
| Repository-CI | [47405284391](https://github.com/Ronnyvdb2000/refactor/actions/runs/47405284391) | Geslaagd na de cronwijziging. Dit vervangt geen dagelijkse productie-uitvoering. |

De gecontroleerde XGBoost-proef in de bundel resterende modelcontroles had geen Telegram-configuratie. De bevestigde Telegram-bezorging hierboven betreft de productiescorers; niet iedere onderzoekstaak heeft een verzendbewijs.

## Meta-herstel en huidige wachtrij

De eerste meta-scoring faalde op invoerdekking: 198 van 317 complete snapshots (62,5%, minimum 80%). De latere aanpassing onderscheidt bronnen zonder botscore van modelgeschikte invoer; ontbrekende botscores worden niet verzonnen.

Herstelrun [47281665412](https://github.com/Ronnyvdb2000/refactor/actions/runs/47281665412) bereikte daarna de opslag maar faalde doordat `execute_batch` meerdere SQL-opdrachten samenvoegde. De SQL-bewaking weigerde dit. [Reparatie 0f9da49](https://github.com/Ronnyvdb2000/refactor/commit/0f9da490bad5a21b9e5ef76c462e11cf55784855) gebruikt `executemany` met één bewaakte statement en behoudt de controles op eerder opgeslagen scores. 158 gerichte tests en de daaropvolgende repository-CI slaagden.

Bij deze controle wachten nog:

| Taak | Uitvoering | Status |
| --- | --- | --- |
| Meta-herstel met opslagreparatie | [47335508543](https://github.com/Ronnyvdb2000/refactor/actions/runs/47335508543) | Wachtend; nog geen bewezen productieresultaat van de reparatie. |
| Nieuwe dagelijkse featurebouw | [47335725698](https://github.com/Ronnyvdb2000/refactor/actions/runs/47335725698) | Wachtend; vervolgmodellen starten na een geslaagde featurebouw. |
| Nieuwe paper-cyclus | [47345280758](https://github.com/Ronnyvdb2000/refactor/actions/runs/47345280758) | Wachtend; eerdere geslaagde paper-run blijft het beschikbare uitvoeringsbewijs. |

De dubbele, nog niet gestarte featurebouwruns [47348872231](https://github.com/Ronnyvdb2000/refactor/actions/runs/47348872231) en [47381492939](https://github.com/Ronnyvdb2000/refactor/actions/runs/47381492939) zijn geannuleerd. Graham en Darvas zijn inmiddels geslaagd; CAN SLIM draait bij deze controle. De wachtrij beweegt dus, maar veel taken wachten nog.

## Planning en doorlooptijd

De dagelijkse featurebouw staat op **02:45 UTC**: 03:45 Belgische wintertijd en 04:45 zomertijd. Dit is twee uur vroeger dan de vorige primaire cron. Herstelpogingen blijven op 08:15, 12:15 en 16:15 UTC. De bestaande broncontroles blijven actief; de cron garandeert geen onmiddellijke start of complete brondekking.

Alle R2-schrijftaken delen `project-r2-writer`. Lange bronbots bezetten daardoor dezelfde exclusieve plek als featurebouw, modellen en paper-opvolging. Het vervroegen van de cron en annuleren van dubbele aanvragen lossen deze structurele bottleneck niet op.

De eerdere featurebouw duurde circa 77 minuten. De daaropvolgende XGBoost-workflow duurde circa 59 minuten inclusief wachten en voorbereiding. Dit is geen totale duur van een volledige dagelijkse keten. De nieuwe keten wacht al meerdere uren. Een maximale aanvaardbare doorlooptijd is nog niet vastgelegd.

## Resterende acceptatiecriteria

- [x] Actieve productieconfiguratie op R2.
- [x] Uitvoeringsbewijs voor parameter- en XGBoost-scoring, modelbeoordeling en een echte paper-cyclus op R2.
- [x] Alle vijf genoemde resterende modelcontroles uitgevoerd; databeperkingen afzonderlijk gerapporteerd.
- [x] Native opslagtests en actuele repository-CI geslaagd.
- [ ] Meta-opslagreparatie in productie uitgevoerd, met opgeslagen scores en bevestigd Telegram-rapport.
- [ ] Eén volledige dagelijkse keten met actuele, gecontroleerde brondekking en onderling aansluitende manifesten en resultaten.
- [ ] Per relevante productietaak de R2-route en noodzakelijke notificaties aantoonbaar gecontroleerd; geen algemene afrondingsclaim op basis van alleen configuratie.
- [ ] Totale doorlooptijd inclusief wachtrij gemeten en getoetst aan een vastgelegde grens.
- [ ] Bezettingsduur van de exclusieve R2-schrijfplek teruggebracht zodat de dagelijkse keten tijdig kan doorstromen.
- [ ] Voldoende onafhankelijke historie en koersen voor de nog geblokkeerde horizons en paper-beoordeling.

## Onderzoekskwaliteit en onderhoud

De gedeelde `common/`-package, inputmanifesten, opslagbewaking, modelpublicatieblokkades en CI zijn aanwezige bouwstenen. De eerdere vermelding dat CI nog moest worden toegevoegd is achterhaald.

Blijvende aandachtspunten zijn afhankelijkheid van Yahoo Finance, lokale duplicatie in scripts, tijdige beschikbaarheid van fundamentals, overlappende forward returns, meerdere statistische toetsen, selectie-effecten en aannames over kosten en liquiditeit. Beoordeel dit per model en rapport; technische migratie naar R2 verhelpt deze methodologische beperkingen niet.

Aanvullend bewijs en historische context: [productieverificatie 4 december](project_r2_remaining_acceptance_20261204.md), [workflowinventaris](project_r2_workflow_inventory.md), [modelinvoer](model_inputs.md), [modelpublicatie](model_publication.md) en [paper-protocol](../analyses/paper_trial.py).

De centrale bronplanning gebruikt nu een vaste volgorde (`config/pipeline_policy.json`), één bot tegelijk en maximaal drie pogingen (eerste + twee herpogingen). Na uitputting gaat de onafhankelijke bronplanning verder; duurzame featurecontroles blijven vereist. Nieuwe R2-bronjobs stoppen na maximaal 90 minuten per poging; oude wachtende runs behouden hun oude code en limieten.

De centrale sturing meldt langdurige bronblokkades, overgeslagen mislukte runs en stuurfouten via Telegram. Verzendbewijzen in een Actions-cache beperken herhaalde meldingen; `pipeline_alerts.json` bewaart de bezorgstatus. Een Telegram-storing blokkeert geen bronstarts.

De centrale workflow heeft nu `restart_day` met een verplichte UTC-`selection_date`: behoud van geslaagde slots, opnieuw starten van geannuleerde/ontbrekende slots en automatische voortzetting via expliciete GitHub-slotlabels. Bestaande mislukte slots vragen gericht herstel; de herstart vervalst geen historische beschikbaarheid. GARP/Hoogland dagelijks (`run_01hoogl.yml`) blijft de eerste avondbron.
## Herstel van ontbrekende selecties na eerdere dagvrijgave — 10 december

De refresh van 9 december (`48430952104`) blokkeerde bij herpublicatie van de eerdere vrijgave voor 8 december. De diagnostiek vermeldt negen `selection_not_seeded`-rijen: APN.L, BCG.L, CEPU, CMP.WA, CXM, GRDN, PARR, PAS.WA en PNTG. Deze staan in `selecties` maar ontbreken in `sel_par`; dit is geen weigering door de 80%-grens (107 van 116 zijn geldig).

Een eerder opgeslagen manifest werd nog als voltooid beschouwd, waarna de refresh direct opnieuw probeerde vrij te geven. Ook de SQL-seeder slaat een geregistreerde dag zonder `force` over. De herstart controleert daarom nu ontbrekende ticker/datumparen in hetzelfde recente venster als de vrijgavediagnostiek. Ontbrekende rijen verhinderen de voltooid-snelroute en activeren de bestaande herzaairoute, zowel in de tijdelijke voorbereidingsdatabase als bij de actuele schrijver. Daarna volgen de bestaande verrijking, artifactcontroles en vrijgavecontroles. Bestaande scoringregistraties blijven behouden; dit start geen historische scoring of notificaties opnieuw.

Regressietests controleren het ongeldig worden van een eerdere vrijgave bij nieuwe ontbrekende rijen, automatisch herzaaien en behoud van de bestaande `force`-keuze. Herstel van deze negen rijen en een geslaagde actuele productiecyclus moeten na samenvoegen met een nieuwe voorbereiding worden bevestigd. Een oud voorbereidingsartifact kan de ontbrekende tickers niet alsnog leveren.
