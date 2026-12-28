from datetime import date
from maintenance.refresh_sel_par import readiness, sources,wait_for_sources
import pytest


def run(path, created, status='completed', conclusion='success', event='schedule', branch='main', ident=1):
    return dict(path='.github/workflows/' + path, created_at=created,
                status=status, conclusion=conclusion, event=event,
                head_branch=branch, id=ident)


def test_missing_scheduled_run_blocks():
    report = readiness({'scan.yml': ['0 20 * * 1-5']}, [], date(2026, 11, 20))
    assert len(report['missing']) == 1


def test_weekend_does_not_require_weekday_scan():
    assert readiness({'scan.yml': ['0 20 * * 1-5']}, [], date(2026, 11, 21)) == {
        'missing': [], 'active': [], 'failed_sources': []}


def test_queued_run_blocks_and_failed_run_is_reported():
    config = {'scan.yml': ['0 20 * * *']}
    queued = run('scan.yml', '2026-11-20T20:05:00Z', 'queued', None)
    assert readiness(config, [queued], date(2026, 11, 20))['active']
    failed = run('scan.yml', '2026-11-20T20:05:00Z', conclusion='failure')
    report = readiness(config, [failed], date(2026, 11, 20))
    assert not report['active'] and not report['missing']
    assert report['failed_sources'][0]['conclusion'] == 'failure'


def test_previous_day_and_other_branch_do_not_satisfy_schedule():
    config = {'scan.yml': ['0 20 * * *']}
    rows = [run('scan.yml', '2026-11-19T20:05:00Z'),
            run('scan.yml', '2026-11-20T20:05:00Z', branch='experiment')]
    assert readiness(config, rows, date(2026, 11, 20))['missing']


def test_morning_run_does_not_satisfy_evening_run():
    config = {'scan.yml': ['0 10 * * *', '0 20 * * *']}
    rows = [run('scan.yml', '2026-11-20T10:05:00Z')]
    assert len(readiness(config, rows, date(2026, 11, 20))['missing']) == 1


def test_late_evening_run_after_midnight_counts():
    config = {'scan.yml': ['0 23 * * *']}
    rows = [run('scan.yml', '2026-11-21T00:15:00Z')]
    assert not readiness(config, rows, date(2026, 11, 20))['missing']


def test_source_delayed_until_after_refresh_start_can_still_complete():
    config = {'scan.yml': ['0 23 * * *']}
    rows = [run('scan.yml', '2026-11-21T05:15:00Z')]
    assert not readiness(config, rows, date(2026, 11, 20))['missing']


def test_bridge_and_legacy_builders_excluded_but_scans_included():
    config = sources()
    assert 'tradingagentsbridge.yml' not in config
    assert 'run_00vcp.yml' in config
    assert 'run_01hoogl_full.yml' in config or any(
        row['workflow'] == 'run_01hoogl_full.yml' for row in config.suspended_sources)
    assert not {'run_forward_returns.yml','run_generieke_technicals.yml',
                'run_generieke_fundamentals.yml'} & config.keys()


def test_manual_completed_source_can_satisfy_a_scheduled_slot():
    rows=[run('scan.yml','2026-11-20T20:05:00Z',event='workflow_dispatch')]
    assert not readiness({'scan.yml':['0 20 * * *']},rows,date(2026,11,20))['missing']


def test_next_days_morning_scan_does_not_block_previous_day():
    rows=[run('scan.yml','2026-11-20T06:35:00Z'),
          run('scan.yml','2026-11-21T06:35:00Z',status='in_progress')]
    report=readiness({'scan.yml':['30 6 * * *']},rows,date(2026,11,20))
    assert not report['active'] and not report['missing']


def test_missing_source_is_recorded_after_bounded_wait_but_not_silently_dropped(monkeypatch):
    import maintenance.refresh_sel_par as module
    monkeypatch.setattr(module,'sources',lambda:{'scan.yml':['0 20 * * *']})
    monkeypatch.setattr(module,'durable_source_runs',lambda rows, cutoff:rows)
    monkeypatch.setattr(module,'get_runs',lambda *a:[])
    report=wait_for_sources('repo','unused',date(2026,11,20),0)
    assert report['missing']==['scan.yml@2026-11-20T20:00:00+00:00']
    assert not report['active']


def test_active_source_still_blocks_transfer_after_timeout(monkeypatch):
    import maintenance.refresh_sel_par as module
    monkeypatch.setattr(module,'sources',lambda:{'scan.yml':['0 20 * * *']})
    monkeypatch.setattr(module,'durable_source_runs',lambda rows, cutoff:rows)
    monkeypatch.setattr(module,'get_runs',lambda *a:[run('scan.yml','2026-11-20T20:05:00Z',status='in_progress')])
    with pytest.raises(RuntimeError,match='nog bezig'):
        wait_for_sources('repo','unused',date(2026,11,20),0)


@pytest.mark.parametrize('failure',[None,'query','commit'])
def test_source_polling_closes_connections_even_with_runtime_retention(monkeypatch,failure):
    """The runtime retains connections; transaction exit alone does not close them."""
    from unittest.mock import MagicMock
    from common import project_db, source_manifest
    from maintenance import refresh_sel_par as module
    retained=[]
    active=set()
    events=[]
    def connect(**kwargs):
        if len(active)>=2:
            raise RuntimeError('connection slots exhausted')
        conn=MagicMock()
        retained.append(conn)
        active.add(id(conn))
        conn.__enter__.return_value=conn
        def exit_transaction(kind,value,traceback):
            events.append('rollback' if kind else 'commit')
            if failure=='commit' and kind is None:raise ValueError('commit failed')
            return False
        conn.__exit__.side_effect=exit_transaction
        conn.close.side_effect=lambda: (events.append('close'),active.remove(id(conn)))
        cursor=conn.cursor.return_value.__enter__.return_value
        cursor.fetchall.return_value=[]
        if failure=='query':cursor.execute.side_effect=ValueError('query failed')
        return conn
    monkeypatch.setattr(project_db,'connect',connect)
    monkeypatch.setattr(source_manifest,'project_source_runs',lambda rows,cycles,cutoff:rows)
    for _ in range(250):
        if failure:
            with pytest.raises(ValueError,match=failure+' failed'):
                module.durable_source_runs([],date(2026,12,4))
        else:
            assert module.durable_source_runs([],date(2026,12,4))==[]
        assert not active
    assert len(retained)==250
    assert events==(['rollback','close'] if failure=='query' else ['commit','close'])*250


@pytest.mark.parametrize('title,event,created,missing',[
    ('Pipeline source | 2026-11-20T22:00:00+00:00 | scan','workflow_dispatch','2026-11-20T19:20:00Z',False),
    ('Pipeline source | 2026-11-19T22:00:00+00:00 | scan','workflow_dispatch','2026-11-20T19:20:00Z',True),
    ('Pipeline source | 2026-11-20T22:00:00+00:00 | scan','schedule','2026-11-20T19:20:00Z',True),
    ('Pipeline source | 2026-11-20T22:00:00+00:00 | scan','workflow_dispatch','2026-11-20T18:20:00Z',True),
    ('manual scan','workflow_dispatch','2026-11-20T19:20:00Z',True),
])
def test_early_source_requires_exact_pipeline_identity_and_cycle_readiness(title,event,created,missing):
    row=run('scan.yml',created,event=event)
    row['display_title']=title
    assert bool(readiness({'scan.yml':['0 22 * * *']},[row],date(2026,11,20))['missing']) is missing


def test_later_success_recovers_only_same_source_slot():
    config = {'scan.yml': ['0 10 * * *', '0 20 * * *']}
    failed = run('scan.yml', '2026-11-20T10:05:00Z', conclusion='failure', ident=11)
    evening = run('scan.yml', '2026-11-20T20:05:00Z', ident=22)
    assert readiness(config, [failed, evening], date(2026,11,20))['failed_sources']
    retry = run('scan.yml', '2026-11-20T11:05:00Z', ident=12)
    report = readiness(config, [evening, retry, failed], date(2026,11,20))
    assert not report['failed_sources']
    assert report['recovered_sources'] == [dict(workflow='scan.yml',id=11,conclusion='failure',recovered_by=12)]
    later_failure = run('scan.yml', '2026-11-20T12:05:00Z', conclusion='failure', ident=13)
    assert readiness(config, [retry, failed, later_failure], date(2026,11,20))['failed_sources'][0]['id'] == 13


@pytest.mark.parametrize('field', ['missing','active','failed_sources'])
def test_required_source_coverage_blocks_each_incomplete_condition(field):
    from maintenance.refresh_sel_par import require_source_coverage
    report = dict(missing=[],active=[],failed_sources=[])
    require_source_coverage(report, True)
    report[field] = ['incomplete']
    with pytest.raises(RuntimeError, match='Onvolledige brondekking'):
        require_source_coverage(report, True)
    require_source_coverage(report, False)


@pytest.mark.parametrize('previous', [None, dict(bronruns=dict(missing=['old'],active=[],failed_sources=[]))])
def test_required_sources_rechecks_partial_previous_release_and_stops_before_seed(monkeypatch,tmp_path,previous):
    from unittest.mock import MagicMock
    from maintenance import refresh_sel_par as module
    from common import project_db
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr('sys.argv',['refresh','--require-sources','--wait-minutes','0'])
    monkeypatch.setenv('REFRESH_STARTED_AT','2026-11-21T08:00:00Z')
    monkeypatch.setenv('GITHUB_REPOSITORY','owner/repo')
    monkeypatch.setenv('GH_TOKEN','unused')
    connect=MagicMock();monkeypatch.setattr(project_db,'connect',connect)
    monkeypatch.setattr(module,'completed_refresh',lambda *a:previous)
    report=dict(missing=['source'],active=[],failed_sources=[])
    check=MagicMock(return_value=report);monkeypatch.setattr(module,'wait_for_sources',check)
    seed=MagicMock();monkeypatch.setattr('maintenance.sel_par_seed.seed_selections',seed)
    release=MagicMock();monkeypatch.setattr(module,'release_input',release)
    with pytest.raises(RuntimeError,match='Onvolledige brondekking'):
        module._run()
    check.assert_called_once()
    seed.assert_not_called();release.assert_not_called()
    assert connect.call_count==1


def test_failed_tagged_previous_cycle_does_not_poison_next_day():
    config={'run_01hoogl.yml':['55 19 * * 1-5']}
    failed=run('run_01hoogl.yml','2026-12-22T01:51:42Z',conclusion='failure',event='workflow_dispatch',ident=50948503408)
    failed['display_title']='Pipeline source | 2026-12-21T19:55:00+00:00 | Hoogland'
    current=run('run_01hoogl.yml','2026-12-22T19:56:00Z',event='workflow_dispatch',ident=2)
    current['display_title']='Pipeline source | 2026-12-22T19:55:00+00:00 | Hoogland'
    old=readiness(config,[failed,current],date(2026,12,21))
    assert old['failed_sources'][0]['id']==50948503408
    today=readiness(config,[failed,current],date(2026,12,22))
    assert not today['failed_sources'] and not today['missing']
    # Ignoring yesterday's completed failure must not fill today's missing slot.
    today=readiness(config,[failed],date(2026,12,22))
    assert today['missing'] and not today['failed_sources']
    failed.update(status='in_progress',conclusion=None)
    assert readiness(config,[failed,current],date(2026,12,22))['active']


def test_untagged_same_day_failure_is_not_reclassified_as_historical():
    row=run('scan.yml','2026-12-22T01:00:00Z',conclusion='failure',event='workflow_dispatch')
    assert readiness({'scan.yml':['0 20 * * *']},[row],date(2026,12,22))['failed_sources']
