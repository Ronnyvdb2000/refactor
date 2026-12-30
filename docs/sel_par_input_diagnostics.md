# Diagnostiek bij afgewezen vrijgave van de featurebouw

`results/sel_par_input_diagnostics.json` wordt geschreven **voordat** de vrijgavecontrole
beslist (`publish_input_manifest`). Het bestand verandert nooit welke rijen worden vrijgegeven;
het verklaart alleen waarom rijen worden afgewezen.

## Bestaande velden
- `coverage`: per selectiedatum het aantal verwachte, geldige, uitgesloten en openstaande tickers.
- `rejection_reasons`: per selectiedatum een telling per afwijzingsreden.
- `rejected_snapshots`: per afgewezen ticker de redenen en de gevonden technische datum.

## Nieuwe velden
- `rejection_context[<selectiedatum>]`
  - `technical_dates`: bij `wrong_technical_date` de technische datum die wel gevonden werd, met aantallen.
    Een datum waarop nergens een koersbar bestaat (beursfeestdag) toont zich hier als één vorige datum.
  - `exchanges[<reden>][<beurssuffix>]`: aantallen per reden en beurs (`US` = geen suffix).
- `price_diagnostics[<selectiedatum>]`: oorzaak van `invalid_selection_price`, bepaald uit `public.selecties`.
  - `no_positive_price`: alle bronprijzen ontbreken of zijn <= 0.
  - `multiple_prices`: meerdere verschillende positieve prijzen voor dezelfde ticker en dag
    (strategieën zijn het oneens; `sel_par` maakt hiervan `NULL`). `spread_pct` toont mediaan, p95 en maximum
    van het verschil tussen laagste en hoogste prijs in procent.
  - `single_price_but_invalid`: één positieve bronprijs, toch ongeldig in `sel_par` (onverklaard; nader onderzoeken).
  - `not_found_in_selecties`: ticker/dag komt niet voor in `selecties` binnen hetzelfde datumvenster.
  - Bij een mislukte meting staat er `{"error": "<fouttype>"}` en blijft de vrijgave ongewijzigd.

## Wat dit niet doet
- Het past geen koersen, datumregels of drempels aan.
- Het toont geen oorzaak voor andere redenen dan `wrong_technical_date` (via `rejection_context`) en
  `invalid_selection_price` (via `price_diagnostics`).
