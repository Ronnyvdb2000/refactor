# Centraal dashboard (eerste versie)

Start lokaal vanuit de repository:
```sh
python -m pip install -r requirements-dashboard.txt
python -m streamlit run dashboard/app.py --server.address 127.0.0.1
```

Download bestaande GitHub Actions-artifacts handmatig en plaats de JSON-bestanden
in results/ (pipeline_control.json, pipeline_alerts.json, project_r2_health.json)
en backtest-JSON in results/backtest-reports/. De rapportmap is instelbaar.
Geen automatische download, databaseverbinding, R2-herstel, workflowdispatch of
notificaties. Gebruik uitsluitend vertrouwde interne rapporten. Niet publiek
hosten: rapporten kunnen interne operationele gegevens bevatten.

De eerste versie toont opgeslagen pipeline- en gezondheidsrapporten en een
backtesttabel met bestaande benchmarklogica. Bestandswijziging is geen bewijs
van actualiteit. Selectiebots, afzonderlijke modelbeoordeling, paperposities,
automatische artifactverversing en hosting zijn vervolgwerk.
