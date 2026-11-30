"""Delete only a newly created isolated fixture, then prove retained state survives."""
import json
import os
from pathlib import Path
from uuid import uuid4

from common.backtest_storage import MARKER,R2Store,store
from common.project_cleanup import apply,digest
from common.project_journal import Journal
from common.project_maintenance import coordinated
from common.project_storage_usage import inventory


def main():
    config = json.loads(Path('results/runtime-probe-config.json').read_text())
    namespace = 'project/v1/probes/'+os.environ['GITHUB_RUN_ID']
    if config['namespace'] != namespace:raise ValueError('Cleanup proof requires this run namespace')
    base = store()
    values = R2Store(base.client,base.bucket,namespace+'/values')
    journal = Journal(R2Store(base.client,base.bucket,namespace+'/transactions'),namespace)
    with coordinated(base):
        boundary = journal.read()
        fixture = dict(probe='new orphan cleanup fixture',nonce=str(uuid4()))
        orphan = values.write(fixture)
        retained = values.write(dict(probe='retained cleanup fixture',nonce=str(uuid4())))
        key = orphan[MARKER]['key']
        def build_plan():
            if journal.read() != boundary:raise ValueError('Probe head changed')
            if values.read(orphan) != fixture:raise ValueError('Probe fixture differs')
            values.read(retained)
            entries = {entry['Key']:entry for entry in inventory(base)}
            return dict(status='planned',dry_run=True,candidates=[key],
                        candidate_bytes=entries[key]['Size'],scope=namespace)
        reviewed = build_plan()
        result = apply(base,build_plan,digest(reviewed),max_objects=1,
                       max_bytes=1024**2,namespace=namespace)
        values.read(retained)
        if journal.read() != boundary:raise ValueError('Cleanup modified probe head')
    result.update(scope=namespace,deleted_fixture=orphan,retained_fixture=retained,
                  production_head_modified=False,notifications_sent=False)
    Path('results/project_r2_cleanup_probe.json').write_text(json.dumps(result,indent=2)+'\n')
    print('Isolated R2 cleanup fixture deleted; retained object and head verified',flush=True)


if __name__ == '__main__':main()
