from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from maintenance import resolve_prepared_artifact as module

NOW = datetime(2026, 12, 28, 18, tzinfo=timezone.utc)
SHA = 'a'*40


def metadata():
    return [dict(id=12),
        dict(id=45, workflow_id=12, status='completed', conclusion='failure',
             head_branch='main', head_repository={'full_name': 'owner/repo'},
             head_sha=SHA, run_attempt=1, created_at='2026-12-28T10:00:00Z'),
        dict(status='ahead', files=[]),
        dict(total_count=1, jobs=[dict(name='prepare-r2', status='completed', conclusion='success')]),
        dict(total_count=1, artifacts=[dict(id=78, name='sel-par-prepared-45-1', expired=False)])]


def resolve(monkeypatch, rows):
    responses = iter(deepcopy(rows))
    monkeypatch.setattr(module, 'request_with_retry', lambda *args, **kwargs: next(responses))
    return module.resolve(MagicMock(), 'owner/repo', '45', 'b'*40, now=NOW)


def test_failed_feature_run_can_supply_preparation_but_is_never_a_feature_release(monkeypatch):
    result = resolve(monkeypatch, metadata())
    assert result['artifact_name'] == 'sel-par-prepared-45-1'
    assert result['feature_release_verified'] is False


@pytest.mark.parametrize('bad', ['branch', 'repository', 'workflow', 'age', 'future',
                                'ancestry', 'failed_prepare', 'missing_prepare',
                                'expired', 'ambiguous', 'truncated_jobs', 'truncated_artifacts',
                                'contract', 'requirements', 'truncated_compare'])
def test_untrusted_or_unusable_preparation_is_rejected(monkeypatch, bad):
    rows = metadata()
    if bad == 'branch': rows[1]['head_branch'] = 'feature'
    if bad == 'repository': rows[1]['head_repository']['full_name'] = 'fork/repo'
    if bad == 'workflow': rows[1]['workflow_id'] = 999
    if bad == 'age': rows[1]['created_at'] = '2026-12-27T10:00:00Z'
    if bad == 'future': rows[1]['created_at'] = '2026-12-29T10:00:00Z'
    if bad == 'ancestry': rows[2]['status'] = 'diverged'
    if bad == 'failed_prepare': rows[3]['jobs'][0]['conclusion'] = 'failure'
    if bad == 'missing_prepare': rows[3] = dict(total_count=0, jobs=[])
    if bad == 'expired': rows[4]['artifacts'][0]['expired'] = True
    if bad == 'ambiguous': rows[4]['artifacts'] *= 2
    if bad == 'truncated_jobs': rows[3]['total_count'] = 1000
    if bad == 'truncated_artifacts': rows[4]['total_count'] = 1000
    if bad == 'contract': rows[2]['files'] = [dict(filename='maintenance/sel_par_direct.py')]
    if bad == 'requirements': rows[2]['files'] = [dict(filename='requirements-numerical.txt')]
    if bad == 'truncated_compare': rows[2]['files'] = [dict(filename='other.py')]*300
    with pytest.raises(ValueError):
        resolve(monkeypatch, rows)


@pytest.mark.parametrize('run_id', ['x', '1\nartifact_name=other', '-1', '0'])
def test_invalid_run_identity_never_contacts_github(monkeypatch, run_id):
    call = MagicMock()
    monkeypatch.setattr(module, 'request_with_retry', call)
    with pytest.raises(ValueError):
        module.resolve(MagicMock(), 'owner/repo', run_id, SHA)
    call.assert_not_called()


BASE_CONTRACT = '''import math
REQUIRED = ('close',)
def enrichment_plan(conn):
    return conn

def publish_input_manifest(conn, cutoff):
    return .8
'''


def test_release_body_only_is_compatible():
    changed = BASE_CONTRACT.replace('return .8', "from common.feature_coverage import publication_policy\n    return publication_policy")
    assert module.same_preparation_contract(BASE_CONTRACT, changed)


@pytest.mark.parametrize('changed', [
    BASE_CONTRACT.replace("('close',)", "('open',)"),
    BASE_CONTRACT.replace('return conn', 'return None'),
    BASE_CONTRACT.replace('import math', 'import os'),
    BASE_CONTRACT.replace('conn, cutoff', 'conn, cutoff=None'),
    BASE_CONTRACT.replace('publish_input_manifest', 'other'),
    BASE_CONTRACT + '\ndef another_calculation(): return 1\n',
    'invalid python here',
])
def test_calculations_imports_constants_and_signatures_remain_bound(changed):
    assert not module.same_preparation_contract(BASE_CONTRACT, changed)


def test_resolver_verifies_both_commit_contents_for_publication_only_change(monkeypatch):
    import base64
    def source(text):
        return dict(encoding='base64', size=len(text), content=base64.b64encode(text.encode()).decode())
    rows = metadata()
    rows[2]['files'] = [dict(filename='maintenance/sel_par_direct.py')]
    rows[3:3] = [source(BASE_CONTRACT), source(BASE_CONTRACT.replace('return .8', 'return .5'))]
    assert resolve(monkeypatch, rows)['artifact_id'] == 78
    rows[4] = source(BASE_CONTRACT.replace('return conn', 'return []'))
    with pytest.raises(ValueError, match='calculations changed'):
        resolve(monkeypatch, rows)


@pytest.mark.parametrize('payload', [{}, dict(encoding='base64',size=1,content='!'),
                                    dict(encoding='base64',size=2**21,content='x')])
def test_invalid_or_incomplete_contract_contents_fail_closed(payload):
    with pytest.raises(ValueError): module.contract_source(payload)
