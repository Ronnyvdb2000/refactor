# Volledige onderzoeksbacktests in R2

De tabellen research_backtests, research_backtest_cache en research_backtest_notices
worden als gecontroleerde, gecomprimeerde chunks in de private R2-bucket bewaard.
Supabase blijft bron van andere gegevens, zoals trainingsinvoer en live scores.
De drie backtesttabellen worden pas verwijderd na export, herstel en workflowproef.

Elke onderzoeksworkflow krijgt een tijdelijke PostgreSQL 17-service op de GitHub-
runner. common/research_r2.py routeert uitsluitend onderzoeksqueries en bijbehorende
advisory locks naar deze lokale database. Overige queries gebruiken een alleen-
lezen Supabase-verbinding. Een ontbrekende R2-export of lokale service veroorzaakt
een fout, zonder terugval naar Supabase-opslag. Alle onderzoeksworkflows delen de
concurrencygroep research-r2-store.

R2 is de blijvende opslag. Iedere succesvolle commit publiceert wijzigingen als
immutable journal-chunks en vervangt het head-manifest met een ETag-controle.
Pas daarna keert commit terug. Daarmee is ook een Telegramclaim bewaard vóór de
verzending. Rollback publiceert niets. Een mislukte publicatie stopt de verbinding.
De numerieke modellen, kostenregels en portefeuilleberekeningen blijven gelijk.
Aan het einde van een workflow maakt compact een nieuw basischeckpoint. Bij
annulering blijven gepubliceerde wijzigingen herstelbaar uit het journal.

Het head-object staat onder backtests/v1/research-head.json. Alle dataobjecten
krijgen inhoudshashes. Houd de bucket privé en stel geen automatische verwijdering
in. Oude checkpoints worden niet automatisch gewist; controleer het totale R2-
verbruik. De inbegrepen hoeveelheden zijn geen harde kostenstop.

## Migratie

maintenance.migrate_research_tables export leest Supabase alleen-lezen met
repeatable-read en geïndexeerde cursors, zonder grote server-side sorteringen.
De oorspronkelijke PostgreSQL-JSON-tekst blijft behouden, inclusief precieze
getallen en tijdstempels. Elk chunk wordt teruggelezen en gecontroleerd. Daarna
worden alle rijen in runner-PostgreSQL hersteld en per tabel op aantal en SHA-256
vergeleken. Bestaande R2-blobverwijzingen worden eveneens gelezen en gecontroleerd.

De workflowherstelproef berekent een bevroren USD-backtest met dezelfde code eerst
uit Supabase en daarna uit R2. Beide volledige rapporten moeten identiek zijn.
Dit gebruikt opgeslagen beslissingen en koersen; geen nieuwe prijsfetch, training
of Telegramverzending. De oorspronkelijke result-velden blijven ongewijzigd.

config/research_table_storage.json schakelt lezers naar R2. Pas wanneer alle lezers
en workflows op main staan, mag de expliciete fase drop draaien. Die herstelt R2
opnieuw, neemt locks op uitsluitend de drie brontabellen en vergelijkt alle
bronrijen onder die locks opnieuw op aantal en inhoudshash. Alleen bij een exacte
overeenkomst verdwijnen deze drie tabellen samen, zonder CASCADE. Onverwachte
afhankelijkheden, gewijzigde brongegevens of een veranderd R2-head stoppen dit.

## Gebruik en herstel

Bestaande backtestworkflows blijven de toegang. Voor lokaal gebruik zijn daarnaast
een afgeschermde PostgreSQL 17 op localhost, database backtest_research, de variabele
LOCAL_BACKTEST_DB_URL en bestaande R2-secrets nodig. De helper weigert externe hosts
als tijdelijke werkdatabase. De service op GitHub verdwijnt na de job; R2 behoudt de
data. Er komt geen extra blijvende database of betaald Supabase-plan bij.

Voor een onafhankelijke herstelcontrole: fase verify in de volledige migratie-
workflow. Terugkeer naar Supabase vergt een aparte gecontroleerde restore van de
drie tabellen. Alleen een configuratiebestand terugzetten herstelt geen tabellen.
Behoud ook de bestaande R2-blobs waarnaar oudere snapshots verwijzen.

Oude workflows voor losse blobmigratie en duplicatenarchieven worden uitgeschakeld.
De resterende Supabase-grootte wordt na verwijdering opnieuw gemeten; een database
onder 500 MB is niet gegarandeerd. De migratieexport schrijft niets naar Supabase;
alleen de laatste, gecontroleerde DROP verwijdert de drie opgegeven tabellen.

De herstelhash vergelijkt JSON-inhoud met volledige decimale precisie. Alleen
representatieverschillen (witruimte, sleutelvolgorde en equivalente numerieke
schrijfwijzen) worden geneutraliseerd. De originele PostgreSQL-JSON-tekst blijft
ongewijzigd in de exportchunks. Een voltooide export met een eerdere bytevergelijking
kan uit R2 opnieuw worden gecontroleerd zonder Supabase opnieuw te belasten; de
oorspronkelijke transferhashes worden daarbij eerst gecontroleerd.
