# Dependencies

Gebruik Python 3.11, zoals de productie- en CI-workflows. Installeer uitsluitend
het profiel van de gewenste taak; alle profielen samenvoegen geeft conflicterende
modelversies en onnodig zware installaties.

| Profiel | Gebruik |
|---|---|
| `requirements.txt` | Standaard bots, inclusief sentiment en statistische analyse |
| `requirements-source-bots.txt` | Koersdownloads en bronbots |
| `requirements-analysis.txt` | Statistische analyse en model-IO |
| `requirements-paper.txt` | Paper-cyclus, beurskalenders en objectopslag |
| `requirements-dashboard.txt` | Afzonderlijke dashboardomgeving |
| `requirements-ci.txt` | Paper-omgeving en bestaande ML-vergelijkingsomgeving plus tests |
| `requirements-numerical.txt` | Gedeelde numerieke versies; geen volledig taakprofiel |
| `requirements-model-io.txt`, `requirements-object-storage.txt` | Kleine IO-profielen |
| `requirements-xgboost.txt`, `requirements-xgboost-legacy.txt` | Afzonderlijke bestaande XGBoost-versies |
| `requirements-lightgbm.txt`, `requirements-catboost.txt` | Productiemodellen |
| `requirements-elastic-net.txt`, `requirements-extra-trees.txt` | Numerieke backtests |
| `requirements-europe.txt`, `requirements-europe-ml.txt`, `requirements-ml-research.txt` | Europese backtests en geïsoleerde ML-vergelijking |
| `requirements-tradingagents.txt` | Afzonderlijke pandas 3-omgeving met TradingAgents op commit-SHA |

`requirements-runtime-constraints.txt` fixeert gedeelde directe dependencies en
includeert de numerieke constraints. Een constraint installeert zelf geen pakket:
een IO-taak krijgt dus niet automatisch de volledige numerieke omgeving.
De bestaande profielbestanden blijven de pakketten selecteren. Workflowcommando's
gebruiken dezelfde constraints, ook als zij losse pakketten installeren.
TradingAgents gebruikt wegens pandas 3 een afzonderlijk, direct gepind profiel.

De niet meer geïmporteerde pakketten `pandas_ta`, `newsapi-python` en
`python-telegram-bot` zijn uit het standaardprofiel verwijderd. Telegram-verkeer
in deze repository gebruikt de bestaande HTTP-client. Requirements gebruiken LF;
`.gitattributes` bewaakt dit bij toekomstige wijzigingen.

Dit fixeert de directe dependencies. Transitieve dependencies zijn niet volledig
vergrendeld: dit is geen volledige lockfile voor iedere omgeving.

## Omvang en scheiding

Op 16 december 2026 staan 19 `requirements-*.txt` en één `requirements.txt`
in de hoofdmap. Dat zijn niet twintig zelfstandige omgevingen: de verzameling
bevat taakprofielen, gedeelde bouwstenen en constraints. Het aantal bestanden
alleen toont geen overbodige dependencies aan. Controleer vóór samenvoegen de
workflowgebruikers, geneste includes en conflicterende model-/pandas-versies.

## Versies bijwerken

1. Wijzig gedeelde directe versies in het constraintsbestand, numerieke versies
   in `requirements-numerical.txt`, estimatorversies in hun eigen profiel.
2. Controleer met Python 3.11 de betrokken installatiecombinaties, bijvoorbeeld
   `python -m pip install --dry-run --ignore-installed -r requirements-ci.txt`.
   Controleer TradingAgents in een afzonderlijke omgeving.
3. Installeer in een schone omgeving, voer `python -m pip check` uit en daarna
   `python -m maintenance.check_numerical_environment` en `python -m pytest tests -q`.
4. Laat de GitHub-controles slagen voordat productie de wijziging overneemt.

Wijzigingen aan requirements en hun geneste constraints tellen mee in bestaande
reproduceerbaarheidshashes. Een bevroren proef kan daardoor een nieuwe receptversie
vereisen; bestaande resultaten worden niet herschreven.
