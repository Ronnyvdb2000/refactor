# Concrete correcties en afzonderlijke datablokkades — 18 december 2026

Onderzochte `main`: `8e46bc533a7f207fb65f39c7f195203007f9d02e` (CAN SLIM-correctie #136).
Deze vervolgwijziging bevat de overige codecorrecties, regressietests en
onderstaande bewijssamenvatting. Tot samenvoegen zijn de nieuwe correcties geen
productiecode. Ook daarna sluit een merge de datablokkades niet automatisch.
De [gestructureerde bewijsregistratie](stability_evidence_20261218.json) bewaart
run-ID's, broncommits, classificaties, metingen en open acceptatiepunten.

## Codeproblemen en correcties

| Onderdeel | Vastgesteld probleem | Correctie in deze wijziging | Afbakening |
|---|---|---|---|
| Gedeelde sizing | Minimaal één aandeel, ook boven het risicobudget | Gehele aantallen naar beneden afronden; nul bij ontoereikend budget of ongeldige invoer | Stopafstandrisico vóór kosten. Cash, kosten, slippage en koersgaten blijven afzonderlijke voorwaarden. |
| XGBoost V4 `top25` | Relatieve doelen werden berekend vóór uitsluiting van onbekende/herziene labels | Trainingsdoelen pas na de bestaande datum-, embargo- en labelcontrole berekenen; testdoelen afzonderlijk binnen de testcohort | De fout betreft de optionele `top25`-modus. `abs` is afzonderlijk op onveranderde doelen getest. |
| Telegram | Exceptiontekst kon tokenhoudende URL of requestinhoud loggen | Alleen fouttype loggen; geen willekeurige exceptiontekst | Een werkelijk productielek is niet vastgesteld. Verzendgedrag en retourwaarden blijven behouden. |
| CAN SLIM-backtest | Exits en houdduur werden alleen op maandagen verwerkt | Al samengevoegd in #136: dagelijkse exits, telling per geldige tickersessie na instap | Oude backtestresultaten worden niet automatisch herberekend. |

De sizinghelpers eisen positief/eindig kapitaal, entry, stop en risico, met een
risicofractie maximaal één. Ongeldige ATR/multiple of een niet-positieve berekende
stop levert geen positie op. ATR-sizing behoudt de oorspronkelijke berekende
stopafstand om een nieuwe afrondingsafwijking door aftrekken van koersen te
vermijden. Een advies van nul aandelen blijft zichtbaar in `sizing_tekst`.

V4 behoudt de bestaande kwartieldefinitie en tie-regel. De relatieve doelen gelden
nu voor de toegelaten rijen per datum binnen elk deel van de split. Het weglaten
van onbruikbare rijen kan relatieve doelen veranderen; daarom moeten eerdere
`top25`-studies onder de gecorrigeerde definitie opnieuw worden beoordeeld. Dit
wijzigt geen eerder opgeslagen proefprotocol of modelbestand.

## Lokale validatie van de correcties

De eerste regressieset faalde vóór de correcties in 41 gevallen en slaagde in
17 gevallen. De definitieve gerichte set voor sizing, V4-doelen, Telegram en
CAN SLIM-diagnose slaagt in alle 69 gevallen. De volledige offline suite op de
definitieve code: **2423 passed, 88 skipped in 72,46 seconden**, Python 3.12.16.
Het numerieke dependencycontract en `git diff --check` slagen; de eigen
workflowaudit meldt geen fouten of waarschuwingen. Deze controles zijn lokaal
uitgevoerd; zij zijn geen nieuwe productierun of rendementsvalidatie.

## CAN SLIM-fundamentals: diagnose verbeteren zonder de scan groen te maken

De gebruiker ontving een rapport `ONVOLLEDIG` voor 18 december met 135 fouten,
waaronder `RTW.L: fundamentele analyse mislukt`. Dat is een gerapporteerde
onvolledige scan, geen bewijs dat alle 135 fouten dezelfde oorzaak hebben.

De onderzochte live-run
[50211625581](https://github.com/Ronnyvdb2000/refactor/actions/runs/50211625581)
gebruikt de oudere commit `de67750`, draait sinds 05:07 UTC en was bij de laatste
controle nog bezig. De joblogdownload gaf 404 omdat de log nog niet beschikbaar
was. De koppeling van het ontvangen Telegram-bericht aan precies deze job is
niet met een bericht-ID aangetoond.

De oude generieke exceptiontekst verbergt het verschil tussen ophalen en
verwerken. Daarom vermeldt `get_fundamentals` voortaan de fase
(`provider_init`, `company_info`, `annual_financials` of
`institutional_ownership`), de exceptionklasse en een eventuele HTTP-status.
Willekeurige providertekst of URL's worden niet aan die samenvatting toegevoegd.
Een geconstateerde fout blijft dezelfde ticker uitsluiten, het eindrapport blijft
onvolledig en de scan blijft met een fout eindigen. De verandering levert
toekomstige diagnose; zij verklaart de eerdere 135 fouten niet met terugwerkende
kracht. Een Yahoo-limiet is hiervoor op dit moment niet bewezen.

## Rode runs: wat de primaire logs werkelijk zeggen

| Run en gecontroleerde job | Waarneming | Classificatie |
|---|---|---|
| [Featurebouw 50151726969](https://github.com/Ronnyvdb2000/refactor/actions/runs/50151726969/job/154651018166) | Selectiedag 16 december: 16 ontbrekende bronmomenten, twee mislukte bronruns, geen actieve bronrun in het onderzochte rapport. `r2_writer_requested=false`. | Verwachte weigering wegens onvolledige bronnen; geen nieuwe vrijgave. |
| [Meta-walk-forward 50202837886](https://github.com/Ronnyvdb2000/refactor/actions/runs/50202837886/job/154828089562) | `Featurebouw niet geslaagd of niet uit vertrouwde main` in de vroege featurecontrole; modeljobs overgeslagen. | Invoerblokkade vóór modeluitvoering. De log bewijst geen fout in de estimator. |
| [XGBoost-hertraining 50204779394](https://github.com/Ronnyvdb2000/refactor/actions/runs/50204779394/job/154834469531) | Dezelfde weigering in de vroege featurecontrole; training overgeslagen. | Dezelfde afhankelijkheid, geen zelfstandig aangetoonde trainingsbug. |
| [Modelbeoordeling 50161655494](https://github.com/Ronnyvdb2000/refactor/actions/runs/50161655494/job/154686156370) | Dezelfde featureweigering, hier na het starten van de R2-route. | Evaluatie niet uitgevoerd; geen nieuw beoordelingsresultaat. |

De resolver kiest voor handmatige/geplande consumenten de nieuwste afgeronde
featurebouw en valt bij een mislukte nieuwste bouw bewust niet terug op een
oudere groene bouw. De nieuwste aangetroffen featurebouw is de hiervoor genoemde
geweigerde run. Dat verklaart de downstreamblokkade. Een herstart van alleen de
modeljobs herstelt de ontbrekende bronnen niet.

De 16 ontbrekende momenten staan volledig in de JSON-registratie. Zij verwijzen
naar 16 december; een nieuwe scan die pas later beschikbaar wordt mag niet als
destijds tijdig beschikbare waarneming worden teruggedateerd. De twee mislukte
bronruns in het rapport horen bij `run_01hoogl.yml` (49922569361 en 49729344205).
Dit is een afhankelijkheidsdiagnose, geen volledige nieuwe reconstructie van
iedere afzonderlijke bronfout.

## Groene runs: welk bewijs is toegevoegd en wat ontbreekt

De logs van [featurebouw 50084248198](https://github.com/Ronnyvdb2000/refactor/actions/runs/50084248198/job/154419976334)
noemen run 50084248198, poging 1, commit `13e3f2c`, selecties t/m 16 december.
De latere [Parameter-run 50087462356](https://github.com/Ronnyvdb2000/refactor/actions/runs/50087462356/job/154424433475)
en [Meta-run 50087462469](https://github.com/Ronnyvdb2000/refactor/actions/runs/50087462469/job/154424497537)
noemen die bron, maar melden daarna expliciet dat de dag al gescoord was:
**geen nieuwe scores of berichten**. Deze groene uitvoeringen bewijzen dus geen
nieuwe prospectieve voorspellingen uit de latere vrijgave. De exacte oude
artifactvergelijking staat in de eerdere audit; de huidige controle op logregels
wordt niet als een nieuwe volledige artifactvergelijking gepresenteerd.

De rechtstreeks opnieuw gelezen
[paperjob 50149506454](https://github.com/Ronnyvdb2000/refactor/actions/runs/50149506454/job/154643214213)
bevestigt de eerder geregistreerde V4 met overeenkomende protocolhash,
`follow_only=false`, `waiting_for_current_scores`, nul gemeenschappelijke
kandidaten en geen nieuw V4-mandje. De jobprocedure en notificatieprocedure zijn
voltooid, de meting is geblokkeerd en er zijn nul nieuwe berichten verstuurd.
De oude V3 blijft open. Dit is bewijs van correcte registratie/opvolging op
`3597356`, geen eerste V4-beslissing op de huidige code.

Het V1-gat betreft DV op 30 november. Het opgeslagen prijsveld is leeg. Het
vastgelegde corporate-eventbeleid noemt een laatste handelsdag van 27 november.
Daarom wordt geen fictieve koers ingevuld of het oude protocol aangepast om de
meting af te sluiten. Een protocolconforme afhandeling van dat historische gat
blijft een afzonderlijk beoordelingspunt; meer actuele kandidaten lossen het
niet op.

De bronhervatcontroller op 18 december heeft een succesvol R2-herstel en een
succesvol rapport. Dat rapport toont twee als voltooid geregistreerde cycli,
maar bewijst niet de volledigheid van alle huidige bronmomenten. Het wordt niet
gebruikt om het bronhiaat voor 16 december te sluiten.

De ontvangen correlatiemelding rapporteert 0/25 significante parameters voor de
primaire 10d-horizon en nul ontbrekende HAC-toetsen. Dat is een inhoudelijke
onderzoeksuitkomst. Significantie op andere, verkennende horizons bewijst geen
benchmarkmeerwaarde en verandert geen bron- of paperblokkade.

## Gemeten tijdsbesteding

Deze waarden zijn rechtstreeks uit de gelogde `Project R2 writer timing`-JSON
gelezen. Het zijn lease-/hersteltijden, geen totale wachttijd en geen complete
bron-tot-paperdoorlooptijd. Broncommits en faseverdelingen staan in de
JSON-registratie.

| Uitvoering | Schrijflease (s) | Herstel (s) | Applicatie (s) |
|---|---:|---:|---:|
| Featurebouw 50084248198 | 263,368 | 153,915 | 109,453 |
| Parameter 50087462356, alleen overslag | 207,340 | 180,943 | 26,397 |
| Meta 50087462469, alleen overslag | 167,616 | 149,247 | 18,369 |
| MR ORB 50102697109, oude route | 2612,948 | 176,532 | 2436,416 |
| VCP 50184527056 | 1723,336 | 107,789 | 1615,548 |
| Minervini 50189777717 | 1171,318 | 103,754 | 1067,564 |
| Bronhervatcontroller 50229232460 | 161,058 | 143,381 | 17,677 |

Zo is de VCP-lease ruim 28 minuten in deze ene uitvoering; dat is geen algemene
norm of bewezen regressie. De MR ORB-run gebruikt `13e3f2c`, van vóór de
slotverbetering in #133. Hij is dus geen nameting van die wijziging. Verschillende
werkvolumes en een echte scorer versus een overslag zijn niet rechtstreeks als
procentuele prestatiewinst vergelijkbaar.

## Acceptatie en vervolg

De controle inventariseerde de laatste 100 repositoryruns en las geselecteerde
primaire joblogs. Er is geen nieuwe productiecyclus gestart, geen dagmarker
verwijderd en geen bericht opnieuw verzonden. Een nieuwe geslaagde keten kan
niet worden geconstrueerd door oudere losse groene runs te combineren.

1. Laat een nieuwe actuele broncyclus aflopen; controleer volledige dekking en
   werkelijk beschikbare waarnemingen. Bewaar historische gaten afzonderlijk.
2. Koppel precies de vrijgegeven featuregeneratie aan nieuwe scores met de
   scoreherkomstvelden uit #135. Een overslag is geen nieuwe score.
3. Controleer de eerste toegelaten V4-snapshot op prospectieve archiefruns,
   kandidaataantallen, beslismoment en opgeslagen uitvoeringsprijzen. De nieuwe
   model-V4-correctie hierboven betreft XGBoost; paper-V4 is een andere versie.
4. Verzamel het eindresultaat van de lopende CAN SLIM-job en beoordeel de
   daadwerkelijke provider-/verwerkingsdiagnose. Zonder die oorzaak geen blinde
   retry als herstel aanmerken.
5. Meet MR ORB na #133 en een complete actuele bron-tot-paperketen met
   vergelijkbare werkvolumes. De zeven bovenstaande metingen zijn nu beschikbaar,
   maar sluiten deze twee meetvragen niet.

Volledige dagelijkse productieacceptatie blijft **niet aangetoond**. De concrete
codecorrecties en hun tests kunnen wel afzonderlijk worden beoordeeld en
samengevoegd. Dat onderscheid voorkomt dat een rode guard, ontbrekende koers of
ontbrekend uitvoeringsbewijs automatisch als nieuwe codefout wordt bestempeld.
