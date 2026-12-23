# Bronkwaliteit: herhaling en tijdelijke actieve uitsluiting

Vergelijking van proeven 51429733594 (50 tickers, job 158919232511) en 51432825225 (200 tickers, job 158929925866), beide van 23 december 2026:

| Groep | Vastgesteld | Actie |
|---|---|---|
| AAIF.L, AAZ.L, ABF.L, ACSO.L | Dezelfde tegenstrijdige historische OHLC-waarden in beide downloads | Handmatig beoordeelde actieve quarantaine vanaf 23 december |
| A3M.MC, AALB.AS, ACA.PA | Eerdere afwijzing door enkele float64-representatiestappen | Kleine afrondingstolerantie hersteld; niet uitgesloten |
| Andere 21 OHLC-afwijzingen in de grotere proef | Eén onderzochte download, meestal Britse noteringen | Nog geen globale actieve uitsluiting; per-snapshot quarantaine blijft zichtbaar |
| ATH.TO | Eén download zonder bruikbare historie | Niet permanent geschrapt |
| 96 opgenomen tickers met een afwijkende laatste koersdatum | Andere categorie dan OHLC-afwijzing; Noord-Amerikaanse bronhistorie nader te onderzoeken | Geen collectieve tickerverwijdering |

Voorbeelden: AAIF.L heeft op 21 december Close 301,79999 bij High 295; ABF.L heeft op 2 maart Open 1965,84511 bij High 1949,85044. Dat valt niet onder de beperkte acht-stappen-float64-tolerantie. Dit toont tegenstrijdige velden voor de huidige OHLC-berekeningen, niet waarom de bron die waarden levert. Providerfouten, noteringsconventies en oorspronkelijke datavorm zijn niet afzonderlijk vastgesteld. Twee herhalingen op dezelfde dag bewijzen geen definitieve onbruikbaarheid van het aandeel.

De onafhankelijke diagnose 51432502161 bevat voor AAPL 18, 21 en 23 december, maar geen 22 december, zowel in ruwe als aangepaste yfinance-historie. AALB.AS bevat de 22e wel. Dit is geen bewijs van delisting en ook geen bewijs dat uitsluitend `auto_adjust` de ontbrekende dag veroorzaakt. Er worden geen ontbrekende koersen gemaakt of oudere sessies als nieuwe voorgesteld.

## Uitvoering

`config/market_data_quality.json` bewaart vier expliciet beoordeelde quarantaines, met datum, reden, voorbeeld, twee bewijsruns en herbeoordelingsdatum 30 december. De bestaande actieve tickerfilter past ze toe vóór providerwerk. De bronbestanden, masterlijsten, opgeslagen selecties en koershistorie blijven ongewijzigd. Historische backtests behouden hun bestaande ruwe-universumcontext; expliciete peildata vóór 23 december blijven de oorspronkelijke tickers zien.

De herbeoordelingsdatum is geen automatische vrijgave. Na gecontroleerd herstel kan `exclude_through` gedateerd worden ingevuld; de oude beslissing blijft daarmee reproduceerbaar. Logs tonen de uitsluitings-ID's en een aparte kwaliteitspolicy-hash. Dit is een tijdelijke scanmaatregel, geen nieuw corporate event en geen permanente verwijdering uit alle analyses.

De andere dataproblemen zijn hiermee niet opgelost. Het uitsluiten van vier tickers kan geen ontbrekende handelsdag bij andere aandelen of ontbrekende workflowuitvoering herstellen. De koerslaag blijft een schaduwproef totdat dekking, sessiedata en bronkwaliteit voldoende zijn gecontroleerd.
