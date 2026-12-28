# Tijdelijke bronpauze 28 december 2026

Op verzoek van de eigenaar worden Hoogland Full en Weekly tijdelijk niet gestart
of hervat. `config/source_suspensions.json` is de gedeelde verklaring voor de
planner, hervattingscontroller en featurebouw. De GitHub-workflows zijn daarnaast
handmatig uitgeschakeld. Een al lopende batch mag zijn duurzame opslag afronden;
uitschakelen breekt die batch niet af.

De pauze markeert geen broncyclus als voltooid. Opgeslagen voortgang blijft staan.
De featurebouw vereist nog steeds alle overige geplande bronnen en controleert
hun duurzame manifests, de peildatum, verrijking en tickerdekking. De bestaande
regels voor beschikbare geldige selecties blijven gelden: historische selecties
behouden hun echte datum; er worden geen nieuwe Hoogland- of Weekly-resultaten
verzonnen. Bestaande modelkolommen en strategiebetekenissen worden niet gewijzigd.

Nieuwe featuremanifests bevatten de exacte gepauzeerde bronnen, reden en
beleidsidentiteit in `readiness.source_coverage.suspended_sources`, met status
`partial`. Dit is invoer met een expliciet beperkte bronset, geen volledige
bronvrijgave. Consumenten blijven hun eigen datum-, invoer- en dekkingscontroles
uitvoeren en tonen de gedeeltelijke dekking waar hun bestaande rapportage dat
ondersteunt. Een eerder voltooid featuremanifest onder een ander pauzebeleid
wordt niet via de snelroute opnieuw gepubliceerd.

Weekly-run 52121137012 slaagde op 27 december. De eerdere featurecontrole voor
26 december kon deze niet aan het oude tijdvak koppelen. Dit herstel wijst die
run niet achteraf toe aan een andere selectiedag: de expliciete bronpauze is de
reden dat Weekly tijdelijk geen nieuwe bronvoorwaarde is.

Voor hervatten: verwijder de betreffende beleidsvermelding in een beoordeelde
wijziging en schakel de GitHub-workflow weer in. De oorspronkelijke planning
blijft in `pipeline_sources.json` bewaard. Volledige broncontroles worden dan
hersteld; een onafgeronde Hoogland-cyclus blijft onafgerond totdat die werkelijk
voltooid is. De pauze heeft bewust geen automatische einddatum.

Acceptatie: nieuwe featurebouw moet slagen met het expliciete partial-manifest,
daarna moeten afhankelijke modellen hun eigen controles doorlopen en nieuwe
resultaten publiceren. Tests en een geslaagde deelrun bewijzen dit nog niet.
