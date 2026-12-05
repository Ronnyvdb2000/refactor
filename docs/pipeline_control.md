# Centrale pipelinebediening in GitHub Actions

Open **Actions → Pipeline - centraal status en volgende batch → Run workflow** op `main`.

| Keuze | Gedrag |
| --- | --- |
| `status` (standaard) | Toont bronbots, featurebouw, parameter/meta/XGBoost, modelbeoordeling en paper. Start niets. |
| `next` | Controleert de actuele queue opnieuw. Start hoogstens twee ontbrekende, reeds geplande bronbots, rekening houdend met waargenomen actieve bronruns. Start geen bot vóór zijn bestaande datatijd. |
| `selection_date` | Optionele UTC-selectiedag voor het overzicht. Startbediening is beperkt tot de actuele cyclus; historisch herstel blijft een aparte workflow. |

Als alle geplande bronruns afgerond zijn en de selectiedag gesloten is, kan `next` de featurebouw starten. Een bestaande featurebouw wordt niet opnieuw gestart. Mislukte bronruns vragen beoordeling; de bediening probeert ze niet automatisch opnieuw. Modellen, evaluatie en paper behouden hun bestaande vervolgtriggers en eigen invoercontroles.

Het avondoverzicht draait op werkdagen om **19:15 UTC**: **20:15 Belgische wintertijd**, 21:15 zomertijd. Dit is vóór de huidige eerste avondbots. Deze cron maakt alleen een statusrapport; hij start geen berekeningen. De losse botcrons blijven voorlopig actief. Het maximum van twee starts geldt daarom voor deze bediening, niet voor alle bots samen. Er is nog geen volledige automatische overname van de planning of garantie dat alles vóór een bepaald ochtenduur klaar is.

Het overzicht staat in de run Summary; `pipeline_control.json` wordt als artifact bewaard. Een geslaagde run is een operationele status, geen bewijs van complete brondekking, correcte modeluitkomsten of Telegram-bezorging. De werkelijke feature-/modelcontroles blijven beslissend. Er kan een korte race bestaan met een onafhankelijke cron tussen de laatste statuslezing en een dispatch; de centrale workflow serialiseert wel haar eigen bedieningsacties. Een onzekere dispatch wordt vastgelegd en niet automatisch herhaald.

## Wachten vóór de exclusieve R2-schrijver

`refresh_sel_par` heeft nu een aparte `source-preflight`-job die alleen GitHub leest. Hij gebruikt geen databasecredentials, R2-runtime of `project-r2-writer`-slot. Een handmatig opgegeven wachttijd (standaard 120 minuten) vindt daar plaats. Geplande pogingen behouden hun bestaande gedrag zonder extra wachttijd: actieve bronruns blokkeren de poging.

Pas na een geslaagde preflight gaat `refresh-r2` de schrijfqueue in. De starttijd/selectiedag wordt doorgegeven en verandert niet door wachten over middernacht. Na het herstel voert de worker de volledige bestaande controle opnieuw uit, inclusief opgeslagen bronmanifests. De worker wacht daar niet opnieuw op actieve bronnen: hij stopt vóór wijzigingen als die nog actief blijken. Een preflight is dus geen vrijgavebewijs; zonder geslaagde featurebouw wordt geen featuremanifest gepubliceerd.

Deze wijziging voorkomt wachten op bronbots terwijl dezelfde bots de exclusieve schrijver nodig hebben. Reeds ingeplande runs gebruiken hun vastgelegde oude commit en veranderen niet achteraf. Een structurele capaciteitswinst voor de hele keten moet nog met nieuwe productie-uitvoeringen worden gemeten.
