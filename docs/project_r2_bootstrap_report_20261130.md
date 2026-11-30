# Algemene R2-runner en voortgangsherstel: geslaagde proef

[Workflow 46362854398](https://github.com/Ronnyvdb2000/refactor/actions/runs/46362854398)
is op 30 november 2026 geslaagd. De gewone module-ingang heeft op een
geïsoleerde kopie voortgang geschreven in de bestaande source_bot-tabellen.
Daarna is de lokale database weggegooid. Een volledig nieuwe bootstrap heeft
dezelfde probe-cyclus, één item en precies twee trigger-events teruggevonden.

Dit gebruikt echte R2-opslag onder `project/v1/probes/46362854398`, de eerder
geverifieerde kopie van 36 tabellen en de beperkte applicatierol. Er was geen
Supabase-verbinding aan de werkermodule meegegeven en er zijn geen notificaties
of beursaanvragen uitgevoerd. De live botcycli zijn niet naar R2 omgezet.

De algemene ingang herstelt een gecontroleerd checkpoint, verwerkt de
transactieketen, verkrijgt/fence’t schrijfrecht en bindt de gedeelde factory.
Na afloop worden open verbindingen gesloten en achtergebleven niet-gepubliceerde
writes of foutmarkeringen geweigerd. De productieconfiguratie blijft Supabase.

Aanvullende [opslagtests 46363209725](https://github.com/Ronnyvdb2000/refactor/actions/runs/46363209725):
82 tests geslaagd met PostgreSQL 17. Ook de 156 bron/selectietests en 53
modelarchieftests slagen. De nieuwe opslagtests omvatten volledige bootstrap en
herstart, gedeelde grote rijwaarden en behoud van een standaard dictionarycursor.
De bestaande Cloudflare Workers-buildcheck blijft rood.

Nog nodig vóór productie: retentie/compaction, model-/query-equivalentie,
gecontroleerde overgang van de bevroren paper-engines en activering van de
werkelijke dagelijkse workflows met een actueel gecontroleerd startcheckpoint.
