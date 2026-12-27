# Probe-orphans en compacte journalen

De gewone, dagelijks geplande collector neemt voortaan ook immutable transacties
en waarden onder `project/v1/probes/<run>/` mee, uitsluitend wanneer de volledige
verwijzingencontrole ze onbereikbaar verklaart en zij minstens 30 dagen oud zijn.
De bestaande langere grace-termijn blijft eveneens gelden. Probe-heads en hun
herstelregisters blijven onafhankelijke roots. Heads, leases, registers en complete
proefmappen worden niet verwijderd. Dit beleid ruimt ongebruikte proefobjecten
op; het retireert nog geen bewaarde proef met een bestaande head.

De tijds-trigger voor productiecompactie geldt pas vanaf 100 journaltransacties.
De grens van 1.000 transacties, de wijzigingsgrens en handmatige compactie blijven
onafhankelijk werken. Dit is een expliciete afweging: kleine ketens veroorzaken
minder nieuwe dumps door trage herstelmetingen, maar kunnen langer duren om te
herstellen. De waarde 100 is een beleidskeuze, geen gemeten optimum. De gemeten
hersteltijd en compactieredenen moeten na activering beoordeeld blijven worden.

De door de eigenaar ingestelde projectlimiet van 6 GiB blijft behouden.
