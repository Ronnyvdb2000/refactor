# R2-acceptatie — 3 december 2026

| Onderdeel | Bevestigd bewijs | Nog open |
| --- | --- | --- |
| Gedeelde bron-downloadcorrectie en R2-selectieverbinding | PR #41 samengevoegd naar main als 1e0bdb6; 1.663 tests en 19 subtests geslaagd, 73 skips; laatste drie PR-Actions geslaagd | Productiebronrun 47056087617 geslaagd: 174/174 selecties opgeslagen, e-mail bevestigd |
| Echte VCP-berekening, selectieopslag en verse R2-herstart | Run 47045969261, artifact 15692952294; 2.064 gevraagd, 2.029 geanalyseerd, 35 met databeperkingen uitgesloten, nul analysefouten | Volledige dagelijkse invoervrijgave |
| Bevroren CatBoost en LightGBM op herstelde labels | Run 46968102781, artifact 15656690823; 10d en 30d FROZEN_INFERENCE_VERIFIED voor beide families | Beide 60d-gevallen WAIT_DATA: onvoldoende rijen na embargo (train=0, test=1828); dit is geen kandidaatkwaliteitsacceptatie |
| Echte paperberekening op verse bronkopie | Run 47055932975 geslaagd, artifact 15696686849: 236 transacties, 700 koersrijen, 13 rapporten; zes papertabellen exact na herstart; nul externe berichten | Nul NAV-rijen; geen voltooide beleggingsperiode of volledige dagelijkse productievrijgave |
| Eerder werkelijk Telegram-transport met duurzaam herstel | Run 46711016615; één bevestigde technische migratiemelding | Geen bewijs van volledige actuele dagelijkse productieketen |
| Actuele productievoorwaarden | Read-only run 47055783751, artifact 15695312238: 64.327 selecties tot 2 december; 38.615 sel_par-rijen tot 29 november; 21 ontbrekende tijdslots, tien mislukte bronruns, sources_ready=false | Actuele volledige brongegevens en daaropvolgende featurevrijgave |
| Productieomschakeling en terugval | Productieconfiguratie blijft Supabase; R2-productiehead ontbreekt | Gecontroleerde bootstrap, bronafscherming, activatie, resultatencontrole en echte terugval |

Een geslaagde historische of geïsoleerde proef wordt niet hernoemd tot actuele
productieacceptatie. Een 60d-wachttijd voor modelhistorie is evenmin een reden
om dezelfde ongewijzigde modelproef telkens opnieuw te starten. Geen
productie-invoer is vrijgegeven en geen Supabase-data is verwijderd.

## Uitgevoerd historisch herstel

PR #43 is samengevoegd als 726451e: de kasstroombot stopt op de eerste
gegooide of gelogde Yahoo-rate limit. De volledige suite slaagde met 1.665
tests, 73 skips en 19 subtests; de GitHub-workflowcontrole slaagde eveneens.

PR #44 is samengevoegd als 699fd9e. Run 47059494382 voert het bestaande
historische herstel uit voor 30 november, 1 en 2 december. Eerst worden alle
drie dagen uit opgeslagen selecties overgezet; daarna volgt verrijking tot
2 december. Er wordt geen live-featuremanifest vrijgegeven en ontbrekende
originele bronscans worden niet als voltooid geregistreerd. De 42 gerichte
historische-herstel-, verrijkings- en vrijgavetests slagen. De hersteluitkomst
moet nog afzonderlijk worden bevestigd.
