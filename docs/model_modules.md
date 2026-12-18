# Indeling van de modelmodules

De drie bestaande toegangspunten behouden hun publieke functies, configuratie,
CLI-opties en workflowcommando's. De berekeningen en foutafhandeling zijn bij
het opsplitsen behouden; de wijziging introduceert geen nieuw trainingsmodel.

| Toegangspunt | Afgesplitste module | Verantwoordelijkheid |
| --- | --- | --- |
| `models/xLightgbmV2.py` | `models/lightgbm_v2_data.py` | SQL-invoer, preflight, horizonvoorbereiding en gescheiden trainings-/validatieperioden |
| `models/xLightgbmV2.py` | `models/lightgbm_v2_reporting.py` | Samenvatting, Telegram- en e-mailrapportage |
| `models/score_xgboost.py` | `models/xgboost_score_storage.py` | Databaseverbinding, schema, selecties, scoreopslag en runregistratie |
| `models/score_xgboost.py` | `models/xgboost_score_reporting.py` | Topselecties, console-, Telegram- en e-mailrapportage |
| `models/xgboostV3.py` | `models/xgboost_v3_artifacts.py` | Validatie, atomaire modelopslag en opruimen van ongeldige placeholders |
| `models/xgboostV3.py` | `models/xgboost_v3_reporting.py` | Modelstatus, waarschuwingen en berichten |

De toegangspunten bevatten de trainings-/scoringsorkestratie en geven hun actuele
instellingen en hulpfuncties door als expliciete keywordargumenten. Daarmee
blijven bestaande imports en tests die bijvoorbeeld `MODEL_DIR`, `TOP_N`, de
publicatievalidator of de invoercontrole vervangen geldig. De nieuwe modules
importeren de toegangspunten niet terug. Er is geen gekopieerde configuratie
of verborgen synchronisatie van moduleglobals.

De toegangspunten zijn nu respectievelijk 1.606, 1.310 en 1.168 regels,
waar ze vóór deze wijziging 2.429, 2.271 en 1.828 regels telden. Een verdere
opsplitsing van de trainingsorkestratie kan apart worden beoordeeld.

## Bestaande workflowrechten en Graham-tests

Op basiscommit `932098a` (PR #138) hebben alle 112 workflows al een expliciete
standaard `permissions: {contents: read}`. Schrijfrechten worden per job verleend
en begrensd door `.github/workflow-security-policy.json`.
`tests/test_workflow_security.py` controleert zowel ontbrekende standaardrechten
als niet-goedgekeurde contents-schrijvers. De oorspronkelijke constatering van
32 workflows zonder blok geldt daardoor niet meer voor deze versie.

`tests/test_00graham.py` staat eveneens al op deze basiscommit en test scoring,
ontbrekende/ongeldige financiële gegevens, providerfouten, gedeeltelijke scans,
opslagfouten, een leeg universum en rapportage. Deze tests gebruiken nagebootste
bronnen en versturen geen berichten.

## Verificatie

`tests/test_model_module_boundaries.py` controleert de configureerbare
rapportlimieten, drempels, uitvoerpaden en databaseconnector, evenals het bewaren
van de oorspronkelijke leesfout wanneer ook rollback faalt. De bestaande
modeltests controleren onder meer de trainingsgrenzen, invoerherkomst,
publicatieblokkades en het behoud van geldige modelbestanden bij fouten.

```bash
python -m pip install -r requirements-ci.txt
python -m pytest tests/test_model_module_boundaries.py tests/test_model_layout.py \
  tests/test_model_inputs.py tests/test_xgboost_training_horizons.py \
  tests/test_model_publication.py tests/test_lightgbm_v2_preflight.py \
  tests/test_workflow_security.py tests/test_00graham.py -q
```

De volledige offline testset draait bij pull requests via
`.github/workflows/model_layout_checks.yml`. Lokale tests bevestigen geen nieuwe
productietraining, externe bezorging of voorspellende meerwaarde.
