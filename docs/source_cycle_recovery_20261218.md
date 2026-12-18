# Broncyclus: diagnose en eerste correcties — 18 december 2026

Basis: `6134302` (na PR #139). Dit vervolg behandelt twee aangetoonde
knelpunten. Het herstelt de ontbrekende historische bronnen niet en verklaart
Yahoo niet weer beschikbaar. Een complete actuele productieketen blijft te bewijzen.

De [bewijsregistratie](source_cycle_evidence_20261218.json) bewaart de run-ID’s, nulmeting en gereproduceerde ontbrekende tijdslots.

## Primaire waarnemingen

| Controle | Bewijs | Bevinding |
| --- | --- | --- |
| CAN SLIM, laatste poging | [Run 50211625581, job 154916827107](https://github.com/Ronnyvdb2000/refactor/actions/runs/50211625581/job/154916827107) | Poging 2 is geslaagd. De log eindigt op 18 december om 05:49 UTC met `Klaar.`; geen grond om het eerdere onvolledige rapport als laatste toestand te presenteren. Dit verklaart de eerdere fouten niet met terugwerkende kracht. |
| CAN SLIM, schrijfbezetting | Dezelfde job, `Project R2 writer timing` | Lease 2449,122 s; herstel 114,207 s; applicatie 2334,915 s. Applicatietijd omvat zowel Yahoo-/rekenwerk als opslag; dit is geen meting van uitsluitend scantijd. |
| Hoogland dagelijks | [Run 50145440434, rapportjob 154636725630](https://github.com/Ronnyvdb2000/refactor/actions/runs/50145440434/job/154636725630) | Definitieve fout: `FMX: Yahoo-limiet blijft na één pauze/herpoging; verdere aanvragen gestopt`. De publicatiejob was geslaagd; de bronrun als geheel faalde terecht door de onvolledige scan. |
| Featurevrijgave | [Run 50259928455, preflight 155015838760](https://github.com/Ronnyvdb2000/refactor/actions/runs/50259928455/job/155015838760) | Selectiedag 17 december: 14 ontbrekende starts, één mislukte bron, nul actieve bronnen; de R2-schrijfplek is niet aangevraagd. |
| Broncontroller | [Run 50283513615](https://github.com/Ronnyvdb2000/refactor/actions/runs/50283513615) | De duurzame full-cycli van Hoogland en beurssignalen staan voltooid sinds 30 november. Dat is geen herstelbewijs voor de dagelijkse Hoogland-run van 17 december. |

Er zijn 145 main-runs vanaf 17 december opgehaald, gepagineerd met 100 en 45
resultaten (de volgende pagina is leeg). Een reproductie van de planner op
18 december 11:17:30 UTC, met alleen toen al aangemaakte runs, laat dezelfde
14 ontbrekende starts en één mislukte bron voor 17 december zien. Tegelijk kiest
de automatische planner de ochtendbron van 18 december als volgende stap.
Dat is een reproductie met de huidige code en de opgehaalde runmetadata, geen
achteraf gewijzigd productierapport.

## Correctie 1: verlopen bronstarts blijven zichtbaar

`automatic_plan` sloeg slots ouder dan `slot_deadline_hours=12` over. Deze
uitvoeringstermijn blijft behouden: een latere scan wordt niet als historische
waarneming gestart. Nieuw is de expliciete lijst `expired_slots`, ook wanneer
een andere bron actief is of een nieuwe start wordt gekozen. Elke rij bevat
workflow, tijdslot, deadline, toestand en zo nodig het mislukte run-ID.

Het rapport toont daarnaast `closed_cycle_status` voor de vorige afgesloten
UTC-dag. Daardoor verdwijnt de blokkade van gisteren niet uit beeld wanneer de
planner vandaag verdergaat. Samenvatting en de bestaande waarschuwingsroute
vermelden verlopen starts. De ontvangstregistratie voorkomt herhaalde meldingen
voor hetzelfde tijdslot. De lokale tests versturen geen berichten.

De nieuwe velden zijn diagnoses, geen vrijgavebewijzen. De bestaande
bron-/featurecontroles en beperking op automatische herstarts blijven van kracht.

## Correctie 2: CAN SLIM voorbereiden buiten de schrijfplek

De R2-route gebruikt nu hetzelfde prepare/publiceer/rapporteer-protocol als
Hoogland dagelijks, beurssignalen dagelijks en MR ORB:

1. `prepare-source-r2` downloadt gegevens, berekent signalen en verzamelt
   selecties en berichten buiten R2, in de gedeelde Yahoo-lane. Er zijn geen
   database- of bezorgcredentials nodig; `capture-only` is uitsluitend een
   lokaal herkenningsteken om het bestaande eindrapport te verzamelen.
2. `bot-00cs-r2` controleert opnieuw dag, leeftijd (maximaal 90 minuten vanaf
   het begin van de voorbereiding), code/run/poging, configuratie, universum en
   uitsluitingen. Alleen de begrensde publicatie houdt de R2-schrijfplek bezet.
   Bestaande afwijkende selecties blokkeren de gehele transactie.
3. `report-source-r2` bezorgt uitsluitend na een bijpassende duurzame ontvangst.
   Alleen deze job heeft bezorgcredentials. Een onvolledige scan blijft als fout
   eindigen, ook wanneer geldige gedeeltelijke selecties zijn opgeslagen.

De CAN SLIM-score-, selectie- en backtestregels veranderen niet. De engine
accepteert injecteerbare opslag- en bezorgfuncties; de gewone live-aanroep behoudt
haar bestaande defaults. Het adapterplafond is een veiligheidsgrens van 20.000
rijen, geen nieuwe topselectie of truncatie. Overschrijding blokkeert publicatie.
Voorbereiding die over middernacht loopt of te oud wordt, wordt geweigerd.
Automatische failed-jobs-herhalingen zijn ook voor deze route uitgesloten omdat
artifacts aan een concrete poging gebonden zijn. Berichten worden als tekst
bezorgd; de eindstatus blijft behouden zonder Markdown-interpretatie.

De eerdere lease van bijna 41 minuten is de nulmeting. De volgende normale run
moet voorbereiding, publicatie en rapportage afzonderlijk meten. Er wordt geen
besparingspercentage of nieuwe maximale ketenduur uit deze codewijziging afgeleid.

## Grenzen en eerstvolgende acceptatie

De Hoogland-providerlimiet blijft onopgelost. De bestaande gecontroleerde stop,
herpogingsgrens en bescherming van gepubliceerde selecties blijven behouden.
Een verse scan over bestaande dagselecties heen starten is geen veilige hervatting.
Een verder herstelontwerp moet eerst aantonen hoe bewaarde analyses,
waarnemingstijden, cooldown en definitieve publicatie samen hervat kunnen worden.

Na samenvoegen: controleer één normale CAN SLIM-run en de volgende afgesloten
broncyclus. Verbind daarna precies de vrijgegeven featuregeneratie met nieuwe
scores en een eerste geldige V4-paperbeslissing. De ontbrekende historische
momenten van 17 december blijven afzonderlijk vastgelegd. Er zijn tijdens deze
wijziging geen productiescans, retries, dagmarkerwijzigingen of berichten gestart.

## Validatie van deze wijziging

De volledige offline testset op de gewijzigde code slaagt: **2468 passed,
89 skipped**, Python 3.12. De nieuwe en bestaande regressies controleren dat
voorbereiding geen database- of bezorgfuncties aanroept, dat een providerfout
onvolledig blijft en dat oude verlopen starts niet door een succesvolle run van
een andere dag verdwijnen. De workflowaudit meldt nul fouten en waarschuwingen;
YAML/shellcontrole, compilatie en `git diff --check` slagen.

De echte PostgreSQL-17-opslagproeven vereisen de daarvoor bestemde lokale
service en zijn hier overgeslagen. De bestaande R2-opslagworkflow voert die
proeven in CI uit, nu ook voor de CAN SLIM-publicatieroute. CI en een nieuwe
normale productierun moeten apart worden beoordeeld.
