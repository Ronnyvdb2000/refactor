import io
import unittest
import zipfile
import json
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch
from dashboard.artifact_sync import destination, extract
from dashboard import artifact_sync as syncer

class ArtifactSyncTests(unittest.TestCase):
    def test_paths(self):
        self.assertIsNone(destination("../pipeline_control.json"))
        self.assertIsNone(destination("secret.json"))
        self.assertEqual(destination("results/backtest-reports/a.json"), "backtest-reports/a.json")
        self.assertEqual(destination("results/project_r2_source_preflight.json"),
                         "project_r2_source_preflight.json")

    def test_extract(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("pipeline_control.json", '{"status":"ok"}')
            z.writestr("secret.txt", "ignored")
        self.assertEqual(extract(buf.getvalue()), {"pipeline_control.json":{"status":"ok"}})

    def test_duplicate(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("pipeline_control.json", "{}")
            z.writestr("results/pipeline_control.json", "{}")
        with self.assertRaises(ValueError):
            extract(buf.getvalue())


def archive(reports):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as bundle:
        for name, value in reports.items():
            bundle.writestr(name, json.dumps(value))
    return stream.getvalue()


def artifact(ident, **changes):
    row = dict(id=ident, name=f'pipeline-control-{ident}', expired=False,
               size_in_bytes=100, created_at=f'2026-12-16T05:{ident:02d}:00Z',
               workflow_run=dict(id=ident, repository_id=42, head_repository_id=42,
                                 head_branch='main', head_sha='a'*40))
    row.update(changes)
    return row


class SyncTests(unittest.TestCase):
    def test_newest_report_wins_and_records_original_provenance(self):
        rows = [artifact(1), artifact(2)]
        def gh(path):
            if '/zip' in path:
                ident = int(path.split('/')[-2])
                return archive({'pipeline_control.json': {'source': ident}})
            return json.dumps({'artifacts': rows}).encode()
        with tempfile.TemporaryDirectory() as directory, patch.object(syncer, 'gh', side_effect=gh):
            report = syncer.sync(directory)
            self.assertEqual(report['status'], 'collected')
            self.assertEqual(json.loads((Path(directory)/'pipeline_control.json').read_text()), {'source': 2})
            self.assertEqual(report['sources']['pipeline_control.json']['run_id'], 2)
            self.assertEqual(report['sources']['pipeline_control.json']['source_sha'], 'a'*40)
            self.assertTrue(report['collected_at'])

    def test_untrusted_or_missing_source_metadata_cannot_pass_as_main(self):
        rows = [artifact(1, workflow_run={}), artifact(2, expired=True),
                artifact(3, workflow_run=dict(repository_id=42, head_repository_id=99, head_branch='main')),
                artifact(4, workflow_run=dict(repository_id=42, head_repository_id=42, head_branch='feature')),
                artifact(5, size_in_bytes=syncer.MAX_BYTES+1)]
        with tempfile.TemporaryDirectory() as directory, patch.object(syncer, 'gh', return_value=json.dumps({'artifacts': rows}).encode()) as gh:
            report = syncer.sync(directory)
            self.assertEqual(report['status'], 'no_reports')
            self.assertEqual(report['sources'], {})
            gh.assert_called_once()

    def test_failed_download_keeps_diagnostic_and_does_not_claim_old_local_file(self):
        def gh(path):
            if '/zip' in path:
                raise subprocess.CalledProcessError(1, ['gh'])
            return json.dumps({'artifacts': [artifact(1)]}).encode()
        with tempfile.TemporaryDirectory() as directory, patch.object(syncer, 'gh', side_effect=gh):
            path = Path(directory)/'pipeline_control.json'
            path.write_text('{"old": true}')
            report = syncer.sync(directory)
            self.assertEqual(report['status'], 'partial')
            self.assertEqual(report['sources'], {})
            self.assertEqual(report['errors'][0]['error'], 'CalledProcessError')
            self.assertEqual(json.loads(path.read_text()), {'old': True})
            self.assertEqual(json.loads((Path(directory)/'dashboard_sync.json').read_text()), report)

    def test_rejects_non_object_reports_and_archive_expansion(self):
        with self.assertRaisesRegex(ValueError, 'object'):
            extract(archive({'pipeline_control.json': []}))
        payload = archive({'pipeline_control.json': {'value': 'x'*1000}})
        self.assertLess(len(payload), 500)
        with patch.object(syncer, 'MAX_BYTES', 500):
            with self.assertRaises(ValueError):
                extract(payload)

    def test_feature_preflight_is_not_crowded_out_by_generic_r2_artifacts(self):
        rows = [artifact(i, name=f'project-r2-other-{i}') for i in range(2, 12)]
        rows.append(artifact(1, name='project-r2-source-preflight-1-1'))
        def gh(path):
            if '/zip' in path:
                ident=int(path.split('/')[-2])
                return archive({'project_r2_source_preflight.json':dict(status='blocked')}) if ident==1 else archive({})
            return json.dumps({'artifacts':rows}).encode()
        with tempfile.TemporaryDirectory() as folder, patch.object(syncer,'gh',side_effect=gh):
            report=syncer.sync(folder)
            self.assertEqual(report['sources']['project_r2_source_preflight.json']['run_id'],1)
            self.assertEqual(json.loads(Path(folder,'project_r2_source_preflight.json').read_text()),
                             dict(status='blocked'))
