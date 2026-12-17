# Kortere schrijfslotbezetting voor MR ORB

De productiejob [154478362449](https://github.com/Ronnyvdb2000/refactor/actions/runs/50102697109/job/154478362449)
van 17 december 2026 rapporteerde 2.612,948 seconden leasebezetting:
176,532 seconden herstel en 2.436,416 seconden applicatiewerk. In die job
werden 432 adviezen opgeslagen. Dit is één gemeten run, geen doorlooptijdgarantie.

De R2-route bestaat nu uit drie jobs:

1. `prepare-source-r2` scant en berekent onder de Yahoo-planningsgroep,
   zonder R2-credentials, databaseverbinding, schrijfslot of bezorging.
2. `bot-00mr-orb-r2` neemt het bestaande exclusieve schrijfslot, herstelt de
   actuele database en controleert code/run/poging, UTC-dag, configuratie,
   actieve tickerlijsten en uitsluitingen. De selecties worden samen in één
   transactie gepubliceerd. Conflicten met onveranderlijke selecties blokkeren
   de publicatie en rollen de hele transactie terug.
3. `report-source-r2` verstuurt het bestaande e-mailrapport en bewaart de
   scanrapportage na een bijpassende duurzame ontvangstbevestiging, buiten het
   schrijfslot. Telegram wordt niet toegevoegd aan deze workflow.

Voorbereide intradaygegevens zijn maximaal 90 minuten geldig vanaf het begin
van de scan, binnen dezelfde UTC-dag. Te lang wachten leidt tot weigering;
oude adviezen worden niet stilzwijgend opnieuw berekend of gepubliceerd.
De centrale planner herhaalt geen mislukte voorbereide publicatie automatisch.

Het voorbereidingsrapport heeft `publication_status=prepared_not_published`
en meldt nul duurzaam opgeslagen selecties. Pas na bevestigde publicatie wordt
het definitieve `mr-orb-signals`-artifact gemarkeerd als `published`. Fouten en
beperkingen in de scan blijven behouden. De selectieregels, oorspronkelijke
koerseenheden en bescherming van portefeuillestate blijven van toepassing.

Het herstel en de daadwerkelijke publicatie blijven exclusief. De nieuwe
productiewinst moet na samenvoegen worden gemeten met
`project_r2_writer_timing.json`; er is nog geen gemeten nieuwe doorlooptijd.
