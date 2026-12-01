"""Compare source-snapshot queries and frozen inference after a full R2 restore."""
import json
import os
from pathlib import Path

from common.project_checkpoint import export_and_verify,snapshot_connection
from common.project_locale import database_locale
from common.project_equivalence import observe


def main():
    request = json.loads(Path('config/project_r2_equivalence_request.json').read_text())
    if request['mode'] == 'paused':
        print('Project query/model equivalence probe paused',flush=True)
        return
    if request['mode'] != 'verify':raise ValueError('Unknown equivalence probe mode')
    output = Path('results/project_r2_equivalence.json')
    output.parent.mkdir(exist_ok=True)
    result = dict(status='incomplete',production_backend='supabase',source_modified=False,
                  notifications_sent=False,training_performed=False)
    observer=observe
    if request.get('include_candidates'):
        from common.project_candidate_equivalence import CandidateObserver
        observer=CandidateObserver()
    try:
        with snapshot_connection(os.environ['SUPABASE_DB_URL']) as source:
            result['source_locale'] = database_locale(source)
        with snapshot_connection(os.environ['LOCAL_PROJECT_VERIFY_DB_URL']) as target:
            result['runner_locale'] = database_locale(target)
        output.write_text(json.dumps(result,indent=2)+'\n')
        proof = export_and_verify(os.environ['SUPABASE_DB_URL'],
                                  os.environ['LOCAL_PROJECT_VERIFY_DB_URL'],observer=observer)
        result['training_performed']=bool(getattr(observer,'frozen',{}))
        result.update(status='verified_scoped_equivalence',checkpoint=proof['manifest'],
                      dump_bytes=proof['dump_bytes'],tables=proof['tables'],
                      observations=proof['observed_queries'])
    except Exception as error:
        result['training_performed']=bool(getattr(observer,'frozen',{}))
        result.update(status='failed',error=type(error).__name__)
        if isinstance(error,ValueError):result['reason'] = str(error)
        output.write_text(json.dumps(result,indent=2)+'\n')
        raise RuntimeError('Project equivalence proof failed; inspect the saved report') from None
    output.write_text(json.dumps(result,indent=2)+'\n')
    print('Project R2 input and frozen-inference equivalence verified',flush=True)


if __name__ == '__main__':
    main()
