# Gratis bronvolgorde: eerste bron → Yahoo → derde bron

De routerkern verwerkt per bron alleen de nog ontbrekende tickers. Een
geaccepteerd pakket wordt niet vervangen of aangevuld door een volgende bron.
Een quota- of toegangsfout stopt die bron voor de hele batch; eerdere goede
pakketten blijven beschikbaar. Programmeerfouten worden niet verborgen.

Voor Hoogland geldt een afzonderlijke complete-pakketcontrole, inclusief
identiteit, ophaaltijd, numerieke velden, valuta en expliciet gecontroleerde
velddefinities. Het samenvoegen van losse financiële velden is niet toegestaan.
De bestaande Hoogland-berekening kan nog steeds onvolledige Yahoo-gegevens
als onbekend behandelen; deze nieuwe, strengere router is nog niet aangesloten.

Status: geteste routerkern, geen actieve productie-uitwijk. In proef 51580266212 ontbrak de Finnhub-sleutel. Na het instellen van
beide sleutels controleert de nieuwe workflow de daadwerkelijke toegang. Een provider wordt pas aangesloten nadat zijn
symbolen, toegang en velddefinities echt gecontroleerd zijn. Finnhub levert
niet automatisch alle Hoogland-velden en is geen Europese vervanger.
Koersen krijgen een eigen pakketcontrole; financiële gegevens worden niet
als koershistorie gebruikt. Geen betaalde of demonstratiebron als vervanging.

## Gratis API-proef na het instellen van sleutels

`free_provider_pilot.yml` controleert AAPL en RL. Finnhub vraagt uitsluitend
`stock/metric` op: de ruwe bedrijfsgegevens worden niet als volledig
Hoogland-pakket aangemerkt. Twelve Data vraagt tien aangepaste dagbars op,
controleert identiteit, beurs, valuta, OHLCV en de laatste afgesloten UTC-dag.
Alleen ontbrekende of afgekeurde koerspakketten gaan daarna naar Yahoo.

De derde positie voor historische OHLC wordt expliciet als niet beschikbaar
op het gratis Finnhub-pakket gerapporteerd; er wordt geen betaald endpoint
geprobeerd. De proef is dus nog geen volledige drie-aanbiedersdekking.
Elke gratis client heeft maximaal vier aanvragen, verplichte tussenpauzes,
geen retries en een stop bij authenticatie-, quota- of serviceproblemen.
Sleutels gaan uitsluitend in headers. Het rapport bevat aantallen, statussen
en bronkeuzes, geen sleutels of ruwe bedrijfswaarden.

De kleine bulk met bronvermelding wordt privé in dezelfde R2-bucket bewaard
onder `market-data/v1/provider-pilot/`, met hash/readback en het bestaande
256 MiB budget. Deze bulk is expliciet `production_approved=false` en heeft
geen productie-consumentenmanifest. De reguliere bots blijven ongewijzigd.
De proef bewijst nog geen gelijkwaardigheid van twee jaar aangepaste historie,
volumes of bedrijfsdefinities. Dat wordt niet afgeleid uit een geslaagde
API-aanvraag. Op feestdagen kan de letterlijke UTC-peildatum ontbreken;
dat blijft zichtbaar en wordt niet met een fictieve handelsdag gevuld.

## Twee jaar historie en bedrijfsvelden

`provider_coverage.yml` vraagt voor dezelfde twee Amerikaanse tickers expliciet
twee jaar aangepaste historie op (maximaal 600 bars per Twelve Data-aanvraag).
De vergelijking meldt afwijkende OHLC-waarden, exact afwijkend volume,
ontbrekende sessies en de uitkomsten van de bestaande pure VCP/MR EOD-calculators
op dezelfde overlap. De rapportagetolerantie van 1e-6 voor prijzen wijzigt geen
koers of opslagvalidator en geeft geen productiegoedkeuring.

Finnhub-metrieken en het gratis bedrijfsprofiel worden naast Yahoo-velddekking,
verslagdatum en beschikbare periode-informatie gelegd. Een noteringsvaluta
wordt niet als bewezen verslagvaluta beschouwd. Kandidaatvelden zijn geen
gecontroleerde vervangers voor forward EPS of analistenaantallen. De proef
blijft beperkt tot twee tickers; resultaten gelden niet automatisch voor het
hele universum. Limieten: twee Twelve Data-aanvragen, maximaal vier Finnhub-
aanvragen en vier Yahoo-functieaanroepen. Dit laatste is geen HTTP-meting.
De volledige proefbulk blijft privé in R2; het rapport bevat afgeleide controles.

De twee Amerikaanse proefsymbolen gebruiken nu de kalender van hun eigen beurs
(exchange-calendars, bestaand vastgepind runtimepakket). De bovengrens is de
laatste echte sessie uiterlijk gisteren UTC: feestdagen en weekends worden
overgeslagen, verkorte handelsdagen blijven vereist. De tweejaarvergelijking
rapporteert ook sessies die bij beide aanbieders ontbreken. Ontbrekende echte
sessies worden niet ingevuld of verwijderd uit de meting. De bestaande router
probeert de volgende aanbieder en rapporteert resterende tickers afzonderlijk.
Deze kalenderwijziging betreft de providerproeven; dagelijkse bots zijn hierdoor
nog niet omgeschakeld. Onbekende beurzen krijgen geen aangenomen US-kalender.

### Herberekening van verschillen

`provider_impact.yml` leest uitsluitend het vastgelegde, op SHA gecontroleerde
R2-bewijs uit de tweejaarproef van 25 december. Eén begrensde R2-read; geen
providerverzoeken, geen R2-writes en geen modelpublicatie. De workflow start
handmatig of wanneer dit workflowbestand op main wijzigt.

De berekening gebruikt uitsluitend overlappende sessies, vanaf 400 beschikbare
rijen, en schuift daarna telkens één sessie vooruit. Onvergelijkbare laatste
sessies worden afzonderlijk gerapporteerd. De uitvoer onderscheidt:

- verschillen in volledige botuitvoer, inclusief prijzen en uitlegteksten;
- verschillen in VCP-selectie of MR entry/exit-signaal per ticker en datum;
- veranderingen in VCP-score en booleaanse patroonregels;
- het afzonderlijke rekenkundige effect van OHLC-prijzen en van volume, door
  gecontroleerde invoervarianten tegenover dezelfde Yahoo-momentopname te zetten.

De invoervarianten zijn alleen meetinstrumenten en worden nooit als koerspakket
bewaard of gepubliceerd. Gelijke selectie bewijst geen gelijke stops/prijzen,
geen gelijke rangschikking over het volledige universum en geen volledige
uitwisselbaarheid. Dit is een herberekening met prefixes van één opgeslagen
momentopname, geen historische point-in-time prestatiebacktest. De upstreamoorzaak
van prijsverschillen wordt niet uit deze rekenproef afgeleid.

### Eerste bruikbare gedeelde bulk

`provider_bulk.yml` verzamelt twee jaar historie voor de expliciet ondersteunde
US-symbolen AAPL en RL. Twelve Data komt eerst; alleen een ontbrekend of ongeldig
heel tickerpakket gaat naar Yahoo. Er is geen vergelijking op identieke prijzen,
stops of signalen tussen aanbieders. Een derde gratis historische bron is nog
niet goedgekeurd en wordt niet aangeroepen.

De geaccepteerde tickerpakketten gaan naar dezelfde gedeelde Parquet-koerslaag,
met hetzelfde R2-reserveringsbudget en dezelfde integriteitscontroles. Manifest
versie 2 vermeldt de daadwerkelijk gekozen provider per ticker en de begrensde
routeringsregel `free_first_us_v1`. Deze versie gebruikt de laatste echte
beurssessie uiterlijk gisteren UTC; gesloten dagen worden overgeslagen en
verkorte sessies blijven vereist. De complete sessiereeks over twee jaar moet
per opgenomen ticker aanwezig zijn. Een onopgeloste ticker staat expliciet in
`missing` en maakt het manifest `partial`; er komen geen oudere vervangingsrijen.

Beide bestaande opt-in consumenten (VCP en MR-EOD) kunnen het gecontroleerde
manifest lezen. De bulkworkflow controleert hun daadwerkelijke calculators op
de gepubliceerde en teruggelezen invoer. Dit controleert dat R2-opslag niets aan
de gekozen invoer verandert, niet dat verschillende providers identieke koersen
leveren. Bestaande Yahoo-manifesten (versie 1) blijven geldig onder hun bestaande
contract. Dagelijkse bots gebruiken hiermee nog niet het volledige universum
via de nieuwe route; de eerste inzet is beperkt tot deze twee US-symbolen.

### Dagelijkse beperkte omschakeling

De R2-jobs van VCP en MR-EOD bereiden vóór hun databasejob hetzelfde dagpakket
voor. Een begrensde, voorwaardelijk bijgewerkte R2-pointer verwijst naar het
gecontroleerde twee-symbolenmanifest. Een tweede voorbereiding op dezelfde
UTC-dag binnen de geldigheidsduur hergebruikt dit pakket zonder provideraanvragen.
De bestaande opslaglimiet omvat ook de pointer; ongeldige pointerinhoud of
integriteit veroorzaakt een fout, geen stille providerherhaling.

`SHARED_QUOTES_SUBSET_PATH` activeert de gedeeltelijke invoer voor deze twee
consumenten. Alleen AAPL/RL worden uit het pakket gelezen; andere tickers volgen
de bestaande Yahoo-route. Andere periodes of expliciete datumbereiken behouden
hun bestaande gedrag. Mislukken beide bronnen voor een beperkte ticker, dan
staat deze expliciet in `missing` en krijgt hij geen oude koers of nieuwe
Yahoo-aanvraag vanuit de consument. Ook een volledig onbeschikbare US-subset kan
als leeg versie-2-manifest met beide tickers in `missing` worden doorgegeven,
zodat de rest van het universum kan doorgaan. Het oorspronkelijke versie-1-
contract blijft ongewijzigd. Normale verschillen tussen providers blijven
geen reden voor afwijzing.

Er worden geen extra automatische berichten verstuurd. De bestaande dagelijkse
botpublicaties blijven hun normale workflow volgen. Dit is een omschakeling
voor twee koerssymbolen binnen twee bots, niet voor Hoogland-bedrijfsgegevens
of het volledige tickeruniversum.

### Uitbreiding naar 32 US-symbolen

De dagelijkse gedeelde set bevat nu 32 symbolen, vastgelegd met verwachte beurs
in `config/provider_universe.json`. AAPL en RL blijven opgenomen; de 30 extra
NYSE-kandidaten komen uit de bestaande actieve `tickers_057x.txt`-lijst.
Twelve Data moet per antwoord dezelfde ticker, beurs, USD en daginterval leveren.
Bestaande actieve uitsluitingen worden vóór provideraanvragen toegepast.
De kleine historische en Finnhub-proeven houden hun oorspronkelijke twee
symbolen en budget van maximaal vier aanvragen.

De dagelijkse route reserveert vóór ophaling maximaal 32 credits per verzameling,
met een eigen CAS-ledger van maximaal 128 gereserveerde credits per UTC-dag.
Niet gebruikte reserveringen worden niet teruggegeven; dit is een conservatieve
bovengrens, geen meting van door de provider gefactureerde credits. Bij een vol
budget wordt Twelve Data overgeslagen en blijft Yahoo beschikbaar. Een nieuw
UTC-dagnummer krijgt een nieuwe ledger; deze telt mee in het bestaande R2-budget.
Aanvragen blijven minimaal 8,1 seconden uit elkaar en stoppen bij een daggrens
of toegangslimiet. Officiële Basic-limieten: 8 credits/minuut en 800/dag;
https://twelvedata.com/pricing en https://support.twelvedata.com/en/articles/5615854-credits.
Andere scripts kunnen hetzelfde account gebruiken; de interne limiet geldt
alleen voor deze gedeelde route, en serverlimieten blijven leidend.

Een geldig ouder dagpakket met twee symbolen wordt tijdens de uitbreiding één
keer vervangen door het actuele 32-symbolenpakket. Daarna hergebruiken beide
consumenten het nieuwe pakket. Beschadigde verwijzingen blijven fouten;
het migratiepad accepteert uitsluitend al gecontroleerde oude deeluniversums.
Overige tickers, Europese markten en Hoogland-bedrijfsgegevens behouden hun
bestaande route. De nieuwe ophaling blijft gratis.

De uitgebreide set gebruikt een verwijzing die aan de ticker/beurs-configuratie
is gekoppeld. De oude twee-symbolenverwijzing blijft intact, zodat al gestarte
workflows op de oude commit hun geldige pakket kunnen blijven lezen.

### Uitbreiding naar 64 US-symbolen

De gedeelde dagelijkse set is verder uitgebreid naar 64 symbolen. De bestaande
32 blijven behouden; 32 extra NYSE-symbolen zijn uit de huidige actieve
`tickers_057x.txt`-lijst geselecteerd. Configuratie en antwoordidentiteit bepalen
nog steeds welke beurs en valuta geldig zijn. Beide bestaande consumenten
hergebruiken hetzelfde volledige pakket.

De interne creditgrens blijft 128 per UTC-dag, gedeeld met oudere 32-symbolenruns.
Een volledige collectie reserveert maximaal 64 credits; de vier-aanvragenlimiet
van de kleine probes verandert niet. De kalendercache is begrensd op 256 vensters,
passend bij deze uitbreiding. Bestaande opslaglimieten blijven gelijk.

Om niet tientallen verouderde pakketten op te vragen, gaat Twelve Data eerst
langs de beschikbare bestaande sentinels AAPL en RL. Na twee opeenvolgende
antwoorden zonder de vereiste slotdag gaat de rest van die collectie naar Yahoo.
Deze conservatieve keuze beweert niet dat de niet-bevraagde symbolen eveneens
onvolledig zijn: Yahoo valideert ze afzonderlijk. De keuze wordt als
`free_freshness_guard_triggered` gerapporteerd en geldt uitsluitend voor die
collectie. Bij een volgende collectie kan de gratis bron opnieuw worden gebruikt.
Alle creditreserveringen blijven conservatief behouden, ook wanneer minder
verzoeken nodig waren. Oude 32-symbolencaches blijven afzonderlijk leesbaar.

### Vier dagelijkse consumenten op dezelfde set

Naast VCP en MR-EOD gebruiken nu ook Darvas Box (`bot_00db`) en de Noord-Amerika-
route van SuperVAR (`bot_00supervar-na`) de bestaande 64-symbolenset. Er zijn geen
nieuwe tickers, API-credits of cachekopieën nodig door deze uitbreiding. Iedere
R2-route bereidt het gecontroleerde pakket vóór de databasewriter voor en leest
hetzelfde onveranderlijke manifest. De Europese SuperVAR-job houdt zijn bestaande
voorwaarden en ophaalroute; de voorbereiding volgt precies de Noord-Amerika-
voorwaarden, ook bij handmatige regiokeuze.

De live verificatie gebruikt de echte Darvas-analyse en de SuperVAR-functies voor
opschonen, relatieve sterkte, indicatoren, volatiliteitsdrempel en analyse. Het
vergelijkingsuniversum van deze controle is het gedeelde pakket zelf. Dit bewijst
invoerbehoud na opslag en materialisatie, niet gelijkblijvende rangschikking in
het volledige live universum. De daadwerkelijke strategielogica, regiogroepering
en publicaties zijn niet gewijzigd. Resterende tickers en andere periodes blijven
via de bestaande Yahoo-route lopen. Het gratis reserveringsbudget blijft 128.

### Zes dagelijkse consumenten, ongewijzigd aanvraagbudget

Ook Global Engine (`bot_00xxxV2`) en Minervini/SEPA (`bot_00ms`) gebruiken nu het
bestaande dagpakket voor de 64 geconfigureerde symbolen. Daarmee delen zes
R2-routes deze koersinvoer, zonder uitbreiding van het universum of de 128
creditreserveringen per UTC-dag. Hun voorbereiding en centrale opvolging volgen
hetzelfde gecontroleerde pad als de vier eerdere consumenten.

De verificatie voert de bestaande Global Engine-indicatoren en dagelijkse
signaalgenerator uit; signaaldatums worden expliciet als ISO-dag teruggegeven.
Voor Minervini/SEPA worden de bestaande relatieve-sterkteberekening, indicatoren
en tickeranalyse uitgevoerd. Benchmark- en marktregimeaanvragen blijven op hun
bestaande route; die volledige regimes worden niet door de subsetcontrole
bewezen of vervangen. Een test controleert dat een benchmark naast een gedeeld
aandeel uitsluitend voor de benchmark naar Yahoo gaat.

De productie-strategielogica, portefeuille-/exitafhandeling, valutagegevens en
normale meldingen zijn niet gewijzigd. De begrensde live verificatie publiceert
geen modelselecties en opent geen portefeuilleboek of brokerverbinding. Zij
controleert gelijkblijvende invoer en calculatoruitvoer na cachehergebruik,
niet hetzelfde volledige-universumresultaat als een andere provider.

### Acht koersinvoerroutes, met aparte bedrijfsgegevens

CAN SLIM en de rapportageroute van Dual Momentum hergebruiken nu ook de 64
koerssymbolen. Hun EPS-, institutionele en omzetgegevens worden niet vervangen
of ingevuld door de gedeelde koerslaag. De strategie- en dataleverancierlogica
voor die bedrijfsgegevens blijft intact.

Voor CAN SLIM loopt eerst quotevoorbereiding, daarna de bestaande berekening
buiten de writer, vervolgens de begrensde duurzame publicatie en bestaande
rapportage. R2-credentials zijn uitsluitend beschikbaar in de aparte
materialisatiestap; de scanopdracht en jobomgeving krijgen geen R2-sleutels.
Dual Momentum blijft databasevrije rapportage: er is geen databasebackend of
schrijfruntime toegevoegd, en de rapportopdracht krijgt geen R2-sleutels.

De live verificatie markeert beide expliciet als `quote_input_only`: zij
controleert de volledige OHLCV-invoer via een canonieke digest na lezen door
`common.io`, zonder EPS- of omzetdata te fabriceren of aanvullende company-API's
te bellen. Dit bewijst de gekoppelde koersroute, niet een volledige fundamentele
modelrun. De zes eerdere routes behouden hun echte calculatorcontrole. Het
64-symbolenpakket, de cacheverwijzing en het reserveringsbudget van 128 blijven
gelijk. Er worden geen nieuwe handmatige volledige scans of meldingen gestart.

### Tien koersroutes: Pairs Trading en Marktsentiment

`bot_01cointegr` en `bot_01marktsent` hergebruiken nu hetzelfde private
R2-dagpakket voor de 64 goedgekeurde US-tickers. De bestaande batched readers
blijven actief: uitsluitend namen buiten dit pakket gaan via hun oorspronkelijke
Yahoo-route. De gedeelde opslag, kalendercontrole en reservering van maximaal
128 gratis credits per UTC-dag veranderen niet.

Pairs Trading gebruikt het pakket alleen in live-modus. De backtest slaat de
koersvoorbereiding en materialisatie over en behoudt zijn expliciete historische
periode. De jobconditie laat die bewuste overgeslagen voorbereiding toe, maar
laat een mislukte live-voorbereiding of geannuleerde workflow niet door. De
R2-writer blijft exclusief; de voorbereiding gebruikt de Yahoo-wachtrij buiten
die writer. De koerscontrole voert de echte voorbereiding en paarselectie met
correlatievoorfilter, co-integratietoets en FDR uit op de gedeelde subset; dit is
geen volledige productie-universumscan of bevestiging van nieuwe selecties.

Marktsentiment behoudt de bestaande nieuwsroute, NEWSAPI_KEY en het bestaande
nieuwsbudget. De pakketcontrole voert de echte technische indicatoren en score
uit met `met_sentiment=False`; zij vraagt geen nieuws of bedrijfsnamen op en
rapporteert daarom expliciet `technical_only`. CAN SLIM en Dual Momentum houden
`quote_input_only`; de andere zeven routes hebben calculatorcontrole. De
statistische en sentimentbibliotheken staan onder de bestaande runtimeconstraints.

De begrensde main-verificatie controleert alle tien readers op hetzelfde
koerspakket en controleert afzonderlijk hergebruik zonder nieuwe ophaling. Dit
start geen volledige botscan, backtest, modeltraining of nieuwe meldingen.

### Dertien koersroutes, inclusief kortere vensters

BeursSignalen (`bot_01beurssign`), Volatiele Dip-Scan (`bot_01volhunter`) en de
momentumkoersen van O'Shaughnessy (`bot_00oshaughnessy`) hergebruiken nu hetzelfde
gecontroleerde pakket van twee jaar. De adapter knipt de gevraagde zes of acht
kalendermaanden, of het expliciete momentumvenster, uit het complete tickerpakket.
De oorspronkelijke koersen en sessiedatums blijven behouden. Een aanvraag die
ouder begint dan het pakket gebruikt de oorspronkelijke complete providerroute;
er worden geen oudere Yahoo-rijen aan een ander providerpakket vastgeplakt.

BeursSignalen is aangesloten in zowel de dagelijkse als de volledige workflow.
De dagelijkse scan houdt zijn aparte voorbereidings-, publicatie- en rapportjobs;
alleen de materialisatiestap heeft de R2-sleutels. De volledige workflow wekt de
broncontroller ook bij een mislukte backend-/koersvoorbereiding, via een aparte
job zonder R2-sleutels. De insideraanvraag voor US-namen
blijft een aparte Yahoo-aanvraag. De koersproef controleert daarom de technische
onderdelen (`technical_only`), zonder insidergegevens te verzinnen.
O'Shaughnessy deelt uitsluitend momentumkoersen (`momentum_only`), niet de
VC2-factoren, verslaggegevens of valutaomrekening. De Dip-Scan gebruikt zijn echte
voorbereiding en technische calculator. Het bestaande stop-/herstelbudget van
zijn Yahoo-route voor overige namen blijft gelden; al gelezen gedeelde tickers
blijven beschikbaar wanneer Yahoo daarna blokkeert.

`prepare --verify-reuse` controleert nu ook de drie native readers met zowel
`yfinance.download` als `yfinance.Ticker` verboden. Het rapport bevat hiervoor
`adapter_verified`, naast de dertien `overlay_verified`-waarden. Dit is bewijs van
koershergebruik en de vermelde berekeningsscope, niet van een volledige
productiescan, beschikbare bedrijfsgegevens of nieuw gepubliceerde selecties.
Ook een op zichzelf geldig koerspakket kan voor een strategie onbruikbaar zijn,
bijvoorbeeld wegens nul handelsvolume; die uitkomst blijft als databeperking
zichtbaar.

De grenzen blijven 64 US-tickers, maximaal 128 gereserveerde gratis credits per
UTC-dag en dezelfde private R2-opslag. KR vraagt drie jaar, mail/ultmail vijf jaar,
seizoenspatronen vijftien jaar en ORB intradaybars; die worden niet verkort om ze
in dit pakket te laten passen. Zonder ingeschakeld pakket importeert de dunne
`common.daily_quotes`-adapter geen objectopslagbibliotheken, zodat de bestaande
providerroute ook in de oude installatieomgeving blijft werken.
Graham, Fisher, Greenblatt, Hoogland en Kasstroom
hebben vooral bedrijfsgegevens en soms niet-aangepaste FX-koersen nodig. Deze
OHLCV-laag vervangt die aanvragen niet.

Controle op 26 december 2026: in de voorbereidingslogs van Hoogland-run
`51853125049`, BeursSignalen-run `51846110977` en O'Shaughnessy-run `51907791514`
stonden geen expliciete Yahoo-rate-limitmeldingen. Dat bewijst geen volledige
providerdekking: O'Shaughnessy meldde 414 onbruikbare/ontbrekende datasets en een
404 voor ING.AS. De laatst gecontroleerde feature-preflight `51849717055` stopte
op een oudere gefaalde Hoogland-bron voor selectiedatum 24 december. De log van
die bron (`51497231780`) bevestigt `Hoogland paused for Yahoo; checkpoint saved;
no publication`. De feature-preflight voerde zelf geen koersophaling uit. Nieuwe groene bronruns herstellen geen
historische beschikbaarheid en bewijzen niet dat Yahoo nooit meer blokkeert.


### Uitbreiding naar 128 US-tickers

De dertien aangesloten koersroutes kunnen nu 128 goedgekeurde US-tickers
hergebruiken. De extra 64 NYSE-symbolen staan in de actieve 057x-bronlijst.
Het budget blijft 128 gereserveerde gratis credits per UTC-dag: één volledige
reservering in plaats van twee rondes van 64. Eerdere reserveringen tellen mee;
bij onvoldoende resterend budget blijft de bestaande Yahoo-terugval gelden.
De standaard kleine providerproeven blijven op twee symbolen/vier aanvragen.

De universe-hash geeft de grotere set een eigen dagpointer. Oude pakketten en
pointers blijven intact voor reeds gestarte runs. Opslaglimieten, versheids-,
kalender- en integriteitscontroles blijven gelijk. Ontbrekende tickers blijven
zichtbaar; deze configuratie-uitbreiding is pas operationeel bewezen na een
geslaagde begrensde main-proef.


### Blijvende historie voor het volledige actieve universum

Naast de dagpakketten bestaat nu een hervatbare centrale historie met een
langste benodigd venster per ticker: twee, vijf of vijftien jaar. De bestaande
dertien readers en de langere KR/Mail/Ultmail/seizoensroutes kunnen hiervan
lokale gecontroleerde invoer lezen; SuperVAR Europa is eveneens gekoppeld.
De daadwerkelijke dekking groeit pas wanneer de nieuwe collector op main draait.
Zie [centrale tickerhistorie](central_history.md) voor de opslaggrens,
correctiecontroles, hervatregels en de resterende providerterugval.

### Verlopen dagpakket bij toelating tot de botjob

Een pakket kan na voorbereiding op `project-r2-writer` wachten en daarbij de
UTC-dag of de twaalfuursgrens passeren. `provider_live fetch` onderscheidt daarom
een aantoonbaar verlopen pakket van ongeldige, toekomstige of corrupte invoer.
Manifest én blokken worden gecontroleerd; verlopen rijen worden nooit gebruikt.

Uitsluitend bij een verder geldig verlopen pakket wordt de gedeelde overlay
voor volgende jobstappen expliciet uitgezet. De actuele centrale historie wordt
nog wel gematerialiseerd. Niet centraal beschikbare tickers volgen daarna de
bestaande native providerroute van de bot, inclusief haar limieten en foutbeleid.
Dit kan meer Yahoo-verzoeken veroorzaken en garandeert geen beschikbaarheid.
De toelatingsstap zelf doet geen providerverzoeken, verhoogt geen gratis budget
en wijzigt geen historisch bronmoment of selectiedatum.

De waarschuwing en jobsummary noemen `expired_shared_package_native_route`;
`results/shared_quote_admission.json` bewaart de oorspronkelijke manifestkey,
peildatum, beschikbaarheidstijd, controletijd en centrale materialisatietelling.
Het rapport wordt door de gedeelde R2-module als artifact bewaard. Een verse
gedeeltelijke dataset behoudt haar bestaande ontbrekende-tickerbeleid. De
gewone snapshotlezers blijven verlopen pakketten weigeren en starten zelf geen
verborgen providerfallback.
