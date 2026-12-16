# PostgreSQL op tijdelijke R2-runners

PostgreSQL blijft de SQL-motor. R2 vervangt de blijvende opslag, niet de SQL-engine.
Er wordt in dit ontwerp geen nieuwe permanent draaiende PostgreSQL-server naast
Supabase ingevoerd. Sinds de [productie-omschakeling op 3 december 2026](project_r2_production_cutover_20261203.md)
gebruikt productie R2 (`backend=r2`, `production_activation=approved` in
[`config/project_runtime.json`](../config/project_runtime.json)). PostgreSQL 17
draait tijdelijk op de runner; checkpoints en transactierecords blijven in R2.
De oude Supabase-bron is behouden en niet gewist of uitgeschakeld. Activering
van R2 betekent nog geen acceptatie van de volledige dagelijkse keten; zie
[de actuele evaluatie](EVALUATION.md).

## Levensduur van een job

Een GitHub-runner start een geïsoleerde PostgreSQL 17-database op localhost.
De database gebruikt een locale/ICU-versie die overeenkomt met de bron; bij een
afwijking wordt herstel geweigerd. De runner verkrijgt de globale onderhoudslease
en zijn namespace-schrijverslease, leest de actuele R2-head, controleert de
checkpoint en herstelt de database. Vervolgens worden bevestigde transacties
sinds die checkpoint opnieuw toegepast.

Bots en modellen krijgen via `common.project_db.connect` een gewone psycopg2-
verbinding met een beperkte lokale applicatierol. Zij behouden PostgreSQL-SQL,
transacties, joins, numerieke typen, sleutels en triggers. DDL en alternatieve
schrijfroutes zijn beperkt; oude taken moeten daarom afzonderlijk op deze route
worden getest. De lokale database is een werkexemplaar, geen blijvende bron.

Bij een commit verzamelen capture-triggers de gewijzigde rijen en bijbehorende
sequentiestanden. De runner schrijft een onveranderlijk transactierecord naar R2,
controleert teruggelezen inhoud en publiceert de nieuwe head met een conditionele
update. De applicatie krijgt pas succes nadat duurzame publicatie bevestigd is.
Een storing maakt de runner ongeldig; onbevestigde lokale wijzigingen mogen
niet als succesvol worden gemeld of stilzwijgend opnieuw worden gepubliceerd.

Periodieke compactie maakt een nieuwe PostgreSQL-dump. Een tweede, lege lokale
database herstelt die dump en controleert schema, alle tabelvingerafdrukken en
sequenties. Pas na succesvolle verificatie verschuift de checkpoint-root.
De volgende runner volgt die actuele head, ook wanneer zijn bootstrapconfig
nog naar een oudere checkpoint verwijst.

Na de job wordt PostgreSQL gestopt en kan de runner verdwijnen. De checkpoint,
transactierecords en hun verwijzingen blijven in R2; de volgende job herstelt ze.

## Meerdere taken en processen

Er is één gecoördineerde schrijver binnen het project. Taken kunnen daarom niet
onafhankelijk een eigen databasekopie wijzigen en daarna elkaars wijzigingen
overschrijven. De leases, heartbeat en conditionele head-publicatie bewaken dit.
Meerdere fasen binnen één voorbereide runtime vermijden telkens opnieuw herstel.
Een lange schrijvende job kan andere schrijvers ophouden; de volledige dagelijkse
keten moet daarom ook op doorlooptijd worden getest.

Een nieuw Python-proces erft geen voorbereide Python-runtimecontext. De
model-launchers `maintenance.score_once` en `maintenance.run_ready` voeren hun
modelmodule op R2 daarom in hetzelfde proces uit. Op Supabase houden zij het
bestaande subprocessgedrag. De manifest-, invoervrijgave- en eenmaal-per-dag-
controles worden hiermee niet overgeslagen.

## Herstel en opruimen

De onderhoudslease sluit gewone schrijvers uit tijdens gecontroleerde opruiming.
Een blijvende purge-barrière blokkeert nieuwe schrijvers als een DELETE-respons
onzeker is. Deze barrière wordt niet automatisch weggehaald. Alleen volledig
gecontroleerde verwijzingen en een beoordeeld opruimplan mogen verwijdering
rechtvaardigen. Een purge-barrière blokkeert de betrokken schrijfroutes zolang
het opruimincident niet gecontroleerd is opgelost; dit is geen algemene uitspraak
over de huidige productieplanning.

## Historisch proefbewijs vóór productieactivering

De echte verwijder-/herstelproef en de toenmalige 139 PostgreSQL 17-opslagtests zijn beschreven
in [het bewijsrapport](project_r2_cleanup_report_20261201.md). Zij bewijzen geen
volledige productiedag. Dit bewijs dateert van vóór de productieactivering;
een proef met lokaal onderschepte notificaties bewijst geen Telegram-bezorging.
Voor latere model- en paper-uitvoeringen en resterende acceptatiecriteria geldt
[de actuele evaluatie](EVALUATION.md).


De aanvullende paper-proef en de herstelde lange transactiereeks zijn beschreven
in [het bewijsrapport](project_r2_paper_probe_report_20261201.md). Bij herstel
worden iedere oorspronkelijke transactie en haar gecontroleerde herstelgrens
apart bevestigd, zodat tijdelijke FK-vergrendelingen niet onbeperkt opstapelen.
De applicatie krijgt pas toegang na een volledig geslaagde keten. Bij een fout
moet de wegwerpdatabase nog steeds worden weggegooid. Dat rapport registreerde
150 geslaagde PostgreSQL 17-opslagtests; dit historische testaantal is geen
bewijs van een volledig geaccepteerde productiecyclus.
