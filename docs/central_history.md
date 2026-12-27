# Blijvende centrale tickerhistorie

Deze wijziging voegt een hervatbare centrale historie toe, naast de bestaande
128-symbolenpakketten. De code staat pas operationeel aan na samenvoegen op
`main` en een geslaagde eerste workflowrun. Het aantal opgeslagen tickers wordt
uit R2 gemeten; een configuratie of groene offline test bewijst geen brondekking.

## Universum en eerste vulling

`python -m maintenance.central_history --plan` bepaalt het actuele universum
zonder provider- of R2-verzoeken. Bronnen zijn `data/tickers_00.txt` t/m
`tickers_09.txt` en alle bestaande driecijferige `a`- en `x`-lijsten. Ook nieuwe
lijsten met die naamvorm worden automatisch opgenomen. De `d`-archieven en
`m`-statusbestanden zijn geen tickerinvoer. Bekende `FILE CREATION TIME`-regels
zijn bronheaders. Overige ongeldige invoer stopt de planning. De bestaande
corporate-event- en datakwaliteituitsluitingen blijven gelden.

Op 26 december 2026 bevat de geteste code 14.275 actieve unieke tickers. Dit is
het te verwerken universum, niet het aantal al opgeslagen of beschikbare tickers.
De collector vraagt bij de eerste vulling de langste benodigde periode per
ticker op: vijftien jaar voor namen in x-lijsten (seizoenspatronen), vijf jaar
voor de genummerde Mail/Ultmail-lijsten en twee jaar voor de aanvullende
a-lijsten. Overlap krijgt het langste venster; uitbreiding naar een langere
periode leidt automatisch tot een backfill. Een jongere notering kan minder historie opleveren; de daadwerkelijk
beschikbare eerste koersdatum blijft zichtbaar. Intraday-, FX- en bedrijfsgegevens
zijn geen vervanging door deze aangepaste dagelijkse OHLCV-reeks.

`central_history.yml` start elk uur op minuut 15 en eenmaal na relevante code op
main. Maximaal 1.000 tickers en twintig minuten verwerking per run; de job deelt
de bestaande `refactor-yahoo-daily`-wachtrij. Gelijke datumvensters worden in
groepen van maximaal tien tickers opgehaald, met drie seconden tussen groepen.
Bestaande Yahoo-burstlimieten en onmiddellijke 429-stop blijven gelden. Een run
kan minder tickers verwerken wegens wachtrijen, responstijd of bronproblemen;
er is geen garantie dat de eerste vulling of dagelijkse dekking binnen een
bepaald aantal uren voltooid is.

## Bewaren, aanvullen en hervatten

- Prefix `market-data/history/v1/` in dezelfde R2-bucket; los van de projectdatabase
  en de bestaande `market-data/v1/`-momentopnamen.
- Eén atomair, conditioneel vervangen object per ticker met ZSTD-Parquet,
  tickeridentiteit, datumbereik, SHA-256, herkomst en kalenderdekking. Geen nieuwe
  volledige momentopname per dag en geen automatische verwijdering van historie.
- Oudere rijen worden behouden. Normaal wordt alleen vanaf zeven kalenderdagen
  vóór de laatste opgeslagen koers aangevuld. De kleine overlap controleert of
  prijzen en volume nog dezelfde basis hebben. Bij een wijziging volgt een
  volledige herophaling van die ticker; bronnen worden niet aan elkaar geplakt.
- Oudere ontbrekende sessies krijgen per poging één gerichte herstelophaling:
  zeven dagen vóór het eerste gat tot hoogstens 31 dagen erna. Overlap bewaakt
  ook hierbij de koersbasis; bestaande sessies mogen niet verdwijnen. Een
  aanhoudend gat blijft expliciet.
- Iedere negentig dagen volgt ook een volledige controle voor correcties buiten
  de overlap. Dit kan niet garanderen dat elke externe correctie onmiddellijk
  zichtbaar wordt. Een antwoord dat bestaande sessies weglaat wordt afgewezen.
- Een feestdag of weekend zonder nieuwe beurssessie hergebruikt de opslag zonder
  Yahoo-aanvraag. Beschikbare beurskalenders bepalen verwachte sessies; onbekende
  suffixen blijven expliciet ongeverifieerd. Ontbrekende echte sessies worden
  opgeslagen als gaten, nooit ingevuld of als feestdag bestempeld.
- De catalogus bewaart de laatste poging per ticker. Nog niet verwerkte namen en
  daarna de oudste pogingen krijgen voorrang. Een poging komt na twintig uur
  opnieuw in aanmerking. Bij een Yahoo-blokkade stopt de run onmiddellijk en
  geldt centraal zes uur afkoeling. Eerder geslaagde tickerwrites blijven intact.

De nieuwe ruimte heeft een harde grens van **2 GiB**, inclusief 16 MiB gereserveerd
voor de catalogus. Per ticker geldt maximaal 1 MiB en 6.000 rijen. Een reservering
blijft conservatief behouden bij een onzekere upload; bij vervanging wordt de
bestaande reservering hergebruikt zolang deze voldoende is. Alle tickerwrites
gebruiken `IfMatch`/`IfNoneMatch` en worden teruggelezen. Budgetuitputting,
integriteitsfouten en conflicten stoppen de run. Er is geen automatische
budgetverhoging, betaalde provider of opruiming. Of alle benodigde reeksen
binnen 2 GiB passen moet blijken uit de eerste werkelijke vulling. Deze grens
is geen factureringslimiet voor de gehele bucket of andere toepassingen.

## Botlezers en overgang

De bestaande dertien routes met `provider_live fetch` materialiseren bij die
stap ook de beschikbare centrale tickers buiten de oorspronkelijke US-set.
Alleen de materialisatiestap krijgt opslagcredentials. Alleen de tickerlijsten die bij de betreffende bot horen worden geëxporteerd;
de meeste bots gebruiken het kleinere x-universum. Bots ontvangen via
`CENTRAL_QUOTES_PATH` een lokale, gecontroleerde tweejarenweergave. `common.io`
en de native dagkoersadapter lezen die rijen voordat de bestaande route volgt.
De per-ticker bestandsnaam en hash, het manifest, de versheid en de koersdekking
worden opnieuw gecontroleerd. De strategie krijgt geen R2-schrijfbevoegdheid
van deze uitbreiding.

Een nog niet gevulde ticker behoudt tijdens de overgang de bestaande route.
Een vandaag expliciet mislukte centrale ticker wordt voor het gedekte
standaardvenster niet opnieuw door iedere bot opgehaald. Een onvolledige
sessiereeks levert geen stilzwijgend complete invoer. Oudere datumbereiken,
niet-aangepaste FX en onbekende kalenders blijven op de bestaande route.
De opslag bevat maximaal vijftien jaar; de bestaande dertien materialisaties
exporteren alleen twee jaar om onnodig runnerverkeer te beperken. KR, Mail en Ultmail krijgen een aparte vijfjarenexport, de seizoensbot een
vijftienjarenexport en SuperVAR Europa een tweejarenexport. Deze vijf routes
lezen uitsluitend opgeslagen invoer bij de voorbereiding; zij starten daarbij
geen nieuwe providerophaling. Niet gevulde of niet ondersteunde aanvragen
behouden ook daar hun bestaande route. ORB-intraday en bedrijfsgegevens vallen
buiten deze dagelijkse koerslaag.

Het bestaande gratis Twelve Data/Yahoo-pakket blijft ongewijzigd beschikbaar
als overgangsroute. De nieuwe lange historie gebruikt Yahoo, zodat geen korte
Twelve Data-reeks met een andere historische koersbasis wordt gecombineerd.

## Controle

Offline tests gebruiken echte Parquet-code en een conditionele R2-testopslag,
zonder live provider- of cloudwrites. Ze controleren initiële opslag, batched
ophaling, incrementeel aanvullen, dividend/splitachtige correcties, hervatten,
429-afkoeling, opslaglimieten, corrupte invoer, mislukte writes, kalendergaten en
de bestaande `common.io`- en native botlezers.

De workflow bewaart uitsluitend afgeleide metadata in
`central-history/report.json`: universum, pogingen, resultaten, resterende
namen, reserveringen en stopreden. Koersbulk blijft privé in R2. Na samenvoegen
moeten die live rapporten bevestigen hoeveel tickers werkelijk zijn opgeslagen,
hoe snel de vulling vordert en of de opslaggrens voldoende is.

## Ongeldige bronregels blokkeren niet de volledige collector

De productieverzamelaar zondert syntactisch ongeldige tickerregels af en bewaart
bronbestand, ticker en reden in `central-history/universe-rejections.json` bij
het Actions-artifact. Geldige tickers blijven verwerkt worden; afgewezen regels
worden niet naar Yahoo gestuurd. Dit is geen bewijs dat overige symbolen bestaan
of volledige koersdekking hebben. De standaard planning-API blijft strikt tenzij
de aanroeper expliciet een afwijzingsregister meegeeft. Opslagbudget en
providerlimieten blijven ongewijzigd.
