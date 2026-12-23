# Meting dubbele Yahoo-opvragingen — 23 december 2026

## Uitkomst

Negen dagelijkse bots construeren elk een aanvraag voor dezelfde 2063 actieve tickers, met twee jaar daghistorie en aangepaste koersen. Dat zijn 18.567 ticker-historiebehoeften voor 2063 unieke aanvraagspecificaties: 16.504 herhalingen (88,89%). Dit is gemeten door de echte live-ingangen uit te voeren met onderschepte downloads; er zijn geen Yahoo-verzoeken uitgevoerd tijdens de meting.

De percentages betreffen overlappende databehoefte. Het zijn geen gemeten HTTP-, byte- of tijdbesparingen. Hergebruik vereist een expliciet gezamenlijk waarnemingsmoment en sessie-einde, dezelfde correctie/repair-policy en gecontroleerde actualiteit. De onderzochte productieruns liepen aan weerszijden van UTC-middernacht en leverden daardoor niet noodzakelijk identieke inhoud.

| Bot | Dagkoersperiode | Actieve tickers | Historiebatches in productie | Productierun |
|---|---:|---:|---:|---|
| CAN SLIM | 2 jaar | 2063 | 207 | [51178344715](https://github.com/Ronnyvdb2000/refactor/actions/runs/51178344715) |
| Darvas Box | 2 jaar | 2063 | 207 | [51183784705](https://github.com/Ronnyvdb2000/refactor/actions/runs/51183784705) |
| Dual Momentum | 2 jaar | 2063 | 207 | [51192979735](https://github.com/Ronnyvdb2000/refactor/actions/runs/51192979735) |
| Minervini | 2 jaar | 2063 | 207 | [51173893086](https://github.com/Ronnyvdb2000/refactor/actions/runs/51173893086) |
| VCP | 2 jaar | 2063 | 207 | [51168443467](https://github.com/Ronnyvdb2000/refactor/actions/runs/51168443467) |
| MR EOD | 2 jaar | 2063 | 207 | [51196752032](https://github.com/Ronnyvdb2000/refactor/actions/runs/51196752032) |
| xxx V2 | 2 jaar | 2063 | 207 | [51236250868](https://github.com/Ronnyvdb2000/refactor/actions/runs/51236250868) |
| Cointegratie | 2 jaar | 2063 | 207 | [51217527606](https://github.com/Ronnyvdb2000/refactor/actions/runs/51217527606) |
| Marktsentiment | 2 jaar | 2063 | 207 | [51212912861](https://github.com/Ronnyvdb2000/refactor/actions/runs/51212912861) |

Deze negen echte productielogs bevatten samen 1863 batchstarts en 18.567 aangevraagde tickerplaatsen. Iedere scan registreerde bovendien één tickerfallback: negen extra tickerpogingen. CAN SLIM publiceerde niet succesvol, maar zijn voorbereiding inclusief download wel; Dual Momentum is een rapportageroute zonder databasewrites. Dit is bewijs van downloadgedrag, geen bewijs van volledige bronpublicatie.

Tussen de eerste en laatste batchstart ligt per scan 13,92 tot 18,36 minuten. Samen is dat 149,26 minuten gemeten downloadfase-span. Dit sluit de afronding van de laatste batch uit en is geen totale workflowduur. Er is geen proef met gedeelde opslag uitgevoerd waarmee een tijdwinst is vastgesteld.

Een tiende consument, Seizoenseffecten, vraagt dezelfde 2063 tickers met 15 jaar historie op. Inclusief deze afzonderlijke specificatie bedraagt de offline vraag 20.630 ticker-historiebehoeften en 4126 unieke specificaties: 80% herhaling. De ochtendrun wordt niet zonder actualiteitscontrole met avonddata samengevoegd.

## BeursSignalen: extra druk door ontbrekende slotkoersen

De mislukte [run 51252867163](https://github.com/Ronnyvdb2000/refactor/actions/runs/51252867163/job/158316310641) bevat 999 expliciete regels `heraanvraag met Yahoo-repair`. Alle 999 vermelden `Close=nan` op de laatste koersdag. Daarmee zijn 999 extra aanroepen van de koershistorie-herstelroute vastgesteld, bovenop de basisopvragingen; het aantal onderliggende HTTP-verzoeken is niet gelogd.

Voorbeeld: `A5G.IR`, koersdag 2026-12-22, `Close=nan`, `Volume=1945387.0`. Ook de laatste regel vóór de limiet bij `MAT` vermeldt een ontbrekende slotkoers en aanwezig volume. De scanner meldde 1004 bruikbare ticker/beurstype-analyses. Dat is geen teller voor het totale aantal verzoeken of alle mislukte analyses.

Deze herstelopvragingen bewijzen extra aanvraagdruk. Ze bewijzen niet welke Yahoo-drempel geraakt werd, of de limiet per IP/sessie/endpoint gold, of waarom de oorspronkelijke slotkoersen ontbreken. Ruwe oorspronkelijke en aangepaste koerskolommen en interne yfinance-verzoeken zijn niet vastgelegd. De eerdere verklaring die ontbrekende koersen als mogelijke aanjager onvoldoende gewicht gaf, was te beperkt.

## Methode en grenzen

Reproductie vanuit de repository: `python -m maintenance.measure_yahoo_overlap`.

De tien echte live-ingangen bouwen hun universum met de bestaande actieve tickerfilter en batching. Alleen de historieaanroep wordt vervangen door een teller met lege retourdata. Providerfuncties en netwerktoegang zijn geblokkeerd; notificaties en selectiecallbacks zijn vervangen. Eventuele scanbestanden ontstaan in een tijdelijke map. De lege retourdata betekenen dat dit geen strategie- of rendementsproef is. Bestands-hashes en de volledige aanvraaglijsten staan in de JSON-uitvoer.

De 15-jaar-consument is een offline meting; zijn productierun is niet in deze logsteekproef opgenomen. BeursSignalen, ORB-intraday, fundamentele bots, valutakoersen, wekelijkse bots, combiners, voorwaardelijke vervolgdownloads en modellen vallen buiten het negen-bots-subtotaal. Hoogland vraagt vooral fundamentele gegevens op en mag niet als een volledige dubbele aandelenhistoriedownload worden meegeteld. De totale repo-aanvraagdruk is dus niet bepaald.

Niet gemeten: volledige HTTP-verzoektelling, bytes, provider-cachehits, Yahoo-limietdrempel en werkelijke besparing na invoering van gedeelde opslag. Bestaande logs zijn daarvoor onvoldoende. Een volgende instrumenteerde productieproef moet aanvragen per endpoint, ticker, periode, interval, correctiebeleid, poging, resultaat en duur tellen, zonder tokens/cookies/URL-querygeheimen te registreren.

## Prioriteit op basis van deze metingen

1. Deel de tweejaar-daghistorie tussen de negen consumenten via één gecontroleerde momentopname met expliciete beschikbaarheidsdatum; behoud aparte intradaydata en actualiteitsregels.
2. Onderzoek de 999 ontbrekende laatste slotkoersen en leg ruwe versus aangepaste velden vast; verberg ontbrekende koersen niet met oudere waarden.
3. Deel ook gecontroleerde repair-resultaten en begrens herhaalde pogingen voor hetzelfde ontbrekende gegeven; tijdelijke negatieve cache mag noodzakelijke latere updates niet blokkeren.
4. Meet daarna HTTP-aantallen en tijd in productie vóór en na invoering. De huidige checkpointcorrectie behoudt alleen voortgang binnen een bronrun en vervangt deze gedeelde koerslaag niet.
