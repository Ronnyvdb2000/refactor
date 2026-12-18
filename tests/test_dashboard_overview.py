"""On-demand reporting never requires new market data or calculation."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from dashboard import overview

NOW = datetime(2026, 12, 18, 19, tzinfo=timezone.utc)


class OverviewTests(unittest.TestCase):
    def manifest(self):
        return dict(status='collected', sources={'pipeline_control.json': dict(
            created_at='2026-12-16T19:00:00Z', run_id=42)}, errors=[])

    def test_existing_reports_show_source_age_and_blockades(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'pipeline_control.json').write_text(json.dumps(dict(selection_cutoff='2026-12-15',
                reason='Geen nieuwe invoer', source_status=dict(missing=['A'], active=[],
                failed_sources=[dict(id=4)]), expired_slots=[dict(slot='old')])) )
            with patch.object(overview.artifact_sync, 'sync', return_value=self.manifest()):
                text = overview.generate(root, now=NOW)
            self.assertIn('48.0 uur', text)
            self.assertIn('ouder dan 24 uur', text)
            self.assertIn('2026-12-15', text)
            self.assertIn('1 ontbrekend; 0 actief; 1 mislukt', text)
            self.assertIn('Geen nieuwe invoer', text)
            self.assertEqual((root/'overview.md').read_text(), text)

    def test_no_reports_still_produces_overview(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(overview.artifact_sync, 'sync',
                return_value=dict(status='no_reports', sources={}, errors=[])):
            text = overview.generate(folder, now=NOW)
            self.assertIn('Geen bevestigde rapporten', text)
            self.assertTrue(Path(folder,'overview.md').exists())

    def test_fetch_failure_does_not_relabel_stale_local_data_as_current(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder,'pipeline_control.json').write_text('{"reason":"OLD PRIVATE TEXT"}')
            with patch.object(overview.artifact_sync, 'sync', side_effect=subprocess.CalledProcessError(1,['gh'])):
                text = overview.generate(folder, now=NOW)
            self.assertIn('fetch_failed', text)
            self.assertNotIn('OLD PRIVATE TEXT', text)
            self.assertEqual(json.loads(Path(folder,'dashboard_sync.json').read_text())['sources'], {})

    def test_same_sources_can_be_requested_repeatedly(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(overview.artifact_sync, 'sync',
                return_value=dict(status='no_reports', sources={}, errors=[])) as sync:
            self.assertEqual(overview.generate(folder, now=NOW), overview.generate(folder, now=NOW))
            self.assertEqual(sync.call_count, 2)

    def test_future_or_naive_timestamp_is_not_called_fresh(self):
        for timestamp in ('2026-12-19T00:00:00Z','2026-12-18T18:00:00'):
            manifest = dict(status='collected', sources={'project_r2_health.json': dict(
                run_id=42, created_at=timestamp)}, errors=[])
            self.assertIn('brontijd niet betrouwbaar', overview.render(Path('.'), manifest, NOW))

    def test_report_values_cannot_inject_html(self):
        self.assertNotIn('<script>', overview.cell('<script>\n|'))


    def test_malformed_pipeline_contents_still_yield_overview(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder,'pipeline_control.json').write_text('{"source_status": 1}')
            with patch.object(overview.artifact_sync, 'sync', return_value=self.manifest()):
                text = overview.generate(folder, now=NOW)
            self.assertIn('Pipelinerapport niet leesbaar', text)
            self.assertTrue(Path(folder,'overview.md').exists())
