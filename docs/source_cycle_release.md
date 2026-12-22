# Broncycli, beslisdatum en modelvrijgave

Een volledige scan kan meerdere dagen waarnemingen verzamelen. De datum van een
koersbar is niet het moment waarop de uiteindelijke selectie kon worden gemaakt.

Daarom wordt na volledige verzameling, vóór de eerste publicatie, een onveranderlijk
bronmanifest opgeslagen. Het bevat cyclus, origineel run-ID, publicatierun en SHA,
configuratie- en universumhash, aantallen, eerste/laatste waarneming, beslismoment
(available_at), UTC-beslisdatum en een hash van alle bewaarde waarnemingen.
Ook onbruikbare waarnemingen tellen mee als afgehandelde items; usable toont hoeveel
resultaten werkelijk bruikbaar waren. Dit is geen kwaliteitsgarantie voor de marktdata.

De twee full-bots schrijven de selectiedatum als de bevroren UTC-beslisdatum.
De originele signaal-/koersdatum blijft in de parameters staan, samen met
source_cycle_id, source_manifest_hash, source_observed_at en source_available_at.
Dit geldt ook voor beurssignalen: een vrijdagse koersbar mag een maandag genomen
selectiebeslissing niet terugdateren naar vrijdag. Eerdere selecties worden niet
herschreven. Bestaande selecties van dezelfde strategie op dezelfde beslisdag
blokkeren nieuwe publicatie voor beoordeling; een logging-ack is geen bewijs dat
oude en nieuwe selecties identiek zijn.

source_bot_items, source_bot_manifests en source_bot_attempts zijn append-only.
Na de running-fase mogen ook geen nieuwe items aan een cyclus worden toegevoegd.
De tabellen hebben RLS en zijn niet toegankelijk voor anon/authenticated.
Elke nieuwe echte batchpoging wordt aan de cyclus gekoppeld. Voor bestaande cycli
registreert de migratie uitsluitend de bekende originele en laatste run-ID's.
Oudere losse mislukte runs worden nooit op basis van aannames gekoppeld.

De vrijgavecontrole behandelt alle geregistreerde pogingen als onderdelen van één
cyclus. Paused/running/publishing blijft actief; needs_review of een ontbrekend of
ongeldig manifest blijft een fout. Pas completed plus een geldig bevroren manifest
kan de geregistreerde pogingen als één complete bron vertegenwoordigen. De originele
GitHub-conclusie blijft bewaard in het controlerapport. Losse mislukte runs blijven
mislukt. Ook lange actieve scans buiten het GitHub-terugkijkvenster blijven zichtbaar.

Een snapshot dat op 30 november beschikbaar kwam kan niet de bronvrijgave van
28 of 29 november herstellen. Het kan vanaf zijn echte beslisdag als beschikbare
invoer worden meegenomen. De normale checks op afgesloten UTC-dagen, andere bots,
featureverrijking, tickerdekking en een vrijgegeven sel_par-manifest blijven vereist.
De concrete bronmanifesten worden aan het featuremanifest en sel_par_runs gebonden,
zodat een model niet met andere bronbewijzen dezelfde vrijgave kan gebruiken.

Dit is een voorbereidend contract voor de modelketen en de verdere R2-migratie.
De dagelijkse lees-/schrijfroutes blijven voorlopig PostgreSQL/Supabase gebruiken.
Deze wijziging claimt geen voltooiing van de volledige R2-cutover en publiceert geen
historische invoer op basis van nieuw opgehaalde Yahoo-data.

## Dagelijkse BeursSignalen op R2

De dagelijkse prepared adapter past vanaf de correctie van 22 december eveneens
het onderscheid tussen UTC-beslisdatum en koersdatum toe. `source_signal_date`
bewaart de eerdere koersdag; `source_observed_at` legt de uitgevoerde analyse
vast en `source_available_at` het einde van de totale verzameling. De
publicatiecontrole beschermt de volledige dagelijkse beslissing. Oude rijen
worden niet naar een andere datum verplaatst. De volledige broncontrole voor
featurevrijgave blijft vereist.
