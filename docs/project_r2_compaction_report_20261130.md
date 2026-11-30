# R2-compaction en herstel vanaf een nieuwe head: geverifieerd

[Proef 46495303091](https://github.com/Ronnyvdb2000/refactor/actions/runs/46495303091)
is op 30 november 2026 omstreeks 20:33 Belgische tijd geslaagd op commit
`bddfee362bc4f2731ff3c0dc0f6f3ff5aa05a1eb`.

## Wat is uitgevoerd

De algemene runner herstelde de bestaande gecontroleerde kopie van 36 tabellen.
Een geïsoleerde werkermodule schreef één probe-cyclus, één item en precies twee
trigger-events in de gekopieerde source_bot-tabellen. De runner bevestigde deze
transacties in echte R2-opslag en maakte daarna onder de writer-lease een nieuw
checkpoint. De nieuwe dump werd in een afzonderlijke lege PostgreSQL 17-database
hersteld; alle openbare rijen, schemaobjecten en exacte sequentiestanden kwamen
overeen vóór publicatie van de nieuwe head.

De lokale werkdatabase is vervolgens volledig weggegooid. Een nieuwe runner
gebruikte dezelfde oude bootstrapconfiguratie, volgde de nieuwe R2-head en
herstelde de volledige kopie opnieuw. Probe-voortgang en het aantal trigger-events
bleven exact behouden. Ook de sequentiestanden uit het nieuwe manifest zijn bij
deze bootstrap opnieuw gecontroleerd.

Nieuw geverifieerd checkpoint:
`0443a7818eaef0ceb3545a3514370fcbd12c9ebeea76ddb3737050e64d2a5920`.
De nieuwe head had sequence 0 en geen transactiereferentie. Er zijn twee
herstelpunten behouden en nul objecten verwijderd. Head, lease en transacties
bleven geïsoleerd onder `project/v1/probes/46495303091`; gedeelde geverifieerde
dumps en manifests blijven inhoudsgeadresseerd onder `project/v1/`.

Supabase en de productie-head zijn niet omgezet of gewijzigd. De werkermodule
ontving geen Supabase-verbinding en verstuurde geen notificaties of beursaanvragen.
Het proefverzoek is na succes opnieuw gepauzeerd.

## Opslag en controles

De laatste volledige projectinventaris telde 29 objecten en 248.372.455 bytes,
inclusief deze en eerdere proefbewijzen. De voorlopige instelbare verwerkingsgrens
is 4.294.967.296 bytes (4 GiB). Backtestobjecten buiten `project/v1/` vallen buiten
dit projectrapport. De artifacts bevatten de voortgangs-, compaction- en
opslagrapporten; geen private database-dump.

- [Opslagtests op PostgreSQL 17](https://github.com/Ronnyvdb2000/refactor/actions/runs/46495290340):
  106 geslaagd, inclusief corrupte sequentiestanden, mislukte headpublicatie,
  voortgezet schrijven na compaction, onvolledige inventarispagina's en gewijzigde
  verwijzingsregisters.
- [Volledige repositorycontrole](https://github.com/Ronnyvdb2000/refactor/actions/runs/46495290257):
  1.513 geslaagd, 58 overgeslagen en 19 subtests geslaagd in de volledige offline
  suite. Workflowaudit en modelspecifieke controles eveneens groen.
- De bronbot-, research- en modelarchiefchecks zijn groen. Dezelfde checks op de
  proefcommit `bddfee3` zijn eveneens geslaagd.
- Lokaal zijn de native opslagcontroles op PostgreSQL 16.2 en 25 aanvullende
  workflow-/repositorytests geslaagd. De PostgreSQL 17-bewijzen komen van GitHub.

De volledige geïsoleerde proef duurde ongeveer 6,5 minuten, inclusief twee
volledige restores en een tussentijdse compaction. Dit bewijst nog niet dat alle
dagelijkse workflows binnen hun gezamenlijke tijdvenster passen.

## Open vóór productie

Er is nog geen automatische verwijderingspolicy. Het verwijzingsregister blijft
onvolledig totdat historische model-/paperpins, dagelijkse bewaartermijnen en een
gecontroleerde opruimroute zijn geïntegreerd. Het alleen-lezen opslagrapport
geeft daarom nul opruimkandidaten zolang dit register niet volledig is.

De opslaggrens stopt nieuwe verwerking bij overschrijding en signaleert groei na
een run; een lopende run kan de grens overschrijden. Het is geen harde
Cloudflare-kostenstop. Verder ontbreken nog model-/query-equivalentie inclusief
collation, de gecontroleerde paper-engineovergang, echte workflowactivering en
een geverifieerde volledige dagelijkse productiecyclus. De productiebackend blijft
Supabase en PR #36 blijft een concept.
