# Scoring koppelen aan de vrijgegeven invoerversie — STAB-003

De dagregistratie bewaakt of een model al gescoord heeft. Dat bewijst op zichzelf
niet dat die score bij een later opnieuw vrijgegeven featuremanifest hoort.
`maintenance.score_once` legt daarom bij elke nieuwe poging `feature_input` vast
in zowel de `running`- als de definitieve marker. Dit geldt voor Parameter,
Meta en XGBoost.

De vastlegging bevat de SHA-256-hash van het complete gevalideerde manifest,
selectiedag, bronrun, bronpoging en broncommit. Dezelfde locks en controle van de
exacte databasevrijgave blijven actief tijdens vergelijking en scoring.

| Eerdere marker | Uitkomst |
|---|---|
| Geen eerdere poging | Normale invoercontrole en scoring; beide markers bewaren de invoeridentiteit. |
| `completed` en exact dezelfde invoeridentiteit | `skipped_same_input`: geen nieuwe score of bezorging; de bestaande `*_already_scored=true`-uitvoer blijft beschikbaar. |
| `completed` met een andere manifestidentiteit | `blocked_input_changed`: expliciete weigering vóór modeluitvoering, zonder wijziging van de oude marker. |
| `completed` zonder volledige invoeridentiteit | `blocked_input_unverified`: herkomst is niet achteraf ingevuld op basis van de huidige vrijgave. |
| Onzekere eerdere poging | Bestaande bewaking voor handmatig herstel; geen automatische herhaling. |

Een andere manifesthash bewijst een andere **vrijgave**, niet automatisch andere
modelwaarden of een foutieve eerdere score. Ook een nieuwe bronrun of gewijzigde
manifesttijd kan een andere generatie betekenen. Gelijke aantallen geldige
rijen bewijzen geen gelijke waarden. Deze conservatieve controle staat daarom
geen automatische overname, heretikettering of herscoring toe.

De diagnose staat in `results/project_r2_daily_scoring_<model>.json`, inclusief
huidige invoeridentiteit en de bekende oorspronkelijke run/invoeridentiteit.
Deze naam valt onder het bestaande `project_r2_daily_*.json`-artifactpatroon van
de gedeelde R2-module; de Parameter-route bewaart de volledige results-map.
De diagnose wordt ook als gestructureerde logregel geschreven.

Bij een blokkade mislukt de scoringstap zichtbaar in plaats van een groene
herhaling als bewijs voor de nieuwe invoerversie te laten doorgaan. De normale
succesafhankelijkheid voorkomt daaropvolgende bezorging. Er wordt geen
`already_scored`-succesuitvoer geschreven voor gewijzigde of onbevestigde invoer.
Legacy-markers zonder de nieuwe velden kunnen daardoor bij herhaling blokkeren.
Dat is een expliciete bewijsgrens, geen toestemming om de marker te verwijderen.
Nieuwe normale scoring op een nieuwe selectiedag krijgt de vastlegging vanzelf.

Er is geen force-optie, automatische legacy-migratie of nieuwe retryroute.
De bestaande expliciet gecontroleerde Meta-invoerherstelroute blijft beperkt tot
bewezen mislukte invoerpogingen; zij omzeilt geen voltooide dagregistratie.

Tests controleren de drie modellen, gelijke/heruitgegeven/ongekende invoer,
ongewijzigde markers bij weigering, beide vastgelegde pogingstatussen, behoud
van notificatie-uitvoer en de twee echte vrijgavemanifests uit de nulmeting.
De productiebevinding blijft `implemented_pending_production` tot de nieuwe
rapportage en grensgevallen na samenvoegen zijn waargenomen. Bronvolledigheid,
Yahoo-beperkingen en het V1-prijsgat worden hiermee niet opgelost.

`completed` blijft de uitvoeringsstatus van de scoringsmodule. Het bewijst op
zichzelf niet dat nieuwe geldige voorspellingen zijn gearchiveerd. Archiefinhoud
en de V4-instapcontrole blijven afzonderlijk nodig voor ketenacceptatie.
