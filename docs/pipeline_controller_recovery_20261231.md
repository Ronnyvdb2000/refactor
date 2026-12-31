# Controllerherstel na ingehaalde bronopvolging

Bronrun 52940621826 vroeg opvolging voor poging 2. Voordat controller-run
52960235162 aan die vraag toekwam, bestond bronpoging 3 al. De strikte
pogingvergelijking wees het bericht af. De planningsstap werd overgeslagen:
er is vanuit deze controller-run geen bronstart uitgevoerd.

De acht daaropvolgende mislukte controllers zijn afzonderlijk gecontroleerd
in hun joblogs. Hun traceback stopt bij de eerste `blocked`-controle in
`_main`, vóór `pending_dispatch`, `retry_failed` of `dispatch`. De exacte
run-ID, poging, commit en job-ID van deze acht fouten en de oorspronkelijke fout staan in
`config/pipeline_controller_recovery.json`. Een nieuwe poging, andere commit,
ander job-ID of aanvullende mislukte stap valt niet onder die beoordeling.
Onbekende en mogelijk verstuurde opdrachten blijven blokkeren.

De afrondingscontrole accepteert een nieuwere poging alleen van dezelfde
vertrouwde main-bronrun. Zij wacht op de nieuwste poging en bewaart het echte
resultaat; een mislukte bron wordt nooit als succesvolle bron aangemerkt.
Verkeerde identiteit, repository, workflow en oudere/ongeldige pogingen blijven
fouten. Alle fouten uit de alleen-lezen wachtstap markeren dat er nog geen
startopdracht is gedaan. Een onzekere POST krijgt die markering nooit.

Bij een wijziging van de controller op main start voortaan een gewone
controllercontrole. Die gebruikt dezelfde exclusieve controllerwachtrij,
broncapaciteit, twee snapshots en duurzame featurecontroles als andere starts.
Er is geen aparte opdracht die een bron rechtstreeks of dubbel start.
