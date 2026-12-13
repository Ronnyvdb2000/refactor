# Documentatie refactor

Aanvullende documentatie voor `Ronnyvdb2000/refactor`. Zie de [hoofdhandleiding](../readme.md) voor installatie, dataflow, workflows en LightGBM V2.

## Evaluatie en tickercorrecties

- [Actuele evaluatie en centrale statuslijst](EVALUATION.md) — bevestigd uitgevoerd, resterende verificatie en databeperkingen.
- [Historische evaluatie van 4 t/m 13 december](EVALUATION_history_20261204_13.md) — oude incidenten en toenmalige wachtstatussen.
- [Tickercorrecties mailbot](ticker_correcties_00mail.md)

## Uitvoering

- [Workflowconsolidatie en ingetrokken incidentroutes](workflow_consolidation.md)

- [Basisstrategieën: strats-map en gekoppelde workflows](../strats/README.md)
- [Weekly bots: structuur, weekgrenzen en rapportage](weekly.md)
- [TradingAgents: workflowcontrole, Groq-instellingen en beperkingen](tradingagents.md)

- [Onderhoud en backfills](maintenance.md)

- [Combineerders: structuur en inhoudelijke controle](combiners.md)

- [Scantempo en wachttijden](scantempo.md)
- [Volledig workflowoverzicht](workflow_planning.md)
- [Repo-vervolgcontrole en open punten — 19 november](controles/controle_repo_vervolg_20261119.md)
- [Generieke technicals: onvoldoende dekking en diagnose — 19 november](controles/controle_generieke_technicals_20261119.md)
- [Generieke fundamentals: runstatus en Telegram — 19 november](controles/controle_fundamentals_status_20261119.md)
- [Controle workflowplanning en gelijktijdige publicatie](controles/controle_workflow_planning_20261115.md)
- [Opslagintegriteit en herstarts](opslag_integriteit.md)
- [Forward returns, modelhorizons en 60d-controle](controles/controle_forward_modellen_20261115.md)
- [Modelinvoer: datum, dekking en veilige publicatie](model_inputs.md)

- [CatBoost: wekelijkse kandidaat-evaluatie](catboost.md)

- [Onderzoekslaag: signalen, risico en USD-allocatiesimulatie](quantify_principles.md)

- [Onderzoeksmandjes: opslag en opvolging](research_followup.md)

- [V3/V4: kwaliteitsblokkade en vergelijking met bestaande modellen](model_publication.md)

## Controlerapporten

Deze rapporten beschrijven de controle op de vermelde datum. Latere codewijzigingen kunnen de bevindingen veranderen.

| Rapport | Onderwerp |
| --- | --- |
| [controle_00greenblatt.md](controles/controle_00greenblatt.md) | Controle Greenblatt — 13 november 2026 |
| [controle_00mr.md](controles/controle_00mr.md) | Controle MR EOD en ORB — 13 november 2026 |
| [controle_00oshaughnessy.md](controles/controle_00oshaughnessy.md) | Controle bot_00oshaughnessy — 13 november 2026 |
| [controle_00supervar.md](controles/controle_00supervar.md) | Controle Superbot — 13 november 2026 |
| [controle_00ultmail.md](controles/controle_00ultmail.md) | Controle Ultimate-mailbot — 13 november 2026 |
| [controle_00vcp.md](controles/controle_00vcp.md) | Controle VCP — 13 november 2026 |
| [controle_00xxxV2.md](controles/controle_00xxxV2.md) | Controle GLOBAL ENGINE xxx V2 — 13 november 2026 |
| [controle_01beurssign.md](controles/controle_01beurssign.md) | Controle BeursSignalen — 14 november 2026 |
| [controle_01cointegr.md](controles/controle_01cointegr.md) | Controle Pairs Trading — 14 november 2026 |
| [controle_01hoogl.md](controles/controle_01hoogl.md) | Controle Hoogland GARP — 14 november 2026 |
| [controle_01kasstr.md](controles/controle_01kasstr.md) | Controle Kasstroom Onderwaardering — 14 november 2026 |
| [controle_01marktsent.md](controles/controle_01marktsent.md) | Controle Marktsentiment — 14 november 2026 |
| [controle_01repititief.md](controles/controle_01repititief.md) | Controle Seizoenseffecten — 14 november 2026 |
| [controle_01volhunter.md](controles/controle_01volhunter.md) | Controle Volatiele Dip-Scan — 14 november 2026 |

- [Controle weekly bots — 14 november 2026](controles/controle_weekly_20261114.md)

- [Weekly livecontrole en downloadherstel — 14 november 2026](controles/controle_weekly_live_20261114.md)
