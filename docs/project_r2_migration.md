# Alle projectgegevens naar R2: uitvoering en overgang

Doel: Supabase voor dit project vervangen. R2 bewaart de gegevens blijvend;
GitHub Actions krijgt tijdelijke PostgreSQL voor de bestaande SQL, functies,
triggers, constraints en transacties. De bestaande backtestopslag blijft apart
onder backtests/v1 staan en blijft tijdens de overgang bruikbaar.

## Huidige inventaris, 29 november 2026

31 resterende public-projecttabellen. De drie oude featuretabellen en twee
oktoberback-ups zijn al verwijderd. De resterende database is circa 575 MB.
De belangrijkste projecttabellen zijn:

| Groep | Tabellen | Gebruikers |
| --- | --- | --- |
| Selectie en kenmerken | selecties, sel_par, selecties_onderzoek_strategie_bron, sel_par_runs | strategiebots, verrijking, modelinvoer |
| Training en scores | ml_runs, ml_params, ml_scores, model_metrics, xgboost_runs, xgboost_scores, xgboost_prediction_log, meta_model_models, meta_model_scores, meta_label_scores, xlightgbm_signalen | modellen en scorers |
| Evaluatie | ml_eval, ml_outcomes, ml_compare, evaluation_logs, weekly_toppers, weekly_topper_parameters | dagelijkse en wekelijkse analyses |
| Proeven | paper_trials, paper_batches, paper_prices, paper_nav, paper_reports, paper_notices, research_basket_log, research_filter_ab_cycles, research_filter_ab_observations, research_filter_ab_notices | paperproeven, simulatie en filterstudie |

Er zijn tientallen rechtstreekse databaseverbindingen en ongeveer negentig
workflowbestanden. Een verbinding omzetten zonder schrijvers, planning en
commitgedrag te wijzigen is daarom geen complete migratie.

## Fase 1 — volledige geïsoleerde herstelproef

common/project_checkpoint.py maakt een consistente pg_dump van uitsluitend
public in dezelfde geëxporteerde repeatable-read snapshot als de inhoudscontrole.
De bronverbinding en pg_dump zijn alleen-lezen. Credentials staan niet in argv
of de rapporten. Het dumpbestand wordt gestreamd naar R2 onder een inhoudshash;
alle bytes worden teruggelezen en op SHA-256 en grootte gecontroleerd.

Een lege, afgeschermde PostgreSQL 17 op de runner herstelt de gedownloade kopie.
Alle tabelnamen, aantallen en volledige decimale inhoudshashes moeten kloppen.
Ook kolommen/defaults, constraints, indexes, functies, triggers, RLS, policies
en sequentiedefinities worden vergeleken. De echte native test controleert ook
de voortzetting van een serial-sequentie. Fouten publiceren geen geverifieerd
manifest. Alleen het kleine verificatierapport wordt een Actions-artifact;
private dumps gaan niet naar git of GitHub-artifacts.

Dit is een schaduwkopie, geen vervanging van productie. Er wordt geen productie-
head gewijzigd en niets uit Supabase verwijderd. Auth, Storage en systeemschemas
van Supabase worden niet meegenomen; eventuele externe gebruikers daarvan moeten
vóór een volledige uitschakeling afzonderlijk worden geïnventariseerd.

## Fase 2 — één gedeelde databaseverbinding en duurzame commits

Introduceer een expliciete centrale connection factory met Supabase als huidige
default. Verplaats de rechtstreekse connecties van actieve applicaties daarheen;
geen globale monkeypatch of stilzwijgende terugval. CI moet achtergebleven
rechtstreekse productieverbindingen afwijzen, met expliciete uitzonderingen voor
export, herstel en tests.

Voorbereiding in PR36: `common/project_db.py` wordt de expliciete ingang voor
selectielogging, broncycli, hervattingsregeling en sel_par-refresh. De standaard
blijft de native Supabase-verbinding; een andere backend wordt vóór verbinden
geweigerd. Dit schakelt project-R2 nog niet in. De overige applicaties en duurzame
commitpublicatie blijven vervolgstappen.

Productiecompatibiliteit vereist ook dezelfde tekstsorteerregels. De bron gebruikt
ICU en-US (collationversie 153.121); de standaard PostgreSQL-service gebruikt libc.
De volgorde van catalogusobjecten is geen schemaverschil, maar sorteergedrag van
modelqueries moet vóór productie afzonderlijk worden gelijkgetrokken en getest.

De R2-variant moet zowel expliciete commit als contextmanager-commit bewaren vóór
de aanroeper succes krijgt. Rollback publiceert niets. Een onzekere publicatie
wordt op transactie-ID gereconcilieerd; geen blinde herhaling. Een opslagfout
maakt de runner ongeschikt voor verdere schrijfacties en de workflow zichtbaar
mislukt, ook wanneer een bestaande bot een fout probeert op te vangen.

Transactiejournals moeten insert/update/delete, SQL-functies, sequenties en alle
gebruikte sleutels correct behouden. Autocommit, schemawijzigingen en alternatieve
schrijfroutes moeten óf expliciet ondersteund óf zichtbaar geweigerd worden.
Een job-eind-upload alleen is onvoldoende: een crash na een melding zou anders
al bevestigde updates verliezen.

## Fase 3 — workflows groep voor groep

1. Selectiebots en centrale selectieopslag.
2. sel_par-verrijking, inputmanifesten en scoringsmarkeringen.
3. Training, modelarchief, scores en uitkomsten.
4. Paperproeven, Telegramclaims, filterstudie en onderzoeksmandjes.
5. Read-only analyses en de bestaande R2-backtests die nog sel_par lezen.

Eerst vergelijken met onveranderde broninvoer, zonder nieuwe Telegram/e-mail-
berichten, koersfetches of modeltraining in de controleproeven. Daarna één
gecontroleerde echte schrijver en een volledige ketencyclus.

De eerste correcte schrijversversie gebruikt één gedeeld slot voor een mutable
projectcheckpoint plus conditionele R2-head-updates. Een verloren slot/ETag stopt
de schrijver. Het slot wordt niet vastgehouden terwijl een workflow wacht op een
andere workflow die hetzelfde slot nodig heeft. Bestaande providerwachtrijen
blijven afzonderlijk. Meet herstel-, reken-, wacht- en publicatietijd; controleer
of alle geplande dagelijkse jobs binnen de cyclus passen. Indien dit niet past,
moeten bots eerst onafhankelijke append-only intakebatches krijgen; brede
parallelle schrijvers niet ongecontroleerd aanzetten.

## Fase 4 — opslaggroei begrenzen

Voordat dagelijkse productie publiceert: maak een bereikbaarheidsregister en
bewaardefinitie. Houd het actuele checkpoint en alle nog benodigde journalen,
behoud een gecontroleerd vorig herstelpunt en een beperkt aantal dagelijkse
herstelpunten. Proefbeslissingen en unieke historische waarnemingen zitten in de
actuele database en worden niet als oude back-up verwijderd.

Ruim uitsluitend objecten op die door geen behouden checkpoint of journal worden
bereikt, na een wachttijd en een geverifieerde nieuwere kopie. Eerst een dry-run-
rapport; herstelcontrole en mislukte opslag blokkeren opruiming. De bestaande
backtestreferenties vallen buiten de projectopruiming. Meet R2-bytes en operaties;
stel een configureerbare bovengrens en zichtbare melding in. De inbegrepen R2-
hoeveelheden zijn geen harde kostenstop en groeien niet onbeperkt gratis mee.

## Fase 5 — definitieve omschakeling

Alle actieve workflows gebruiken R2, een volledige dagelijkse keten is geslaagd,
herstart/crash/conflictproeven zijn geslaagd en herstel naar een lege runner werkt.
Leg de laatste consistentiegrens vast, controleer alle bronrijen opnieuw en sta
geen nieuwe Supabase-schrijvers toe tijdens de overdracht. Pas daarna mogen de
projecttabellen weg. Het Supabase-project zelf wordt pas gesloten nadat resterende
Auth/Storage/externe gebruikers zijn uitgesloten en een actuele herstelkopie is
bevestigd. Oude secrets pas daarna verwijderen.

## Acceptatiecriteria

- Geen verlies, stille overschrijving of dubbele verwerking bij bots, herstarts,
  parallelle workflows of onzekere R2-antwoorden.
- Dezelfde modelinvoer, scores, portefeuilleberekeningen en paperhistorie.
- Geen melding vóór duurzame opslag; geen testmeldingen naar bestaande ontvangers.
- Dagelijkse planning blijft haalbaar en opslaggroei is begrensd.
- Alle projectlezers werken zonder Supabase; rollback/herstel is aantoonbaar.

### Uitbreiding gedeelde verbinding (PR36)

Ook de directe verbindingen van modellen, metamodellen, combiners, analyses,
weekly-opslag en researchlezers gebruiken de factory. De bestaande R2-researchadapter
blijft afzonderlijk. Export-, herstel- en archiveringsprogramma’s blijven expliciete
bronverbindingen gebruiken. De oude generieke featurebouwers worden niet gereactiveerd.

De twee bevroren paper-engines blijven bytegewijs intact: hun bronhash behoort tot
het vastgelegde proefprotocol. Hun omzetting vereist een afzonderlijke proefversie
of een expliciete overgang van bestaande mandjes; ze zijn nog geen R2-lezers.
Een CI-controle bewaakt de overige applicatiemappen tegen directe verbindingen.

### Transactieketen in voorbereiding (PR36)

`common/project_journal.py` bewaart transactieobjecten onder
`project/v1/transactions` en koppelt ze aan een checkpointhash. Een kleine
`project/v1/head.json` wijst naar de laatste transactie. Elke transactie verwijst
naar haar voorganger. Publicatie gebruikt de verwachte ETag en leest de nieuwe
head terug. Een herhaling met dezelfde UUID, payload en vorige head is identiek;
een andere winnaar of gewijzigde payload wordt niet als succes bevestigd.

Dit is alleen het opslagprotocol, nog geen actieve SQL-backend. Er worden door
deze wijziging geen productieobjecten gemaakt. SQL-wijzigingen, sequenties,
schemawijzigingen, crashherstel en een globaal schrijversslot moeten nog aan
deze keten gekoppeld en met native PostgreSQL getest worden. Tot die tijd blijft
`PROJECT_DB_BACKEND=r2` geblokkeerd. Onbereikbare transactieobjecten na een
conflict mogen later alleen via gecontroleerde retentie worden opgeruimd.

### Native wijzigingsregistratie in voorbereiding (PR36)

`common/project_changes.py` installeert uitsluitend op localhost in de
wegwerpdatabase `project_r2_verify` triggers voor bestaande gewone public-tabellen.
INSERT, UPDATE en DELETE schrijven oude en nieuwe rij als exacte PostgreSQL-JSON-
tekst in dezelfde transactie. Rollback verwijdert dus ook de registratie.
TRUNCATE wordt zichtbaar geweigerd; partitie- en foreign tables worden geweigerd.
Herinstallatie wist geen openstaande wijzigingen. Productie-endpoints worden
vóór SQL geweigerd. Native CI controleert transacties en numerieke precisie.

Deze registratie is nog niet gekoppeld aan R2-publicatie of SQL-replay. DDL,
nieuwe tabellen, sequentiestanden en beperking van alternatieve schrijfroutes
blijven expliciete blokkerende integratiepunten.

### Eerste herstelproef via R2-transacties (PR36)

`common/project_replay.py` past geregistreerde rijen alleen toe in de geïsoleerde
verificatiedatabase. UPDATE/DELETE vereisen exact één overeenkomstige oude rij;
INSERT/UPDATE moeten exact de verwachte nieuwe rij opleveren. Getallen blijven
PostgreSQL-JSON-tekst. De native proef schrijft via de R2-clientinterface, leest
het logboek terug, herstelt de lege beginstand en vergelijkt alle eindrijen.
Dubbele toepassing en een afwijkende beginstand worden geweigerd. De CI-client
is in-memory; dit is geen nieuwe live R2-herstelproef.

Deze eerste replay weigert foreign keys en andere business-triggers. Integratie
met bestaande projectconstraints, sequenties, schemawijzigingen, commitbevestiging
en capture-vrij herstel blijft nodig. Er is nog geen productiekoppeling.

### Herstel van relaties, triggers en sequenties (vervolg PR36)

Replay onderdrukt gewone triggers omdat hun vastgelegde neveneffecten al in het
logboek zitten. Capture wordt evenmin opnieuw uitgevoerd. ALWAYS/REPLICA-triggers
blijven geblokkeerd. Daarna valideert PostgreSQL alle public-foreign keys opnieuw
via een tijdelijke constraintkopie, inclusief samengestelde sleutels en MATCH FULL.
Een savepoint verwijdert alle herstelde rijen en herstelt de replicatierol bij fouten.
Identity-kolommen en berekende kolommen behouden hun PostgreSQL-regels.

`common/project_sequences.py` bewaart de exacte last_value/is_called-stand en
controleert de volledige sequentie-inventaris vóór herstel. Omdat setval niet
terugrolbaar is, moet een werkdatabase na iedere fout bij sequentieherstel worden
weggegooid. Een gedeeld schrijversslot en commitpublicatie moeten dit nog afdwingen.
De eerdere beperking voor gewone foreign keys en gewone triggers hierboven is
hiermee vervangen; native CI controleert de uitgebreide ondersteuning.

### Native commitbevestiging in test (PR36)

`common/project_commit.py` biedt uitsluitend een native connection-subclass voor
de geïsoleerde verificatiedatabase. Zowel expliciete commit als contextmanager-
commit publiceren eerst wijzigingen en sequentiestanden via het R2-logboek voordat
de aanroeper succes krijgt. Rollback publiceert niets. Lege transacties wijzigen
de head niet. Bij onzekere/mislukte publicatie wordt de verbinding onbruikbaar en
volgt een fatale DurabilityFailure, die gewone Exception-handlers niet inslikken.
Autocommit en tweefasen-commit worden geweigerd.

Dit prototype is niet aangesloten op de factory. Rechtstreekse SQL-transactie-
commando’s, reeds geopende cursors, schemawijzigingen en alternatieve verbindingen
moeten nog volledig begrensd worden. Ook de runnerbrede foutstatus, een globaal
schrijversslot, herstel bij opstart en de daadwerkelijke workflowovergang zijn
vereist vóór inschakeling. Een native commit vóór R2-publicatie is alleen veilig
als de werkdatabase wegwerpbaar is en elke opslagfout de runner beëindigt.

### SQL- en cursorbegrenzing in test (PR36)

De native testverbinding controleert alle gewone en aangepaste cursors. SQL met
transactiecommando’s, DDL, COPY, procedures en toegang tot interne logtabellen
wordt geweigerd. De scanner behandelt quotes, dollarquotes en geneste comments
expliciet. Reeds geopende cursors weigeren verdere verwerking na een fatale
opslagfout. Deze controles vervangen de eerder beschreven ontbrekende gewone
cursor/SQL-guards; server-side DDL en alternatieve eigenaar-/superuserroutes
vereisen nog rol- en schemabegrenzing vóór de productieovergang.

### Hervatbaar herstel van de transactieketen (PR36)

`common/project_recovery.py` leest een vaste head en controleert checkpoint,
transactievolgorde, UUID’s en voorgangers. Het bewaart alleen verwijzingen in
geheugen, past wijzigingen vooruit toe en herstelt de laatste sequentiestand.
Een interne herstelgrens wordt samen met de herstelde rijen gecommit. Herstart
op dezelfde head is daardoor een no-op; een nieuwere head verwerkt alleen de
extra transacties. Afwijkende geschiedenis, openstaande lokale wijzigingen of
een fout maken de werkdatabase ongeschikt voor verder gebruik.

Dit veronderstelt nog steeds een vooraf geverifieerd checkpoint op een geïsoleerde
runner. Globale schrijverscoördinatie, schema-/rolbeperking en productie-workflows
zijn nog niet ingeschakeld.

### Globale writer-lease en fencing in test (PR36)

`common/project_lease.py` beheert een conditioneel R2-slot met eigenaar, vervaltijd,
vernieuwing en bevestigde vrijgave. Overname van een vervallen slot wordt gevolgd
door `Journal.fence`: een conditionele wijziging van de project-head maakt de oude
ETag onbruikbaar. Een late vorige runner kan dus niet alsnog over de nieuwe head
schrijven. De native commitverbinding controleert het slot vóór en na publicatie,
vernieuwt het bij korte resterende looptijd en blokkeert na slotverlies.

Herstel onderscheidt schrijverseigendom van de inhoudelijke transactiegrens;
een eigendomsoverdracht past geen rijen dubbel toe. De tests omvatten verval,
vernieuwing, verloren antwoorden, overname en native afwijzing van een oude writer.
Voor lange berekeningen zonder commits moet de runner nog een heartbeat krijgen;
voor productie zijn startup/bootstrap, rol-/DDL-guards, retentie en workflow-
integratie nog vereist. De hoofdbranch en de productiebackend zijn niet gewijzigd.

### Beperkte applicatierol in voorbereiding (PR36)

`common/project_access.py` configureert uitsluitend op de geïsoleerde runner
een tijdelijke login zonder superuser-, database- of rolbeheerrechten. De rol
bezit geen projecttabellen en krijgt geen schema-CREATE of TRIGGER-rechten.
BYPASSRLS behoudt de rijzichtbaarheid van de huidige postgres-bronverbinding.
Capture schrijft via een SECURITY DEFINER-trigger met vaste search_path.
De native test controleert normale insert/capture en weigering van schemawijziging,
triggeruitschakeling en wijziging van session_replication_role.

De rol krijgt SELECT/DELETE op de interne changetabel voor de commitadapter; de
SQL-guard verhindert rechtstreekse applicatietoegang. Bestaande SECURITY DEFINER-
functies en overige niet-tabelschrijfroutes moeten vóór activering worden
geïnventariseerd. De factory gebruikt deze testrol nog niet.

### Volgorde van triggerneveneffecten (PR36)

Capture gebruikt de eerste AFTER ROW-trigger (`!project_r2_capture`) en weigert
bestaande triggers die daarvoor sorteren. Zo wordt de oorspronkelijke rijwijziging
vastgelegd voordat AFTER-triggers verdere rijen veranderen. BEFORE-triggeraanpassingen
zijn op dat moment al verwerkt. Dit voorkomt dat een DELETE-trigger die dezelfde
sleutel opnieuw invoegt een onherstelbare INSERT-voor-DELETE-volgorde oplevert.
Een native test controleert deze vervanging en replay zonder dubbele neveneffecten.

### Echte R2-runtimeproef (PR36)

`project_r2_runtime_probe.yml` kan via een expliciet verzoek in de werkbranch
een nieuwe alleen-lezen bronkopie exporteren en volledig verifiëren. De proef
voegt alleen aan de lokale kopie tijdelijke probe-tabellen toe, gebruikt de
beperkte applicatierol en bevestigt twee transacties in echte R2-opslag.
Daarna worden alleen de probe-rijen lokaal gereset, worden de transacties tweemaal
hersteld en worden alle oorspronkelijke gekopieerde tabellen opnieuw gehasht.
De transacties, head en lease blijven onder `project/v1/probes/<run-id>` en
kunnen de productie-head/lease niet wijzigen. Er gaan geen bronwrites of
meldingen uit. De verzoekconfiguratie staat standaard op paused.

### Meerdere verbindingen en runnerbrede foutstatus (PR36)

Een PostgreSQL-session-advisory-lock omvat native commit, R2-publicatie en
bevestiging. Een tweede verbinding van dezelfde gefencete writer volgt eerst
de nieuwste bevestigde head; oude verbindingen publiceren geen verouderde basis.
Een fatale opslagfout zet zowel een interne databasemarkering als een gedeelde
runnerbestandsmarkering. Andere verbindingen en reeds geopende cursors weigeren
dan verder werk. Deze markeringen worden niet gewist om een mislukte werkdatabase
toch voort te zetten; herstel gebruikt een nieuwe runner/eigenaar.

Een heartbeat vernieuwt de writer-lease ook tijdens berekeningen zonder commits.
Fout of ontbrekende beëindiging invalideert de writer blijvend. Voor de echte
R2-proef wordt daarnaast hergebruik van dezelfde verbindingscontext getest;
Python beheert de enter/exit-status expliciet zodat opeenvolgende transacties
geen native recursive-contextfout veroorzaken.

De echte proef van deze bouwstenen is op 30 november geslaagd; zie
[het uitvoeringsrapport](project_r2_runtime_report_20261130.md). De proefconfiguratie
is daarna terug op paused gezet. Dit schakelt de productiebackend niet om.

### Algemene runner-bootstrap in voorbereiding

`common/project_runtime.py` verkrijgt de writer-lease, fence’t de bestaande head,
controleert de geconfigureerde checkpointreferentie, herstelt die naar een lege
runner en verwerkt de transactieketen. Daarna krijgt applicatiecode alleen de
beperkte lokale rol. De gedeelde factory accepteert R2 uitsluitend binnen deze
expliciet voorbereide context en bij PROJECT_DB_BACKEND=r2. Een meegegeven oude
bron-DSN wordt niet doorgestuurd. Host-, account-, async- en driveroverrides worden
voor verbinden geweigerd. Context en open verbindingen worden na afloop gesloten;
openstaande niet-gepubliceerde wijzigingen en foutmarkeringen maken de job rood.

Native CI test een volledige pg_dump/restore, schrijven via de gewone factory,
een volledig lege nieuwe runner en opnieuw herstel van de bevestigde wijziging.
Dit activeert geen bestaande dagelijkse workflow en initialiseert geen productie-
head. De checkpointreferentie moet nog expliciet worden meegegeven; automatische
checkpointrotatie, retentie en de definitieve workflowovergang blijven vervolgstappen.

### Gezamenlijke module-ingang en workflowproef

`maintenance/project_r2_run.py` start een module alleen met expliciete R2-config.
Hij bereidt de runner voor en laat oude database-omgevingsnamen uitsluitend naar
de beperkte lokale rol wijzen. Ook een onveranderde directe connector kan hierdoor
geen Supabase bereiken; achtergebleven niet-gepubliceerde writes maken de job rood.
Een normale SystemExit(0) wordt binnen de runtime afgehandeld zodat eindcontroles
altijd doorgaan. De productieconfiguratie blijft backend=supabase.

`project_r2_bootstrap_probe.yml` gebruikt deze ingang tweemaal op een geverifieerde
R2-kopie. De eerste start schrijft uitsluitend een herkenbare probe-cyclus en
-item naar de gekopieerde voortgangstabellen. Daarna wordt de lokale database
weggegooid en controleert een nieuwe start dezelfde voortgang en precies twee
trigger-events. Er worden geen beursaanvragen, selectierapporten of meldingen
verstuurd. De proef heeft een eigen head en lease onder de run-id-namespace;
haar verzoek staat standaard op paused.

### Gedeelde grote rijwaarden

`common/project_row_objects.py` haalt grote onveranderde JSON-kolomwaarden uit
de transactiepayload en bewaart ze éénmaal op inhoudshash onder de eigen
`values`-prefix. Dit voorkomt dat iedere voortgangsupdate opnieuw de volledige
universumlijst opslaat. Kleine waarden blijven inline. De oorspronkelijke
JSON-tekst wordt in delen bewaard, zonder getallen te herformatteren. Hydratatie
herstelt exact dezelfde bytes; oudere inline journalen blijven leesbaar.
Een begrensde cache voorkomt herhaalde netwerklezingen van dezelfde waarden.
Retentie moet deze expliciete verwijzingen volgen voordat objecten mogen worden
opgeruimd. Native tests herstellen ook een grote Unicode-rij uit de gedeelde objecten.

De algemene runnerproef is eveneens geslaagd; zie
[het bootstraprapport](project_r2_bootstrap_report_20261130.md). De proef is daarna
weer gepauzeerd; de echte dagelijkse workflows zijn niet omgezet.

### Actieve opslagretentie (27 december 2026)

Vier oudere manifests missen hun oorspronkelijke verwijzingeninventaris.
De opruimworkflow herstelt uitsluitend deze expliciet opgesomde back-ups in een
nieuwe lokale verificatiedatabase, controleert dump-hash, schema en alle openbare
rijvingerafdrukken en bouwt daar de ontbrekende inventaris op. Het resultaat wordt
als afzonderlijk onveranderlijk bewijs opgeslagen en via de conditioneel
bijgewerkte registry aan de oorspronkelijke manifest-hash gekoppeld. De oude
manifest- en dumpbytes veranderen niet. Dit markeert de verwijzingenregistry
niet compleet en slaat geen verwijderingscontrole over. Latere uitvoeringen
hergebruiken alleen bewijs dat nog exact aan dezelfde snapshotmetadata gebonden is.
Een nog onbekend ontbrekend rapport blokkeert voortaan meteen, voordat de hele
bijbehorende dump en transactiegeschiedenis worden gelezen.

`project_r2_cleanup.yml` voert dagelijks en handmatig een volledige
verwijzingencontrole uit. De herstelgeschiedenis bewaart minimaal het actuele
checkpoint, een tweede geverifieerd herstelpunt en de checkpoints van de laatste
zeven dagen. Oudere herstelroots en bijbehorende herstelheads mogen pas uit de
registry verdwijnen nadat dezelfde volledige controle slaagt. Verwijzingen uit
publieke snapshotrijen, journalen en onafhankelijke probes blijven oudere
checkpoints en objecten beschermen, ook na afloop van deze hersteltermijn.

Iedere uitvoering verwerkt maximaal drie batches van elk 10.000 bewezen
ongebruikte objecten, samen maximaal 4 GiB. De grootste objecten gaan eerst,
met een afzonderlijke leeftijdsgrens van standaard zeven dagen. Iedere batch
krijgt een nieuwe volledige verwijzingencontrole en hercontrole onder het schrijverslot.
Het rapport vermeldt hoeveel beoordeelde kandidaten overblijven voor een volgende
uitvoering. De volledige kandidatenlijst blijft onderdeel van de controlehash;
de beperkte batch omzeilt geen hercontrole, schrijverslot of verwijderbarrière.
Iedere verwijdering krijgt een echte remote afwezigheidscontrole. Na maximaal
twee uur batchverwerking stopt de collector tussen bevestigde verwijderingen
en geeft de schrijfbarrière normaal vrij; het rapport telt uitsluitend werkelijk
bevestigde verwijderingen. Resterende kandidaten blijven staan. Bij een
onzekere verwijdering blijft de bestaande permanente blokkade gelden.

De controle gebruikt acht netwerklezers, maximaal 6 GiB tijdelijke lokale cache
en een begrensd leesbudget van 16 GiB voor gecomprimeerde plus uitgepakte bytes.
Dit leesbudget verhoogt de opslaggrens van 4 GiB niet. De eerdere uitvoering
bereikte de oude controlegrens van 8 GiB voordat verwijdering kon beginnen.

### Historiek: retentie en gecontroleerde compaction in voorbereiding

`common/project_retention.py` is uitsluitend een leesbare dry-run-planner. Hij
volgt behouden checkpoints, gepinde heads, transacties en gedeelde grote waarden;
vereist een volledig verwijzingsregister, een geverifieerde actuele head, een
vorig herstelpunt en een wachttijd. Ontbrekende objecten, onbekende coderingen of
een gewijzigde head blokkeren kandidaten. De module verwijdert niets en laat
probe-namespaces ongemoeid. Model-/proefpins moeten nog compleet worden gemaakt.

`common/project_compaction.py` maakt onder de writer-lease een nieuwe readonly
dump van de lokale runtime, herstelt die in een tweede lege verificatiedatabase
en controleert alle openbare rijen en schemaobjecten. Interne schemas worden
meegenomen voor de capturefuncties; interne werkrijen worden niet opgeslagen.
Pas na succesvolle controle krijgt de head een nieuwe checkpointreferentie en
een lege transactieketen. Registry-publicatie komt vóór de head-CAS, zodat een
conflict de opruimplanner blokkeert. Alle oude herstelpunten blijven bewaard.

De head kan nu de volledige geverifieerde checkpointreferentie dragen. Daardoor
kan de gezamenlijke runner nieuwe herstelpunten volgen zonder iedere keer een
repo-configuratie te wijzigen. De productieconfig blijft Supabase; de voorbereide
R2-policy maakt na 5000 transacties een nieuw gecontroleerd herstelpunt. Het
verwijzingsregister blijft bewust onvolledig en opruiming geblokkeerd totdat
model-/paperverwijzingen zijn geïntegreerd. Dit is geen actieve verwijderingspolicy.


### Uitvoerbare compaction en opslagrapporten, 30 november

De runner ondersteunt `--compact-now` voor een expliciete gecontroleerde
checkpointvernieuwing. Na compaction is de checkpointreferentie in de actuele
R2-head leidend; de oudere referentie in een bootstrapconfiguratie kan de
volgende runner daardoor niet meer blokkeren. Zonder headreferentie wordt
uitsluitend een bootstrapreferentie met dezelfde checkpoint-hash geaccepteerd.

Compaction verifieert nu ook `last_value` en `is_called` van alle openbare
sequenties. Deze controle wordt zowel na de proefrestore als bij iedere nieuwe
bootstrap toegepast. Oudere manifests zonder sequentiestanden blijven leesbaar.
Sequenties zijn niet MVCC-consistent; hun exacte compactioncontrole vereist de
exclusieve writer-lease en gesloten applicatieverbindingen.

Voor en na een R2-run wordt de volledige gepagineerde inventaris onder
`project/v1/` gemeten. Dumps, manifests, transacties, gedeelde waarden en
probe-bewijs staan afzonderlijk in `results/project_r2_storage_before.json` en
`results/project_r2_storage_after.json`. Ontbrekende vervolgpagina's, dubbele
objecten, ongeldige metadata en opslagfouten laten de job mislukken. Meer dan
200.000 objecten levert een fout op in plaats van een gedeeltelijke inventaris.

`max_project_bytes` is instelbaar; de voorlopige projectconfiguratie gebruikt
4 GiB. Bij het bereiken van de grens stopt de runner vóór de werkermodule; een
eindcontrole maakt ook groei over de grens zichtbaar als een mislukte job.
Dit is een verwerkingsgrens, geen harde Cloudflare-factureringslimiet: één
lopende run kan de grens overschrijden. De volgende run blijft dan geblokkeerd.
De inventaris telt probe-bewijs en gedeelde checkpoints mee, maar geen objecten
onder `backtests/v1/`. De productiebackend blijft Supabase.

Een afzonderlijk alleen-lezen rapport is beschikbaar met:

```sh
python -m maintenance.project_r2_storage_report
```

Dit schrijft `results/project_r2_storage_report.json` met opslagverbruik en de
retentie-dry-run. Een onvolledig verwijzingsregister levert nul kandidaten op.
Een gewijzigde registry of head blokkeert eveneens de planning. Er is nog geen
actieve verwijdering: historische model-/paperpins, dagelijkse bewaartermijnen
en een gecontroleerde opruimroute blijven vereist voordat opslaggeschiedenis
automatisch kan worden ingekort.

De geïsoleerde bootstrapworkflow test nu ook echte R2-compaction: schrijf
probe-voortgang, verifieer het nieuwe checkpoint, gooi de lokale database weg
en herstel via de ongewijzigde bootstrapconfiguratie vanaf de nieuwe R2-head.
De workflow bewaart opslag-, compaction- en voortgangsrapporten. Supabase en de
productie-head worden niet gebruikt door de werkermodule.

De echte compaction- en herstartproef is geslaagd; zie
[het compactionrapport](project_r2_compaction_report_20261130.md). Het proefverzoek
is opnieuw gepauzeerd. Dit activeert geen productieomschakeling of verwijdering.


### Query- en inferentievergelijking met één bron-snapshot

`common/project_locale.py` registreert provider, locale, encoding en de
werkelijke en geregistreerde collationversie. Nieuwe checkpoints bewaren deze
informatie. Een nieuwe runtime met zulke metadata weigert afwijkende of
verouderde sorteerinstellingen vóór herstel/publicatie. Oude checkpoints zonder
locale-informatie blijven herkenbare legacy-herstelpunten; ze leveren geen
nieuw compatibiliteitsbewijs.

De geïsoleerde workflow `project_r2_equivalence.yml` initialiseert PostgreSQL 17
met ICU en-US en vergelijkt die met de bron. Zij maakt een nieuwe alleen-lezen
export uit één geëxporteerde repeatable-read snapshot. Binnen diezelfde snapshot
worden de echte parameter-, XGBoost-, meta- en gedeelde CatBoost/LightGBM-
invoerqueries uitgevoerd. Na volledig R2-herstel moeten hun volledige
rijmultisets, kolommen en datatypes overeenkomen. Een expliciete canonieke
selectiesortering wordt op rijvolgorde vergeleken. Floatwaarden worden exact
als hexadecimale binaire waarden gehasht, decimals zonder afronding; lege
cohorten tellen niet als gelijkwaardigheidsbewijs.

Daarnaast worden de bestaande XGBoost-bestanden voor 10/30/60d geladen en alle
complete invoerrijen gescoord. Het parametermodel gebruikt opgeslagen,
geselecteerde IC-gewichten uit het modelarchief voor 10/30/60d; archiefmodus en
cohortdatum worden expliciet vastgelegd. Dit mogen ook backtestgewichten zijn:
de proef vergelijkt bevroren inferentie, zonder ze als prospectieve productie-
resultaten voor te stellen. Geen nieuwe fit, gewichtsschatting, featurevrijgave,
koersaanvraag of notificatie wordt uitgevoerd.

De callback voor query-/modelwaarnemingen is aan het checkpoint gekoppeld. Een
verschil publiceert uitsluitend een onverified manifest. Herstel van zo'n
manifest vereist opnieuw een passende observer; de gewone herstelroute kan
de mislukte modelvergelijking niet omzeilen. Rapporten bevatten alleen hashes,
aantallen en metadata, geen voorspellingen of database-dumps.

Dit is een begrensde proef, geen volledige productieacceptatie: numerieke
meta-modeluitkomsten en kandidaat-CatBoost/LightGBM-uitkomsten worden nog niet
bewezen, evenmin de dagelijkse keten of paper-engineovergang. De productie-
backend en alle bestaande bronvrijgavecontroles blijven actief zoals voorheen.

De echte query-/inferentieproef is geslaagd op een PostgreSQL 17-runner met
passende ICU-versie 153.121. Zie [het vergelijkingsrapport](project_r2_equivalence_report_20261130.md)
voor aantallen, gebruikte archieven en de nog onbewezen onderdelen. Het
proefverzoek is opnieuw gepauzeerd; productie gebruikt nog Supabase.

De vervolgproef dekt nu alle vijf parameterhorizons en het opgeslagen meta-model;
zie [het uitgebreide modelrapport](project_r2_extended_model_report_20261130.md).
De paper-dispatcher gebruikt de gedeelde factory, met een gecontroleerde
voorbereide workflowroute en expliciete productieblokkering; zie
[het paper-routerapport](project_r2_paper_route_20261130.md). Productie is nog niet omgezet.


### Verwijzingscontrole vóór bewaarbeleid (30 november 2026)

Nieuwe checkpoints bevatten een `reference_inventory` uit dezelfde MVCC-snapshot
als de rijvingerafdrukken en dump. De scan telt alle publieke rijen en registreert
R2-projectpaden en expliciete checkpoint-hashes, ook in JSON-tekstvelden, zonder
andere rijwaarden in het rapport op te nemen. Zowel het voorlopige als het
geverifieerde manifest bevat deze inventaris; herstel bewaart de inventaris.

Het opruimplan weigert kandidaten als een bereikbaar checkpoint deze controle
mist, de telling afwijkt, of gevonden verwijzingen nog moeten worden opgelost.
Dit is een conservatieve extra blokkering, geen voltooide garbage collector.
De bestaande onvolledige referentieregistratie blijft eveneens blokkerend.
Een volledige resolver voor gedeelde productie-/probeverwijzingen en een
gecoördineerde verwijderproef moeten nog volgen. Er worden geen objecten gewist
en de productiebackend blijft Supabase.

Herstel berekent de verwijzingsinventaris opnieuw uit de herstelde publieke
rijen en vergelijkt die exact met het manifest. Dit geldt ook voor herstel
van voorlopige checkpoints. Oudere checkpoints zonder inventaris blijven
herstelbaar, maar geven geen toestemming tot opruimen. Lokaal zijn 30 tests
geslaagd met echte PostgreSQL-dump/herstel, inclusief ingebedde JSON-verwijzingen
en afwijzing van een foutieve inventaris. De vijf GitHub-controles voor
voorafgaande commit `9764d27` zijn eveneens geslaagd.


### Transitieve verwijzingscontrole

Het read-only opruimplan volgt nu verwijzingen uit checkpoint-inventarissen,
manifesten, transacties en rijobjecten, inclusief JSON in tekstvelden en losse
checkpoint-hashes. Alle bereikte JSON-objecten worden op inhoudshash gecontroleerd;
bereikte dumps worden volledig gestreamd en op SHA-256 en grootte gecontroleerd.
Objectaantallen en totale gelezen bytes zijn begrensd. Onbekende veranderlijke
paden, ontbrekende objecten, verouderde inventarissen en beschadigde inhoud
leveren geen bruikbare opruimlijst op.

Alle aangetroffen probe-heads en hun herstelregistraties vormen extra wortels,
zodat gedeelde productie-/probecheckpoints beschermd blijven. Head en registratie
worden achteraf opnieuw gecontroleerd. De huidige onvolledige productieregistratie
blijft blokkerend. Dit is uitsluitend planning: gelijktijdige nieuwe verwijzingen,
beleidsmatige uitfasering van herstelpunten en daadwerkelijke verwijdering moeten
nog onder een gedeelde onderhoudsvergrendeling worden afgehandeld en bewezen.
Productie blijft Supabase; er wordt niets verwijderd.

Validatie: 52 lokale tests geslaagd, inclusief echte PostgreSQL-dump/herstel en
compactie, transitieve modelverwijzingen, gedeelde probe-dumps, gewijzigde
probe-heads, inhoudscorruptie, ontbrekende objecten en leesbudgetten.


### Onderhoudsvergrendeling en gecontroleerde verwijdering

Project-checkpointexport, journalpublicatie, runnerlevensduur en compactie delen
nu één globale vernieuwbare onderhoudslease. De collector herberekent het
opruimplan onder die lease en vergelijkt de digest met het beoordeelde plan.
Alleen toegestane onveranderlijke sleutels binnen expliciete aantals- en
bytegrenzen kunnen worden verwijderd. De productieplanning blijft geblokkeerd
zolang de referentieregistratie onvolledig is; er is geen automatische activering.

Omdat een conditionele DELETE niet wordt verondersteld, plaatst de collector
vóór verwijdering een blijvende purge-barrière. Elke DELETE moet bevestigd zijn
en een GET moet afwezigheid bevestigen voordat de barrière wordt vrijgegeven.
Bij een onzekere fout blijft de barrière actief en worden alle projectschrijvers
geblokkeerd; de collector probeert de DELETE niet opnieuw. Er is bewust geen
automatische reset van deze barrière. Alle gebruikte R2-projectclients moeten
deze vergrendeling ondersteunen voordat productie-opruiming mag worden gestart.

Een geïsoleerde runnerproef verwijdert uitsluitend één nieuw aangemaakt
wees-testobject in de eigen probe-namespace. Een ander testobject en de probe-head
moeten behouden blijven. De bestaande herstelproef herstelt daarna de compactie
en controleert de botvoortgang en triggergebeurtenissen. Oude objecten en de
productie-head worden niet gewijzigd.

Lokale validatie: 72 tests met echte PostgreSQL-dump/herstel, compactie en runner,
en 108 offline tests geslaagd (34 PostgreSQL-/optionele tests daar overgeslagen).
De afzonderlijke workflowcontrole en verwijderfoutscenario's slagen eveneens.

### Productieworkflows: resterend omzetwerk

De reproduceerbare controle `python -m maintenance.audit_project_r2_workflows`
inventariseert alle YAML-jobs, Python-ingangen, lokale importafhankelijkheden,
rechtstreekse PostgreSQL-verbindingen, broncredentials en de gedeelde schrijflock.
Zie [de workflowinventaris](project_r2_workflow_inventory.md). Deze statische
controle is geen uitvoeringsbewijs en verklaart productie nooit gereed.
Momenteel vallen 84 jobs onder een Supabase- of onvoorbereide databaseroute;
slechts één job heeft de voorbereide R2-route (paper). Dit aantal omvat ook
onderzoeks-, onderhouds- en proefjobs en betekent niet 84 dagelijkse productietaken.
Bronbots, sel_par-verversing, parameter-/meta-productie en XGBoost-scoring moeten
nog via voorbereide runtimes worden uitgevoerd en bewezen. Supabase blijft actief.

De echte verwijder- en herstelproef is geslaagd; zie
[het bewijsrapport van 1 december](project_r2_cleanup_report_20261201.md).
De 139 PostgreSQL 17-opslagtests en alle vijf overige bijbehorende GitHub-runs
zijn geslaagd. Het proefverzoek is opnieuw gepauzeerd.


De echte paper-opslag is aanvullend uitgevoerd en alle 236 transacties zijn na
het wissen van de lokale database succesvol hersteld. Daarbij zijn een verloren
modelprocescontext, v1-opvolging met bevroren trainingsherkomst en oplopend
PostgreSQL-lockgeheugen tijdens lange herstelreeksen aangepakt. Zie
[het nieuwe bewijsrapport](project_r2_paper_probe_report_20261201.md) voor de
fouten, correcties, exacte testuitslagen en financiële/operationele beperkingen.
Dit is geen acceptatie van de volledige dagelijkse keten of omschakeling.
