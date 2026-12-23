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

    def test_closed_feature_day_is_separate_from_open_source_cycle(self):
        with tempfile.TemporaryDirectory() as folder:
            data = dict(selection_cutoff='2026-12-18', reason='Broncyclus wacht',
                source_status=dict(missing=['future'], active=[], failed_sources=[]),
                feature_recovery=dict(selection_cutoff='2026-12-17', state='blocked_sources',
                    reason='Onvolledige broncyclus', sources=dict(missing=['old'],
                        active=[], failed_sources=[dict(id=4)])),
                checkpoint_recovery=dict(status='cooldown', run_id=42))
            Path(folder,'pipeline_control.json').write_text(json.dumps(data))
            text = overview.render(Path(folder),self.manifest(),NOW)
            self.assertIn('afgesloten selectiedag', text)
            self.assertIn('Selectiedag: 2026-12-17', text)
            self.assertIn('blocked_sources', text)
            self.assertIn('Hoogland-checkpoint: **cooldown**; bronrun 42', text)
            self.assertIn('stuurstatus ouder dan 30 minuten', text)

    def test_beurssign_checkpoint_is_labelled_as_beurssign(self):
        with tempfile.TemporaryDirectory() as folder:
            data = dict(selection_cutoff='2026-12-23', reason='Wacht',
                source_status=dict(missing=[],active=[],failed_sources=[]),
                checkpoint_recovery=dict(workflow='run_01beurssign.yml',status='cooldown',run_id=42))
            Path(folder,'pipeline_control.json').write_text(json.dumps(data))
            text = overview.render(Path(folder),self.manifest(),NOW)
            self.assertIn('BeursSignalen-checkpoint: **cooldown**; bronrun 42',text)

    def test_source_preflight_diagnostic_shows_exact_missing_source(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder,'project_r2_source_preflight.json').write_text(json.dumps(dict(
                selection_cutoff='2026-12-17',status='blocked',reason='Onvolledige brondekking',
                sources=dict(missing=['a.yml@2026-12-17T20:00:00+00:00'],
                    active=[],failed_sources=[dict(workflow='b.yml',id=42,conclusion='failure')]))))
            manifest=dict(status='collected',sources={'project_r2_source_preflight.json':dict(
                created_at='2026-12-18T18:50:00Z',run_id=43)}, errors=[])
            text=overview.render(Path(folder),manifest,NOW)
            self.assertIn('a.yml@2026-12-17T20:00:00+00:00',text)
            self.assertIn('b.yml; run 42 (failure)',text)
            self.assertNotIn('stuurstatus ouder',text)
