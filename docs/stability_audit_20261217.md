# Samenhangende stabiliteitscontrole — 17 december 2026

De onderzochte keten is nog niet als geheel geaccepteerd. De versieovergang naar
paper V4 is inmiddels wel in productie bevestigd. Dit rapport is een gedateerde
nulmeting op `35973564b87485f9682fbba4d1ffd0c1946914f0`, geen actuele dashboardstatus.
Alle tijden hieronder zijn UTC; Belgische wintertijd is UTC + 1 uur.

De vaste [bevindingenlijst](stability_findings.json) geeft elk probleem een stabiel
nummer, status, bewijs, volgende actie en sluitingsvoorwaarde. De
[bewaarde bewijssamenvatting](stability_evidence_20261217.json) bevat bronrun-ID's,
protocollen en de drie gecontroleerde featuremanifests. Een bevinding wordt niet
alleen wegens een merge of een groene workflow gesloten.

## Overgangen en daadwerkelijk uitvoeringsbewijs

| Overgang | Waarneming | Beoordeling |
|---|---|---|
| Bronmoment → volledige selectie | Voor selectiedag 16 december meldt het featuremanifest 16 ontbrekende bronmomenten en 2 mislukte bronruns. De GitHub-controle met de huidige code bevestigt dezelfde gaten. | Onvolledig; geen complete broncyclus bewezen. STAB-001. |
| Hoogland-scan → publicatie | Run 50145440434 publiceerde 74 rijen, `scan_complete=false`. De rapportjob faalde op een Yahoo-limiet bij FMX na pauze/herpoging. | Duurzame gedeeltelijke publicatie, maar geen volledige scan. In deze run géén immutable publicatieconflict. STAB-002. |
| Selecties → verrijking/vrijgave | Run 50084248198 gaf 176 geldige rijen over drie datums vrij; voor 16 december 103 geldig, 6 uitgesloten, 0 wachtend, uit 109 verwachte tickers. `source_coverage.status=partial`. | Technische tickerdekking en volledige brondekking zijn verschillende voorwaarden. De nieuwe strikte controle uit PR #132 is met deze oudere run niet productiebewezen. |
| Vrijgave → Parameter-model | Het manifest in het consumer-artifact van run 50087462356 is gelijk aan dat van producer 50084248198. | Exacte artifact-herkomst bewezen voor deze overgang; geen nieuwe directe databasecontrole door deze audit uitgevoerd. |
| Parameter-model → nieuwe scores | Run 50087462356 meldt om 15:27 dat 16 december al gescoord was. De voltooide dagmarker verwijst naar run 50018942163 van 09:36. | Bewuste overslag; groen betekent hier geen nieuwe training, scores of berichten. De oorspronkelijke score gebruikte feature-run 50014549218. STAB-003. |
| Scores → nieuwe paperbeslissing | V4 is in run 50149506454 geregistreerd met `definition_matches=true`, `follow_only=false`, `waiting_for_current_scores`, 0 kandidaten en geen nieuw mandje. | Versieblokkade opgelost; een nieuwe passende prospectieve archiefrun en eerste V4-snapshot zijn nog niet bewezen. STAB-004/005. |
| Bestaande paperbeslissing → opvolging | V3 blijft open. Zijn protocolhash is gelijk aan de vorige uitvoering. V1 blijft geblokkeerd op DV, 30 november, zonder opgeslagen koers. | V3-opvolging werkt; V1-prijsblokkade blijft een apart dataprobleem. STAB-006. |
| Opvolging → rapportage/bezorging | Paperjob geslaagd, `execution_status=completed`, `measurement_status=blocked`, `notification_status=completed`, 0 nieuw verzonden berichten. | Rapportageprocedure voltooid; geen nieuw bezorgscenario of afgerond V4-meetresultaat getest. |
| Scorearchief → modelbeoordeling | Run 50089447674 verwerkte 100.108 scores, 980 cohorts, 674 complete cohorts en 160 vergelijkingen. | Historische beoordeling uitgevoerd; geen bewijs van een nieuwe prospectieve V4-beslissing of rendement. |
| MR ORB → korte slotbezetting | De laatste gevonden MR ORB-run gebruikt de oudere commit 13e3f2c, van vóór PR #133. | De nieuwe route staat in main; de nieuwe productieduur is nog niet gemeten. STAB-007. |

## Wat de bevindingen met elkaar verbindt

**Verschillende succesbetekenissen worden te makkelijk samengenomen.** Een geldige
featurevrijgave mag onder de bestaande gedeeltelijke-dekkingspolicy minder
bronnen bevatten. Een geslaagde scorer kan alleen een bestaande dagmarker hebben
gecontroleerd. Een geslaagde paperjob kan een geblokkeerde meting rapporteren.
De uitvoer maakt deze verschillen deels al zichtbaar; een ketenoordeel moet de
inhoudelijke voorwaarden combineren. Alleen jobkleuren optellen voldoet niet.

**Bronbeschikbaarheid en herstelbaarheid blijven een knelpunt.** De laatste
Hoogland-fout is geen nieuwe syntaxfout, maar een gecontroleerde scanstop bij
providerbeperking. Er zijn wel selecties gepubliceerd. Een blinde nieuwe scan
kan voor dezelfde dag andere waarden voorstellen en botst dan terecht op
onveranderlijke snapshots. Het gerichte herstelontwerp moet waarnemingen,
cyclusidentiteit, cooldown, definitieve selectie en bezorging samen behandelen.
Er is in deze audit geen retry gestart of bescherming uitgezet.

**Een dagmarker is nog geen bewijs voor iedere latere invoergeneratie.** Het
originale scoremanifest van 09:17 en het latere manifest van 15:22 verschillen in
bronrun, tijd en dekking: de laatste selectiecohort ging van 103 verwacht/103
geldig naar 109 verwacht/103 geldig/6 uitgesloten. De geldige aantallen blijven
gelijk. Zonder vergelijking van de daadwerkelijke modelinvoer is geen verkeerde
score bewezen. Wel staat vast dat de latere groene scorer de eerdere score
hergebruikte. Het vervolg moet die herkomst expliciet verbinden en een nieuwe
vrijgave onderscheiden van dezelfde invoer, zonder scoringmarkers te wissen of
onzekere notificaties automatisch te herhalen.

**Bevroren proefprotocollen beschermen bestaande metingen.** Het oude V3-mandje
mocht niet onder een gewijzigde modeldefinitie verder beslissen. De afzonderlijke
V4 is nu daadwerkelijk geregistreerd. De normale vereisten voor nieuwe scores,
instap, uitvoering en meting blijven gelden. Meer oude kandidaten of een
teruggedateerde start zijn geen oplossing.

## Vaste volgorde voor vervolgwerk

1. STAB-001/002: herleid de ontbrekende bronmomenten en werk het herstel van de
   beperkte dagelijkse broncyclus uit. Accepteer geen actuele waarnemingen als
   historisch tijdig beschikbare data. Het bestaan van een gepubliceerde
   gedeeltelijke selectie is geen complete scan.
2. STAB-003: leg de binding tussen score, oorspronkelijke invoergeneratie en
   latere vrijgave vast in de rapportage en overslagcontrole. Eerst diagnose,
   daarna alleen een aantoonbaar veilige herstelroute.
3. STAB-005: volg de eerstvolgende normale score-publicatie naar de eerste echte
   V4-snapshot en controleer archieftijd, implementatie, kandidaten, instapsessie
   en ontvangstbevestiging. Verander de starttijd of oude dagmarkers niet.
4. STAB-006: behandel het historische DV-prijsgat apart; behoud de blokkade als
   geen onderbouwde protocolconforme afhandeling beschikbaar is.
5. STAB-007: meet de volgende gewone MR ORB-run. Rapporteer pas daarna gemeten
   slotwinst, met vergelijkbare werkvolumes.

## Sluitingsregel voor de hele keten

Een passende nieuwe gesloten selectiedag moet achtereenvolgens aantoonbare
bronvolledigheid, gecontroleerde verrijking, exact gekoppelde vrijgave, nieuwe
passende prospectieve scores, een vooraf bevroren V4-beslissing en correct
opgeslagen opvolging/rapportage tonen. Een volledige meetperiode kan pas na de
vastgelegde tien handelssessies beoordeeld worden; die tijd wordt niet verkort.
Blokkades blijven met hun eigen bevindingnummer zichtbaar. Nieuwe problemen
worden aan de betreffende overgang gekoppeld, in plaats van de hele keten na
iedere losse reparatie opnieuw als geslaagd te beschrijven.

## Reikwijdte en verificatie

Dit is een eerste controle van de bron–parameter–paperketen, geen volledige audit
van elk model, iedere backtest, Cloudflare-hosting of rendement. 300 unieke
main-runs zijn voor de gesloten broncyclus vergeleken, tot 14 december 10:42 UTC;
dat vervangt geen directe duurzame bronmanifestcontrole. De laatste paperjob op
de onderzochte commit is na afronding afzonderlijk opgehaald. GitHub-logs en
producer-/consumer-artifacts zijn gelezen. Er zijn geen productie-workflows,
scans, scores, registraties, retries of berichten handmatig gestart.

De oorspronkelijke nulmeting is read-only. De eerste vervolgcorrectie op
STAB-003 staat beschreven in [Scoring koppelen aan de invoerversie](score_input_lineage.md).
De productiewaarnemingen hierboven blijven bij de oorspronkelijke commit horen;
ze worden niet als productieacceptatie van deze nieuwe correctie voorgesteld.
De bevindingenlijst vermeldt implementatie en productiebevestiging afzonderlijk.

## Primaire uitvoeringsbronnen

- [Hoogland-publicatie](https://github.com/Ronnyvdb2000/refactor/actions/runs/50145440434/job/154633876524) en [scanstop in rapportage](https://github.com/Ronnyvdb2000/refactor/actions/runs/50145440434/job/154636725630).
- [Featurevrijgave](https://github.com/Ronnyvdb2000/refactor/actions/runs/50084248198/job/154419976334), artifact 17133585067.
- [Oorspronkelijke scoring](https://github.com/Ronnyvdb2000/refactor/actions/runs/50018942163/job/154187224834), artifact 17100782131.
- [Latere overslag](https://github.com/Ronnyvdb2000/refactor/actions/runs/50087462356/job/154424433475), artifact 17132636393.
- [V4-registratie en V3-opvolging](https://github.com/Ronnyvdb2000/refactor/actions/runs/50149506454/job/154643214213), naast [vorige V3-uitvoering](https://github.com/Ronnyvdb2000/refactor/actions/runs/50088538758/job/154428299594).
- [Modelbeoordeling](https://github.com/Ronnyvdb2000/refactor/actions/runs/50089447674/job/154446356621).
