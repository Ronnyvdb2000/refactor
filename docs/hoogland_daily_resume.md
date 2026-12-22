# Hoogland dagelijks hervatten na een providerpauze

De dagelijkse R2-route verzamelt analyses buiten de schrijfplek. Wanneer Yahoo
na de bestaande beperkte herpoging blijft blokkeren, schrijft zij een
`hoogland_checkpoint.json` en eindigt de voorbereidingsjob met een fout.
Er verschijnt geen publiceerbaar `result.json`: publicatie en rapportbezorging
worden overgeslagen. Daardoor ontstaan tijdens deze pauze geen gedeeltelijke
selecties die een latere hervatting zou moeten overschrijven.

Dit is een hervatroute voor nieuwe scans op deze code, geen reparatie van eerder
gepubliceerde deelresultaten of ontbrekende historische bronnen. De provider
kan ook na de cooldown nog blokkeren. De gesloten broncyclus en de hele
bron–feature–score–paperketen zijn hiermee niet automatisch geaccepteerd.

## Wat wordt bewaard

Een checkpoint bevat uitsluitend de live-configuratie, het actieve universum,
de uitsluitingspolicy, code/run/poging, de oorspronkelijke run en de afgehandelde
analyses met hun werkelijke UTC-waarnemingstijd. Een geldig afgehandeld item
zonder bruikbare analyse wordt eveneens bewaard. Een door throttling afgebroken
of door een exception mislukte analyse wordt niet als afgehandeld opgeslagen.

Dataclassvelden worden als JSON opgeslagen; niet-eindige waarden krijgen de
bestaande expliciete encoding. Er wordt geen pickle of uitvoerbare code geladen.
Een digest controleert de inhoud op inconsistentie; dit is geen digitale
handtekening. De workflow controleert daarnaast via de GitHub API uit welke
vertrouwde run het artifact komt.

Alleen een volledig afgelopen voorbereidingspoging produceert een nieuwe
publicatiepayload. Per geselecteerde ticker blijven `source_observed_at`,
`source_available_at` en `source_origin_run_id` in de parameters staan. De
waarnemingstijd wordt bij hervatten niet vernieuwd. De uiteindelijke beschikbaarheid
ligt na de gehele nieuwe voorbereidingspoging. Het scanrapport vermeldt hergebruikte
en nieuwe aantallen en de hash van de verzamelde waarnemingen.

## Expliciet hervatten

1. Controleer in de mislukte dagelijkse Hoogland-run dat `prepare-source-r2` is
   gepauzeerd en het artifact `source-hoogl-resume-<run-id>-1` bestaat. Publicatie
   en rapportage moeten overgeslagen zijn.
2. Wacht tot `resume_after` uit het checkpoint: minimaal één uur na de pauze.
   De hervatroute doet vóór die tijd geen Yahoo-aanvragen en houdt tijdens
   de wachttijd geen runner of R2-schrijfplek bezet.
3. Start **een nieuwe workflow_dispatch op main** voor `run_01hoogl.yml` en vul
   `resume_run_id` met dat run-ID. Gebruik geen `Re-run jobs` of
   `Re-run failed jobs`. Laat `pipeline_slot` normaal leeg.
4. De verifier controleert dag, code, oorspronkelijke runstatus en de volledige
   joblijst vóór het downloaden. Een ontbrekend of verlopen artifact, onbekende
   herkomst of een te vroege poging eindigt zonder providerverzoeken/publicatie.
5. De engine haalt bewaarde analyses niet opnieuw op. Nieuwe, nog ontbrekende
   analyses vullen dezelfde verzameling aan. Bij een nieuwe limiet ontstaat een
   nieuw checkpoint met dezelfde oorspronkelijke run en ongewijzigde oude
   waarnemingen. Hervatten gebruikt dan het ID van die nieuwste gepauzeerde run.

De nieuwe input werkt uitsluitend op de R2-route. Een andere backend weigert
hervatting vóór het starten van een bronbot. Automatische failed-jobs-retries
blijven voor deze prepared workflow uitgesloten.

## Weigeringsgrenzen

De bronrun moet een mislukte `workflow_dispatch` op main zijn, met exact dezelfde
SHA en dezelfde UTC-dag. Ook een meegegeven pipeline-tijdslot moet bij de
UTC-dag van voorbereiding horen; een na middernacht doorgeschoven oud tijdslot
wordt vóór providerverzoeken geweigerd. Dit voorkomt dat de keten een nieuwe
waarneming als voltooiing van een oude bronstart zou gebruiken. Zowel bronrun
als nieuwe run moeten hun eerste poging zijn. Een publicatie- of bezorgjob van de aangewezen bronrun die iets anders dan `skipped` meldt,
ontbreekt of nog onzeker is, blokkeert hervatting. De oude dagelijkse Hoogland-run
van 17 december, waarvan de publicatie wel slaagde, voldoet hier dus niet aan.

Het checkpoint vereist dezelfde configuratie, tickerlijsten en uitsluitingspolicy,
een consistente digest, een geldige oorspronkelijke identiteit, bekende tickers
en waarnemingen op dezelfde UTC-dag vóór het pauzemoment. Een andere dag,
codewijziging, beschadigd record of een signaal voor een andere ticker wordt
geweigerd vóór de eerste nieuwe provideraanvraag. Deze strikte codebinding
betekent ook dat een deployment een open hervatting ongeldig kan maken.

Een pauze vlak vóór middernacht kan daardoor niet de volgende dag worden hervat.
Nieuwe waarnemingen mogen niet als data van een eerdere dag worden gepubliceerd.
Een gewone provider-/verwerkingsfout zonder throttling blokkeert voorbereiding;
er wordt geen gedeeltelijke publicatiepayload uit die fout gemaakt. Bestaande
niet-fatale databeperkingen en de kwalificatie `scan_complete` blijven afzonderlijk
zichtbaar; een behandelde ticker is geen garantie van bruikbare financiële data.

De bestaande publicatiestap controleert opnieuw de datum, leeftijd, identiteit,
configuratie en uitsluitingen. Bij bestaande Hoogland-dagselecties moeten ook de volledige sleutelset,
het aantal rijen, oorspronkelijke run en beschikbaarheidstijd overeenkomen.
Een afwijkende, aanvullende of slechts gedeeltelijke set blokkeert vóór de
eerste write. Daardoor kan een oudere checkpoint niet met al aanwezige
dagselecties worden vermengd. De bestaande inhoudscontrole per rij blijft
eveneens van kracht; een exacte herhaling van dezelfde payload blijft idempotent. Rapportage vereist de bijpassende duurzame ontvangst.

## Reikwijdte en verificatie

Dit mechanisme regelt de expliciete hervatting van één dagelijkse Hoogland-scan.
Het legt geen globale Yahoo-cooldown op aan alle andere bots en dispatcht zelf
geen runs. De normale planner en bronvrijgave blijven hun bestaande controles
uitvoeren. Er zijn voor deze wijziging geen productieruns of berichten gestart.

Regressies staan in `tests/test_hoogland_resume.py`: een echte engine pauzeert,
hervat uitsluitend het ontbrekende werk, behoudt onbruikbare maar afgehandelde
items en weigert gewijzigde/te oude/te vroege gegevens en onzekere publicatie.
GitHub-provenance wordt met nagebootste API-antwoorden getest. Een volgende echte
gepauzeerde run en gecontroleerde hervatting moeten het productiegedrag bevestigen.

## Gecontroleerde uitgangssituatie

De [bewijsregistratie](hoogland_daily_resume_evidence_20261218.json) hoort bij
basiscommit `c42536f`. De [featurepreflight van 18 december 15:03 UTC](https://github.com/Ronnyvdb2000/refactor/actions/runs/50321979874/job/155227019085)
meldt voor 17 december nog 14 ontbrekende starts en één mislukte Hoogland-bron.
De [broncontroller van 16:54 UTC](https://github.com/Ronnyvdb2000/refactor/actions/runs/50342512893/job/155298651850)
toont de twee voltooide full-cycli, met een gerapporteerde hervattijd op
30 november. Dat is geen bewijs van een herstelde dagelijkse Hoogland-scan.
De nieuwste dagelijkse Hoogland-run in de opgehaalde main-inventaris blijft
[50145440434](https://github.com/Ronnyvdb2000/refactor/actions/runs/50145440434).
Haar al gepubliceerde deelresultaten worden niet in een nieuw checkpoint omgezet.

## Lokale validatie

Op de definitieve code: **2515 tests geslaagd, 89 overgeslagen**, Python 3.12.
De volledige offline testset, compilatie, workflowaudit (nul fouten en
waarschuwingen), YAML-/shellcontrole en `git diff --check` slagen. De
PostgreSQL-17-opslagproeven vereisen de daarvoor bestemde service en blijven
onderdeel van de aparte R2-CI. Een echte gepauzeerde scan/hervatting is nog
niet uitgevoerd; providerbeschikbaarheid blijft een afzonderlijke beperking.

## Begrensde centrale hervatting — vervolg van 22 december

De centrale planner gebruikt nu dezelfde verificatieroute voor een automatisch
hervatbare **centraal gestarte** dagelijkse bron. Hij bewaart het oorspronkelijke
`pipeline_slot` en geeft `resume_run_id` mee aan een nieuwe dispatch. Maximaal drie
pogingen van dat tijdslot tellen samen, inclusief de oorspronkelijke run en
GitHub-reruns. Een latere stuurcontrole of codewijziging reset die teller niet.

De controller wacht niet op een runner: vóór `updated_at + 3600 seconden` wordt
geen hervatting ingestuurd. Dit is conservatiever dan het checkpointpauzemoment.
Een pauze waarvan de cooldown na middernacht eindigt wordt niet hervat.
Ondertussen kunnen onafhankelijke bronnen volgens hun bestaande policy doorgaan;
er is geen nieuwe globale Yahoo-cooldown ingevoerd.

Na de cooldown controleert de planner opnieuw dezelfde SHA, UTC-dag, vertrouwde
centrale titel, eerste poging en overgeslagen publicatie-/bezorgjobs. Het precieze
niet-verlopen checkpoint-artifact moet in een volledig opgehaalde runinventaris
staan. De worker blijft daarna verantwoordelijk voor de bestaande inhoudelijke
checkpointvalidatie. Een API-fout blokkeert de stuurcontrole; een ontbrekend
checkpoint of een al uitgevoerde publicatie geeft geen automatische herstart.
Annulering is eveneens een stop.

De Summary en het JSON-rapport tonen `checkpoint_recovery`; `cooldown`,
`checkpoint_unavailable`, `exhausted` en `publication_or_identity_unverified`
zijn geen succesvolle hervattingen. Alleen een nieuwe geslaagde bronrun kan de
broncontrole laten opschuiven. De tests van de planner staan in
`tests/test_hoogland_resume_plan.py`; een echte automatische checkpoint-hervatting
is nog afzonderlijk productieacceptatie.
