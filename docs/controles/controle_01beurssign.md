# Controle BeursSignalen — 14 november 2026

Repository: uitsluitend Ronnyvdb2000/refactor; refactor-lab niet gewijzigd.
Scripts/workflows: strats/bot_01beurssign.py, run_01beurssign.yml (live/x-lijsten),
run_01beurssignfull.yml (full/a-lijsten). Eerdere controle_*.md geraadpleegd.

## Hersteld

- Telegram wordt niet meer geïmporteerd/aangeroepen; de onjuiste melding
  'Telegram verstuurd' is weg. E-mail en bestaande database-strategienamen blijven.
- Database-retourstatus/uitzonderingen worden gecontroleerd en in het rapport
  geteld. Opslagfouten, onverwachte analysefouten, geheel onbruikbare koersdata
  en mislukte e-mail geven een foutstatus. Een geldige lege selectie geeft wel
  e-mail en slaagt. Gedeeltelijke datadekking geeft [ONVOLLEDIG].
- Koersdata vereist Close, Volume en datums; minimaal 55 geldige afgeronde
  sessies. Lokale koersdatums blijven behouden, chronologie en duplicaten worden
  verwerkt. Vandaag/toekomstige datums worden uitgesloten. Laatste koers maximaal
  zeven kalenderdagen oud, positieve eindige Close en niet-negatief eindig volume.
  Ongeldige laatste waarneming wordt geweerd, niet vervangen door een oude koers.
  Oudere ongeldige rijen worden verwijderd; er wordt niets vooruit ingevuld.
  Recent handelsvolume en een bruikbare voorafgaande 20-sessiebaseline zijn vereist.
- Signaaldag telt zoals voorheen niet mee in het vergelijkingsvolume. Score,
  koers en ratio's blijven nu ongerond tot presentatie. Ranking is deterministisch
  op scorefractie, volumeratio en ticker. Koersdag staat in e-mail en database;
  datum in selecties is nu de signaaldatum, niet de scriptstartdatum.
- Insiderberekening gebruikt uitsluitend Shares, nooit Value (geldbedrag).
  Alleen herkenbare koop/verkooptransacties binnen 90 dagen en niet in de toekomst
  tellen mee. Tijdzones worden op UTC afgestemd. Verkoopaantallen worden als
  absolute aantallen afgetrokken. Ontbrekende/onbruikbare aantallen, dubbelzinnige
  labels of ontbrekende transacties geven onbekend, geen fictieve nul.
  Onbekende insiderdata staat bij databeperkingen en geeft geen extra scorepunt.
- Een ticker wordt eenmaal per beursclassificatie (VS/niet-VS) geanalyseerd,
  inclusief caching van missers. Overlap blijft per beurs zichtbaar/opgeslagen.
  Volledige kandidaatcount is gescheiden van de begrensde topselectiecount.
  Ook bij nul kandidaten toont de topsectie eventueel lagere scores expliciet
  als onder de selectiedrempel. Lege/ontbrekende lijsten worden gemeld.
- Beide workflows behouden planning, Python 3.11, e-mail- en databasesecrets.
  PYTHONUNBUFFERED toont voortgang direct; concurrency voorkomt overlap van
  dezelfde workflow op dezelfde branch. De twee modi mogen naast elkaar draaien.
  Alleen contents: read, geen workflow-push. CLI accepteert uitsluitend live/full;
  ongeldige modi starten niet meer stilzwijgend een live scan. De oude backtest
  deed geen berekening en is niet langer als bruikbare modus aangeboden.

## Modelgrenzen

De bestaande criteria/drempels blijven: boven VWAP20 en VWAP50, maximaal 8%/6%
boven VWAP20, overheadpercentiel 75/70, volume minimaal 1,5x/1,8x; minimumscore
3, top 5/3 (live/full). Niet-VS maximaal 3 punten; VS maximaal 4 inclusief insiders.
VS-classificatie blijft op beurslijstnummer 048/055/056/057 gebaseerd, niet op
onafhankelijk geverifieerde ondernemingsdomicilie of SEC-dekking.

Dit is een eigen heuristiek. 'VWAP' is een volumegewogen gemiddelde van dagelijkse
slotkoersen, geen intraday VWAP. Overhead is een histogram van slotkoersen en
volume over maximaal de laatste 60 sessies; 55 sessies blijven toegestaan.
Geen verandering naar een andere strategie of gevalideerde prestatieclaim.
Yahoo-data en insiderlabels worden niet onafhankelijk geverifieerd. Geen
publicatiedatummodel of historische backtest van insiderinformatie. Onbekend is
geen bewijs van afwezigheid van insiderhandel. Geen orders of portefeuilleboekingen.
Koersen blijven bronkoerseenheden (mogelijk pence), zonder FX-conversie.
De daggrens en zevendagengrens zijn geen specifieke beurskalender; ook na het
slot wordt vandaag conservatief overgeslagen. Verwijderde slechte oudere rijen
kunnen gaten in de gebruikte sessies achterlaten.

## Validatie

28 nieuwe offline regressietests geslaagd, plus 40 bestaande MR-tests.
Yahoo, database en e-mail gemockt; geen echte meldingen of database-inserts.
Beide workflows geparseerd, CLI/compile en git diff --check gecontroleerd.

```
python -m unittest discover -s tests -p 'test_01beurssign.py' -q
python -m unittest discover -s tests -p 'test_00mr.py' -q
python -m py_compile strats/bot_01beurssign.py
```

Live hertests van BeursSignalen staan nog open voor beide workflows op main.
Controleer datadekking, onbekende insiderdata, koersdatums, opgeslagen aantallen
en ontvangen e-mail. Tijdens deze controle zijn geen live runs gestart.

## Overgedragen herteststatus

Volgens de gebruikersoverdracht zijn O'Shaughnessy, Supervar, VCP en xxxV2
technisch live geslaagd, met gemelde databeperkingen. Deze runs zijn hier niet
opnieuw uitgevoerd/gevalideerd. MR EOD en ORB na commit e77d85b staan nog open;
ORB vereist ook een test tijdens daadwerkelijk geopende beursuren.


## Live x-lijsten en herstel laatste Europese koers — 14 november

Aangeleverde live-run op commit 6d99f5a is technisch geslaagd: 446/1000 unieke
gevraagde tickers geanalyseerd, 3/3 selecties opgeslagen, e-mail bevestigd en
Telegram uit. Dekking was onvoldoende: vrijwel heel Europa werd geweerd wegens
een ongeldige laatste koers. Dit is geen inhoudelijk afgeronde wereldwijde scan.

Rechtstreeks gereproduceerd met yfinance 1.8.0 voor ASML.AS en AIR.PA: op
13 november waren slotkoers en adjusted close NaN terwijl volume aanwezig was.
Auto-adjust maakte daardoor ook Open/High/Low NaN. Zonder auto-adjust waren
Open/High/Low aanwezig, Close nog steeds NaN. Een heraanvraag met repair=True
herstelde dezelfde sessie voor beide tickers. Dit bevestigt bron-/herstelgedrag;
het valideert niet onafhankelijk de door Yahoo gereconstrueerde slotkoersen.

Bij een ongeldige laatste koers/volume doet de bot nu één gerichte heraanvraag
met repair=True. Alle validaties blijven gelden; dezelfde laatste koersdag moet
terugkomen. Oudere data is geen vervanging voor een nog steeds ongeldige laatste
sessie. Datum, Close en Volume staan nu in de foutmelding. Herstel wordt gelogd,
in de databeperkingen gerapporteerd en als data_note bij selecties opgeslagen.
Ook een geslaagde herstelde analyse houdt daarmee een [ONVOLLEDIG]-markering.
Geen wijziging van scoredrempels, geen gefabriceerde prijzen of forward-fill.

32 offline tests geslaagd (vier nieuwe hersteltests), plus twee echte read-only
Yahoo-analyses: ASML.AS en AIR.PA kregen beide koersdag 2026-11-13 terug na herstel.
Geen e-mail of database-insert bij die twee controles. Nieuwe workflowruns voor
x- én a-lijsten zijn nodig om de volledige dekking na dit herstel te beoordelen.
Een nog lopende run met de eerdere commit krijgt de fix niet automatisch mee.

## Mislukte live x-hertest: repair-afhankelijkheid — 14 november

De aangeleverde run op commit 1e3b0f0 (05:02–05:10 UTC) is mislukt met
exitcode 1: Yahoo-repair probeerde sklearn.cluster.DBSCAN te importeren, terwijl
de workflow scikit-learn niet installeerde. Dit is een ontbrekende dependency
van de herstelroute, geen bewijs dat alle betrokken tickercodes ongeldig zijn.
De eerdere lokale omgeving had die dependency al, zodat de twee lokale
Yahoo-controles dit installatieprobleem niet blootlegden.

445/1000 tickers werden geanalyseerd en 3/3 selecties opgeslagen (PLGO, CRH, DV).
Dat valideert die inserts, maar niet de Europese dekking; de run blijft mislukt.
De gegevenscontrole is niet versoepeld en de foutstatus wordt niet onderdrukt.

Beide workflows (run_01beurssign.yml en run_01beurssignfull.yml) installeren nu
expliciet scikit-learn via dezelfde Python-interpreter als de bot. Een aparte
DBSCAN-importcontrole vindt plaats vóór de scan, zodat een ontbrekende of
kapotte installatie direct zichtbaar wordt. De workflow-regressietest controleert
deze dependency en importcontrole voor beide modi. Telegram blijft uit en de
bestaande e-mail-/databasesecrets blijven behouden. Alleen deze twee workflows,
hun bestaande test en dit verslag worden gewijzigd.

32 offline regressietests geslaagd. Beide workflows opnieuw starten op de
nieuwe main-commit om de volledige scan inclusief Europese dekking te valideren.
Oude runs blijven de dependencyconfiguratie van hun eigen commit gebruiken.

Aanvullende verificatie: in een nieuwe lokale Python 3.12-omgeving uitsluitend
de workflowpakketten geïnstalleerd. pip check meldt geen conflicten. DBSCAN-import
en een kleine clustering slagen (yfinance 1.8.0, scikit-learn 1.9.1). In diezelfde
omgeving herstellen ASML.AS en AIR.PA met de echte Yahoo-route beide koersdag
2026-11-13. Geen e-mail of database-insert bij deze controles. De Actions-workflows
blijven Python 3.11 gebruiken; de volledige live hertest op de runner staat open.


## Hertest 14 november 2026 en Yahoo-pauzes

X-run op 6511591: 993/1000 analyses, 13/13 inserts en e-mail bevestigd, Telegram uit. Full-run: 13.945 unieke tickers gevraagd, 468 analyses, 5/5 inserts. Vanaf Frankfurt aanhoudende YFRateLimitError, exitcode 1; geen expliciete e-mailbevestiging in de log.

Full krijgt 0,5 seconde tussen analyses en 30 seconden na iedere 100 nieuwe analyses. Expliciete YFRateLimitError, ook uit insiders, geeft drie pauzes van 60, 180 en 300 seconden met herpoging van dezelfde analyse. Sleeps duren maximaal 30 seconden per stuk. Live behoudt zijn gewone tussenpauze maar gebruikt dezelfde herstelpauzes. Een herpoging kan reeds uitgevoerde history-aanvragen herhalen. Andere fouten worden niet herhaald.

Na de vierde rate-limitfout stopt de run nieuwe analyses, gebruikt reeds gecachte resultaten, vermeldt overgeslagen aantallen per lijst, bewaart geldige selecties en probeert het onvolledige rapport te mailen. De job blijft terecht rood. Foutieve a-symbolen blijven afzonderlijk open; er worden geen suffixen gegokt. Pauzes garanderen geen opheffing van Yahoo-blokkades. De bestaande full-timeout van 300 minuten blijft gelden; de extra wachttijd kan die limiet bereiken. Nieuwe full-hertest nodig.

Validatie: 38 offline tests geslaagd onder lokale Python 3.12, inclusief herstel na rate limiting, begrensd wachtbudget, stoppen van nieuwe aanvragen, periodieke pauze en e-mailrapportage. Geen live diensten aangeroepen.


## Verkorte Yahoo-herpoging — 19 november 2026

Deze wijziging vervangt het hierboven beschreven wachtbudget van negen minuten.
Live en full doen maximaal één herpoging na 60 seconden. Bij een blijvende
Yahoo-limiet stopt de engine nieuwe analyses en meldt hij de overgeslagen dekking.
De gedeelde logdetectie herkent ook een gelogde 429 als yfinance geen exceptie
doorgeeft. Onverwachte fouten worden niet herhaald. De volledige tickerlijsten,
selectievoorwaarden, opslag en beide rapportkanalen blijven behouden.
Telegram is sinds 1e1e04c weer actief; de oude logtekst “Telegram uit” is verwijderd.
Een herpoging voert de analyse opnieuw uit en kan eerdere bronaanvragen herhalen;
het betreft geen onbeperkte retrylus. Live doorlooptijd is nog niet gevalideerd.

Gerichte offline validatie: 41 tests en vier deeltests geslaagd, inclusief
herstel na één limiet, stoppen bij aanhoudende limieten, 60 seconden totaal
wachtbudget en detectie van een uitsluitend gelogde 429. Uitgaand netwerk
was tijdens de tests geblokkeerd. Geen live scan gestart.

## Dagelijkse R2-adapter — correctie van 22 december

De bovenstaande beschrijving van opslag op de signaal-/koersdatum hoort bij de
directe engine-aanroep. Productie gebruikt `maintenance.project_r2_beurssign_source`:
zij bewaart de nieuwe selectie op de UTC-beslisdatum en behoudt de oorspronkelijke
koersdatum in de parameters. Dit voorkomt terugdatering en conflicten met een
oude dagbeslissing. Zie `docs/production_review_20261222.md` voor de vastgestelde
fout, regressies en nog afzonderlijk te bevestigen productie-uitvoering.
