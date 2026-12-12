import json
from unittest.mock import patch

import pytest

from maintenance import parameter_report


def test_saved_report_preserves_all_horizons_and_reports_partial_sources(tmp_path):
    (tmp_path / 'project_r2_daily_parameter.json').write_text(json.dumps(
        dict(step='parameter', status='completed')))
    (tmp_path / 'parameter_feature_build.json').write_text(json.dumps(
        dict(readiness=dict(source_coverage=dict(status='partial')))))
    for horizon in ('5d', '10d', '20d', '30d', '60d'):
        rows = [dict(ticker=f'TEST{i}', datum='2026-12-11T00:00:00',
                     score=0.1, koers=12.3) for i in range(10)]
        (tmp_path / f'a_par_model_{horizon}_picks.json').write_text(json.dumps(rows))
    report = parameter_report.build_report(tmp_path)
    assert 'Brondekking gedeeltelijk' in report
    assert report.count('score +0.100') == 50
    assert report.count('2026-12-11') == 5
    assert 'geen USD-conversie' in report
    from common import notify
    with patch.object(notify, 'send_telegram', return_value=True) as send:
        assert notify.send_telegram_report(report)
    assert ''.join(c.args[0] for c in send.call_args_list) == report
    assert all(len(c.args[0].encode('utf-16-le')) // 2 <= 3900
               for c in send.call_args_list)


def test_incomplete_publication_cannot_send_report(tmp_path):
    (tmp_path / 'project_r2_daily_parameter.json').write_text(json.dumps(
        dict(step='parameter', status='failed')))
    with pytest.raises(ValueError, match='did not complete'):
        parameter_report.build_report(tmp_path)


def test_missing_picks_do_not_rerun_model(tmp_path):
    (tmp_path / 'project_r2_daily_parameter.json').write_text(json.dumps(
        dict(step='parameter', status='completed')))
    with pytest.raises(ValueError, match='scoring is not repeated'):
        parameter_report.build_report(tmp_path)


def test_manual_report_recovery_cannot_start_scoring_or_restore():
    import yaml
    from pathlib import Path
    workflow=yaml.load(Path('.github/workflows/parameter_report_recovery.yml').read_text(),Loader=yaml.BaseLoader)
    assert set(workflow['on'])=={'workflow_dispatch'}
    assert set(workflow['jobs'])=={'recover-parameter-report'}
    assert workflow['name']!='A A Parameter-model'  # No downstream scoring/paper triggers.
    recovery=workflow['jobs']['recover-parameter-report']
    text=str(recovery)
    assert 'project-r2-writer' not in text
    assert 'project_r2_run' not in text
    assert 'score_once' not in text
    assert 'R2_SECRET' not in text and 'SUPABASE_DB_URL' not in text
    check=next(s for s in recovery['steps'] if s.get('id')=='source')['with']['script']
    assert "run.conclusion !== 'success'" in check
    assert "run.head_branch !== 'main'" in check
    assert 'a__parameter_model_production.yml' in check
