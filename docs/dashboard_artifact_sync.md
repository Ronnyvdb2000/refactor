# Dashboardrapporten ophalen

De workflow `Dashboard reports (read only)` verzamelt ieder uur om minuut 17 en op handmatige start bestaande rapporten uit Actions-artifacts. Hij gebruikt alleen `actions: read` en `contents: read`; er zijn geen R2-credentials, databaseherstel, modelruns of notificaties.

De verzameling doorzoekt maximaal 300 recente artifacts. Alleen niet-verlopen artifacts uit de eigen repository op `main` komen in aanmerking. Per rapportfamilie worden maximaal twee pipeline-artifacts of acht andere artifacts bekeken, elk maximaal 20 MiB volgens de metadata. Na download gelden ook limieten voor archiefomvang, uitgepakte omvang en aantallen bestanden. Alleen bekende JSON-rapportnamen worden overgenomen.

Het resultaat is een downloadbaar `dashboard-reports`-artifact, zeven dagen bewaard. `dashboard_sync.json` bevat het ophaaltijdstip, bronrun, oorspronkelijke artifactdatum, broncommit en fouten per artifact. Status `collected` betekent dat rapporten zijn opgehaald; `partial` en `no_reports` geven beperkingen aan. Geen van deze statussen bewijst dat de bronpipeline of modellen succesvol zijn. Ook een mislukte bronrun kan een bruikbaar foutdiagnoserapport bevatten.

Voor lokaal gebruik, met GitHub CLI en Actions-leestoegang:

```sh
python -m dashboard.artifact_sync --output results
python -m streamlit run dashboard/app.py --server.address 127.0.0.1
```

Of download het workflow-artifact en selecteer de uitgepakte map bij Rapportmap. Het dashboard toont oorspronkelijke brongegevens in plaats van alleen lokale bestandsdatums. Bestaande lokale bestanden blijven behouden; als zij niet in de laatste verzameling voorkomen, worden ze als onbevestigd gemarkeerd.

Dit is geen gehost dashboard en het browserdashboard haalt zelf niets op. De eerste versie ondersteunt pipeline-, gezondheids- en bestaande backtestrapporten. Selectiebots, afzonderlijke modelbeoordeling en paperposities zijn nog niet aangesloten. Publiceer interne rapportinhoud niet publiek.


## Overzicht op aanvraag, ook zonder nieuwe gegevens

Start `Dashboard reports (read only)` handmatig op main om een nieuw overzicht
te krijgen. Elke aanvraag levert `overview.md` in het dashboard-artifact en
hetzelfde overzicht in de GitHub job summary. Dit start geen bronbots,
modelberekeningen, databasewrites of Telegram-/e-mailbezorging.

De samenvatting noemt bronrun, artifactdatum en ouderdom; ouder dan 24 uur wordt
expliciet gemarkeerd. Artifactouderdom is geen marktdata-peildatum. Het
pipelinedeel toont de selectiedag en reden uit het opgehaalde rapport, met
ontbrekende, actieve, mislukte en verlopen bronnen. Dit is een beschikbare
momentopname, geen live-hercontrole van de hele keten.

Zonder rapporten verschijnt een expliciete melding. Bij ophaalfouten verschijnt
een beperkt overzicht met de foutklasse; onbevestigde lokale bestanden worden
niet als actuele resultaten overgenomen. Herhaalde handmatige aanvragen worden
niet door een dagmarker of verzendregistratie onderdrukt. Een nieuwe aanvraag
betekent daarmee een nieuw gegenereerd overzicht, geen nieuwe marktdata.

```sh
python -m dashboard.overview --output dashboard-export
```

De gebruikersinterface blijft GitHub Actions/artifactdownload; deze wijziging
voegt geen handmatige Telegram-knop of publieke hosting toe. Selecties,
losse modelbeoordelingen en paperposities blijven buiten deze eerste rapportset.
