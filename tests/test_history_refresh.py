from unittest.mock import Mock
import pandas as pd
import pytest
from common.history_refresh import refresh_history
from common.shared_quotes import COLUMNS


def frame(end):
    days=pd.bdate_range('2020-01-01',end)
    return pd.DataFrame(dict(Date=days,Ticker='AAA',Open=10.,High=12.,Low=9.,Close=11.,Volume=1000.))[COLUMNS]


def validate(data,start,end):
    assert list(data.columns)==COLUMNS and set(data.Ticker)=={'AAA'}
    expected=pd.bdate_range(start,end)
    if list(data.Date)!=list(expected):raise ValueError('Missing sessions')
    if not data.Close.gt(0).all():raise ValueError('Invalid quote')


def archive():return dict(ticker='AAA',provider='yahoo',start='2020-01-01',frame=frame('2026-12-23'))


def test_first_download_then_only_missing_days_with_short_overlap():
    data=frame('2026-12-24')
    loader=Mock(side_effect=lambda ticker,start,end:data.loc[(data.Date>=start)&(data.Date<end)].reset_index(drop=True))
    result,report=refresh_history(archive(),ticker='AAA',provider='yahoo',start='2021-01-01',cutoff='2026-12-24',loader=loader,validate=validate)
    assert report['mode']=='incremental' and len(report['requests'])==1
    assert loader.call_args.kwargs['start']=='2026-11-18'
    pd.testing.assert_frame_equal(result,data)


def test_no_new_session_means_no_provider_request():
    loader=Mock(side_effect=AssertionError('No daily full download'))
    result,report=refresh_history(archive(),ticker='AAA',provider='yahoo',start='2021-01-01',cutoff='2026-12-23',loader=loader,validate=validate)
    assert report['mode']=='reuse' and report['requests']==[]
    loader.assert_not_called()


def test_adjusted_overlap_requires_complete_replacement_not_mixed_old_prices():
    data=frame('2026-12-24');data['Close']=10.5
    loader=Mock(side_effect=lambda ticker,start,end:data.loc[(data.Date>=start)&(data.Date<end)].reset_index(drop=True))
    result,report=refresh_history(archive(),ticker='AAA',provider='yahoo',start='2021-01-01',cutoff='2026-12-24',loader=loader,validate=validate)
    assert report['mode']=='restatement' and len(report['requests'])==2
    assert report['requests'][-1]['start']=='2020-01-01'
    assert result.Close.eq(10.5).all()


def test_provider_switch_is_never_an_append():
    loader=Mock()
    with pytest.raises(ValueError,match='provider mismatch'):
        refresh_history(archive(),ticker='AAA',provider='stooq',start='2020-01-01',cutoff='2026-12-24',loader=loader,validate=validate)
    loader.assert_not_called()


def test_missing_delta_does_not_publish_stale_archive():
    previous=archive();before=previous['frame'].copy()
    with pytest.raises(ValueError,match='Missing sessions'):
        refresh_history(previous,ticker='AAA',provider='yahoo',start='2020-01-01',cutoff='2026-12-24',loader=lambda *a,**k:frame('2026-12-23').tail(1),validate=validate)
    pd.testing.assert_frame_equal(previous['frame'],before)
