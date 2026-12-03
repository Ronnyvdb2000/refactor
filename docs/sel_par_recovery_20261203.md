# Historisch sel_par-herstel — 3 december 2026

PR #44 (699fd9e) startte het bestaande afgeschermde herstel in
[run 47059494382](https://github.com/Ronnyvdb2000/refactor/actions/runs/47059494382).
De 42 gerichte herstel-, verrijkings- en vrijgavetests slaagden.

De overzetting is rechtstreeks in de productiedatabase gecontroleerd:

| Selectiedag | Opgeslagen bronselecties | Unieke sel_par-rijen |
| --- | ---: | ---: |
| 30 november | 275 | 247 |
| 1 december | 385 | 316 |
| 2 december | 318 | 285 |
| Totaal | 978 | 848 |

Een anti-join tussen selecties en sel_par op ticker en datum vond nul ontbrekende
bronrijen voor deze drie dagen. De som van selectie_bron_aantal bedraagt 978.
De laatste sel_par-datum is nu 2 december, eerder 29 november.

De verrijking is aansluitend aangevraagd door dezelfde nog lopende herstelrun.
De voltooiing daarvan is nog niet bevestigd. Koershistorie wordt begrensd tot
2 december; actuele fundamentals behouden hun echte waarnemingstijd en worden
niet aangemerkt als destijds tijdig bekend. Er is geen live-featuremanifest of
scoringvrijgave aangevraagd.

Dit herstelt alle reeds opgeslagen selecties in de onderzoekstabel. Het
reconstrueert geen nooit opgeslagen uitkomsten van oorspronkelijke mislukte
bronscans; die blijven afzonderlijk in de broncontrole vermeld. De volledige
dagelijkse productieketen is daarom nog niet als voltooid geregistreerd.

## Verwerkte voortgang en begrensde hervatting

Run 47059494382 eindigde na 2.000 van 2.112 tickers op de ingestelde
maximale omvang, met nul verwerkingsfouten en 112 uitgestelde tickers. De
bevestigde aanvullingen waren 662 technische rijen, 823 fundamentele rijen
en 30.561 labelrijen (over de hele historische tabel). Daarnaast waren er
135 expliciete controle-items; die zijn niet als herstelde labels aangemerkt.

Rechtstreekse controle van alleen de drie nieuw overgezette dagen bevestigde
661 rijen met technische kenmerken en 822 met fundamentals, op 848 rijen.

PR #45 (c8ce972) voegt expliciete stopredenen en maximaal één vervolgpassage
na een foutloze tickerlimiet toe. Providerstops, tijdslimieten, databasefouten,
ontbrekende of afwijkende rapporten en mislukte starts worden niet automatisch
herhaald. Per poging blijft een afzonderlijk rapport behouden. Alle bestaande
as-of-, split-, bron- en vrijgavecontroles blijven actief. De 51 gerichte tests,
de volledige suite (1.674 tests en 19 subtests, 73 skips) en beide GitHub Actions
controles slaagden.

De nieuwe herstelrun [47126777494](https://github.com/Ronnyvdb2000/refactor/actions/runs/47126777494)
hervat de opgeslagen voortgang tot 2 december. De aanvraag gebruikt de reeds
bevestigde laatste selectiedag en zet de twee eerdere dagen niet opnieuw
apart over. De nieuwe uitvoeringsuitkomst moet nog worden bevestigd.

## Hervatting succesvol afgerond

[Run 47126777494](https://github.com/Ronnyvdb2000/refactor/actions/runs/47126777494)
voltooide het historische herstel op 3 december om 15:03 UTC (16:03 Belgische
tijd). Alle 1.159 geselecteerde tickers zijn verwerkt: errors=[], deferred=0,
complete_execution=true. Extra aanvullingen: 162 technische rijen,
16 fundamentele rijen en 644 labelrijen. De 167 expliciete controle-items zijn
behouden. Artifact: 15739336041.

De eindcontrole van de drie overgezette dagen bevestigt 822 van 848 rijen met
technische kenmerken en 838 van 848 met fundamentals. Voor 2 december zijn
dat 282 en 285 van de 285 rijen. De resterende ontbrekende kenmerken en
controle-items zijn geen verzonnen data geworden. Voltooide verwerking is
niet hetzelfde als volledige oorspronkelijke brondekking of live-vrijgave.

De volgende verificatie, in PR #46, combineert de bestaande bronfence,
R2-bootstrap, duurzaam schrijven, verse herstart en terugkeer naar de native
adapter op uitsluitend tijdelijke kopieën. Productie is hiermee niet omgezet.
