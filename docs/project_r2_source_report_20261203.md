# VCP-uitvoering op R2 — 3 december 2026

Run [47045969261](https://github.com/Ronnyvdb2000/refactor/actions/runs/47045969261)
voltooide de echte VCP-berekening, selectieopslag, compactie en exacte vergelijking
na een verse R2-herstart. De geïsoleerde proef duurde 45m54s inclusief installatie,
native tests, bronverwerking en herstel. Alle 207 downloadgroepen zijn uitgevoerd:
2.064 unieke tickers gevraagd, 2.029 geanalyseerd, 35 met expliciete databeperkingen
overgeslagen en nul analysefouten. De herstelde selecties bevatten 63.989 rijen;
sel_par bleef op 38.615 rijen. Beide volledige tabelvingerafdrukken zijn na herstel
gecontroleerd. Artifact: 15692952294.

De gedeelde downloadhelper gebruikt standaard één worker, groepen van tien tickers
en drie seconden tussen groepen. HTTP 429 stopt verdere downloads en fallbacks.
De selectie-logger gebruikt de voorbereide R2-verbinding vóór de legacy URL-controle.
De proefaanvraag is gepauzeerd om onbedoelde herhaling te voorkomen.

Dit is geen actuele dagelijkse productievrijgave. De proef verstuurde geen externe
meldingen en wijzigde geen productiehead of Supabase-data. Productieconfiguratie
blijft backend=supabase en production_activation=blocked.

## Dagelijkse blokkade

De geplande sel_par-run [47034769711](https://github.com/Ronnyvdb2000/refactor/actions/runs/47034769711)
stopte op ontbrekende bronruns voor selectiedag 2 december. Tien gevonden bronruns
waren mislukt; de twee aanwezige duurzame bronmanifesten waren van 30 november.
De daaropvolgende modellen en paperworkflow werden overgeslagen. Een herhaling
van alleen sel_par lost ontbrekende actuele brongegevens niet op. Bron- en
datumcontroles blijven vereist; historische proefresultaten gelden niet als
actuele volledig vrijgegeven productie-invoer.
