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
