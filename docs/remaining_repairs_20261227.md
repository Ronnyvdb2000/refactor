# Bronlijsten, opruiming en Cloudflare — 27 december 2026

## Helsinki en BDC

De MRA-filter voegde verlopen en ongedateerde retry-cache-items opnieuw toe aan
`tickers_054a.txt`, inclusief oude aliases en ongeldige invoer. De bronlijst is
hersteld naar de bestaande beoordeelde Nasdaq-snapshot met 198 symbolen van
15 november. Nieuwe toevoegingen vanuit die cache moeten voortaan in die
snapshot staan. Dit beweert geen actuele beursinventarisatie na de snapshotdatum.
Een gewijzigde officiële bron wordt apart beoordeeld; providerbeschikbaarheid
is geen bewijs voor een nieuwe notering.

De 128 beoordeelde provider-symbolen mogen afwijken van de wekelijkse gefilterde
x-selectie. De regressiecontrole toetst de bronuniversa van de twee US-markten,
zonder BDC terug in de strategie-selectie te forceren of gratis credits te verhogen.

## Opruiming

De eerste twee productie-uitvoeringen van run 52102487906 verwijderden samen
2.000 objecten en maakten netto 2.266.572.397 bytes vrij. De projectprefix ging
van 4.195.321.494 naar 1.928.749.097 bytes. Dit is geen meting van de hele bucket.
Er waren daarna nog 20.863 bewezen kandidaten over.

De collector verwerkt maximaal drie batches van 10.000 objecten, samen maximaal
4 GiB en twee uur batchverwerking. De collector kan tussen bevestigde
verwijderingen stoppen en de barrière vrijgeven, met resterende kandidaten
expliciet in het rapport. Iedere batch wordt opnieuw opgebouwd en onder het schrijverslot
herbeoordeeld. De leeftijdsgrens en afwezigheidscontrole blijven ongewijzigd.
Een onzekere verwijdering stopt direct en behoudt de permanente schrijfbarrière;
er is geen automatische herpoging. Voortgang verschijnt per 100 bevestigde
verwijderingen, en na iedere voltooide batch wordt het rapport bewaard.

## Cloudflare

Het Cloudflare-dashboard meldt: alle 3.000 inbegrepen buildminuten voor december
zijn gebruikt. Nieuwe builds worden overgeslagen; reset volgens het dashboard
op 1 januari 2027 om 00:59 CET. Een buildretry bevestigt nu geen herstel.
Geen betaald abonnement aangezet en geen foutstatus als succes gemarkeerd.
De bestaande buildwatch is beperkt tot `telegram/**`.

Daarnaast staat de buildroot op `/` met `npx wrangler deploy`, terwijl de
repositoryconfiguratie in `telegram/wrangler.toml` staat en een andere Worker-naam
(`refactor-model-selections`) heeft dan de gekoppelde Worker `refactor`.
Die koppeling mag niet blind op de andere Worker worden gericht. De gekoppelde
Worker heeft in het bekeken dashboard geen R2-bindingen of runtime-secrets.
Een geslaagde productiebuild is nog niet bevestigd.
