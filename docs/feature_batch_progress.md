# Hervatting van featureverrijking

Elke afgehandelde sel_par-rij krijgt in verrijking_status.feature_attempt een
versie, selectiedag en hash van ticker, datum, selectiekoers en rendementbasis.
De marker wordt in dezelfde transactie als de gegevens opgeslagen. Een rollback
laat het werk open. Nieuwe rijen en gewijzigde bronidentiteit blijven open.

Voorbereiding en schrijver gebruiken dezelfde enrichment_plan. Binnen dezelfde
selectiedag worden bevestigde pogingen niet opnieuw opgehaald, ook wanneer de
provider onvoldoende data heeft. Zulke rijen blijven zichtbaar als onbruikbaar;
de bestaande datum- en dekkingscontroles bepalen de vrijgave. De volgende
selectiedag maakt deze pogingen opnieuw verkiesbaar. Providerlimieten en fouten
krijgen geen marker en blijven open.

De batchlimiet blijft 2000. Met 2039 open tickers verwerkt de eerste run maximaal
2000 tickers; een vervolgrun verwerkt de resterende 39 in plaats van dezelfde
onvolledige tickers te herhalen. Oude rijen zonder marker moeten eerst eenmaal
door de nieuwe schrijver worden afgehandeld. Een gedeeltelijke batch geeft nog
geen featuremanifest vrij en start geen modellen.
