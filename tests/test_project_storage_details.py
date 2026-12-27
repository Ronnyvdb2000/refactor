from datetime import datetime, timedelta, timezone
import pytest
from common.project_storage_details import details

NOW = datetime(2026, 12, 27, tzinfo=timezone.utc)
DUMP = 'project/v1/dumps/'+'a'*64+'.dump'


def entry(key, size=10, days=40):
    return dict(Key=key, Size=size, LastModified=NOW-timedelta(days=days))


def test_old_probe_stays_protected_and_only_proven_dump_is_candidate():
    rows = [entry(DUMP), entry('project/v1/probes/42/head.json'),
            entry('project/v1/probes/42/values/ab/value.json.gz', 20, 2)]
    report = details(rows, dict(status='planned', candidates=[DUMP]), NOW)
    assert report['dump_bytes'] == 10 and report['probe_bytes'] == 30
    assert report['dumps'][0]['cleanup_candidate']
    probe = report['probes'][0]
    assert probe['has_head'] and not probe['age_threshold_reached']
    assert not probe['cleanup_candidate'] and not probe['completion_verified']
    old = details([entry('project/v1/probes/43/head.json')], {}, NOW)['probes'][0]
    assert old['age_threshold_reached'] and not old['cleanup_candidate']
    assert not details(rows, dict(status='blocked', candidates=[DUMP]), NOW)['dumps'][0]['cleanup_candidate']


def test_invalid_or_duplicate_metadata_cannot_produce_partial_diagnostics():
    for rows in ([entry(DUMP), entry(DUMP)], [entry(DUMP, -1)], [entry(DUMP, days=-1)]):
        with pytest.raises(ValueError):
            details(rows, {}, NOW)
