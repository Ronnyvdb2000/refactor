# Backtestgegevens in Cloudflare R2

Doel: grote bevroren invoersnapshots en koerscache buiten de Supabase-database
bewaren. Resultaten, portefeuilleplannen, kostenregels, status, broncommit en
runrelaties blijven in PostgreSQL. Dit is externe primaire opslag, geen zelfstandige
back-up van de volledige database. R2 toevoegen zonder databasewaarden te vervangen
verkleint Supabase niet.

## Account en bucket

1. Registreer op https://dash.cloudflare.com/sign-up en bevestig je e-mailadres.
2. Kies Storage & databases → R2 → Overview en activeer R2. Cloudflare heeft een
   checkout/betaalregistratie; gratis verbruik is geen gegarandeerde kostenlimiet.
3. Maak een **private Standard** bucket, bijvoorbeeld `refactor-backtests`. Geen
   publieke toegang of automatische objectverwijdering/lifecycle instellen.
4. Maak R2 S3-credentials met Object Read & Write voor uitsluitend deze bucket.
   Bewaar de Secret Access Key bij aanmaak; deel hem niet via chat of git.
5. Voeg onder GitHub → Ronnyvdb2000/refactor → Settings → Secrets and variables →
   Actions de repository secrets toe:

| Secret | Waarde |
| --- | --- |
| R2_ENDPOINT_URL | `https://<ACCOUNT_ID>.r2.cloudflarestorage.com` (zonder afsluitende slash) |
| R2_BUCKET | `refactor-backtests` |
| R2_ACCESS_KEY_ID | Access Key ID van het bucket-token |
| R2_SECRET_ACCESS_KEY | Secret Access Key van het bucket-token |

`SUPABASE_DB_URL` blijft het bestaande database-secret. De account-ID is geen
Supabase-project-ID. De applicatie gebruikt regio `auto` en S3 met ondertekende
verzoeken. Er is geen publieke bucket-URL nodig.

## Eerst testen, daarna verplaatsen

De standaard blijft `BACKTEST_STORAGE_BACKEND=database`. R2-referenties worden
altijd begrepen, ook wanneer nieuwe writes nog naar de database gaan. Alle
backtest-/diagnostiek-/factorevaluatieworkflows hebben daarom dezelfde R2-secrets.

1. Start Actions → **Backtest - R2 opslagmigratie**, mode `inventory`, zonder run key.
   Dit leest alleen PostgreSQL en vereist nog geen R2-account. Kies een kleine
   afgeronde run als proef; migreer eerst geen actieve run.
2. Start `copy` met de exacte run key en limit `10`. Dit uploadt het invoersnapshot
   plus maximaal tien cacheobjecten, leest ze terug en vergelijkt SHA-256 en inhoud.
   PostgreSQL blijft volledig intact. Een herhaling is veilig; dezelfde inhoud
   gebruikt dezelfde objectnaam. `copy` kiest steeds de eerste nog inline batch.
3. Test vervolgens `apply` met dezelfde run en limiet. Elke databasewaarde wordt
   pas vervangen nadat het object correct teruggelezen is. Elke wijziging gebruikt
   een vergelijking met de oorspronkelijke rijhash; gelijktijdig gewijzigde rijen
   worden niet overschreven. Er worden geen runs of cache-rijen verwijderd.
4. Herhaal `apply` voor die run. Elke batch kiest de volgende nog inline cache-rijen;
   het reeds verplaatste snapshot blijft staan. Controleer vervolgens een bestaande
   diagnostiek/factorevaluatie, zonder nieuwe prijsfetch of modeltraining. Codehash-
   controles van historische backtests worden niet omzeild.
5. Pas na geslaagde proef: maak de repository **variable**
   `BACKTEST_STORAGE_BACKEND` met waarde `r2`, zodat nieuwe backtests eveneens hun
   grote blobs extern bewaren. De gewone modeltraining en live-scoring blijven
   hun bestaande data gebruiken. Werk de overige afgeronde runs in batches af.

Fouten in ontbrekende credentials, bereikbaarheid, grootte of inhoud stoppen het
lezen/migreren. Een verloren koersobject wordt niet met actuele koersen vervangen.
Foutmeldingen uit koersophaling blijven inline voor bestaande retryregels.
Snapshot-plannen blijven inline voor SQL-rapporten en bestaande runselectie.

## Ruimte en gratis gebruik

R2 Standard bevat volgens Cloudflare maandelijks 10 GB-month opslag, 1 miljoen
Class A-verzoeken en 10 miljoen Class B-verzoeken. Controleer de actuele prijzen:
https://developers.cloudflare.com/r2/pricing/ . Het verbruik geldt voor het gehele
account. Infrequent Access valt niet onder deze gratis ruimte. Er is hier geen
accountbrede kostenstop geïmplementeerd. Controleer R2 Usage en stel waar beschikbaar
billingmeldingen in; blijf ruim onder de inbegrepen hoeveelheden.

Objecten worden gecomprimeerd en krijgen hun inhoudshash als naam. Gelijke invoer
van verschillende runs gebruikt dezelfde naam. De code maakt geen volledige
archiefkopieën of periodieke databaseback-ups. Oude R2-objecten mogen niet worden
verwijderd zolang een bewaarde databaseverwijzing ze nodig heeft.

Na `apply` zijn PostgreSQL-waarden kleiner, maar vrijgekomen pagina's kunnen binnen
de bestaande tabelbestanden blijven staan. Meet zowel `pg_database_size` als
`pg_total_relation_size`; een standaard VACUUM kan ruimte herbruikbaar maken zonder
het bestand te verkleinen. Start **geen VACUUM FULL** op een bijna volle database:
dat vraagt extra ruimte en neemt zware locks. Fysieke verkleining vraagt een apart
onderhoudsplan na de eerste meting. De eerdere meting suggereert bovendien dat ook
na het verplaatsen van deze blobs nog ongeveer 600 MiB kan overblijven. Onder de
500 MB komen is dus geen gegarandeerd resultaat van deze migratie alleen.

## Herstel en behoud

`restore` met een exacte run key haalt het snapshot en maximaal de gekozen batch
externe cachewaarden terug naar PostgreSQL, met dezelfde hashcontroles. Doe dit
alleen met voldoende vrije database-/WAL-ruimte. Er worden geen R2-objecten gewist.
De runtime-writevariable terugzetten naar `database` herstelt reeds verplaatste
waarden niet; R2 blijft voor die waarden nodig.

Een database-export met R2-verwijzingen is op zichzelf onvolledig: bewaar daarnaast
de bijbehorende objecten en bucket/prefixconfiguratie. Bestaande duplicaten-export
is bedoeld voor vergelijking, niet voor een zelfstandige portable R2-back-up.
Snapshots/results/configs niet opnieuw genereren om opslag te migreren.

Referentie: https://developers.cloudflare.com/r2/examples/aws/boto3/ .
