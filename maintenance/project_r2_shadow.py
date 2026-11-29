"""Phase-one, read-only project export and isolated R2 recovery proof."""
import json
import os
from pathlib import Path
from common.project_checkpoint import export_and_verify


def main():
    report = export_and_verify(os.environ['SUPABASE_DB_URL'],
                               os.environ['LOCAL_PROJECT_VERIFY_DB_URL'])
    target = Path('results/project_r2_shadow.json')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print(json.dumps(report, sort_keys=True), flush=True)


if __name__ == '__main__':
    main()
