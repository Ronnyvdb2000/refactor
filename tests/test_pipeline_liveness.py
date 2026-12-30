from datetime import datetime, timedelta, timezone
from maintenance.pipeline_liveness import may_hold_sources

def test_missing_dependencies_never_wait_for_their_feature_consumer():
    now=datetime(2026,12,30,6,tzinfo=timezone.utc)
    run=dict(status='in_progress',created_at=now.isoformat())
    for key in ('missing','failed_sources','active'):
        assert not may_hold_sources(run,{key:['source']},now)

def test_feature_priority_is_bounded_even_when_sources_are_complete():
    now=datetime(2026,12,30,6,tzinfo=timezone.utc)
    assert may_hold_sources(dict(status='in_progress',created_at=now.isoformat()),{},now)
    for minutes in (15,120):
        assert not may_hold_sources(dict(status='in_progress',created_at=(now-timedelta(minutes=minutes)).isoformat()),{},now)
    assert not may_hold_sources(dict(status='completed',created_at=now.isoformat()),{},now)
    assert not may_hold_sources(dict(status='queued',created_at='invalid'),{},now)
