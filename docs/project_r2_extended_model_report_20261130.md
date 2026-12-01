# Alle parameterhorizons en bevroren meta-inferentie: geverifieerd

[Proef 46513965108](https://github.com/Ronnyvdb2000/refactor/actions/runs/46513965108)
is op 30 november 2026 omstreeks 22:18 Belgische tijd geslaagd op commit
`8b37e5f1a2bddcd542d79ed8622170fd6585fb73`.

De proef breidt het eerdere query-/inferentiebewijs uit. Vanuit één alleen-lezen
Supabase-snapshot zijn alle 36 tabellen en 363.839 rijen via een R2-dump van
52.118.720 bytes op een lege PostgreSQL 17/ICU-runner hersteld. Tabelinhoud,
schema, bestaande querywaarnemingen en bevroren inferentie kwamen exact overeen.
De bron is niet gewijzigd en de productie-head is niet omgeschakeld.

Geverifieerd checkpoint:
`013bc6ba82cc325da5ff43a1282c3584626cdaa3f8096486f26e517136fbeac2`.

## Aanvullende numerieke controles

| Parameterhorizon | Opgeslagen geselecteerde IC-gewichten | Exact gelijke scores/rangschikking |
| --- | ---: | ---: |
| 5d | 19 | 722 |
| 10d | 19 | 722 |
| 20d | 20 | 722 |
| 30d | 22 | 722 |
| 60d | 22 | 722 |

Alle gebruikte parameterarchieven zijn prospectief en hebben cohortdatum
25 november 2026. Er zijn geen gewichten opnieuw geschat. De bestaande
XGBoost-bestanden voor 10/30/60d leveren eveneens dezelfde 31.907 scores per
horizon op als aan de bronzijde.

Het opgeslagen meta-model `ridge_a1.0_h20_20261123T020248Z_448bcf` is met zijn
oorspronkelijke coëfficiënten en scaler uitgevoerd op cohortdatum 25 november.
De normale invoercontrole accepteert 1.148 van 1.432 strategie-snapshots
(80,17%); de minimumdekking blijft 80%. Alle 1.148 meta-scores en de gebruikte
gerangschikte invoer zijn exact gelijk. De normalisatie en voorspelling worden
nu door de werkelijke scorer en de controleproef gedeeld, met behoud van dezelfde
berekening en validatie van features, coëfficiënten en scaler.

SHA-256 van het geobserveerde opgeslagen meta-modelrecord:
`c129f7410768b44be7415b94aa0f76b64a157c4e8ad36db522e025b21d364735`.

Er is niets getraind, gepubliceerd, gemeld of bij beursproviders opgehaald. De
historische cohortdatum is uitsluitend voor de bevroren controle gebruikt, niet
voor een nieuwe productie- of featurevrijgave. Het proefverzoek is na succes
opnieuw gepauzeerd.

## Paper-route en validatie

De voorbereide paper-workflow en de verwijderde rechtstreekse verbindingsomweg
staan beschreven in [het paper-routerapport](project_r2_paper_route_20261130.md).
De twee oorspronkelijke paper-engines zijn byte-identiek aan main gebleven.
Hun economische protocollen en bestaande snapshots zijn niet herschreven.

- [Opslag-/runtimechecks](https://github.com/Ronnyvdb2000/refactor/actions/runs/46514944530):
  114 tests geslaagd op PostgreSQL 17, inclusief duurzaam schrijven en opnieuw
  herstellen via de paper-dispatcher.
- [Volledige repositorycontrole](https://github.com/Ronnyvdb2000/refactor/actions/runs/46514944322):
  1.526 tests geslaagd, 62 skips en 19 geslaagde subtests. Ook bronbot-, research-
  en modelarchiefchecks zijn groen op de laatste codeversie.
- 52 relevante lokale paper-, configuratie- en workflowtests zijn geslaagd;
  de ene native test wordt lokaal overgeslagen en is afzonderlijk op GitHub
  met echte PostgreSQL uitgevoerd.

## Nog open vóór volledige omschakeling

Automatische retentie/opruiming, numerieke CatBoost-/LightGBM-kandidaatuitkomsten,
de daadwerkelijke R2-papercyclus met de gecontroleerde proefversieovergang,
overige productieworkflows en een volledige dagelijkse keten blijven open.
Ook daadwerkelijke publicatie-/notificatieclaims en productie-runtimeomgevingen
vereisen hun overgangscontrole. De paper-route is voorbereid, niet geactiveerd;
de configuratie gebruikt Supabase met expliciet geblokkeerde R2-productieactivering.
