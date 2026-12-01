"""Read an isolated probe's durable progress without acquiring a writer lease."""
import json
from pathlib import Path
import re

from common.backtest_storage import R2Store,store
from common.project_journal import Journal


def progress(objects, namespace, *, limit=20):
    if not re.fullmatch(r'project/v1/probes/[0-9]+',namespace) or not 1<=limit<=100:
        raise ValueError('Bounded isolated probe inspection is required')
    journal=Journal(R2Store(objects.client,objects.bucket,namespace+'/transactions'),namespace)
    head,etag=journal.read()
    node=head
    tables={}
    inspected=0
    while node['sequence'] and inspected<limit:
        value=journal.transaction(node,hydrate=False)
        for change in value['payload'].get('changes',[]):
            if isinstance(change,dict):
                table=change.get('table','unknown')
                tables[table]=tables.get(table,0)+1
        inspected+=1
        node=dict(version=1,checkpoint=head['checkpoint'],sequence=node['sequence']-1,
                  transaction=value['previous'])
    return dict(status='read_only_progress',namespace=namespace,sequence=head['sequence'],
                checkpoint=head['checkpoint'],head_etag=etag,recent_transactions=inspected,
                recent_table_changes=tables,objects_modified=0)


def main():
    config=json.loads(Path('config/project_r2_progress_request.json').read_text())
    result=progress(store(),config['namespace'])
    Path('results').mkdir(exist_ok=True)
    Path('results/project_r2_progress.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,sort_keys=True),flush=True)


if __name__=='__main__':main()
