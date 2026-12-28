# Dagfeatures en een oude onafgeronde Full-verzameling

Een Full-cyclus verzamelt eerst waarnemingen. Pas na volledige verzameling wordt
een bronmanifest opgeslagen en start publicatie. Selecties krijgen daarbij de
werkelijke beslisdatum van publicatie; toekomstige publicatie kan geen invoer
voor een al afgesloten eerdere dag leveren.

Daarom wacht een afgesloten dag zonder geplande Full-start niet meer op een
oudere **gepauzeerde, nog niet gepubliceerde** Full-verzameling. Dit geldt alleen
voor de twee geregistreerde Full-engines en alleen wanneer de duurzame database
bevestigt dat de cyclus paused is en geen manifest of manifesthash heeft. Een
GitHub-status alleen kan deze uitzondering niet activeren.

De cyclus blijft onafgerond en behoudt al zijn opgeslagen waarnemingen. Workflow,
planning en hervattingsbeleid blijven ongewijzigd. Het featuremanifest registreert
de cyclus in `readiness.source_coverage.pending_full_cycles` en blijft expliciet
`partial`; er wordt geen ontbrekende Full-uitvoer bijgemaakt of als voltooid
beschouwd. Alleen reeds gepubliceerde geldige selecties worden verwerkt.

Op de geplande Full-dag blijft de volledige bronvoorwaarde gelden. Ook een late
start na de algemene nachtgrens blijft blokkeren zolang hij bij het geplande
tijdvak hoort. Lopende scans, publicatie of een gepauzeerde cyclus met een reeds
aanwezig manifest vallen niet onder de uitzondering. De bestaande peildatum-,
verrijkings-, tickerdekkings- en modelinvoercontroles blijven actief.
