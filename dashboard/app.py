"""Local read-only dashboard for exported Refactor reports."""
import json
from pathlib import Path
import streamlit as st
from analyses.backtest_report import excess, label, currency

ROOT = Path(__file__).resolve().parents[1]
st.set_page_config(page_title="Refactor | Dashboard", layout="wide")
st.title("Refactor | Centraal dashboard")
st.caption("Opgeslagen rapporten — geen live databaseverbinding of workflowstarts.")
root = Path(st.sidebar.text_input("Rapportmap", str(ROOT / "results"))).expanduser()
if st.sidebar.button("Vernieuwen"):
    st.rerun()

def read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON-object verwacht")
        return data
    except (OSError, ValueError) as exc:
        st.warning(f"{path.name}: niet beschikbaar of ongeldig ({type(exc).__name__})")
        return None

sync_path = root / 'dashboard_sync.json'
sync_manifest = read(sync_path) if sync_path.exists() else None
if sync_manifest:
    st.caption('Rapporten opgehaald: '+str(sync_manifest.get('collected_at', 'onbekend')))
    if sync_manifest.get('status') != 'collected':
        st.warning('Rapportverzameling: '+str(sync_manifest.get('status', 'onbekend'))+
                   '. Raadpleeg dashboard_sync.json voor ontbrekende bronnen of fouten.')


def provenance(path):
    from datetime import datetime, timezone
    if sync_manifest:
        source = sync_manifest.get('sources', {}).get(path.relative_to(root).as_posix())
        if source:
            st.caption(f"Bronrun: {source['run_id']} | artifact gemaakt: {source['created_at']} | "
                       f"broncommit: {source.get('source_sha', 'onbekend')} (geen bewijs van actuele productiegegevens)")
        else:
            st.warning('Dit lokale bestand is niet bevestigd door de laatste rapportverzameling.')
        return
    st.caption(f"Bron: {path.name} | lokaal bestand gewijzigd: "
               f"{datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()} "
               "(geen bewijs van actuele productiegegevens)")

pipeline, backtests, health, other = st.tabs(["Pipeline", "Backtests / modellen", "Database", "Overige bronnen"])
with pipeline:
    path = root / "pipeline_control.json"
    data = read(path)
    if data is not None:
        provenance(path)
        st.json(data, expanded=False)
    alerts = root / "pipeline_alerts.json"
    if alerts.exists():
        st.subheader("Telegram-bezorgstatus")
        data = read(alerts)
        if data is not None:
            provenance(alerts)
            st.json(data, expanded=False)
with backtests:
    paths = sorted((root / "backtest-reports").glob("*.json"))
    if not paths:
        st.info("Geen geëxporteerde backtestresultaten beschikbaar.")
    else:
        path = st.selectbox("Opgeslagen proef", paths, format_func=lambda p: p.stem)
        row = read(path)
        if row is not None:
            provenance(path)
            if not isinstance(row.get("config"), dict) or not isinstance(row.get("result"), dict) or not row.get("status"):
                st.error("Onvolledig backtestrapport.")
            else:
                result = row["result"]
                books = result.get("books") or {}
                st.subheader(str(row.get("run_key", path.stem)))
                st.write("Status:", row["status"], "| Horizon:", row["config"].get("horizon"),
                         "| Valuta:", currency(row))
                st.write("Periode:", result.get("valuation_start"), "–", result.get("valuation_end"),
                         "| Afgesloten:", result.get("closed_batches"), "/", result.get("planned_batches"))
                if row["status"] != "complete":
                    st.warning("Tussentijdse of ontbrekende uitkomst; geen definitieve uitslag.")
                rows = []
                for name, book in books.items():
                    delta = excess(books, name) if name != "benchmark" else None
                    rows.append({"Portefeuille": label(row, name),
                                 "Netto %": book.get("net_return_pct"),
                                 "Verschil index (pp)": float(delta) if delta is not None else None,
                                 "Max. terugval %": book.get("max_drawdown_pct"),
                                 "Eindwaarde": book.get("ending_equity"),
                                 "Gewaardeerd t/m": book.get("valued_through")})
                if rows:
                    st.dataframe(rows, hide_index=True)
                else:
                    st.info("Geen geldige rendementsberekening beschikbaar.")
                st.caption("Historische reconstructie; vergelijk uitsluitend binnen dezelfde proef. Ontbrekende cijfers zijn geen nul.")
                st.write("Broncommit:", row.get("source_sha"), "| Bijgewerkt:", row.get("updated_at"))
with health:
    path = root / "project_r2_health.json"
    data = read(path)
    if data is not None:
        provenance(path)
        st.write("Opgeslagen status:", data.get("status", "onbekend"), "| Peildatum:", data.get("cutoff"))
        st.json(data, expanded=False)
with other:
    st.info("Selectiebots, afzonderlijke modelbeoordeling en paperposities zijn nog niet aangesloten. Geen fictieve cijfers.")
