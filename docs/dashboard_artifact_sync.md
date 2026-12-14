# Dashboard report synchronization

The hourly Dashboard reports workflow collects existing main-branch artifacts with actions: read and contents: read permissions. No R2 credentials, database restoration, or model runs. It searches up to 300 recent artifacts and limits downloads per artifact family. Only known JSON report filenames are extracted; missing reports are not invented. The manifest records sources and errors. A failed source run may contain useful diagnostics; report status remains authoritative.

For local use, authenticate GitHub CLI (gh) with Actions read access, then run:
```sh
python -m dashboard.artifact_sync --output results
python -m streamlit run dashboard/app.py --server.address 127.0.0.1
```
Alternatively download the dashboard-reports artifact from the workflow and point the dashboard at the extracted directory. This is not a hosted dashboard. Paper and model-specific report schemas are not yet integrated. Do not publish private report contents.
