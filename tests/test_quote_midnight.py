"""Een run die na admissie middernacht UTC passeert, mag niet crashen."""
import json
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from common import central_quote_reader, provider_subset
from common.shared_quotes import QuoteSnapshotExpired, canonical, digest

ADMITTED = datetime(2026, 12, 30, 23, 58, tzinfo=timezone.utc)


def package(folder, available):
    raw = canonical(dict(version=1, available_at=available.isoformat(), years=2,
                         entries={}, unavailable=['AAA']))
    (folder / 'manifest.json').write_bytes(raw)
    (folder / 'manifest.sha256').write_text(digest(raw))


def test_central_data_is_released_after_midnight(monkeypatch, tmp_path):
    package(tmp_path, ADMITTED)
    monkeypatch.setenv('CENTRAL_QUOTES_PATH', str(tmp_path))
    consumed, frame = central_quote_reader.prepared(['AAA'], now=ADMITTED + timedelta(minutes=1))
    assert consumed == ['AAA']
    consumed, frame = central_quote_reader.prepared(['AAA'], now=ADMITTED + timedelta(minutes=6))
    assert consumed == [] and frame.empty


def test_future_central_data_still_fails(monkeypatch, tmp_path):
    package(tmp_path, ADMITTED)
    monkeypatch.setenv('CENTRAL_QUOTES_PATH', str(tmp_path))
    with pytest.raises(ValueError, match='future'):
        central_quote_reader.prepared(['AAA'], now=ADMITTED - timedelta(minutes=1))


def test_expired_subset_uses_provider_route(monkeypatch, tmp_path):
    (tmp_path / 'manifest.json').write_text(json.dumps({}))

    def expired(value, now):
        raise QuoteSnapshotExpired(value)
    monkeypatch.setattr(provider_subset, 'validate_manifest', expired)
    monkeypatch.setattr(provider_subset, 'policy', lambda: {'activation': 'limited_live_subset'})
    asked = []

    def remaining(names):
        asked.extend(names)
        return pd.DataFrame()
    provider_subset.history(tmp_path, ['AAPL', 'ABI.BR'], period='2y', start=None, end=None,
                            auto_adjust=True, consumer='bot_00mr-eod', remaining=remaining)
    assert asked == ['AAPL', 'ABI.BR']
    monkeypatch.setenv('SHARED_QUOTES_SUBSET_PATH', str(tmp_path))
    monkeypatch.setenv('SHARED_QUOTES_CONSUMER', 'bot_00mr-eod')
    monkeypatch.setattr(provider_subset, 'live_symbols', lambda: ['AAPL'])
    consumed, frame = provider_subset.prepared_daily(['AAPL'], 'bot_00mr-eod')
    assert consumed == [] and frame.empty
