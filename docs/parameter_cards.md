# Wekelijkse kaarten voor het Parameter-model

Iedere maandag om 08:00 Europe/Brussels wordt een weekoverzicht naar de bestaande
Telegram-chat verstuurd. Twee UTC-crons met een lokale tijdzonecontrole zorgen
voor één geselecteerde uitvoering in zomer- en wintertijd. GitHub kan de uitvoering
later starten dan de geplande tijd.

De afzonderlijke rapportworkflow leest het artifact van de laatste geslaagde
**automatische** Parameter-productierun op main uit dezelfde repository.
Handmatige runs worden uitgesloten omdat ze zonder databasewrites kunnen draaien.
Ook geslaagde `already_scored`-runs zonder nieuwe picks worden overgeslagen: de
gekozen bronrun moet een geslaagde `notify-parameter-r2`-job hebben, waarmee de
aanwezigheid van een echt gepubliceerd picks-rapport is aangetoond.
Ontbrekende/verlopen artifacts, onvolledige publicatie en picks ouder dan zeven
dagen of uit de toekomst blokkeren de verwerking. Er wordt geen database hersteld,
model getraind, nieuwe score berekend of actuele koers opgehaald. De dagelijkse
Parameter-scoring en bestaande dagelijkse rapportage blijven behouden.

Een kaart groepeert dezelfde ticker en selectiedatum. Per horizon blijven rang,
score, selectiekoers en bronbestand apart. Een score is geen winstkans.
De picks bevatten geen vastgelegde factorbijdragen, bronstrategieën,
risicoanalyse of bevestigde koersdatum. Die worden niet gereconstrueerd of
verzonnen; geldigheid blijft expliciet niet beoordeeld. De leeftijdsgrens voor
het weekrapport is geen verklaring dat een individueel signaal nog geldig is.
Gedeeltelijke brondekking blijft zichtbaar.

Het volledige JSON-rapport, inclusief exacte Telegramtekst, publicatiebevestiging,
featuremanifest en oorspronkelijke run/commit/artifact-identiteit, wordt vóór
verzending onveranderlijk met readbackcontrole in R2 opgeslagen onder
`reports/parameter-cards/v1/objects/`. Een weekclaim onder
`reports/parameter-cards/v1/weeks/<ISO-week>/claim.json` wordt conditioneel
vastgelegd vóór de eerste Telegramaanroep. Een bestaande claim blokkeert een
nieuwe verzending, ook als een vorige aflevering onzeker is. Na bevestiging volgt
`delivery.json`. Er is geen garantie op exact-eenmaalbezorging over R2 en Telegram:
bij gedeeltelijke/onzekere aflevering eerst Telegram controleren en gericht
handmatig herstellen. Weekclaims worden niet automatisch verwijderd.

De workflow `Parameter-model - wekelijkse kaarten` kan handmatig worden getest;
`dry_run` is standaard true. Dan worden alleen JSON/Markdown in een Actions-artifact
van 30 dagen bewaard, zonder R2-writes of Telegram. Een handmatige echte verzending
claimt de huidige Belgische ISO-week en kan de geplande verzending die week blokkeren.

Voor een eenmalige proef buiten die weekroute blijft `Parameter-model - opgeslagen
rapport herstellen` beschikbaar: `preview_cards=true` maakt JSON/Markdown en
`send_preview=true` verstuurt die proef expliciet naar Telegram. Deze herstelroute
valt buiten de weekclaim; controleer eerdere aflevering vóór gebruik.

De keuze voor het Parameter-model is een pilotkeuze; de kaartweergave stelt geen
gemiddelde winnaar over modellen of horizons vast.
