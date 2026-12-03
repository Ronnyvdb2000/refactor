# Originele rechten herstellen — 3 december 2026

De volledige gegevensproef blijft afgerond in PR #46: run 47151775094 bewijst
R2-transacties, compactie, koude herstart en terugzetten naar PostgreSQL. Die
proef wordt voor deze wijziging niet herhaald.

De ontbrekende aanvulling is het bewaren en herstellen van de oorspronkelijke
eigenaars en rechten. De bestaande no-owner/no-acl-gegevenscheckpoints worden
hiervoor niet stilzwijgend als volledig Supabase-herstel aangemerkt.

De nieuwe proef maakt uitsluitend een schema-archief van `public`, met de
oorspronkelijke eigenaars, objectrechten, kolomrechten en standaardrechten.
Een alleen-lezen, geëxporteerde snapshot bindt dit archief aan de vastgelegde
schema- en rechtencatalogus. Het archief zit met een eigen
checksum in één zelfvoorzienend, inhoudsafhankelijk R2-object onder
`project/v1/privileges`. Dit valt buiten de automatische opschoning van gewone
gegevenscheckpoints; een losse archiefafhankelijkheid kan daardoor niet vervallen.
De opgeslagen bytes worden gecontroleerd teruggelezen.

Een apart proces zonder Supabase-verbindingsgegevens haalt het archief uit R2
op en herstelt het naar een lege localhost-database, met originele eigenaars en
ACLs. Het vergelijkt het publieke schema, routines, views, RLS en de volledige
vastgelegde rechtencatalogus. Het weigert een bestaande bestemming en controleert
de sorteerinstellingen voordat lokaal rollen of schema's worden gewijzigd.
De oorspronkelijke schema-ACL wordt expliciet teruggezet en vóór commit vergeleken,
omdat CREATE SCHEMA niet dezelfde uitgangsrechten als initdb hoeft op te leveren.

Ontbrekende rollen krijgen alleen in de tijdelijke testcluster veilige NOLOGIN-
plaatsaanduidingen, zonder superuser-, bypassrls-, replicatie- of beheerrechten.
Er worden geen wachtwoorden gelezen, geen globale rollen in productie gewijzigd
en geen productierechten toegekend of ingetrokken. De rechtencatalogus blijft in
R2; het Actions-artifact bevat alleen de verwijzing en de samenvatting.

De rechtstreekse broninspectie vond 45 publieke relaties, twee eigenaars
(`postgres` en `pg_database_owner`) en zes schema-standaardrechten, waaronder
defaults van `supabase_admin`. De proef mag die defaults niet overslaan.

Dit bewijst op zichzelf geen volledig productieherstel: globale rolkenmerken,
rol-lidmaatschappen, schema's buiten `public`, databasebrede rechten en het laden
van de laatste R2-rijen in deze rechtengetrouwe schemakopie vallen buiten deze
afzonderlijke proef. Productie blijft Supabase en de productiehead verandert niet.

Uitvoeringsresultaat: [run 47162413526](https://github.com/Ronnyvdb2000/refactor/actions/runs/47162413526)
is geslaagd op commit `00b22ec232bb53211031346469d21b89d019fa01`.
Artifact `15752784427` bevestigt `verified_public_ownership_and_grants`:
45 relaties, 6 routines, 6 standaardrechten en 6 vereiste rollen. De volledige
suite slaagt lokaal met 1.708 tests en 19 subtests (74 skips); de gerichte native
controle en de CI op deze code zijn groen. PR #47 is samengevoegd.

De eerste gerichte fixturetest vond een afwijking op de bijzondere public-schema-ACL
en stopte vóór bronopname. De expliciete schema-ACL-terugzetting verhelpt dit; de
succesvolle run controleert zowel die fixture als de echte bronrechten.
De aanvraag staat na deze geslaagde uitvoering gepauzeerd.
