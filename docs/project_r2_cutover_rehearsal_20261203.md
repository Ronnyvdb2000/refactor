# R2-overgangsproef — 3 december 2026

## Historisch herstel afgerond

[Run 47126777494](https://github.com/Ronnyvdb2000/refactor/actions/runs/47126777494)
is geslaagd. Alle 1.159 geselecteerde tickers zijn verwerkt, met nul fouten en
nul uitgestelde tickers. Aanvullingen in deze run: 162 technische rijen,
16 fundamentele rijen en 644 labelrijen. Er zijn 167 expliciete controle-items;
deze zijn niet omgezet in verzonnen of herschreven labels. Artifact: 15739336041.

Een rechtstreekse databasecontrole bevestigde:

| Dag | Rijen | Technische kenmerken | Fundamentals |
| --- | ---: | ---: | ---: |
| 30 november | 247 | 232 | 243 |
| 1 december | 316 | 308 | 310 |
| 2 december | 285 | 282 | 285 |
| Totaal | 848 | 822 | 838 |

Dit is historische verrijking, zonder live-featurevrijgave of herstelde
oorspronkelijke mislukte bronscans.

## Samenhang van de overgang testen

De nieuwe proef voert de volgende stappen uit op tijdelijke localhost-databases:

1. Een verse, alleen-lezen bronkopie maken en alle tabelvingerafdrukken controleren.
2. De kopie een eigen bronidentiteit geven en alleen daar de bestaande DML-fence
   installeren. Een geweigerde UPDATE bevestigt dat de bronkopie afgeschermd is.
3. Een checkpoint met die fence herstellen naar een anders genoemde R2-werkkopie.
   Een uitsluitend voor deze run en poging bestemde proefhead initialiseren.
4. Twee echte R2-transacties bevestigen met één controlecyclus, één item en exact
   twee normale audit-events. Daarna de actuele toestand compacteren.
5. De lokale werkkopie wegdoen en de nieuwste toestand uit R2 opnieuw herstellen.
   Alle tabelvingerafdrukken en controle-events exact vergelijken.
6. De oorspronkelijke afgeschermde kopie onder een aparte naam behouden en de
   herstelde toestand terugzetten onder de gekopieerde bronidentiteit. De fence
   met haar eigen receipt verwijderen, R2-capture verwijderen en het originele
   publieke schema en alle laatste R2-rijen controleren. Vervolgens via de
   gewone native adapter een controlewijziging bevestigen en teruglezen.

Vóór het afschermen vergelijkt de proef ook de vastgelegde sorteerinstellingen
van de echte bron met de tijdelijke database; afwijkingen worden geweigerd.

Alleen de eerste snapshotstap ontvangt de echte Supabase-DSN. De andere stappen
hebben uitsluitend localhost-verbindingen en R2-opslagcredentials. Geen stap
ontvangt notificatiecredentials. Een workflowherhaling krijgt een nieuwe
proefnamespace. Bestaande databases worden niet overschreven of geforceerd gesloten.
De private receipt en SQL-definities worden niet als artifact gepubliceerd.

Dit is een uitvoerbare, geïsoleerde overgangsproef. Het is geen productieactivering
of bewezen terugval op de echte Supabase-service. De checkpointkopieën gebruiken
de bestaande no-owner/no-acl-export; herstel van originele Supabase-rechten is
hier dus nadrukkelijk niet getest. De productieconfiguratie blijft Supabase en
de R2-productiehead wordt niet gewijzigd.

Lokale validatie: 20 gerichte tests geslaagd; twee bestaande native tests vereisen
hun aparte databasefixture. De volledige suite slaagt met 1.693 tests en
19 subtests, met 73 skips. De daadwerkelijke R2-overgangsproef moet afzonderlijk
worden uitgevoerd en beoordeeld voordat deze als geslaagd wordt geregistreerd.
