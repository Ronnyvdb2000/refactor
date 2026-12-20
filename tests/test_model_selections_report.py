from datetime import datetime, timezone
import unittest
from analyses.model_selections import model_snapshot, QUERY

NOW=datetime(2026,12,18,20,tzinfo=timezone.utc)

class ReportTests(unittest.TestCase):
    def row(self, **kw):
        return dict(model='a_par',horizon=10,target='forward_return_rank',version='v1',
            selection_date='2026-12-16',recorded_at='2026-12-16T12:00Z',id='snapshot',
            ticker='AAA',score=.2,rank=1,entry_close=50,**kw)

    def test_run_date_is_distinct_from_selection_date_and_report_refresh(self):
        runs=[dict(id=4,path='.github/workflows/a__parameter_model_production.yml',
            head_branch='main',created_at='2026-12-18T19:00Z',status='completed',
            conclusion='failure',html_url='https://github.com/run/4')]
        result=model_snapshot([self.row()],runs,now=NOW)
        model=result['models'][0]
        self.assertEqual(model['selection_date'],'2026-12-16')
        self.assertEqual(model['last_run']['at'],'2026-12-18T19:00Z')
        self.assertEqual(model['last_run']['status'],'failure')
        self.assertEqual(result['generated_at'],NOW.isoformat())
        self.assertEqual(model['picks'][0]['ticker'],'AAA')

    def test_missing_outputs_do_not_become_strat_picks(self):
        result=model_snapshot([],[],now=NOW)
        self.assertTrue(all(not model['picks'] for model in result['models']))
        self.assertTrue(all(model['last_run'] is None for model in result['models']))

    def test_horizons_stay_separate(self):
        row=self.row();other={**row,'horizon':30,'ticker':'BBB'}
        models=model_snapshot([row,other],[],now=NOW)['models']
        live=[m for m in models if m['status']=='stored_selection']
        self.assertEqual([m['picks'][0]['ticker'] for m in live],['AAA','BBB'])

    def test_archive_query_excludes_backtest_and_explicit_historical_scoring(self):
        self.assertIn("r.mode='prospective'",QUERY)
        self.assertIn("explicit_date",QUERY)
        self.assertIn('AND s.picked',QUERY)
        self.assertIn('s.datum=l.selection_date',QUERY)

    def test_research_only_models_are_listed_without_live_selection(self):
        models=model_snapshot([],[],now=NOW,catalog=[dict(model='extra_trees',recorded_at='2026-12-10')])['models']
        item=next(m for m in models if m['model']=='extra_trees')
        self.assertEqual(item['status'],'research_only')
        self.assertEqual(item['picks'],[])

    def test_selection_archive_id_is_not_presented_as_github_run_id(self):
        row=self.row(); row['source_run']='1234'
        model=model_snapshot([row],[],now=NOW)['models'][0]
        self.assertEqual(model['archive_id'],'snapshot')
        self.assertEqual(model['selection_run_id'],'1234')

    def test_historical_or_future_meta_is_not_promoted_to_live(self):
        for mode,day in [('backtest','2026-12-16'),('prospective','2026-12-19')]:
            with self.assertRaises(ValueError):
                model_snapshot([],[],now=NOW,meta=dict(model='meta',mode=mode,selection_date=day))

    def test_meta_export_preserves_exact_order_and_strategy_signals(self):
        from unittest.mock import patch, Mock
        from io import BytesIO
        import json
        from analyses.model_selections import save_meta_selection
        top=Mock()
        top.to_dict.return_value=[dict(ticker='AAA',strategie='s2',score=.7),
                                  dict(ticker='AAA',strategie='s1',score=.6)]
        objects=Mock(bucket='private-project')
        objects.client.get_object.return_value={'Body':BytesIO(b'{"selection_date":"2026-12-15"}')}
        with patch.dict('os.environ',{'PROJECT_DB_BACKEND':'r2','GITHUB_RUN_ID':'42'}), \
             patch('common.backtest_storage.store',return_value=objects):
            save_meta_selection(top,version='v1',horizon=20,selection_date='2026-12-16')
        value=json.loads(objects.client.put_object.call_args.kwargs['Body'])
        self.assertEqual([(p['ticker'],p['strategy'],p['rank']) for p in value['picks']],
                         [('AAA','s2',1),('AAA','s1',2)])
        self.assertEqual(value['selection_run_id'],'42')

    def test_older_meta_selection_cannot_overwrite_newer_selection(self):
        from unittest.mock import patch,Mock
        from io import BytesIO
        from analyses.model_selections import save_meta_selection
        top=Mock();top.to_dict.return_value=[]
        objects=Mock(bucket='private-project')
        objects.client.get_object.return_value={'Body':BytesIO(b'{"selection_date":"2026-12-18"}')}
        with patch.dict('os.environ',{'PROJECT_DB_BACKEND':'r2','GITHUB_RUN_ID':'42'}), \
             patch('common.backtest_storage.store',return_value=objects):
            save_meta_selection(top,version='v1',horizon=20,selection_date='2026-12-16')
        objects.client.put_object.assert_not_called()

    def test_report_credentials_cannot_publish_into_project_bucket(self):
        from unittest.mock import patch
        from analyses.model_selections import publish_report
        with patch.dict('os.environ',{'TELEGRAM_REPORTS_BUCKET':'project','R2_BUCKET':'project'}), \
             patch('boto3.client') as client:
            with self.assertRaises(ValueError): publish_report(b'{}')
        client.assert_not_called()

    def test_meta_label_has_readable_name_and_own_workflow(self):
        run=dict(id=9,path='.github/workflows/a_meta_labeling_classifier.yml',
                 head_branch='main',created_at='2026-12-18T19:00Z',status='completed',
                 conclusion='failure',html_url='https://github.com/run/9',jobs=[
                     dict(name='feature-preflight',conclusion='failure'),
                     dict(name='classifier-r2',status='completed',conclusion='skipped',
                          started_at='2026-12-18T19:01Z')])
        model=next(m for m in model_snapshot([], [run],now=NOW)['models'] if m['model']=='meta_label')
        self.assertEqual(model['label'],'Meta-labelclassifier (onderzoek)')
        self.assertEqual(model['status'],'research_only')
        self.assertEqual(model['last_run']['id'],9)
        self.assertFalse(model['last_run']['model_job_started'])
        self.assertIn('Invoercontrole mislukt',model['last_run']['reason'])
        self.assertNotIn('model_job_started_at',model['last_run'])

    def test_actual_model_job_start_does_not_use_preflight_timestamp(self):
        from analyses.model_selections import workflow_attempt
        run=dict(id=9,created_at='2026-12-18T19:00Z',status='completed',
                 conclusion='failure',html_url='https://github.com/run/9',jobs=[
                     dict(name='feature-preflight',status='completed',conclusion='success',started_at='2026-12-18T19:00Z'),
                     dict(name='evaluate',status='completed',conclusion='skipped',started_at='2026-12-18T19:01Z'),
                     dict(name='evaluate-r2',status='completed',conclusion='failure',started_at='2026-12-18T19:05Z')])
        value=workflow_attempt(run,'catboost')
        self.assertTrue(value['model_job_started'])
        self.assertEqual(value['model_job_started_at'],'2026-12-18T19:05Z')
        self.assertEqual(value['status'],'failure')
        self.assertNotIn('reason',value)

    def test_skipped_workflow_does_not_claim_model_job_started(self):
        from analyses.model_selections import workflow_attempt
        value=workflow_attempt(dict(id=9,created_at='2026-12-18T19:00Z',status='completed',
            conclusion='skipped',html_url='https://github.com/run/9',jobs=[]),'a_par')
        self.assertFalse(value['model_job_started'])
        self.assertIn('overgeslagen',value['reason'])
