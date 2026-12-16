# R2-migratie: stand 29 november 2026

Dit is een historisch incidentrapport. De beperkte batchrunner en zijn
verzoekbestand zijn op 13 december [uit de huidige code verwijderd](workflow_consolidation.md).
De onderstaande hervatinstructies beschrijven de toenmalige situatie; gebruik
ze niet als actuele productiebediening.


PR #28 is samengevoegd. Alle onderzoekslezers op main begrijpen inline gegevens
en R2-verwijzingen. De runtime blijft standaard databaseopslag gebruiken voor
nieuwe waarden; bestaande verwijzingen worden altijd via R2 gelezen.

De R2-kopieproef slaagde (run 46232475840). Daarna zijn bij negen bestaande runs
het invoersnapshot en één koerscache-rij vervangen. Alle negen migraties zijn
teruggelezen en vergeleken met de oorspronkelijke inhoud. De overige runvelden,
inclusief configuratie, resultaten, status en tijdstempels, bleven identiek.
Alle 45 runs zijn behouden.

- Proefmigratie: 46232832634, geslaagd, a_par_60d:46070527895.
- Vervolgbatch: 46232983394, na acht geverifieerde runs bewust geannuleerd.
- Databasecontrole bevestigt negen externe snapshots op 45 runs.
- Een aparte inventarisatie met COUNT(DISTINCT ...) liep vast op een tijdelijk
  bestand: PostgreSQL-melding 53100, No space left on device. Deze query niet
  opnieuw uitvoeren onder dezelfde ruimtecondities.
- Gewone VACUUM research_backtests geslaagd. Geen VACUUM FULL uitgevoerd.
- Fysieke databasegrootte blijft 1.376.365.715 bytes; research_backtests
  539.385.856 bytes. Er is nog geen fysieke verkleining bewezen.
- Database bereikbaar, pg_is_in_recovery=false en default_transaction_read_only=on.

De actuele batchaanvraag is gepauzeerd. De batchrunner accepteert voortaan
maximaal vijf exacte runs; de pauzestand opent geen databaseverbinding.
Niet de oude 40-runs-batch opnieuw starten. Eerst actuele fysieke Disk/headroom
via het Supabase-dashboard beoordelen, daarna in kleinere stappen hervatten.
Zware server-side sorteringen vermijden. Externe koerscaches zijn nog niet als
geheel gemigreerd. De database zit nog boven de gratis 500 MB-grens.

De oorspronkelijke waarden hoeven niet uit nieuwe data opnieuw opgebouwd te
worden: ze bestaan ongewijzigd in de geverifieerde R2-objecten. Herstel naar inline
waarden kan met de restore-modus, maar vraagt extra database-/WAL-ruimte en moet
nu niet zonder vrije ruimte worden gestart.
