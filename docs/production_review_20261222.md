# Productiecontrole — 22 december 2026

Gecontroleerde hoofdversie: `843ce391c5f5514e798de8ae4d3260f2d1284523`.
Dit is een gerichte bron–feature–modelcontrole, geen verklaring dat ieder script
foutloos is. De volledige keten blijft **niet geaccepteerd**.

## Bevestigde toestand

| Onderdeel | Uitvoering en feitelijke uitkomst |
| --- | --- |
| Repository-CI | [51139620505](https://github.com/Ronnyvdb2000/refactor/actions/runs/51139620505): geslaagd, inclusief volledige offline testsuite. |
| Featurebouw voor 21 december | [51102085866](https://github.com/Ronnyvdb2000/refactor/actions/runs/51102085866/job/157799790055): preflight geblokkeerd; 13 ontbrekende bronmomenten, geen actieve bron, Hoogland-run 50948503408 mislukt. Geen featurepublicatie. |
| XGBoost V4 na #153 | [51139620514](https://github.com/Ronnyvdb2000/refactor/actions/runs/51139620514/job/157931556720): workflow groen, training overgeslagen wegens mislukte featurebouw. Dit is geen getraind of gepubliceerd nieuw model. |
| MR ORB na #152 | [51137491188](https://github.com/Ronnyvdb2000/refactor/actions/runs/51137491188): voorbereiding, publicatie, rapportage en expliciete centrale opvolging geslaagd. Publicatie: 171 rijen; `scan_complete=false`. |
| Centrale avondstart | [51163011177](https://github.com/Ronnyvdb2000/refactor/actions/runs/51163011177): handmatige gecontroleerde `next` geslaagd; startte [Hoogland 51163124102](https://github.com/Ronnyvdb2000/refactor/actions/runs/51163124102) voor het tijdslot van 22 december. Hoogland pauzeerde later bij Yahoo; zie hieronder. |

De MR ORB-voorbereiding meldt 1014 unieke tickers, 584 geanalyseerd, 313 buiten
sessie en 117 ontbrekende/onbruikbare gegevens, zonder verwerkingsfouten. Een
ontbrekende openingscandle wordt terecht niet door een latere candle vervangen.
De groene run is dus geen bewijs van volledige tickerdekking.

De MR ORB-writer rapporteert een lease van **168,405 s**, herstel **138,654 s**
en applicatie **29,751 s**; de publicatie zelf duurde **5,006 s**. Voorbereiding
(157,491 s) en rapportage liepen in afzonderlijke jobs buiten de writer. Dit
bevestigt de uitvoering van de slotsplitsing (STAB-007); het bewijst geen
besparingspercentage tegenover een anders belaste eerdere run.

De laatste automatisch gestarte controller in de gecontroleerde inventaris
was van 18:44 UTC, vóór de avondgrens van 19:15 UTC. De workflow stond ingeschakeld.
De handmatige `next` van 20:33 UTC bracht de avondbron weer op gang. De reden
voor het uitblijven van latere geplande starts is hiermee niet vastgesteld.
GitHub-cron is een vangnet en geen garantie dat ieder kwartier een run aankomt.

## Werkelijke providerpauze en voortgang

De nieuwe [Hoogland-voorbereiding](https://github.com/Ronnyvdb2000/refactor/actions/runs/51163124102/job/158013417414)
stopte om 20:42 UTC bij BDC wegens een aanhoudende Yahoo-limiet. Het artifact
`source-hoogl-resume-51163124102-1` is bewaard en niet verlopen. Publicatie en
rapportage zijn overgeslagen; er is geen gedeeltelijke nieuwe selectie vrijgegeven.
Dit bevestigt het checkpointbewaarpad op `843ce391`, niet de hervatting.

De expliciete opvolgjob slaagde. De
[volgende stuurcontrole](https://github.com/Ronnyvdb2000/refactor/actions/runs/51164833979)
startte automatisch [BeursSignalen 51164936697](https://github.com/Ronnyvdb2000/refactor/actions/runs/51164936697).
Daarmee is doorgang naar een onafhankelijke bron na deze mislukking werkelijk
waargenomen. De Yahoo-beschikbaarheid en featurevrijgave blijven afzonderlijk.

## Scoreherkomst en paperproeven opnieuw gecontroleerd

[Parameterscoring 50866613731](https://github.com/Ronnyvdb2000/refactor/actions/runs/50866613731/job/157002341536)
heeft werkelijk gescoord. Het lineage-rapport doorloopt `running` en `completed`
voor cutoff 20 december en legt feature-run `50863455698`, poging 1 en de
manifesthash vast. Dit bevestigt nieuwe scoring met herkomst (STAB-003);
een productieherhaling met dezelfde of gewijzigde input is nog niet gecontroleerd.

De [paperjob van 21 december](https://github.com/Ronnyvdb2000/refactor/actions/runs/50869240518/job/157011564999)
bewaart de eerste V4-batch `96a0cfea-9b6d-4cb6-9392-d6d0d4ebc021`.
De kandidaatcontrole slaagt met 1074 gemeenschappelijke kandidaten, minimaal 10
vereist, met passende protocolhash en `follow_only=false`. De code commit de
snapshot vóór retrieval van uitvoeringsprijzen. De
[opvolging van 22 december](https://github.com/Ronnyvdb2000/refactor/actions/runs/51003432411/job/157461870758)
toont dezelfde batch als `pending` en V4 als `waiting_for_entry`. Daarmee is
STAB-005 productiebevestigd voor de eerste snapshot, niet voor instap of rendement.

Dezelfde opvolging bevestigt V1 als `missing_prices`: DV op 30 november,
opgeslagen prijs leeg. STAB-006 blijft een expliciet dataprobleem. V3 blijft open;
alle vier proeven melden onvoldoende afgeronde historie. De globale paperstatus
`paper_cycle_blocked` betekent hier niet dat V4 nog op zijn eerste snapshot wacht.

## Correcties uit deze vervolgcontrole

- De centrale planner kan een dagelijks Hoogland-checkpoint begrensd hervatten.
  Alleen een centraal gemarkeerde, mislukte eerste poging op dezelfde UTC-dag en
  SHA komt in aanmerking. De bestaande verifier controleert publicatie- en
  bezorgjobs. Het precieze, niet-verlopen checkpoint moet bestaan. Minimaal een
  uur na volledige bronafronding wordt een nieuwe dispatch gestart met hetzelfde
  tijdslot en het checkpoint-run-ID; maximaal drie pogingen per tijdslot.
- Tijdens cooldown gaan onafhankelijke bronnen volgens hun bestaande controles
  verder. Er is geen slapende runner of bezette R2-writer voor deze wachttijd.
  API-onzekerheid wordt niet als geslaagde hervatting verwerkt. Een onzekere POST
  wordt niet blind herhaald. De worker valideert de werkelijke checkpointinhoud,
  configuratie en waarnemingen opnieuw vóór providerverzoeken.
- Een geblokkeerde featurepreflight bewaart ontbrekende, actieve en mislukte
  bronnen plus de reden nu in het JSON-artifact, ook wanneer de controle een
  exception geeft. De vrijgave blijft geblokkeerd.
- Het dashboard toont de afgesloten featuredag en lopende broncyclus apart,
  vermeldt checkpointstatus en markeert stuurstatus ouder dan dertig minuten.
  Het kan het bronpreflight-artifact inclusief concrete bronblokkades ophalen.

Deze codecorrecties zijn pas productiebewezen na uitvoering op de nieuwe code.
Een gewijzigde SHA maakt een bestaand Hoogland-checkpoint bewust ongeldig;
publiceer deze wijziging niet als middel om een checkpoint op oude code alsnog
te gebruiken. Publicatie bindt de payload aan de eigen workflowrun, poging en
SHA; zij leest niet de live hoofdbranch. Een lopende oude workflow blijft zijn
vastgezette code uitvoeren. Nieuwe checkpoint-hervattingen vereisen wel dezelfde
SHA als hun bronrun. De eerdere uitleg dat samenvoegen op zichzelf de publicatie
van lopende bronruns blokkeert, was onjuist.

## Resterende acceptatie

1. Bewijs een volledige nieuwe afgesloten broncyclus, een bijpassende duurzame
   featurevrijgave, nieuwe gekoppelde scores en de passende paperbeslissing.
2. Verifieer een echte providerpauze en begrensde checkpoint-hervatting op deze
   code; tests alleen bewijzen de beschikbaarheid van Yahoo niet.
3. Verifieer de resterende productieherhaling van scoreherkomst (STAB-003),
   volg de inmiddels bevroren V4-snapshot naar instap en beoordeel de historische
   DV-prijsafhandeling (STAB-006) volgens het ongewijzigde protocol.
4. Bewaar ontbrekende historische bronmomenten als hiaten. Een huidige scan
   herstelt geen tijdig beschikbare data van 21 december. Geen datums,
   koerswaarden, scoremarkers of bevroren paperprotocollen worden aangepast
   om een controle groen te maken.

Supabase uitschakelen/wissen en Cloudflare-hosting zijn in deze controle niet
uitgevoerd of als opgelost verklaard.

## Validatie van de vervolgcorrecties

Volledige offline set op Python 3.12: **2654 geslaagd, 91 overgeslagen**.
De gerichte controles voor planner, checkpoint, preflight en dashboard slagen.
De workflowaudit meldt nul fouten en nul waarschuwingen; dependencycontrole,
compilatie en `git diff --check` slagen. Overgeslagen externe/native tests
worden hiermee niet als uitgevoerd beschouwd. De aparte GitHub-CI op Python
3.11 en de echte automatische checkpoint-hervatting blijven afzonderlijk bewijs.

## Tweede vervolgcontrole: BeursSignalen-publicatie

[Run 51164936697](https://github.com/Ronnyvdb2000/refactor/actions/runs/51164936697)
verzamelde zijn analyses met succes, maar de
[publicatiejob](https://github.com/Ronnyvdb2000/refactor/actions/runs/51164936697/job/158028874001)
stopte op een bestaande selectie voor ARCAD.AS, koersdatum 21 december.
De dagelijkse engine gebruikte de koersdatum als selectiedatum, terwijl de
beslissing en eventuele insiderinformatie pas op 22 december beschikbaar waren.
De volledige transactie is geblokkeerd; bestaande selecties zijn niet vervangen.

De dagelijkse R2-route gebruikt nu dezelfde beschikbaarheidsregel als de
full-cycli: selectie op de UTC-beslisdatum, met de oorspronkelijke koersdatum
in `signal_date` en `source_signal_date`. Per selectie worden waarnemingstijd,
beschikbaarheidstijd en oorspronkelijk run-ID bewaard. Een oudere centrale
cyclus of een over middernacht lopende verzameling wordt geweigerd. De
bestaande directe engine-aanroep houdt zijn eigen historische opslagcontract;
de nieuwe adapter is de productie-R2-route.

De dagcontrole weigert een andere, aanvullende, gedeeltelijke of legacy
beslissing voor dezelfde strategie en UTC-dag vóór de eerste write. Een exacte
herhaling blijft idempotent. Verwerkings-/providerfouten publiceren geen
onvolledige nieuwe dagbeslissing. Niet-fatale databeperkingen blijven apart
herkenbaar via `scan_complete`; zij worden niet stilzwijgend als volledig verklaard.
Een verse PostgreSQL/R2-herstelproef controleert dat de oude dagrij blijft staan,
de nieuwe beslissing op de juiste dag wordt opgeslagen en een volgende
journal-replay beide exact herstelt. Productieacceptatie vraagt nog een nieuwe
bronrun op de gecorrigeerde code; de oude rode run wordt niet herschreven.
