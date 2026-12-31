# Retentiebewijs en actuele opslagmeting

De opruimrun van 30 december 2026 (`52720133274`) stopte vóór verwijdering op
`Invalid storage detail inventory`. Registerherstel legde het bewijstijdstip
vast vóór de registerwrite. De volgende inventarisatie zag die registerwrite
en latere leasewrites terecht als nieuwer, maar de diagnostiek vergeleek hun
`LastModified` met het oudere retentiebewijstijdstip.

`maintenance.project_r2_storage_report.report(now=...)` gebruikt `now` voortaan
uitsluitend voor de bestaande retentieplanning. Dit tijdstip blijft tijdens
herbeoordeling en opeenvolgende opruimbatches vaststaan; een object dat intussen
de leeftijdsgrens passeert wordt daardoor geen nieuwe kandidaat.

De diagnostiek gebruikt de actuele tijd na inventarisatie en verwijzingscontrole.
Het rapport bewaart beide momenten als `retention_planned_at` en
`details.measured_at`. Echt toekomstige metadata, gewijzigde heads/registers,
ontbrekende verwijzingen, te jonge objecten en onzekere verwijderingen blijven
blokkeren. Schrijfcoördinatie, bewaartermijnen en maximale batches veranderen niet.

De regressietest doorloopt registerherstel, planning, herbeoordeling onder het
opruimslot en een bevestigde verwijdering in geheugenopslag. Hij controleert
latere register-/leasemetadata, behoud van een intussen zeven dagen oud geworden
object en weigering van metadata ná de actuele meettijd. Dit is geen bewijs van
opgeruimde productieruimte; dat vereist een uitgevoerde main-run en haar rapport.
