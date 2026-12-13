"""A real schema-v2 manifest must validate without model dependencies installed."""
from datetime import date, timedelta
from pathlib import Path
import subprocess
import sys

import pytest
from common.selection_dates import technical_date


@pytest.mark.parametrize('day,expected', [
    ('2026-12-11','2026-12-11'), ('2026-12-12','2026-12-11'),
    ('2026-12-13','2026-12-11'), ('2026-12-14','2026-12-14'),
    ('2027-01-02','2027-01-01'),
])
def test_calendar_policy_keeps_weekend_and_year_boundaries(day,expected):
    assert technical_date(date.fromisoformat(day)).isoformat()==expected


def test_real_v2_validation_in_python_without_any_site_packages():
    root=Path(__file__).resolve().parents[1]
    script='''
import sys
sys.path.insert(0,sys.argv[1])
from datetime import datetime,timezone
from common.feature_pipeline import validate_feature_context
from common.run_manifest import PARTS
now=datetime(2026,12,13,9,tzinfo=timezone.utc)
day='2026-12-11'
context=dict(schema_version=2,status='ready',data_ready=True,
    selection_cutoff='2026-12-12',generated_at=now.isoformat(),
    source_run_id='9',source_run_attempt='1',source_sha='a'*40,
    rows_written=8,rows_by_date={day:8},readiness=dict(
        latest_selection_date=day,minimum_coverage=.8,required_parts=dict.fromkeys(PARTS,True),
        coverage_by_selection_date={day:dict(expected_tickers=10,valid_tickers=8,excluded_tickers=2,pending_tickers=0)}))
assert validate_feature_context(context,now=now) is context
context['readiness']['latest_selection_date']='2026-12-10'
try:validate_feature_context(context,now=now)
except ValueError:pass
else:raise AssertionError('Invalid release was admitted')
assert not any(k in sys.modules for k in ('numpy','pandas','common.model_inputs'))
print('real-v2-validated-without-site-packages')
'''
    result=subprocess.run([sys.executable,'-I','-S','-c',script,str(root)],text=True,capture_output=True,check=True)
    assert 'real-v2-validated-without-site-packages' in result.stdout
