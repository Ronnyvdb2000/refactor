# R2-opruim- en herstelproef

Gecontroleerd op 1 december 2026. De run eindigde om 00:09 Belgische tijd.

- Code: `cf678a875dbbf2ccdf1fa9f2994af9444ef57641`.
- [Echte R2-proef](https://github.com/Ronnyvdb2000/refactor/actions/runs/46532784465): geslaagd.
- [139 PostgreSQL 17-opslagtests](https://github.com/Ronnyvdb2000/refactor/actions/runs/46532794419): geslaagd.
- Artefact: `project-r2-bootstrap-probe-46532784465`, ID `15433092290`.

De geïsoleerde runner herstelde de bestaande checkpoint, registreerde gekopieerde
botvoortgang en verifieerde een nieuwe compactiecheckpoint. Daarna verwijderde
de collector exact één nieuw wees-testobject onder de globale onderhoudslease
en purge-barrière. Een tweede testobject en de probe-head bleven behouden.
De wegwerpdatabase werd gewist en opnieuw hersteld via de nieuwe head, met de
oude bootstrapconfiguratie. Botvoortgang, aantallen en triggergebeurtenissen
bleven correct. Alle stappen eindigden succesvol.

De verwijderproef had scope `project/v1/probes/46532784465` en plandigest
`230598d08348645a3316c0b6bda96c0a50ec75c7ecd3a326ea06df22866bfbd4`.
De compactiecheckpoint is
`9d7cfeebb22f05a2923629a1beba20fae085140fe819d7e490b7ee47701f296d`
(manifest 314.552 ruwe bytes). Compactie verwijderde zelf geen objecten.
Na herstel telde de projectopslag 46 objecten en 404.198.045 bytes, onder de
verwerkingsgrens van 4 GiB. Dit is geen harde kostenlimiet.

De productie-head en Supabase zijn niet gewijzigd. Er zijn geen berichten
verstuurd. Het proefverzoek is opnieuw gepauzeerd. Dit bewijst de verwijderroute
voor een geïsoleerd nieuw testobject en aansluitend herstel; het bewijst geen
volledige productie-retentiecyclus of dagelijkse financiële keten.

## Werk dat openblijft

Productie-opruiming blijft geblokkeerd door de onvolledige referentieregistratie.
Beleidsmatige uitfasering van oude herstelpunten, volledige referentiepinnen en
gebruik van de nieuwe vergrendeling door alle actieve R2-clients blijven nodig.
De [workflowinventaris](project_r2_workflow_inventory.md) toont 84 jobs met
Supabase- of onvoorbereide databaseroutes (inclusief onderzoek en onderhoud).
Er is één voorbereide R2-paperroute; de echte cyclus en de andere productiegroepen
moeten nog worden omgezet en uitgevoerd. Supabase kan daarom nog niet uit.

De volledige offline CI-suite op dezelfde code slaagde met 1.549 tests,
64 overgeslagen tests en 19 geslaagde subtests. Alle zes bijbehorende
GitHub-runs zijn geslaagd.
