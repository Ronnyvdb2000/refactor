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
paused -> running -> paused (100 nieuwe analyses of Yahoo-limiet), of
running -> publishing -> completed. Fouten worden needs_review. Een afgebroken
runner blijft running/publishing: geen automatische herhaling van onzekere acties.

De regelworkflow vraagt elke 15 minuten maximaal één hervatting aan. Een batch
rust minimaal 15 minuten, Yahoo-limiet minimaal een uur. Eén seconde extra rust
per nieuwe analyse; bestaande botwachttijden blijven geldig. Het claimen van een
cyclus gebeurt atomair; dubbele starts weigeren. De regelworkflow reserveert een
venster van 30 minuten voor dispatch via detail/updated_at, ook bij een onzekere
API-bevestiging. Dit verandert next_allowed_at niet: de worker mag direct starten.
GitHub kan geplande runs vertragen; next_allowed_at is een ondergrens.

Een andere commit of gewijzigd universum/configuratie weigert hervatting. Controleer
oude cycli bij een deployment; de regelworkflow hervat alleen dezelfde SHA.
De wrapper houdt nieuwe cycli tegen zolang een eerdere cyclus van dezelfde bot
nog open staat. Bij needs_review: inspecteer items, selecties en berichten voordat
status handmatig op paused wordt gezet. Reset publishing nooit blind.
Wijzig nooit processed, payloads of completed om broncontroles te omzeilen.
Voor gewone pauzes kan next_allowed_at worden verlengd. Bewaar een reden in detail.

Deze wijziging herstelt geen oude mislukte GitHub-runs. De bestaande vrijgave van
sel_par blijft streng: een oude bronfout wordt niet automatisch genegeerd omdat
een latere cyclus voltooid is. Ook is een over meerdere dagen verzamelde cyclus
geen historische snapshot van één peildatum: observed_at blijft de werkelijke
waarnemingstijd. Een expliciet cyclusmanifest voor downstream vrijgave is nodig
voordat de modelketen zulke cycli automatisch als daginvoer mag accepteren.

De bestaande eindpublicatie kan gedeeltelijk slagen (bijvoorbeeld e-mail succesvol,
proces daarna afgebroken). Daarom nooit automatisch publishing/needs_review herhalen.
Het schema bevat nog geen algemene voorganger-graaf of bedieningsinterface. Het
regelt nu hervatting van deze twee bronnen; downstream gebruikt bestaande gates.
