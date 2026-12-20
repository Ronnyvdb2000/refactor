# Munger- en Combi-publicatie op 20 december 2026

Dit onderzoek gebruikt de uitvoer van de werkelijk mislukte productieruns en hun voorbereide artifacts. Groene import- of unit-tests alleen bewijzen geen geslaagde productieketen.

## Munger: suffixbotsing

Run `50598076181`, artifact `17365561093`, bevat in `057.json` twee identieke observaties voor `MKC`. De bronlijst bevat `MKC` en `MKC.V`. Beide worden na suffixcorrectie `MKC`. De scanlijst was vóór die correctie uniek, maar daarna niet meer. Daardoor werd dezelfde onderneming opnieuw beoordeeld en de master tweemaal bijgewerkt. De publicatiecontrole weigerde terecht het dubbele resultaat.

De native scanner maakt de gecorrigeerde tickerlijst nu uniek met behoud van de eerste volgorde, vóór downloads, fundamentele beoordeling en masterupdates. Een regressietest vergelijkt `MKC` met `MKC, MKC.V`: dezelfde master, export en selectie, één fundamentele scan en één observatie. De voorbereidingsfase controleert de observatie-identiteiten nu ook vóór het artifact wordt aangemaakt; de onafhankelijke publicatiecontrole blijft bestaan. Een oud ongeldig artifact wordt niet herschreven of alsnog vrijgegeven. Een nieuwe voorbereiding op de bijgewerkte code is nodig.

## Combi: zeer kleine ATR-afwijking

De voorbereiding van geslaagde run `50476138692` is vergeleken met die van mislukte run `50613874940`. Alle 13 gemeenschappelijke selecties zijn als kleine regressiefixture opgenomen, met verwijzing naar beide run-ID's. Voor `BCG.L` zijn datum, koers, score, strategieën en overige parameters exact gelijk. De twee ATR-kopieën verschillen van `5.522124829811037` naar `5.522124831469843`: `1.6588064255529389e-9` procentpunt. Bij `HCKT` is het verschil `2.3168134077877767e-11`; bij `TOT.TO` ongeveer `9.17e-13`. De artifacts bevatten geen volledige onderliggende OHLCV-reeksen; de precieze oorsprong van die rekendrift is daarmee niet bewezen.

De numerieke equivalentiecontrole staat uitsluitend op de paden `atr_pct` en `research_signal.atr_pct` een absolute afwijking van maximaal `1e-8` procentpunt toe. Er is geen relatieve tolerantie die met ATR meegroeit. De bestaande rij wordt behouden, niet aangepast. Prijs, score, strategie, sleutels en alle andere parameters moeten exact gelijk blijven. Grote afwijkingen, niet-eindige waarden en gewijzigde signaalinhoud blijven de hele publicatietransactie blokkeren. De PostgreSQL-integratietest controleert de behoudende replay en rollback bij een echte wijziging.

## Wat hiermee wel en niet bewezen is

De offline tests reproduceren beide fouten en de Combi-fixture dekt alle 13 vergelijkbare productie-selecties. De bestaande PostgreSQL-CI controleert herstel en herlezing via duurzame opslag. Pas na samenvoegen en nieuwe succesvolle Munger-/Combi-publicaties kan hun operationele herstel worden bevestigd. Deze wijzigingen herstellen geen oude historische brondekking en bewijzen geen geslaagde modeltraining. De automatische Dip-Scan-repair is een afzonderlijke wijziging in PR #145; voor het Telegram-overzicht blijft een handmatige Worker-update nodig zoals beschreven in `telegram_model_selections.md`.
