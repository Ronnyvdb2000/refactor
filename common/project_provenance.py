"""Conservative reference inventory captured in the checkpoint's MVCC snapshot.

An empty inventory proves only that no project object identifiers occur in the
public rows. Nonempty inventories require reference resolution before deletion.
Raw row values are never included in the report.
"""
import json
import re

PATH = re.compile(r'project/v1/[A-Za-z0-9_./-]+')
CHECKPOINT_FIELDS = frozenset(('checkpoint', 'checkpoint_sha256', 'checkpoint_hash'))
DIGEST = re.compile(r'[0-9a-f]{64}')


class ReferenceInventory:
    def __init__(self):
        self.paths = set()
        self.checkpoints = set()
        self.rows = 0

    def observe(self, text):
        self.rows += 1
        # Search the original representation as well: JSON embedded in text
        # columns must not silently disappear from the provenance boundary.
        self.paths.update(PATH.findall(text.replace('\\/', '/')))
        def visit(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    if key in CHECKPOINT_FIELDS and isinstance(child, str) and DIGEST.fullmatch(child):
                        self.checkpoints.add(child)
                    visit(child)
            elif isinstance(value, list):
                for child in value:visit(child)
            elif isinstance(value, str):
                self.paths.update(PATH.findall(value))
                if value.lstrip().startswith(('{', '[')):
                    try:nested = json.loads(value)
                    except (ValueError, RecursionError):return
                    visit(nested)
        visit(json.loads(text))

    def report(self):
        return dict(version=1, scope='public_snapshot_rows', rows=self.rows,
                    paths=sorted(self.paths), checkpoints=sorted(self.checkpoints),
                    requires_resolution=bool(self.paths or self.checkpoints))
