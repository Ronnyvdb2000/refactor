# Gedeeltelijk herstelde feature-dag expliciet afsluiten

30 december 2026 is expliciet als gedeeltelijk hersteld afgesloten. Het
originele `feature-build-manifest` uit run 52939572106, poging 2, bevat 3570
geldige snapshots en de daadwerkelijke brongaten. De artifactdigest en het
canonieke manifest worden vastgelegd in
`config/closed_feature_days/2026-12-30.json`. De archiefdigest is gecontroleerd
bij het downloaden van artifact 18330103471.

De controller controleert de dag, repository, manifestintegriteit en de exacte
geslaagde main-run met dezelfde poging en commit. Hij toont `closed_partial`
en laat de werkelijke mislukte, gepauzeerde en onafgeronde bronnen zichtbaar.
Hij start voor die dag geen nieuwe automatische featurebouw of historische
bronherstart. De originele manifesttijd en bronidentiteit worden behouden.
De afsluiting levert geen nieuw invoermanifest en activeert geen modelruns.
Model- en databasegereedheidscontroles blijven hun bestaande contract volgen.

De losse crons van `refresh_sel_par.yml` vervallen: de bestaande centrale
controller heeft al een periodiek vangnet en start featurebouw na volledige
bronafronding. Daardoor ontstaan niet opnieuw mislukte regelmatige pogingen
voor een bewust afgesloten gedeeltelijke dag. De handmatige workflow blijft
beschikbaar. Alleen `allow_partial_sources=true` bij een handmatige start
staat gedeeltelijke bronnen toe; normale handmatige en controllerstarts
vereisen volledige dekking, zowel vóór de writer als in de R2-worker.
Andere dagen worden nooit door een afsluitrecord voor 30 december vrijgesteld.

De bestaande rode bron- en feature-runs blijven historische feiten. De
ontbrekende waarnemingen worden niet gereconstrueerd of teruggedateerd.
