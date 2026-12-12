"""Read-only planning must never reserve or mutate the publication boundary."""
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
import yaml

from common.backtest_storage import MARKER, R2Store
from common.project_journal import Journal
from maintenance.project_r2_checkpoint_plan import inspect
from test_project_journal import MemoryS3


def setup_journal(changes=1, *, packed=False):
    client = MemoryS3()
    journal = Journal(R2Store(client, 'private-test', 'project/v1/transactions'))
    if packed:
        journal.rows.batch_bytes = 128
    head = journal.initialize('a'*64)
    if changes:
        head = journal.append(*head, str(uuid4()), dict(changes=[
            dict(old=None, new='{"value":"'+'x'*180+'"}') for _ in range(changes)], sequences=[]))
    config = dict(checkpoint_reference={MARKER: dict(sha256='a'*64)},
                  compact_after_transactions=1000, compact_after_recovery_changes=3,
                  compact_after_recovery_seconds=120)
    return journal, config


def readonly(journal):
    def forbidden(*args, **kwargs):
        raise AssertionError('Planning attempted a write')
    journal.objects.client.put_object = forbidden


@pytest.mark.parametrize('count,packed,status', [(0,False,'not_due'),
    (1,False,'requires_recovery_measurement'), (3,False,'due'), (5,True,'due')])
def test_readonly_metadata_plan_counts_without_hydrating_or_publishing(count, packed, status):
    journal, config = setup_journal(count, packed=packed)
    expected = deepcopy(journal.read())
    readonly(journal)
    original = journal.objects.client.get_object
    def metadata_only(**kwargs):
        assert '/values/' not in kwargs['Key']  # Neither change batches nor row parts needed.
        return original(**kwargs)
    journal.objects.client.get_object = metadata_only
    report = inspect(journal, config)
    assert report['status'] == status
    assert report['changes'] == count and report['transactions'] == bool(count)
    assert report['recovery_seconds'] is None and report['database_health'] == 'not_checked'
    assert report['advisory'] is True and report['head_unchanged'] is True
    assert journal.read() == expected


def test_moving_head_is_stale_instead_of_current_recommendation(monkeypatch):
    journal, config = setup_journal(3)
    original = journal.read
    calls = []
    def moving():
        head, etag = original()
        calls.append(1)
        return head, etag if len(calls) == 1 else 'new-etag'
    monkeypatch.setattr(journal, 'read', moving)
    readonly(journal)
    report = inspect(journal, config)
    assert report['status'] == 'stale' and not report['head_unchanged']


def test_corrupt_chain_cannot_produce_a_plan():
    journal, config = setup_journal(1)
    head, etag = journal.read()
    record = journal.transaction(head, hydrate=False)
    record['previous'] = head['transaction']  # Sequence zero must have no parent.
    head['transaction'] = journal.objects.write(record)
    journal._publish(head, etag)
    readonly(journal)
    with pytest.raises(ValueError, match='Invalid project journal head'):
        inspect(journal, config)


def test_checkpoint_plan_and_database_routes_keep_separate_locks():
    workflow = yaml.load(Path('.github/workflows/project_r2_checkpoint.yml').read_text(), Loader=yaml.BaseLoader)
    assert workflow['on']['workflow_dispatch']['inputs']['mode']['default'] == 'plan'
    planner = workflow['jobs']['plan-r2']
    assert planner['concurrency']['group'] == 'project-r2-checkpoint-plan-${{ github.ref }}'
    assert planner['concurrency']['queue'] == 'max'
    assert planner['if'] == "github.ref == 'refs/heads/main' && inputs.mode == 'plan'"
    assert all('project-postgres' not in step.get('uses', '') for step in planner['steps'])
    assert any('maintenance.project_r2_checkpoint_plan' in s.get('run','') for s in planner['steps'])
    publisher = workflow['jobs']['checkpoint-r2']
    assert publisher['concurrency']['group'] == 'project-r2-writer'
    assert publisher['if'] == "github.ref == 'refs/heads/main' && inputs.mode != 'plan'"
    assert any('--compact-now' in s.get('run','') for s in publisher['steps'])


def test_duplicate_transaction_identity_is_rejected():
    journal, config = setup_journal(1)
    head = journal.read()
    identity = journal.transaction(head[0], hydrate=False)['id']
    journal.append(*head, identity, dict(changes=[], sequences=[]))
    readonly(journal)
    with pytest.raises(ValueError, match='duplicate transaction identity'):
        inspect(journal, config)


def test_planning_budget_rejects_unbounded_journal_before_download(monkeypatch):
    journal, config = setup_journal(1)
    head, etag = journal.read()
    head['sequence'] = 100001
    monkeypatch.setattr(journal, 'read', lambda: (head, etag))
    monkeypatch.setattr(journal, 'transaction', lambda *a, **k: pytest.fail('Downloaded unbounded history'))
    readonly(journal)
    with pytest.raises(ValueError, match='bounded planning budget'):
        inspect(journal, config)
