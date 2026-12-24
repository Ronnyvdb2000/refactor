from datetime import datetime,timedelta,timezone
import json
from unittest.mock import Mock
import pytest
from common.shared_company_info import CompanyInfo,POINTER,FIELDS
from test_shared_quotes import Objects
from maintenance.free_company_probe import probe

NOW=datetime(2026,12,24,8,tzinfo=timezone.utc)
INFO=dict(currentPrice=20,currency='USD',regularMarketTime=NOW.timestamp(),
          trailingEps=2,bookValue=5,financialCurrency='USD',returnOnEquity=.2)


def test_shared_roundtrip_reuses_original_package_and_time_without_provider():
    objects=Objects();first=CompanyInfo(objects,'bucket',clock=lambda:NOW)
    provider=Mock(return_value=INFO)
    assert first.get('RL',provider)==INFO
    first.flush()
    second=CompanyInfo(objects,'bucket',clock=lambda:NOW+timedelta(minutes=30))
    assert second.get('RL',provider)==INFO
    assert second.entries['RL']['retrieved_at']==NOW.isoformat()
    assert provider.call_count==1 and second.metrics['hits']==1


def test_expired_data_is_not_silently_served_and_failures_are_not_cached():
    objects=Objects();cache=CompanyInfo(objects,'bucket',clock=lambda:NOW)
    cache.get('RL',lambda:INFO);cache.flush()
    later=CompanyInfo(objects,'bucket',clock=lambda:NOW+timedelta(hours=2))
    with pytest.raises(RuntimeError,match='429'):
        later.get('RL',Mock(side_effect=RuntimeError('429')))
    assert 'RL' not in later.entries and not later.dirty


def test_corruption_stops_before_provider_call():
    objects=Objects();cache=CompanyInfo(objects,'bucket',clock=lambda:NOW)
    cache.get('RL',lambda:INFO);cache.flush()
    pointer=json.loads(objects.data[POINTER]);objects.data[pointer['key']]=b'{}'
    provider=Mock(return_value=INFO)
    with pytest.raises(ValueError,match='integrity'):
        CompanyInfo(objects,'bucket',clock=lambda:NOW).get('RL',provider)
    provider.assert_not_called()


def test_concurrent_writer_cannot_replace_newer_pointer():
    objects=Objects();one=CompanyInfo(objects,'bucket',clock=lambda:NOW)
    two=CompanyInfo(objects,'bucket',clock=lambda:NOW)
    one.get('RL',lambda:INFO);two.get('AAPL',lambda:INFO)
    one.flush()
    from botocore.exceptions import ClientError
    with pytest.raises(ClientError):two.flush()
    final=CompanyInfo(objects,'bucket',clock=lambda:NOW);final.load()
    assert set(final.entries)=={'RL'}


def test_empty_provider_result_not_cached_and_unreviewed_fields_not_retained():
    cache=CompanyInfo(Objects(),'bucket',clock=lambda:NOW)
    assert cache.get('RL',lambda:{})=={} and not cache.dirty
    cache.get('RL',lambda:dict(INFO,unreviewed='discard'))
    assert set(cache.entries['RL']['info'])<=FIELDS


def test_cached_future_timestamp_is_rejected():
    objects=Objects();cache=CompanyInfo(objects,'bucket',clock=lambda:NOW)
    cache.get('RL',lambda:INFO);cache.flush()
    with pytest.raises(ValueError,match='Future'):
        CompanyInfo(objects,'bucket',clock=lambda:NOW-timedelta(seconds=1)).load()


def test_probe_requires_key_and_stops_on_free_quota():
    with pytest.raises(ValueError):probe(['RL'],'')
    session=Mock();session.get.return_value.status_code=429
    assert probe(['RL','AAPL'],'private',session=session)==[dict(ticker='RL',status=429)]
    assert session.get.call_count==1
    assert 'private' not in session.get.call_args.args[0]


def test_probe_does_not_invent_complete_hoogland_fallback():
    session=Mock();session.get.return_value.status_code=200
    session.get.return_value.json.return_value={'metric':{'roeTTM':20}}
    result=probe(['RL'],'private',session=session)[0]
    assert result['fields']==dict(roe=True,book_value=False,trailing_eps=False)
    assert not result['automatic_fallback_approved']


def test_hoogland_calculation_is_identical_after_shared_package_roundtrip(monkeypatch):
    from dataclasses import asdict
    from test_01hoogl import info
    from strats import bot_01hoogl as bot
    monkeypatch.setattr(bot,'today_str',lambda:'2026-11-13')
    values=info()
    monkeypatch.setattr(bot.yf,'Ticker',lambda ticker:type('Ticker',(),{'info':values})())
    baseline,_=bot.analyse_ticker('RL',bot.MODUS_CFG['live'])
    objects=Objects();first=CompanyInfo(objects,'bucket',clock=lambda:NOW)
    first.get('RL',lambda:values);first.flush()
    second=CompanyInfo(objects,'bucket',clock=lambda:NOW)
    def no_provider():raise AssertionError('No Yahoo call on a cache hit')
    actual,_=bot.analyse_ticker('RL',bot.MODUS_CFG['live'],
        info_loader=lambda ticker:second.get(ticker,no_provider))
    assert asdict(actual)==asdict(baseline)


def test_logged_yahoo_throttle_cannot_poison_cache():
    import logging
    from common.yahoo import YahooRateLimited
    cache=CompanyInfo(Objects(),'bucket',clock=lambda:NOW)
    def provider():
        logging.getLogger('yfinance').error('HTTP Error 429: Too Many Requests')
        return INFO
    with pytest.raises(YahooRateLimited):cache.get('RL',provider)
    assert cache.entries=={} and not cache.dirty


def test_retrieval_time_is_after_provider_response_not_request_start():
    now=[NOW]
    cache=CompanyInfo(Objects(),'bucket',clock=lambda:now[0])
    def provider():
        now[0]+=timedelta(seconds=12)
        return INFO
    cache.get('RL',provider)
    assert cache.entries['RL']['retrieved_at']==(NOW+timedelta(seconds=12)).isoformat()
