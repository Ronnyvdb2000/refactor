# Automatische modeltraining na featurebouw

De vier onderstaande modelworkflows volgen de afronding van
`sel_par - dagelijkse onderzoekstabel` op `main`, naast hun bestaande cron en
handmatige bediening. De frequentie en standaardmodelinstellingen blijven gelijk.

| Workflow | Automatische frequentie | Toelatingsgrens (UTC) |
| --- | --- | --- |
| XGBoost V3-hertraining | Dagelijks | 23:00 |
| XGBoost V4-training | Wekelijks | Zondag 04:00 |
| Meta-model walk-forward | Maandag t/m vrijdag | 22:30 |
| Meta-labelingclassifier | Wekelijks | Zondag 05:00 |

Een featurebouw die na de geplande tijd eindigt kan de nog ontbrekende
modeluitvoering alsnog activeren. Een mislukte of ongeldige featurebouw geeft
geen toegang tot de modeljob. Een latere featurebouw kan opnieuw proberen.
De bestaande cron blijft een vangnet en opent de volgende dag/week; een
volgende featurebouw kan daarna opnieuw voortgang maken. Dit is geen doorlopende
herstartlus bij technische modelfouten: een volgende bronafronding, cron of
expliciete handmatige start is de aanleiding.

## Beslissen vóór de schrijfqueue

De afzonderlijke `feature-preflight`-job gebruikt alleen GitHub en heeft geen
R2- of databasecredentials. Hij controleert eerst of al een automatische
modeljob is geslaagd binnen de actuele periode. Een workflow met alleen
overslagen modeljobs telt niet als uitvoering. De volledige workflow is
geordend via één vaste concurrencygroep, zodat de controle en modeluitvoering
van verschillende triggers elkaar niet inhalen.

Daarna controleert de job het vertrouwde featuremanifest. Runnummer, poging en
broncommit worden via de backendjob aan beide modelroutes doorgegeven. Binnen
de voorbereide database blijft de bestaande bindende manifest-/vrijgavecontrole
actief. Een gewijzigde bronpoging of gewijzigde invoer mag niet ongemerkt worden
gebruikt. Er wordt niet teruggevallen op een oudere geslaagde featurebouw.

Voor dagelijkse en werkdaguitvoering moet de selectiepeildatum overeenkomen met
de laatst toegelaten modeldag. Voorbeeld: een featurebouw met peildatum maandag
die dinsdag om 00:36 eindigt kan de maandagtraining alsnog starten. Te oude
invoer blijft geblokkeerd. Invoer voor een nieuwere dag wordt niet gebruikt om
een gemiste oudere dag op te vullen; zij wacht op haar eigen toelatingsgrens.
In het weekend blijft vrijdag de laatste werkdag voor walk-forward. Er wordt
geen historische modelachterstand met nieuwe gegevens nagerekend.

## Meldingen en vervolgstappen

Een blokkade of technische fout bereikt de aparte Telegram-foutmelding buiten
de schrijfqueue. Onbevestigde bezorging blijft zichtbaar als fout in Actions.
Bij een handmatige classifierproef blijft `geen_notify=true` ook voor deze
foutmelding gelden. Bestaande rapporten, modelkwaliteitscontroles en
publicatievoorwaarden blijven actief.

Een overgeslagen meta-labelingclassifier start geen extra modelbeoordeling.
Dat voorkomt dat de nieuwe dagelijkse bronafrondingen alsnog onnodig een
R2-database herstellen. LightGBM en CatBoost gebruiken dezelfde controle voor
hun wekelijkse vervolguitvoering.

## Handmatig uitvoeren en beperkingen

Alle bestaande handmatige invoervelden blijven beschikbaar. Handmatige proeven
en de bestaande code-pushtrigger van V4 mogen de frequentiecontrole omzeilen;
de feature- en databasecontroles blijven vereist. Handmatige proeven tellen
niet als automatische uitvoering, omdat hun horizon of instellingen kunnen
afwijken. Succesvolle code-pushuitvoeringen kunnen de lopende periode wel
voldoen als hun start binnen die periode valt.

De frequentiecontrole leest bewaarde GitHub-run- en jobhistorie. Verwijdering van
die historie kan een nieuwe uitvoering toelaten. `WAIT_DATA`, `HOLD` en een
geslaagde job moeten afzonderlijk worden beoordeeld: een technisch afgeronde
modelrun bewijst geen geschikt model of voorspellende meerwaarde. Deze
wijziging levert op zichzelf geen nieuw productie- of Telegram-bezorgbewijs.

## Herstel bij ontbrekende featuredag (22 december 2026)

De productie van features publiceert uitsluitend gisteren volgens UTC. De
avondgrens van dagelijkse/werkdagmodellen opent de modelperiode, maar is geen
belofte dat dezelfde dag al als feature-invoer beschikbaar is. Vóór de UTC-dag
is afgesloten wacht de gedeelde preflight daarom zonder modeluitvoering. Een
passende latere featureafronding activeert opnieuw de nog niet voldane periode.
Na middernacht blijft een te oude cutoff een zichtbare blokkade. De fout noemt
nu de vereiste datum, werkelijke cutoff, aanmaaktijd, bronrun en poging. Een
ongeldig manifest of technische modelfout wordt niet tot wachten omgezet.

De centrale sturing blijft ook 's avonds de gesloten dag beoordelen. Tijdkritische
bronstarts voor de huidige dag behouden dan voorrang; zodra er geen bronstart
gereed is, kan gisteren nog naar de featurebouw worden doorgegeven. De bestaande
limiet op herstelpogingen, minimaal vijftien minuten tussen featureherpogingen,
broncontroles en bescherming tegen dubbele actieve
runs blijven gelden. Een historisch herstartverzoek mag geen live-featurebouw
starten alsof die een andere dag dan UTC-gisteren herstelt.

Het stuurverslag bevat de toestand van de featureketen en de bijbehorende
bronblokkades. Na 03:00 UTC geeft ontbrekende brondekking een gededupliceerde
Telegram-waarschuwing; uitgeputte of gestopte featurebouw wordt meteen gemeld.
De afronding van featurebouw en de zes gekoppelde modelworkflows wekt ook de
sturing. Een succesvolle featureworkflow heet uitdrukkelijk
`completed_unverified`: passend manifest, uitgevoerde modellen en actuele
selecties vereisen nog eigen bewijs. Onderzoeksresultaten `HOLD`/`WAIT_DATA` en
verlopen historische bronstarts worden hiermee niet vrijgegeven of hersteld.

Validatie van deze wijziging bewijst de besturingslogica. Operationele acceptatie
vereist daarnaast een nieuwe volledige keten op `main` met passende brondata,
featuremanifest, modeljob en rapport. Bestaande mislukte runs veranderen niet.

## Bevestigde bronblokkades van 22 december 2026

De featurebouwen `51023394051` en `51102085866` faalden al in
`source-preflight`: 13 ontbrekende bronstarts voor 21 december en de mislukte
Hoogland-run. Er werd geen R2-schrijfplek aangevraagd. De daaropvolgende vier
XGBoost V3-/meta-walk-forwardmeldingen waren daardoor geen vier nieuwe
modelfouten. De zes gekoppelde modelpreflights worden voortaan alleen door een
**geslaagde** featureafronding toegelaten. Een mislukte featurebouw blijft rood;
het model wordt overgeslagen en telt niet als uitgevoerde training. Handmatige
en bestaande pushstarts behouden hun eigen manifestcontroles. Ongeldige invoer
na een geslaagde featureworkflow blijft een fout.

Een na middernacht afgeronde, centraal getagde mislukking van gisteren blijft
bij de historische cyclus horen. Zij wordt niet nog eens als mislukking van de
nieuwe selectiedag meegerekend. Ontbrekende huidige starts blijven ontbreken;
actieve bronnen blijven de vrijgave blokkeren en ongetagde mislukkingen worden
niet zonder bewijs aan een andere cyclus toegeschreven.

MR ORB liep tegen een tweede, onafhankelijke fout aan: de ochtendpublicatie van
`PAG.L` in run `51037802693` bevatte koers 736,5 en signaaltijd 10:30 UTC. De
middagscan `51106920728` bevatte koers 734,0 en signaaltijd 16:00 UTC. De gewone
`db_logger` bewaart de eerste waarneming per ticker/dag/strategie/beurs; de
voorbereide route brak daarentegen de volledige middagpublicatie af.

Alleen MR ORB gebruikt daarom expliciet dezelfde eerste-waarnemingafspraak als
zijn gewone opslagroute. De bestaande koers en parameters blijven intact;
nieuwe tickers uit de latere scan mogen worden toegevoegd. Latere waarnemingen
vervangen geen historische dagselectie. De huidige scanadviezen en opgeslagen
dagselecties worden in rapport en bezorgde meldingen onderscheiden, met aantallen
nieuw/hersteld, behouden en gewijzigde waarnemingen die niet zijn overschreven.
De oorspronkelijke voorbereidingsbestanden blijven de waarnemingen vastleggen.
Andere voorbereide bronnen blijven bij afwijkende bestaande snapshots afbreken.

De regressiefixture `tests/fixtures/mr_orb_same_day_observations.json` bevat beide
geverifieerde PAG.L-waarnemingen. De PostgreSQL/R2-test publiceert eerst de ochtend,
daarna een gewijzigde middagwaarneming plus een nieuwe ticker, herstelt vanuit het
journal en controleert dat de ochtendkoers en parameters exact behouden zijn.

Dit herstelt de genoemde codeproblemen; het vult de gemiste brondata van
21 december niet aan. Een oude mislukte voorbereidingspoging mag niet met nieuwe
code worden herhaald alsof het dezelfde scan is. Herstel van een actuele bron
vereist een nieuwe voorbereiding op `main`, binnen de geldige brondag en
leeftijdsgrenzen. Productieacceptatie blijft afhankelijk van werkelijk
gepubliceerde bronnen, een passend featuremanifest, uitgevoerde modeljobs en
een vernieuwd rapport. Tests en overgeslagen jobs zijn daarvoor geen vervanging.

De merge met aangepaste V4-workflow startte ook de bestaande code-pushroute
(`51137083993`). Die route ontving geen featureafronding, maar koos de laatste
mislukte bouw en meldde daardoor opnieuw een modelblokkade. Een codepush wacht
nu expliciet wanneer de resolver een **vertrouwde, afgeronde maar mislukte**
featurebouw vaststelt. Er start geen model en de modelperiode wordt niet als
uitgevoerd beschouwd. Alleen deze bevestigde beschikbaarheidstoestand wordt
onderscheiden; verkeerde repository, branch, workflow, onbekend eindresultaat,
beschadigd manifest en handmatige invoercontrole blijven fouten. Er wordt niet
teruggevallen op oudere invoer en geen modelkwaliteitsgrens versoepeld.
