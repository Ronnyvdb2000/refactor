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
