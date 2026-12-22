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
