# Kortere R2-bezetting — herstelcache, 5 december 2026

De exclusieve `project-r2-writer`-wachtrij blijft bestaan. Deze wijziging verkort één deel van iedere nieuwe runtime-opbouw; zij verplaatst brondownloads of modeltraining nog niet buiten de schrijver.

## Vastgestelde herhaling

Het herstelpad leest elke transactie eerst achterwaarts uit R2 om de volledige keten, grenzen, identiteit en payload te controleren. Het las dezelfde transactierecords daarna opnieuw om ze voorwaarts af te spelen. Bij een lange journalhistorie voegt dit een tweede reeks seriële objectdownloads toe terwijl de schrijver al bezet is.

## Aanpassing

De al geverifieerde transactierecords komen nu in een tijdelijke spool met standaard maximaal 64 MiB. Een checksum en de exacte grens/referentie worden bij lokale herlezing gecontroleerd. De spool verdwijnt na deze ene herstelpoging. Records waarvoor geen ruimte is, volgen de oorspronkelijke downloadroute. Grote rijobjecten blijven gestreamd; zij worden niet allemaal in het geheugen geladen.

Er verandert niets aan de volgorde, rijvergelijking, foreign-keyvalidatie, herstel van sequences of commitgrens per transactie. Een corrupte cache stopt het herstel en maakt de tijdelijke database onbruikbaar voor de applicatie.

De nieuwe meetgegevens staan in `results/project_r2_recovery.json` en worden door de gedeelde R2-module-action als artifact bewaard: geschiedenisduur, replayduur, aantal transacties, cachegrootte en vermeden downloads. Zij bevatten geen SQL, rijen of credentials.

## Controle en beperking

Een gerichte proef met 200 transacties vermindert het aantal transactierecorddownloads van 400 naar 200 wanneer de records in de cache passen. Dit is geen halvering van de totale hersteltijd: rijobjectdownloads, PostgreSQL-replay, foreign-keycontroles, checkpoint-restore en de applicatieberekening blijven bestaan. Er is nog geen gemeten winst op een volledige dagelijkse productieketen.

Native PostgreSQL-tests vergelijken herstel met en zonder cache en controleren dat een herstart niet opnieuw afspeelt. Bestaande native herstel- en integriteitstests blijven vereist in CI.

Reeds gestarte of wachtende runs gebruiken hun vastgelegde commit. Zij krijgen deze wijziging niet achteraf. De wachtrij is hiermee dus nog niet opgelost; nieuwe uitvoeringen kunnen de snellere herstelroute gebruiken.
