# Modelselecties via Telegram

Stuur `/modellen` of druk op **Overzicht modellen**. Het antwoord bevat per model en horizon de opgeslagen selectie. Modelknoppen geven de rang, modelspecifieke score en, waar opgeslagen, de oorspronkelijke strat. Strats leveren modelinvoer; hun kandidaten worden niet als modelselectie gepresenteerd.

Het overzicht groepeert de horizons van hetzelfde model, zodat dezelfde workflowstatus niet vijf keer wordt herhaald. Elke modelgroep onderscheidt de laatste modelworkflowpoging met datum en status van de selectiedatum. De export haalt ook de jobs van die poging op: een mislukte invoercontrole of volledig overgeslagen poging wordt expliciet vermeld als niet gestart. Alleen een daadwerkelijk gestarte modeljob krijgt een eigen starttijd; dat tijdstip bewijst nog niet dat de modelcode na de installatie- en voorbereidingsstappen heeft gedraaid. De modeldetails tonen daarnaast wanneer de opgeslagen selectie werd geregistreerd. Daarnaast staan het tijdstip waarop het rapport werd ververst en het tijdstip van je verzoek. Een mislukte nieuwe run verandert de oude selectiedatum niet. Tijden worden weergegeven in Europe/Brussels. Een rapport dat meer dan twee uur niet is ververst krijgt een expliciete waarschuwing dat het opgeslagen uitvoer betreft.

Het verzoek traint of scoort niets. De exporter leest bestaande prospective picks uit `ml_runs`/`ml_scores` en kiest per model, horizon en target de nieuwste selectiedatum. Backtests en expliciete historische scoringsruns vallen buiten dit overzicht. Parametermodel en XGBoost V3 gebruiken hun opgeslagen picked-vlaggen. Het Meta-model exporteert voortaan precies zijn daadwerkelijk gekozen top tien bij een succesvolle live scoring; bestaande historische Meta-rijen worden niet achteraf als live selectie aangemerkt. Andere geregistreerde modellen zonder bevestigde live uitvoer blijven zichtbaar met ontbrekende selectie. Een ontbrekende selectie betekent niet dat het model geen kandidaten vond.

De laatste workflowpoging komt per modelworkflow uit GitHub Actions, inclusief mislukte of overgeslagen pogingen. Dit is geen bewijs dat tijdens die poging nieuwe scores zijn gemaakt. Scores van verschillende modellen zijn niet rechtstreeks vergelijkbaar.

## Activatie

De code aansluiten is een afzonderlijke operationele stap; het commando werkt pas na onderstaande configuratie en een echte Telegram-controle.

1. Maak een aparte private R2-bucket `refactor-telegram-reports`. Gebruik hiervoor nooit de bucket met projectdatabaseback-ups. Maak een publisher-token met uitsluitend toegang tot de rapportbucket en stel GitHub-secrets `TELEGRAM_REPORTS_BUCKET`, `TELEGRAM_REPORTS_ACCESS_KEY_ID` en `TELEGRAM_REPORTS_SECRET_ACCESS_KEY` in. De exporter gebruikt daarnaast de bestaande project-R2-secrets om de database te lezen.
2. Deploy de Worker met `telegram/wrangler.toml`. De `REPORTS`-binding verwijst uitsluitend naar de rapportbucket. Zet Worker-secrets `WEBHOOK_SECRET` (32 tot 256 tekens uit letters, cijfers, underscore of koppelteken) en `TELEGRAM_CHAT_ID` (de toegestane private eigenaar-chat). De Worker krijgt geen bot-token of projectdatabasecredentials. Groepschats en andere chats krijgen geen rapportdata.
3. Stel GitHub-secrets `TELEGRAM_WEBHOOK_SECRET` op dezelfde geheime waarde en `TELEGRAM_MODELS_WEBHOOK_URL` op de HTTPS-URL van de Worker in. De registratie gebruikt de bestaande `TELEGRAM_TOKEN`. Deel geheime waarden niet in chat of logs.
4. Start **Modelselecties voor Telegram** handmatig en controleer de export en datums. Daarna draait deze elk uur en na de drie geregistreerde live modelworkflows. Bij exportfouten blijft het bestaande rapport staan; de leeftijd blijft zichtbaar.
5. Start **Telegram modelontvanger activeren**. Deze workflow registreert de webhook en controleert de URL. Een bestaande andere webhook wordt niet vervangen: beoordeel eerst welke botfuncties daarvan afhangen.
6. Stuur in de toegestane private Telegram-chat `/modellen`, controleer de modelknoppen en vergelijk de selecties en datums met de opgeslagen uitvoer. Registratie alleen bewijst nog geen aflevering.

De ontvanger antwoordt rechtstreeks op Telegram-webhooks. De exporter verstuurt geen ongevraagde berichten. Lange antwoorden worden zichtbaar ingekort; modelknoppen bieden de details. Ook een lang modeldetail kan worden ingekort. De Worker kan via zijn binding toegang tot de rapportbucket krijgen, maar heeft geen binding naar de projectbucket. Verwijder bij uitschakelen de webhook en de rapportcredentials en deployment afzonderlijk; verwijder geen projectback-ups.

## Onderzoek blokkering op 20 december 2026

De featurebouw [50638355494](https://github.com/Ronnyvdb2000/refactor/actions/runs/50638355494) stopte vóór de R2-wachtrij wegens de geannuleerde Volatiele Dip-Scan [50479384759](https://github.com/Ronnyvdb2000/refactor/actions/runs/50479384759). In die scan eindigde de R2-job na 90 minuten bij batch 239 van 280. De scanner heeft intern een budget van 225 minuten, terwijl de gewone backend-job 240 minuten toestaat. De R2-job krijgt dezelfde grens van 240 minuten; er blijft een interne stop en marge voor databaseherstel en checkpoint.

LightGBM, CatBoost en XGBoost V4 faalden vervolgens in hun invoercontrole, voordat een modeljob werd gestart. Parametermodel, Meta-productie en XGBoost-scoring werden door hun conditie overgeslagen wegens die mislukte featurebouw. Deze correctie maakt de afgebroken bronrun niet achteraf volledig en verandert geen selectie van 16 december in een nieuwe selectie.

Na samenvoegen is een nieuwe bronrun op de bijgewerkte main-code nodig, gevolgd door een geldige featurebouw. Een herhaling van de oude GitHub-run gebruikt diens oorspronkelijke code en dus de oude tijdslimiet. Houd de actuele peildatum en broncontroles intact; geef een vandaag uitgevoerde scan geen historische beschikbaarheidsdatum. Controleer bron- en featurebouwresultaten voordat modelherstel als voltooid wordt beschouwd.

Voor de nieuwe woorden en foutredenen moet ook de bestaande Cloudflare Worker opnieuw worden gedeployd met de actuele `telegram/worker.mjs`. De bucketbinding, URL en secrets blijven hetzelfde. Een GitHub-merge werkt een handmatig gedeployde Worker niet automatisch bij.

## Automatisch scanherstel

De centrale pipelinecontroller kan de expliciet toegelaten Volatiele Dip-Scan na een mislukte of verlopen uitvoering opnieuw starten. Dit is een nieuwe workflowdispatch op de actuele `main`, met de gecorrigeerde tijdslimiet. De controller controleert alle actieve/wachtende bronnen opnieuw vlak voor dispatch en start geen tweede scan naast een bestaande bronrun.

Het beleid in `config/pipeline_policy.json` staat maximaal twee herstelpogingen toe binnen 48 uur na de oorspronkelijke run, met minimaal 15 minuten rust na de laatste poging. Ook handmatige reruns tellen mee voor dat budget. Uitputting blijft zichtbaar. Een geannuleerde herstelrun stopt verdere automatische pogingen. De geannuleerde oorspronkelijke run `50479384759` is expliciet voor herstel toegelaten; andere handmatige annuleringen worden niet automatisch ongedaan gemaakt.

Elke herstelrun heet `Pipeline recovery | <oorspronkelijke run>:<poging> | …`. De controller geeft geen oud `pipeline_slot` mee. De oorspronkelijke historische blokkade blijft zichtbaar; een nieuwe scan bevat de feitelijke, actuele waarnemingen. Featurebouw volgt pas bij de gesloten werkelijke datadag en blijft duurzame bronmanifests en vrijgave controleren. Alleen een geslaagde workflow geeft geen toestemming om onvolledige data vrij te geven.

De bestaande Telegram-pipelinemeldingen melden een bevestigde start, geslaagd herstel en een blijvende blokkade, met gededupliceerde ontvangstregistratie. Een geslaagde bronherstelrun is geen bewijs dat alle modeltraining of scoring is voltooid. Dit herstel geldt niet automatisch voor alle workflows: bijvoorbeeld de afzonderlijk vastgestelde Munger-fout `MRA observation identities differ` en het Combi-conflict op bestaande selecties vragen eigen onderzoek. Die gegevenscontroles worden niet overgeslagen en beide workflows worden niet door deze scanrepair herhaald.

## Nachtelijke featurestart van 21 december 2026

De Dip-Scan-herstelrun `50674209740` slaagde op 20 december om 22:38 Belgische tijd. De centrale controller probeerde op 21 december om 03:44 Belgische tijd een nieuwe featurebouw te starten (run `50716354130`). GitHub weigerde die aanroep met HTTP 422: `Invalid value for input 'source_wait_minutes'`. Er was dus geen nieuwe featurebouw; Meta-run `50704259876` van 01:57 mislukte eerder op de oude mislukte invoer, vóór training/scoring.

De controller verstuurt de numerieke workflow-dispatch-invoer voortaan als tekst (`"120"`), terwijl de boolean `force` een boolean blijft. Een regressietest leest het echte YAML-invoerschema en controleert het verzonden JSON-verzoek. De bron- en featurecontroles blijven actief.

Na deze codecorrectie moet de sturing één keer worden hervat: start **A A Pipeline - centraal status en volgende batch** op `main` eerst met actie **status** en wacht op succes; start daarna actie **next**, zonder historische selectiedatum. Dit heft de bestaande stop na de mislukte controllerpoging op via de normale statuscontrole. Een nieuwe `refresh_sel_par`-run en zijn featuremanifest moeten daadwerkelijk slagen voordat modelherstel bevestigd kan worden. De scanner hoeft hiervoor niet opnieuw te draaien. GitHub-dispatchacceptatie is nog geen geslaagde featurebouw en ook geen modelacceptatie.


## Yahoo-blokkade tijdens voorbereiding op 21 december

De herstart via status/next werkte: featurebuilds `50731780010` en `50739979876` bereikten beide een geslaagde broncontrole. De daaropvolgende voorbereiding faalde op Yahoo-limieten, waaronder `Too Many Requests` en `Fundamentals providerstop`. De 2237 selectieoverdrachten in de logs gebeurden in de tijdelijke voorbereidingsdatabase; zij bewijzen geen nieuwe gepubliceerde featurebouw.

De productievoorbereiding gebruikt nu standaard één worker. Een gedeeld retrybudget staat maximaal drie providerpauzes toe (60, 180 en 600 seconden) voor de hele voorbereiding, inclusief de benchmark. Eerst worden alle al gestarte aanvragen uit de huidige batch afgehandeld. Alleen geweigerde tickers worden opnieuw geprobeerd, daarna serieel. Geslaagde tickerbestanden en hun oorspronkelijke waarnemingstijden blijven tijdens dezelfde run behouden. Een nieuwe GitHub-workflowrun heeft hiermee nog geen cache van de vorige run; dit is hervatten binnen de lopende voorbereiding.

Bij uitgeput budget blijft de voorbereiding mislukt, ontbreekt het complete manifest en mag de writer niet starten. Er wordt geen Yahoo-fout omgezet in verzonnen, oudere of volledig verklaarde invoer. De tests controleren het globale budget, uitblijven van een manifest bij aanhoudende limieten en het verbod op nieuwe batches vóór de providerpauze. Yahoo kan ook na deze pauzes blijven weigeren; een geslaagde productierun blijft noodzakelijk voor acceptatie.

Telegram toont scores met maximaal vier decimalen zonder de opgeslagen score te wijzigen. Een onbekende horizon wordt weggelaten in plaats van `onbekendd`. Zonder bevestigde selectie ontbreken lege versie-/datum-/scorevelden. De rapportage blijft opgeslagen uitvoer; verversing van de weergave is geen nieuwe modelberekening. Deze weergavewijzigingen vragen een eenmalige deployment van de actuele `telegram/worker.mjs` in de bestaande Cloudflare Worker; URL, binding en secrets blijven gelijk.

## Hoogland-tijdslot over middernacht op 22 december

De geslaagde featurebouw `50863455698` en de nieuwe live selecties van Parametermodel, XGBoost V3 en Meta op 21 december bewijzen deelherstel. Zij bewijzen geen volledige bron- of modelacceptatie voor de volgende dag.

Hoogland-run `50948503408` faalde op 22 december vóór providerverzoeken: `Hoogland source slot belongs to another UTC day`. De sturing liet een tijdslot nog twaalf uur na het geplande moment toe, terwijl deze native voorbereidingsroute alleen dezelfde UTC-dag accepteert. De sturing begrenst uitsluitend deze Hoogland-bron nu op de eerstvolgende UTC-middernacht. Automatische planning én expliciete historische herstart slaan zo'n oud tijdslot over. Andere brondeadlines blijven gelijk. Een vóór middernacht al gequeue-de job kan nog steeds later starten; de native dagcontrole blijft dan terecht blokkeren. Actieve/gequeue-de bronnen blijven dubbele starts voorkomen.

De MR ORB-melding betreft het gemiste tijdslot van 21 december om 10:00 UTC. De latere geslaagde bronrun `50915645300` droeg expliciet het andere tijdslot van 15:30 UTC en bewijst geen herstel van het ontbrekende ochtendmoment. Meta walk-forward `50963126616` blokkeerde op `Featurebouw is ouder dan de geplande modeldag`; die versheidscontrole blijft intact. Nieuwe geldige brondekking en feature-invoer blijven nodig voordat het betreffende modelwerk kan doorgaan.

De groene trainings-/evaluatieworkflows van LightGBM V2, CatBoost en XGBoost V4 geven nog geen bevestigde live selectie in dit overzicht. Hun status mag dus niet als volledige acceptatie van alle modellen of als nieuw koopadvies worden gelezen. Er worden geen onderzoeksselecties als live uitvoer gepresenteerd.
