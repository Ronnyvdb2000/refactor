"""CAN SLIM adapter for checked preparation, atomic publication and reporting."""
from strats import bot_00cs as engine


MODUS_CFG = {'live': dict(
    bestand_suffix='', strategie='bot_00cs', top_n=20000,
    day_snapshot_policy='first_observation',
    max_prepared_rows=20000, max_prepared_age_seconds=90*60,
    scan_settings=dict(engine.CS_CFG), start_capital=engine.START_CAPITAL,
    risk_fraction=engine.RISICO_PCT_PER_TRADE,
)}


def bouw_bestandslijst(suffix):
    return engine.bouw_bestandslijst()


def label_voor(filename):
    return engine.label_voor(filename)


def load_tickers_from_file(filename):
    return engine.load_tickers_from_file(filename)


def run_engine(mode, *, store_selection, telegram, email):
    if mode != 'live':
        raise ValueError('Prepared CAN SLIM supports live scans only')
    return engine.run_live_engine(
        store_selection=store_selection,
        telegram=lambda body, **options: telegram(body), email=email)


def send_telegram_report(body):
    # Prepared messages include both Markdown signals and plain status reports.
    # Plain delivery preserves their text without interpreting provider symbols.
    return engine.send_telegram(body, parse_mode=None)


def send_email(subject, body):
    return engine.send_email(subject, body)
