# Dagelijkse R2-routes — 1 december 2026

Dit is voorbereiding voor productieomschakeling, geen productieacceptatie.

## Toegevoegd

Vijf bestaande workflows kiezen expliciet tussen de huidige Supabase-route en
een voorbereide R2-route: de twee volledige bronbots (`hoogl`, `beurssign`), hun
hervattingscontroller, `refresh_sel_par` en het parametermodel. De bestaande
workflowtriggers en broncontroles blijven behouden. De backendkeuze valideert
het productieconfiguratiebestand vóór databasecontact en weigert een
proefnamespace of geblokkeerde R2-activering.

De R2-jobs gebruiken PostgreSQL 17 op Ubuntu 24.04, dezelfde globale
`project-r2-writer`-wachtrij, de bestaande checkpoint/journal-runner en uitsluitend
R2-opslagcredentials. Geen R2-job ontvangt Supabase-credentials. Iedere worker
schrijft een faseverslag met doorlooptijd; bij fouten worden de rapporten ook
bewaard en wordt de tijdelijke PostgreSQL-server gestopt.

De parameterroute houdt het oplossen van het vertrouwde featuremanifest en de
bestaande `score_once`-controle in dezelfde voorbereide runtime. Een mislukte
manifestcontrole start geen scoring. De refresher behoudt de broncontroles,
vrijgavevoorwaarden en het bestaande `feature-build-manifest`-artefact; een
mislukte run publiceert dit artefact niet. Beide volledige bronbotroutes behouden
de expliciete controller-wake, e-mailinstellingen en uitgeschakelde
Telegram-configuratie van hun bestaande workflow.

De nieuwe tests controleren de runtimebinding, het stoppen na mislukte
manifestcontrole, exclusieve backendkeuze, ontbrekende Supabase-credentials,
broncontrole bij geplande refreshes en featuremanifestpublicatie. Bestaande
workflowtests controleren nu de benoemde worker en beide backendroutes, in
plaats van aan te nemen dat de eerste job altijd de applicatie is.

## Lokale validatie

De volledige suite slaagt: 1.570 tests en 19 subtests geslaagd, 67 tests
overslagen. De native PostgreSQL-tests vereisen hun aparte service en zijn
hier niet uitgevoerd. Dit is dus geen herhaling van de eerdere 150 native
opslagtests. Alle 41 shellstappen in de gewijzigde workflows/action hebben
correcte Bash-syntaxis. De repository-workflowaudit meldt nul fouten en nul
waarschuwingen.

## Nog nodig voor punt 2

- Uitvoeringsbewijs voor deze vijf nieuwe routes op een geïsoleerde R2-kopie.
- R2-routes voor de overige relevante bron- en modelworkflows. De statische
  inventaris bevat nog 84 bestaande Supabase/onvoorbereide jobs, waaronder ook
  onderzoek en onderhoud; de vijf nieuwe routes vervangen hun oude route pas
  bij een latere activering.
- Een volledige dagelijkse cyclus met actuele, volledig vrijgegeven brondata,
  gecontroleerde modelresultaten, echte Telegram-aflevering en een gemeten
  aanvaardbare doorlooptijd.
- Gecontroleerde productieovergang en aantoonbare terugval naar Supabase.

`config/project_runtime.json` blijft op `backend=supabase` en
`production_activation=blocked`. Er is geen R2-productiehead gewijzigd,
Supabase-data aangepast of verwijderd, of extern bericht verstuurd.

De lokale git-push werd door automatische goedkeuringscontrole geweigerd:
expliciete toestemming voor een mutatie aan de externe repository werd niet
herkend. Publicatie en de GitHub-controles zijn daarom nog niet uitgevoerd.
