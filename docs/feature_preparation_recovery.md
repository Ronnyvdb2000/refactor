# Featurevoorbereiding: vroege broncontrole en gecontroleerd hergebruik

De featurepogingen 52248550824, 52260641535 en 52275113060 slaagden in
provider-voorbereiding maar werden daarna geblokkeerd door de duurzame cyclus
`beurssign:51911153952`. Een geslaagde GitHub-batch bewijst niet dat de volledige
broncyclus is afgerond. Er werd geen nieuw featuremanifest vrijgegeven.

`prepare_sel_par` controleert nu direct na herstel van zijn privé-database de
duurzame bronstatus, vóór zaaien, koersophaling of indicatorberekening. Deze
controle opent geen productie-runtime en vraagt geen schrijverslot aan. Het
rapport `sel_par_prepare_sources.json` blijft bij een blokkade beschikbaar.
De opslagfase blijft de bronnen opnieuw controleren, omdat de situatie tijdens
voorbereiding of wachten kan veranderen.

Een handmatige featurestart kan met `prepared_run_id` gegevens uit een eerdere
geslaagde voorbereidingsjob hergebruiken. Toegestaan zijn alleen afgeronde runs
van dezelfde featureworkflow op vertrouwde main, maximaal 24 uur oud en uit de
geschiedenis van de huidige main. Een mislukte featurepublicatie kan dus wel
bruikbare voorbereiding bevatten; die wordt nooit als geslaagde featurevrijgave
behandeld. De bronjob en het exacte poginggebonden artifact moeten eenduidig en
geslaagd zijn.

Na downloaden worden peildatum, oorspronkelijke vervaltermijn, tickeridentiteit,
bestandsnamen, checksums, benodigde historische periode en fundamentals opnieuw
gecontroleerd. Extra benodigde tickers, providerfouten of verlopen gegevens
blokkeren hergebruik. De oorspronkelijke observatiedatums en starttijd blijven
behouden; hergebruik verlengt de houdbaarheid niet. Alle normale bron-, invoer-
en vrijgavecontroles blijven actief.

Deze wijziging pauzeert BeursSignalen Full niet en verklaart zijn onafgeronde
cyclus niet voltooid. Die bronblokkade vereist een afzonderlijke beslissing over
herstel of een expliciet vastgelegde tijdelijke bronpauze.
