# Centrale pipelinebediening in GitHub Actions

Open **Actions → Pipeline - centraal status en volgende batch → Run workflow** op `main`.

| Keuze | Gedrag |
| --- | --- |
| `status` (standaard) | Toont bronbots, featurebouw, parameter/meta/XGBoost, modelbeoordeling en paper. Start niets. |
| `next` | Controleert de actuele queue opnieuw. Start hoogstens één ontbrekende, reeds geplande bronbots, rekening houdend met waargenomen actieve bronruns. Start geen bot vóór zijn bestaande datatijd. |
| `selection_date` | Optionele UTC-selectiedag voor het overzicht. Startbediening is beperkt tot de actuele cyclus; historisch herstel blijft een aparte workflow. |

Als alle geplande bronruns afgerond zijn en de selectiedag gesloten is, kan `next` de featurebouw starten. Een bestaande featurebouw wordt niet opnieuw gestart. Mislukte bronruns vragen beoordeling; de bediening probeert ze niet automatisch opnieuw. Modellen, evaluatie en paper behouden hun bestaande vervolgtriggers en eigen invoercontroles.

Na afronding van elke beheerde bronworkflow activeert `workflow_run: completed` de centrale sturing. Die start de volgende toegelaten bron, alleen als er geen bronrun meer actief of wachtend is. De stuurworkflow zelf is geserialiseerd. Een afrondingsmelding betekent dus geen blinde start.

Als vangnet controleert de centrale cron **elk kwartier**, op minuut 07, 22, 37 en 52 (UTC). Hij begint daardoor ook vóór de ochtendbots en blijft tijdens de avond en nacht bijsturen. De oorspronkelijke datatijden van **29 bronworkflows** staan in `config/pipeline_sources.json`; hun eigen `schedule`-triggers zijn verwijderd. Een bot start pas na zijn datatijd en alleen als er geen actieve of wachtende beheerde bronruns zijn. Ook oude wachtrij-items buiten het normale datumvenster tellen mee. Handmatige starts kunnen dit maximum tijdelijk overschrijden.

De cron gebruikt `auto`: hij start ontbrekende bronnen voor het meest recente tijdslot. Een bestaande run (ook een mislukte) wordt niet automatisch herhaald. Een gemist tijdslot wordt na 12 uur niet alsnog gestart; bij meerdere dagelijkse slots wordt een oud slot niet als een nieuwe cyclus uitgevoerd. Ontbrekende dekking blijft zichtbaar in de featurecontrole en vraagt gericht herstel. EU- en NA-starts van Superbot krijgen expliciet hun regio, zodat een centrale start niet beide markten tegelijk uitvoert.

Featurebouw, modellen, evaluatie en paper behouden hun bestaande crons/vervolgtriggers en eigen invoercontroles. Andere workflows buiten deze 29 bronnen vallen buiten deze overname. De bestaande wachtrij wordt niet gewist of geannuleerd; oude runs houden hun vastgelegde code. Minder nieuwe bronstarts tegelijk moet de wachtrij beheersbaarder maken; de totale doorlooptijd en voltooiing vóór de ochtend zijn nog geen bewezen garantie.

Het overzicht staat in de run Summary; `pipeline_control.json` wordt als artifact bewaard. Een geslaagde stuurcontrole is geen bewijs van complete brondekking, correcte modeluitkomsten of Telegram-bezorging. De werkelijke feature-/modelcontroles blijven beslissend. De centrale workflow serialiseert haar bedieningsacties en leest de queue opnieuw vóór dispatch. Een mislukte of onzekere stuurcontrole pauzeert volgende automatische starts. Controleer de dispatch en voer daarna handmatig `status` uit: een geslaagde statuscontrole hervat de planning bij de volgende kwartiercontrole.

## Wachten vóór de exclusieve R2-schrijver

`refresh_sel_par` heeft nu een aparte `source-preflight`-job die alleen GitHub leest. Hij gebruikt geen databasecredentials, R2-runtime of `project-r2-writer`-slot. Een handmatig opgegeven wachttijd (standaard 120 minuten) vindt daar plaats. Geplande pogingen behouden hun bestaande gedrag zonder extra wachttijd: actieve bronruns blokkeren de poging.

Pas na een geslaagde preflight gaat `refresh-r2` de schrijfqueue in. De starttijd/selectiedag wordt doorgegeven en verandert niet door wachten over middernacht. Na het herstel voert de worker de volledige bestaande controle opnieuw uit, inclusief opgeslagen bronmanifests. De worker wacht daar niet opnieuw op actieve bronnen: hij stopt vóór wijzigingen als die nog actief blijken. Een preflight is dus geen vrijgavebewijs; zonder geslaagde featurebouw wordt geen featuremanifest gepubliceerd.

Deze wijziging voorkomt wachten op bronbots terwijl dezelfde bots de exclusieve schrijver nodig hebben. Reeds ingeplande runs gebruiken hun vastgelegde oude commit en veranderen niet achteraf. Een structurele capaciteitswinst voor de hele keten moet nog met nieuwe productie-uitvoeringen worden gemeten.

De tabellen `source_bot_cycles`, `source_bot_items` en `source_bot_attempts` bewaren de hervatbare bronverwerking. De planner leest voor startbeslissingen de GitHub-runstatus en herstelt daarvoor geen database. De duurzame bronmanifests blijven de controle voor featurevrijgave.
