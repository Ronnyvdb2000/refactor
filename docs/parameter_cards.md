# Proefkaarten voor het Parameter-model

Proefweergave op basis van bestaande top-10-picks, zonder nieuwe scoring,
koersophaling of notificaties. De keuze voor dit model is een pilotkeuze;
deze wijziging stelt geen gemiddelde winnaar over modellen of horizons vast.

Een kaart groepeert dezelfde ticker en selectiedatum. Per horizon blijven rang,
score, selectiekoers en bronbestand apart. Een score is geen winstkans.
De picks bevatten geen vastgelegde factorbijdragen, bronstrategieën,
risicoanalyse of bevestigde koersdatum. Die worden niet gereconstrueerd of
verzonnen; geldigheid blijft expliciet niet beoordeeld.

Gebruik de workflow `Parameter-model - opgeslagen rapport herstellen` met een
bestaande succesvolle main-run en `preview_cards=true`. Deze route bewaart
JSON en Markdown in een Actions-artifact gedurende 30 dagen en verstuurt niets.
Zonder deze optie blijft de bestaande herstelbezorging behouden.

Met daarnaast `send_preview=true` worden de gemaakte proefkaarten eenmalig
naar de bestaande Telegram-chat verstuurd. De lokale equivalent is
`--preview-cards --send-preview`. Bij onzekere of gedeeltelijke aflevering
eerst Telegram controleren voordat opnieuw wordt verzonden.

Lokaal: `python -m maintenance.parameter_report --directory <opgeslagen-artifact> --preview-cards`.
De bronbestanden blijven ongewijzigd. De JSON bevat de publicatiebevestiging en
het beschikbare featuremanifest. GitHub-run en SHA identificeren de previewrun,
niet noodzakelijk de oorspronkelijke scoringrun; het bronbestand en de gekozen
workflow-input bepalen die oorspronkelijke herkomst.

Deze eerste proef schrijft nog geen kaarten naar R2 en wijzigt geen productie-
bericht. Duurzame R2-opslag en definitieve bezorging volgen pas bij integratie
van de gekozen kaartweergave. Een ontbrekend of mislukt publicatierapport
blokkeert het maken van de preview, net als bij de bestaande rapportage.
