# Paper-uitvoering via de gedeelde R2-runner: voorbereid

De dispatcher gebruikte de gedeelde verbindingsfactory voor zijn datum- en
protocolcontrole, maar riep daarna de rechtstreekse database-ingang van de
bevroren engine aan. `analyses.paper_dispatch.calculate` roept nu `engine.run`
aan met een factoryverbinding, sluit die expliciet en behoudt de rapportage.
De bestanden `paper_trial.py` en `paper_trial_legacy.py` zijn ongewijzigd.
De bestaande grenzen rond protocollen, oude mandjes en nieuwe beslissingen
blijven daardoor behouden.

Een native PostgreSQL/R2-test schrijft via deze dispatcher een controlewaarde,
controleert duurzame bevestiging, gooit de lokale database weg en vindt dezelfde
waarde na een nieuwe bootstrap terug. De test geeft bewust een onbruikbare
Supabase-URL mee; alleen de voorbereide factory mag de verbinding leveren.
Dit bewijst de verbindings- en commitroute, geen volledige financiële papercyclus.

## Voorbereide workflowkoppeling

De bestaande paperworkflow leest centraal `config/project_runtime.json`.
De huidige waarde `backend: supabase` kiest de bestaande Supabase-route.
Een afzonderlijke R2-job is voorbereid met:

- PostgreSQL 17/ICU via de gecontroleerde runneractie;
- één gedeelde workflowwachtrij `project-r2-writer`;
- één voorbereide runtime en lease voor legacy-opvolging, berekening en melding;
- controle dat de bestaande papertabellen al aanwezig zijn, zonder runtime-DDL;
- opslagrapporten en foutpropagatie na iedere mislukte stap;
- R2-credentials en geen Supabase-credentials in de R2-job.

`maintenance.project_r2_paper_cycle` roept de bestaande toepassingsmodules aan.
Er worden geen proefprotocollen herschreven of nieuwe historische mandjes
gereconstrueerd. De huidige bevroren protocolcontrole kan nieuwe beslissingen
blijven blokkeren totdat een afzonderlijke proefversie daarvoor is vastgelegd.

## Productieactivering blijft geblokkeerd

De configuratie bevat expliciet `production_activation: blocked`. Een R2-runner
voor `project/v1` stopt vóór enig opslagcontact zolang de activering niet
uitdrukkelijk is goedgekeurd. De paperworkflow accepteert geen probe-namespace
als productieomgeving. Geïsoleerde, niet-publicerende herstelproeven kunnen wel
hun eigen namespace gebruiken.

De goedkeuringswaarde is een expliciete operationele omschakeling die pas na
afgeronde overgangscontroles mag worden vastgelegd; zij vervangt die controles
niet. In deze wijziging is geen activering uitgevoerd. De volledige R2-paperjob,
de gecontroleerde proefversieovergang en de dagelijkse keten blijven nog te
verifiëren. Automatische retentie en de overige workflowgroepen zijn eveneens
nog niet afgerond.
