import hashlib
import io
from uuid import uuid4

import pytest
from botocore.exceptions import ClientError

from common.backtest_storage import R2Store
from common.project_journal import Journal


class MemoryS3:
    def __init__(self):
        self.values = {}
        self.lose_head_ack = False
        self.fail_head = False

    def get_object(self, Bucket, Key):
        if Key not in self.values:
            raise ClientError({'Error': {'Code':'NoSuchKey'},
                               'ResponseMetadata': {'HTTPStatusCode':404}}, 'GetObject')
        raw, etag = self.values[Key]
        return dict(Body=io.BytesIO(raw), ETag=etag)

    def put_object(self, Bucket, Key, Body, IfMatch=None, IfNoneMatch=None, **kwargs):
        previous = self.values.get(Key)
        if ((IfMatch is not None and (previous is None or previous[1] != IfMatch))
                or (IfNoneMatch == '*' and previous is not None)):
            raise ClientError({'Error': {'Code': 'PreconditionFailed'},
                               'ResponseMetadata': {'HTTPStatusCode': 412}}, 'PutObject')
        if Key.endswith('head.json') and self.fail_head:
            raise OSError('storage unavailable')
        self.values[Key] = (Body, hashlib.sha256(Body).hexdigest())
        if Key.endswith('head.json') and self.lose_head_ack:
            raise OSError('response lost after durable PUT')


@pytest.fixture
def journal():
    return Journal(R2Store(MemoryS3(), 'private-test', 'project/v1/transactions'))


def test_committed_chain_is_recoverable_and_retry_is_identical(journal):
    first, etag = journal.initialize('a' * 64)
    identity = str(uuid4())
    second = journal.append(first, etag, identity, {'changes': ['insert']})
    assert journal.append(first, etag, identity, {'changes': ['insert']}) == second
    row = journal.transaction(second[0])
    assert row['payload'] == {'changes': ['insert']} and row['previous'] is None
    third, _ = journal.append(*second, str(uuid4()), {'changes': ['delete']})
    assert journal.transaction(third)['previous'] == second[0]['transaction']
    assert journal.objects.read(journal.transaction(third)['previous']) == row


def test_stale_writer_cannot_overwrite_winner(journal):
    initial = journal.initialize('a' * 64)
    winner = journal.append(*initial, str(uuid4()), {'changes': [1]})
    with pytest.raises(ClientError):
        journal.append(*initial, str(uuid4()), {'changes': [2]})
    assert journal.read() == winner


def test_lost_head_response_is_reconciled(journal):
    initial = journal.initialize('a' * 64)
    journal.objects.client.lose_head_ack = True
    saved = journal.append(*initial, str(uuid4()), {'changes': [1]})
    assert journal.read() == saved


def test_failed_head_does_not_acknowledge_or_change_boundary(journal):
    initial = journal.initialize('a' * 64)
    journal.objects.client.fail_head = True
    with pytest.raises(OSError):
        journal.append(*initial, str(uuid4()), {'changes': [1]})
    assert journal.read() == initial


def test_same_transaction_with_different_payload_is_rejected(journal):
    initial = journal.initialize('a' * 64)
    identity = str(uuid4())
    winner = journal.append(*initial, identity, {'changes': [1]})
    with pytest.raises(ClientError):
        journal.append(*initial, identity, {'changes': [2]})
    assert journal.read() == winner


def test_bad_configuration_and_payload_never_publish(journal):
    with pytest.raises(ValueError):
        Journal(R2Store(MemoryS3(), 'private-test', 'backtests/v1'))
    initial = journal.initialize('a' * 64)
    for identity, payload in [('bad', {'changes': [1]}), (str(uuid4()), {}),
                              (str(uuid4()), {'changes': [float('nan')]})]:
        with pytest.raises(ValueError):
            journal.append(*initial, identity, payload)
    assert journal.read() == initial


def test_publication_workload_counts_confirmed_changes_once(journal):
    first = journal.initialize('a'*64)
    identity = str(uuid4())
    journal.objects.client.lose_head_ack = True
    second = journal.append(*first, identity, {'changes': [1, 2]})
    journal.append(*first, identity, {'changes': [1, 2]})
    assert journal.publication_metrics == dict(status='confirmed', checkpoint='a'*64, changes=2)
    journal.append(*second, str(uuid4()), {'changes': [3]})
    assert journal.publication_metrics['changes'] == 3


def test_failed_publication_does_not_count_workload(journal):
    first = journal.initialize('a'*64)
    journal.objects.client.fail_head = True
    with pytest.raises(OSError):
        journal.append(*first, str(uuid4()), {'changes': [1]})
    assert journal.publication_metrics is None
