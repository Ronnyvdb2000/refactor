# Query- en bevroren inferentievergelijking: geslaagd binnen vastgelegde scope

[Proef 46508907608](https://github.com/Ronnyvdb2000/refactor/actions/runs/46508907608)
is op 30 november 2026 omstreeks 21:49 Belgische tijd geslaagd op commit
`8a2ac93400ab277889aeb290f96c4ad5db44f6d3`.

## Consistente bron en herstel

Alle 36 projecttabellen en 363.839 rijen zijn vanuit één alleen-lezen,
repeatable-read Supabase-snapshot geëxporteerd en via echte R2-opslag op een lege
PostgreSQL 17-runner hersteld. De dump is 52.118.720 bytes. Alle openbare
tabelinhouden en schemaobjecten zijn opnieuw gecontroleerd. De querywaarnemingen
aan de bronzijde zijn binnen dezelfde geëxporteerde snapshot verzameld.

Geverifieerd checkpoint:
`0a65b8d9df1dca2c536e4d05db9dbd658fd6451a6ac79c7cf8fcd6664f610638`.
Het checkpoint bevat de bronlocale en de hashes van de query- en
inferentiewaarnemingen. Het wijzigt geen productie-head of productiebackend.

## Gelijke waarnemingen

| Controle | Rijen | Vergelijking |
| --- | ---: | --- |
| Echte parameter-modelinvoer | 34.900 | Alle waarden, kolommen en datatypes |
| Echte XGBoost-invoer | 31.931 | Alle waarden, kolommen en datatypes |
| Gedeelde CatBoost/LightGBM-invoer | 31.931 | Alle waarden, kolommen en datatypes |
| Echte meta-modelinvoer | 36.471 | Alle waarden, kolommen en datatypes |
| Canonieke selecties | 54.640 | Inclusief expliciete SQL-rijvolgorde |

De modellezers zonder een top-level ORDER BY zijn als volledige rijmultisets
vergeleken; dubbele rijen blijven daarin meetellen. De canonieke selectievolgorde
is wel strikt vergeleken. Floatwaarden zijn zonder decimale afronding gehasht,
decimals blijven exact. Lege cohorten zijn niet als bewijs geaccepteerd.

| Bevroren berekening | Horizon | Scores | Aanvullend bewijs |
| --- | --- | ---: | --- |
| Parametermodel | 10d | 722 | 19 opgeslagen geselecteerde IC-gewichten |
| Parametermodel | 30d | 722 | 22 opgeslagen geselecteerde IC-gewichten |
| Parametermodel | 60d | 722 | 22 opgeslagen geselecteerde IC-gewichten |
| Bestaand XGBoost-bestand | 10d | 31.907 | Modelbestand op SHA-256 vastgelegd |
| Bestaand XGBoost-bestand | 30d | 31.907 | Modelbestand op SHA-256 vastgelegd |
| Bestaand XGBoost-bestand | 60d | 31.907 | Modelbestand op SHA-256 vastgelegd |

De drie daadwerkelijk gebruikte parameterarchieven hebben modus `prospective`
en cohortdatum 25 november 2026. Hun gewichten zijn niet opnieuw geschat.
Parameterscores en hun ticker-rangschikking zijn exact vergeleken. XGBoost is met
de bestaande bestanden uitgevoerd op alle unieke complete invoerrijen; iedere
score is per ticker/datum vergeleken. De 24 overige XGBoost-invoerrijen hebben
geen complete eindige features en zijn expliciet niet in deze inferentiecohort
opgenomen. Er is niet getraind of opnieuw gepubliceerd.

## Passende sorteervoorwaarden

De eerste echte proef stopte omdat de standaard PostgreSQL-container ICU-versie
153.128 gebruikte, terwijl Supabase 153.121 gebruikt. De uiteindelijke runner
gebruikt PostgreSQL 17 op Ubuntu 24.04 met libicu74 74.2; bron en runner hebben
nu beide provider ICU, locale `en-US`, encoding UTF8 en werkelijke/geregistreerde
collationversie 153.121.

De eveneens geregistreerde libc-localevelden zijn bij de bron `en_US.UTF-8` en
bij de runner `C.UTF-8`. Ze zijn bij een ICU-provider niet de ingestelde
ICU-locale. De relevante werking en de providerafhankelijkheid staan in de
[PostgreSQL 17-localehandleiding](https://www.postgresql.org/docs/17/locale.html).
Expliciet gekozen libc-collations en overige nog niet geteste applicatiequeries
vallen buiten deze begrensde proef.

De gedeelde runneractie configureert zo nodig de ondertekende
[officiële PostgreSQL-pakketbron](https://www.postgresql.org/download/linux/ubuntu/),
controleert de sleutelvingerafdruk en bewaart de serverbestanden in een aparte,
alleen voor PostgreSQL toegankelijke tijdelijke map. De localhost-server gebruikt
SCRAM-authenticatie en is na de proef bevestigd gestopt.

## Validatie en grenzen

- [Opslagtests op de laatste code](https://github.com/Ronnyvdb2000/refactor/actions/runs/46508915585):
  112 geslaagd met PostgreSQL 17.
- [Volledige repositorycontrole](https://github.com/Ronnyvdb2000/refactor/actions/runs/46508915517):
  groen; de volledige offline suite telt 1.521 geslaagde tests, 61 skips en
  19 geslaagde subtests. Bronbot-, research- en modelarchiefchecks zijn groen.
- De nieuwe precisie-/inferentiecontroles slagen lokaal en in de echte proef.
  De native projecttests slagen lokaal op PostgreSQL 16.2.
- De volledige proef duurde circa 7,5 minuten inclusief installatie; de
  bron/query/export/herstelvergelijking circa 6,5 minuten. Dit is geen bewijs
  dat alle dagelijkse workflows binnen één gezamenlijke planning passen.

Niet bewezen: parameterhorizons 5d/20d, numerieke meta-modeluitkomsten,
CatBoost/LightGBM-kandidaatuitkomsten, XGBoost-publicatie/picks en
notificatieclaims, of een volledige productiecyclus. De proef gebruikt de
gecontroleerde Python 3.11-runtime; daadwerkelijke productie-workflowomgevingen
moeten bij hun overgang eveneens worden gecontroleerd. Automatische retentie,
paper-engineovergang en echte workflowactivering blijven open.

Supabase is alleen gelezen; productie is niet omgeschakeld. Er zijn geen
bronrijen of R2-objecten verwijderd, geen beursaanvragen gedaan en geen
notificaties verstuurd. Het proefverzoek is na succes opnieuw gepauzeerd.

Vervolg: [de uitgebreide proef](project_r2_extended_model_report_20261130.md)
heeft inmiddels ook parameterhorizons 5d/20d en numerieke meta-inferentie bewezen.
