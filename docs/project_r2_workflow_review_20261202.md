# R2-productieworkflows — controle 2 december 2026

De 58 gekoppelde productieroutes zijn voorbereid, maar geen van hun nieuwste
main-runs levert actueel succesvol R2-uitvoeringsbewijs. Productie staat op
`supabase`; `production_activation` staat op `blocked`.

De controle gebruikte main `3dba0c3f8bc3c1fb61251e2b4363646f150a45ac` en de
nieuwste main-run per workflow, inclusief de laatste jobpoging waar de run
succesvol was. Oude successen vervangen geen recentere mislukte uitvoering.

| Uitkomst | Routes |
| --- | ---: |
| Nieuwste run op andere revisie | 23 |
| Nieuwste run niet succesvol | 19 |
| Workflow succesvol, R2-job overgeslagen | 16 |
| Actueel succesvol uitgevoerde R2-job | 0 |

Zie [het volledige rapport](project_r2_workflow_evidence_20261202.json) voor
iedere workflow, job en runlink. Een mislukte workflow kan ook voortkomen uit
een mislukte bovenliggende workflow terwijl alle eigen jobs overgeslagen zijn.

## Paper en resterende modelcontroles

- De nieuwste paper-workflowrun is 46819429102: alle drie jobs zijn overgeslagen.
  Deze run bewijst geen paperberekening of Telegram-aflevering.
- De vijf handmatige modelcontroles (gecontroleerde LightGBM en XGBoost plus
  drie meta/parametervergelijkingen) hebben geen nieuwste run op de huidige main.
- XGBoost-training 46935400625 en meta walk-forward 46934164168 stoppen op
  `Resolve trusted feature build`. De featurebouw is niet geslaagd of niet uit
  vertrouwde main; scoring of training om deze vrijgavecontrole heen is geen oplossing.
- Labelherstel 46715961435 is mislukt in de schrijffase. Het laatste bewezen
  herstel van twintig tickers maakt die grotere voortzetting niet succesvol.
  Het foutartefact moet worden onderzocht voordat verdere voortzetting kan
  worden aangemerkt als gecontroleerd herstel.

## Aangebrachte controles

`maintenance.project_r2_workflow_acceptance` inspecteert alle gekoppelde
R2-productiejobs via alleen-lezen GitHub-API-aanroepen. Het vereist een
succesvolle nieuwste main-run uit de eigen repository, op de actuele main-SHA,
maximaal 48 uur oud, met een werkelijk voltooide succesvolle R2-job. Ontbrekende,
overgeslagen, mislukte en oude uitvoeringen blijven afzonderlijk zichtbaar.
De GitHub-workflow bewaart het rapport ook als de controle faalt. Er worden
geen databasecredentials gebruikt en geen berichten verstuurd.

De operationele paper-cyclus vereist expliciet de voorbereide runtime en bewaart
per fase de status en doorlooptijd, ook bij provider-, opslag- of afleverfouten.
Een mislukte fase stopt de volgende fase. Een geslaagde cyclus wordt niet
uitgeroepen tot bewijs voor de volledige dagelijkse keten of rendement.

## Open acceptatie

Vrijgegeven actuele broninvoer blijft nodig voor de dagelijkse modelketen.
Daarna moeten de betrokken R2-routes werkelijk draaien, met controle van hun
resultaten, herstel, afleverregistraties en doorlooptijd. Kandidaatkwaliteit en
het sluiten van een paperbeleggingsperiode zijn afzonderlijke controles;
`WAIT_DATA` mag niet als modelacceptatie worden gerapporteerd. De
productieomschakeling en de actuele Supabase-terugval zijn hiermee niet uitgevoerd.
