"""Restore and verify explicitly listed legacy checkpoint reference inventories."""
import json
import os
from pathlib import Path

from common.backtest_storage import store
from common.project_checkpoint_audit import repair
from common.project_lease import LeaseLost


def main():
    if os.getenv('GITHUB_REF') != 'refs/heads/main':
        raise ValueError('Legacy checkpoint audit requires main')
    target = Path('results/project_r2_legacy_audit.json')
    target.parent.mkdir(exist_ok=True)
    result = dict(status='started', objects_deleted=0)
    try:
        keys = json.loads(Path('config/project_legacy_provenance_repair.json').read_text())['manifests']
        result = repair(store(), keys, os.environ['LOCAL_PROJECT_VERIFY_DB_URL'])
    except (Exception, LeaseLost) as error:
        result.update(status='failed', failure_type=type(error).__name__)
        raise
    finally:
        target.write_text(json.dumps(result, indent=2)+'\n')
        print(json.dumps(result), flush=True)


if __name__ == '__main__':
    main()
