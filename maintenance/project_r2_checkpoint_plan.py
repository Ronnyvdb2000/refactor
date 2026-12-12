"""Advisory journal-only checkpoint planning; never acquires a writer or SQL connection."""
import argparse
import json
import os
from pathlib import Path
from uuid import UUID

from common.backtest_storage import R2Store, store
from common.project_configuration import backend
from common.project_journal import Journal
from common.project_row_objects import BATCH_ENCODING
from maintenance.project_r2_run import checkpoint_limits, checkpoint_reference

MAX_TRANSACTIONS = 100000


def inspect(journal, config):
    limits = checkpoint_limits(config)
    threshold = config.get('compact_after_transactions', 0)
    if type(threshold) is not int or (threshold != 0 and not 1000 <= threshold <= MAX_TRANSACTIONS):
        raise ValueError('Invalid checkpoint transaction threshold')
    head, etag = journal.read()
    checkpoint_reference(config, head)
    if head['sequence'] > MAX_TRANSACTIONS:
        raise ValueError('Journal exceeds bounded planning budget')
    node, changes, identities = head, 0, set()
    while node['sequence']:
        record = journal.transaction(node, hydrate=False)
        identity = record['id']
        if str(UUID(identity)) != identity or identity in identities:
            raise ValueError('Invalid or duplicate transaction identity')
        identities.add(identity)
        payload = record['payload']
        journal.rows.validate_payload(payload)
        # Read verified transaction metadata, not large row parts/change batches.
        # Their contents are still checked by actual recovery before publication.
        changes += payload['change_count'] if payload.get('encoding') == BATCH_ENCODING else len(payload['changes'])
        node = dict(version=1, checkpoint=head['checkpoint'], sequence=node['sequence']-1,
                    transaction=record['previous'])
        Journal.validate(node)
    reasons = []
    if threshold and head['sequence'] >= threshold:
        reasons.append('transactions')
    if limits['compact_after_recovery_changes'] and changes >= limits['compact_after_recovery_changes']:
        reasons.append('journal_changes')
    current, current_etag = journal.read()
    stable = current == head and current_etag == etag
    # No SQL replay: a below-volume journal can still exceed the recovery-time
    # limit. Do not label an unmeasured recovery as fast or quality-approved.
    status = 'stale' if not stable else ('due' if reasons else (
        'requires_recovery_measurement' if head['sequence'] and limits['compact_after_recovery_seconds'] else 'not_due'))
    return dict(status=status, advisory=True, head=head, head_etag=etag,
                head_unchanged=stable, transactions=head['sequence'], changes=changes,
                reasons=reasons, recovery_seconds=None, database_health='not_checked',
                change_count_basis='verified_transaction_metadata', limits=dict(
                    compact_after_transactions=threshold, **limits))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text())
    if backend(config, production=True) != 'r2' or os.getenv('PROJECT_DB_BACKEND') != 'r2':
        raise RuntimeError('Planning requires explicit R2 production configuration')
    objects = store()
    journal = Journal(R2Store(objects.client, objects.bucket, config['namespace']+'/transactions'), config['namespace'])
    report = inspect(journal, config)
    path = Path('results/project_r2_checkpoint_plan.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2)+'\n')
    print('Project R2 advisory checkpoint plan: '+json.dumps(report), flush=True)
    if report['status'] == 'stale':
        raise RuntimeError('Head changed during planning; no current recommendation')


if __name__ == '__main__':
    main()
