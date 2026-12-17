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
