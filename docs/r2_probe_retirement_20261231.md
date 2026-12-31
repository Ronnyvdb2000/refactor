# Afgeronde R2-proeven verwijderd — 31 december 2026

Gecontroleerd vanaf main `2103c8bdc00c2247f799b1be5e444f1fcd0ecc9f`.
De onderstaande proeven waren afgerond, gepauzeerd en uitsluitend gekoppeld aan
oude ontwikkelbranches. GitHub bevestigt hun geslaagde eindruns. Tijdens de
opruimcontrole waren geen bijbehorende actieve of wachtende runs aanwezig.

| Afgerond traject | Geslaagde verificatie | Verwijderd |
| --- | --- | --- |
| Eerste shadow-export en geïsoleerde restore | [46269115441](https://github.com/Ronnyvdb2000/refactor/actions/runs/46269115441) | `project_r2_shadow.yml`, `project_r2_shadow.py`, `project_r2_shadow_request.json` |
| Eerste echte commit en herstart | [46360566273](https://github.com/Ronnyvdb2000/refactor/actions/runs/46360566273) | `project_r2_runtime_probe.yml`, `project_r2_runtime_probe.py`, `project_r2_runtime_probe_request.json` |
| Bootstrap, voortgang, compaction en geïsoleerde cleanupfixture | [46532784465](https://github.com/Ronnyvdb2000/refactor/actions/runs/46532784465) | `project_r2_bootstrap_probe.yml`, `project_r2_bootstrap_worker.py`, `project_r2_cleanup_probe.py`, `project_r2_bootstrap_probe_request.json` |

De workflows stonden onder `.github/workflows`, de Python-modules onder
`maintenance` en de aanvraagbestanden onder `config`. De modules hadden buiten
deze verwijderde workflows geen aanroepen of imports in actieve code, lokale
acties, configuratie of tests. Verouderde padfilters in `project_r2_tests.yml`
zijn bijgewerkt. Alle bestaande testbestanden en testopdrachten blijven behouden.

## Bewust behouden

- Productie-uitvoering en invoer: `project_r2_run`, `project_r2_daily_step`,
  sourcevoorbereiding, paper-cyclus en checkpoints.
- Opslagveiligheid en herstel: cleanup, retentie, purge recovery, privileges,
  native terugkeer, health-, opslag- en gereedheidscontroles.
- Andere probe-modules: deze worden nog door regressietests of andere
  verificatiehulpmiddelen geïmporteerd. De paper-probe bevat bijvoorbeeld
  `discard`, dat meerdere andere herstelproeven gebruiken.
- Activatie- en terugkeergereedschap: gepauzeerd, maar nog deel van de geteste
  migratie- en herstelprocedures.

Oude gedateerde inventarissen en rapporten blijven historisch bewijs. Namen van
verwijderde bestanden daarin beschrijven de toenmalige toestand. De verwijderde
bronbestanden blijven via bovenstaande main-commit in Git terug te vinden.
Deze wijziging verwijdert uitsluitend repositorybestanden; opgeslagen
checkpoints, manifests, objecten en GitHub-runhistorie worden niet aangepast.
