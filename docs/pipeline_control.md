# Centrale pipelinebediening in GitHub Actions

Open **Actions → Pipeline - centraal status en volgende batch → Run workflow** op `main`.

| Keuze | Gedrag |
| --- | --- |
| `status` (standaard) | Toont bronbots, featurebouw, parameter/meta/XGBoost, modelbeoordeling en paper. Start niets. |
| `next` | Controleert de actuele queue opnieuw. Start hoogstens één ontbrekende, reeds geplande bronbots, rekening houdend met waargenomen actieve bronruns. Start geen bot vóór zijn bestaande datatijd. |
| `selection_date` | Optionele UTC-selectiedag voor het overzicht. Startbediening is beperkt tot de actuele cyclus; historisch herstel blijft een aparte workflow. |

`next` en `auto` gebruiken dezelfde vaste bronvolgorde en foutafhandeling. Featurebouw, modellen, evaluatie en paper behouden hun bestaande triggers en invoercontroles.
Na afronding van elke beheerde bronworkflow activeert `workflow_run: completed` de centrale sturing. Die start de volgende toegelaten bron, alleen als er geen bronrun meer actief of wachtend is. De stuurworkflow zelf is geserialiseerd. Een afrondingsmelding betekent dus geen blinde start.

Als vangnet controleert de centrale cron **elk kwartier**, op minuut 07, 22, 37 en 52 (UTC). Hij begint daardoor ook vóór de ochtendbots en blijft tijdens de avond en nacht bijsturen. De oorspronkelijke datatijden van **29 bronworkflows** staan in `config/pipeline_sources.json`; hun eigen `schedule`-triggers zijn verwijderd. Een bot start pas na zijn datatijd en alleen als er geen actieve of wachtende beheerde bronruns zijn. Ook oude wachtrij-items buiten het normale datumvenster tellen mee. Handmatige starts kunnen dit maximum tijdelijk overschrijden.

De vaste planning staat in `config/pipeline_policy.json`; datatijden staan in `config/pipeline_sources.json`.

| Blok | Volgorde |
| --- | --- |
| Ochtend en marktopening | Geplande tijd: Superbot EU, seizoensscan, MR ORB, Superbot NA, tweede MR ORB |
| Kernbronnen avond | GARP/Hoogland dagelijks (`run_01hoogl.yml`) → BeursSignalen dagelijks |
| Technische scans | VCP → Minervini → CAN SLIM → Darvas → Dual Momentum → MR EOD |
| Aanvullende scans | Graham → kasstroom/Piotroski → marktsentiment → pairs → kritische selectie → xxx V2 → mail → ultmail |
| Weekbronnen, op hun weekdag | Fisher → Greenblatt → O'Shaughnessy → BeursSignalen volledig → Hoogland volledig → volatiele dipscan |
| Rapporten en selecties | Weekly Report → Weekly Report X → A trade → A trade Q |

Een eerdere vaste stap die nog op zijn datatijd wacht, wordt niet door een latere stap ingehaald. Niet-geplande weekbots worden overgeslagen. EU/NA krijgen expliciet de juiste regio.

Bij `failure` of `timed_out` volgt maximaal **twee keer opnieuw proberen**, via herstart van de mislukte jobs van dezelfde run. GitHub `run_attempt` bewaart de teller: maximaal drie pogingen inclusief de eerste, zonder tellerreset bij een nieuwe stuurcontrole. Dit geldt alleen voor runs op de huidige commit; oude vastgezette code, handmatig geannuleerde en overgeslagen runs worden niet automatisch herhaald. Na uitputting verschijnt de bot als overgeslagen in het JSON-rapport en de Summary, en kiest de planner de volgende onafhankelijke bot. Een nieuwe selectiedag heeft eigen pogingen.

Nieuwe R2-botjobs hebben een harde timeout van **90 minuten per job/poging**. Een actieve of wachtende run blijft een blokkade totdat GitHub hem als afgerond meldt; er wordt geen tweede schrijver naast gestart. Na 30 minuten verschijnt een waarschuwing met het runnummer in het JSON-rapport. Wachttijd vóór toewijzing van een runner valt buiten de jobtimeout. De bestaande wachtrij houdt haar oude tijdslimieten en wordt niet automatisch geannuleerd.

Na 12 uur wordt een oud slot niet alsnog als verse scan gestart. Ontbrekende dekking blijft een probleem voor de featurevrijgave. De bronplanning gaat na een mislukte bot verder; afhankelijke feature-/modelstappen worden daarmee niet als geldig vrijgegeven. De bestaande duurzame manifest- en dekkingscontroles beslissen daarover.

## Beursfeestdagen en weekenden

De dagelijkse koersscans gebruiken naast hun cron de gepinde beurskalenders van
`exchange_calendars`. De kalender bepaalt of de UTC-slotdatum een handelssessie
heeft; ontbrekende koersen worden nooit als bewijs van een feestdag gebruikt.
Een verkorte handelsdag telt als open. Bij een gemengd universum blijft de scan
gepland zodra één betrokken beurs open is. De twee Superbot-slots gebruiken
afzonderlijk de Europese respectievelijk Noord-Amerikaanse kalenders; MR ORB
gebruikt de kalenders van zijn bestaande vier tickerlijsten. De beurzen worden
afgeleid uit de eigen tickerlijsten, zonder koersprovider te benaderen. Ontbreekt
een lijst, is het hele universum leeg of is een beurs onbekend, dan blijft de
scan gepland: er is dan geen betrouwbaar bewijs dat alles gesloten is.

Dit geldt voor CAN SLIM, Darvas, Dual Momentum, kritische selectie, Mail, MR EOD,
MR ORB, Minervini, Superbot, Ultmail, XXX V2, VCP, pairs en de dagelijkse
seizoensscan. De mapping gebruikt `common.market_calendar` en voor de
Mail/Ultmail-lijsten ook Australische (`.AX`, `XASX`) en Israëlische (`.TA`,
`XTAE`) noteringen. Eén open beurs houdt het slot toegelaten. Niet beoordeelde
workflows behouden hun cron.

Fundamentele/nieuwsscans (waaronder kasstroom/Piotroski en marktsentiment),
wekelijkse scans, weekrapporten en de A-trade-combineerders behouden hun eigen
planning. Een feestdag voor koersen maakt die taken niet automatisch overbodig.

Gesloten dagelijkse koersslots worden niet gestart, herstart door `restart_day`,
als ontbrekend geteld of als verlopen brondeadline gemeld. De gedeeltelijke
bronvrijgave gebruikt hetzelfde aangepaste aantal verwachte slots. De Summary,
het bronrapport en nieuwe featuremanifests bewaren `market_closed_sources` met
workflow, UTC-slot en kalenderbeleid `daily_price_sessions_v1`. Dit betekent
**niet gepland wegens gesloten beurzen**, niet een verzonnen geslaagde scan.
Reeds actieve of werkelijk mislukte runs blijven zichtbaar en houden hun
bestaande blokkades. Een fout bij het lezen van de beurskalender stopt de
planning; hij wordt niet als een sluitingsdag geïnterpreteerd.

Op 1 januari 2027 hoeven gesloten koersuniversums daardoor geen historische
achterstand te melden; op zaterdag 2 januari ontstaan daarvoor evenmin nieuwe
slots. Mail/Ultmail blijven op 1 januari toegelaten: hun tickerlijsten bevatten
Tel Aviv, waarvan de gepinde kalender die vrijdag als sessie markeert. Een
ontbrekende kasstroom-, nieuws- of weektaak blijft volgens haar eigen
planning beoordeeld. Oude Telegram-berichten en oude uitvoeringen worden niet
achteraf gewijzigd. Handmatig rechtstreeks gestarte bots vallen buiten deze
centrale toelatingscontrole.

Featurebouw, modellen, evaluatie en paper behouden hun bestaande crons/vervolgtriggers en eigen invoercontroles. Andere workflows buiten deze 29 bronnen vallen buiten deze overname. De bestaande wachtrij wordt niet gewist of geannuleerd; oude runs houden hun vastgelegde code. Minder nieuwe bronstarts tegelijk moet de wachtrij beheersbaarder maken; de totale doorlooptijd en voltooiing vóór de ochtend zijn nog geen bewezen garantie.

Het overzicht staat in de run Summary; `pipeline_control.json` wordt als artifact bewaard. Een geslaagde stuurcontrole is geen bewijs van complete brondekking, correcte modeluitkomsten of Telegram-bezorging. De werkelijke feature-/modelcontroles blijven beslissend. De centrale workflow serialiseert haar bedieningsacties en leest de queue opnieuw vóór dispatch. Een mislukte of onzekere startopdracht pauzeert volgende automatische starts. Controleer de dispatch en voer daarna handmatig `status` uit: een geslaagde statuscontrole hervat de planning bij de volgende kwartiercontrole.

GitHub-statuslezingen proberen een tijdelijke netwerkfout, onvolledig antwoord
of HTTP 429, 500, 502, 503 of 504 maximaal drie keer, met 1 en 2 seconden tussenpauze. De hele
GET inclusief antwoordbody wordt herhaald; gedeeltelijke pagina's tellen niet
mee. Startopdrachten (POST) worden hierdoor nooit opnieuw verstuurd.
Na uitputting vóór enige startopdracht blijft de run rood en krijgt hij de stap
`Statuslezing mislukt vóór startopdracht`. De volgende controle mag uitsluitend
zo'n leesfout overslaan na controle van de vertrouwde repository, commit,
runpoging en jobstappen. Oudere onzekere opdrachten blijven daarbij blokkeren.
Ontbrekend bewijs, andere mislukte stappen en oude runs zonder deze marker
vragen nog steeds controle en een geslaagde handmatige `status`-run. Dit geldt
ook voor de oorspronkelijke run 52437288542; nieuwe code wijzigt oude runs niet.

## Wachten vóór de exclusieve R2-schrijver

`refresh_sel_par` heeft nu een aparte `source-preflight`-job die alleen GitHub leest. Hij gebruikt geen databasecredentials, R2-runtime of `project-r2-writer`-slot. Een handmatig opgegeven wachttijd (standaard 120 minuten) vindt daar plaats. Geplande pogingen behouden hun bestaande gedrag zonder extra wachttijd: actieve bronruns blokkeren de poging.

Pas na een geslaagde preflight gaat `refresh-r2` de schrijfqueue in. De starttijd/selectiedag wordt doorgegeven en verandert niet door wachten over middernacht. Na het herstel voert de worker de volledige bestaande controle opnieuw uit, inclusief opgeslagen bronmanifests. De worker wacht daar niet opnieuw op actieve bronnen: hij stopt vóór wijzigingen als die nog actief blijken. Een preflight is dus geen vrijgavebewijs; zonder geslaagde featurebouw wordt geen featuremanifest gepubliceerd.

Deze wijziging voorkomt wachten op bronbots terwijl dezelfde bots de exclusieve schrijver nodig hebben. Reeds ingeplande runs gebruiken hun vastgelegde oude commit en veranderen niet achteraf. Een structurele capaciteitswinst voor de hele keten moet nog met nieuwe productie-uitvoeringen worden gemeten.

De tabellen `source_bot_cycles`, `source_bot_items` en `source_bot_attempts` bewaren de hervatbare bronverwerking. De planner leest voor startbeslissingen de GitHub-runstatus en herstelt daarvoor geen database. De duurzame bronmanifests blijven de controle voor featurevrijgave.

## Telegram-waarschuwingen

De stuurworkflow meldt langdurig actieve/wachtende bots (na 30 minuten), overgeslagen mislukte runs en fouten in de sturing via de bestaande `TELEGRAM_TOKEN` en `TELEGRAM_CHAT_ID`. Het bericht bevat botnamen, runnummers, het gevolg voor de planning en een link naar het centrale overzicht. Meerdere blokkades worden samengevoegd; details staan in de Summary en artifacts.

Een verzendbewijs wordt na Telegram-bevestiging in een GitHub Actions-cache bewaard. De geserialiseerde stuurworkflow hergebruikt die cache, zodat dezelfde runwaarschuwing normaal niet elk kwartier terugkomt. Cacheverwijdering of een onzekere netwerkrespons kan een dubbel bericht veroorzaken; dit is geen garantie van exact één aflevering. Zonder bevestiging volgt een waarschuwing in GitHub en kan de volgende controle opnieuw proberen. Een Telegram-storing stopt de botplanning niet. `pipeline_alerts.json` bewaart de bezorgstatus zonder tokens of chat-ID.

## Geannuleerde dagcyclus hervatten

Kies **Run workflow → action: `restart_day` → selection_date: YYYY-MM-DD (UTC) → main**. De datum is verplicht en mag vandaag of een van de twee vorige dagen zijn. Dit annuleert zelf geen runs. Laat de actieve schrijver afronden en annuleer desgewenst eerst uitsluitend wachtende runs.

De sturing bewaart de herstartopdracht in de GitHub-runtitel. Nieuwe bronruns krijgen een expliciet dag-/tijdslotlabel; afrondingsmeldingen en kwartiercontroles vervolgen dezelfde cyclus zonder opnieuw op de knop te drukken. Geslaagde slots blijven behouden. Geannuleerde en ontbrekende slots worden op de huidige main-code opnieuw gestart, ook buiten de normale twaalfuursgrens. Oude mislukte slots blijven zichtbaar voor gericht herstel. Nieuw gestarte slots behouden de limiet van drie pogingen. Een nieuwe expliciete herstart kan eerder geannuleerde herstartslots opnieuw activeren.

Zolang er nog een beheerde bronrun actief of wachtend is, start de herstart niets. Datatijden in de toekomst blijven gelden. Na afronding hervat de normale planning. Een herstart op een vorige datum maakt nieuwe koers-/fundamentalswaarnemingen niet historisch beschikbaar: duurzame manifests en de feitelijke beschikbaarheid blijven bepalend voor feature- en modelvrijgave. Er wordt geen peildatum in de database vervalst.

## Expliciete opvolging na een bronrun

De 29 beheerde bronworkflows vragen na een centraal gestarte run expliciet een
nieuwe `pipeline_control.yml`-uitvoering met actie `next` aan. De bestaande
`workflow_run`-meldingen en cron blijven vangnetten; een volgende stap hangt niet
meer uitsluitend af van de aankomst van zo'n afrondingsmelding. Dit verandert
geen brondeadlines, marktdata, volledigheidscontrole of modelkwaliteitsgrens.

De aparte job `pipeline-followup` wacht op alle bestaande jobs. Alleen een
`workflow_dispatch` op `main` met een centraal tijdslot of herstelkenmerk komt
in aanmerking. Een geannuleerde workflow vraagt geen vervolgstap aan. Een
mislukte bron mag wel de sturing wekken: de echte mislukking blijft zichtbaar,
en de planner beslist opnieuw over begrensd herstel of onafhankelijke bronnen.
Een losse handmatige proef zonder centraal kenmerk start geen automatische keten.

Alleen deze aparte job krijgt `actions: write` om de controller te starten;
provider- en databasejobs krijgen hierdoor geen extra rechten. De opvolgjob
bevat geen database-, R2-, e-mail- of Telegramsecrets en bezet geen R2-schrijfplek.
De workflow-token is tijdelijk; er wordt geen PAT of nieuwe secret toegevoegd.

De aanvraag geeft het exacte bronrun-ID en de poging als tekst door. Omdat de
opvolgjob zelf nog bij de bronworkflow hoort, controleert de nieuwe sturing eerst
maximaal vier minuten of die volledige bronworkflow echt afgerond is. Zij
verifieert repository, `main`, beheerde workflow, centrale runnaam en poging.
Een andere poging, ongeldige herkomst, API-fout of timeout blokkeert de start.
Pas daarna worden de bestaande bron- en queuecontroles uitgevoerd, inclusief de
hercontrole vlak vóór dispatch en de centrale concurrencygroep. Er wordt geen
actieve bron als geslaagd voorgesteld om eerder verder te kunnen.

Een onzekere dispatch-POST wordt niet blind herhaald. De opvolgjob blijft dan
rood; de bestaande cron en handmatige statuscontrole blijven beschikbaar.
Het artifact `pipeline-followup-<run>-<attempt>` legt vast of de aanvraag werd
bevestigd. Het stuurartifact bevat daarnaast `pipeline_followup.json` met het
waargenomen bronresultaat. Een bevestigde aanvraag bewijst nog geen volgende
bronstart, vrijgegeven featuremanifest of geslaagde modeluitvoering.

Productieacceptatie vereist na samenvoegen: een nieuwe centraal gestarte bron,
een bevestigde opvolgaanvraag, een automatisch gestarte stuurcontrole en de
juiste volgende bron of concrete blokkade. Oude runs krijgen deze extra job
niet achteraf. De eerder gemiste historische brondata van 21 december blijven
onvolledig; deze wijziging maakt daar geen vervangende data voor.

## Checkpoints en actuele blokkadediagnose

De dagelijkse Hoogland-bron kan via de centrale planner een gecontroleerd
checkpoint hervatten na minimaal een uur rust, binnen dezelfde UTC-dag en code.
Dit is een nieuwe dispatch met dezelfde cyclusidentiteit; er worden geen
publicatie- of bezorgjobs herhaald. De totale limiet blijft drie pogingen per
tijdslot. Zie de [voorwaarden en weigeringen](hoogland_daily_resume.md).
`checkpoint_recovery` in de Summary en JSON geeft aan waarom een hervatting
wel of niet is toegelaten; de overige onafhankelijke bronnen kunnen doorgaan.

Een mislukte bronpreflight bewaart zijn exacte bronrapport nu ook bij een
exception in `project_r2_source_preflight.json`. Het dashboard kan dat rapport
ophalen en toont featureherstel voor de **afgesloten** selectiedag apart van de
lopende broncyclus. Stuurstatus ouder dan dertig minuten wordt herkenbaar gemeld;
een recent opgehaald oud rapport geldt niet als een nieuwe stuurcontrole.

De [controle van 22 december](production_review_20261222.md) onderscheidt de
bevestigde uitvoering van de nog openstaande productieacceptatie. De cron is
een GitHub-vangnet, geen gegarandeerde start ieder kwartier. Na een gemiste
start kan `next` de huidige queue en tijdsloten opnieuw controleren.
