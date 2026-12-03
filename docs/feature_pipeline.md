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
