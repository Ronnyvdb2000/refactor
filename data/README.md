# Tickerbestanden

Alle `tickers_*.txt`-bestanden staan in deze map, met hun bestaande namen.

| Naam | Gebruik |
| --- | --- |
| `tickers_00.txt` t/m `tickers_09.txt` | Overige/thematische universums; afnemers bepalen hun selectie |
| `tickers_041a.txt` e.v. | Bronlijsten voor filtering en scanners |
| `tickers_041m.txt` e.v. | Filter-masterlijsten met historie en parameters |
| `tickers_041x.txt` e.v. | Actieve selectielijsten |
| `tickers_041d.txt` e.v. | Delisted-cache met bestaande herprobeerregels |

Start bots en scripts vanuit de repository-root. `common.io.bouw_bestandslijst` geeft `data/tickers_…` terug. De gedeelde lader accepteert ook expliciete bestandsnamen en absolute paden; hij zoekt niet stilzwijgend naar oude bestanden in de root. `label_voor` bepaalt de beurs op basis van de bestandsnaam, zodat het mapvoorvoegsel geen invloed heeft.

Weekly leest eveneens uit `data/`, maar behoudt de kale bestandsnamen als interne lijstidentiteit voor beurscodes, aliassen en dekkingscontroles. De MRA-filter leest en schrijft alle a/m/x/d-varianten in deze map. Zijn workflow neemt broncorrecties en gegenereerde lijsten gezamenlijk mee bij publicatie. De verplaatsing verandert geen tickerselecties, suffixregels of filtercriteria.

De Defensielijst (`tickers_08.txt`), gelezen door Mail en Ultmail, gebruikt voor
de volgende bedrijven voortaan hun Nasdaq-notering:

| Voormalig lijstsymbool | Nieuw lijstsymbool |
| --- | --- |
| `ESLT.TA` | `ESLT` |
| `CAMT.TA` | `CAMT` |

Dit wijzigt alleen de invoer voor toekomstige scans. Opgeslagen selecties en
koershistorie van de oude symbolen worden niet hernoemd, samengevoegd of naar een
andere valuta omgerekend. Een oude `.TA`-koers mag niet als een Nasdaq-koers
worden hergebruikt; nieuwe scans halen de historie van het nieuwe symbool op.
