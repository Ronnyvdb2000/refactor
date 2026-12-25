# Gedeelde koerslaag: eerste handmatige proef

Dit is een schaduwproef, geen nieuwe database en nog geen omschakeling van de geplande bots. Eén verzameljob haalt maximaal 50 tickers (standaard), 200 tickers of het volledige huidige x-universum op. De eerste beperking is bewust een kleine functionele proef; de opslagomvang en looptijd van het volledige universum worden daarmee niet vastgesteld.

## Opslag en grenzen

- Zelfde geconfigureerde R2-bucket; afzonderlijke prefix `market-data/v1/`, buiten `project/v1/` en zonder de PostgreSQL/project-writer.
- ZSTD-gecomprimeerde Parquet-blokken per maximaal 100 tickers. Vaste blokken worden op inhoud geadresseerd en na schrijven teruggelezen en gecontroleerd. De kopie op de runner wordt opnieuw gecontroleerd voordat een consument haar gebruikt.
- Een vast manifest bevat de exacte aangevraagde tickers, ontbrekende tickers, laatste koersdagen die afwijken van de cutoff, correctiebeleid, begintijd, beschikbaarheidstijd, oorspronkelijke runidentiteit, aantallen en blok-hashes.
- Afzonderlijk proefbudget: 256 MiB, maximaal 64 MiB per momentopname en 8 MiB per blok. Een voorwaardelijk bijgewerkte reserveringsadministratie voorkomt dat twee schrijvers samen het budget overschrijden. Deze grens dekt alleen de schrijvers van deze laag; het is geen Cloudflare-factureringslimiet of totale bucketlimiet.
- De bestaande projectlimiet van 4 GiB wordt niet gewijzigd. Bij een bestaand gegevensbestand zonder budgetadministratie stopt een nieuwe schrijver; er wordt niet stilzwijgend opnieuw begonnen met tellen.
- Een mislukte of onzekere upload houdt haar reservering. Dit is conservatief: hergebruikte identieke blokken kunnen meer budget reserveren dan zij fysiek extra kosten. Bij een vol budget stopt de proef vóór nieuwe blokuploads.
- Geen automatische verwijdering, overschrijving van bestaande momentopnamen of onbeperkte dagelijkse groei. Een bewaarbeleid en gecontroleerde opruiming volgen vóór dagelijkse activering. Er wordt nog geen incrementele providerupdate of gezamenlijke repair-cache toegepast.

## Tijd en kwaliteit

De aanvraag heeft een expliciete tweejarenperiode en sluit de huidige UTC-dag uit. Dat voorkomt onvoltooide sessies van vandaag, maar garandeert niet dat gisteren voor iedere beurs een handelsdag was. De manifestcontrole maakt ontbrekende tickers en afwijkende laatste koersdagen expliciet als `partial`; feestdagen kunnen daar ook onder vallen. Dit is geen vrijgave van volledige brondekking.

Er mogen geen dubbele ticker/sessies, toekomstige datums, ongeldige OHLC-relaties, ontbrekende/nonfinite waarden of negatieve volumes in het opgeslagen frame zitten. De bestaande downloadhelper normaliseert providerdata al; deze eerste proef bewaart niet de oorspronkelijke ongenormaliseerde Yahoo-response. Een ontbrekende laatste providerobservatie kan daardoor als afwijkende laatste sessie of ontbrekende ticker zichtbaar zijn, maar de precieze providerfout is daarmee niet vastgesteld.

Hergebruik vereist dezelfde UTC-beschikbaarheidsdag, maximaal twaalf uur ouderdom en exact het afgesproken `1d`/`2y`/`auto_adjust=True`/`repair=False`-contract. Intraday, andere perioden en onbekende consumenten worden geweigerd. Bij fout of verlopen data volgt geen verborgen Yahoo-fallback. Een nieuwe manifest verwijst uitsluitend naar volledig geschreven en geverifieerde blokken; een gedeeltelijk mislukte upload vervangt geen bestaande versie.

## Uitvoeren en vergelijken

Na merge op main: Actions → **Gedeelde koerslaag - handmatige schaduwproef** → Run workflow → eerst `50`. Er is geen cron. De verzameling deelt de bestaande Yahoo-wachtrij, zodat de proef geen tweede gelijktijdige scanner opzet.

Daarna draaien twee aparte controletaken voor VCP en MR EOD. Zij vergelijken:

1. Het verzamelde frame vóór R2-opslag met het frame na teruglezen, inclusief exacte waarden en datatypes.
2. De bestaande VCP- en MR EOD-calculators op beide frames, via de nieuwe opt-in `download_history`-lezer. Yahoo-downloads zijn in de lezerproef geblokkeerd.

Er worden geen live selecties, posities, e-mails of Telegram-berichten geschreven. De controle gebruikt de bestaande pure berekeningsfuncties per ticker. Het is geen volledige proef van beide live engines, beursrangschikking, bestaande posities of onafhankelijke vergelijking met een tweede providerdownload.

De normale `download_history`-route blijft bestaan zonder `SHARED_QUOTES_PATH`. De lokale lezer vereist daarnaast de beoordeelde consument `bot_00vcp` of `bot_00mr-eod`. De gewone VCP/MR-workflows zetten deze variabelen nog niet: dagelijkse activering volgt pas na beoordeelde productie-evidence.

## Metingen

Artifacts bevatten de exacte manifestkey, rijen, tickers, ontbrekende/verouderde waarnemingen, gecomprimeerde bytes, conservatief gereserveerde ruimte, collectie-/controletijd en aantallen succesvolle R2 GET/PUT/LIST-operaties plus gelezen/geschreven bytes. De counters zijn clientoperaties; interne SDK-retries en mislukte netwerkpogingen worden niet als volledige HTTP-trace geteld.

De twee controletaken lezen dezelfde R2-blokken, ieder eenmaal, en verwerken die lokaal. Het exacte aantal Yahoo-HTTP-verzoeken, bucketfacturering en winst na dagelijkse invoering worden niet uit deze proef afgeleid. `provider_http_requests` blijft expliciet onbekend. Deze proef meet serialisatie-/opslaggelijkheid op één verzameling; geen gegarandeerde verbetering van de strategie of toekomstige providerbeschikbaarheid.

## Afzonderen van ongeldige tickers

De eerste productieproef 51428583084 stopte vóór opslag wegens ongeldige OHLC-relaties. De collector controleert daarom ieder tickerframe en zondert bij een fout de volledige ticker af. Er worden geen oudere rijen als vervanging gebruikt. Het manifest blijft `partial`, bevat de ontbrekende en afgewezen tickers en bewaart de reden met maximaal vijf voorbeeldrijen. Ook bij mislukking wordt de diagnosedata als artifact bewaard. Als alle tickers zijn afgewezen, vindt geen R2-publicatie plaats. Dit is diagnose en opslag van het geldige deel voor de schaduwproef, geen herstel of vrijgave van ontbrekende koersdata.

## Afronding in aangepaste koersen

Proef 51429733594 wees onder meer A3M.MC, AALB.AS en ACA.PA af door verschillen van enkele binaire float64-stappen tussen High/Low en Open/Close. De gezamenlijke controle laat daarom maximaal acht representatiestappen toe, geschaald op de grootste absolute OHLC-waarde van de rij (minimaal schaal 1). Koerswaarden worden niet afgerond of gewijzigd. Grotere tegenstrijdigheden, ontbrekende waarden en negatieve volumes blijven fouten. Dezelfde functie wordt gebruikt door collector en opslagcontrole. Manifest en diagnose tellen de rijen waarbij uitsluitend dit afrondingsverschil voorkomt; dit is geen Yahoo-repair en veroorzaakt geen extra provideropvraging.

De beperkte dagelijkse route voor 64 gecontroleerde US-symbolen is aangesloten op de R2-jobs van
VCP en MR-EOD. `config/shared_quotes.json` registreert dit expliciet als
`limited_live_subset`; de toegestane live tickers staan in `config/provider_universe.json`.
De overige tickers en de algemene schaduwproeven behouden hun bestaande route.
Zie `docs/provider_routing.md` voor cache, bronterugval en gedeeltelijke dekking.
