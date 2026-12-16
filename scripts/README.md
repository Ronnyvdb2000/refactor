# Scripts

Uitvoerbare tools voor voorbereiding en beheer van de tickerlijsten.

| Module | Doel | Workflow |
| --- | --- | --- |
| `scripts.bouw_generieke_technicals` | Hergebruikte indicatorfuncties; zelfstandige builder uitgefaseerd | Alleen stopmelding via `run_generieke_technicals.yml` |
| `scripts.bouw_generieke_fundamentals` | Hergebruikte fundamentenfuncties; zelfstandige builder uitgefaseerd | Alleen stopmelding via `run_generieke_fundamentals.yml` |
| `scripts.bouw_forward_returns` | Oude labelbuilder; geen actieve productieroute | Alleen stopmelding via `run_forward_returns.yml` |
| `scripts.bot_041mV2` | MRA Nitro-filter: bronlijsten beoordelen en master-, export- en delistedlijsten bijwerken | `run__filtertickersmungerV2.yml` |

Start vanuit de repository-root:

```bash
python -m scripts.bot_041mV2
```

Tickerbestanden staan onder `data/`, relatief aan de repository-root. De workflow behoudt zijn wekelijkse planning, handmatige start, Telegram-instellingen, Yahoo-wachtrij en publicatie van gegenereerde tickerlijsten. Importeren start geen scan; uitvoeren doet dat wel.


De drie `bouw_*`-modules zijn geen startcommando voor productie meer. Directe module-uitvoering verwijst naar de uitgefaseerde builder en stopt met een foutmelding. Ook hun workflows hebben geen cron en tonen bij handmatige start dezelfde verwijzing.

Gebruik [refresh_sel_par.yml](../.github/workflows/refresh_sel_par.yml) voor de actieve keten: [prepare_sel_par.py](../maintenance/prepare_sel_par.py) bereidt de invoer voor en [sel_par_direct.py](../maintenance/sel_par_direct.py) verrijkt `sel_par`, inclusief gerijpte rendementlabels. De oude featuretabellen worden niet meer door de losse builders aangevuld.

De bestanden zijn niet volledig dode code: de actieve voorbereiding, verrijking en technische backfill importeren nog indicator- en fundamentenfuncties uit `bouw_generieke_technicals.py` en `bouw_generieke_fundamentals.py`. Verwijder die modules pas na verplaatsing van deze gedeelde functies en aanpassing van hun imports en tests.
