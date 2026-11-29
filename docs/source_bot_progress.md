# Hervatbare bronbots

GARP full en beurssignalen full verzamelen eerst alle analyses. Elke waarneming,
ook een onbruikbare analyse, krijgt een duurzaam item met werkelijke observed_at.
Pas daarna roept de wrapper de bestaande selectie/publicatielogica aan, uitsluitend
met bewaarde analyses. Geen tussentijdse selecties of berichten per batch.

De tabellen staan voorlopig in Supabase; neem ze mee in de volledige R2-cutover.
Pas migrations/source_bot_progress.sql eenmalig toe voordat de workflows starten.
RLS staat aan, anon/authenticated krijgen geen toegang.

Per cyclus: bot, status, processed/total, next_allowed_at, updated_at, last_run_id,
origin_run_id, source_sha, bevroren universum en configuratiehash. Statusovergangen:
paused -> running -> paused (200 nieuwe analyses of Yahoo-limiet), of
running -> publishing -> completed. Fouten worden needs_review. Een afgebroken
runner blijft running/publishing: geen automatische herhaling van onzekere acties.

De regelworkflow reageert op afronding van beide full-workflows en heeft elke
vijf minuten een geplande terugvalcontrole (vanaf minuut 3). Elke uitvoering
vraagt beide beschikbare bots aan. Na een gezonde batch van 200 nieuwe analyses
is er twee minuten rust; een controle na batchafronding wacht maximaal drie
minuten op zo’n korte pauze. Bij een Yahoo-limiet geldt minimaal een uur rust
voor beide bots, ook voor een al aangevraagde worker. Eén seconde extra rust
per nieuwe analyse; bestaande botwachttijden blijven geldig. Het claimen van een
cyclus gebeurt atomair; dubbele starts weigeren. De regelworkflow reserveert een
venster van 30 minuten voor dispatch via detail/updated_at, ook bij een onzekere
API-bevestiging. Dit verandert next_allowed_at niet: de worker mag direct starten.
GitHub kan geplande runs vertragen; next_allowed_at is een ondergrens.

Een andere commit of gewijzigd universum/configuratie weigert hervatting. Controleer
oude cycli bij een deployment; de regelworkflow hervat alleen dezelfde SHA.
Elke batch meldt voortgang per 25 analyses in de joblog. De regelworkflow
schrijft een tabel met status, aantallen en toegestane hervattingstijd in de
GitHub job summary.

De wrapper houdt nieuwe cycli tegen zolang een eerdere cyclus van dezelfde bot
nog open staat. Bij needs_review: inspecteer items, selecties en berichten voordat
status handmatig op paused wordt gezet. Reset publishing nooit blind.
Wijzig nooit processed, payloads of completed om broncontroles te omzeilen.
Voor gewone pauzes kan next_allowed_at worden verlengd. Bewaar een reden in detail.

Deze wijziging herstelt geen oude mislukte GitHub-runs. De bestaande vrijgave van
sel_par blijft streng: een oude bronfout wordt niet automatisch genegeerd omdat
een latere cyclus voltooid is. Ook is een over meerdere dagen verzamelde cyclus
geen historische snapshot van één peildatum: observed_at blijft de werkelijke
waarnemingstijd. Het contract in docs/source_cycle_release.md bevriest nu het
cyclusmanifest vóór publicatie. Een volledige, bevestigde cyclus kan uitsluitend
vanaf zijn echte UTC-beslisdag als beschikbare bron worden meegenomen.

De bestaande eindpublicatie kan gedeeltelijk slagen (bijvoorbeeld e-mail succesvol,
proces daarna afgebroken). Daarom nooit automatisch publishing/needs_review herhalen.
Het schema bevat nog geen algemene voorganger-graaf of bedieningsinterface. Het
regelt nu hervatting van deze twee bronnen; downstream gebruikt bestaande gates.


## Doorlooptijd

De eerste gezonde batches van 100 nieuwe analyses duurden ongeveer drie minuten.
Bij circa 28.000 analyses voor beide bots blijft de verwerking vele uren duren,
ook zonder lange pauzes. Grotere batches verminderen opstartkosten; de extra
rust van één seconde per analyse blijft hetzelfde. 200 analyses per batch is
geen garantie tegen providerlimieten. De gedeelde uurpauze blijft leidend.
Geen hogere Yahoo-concurrentie: beide workers delen refactor-yahoo-full.
Meerdaagse waarnemingen worden niet teruggedateerd naar een eerdere dag.
Publicatie krijgt een echte beslisdatum en blijft afhankelijk van het cyclusmanifest. Deze wijziging versnelt verzameling en maakt planning
zichtbaar; ze herstelt geen historische dagmanifesten.


## Expliciet vervolg na automatisch gestarte batches

Na elke full-worker vraagt een always-stap de controller expliciet aan via
workflow_dispatch. Hiervoor hebben alleen deze twee full-jobs actions:write.
De stap leest geen database en publiceert geen resultaten. De controller bepaalt
nog steeds of een cyclus echt mag starten, en dispatch-reserveringen voorkomen
dubbele starts als ook een geplande of workflow_run-controle plaatsvindt.
GitHub beperkt vervolg-events van runs gestart met GITHUB_TOKEN; daarom vertrouwen
we voor de keten niet uitsluitend op workflow_run. De vijfminutenplanning is vangnet.
Zie https://docs.github.com/en/actions/concepts/security/github_token .
