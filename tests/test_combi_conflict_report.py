import json
import unittest
from pathlib import Path

import yaml
from maintenance.project_r2_combi import conflict_report


class ConflictReportTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(ticker='SAFE', datum='2026-12-16', strategie='bot_combi_volatiel', beurs='US')

    def test_equal_database_values_do_not_create_conflicts(self):
        result = conflict_report(self.row, [(False, 12.5, 12.5, {'score': 1}, {'score': 1})])
        self.assertEqual(result['conflicts'], [])

    def test_conflict_identifies_key_and_changed_fields_without_full_values(self):
        result = conflict_report(self.row, [(True, 12.5, 13.,
            {'score': 1, 'secret': 'private-value'}, {'score': 2, 'new': None})])
        self.assertEqual(result['ticker'], 'SAFE')
        detail = result['conflicts'][0]
        self.assertEqual(detail['existing_price'], '12.5')
        self.assertEqual(detail['prepared_price'], '13.0')
        self.assertEqual(detail['changed_parameter_keys'], ['new', 'score', 'secret'])
        self.assertNotIn('private-value', json.dumps(result))

    def test_nullable_legacy_parameters_do_not_mask_original_conflict(self):
        result = conflict_report(self.row, [(True, None, 12., None, {})])
        self.assertEqual(result['conflicts'][0]['changed_parameter_keys'], ['<parameters>'])

    def test_conflict_artifact_survives_failed_publication_without_notifications(self):
        root = Path(__file__).resolve().parents[1]
        workflow = yaml.load((root/'.github/workflows/a_trade_combi.yml').read_text(), Loader=yaml.BaseLoader)
        publication = workflow['jobs']['bot-combi-volatiel-r2']
        diagnostic = next(s for s in publication['steps']
                          if s.get('with', {}).get('path') == 'results/combi_publication_conflict.json')
        self.assertEqual(diagnostic['if'], 'always()')
        self.assertEqual(diagnostic['with']['if-no-files-found'], 'ignore')
        self.assertEqual(workflow['jobs']['report-combi-r2']['needs'], 'bot-combi-volatiel-r2')


if __name__ == '__main__':
    unittest.main()
