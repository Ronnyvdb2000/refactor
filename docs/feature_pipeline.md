# Dagelijkse invoer voor scoring

De centrale workflow `refresh_sel_par.yml` zet selecties over en vult daarna
technische kenmerken, fundamentele waarnemingen en vervolgkoersen rechtstreeks
in `sel_par` aan. De oorspronkelijke drie featurebuilder-crons zijn uitgeschakeld.

Alleen na een afgeronde verrijking en voldoende correct gedateerde technische
dekking ontstaat `feature-build-manifest`. De bestaande manifestcontroles blijven
actief: bronrun, poging, commit, selectiegrens, maximale leeftijd en dekking.
Nieuwe modelinvoer wordt daarna vrijgegeven via `invoer_vrijgegeven` in `sel_par`.

XGBoost-scoring en Ridge-meta-scoring volgen uitsluitend geslaagde centrale runs
uit main van dezelfde repository. Ze checken de broncommit uit en downloaden het
manifest van exact die run. Hun eigen invoercontroles blijven actief; een manifest
maakt ontbrekende of onbruikbare kenmerken niet geldig.

Alle modelinvoer komt via `common.sel_par_inputs` uit `sel_par`. De oorspronkelijke
kolomnamen blijven beschikbaar als queryprojecties; er worden geen kopieën van de
oude tabellen gemaakt en er is geen terugval naar die tabellen. Lees
[sel_par.md](sel_par.md) voor herkomst, historische beschikbaarheid, strategieën,
herstarts en de grenzen van de koersopvolging.


## Gedeeltelijke brondekking

Nieuwe vrijgaven gebruiken `available_valid_selections_v1`. Ontbrekende of
mislukte geplande bots blokkeren beschikbare gecontroleerde selecties niet.
Actieve bronruns en ontbrekende/ongeldige bronrapporten blokkeren wel.
Er geldt geen percentage geslaagde bots: de ongewijzigde kwaliteitsgrens is
minstens 80% bruikbare technische snapshots op de nieuwste selectiedatum,
berekend over de daadwerkelijk opgeslagen canonieke selecties. Dit percentage
is geen maat voor de volledigheid van alle geplande bots.

Het gehashte manifest bewaart `readiness.source_coverage`, inclusief de status
`partial` of `complete` en de exacte lijsten ontbrekende/mislukte bronnen.
Consumenten vergelijken die lijsten opnieuw met de databasevrijgave. Oude
manifesten zonder dit veld blijven de volledige bronbevestiging vereisen.
Peildatum, herkomst, bevroren bronbewijzen en kenmerkencontroles blijven gelden.
Modelberichten vermelden gedeeltelijke dekking en de betreffende bots.


## Meta-model: sources without a raw bot score

The stored ridge model requires all seven features, including the original bot
score. The production audit on 4 December 2026 confirmed that `bot_00mr_orb`,
`bot_00supervar` and `bot_combi_volatiel` do not populate that feature. A missing
score from these sources makes the selection inapplicable to this model, and
excludes it from the coverage denominator. It is never imputed or scored.
Missing scores from other strategies still count against the 80% minimum.
Every scored row still requires all features and the correct technical date.

Percentile ranks remain calculated over the full original date cohort before
dropping incomplete rows, exactly as in training. Source exclusions, the total
cohort, eligible cohort and scored count are reported explicitly. For the
reviewed 2 December input: 317 total, 117 without an applicable source score,
200 eligible, 198 complete (99%). The model and its coefficients are unchanged.


## Onderzoek 10 december 2026: negen openstaande tickers

Run 48430952104, job 148767192042, blokkeerde terecht op de selectiedag
2026-12-08: 116 verwacht, 107 geldig, 0 uitgesloten en 9 openstaand.
Het artifact `project-r2-refresh-48430952104-1`, bestand
`sel_par_input_diagnostics.json`, noemt APN.L, BCG.L, CEPU, CMP.WA, CXM,
GRDN, PARR, PAS.WA en PNTG. Alle negen hebben `selection_not_seeded`,
geen technische datum en een lege verrijkingsstatus. De canonieke selectie
bestond dus wel, maar de bijbehorende `sel_par`-rij ontbrak bij vrijgave.
Dit rapport bewijst geen providerstoring; de oorzaak van het ontbreken
van die seedrijen moet afzonderlijk aan de bron/seedoverdracht worden getoetst.

De parameterworkflow heeft al een preflight vóór `maintenance.project_r2_run`.
Deze controleert nu ook inhoud, ouderdom, peildatum, aantallen en het
vrijgavecontract via dezelfde pure validatie als `load_feature_context`.
Een vertrouwde succesvolle GitHub-run met een inmiddels verouderd of
ongeldig manifest start daardoor geen duur R2-herstel. De bindende
databasecontrole na herstel blijft nodig. De negen rijen worden niet
automatisch uitgesloten of goedgekeurd.
