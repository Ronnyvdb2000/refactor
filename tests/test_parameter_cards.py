import json
import sys
from unittest.mock import patch

from maintenance import parameter_report


def test_preview_preserves_horizons_dates_missing_price_and_partial_coverage(tmp_path):
    (tmp_path / 'project_r2_daily_parameter.json').write_text(
        json.dumps(dict(step='parameter', status='completed')))
    (tmp_path / 'parameter_feature_build.json').write_text(json.dumps(
        dict(readiness=dict(source_coverage=dict(status='partial')))))
    for horizon, day, score, price in [('5d', '2026-12-11', .12, 12),
                                      ('10d', '2026-12-11', -.04, None),
                                      ('30d', '2026-12-10', .09, 11)]:
        (tmp_path / f'a_par_model_{horizon}_picks.json').write_text(json.dumps([
            dict(ticker='TEST', datum=day, score=score, koers=price)]))
    with patch.object(sys, 'argv', ['report', '--directory', str(tmp_path), '--preview-cards']), \
         patch.object(parameter_report, 'send_telegram_report') as send:
        parameter_report.main()
    send.assert_not_called()
    result = json.loads((tmp_path / 'parameter_cards_preview.json').read_text())
    assert result['preview_only'] is True
    assert len(result['cards']) == 2  # Different decision dates never merge.
    first = result['cards'][0]
    assert [r['score'] for r in first['horizons']] == [.12, -.04]
    assert first['horizons'][1]['selection_price'] is None
    assert first['validity'] == 'not_assessed'
    assert first['evidence'] == [] and first['risks'] == []
    assert 'Brondekking gedeeltelijk' in (tmp_path / 'parameter_cards_preview.md').read_text()


def test_send_preview_sends_exact_saved_text_once(tmp_path):
    (tmp_path / 'project_r2_daily_parameter.json').write_text(
        json.dumps(dict(step='parameter', status='completed')))
    (tmp_path / 'a_par_model_5d_picks.json').write_text(json.dumps([
        dict(ticker='TEST', datum='2026-12-11', score=.12, koers=12)]))
    with patch.object(sys, 'argv', ['report', '--directory', str(tmp_path),
                                   '--preview-cards', '--send-preview']), \
         patch.object(parameter_report, 'send_telegram_report', return_value=True) as send:
        parameter_report.main()
    saved = (tmp_path / 'parameter_cards_preview.md').read_text()
    send.assert_called_once_with(saved[:-1])


def test_send_preview_requires_preview_mode():
    import pytest
    with patch.object(sys, 'argv', ['report', '--send-preview']), \
         patch.object(parameter_report, 'send_telegram_report') as send:
        with pytest.raises(SystemExit):
            parameter_report.main()
    send.assert_not_called()
