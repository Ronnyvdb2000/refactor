from unittest.mock import Mock
import pytest
from common.provider_router import route,ProviderUnavailable


def valid(ticker,package):
    if package.get('complete') is not True:raise ValueError('Partial')


def test_first_provider_yahoo_third_only_receive_remaining_tickers():
    first=Mock(side_effect=lambda t:dict(complete=True,source_value=1) if t=='A' else None)
    yahoo=Mock(side_effect=lambda t:dict(complete=True,source_value=2) if t=='B' else None)
    third=Mock(return_value=dict(complete=True,source_value=3))
    result=route(['A','B','C'],[('free_one',first),('yahoo',yahoo),('free_three',third)],valid)
    assert result['complete']
    assert [c.args[0] for c in yahoo.call_args_list]==['B','C']
    third.assert_called_once_with('C')
    assert [result['accepted'][t]['provider'] for t in ['A','B','C']]==['free_one','yahoo','free_three']


def test_quota_stops_provider_and_preserves_prior_successes():
    first=Mock(side_effect=[dict(complete=True),ProviderUnavailable('429')])
    yahoo=Mock(return_value=dict(complete=True))
    result=route(['A','B','C'],[('free',first),('yahoo',yahoo)],valid)
    assert first.call_count==2 and yahoo.call_count==2
    assert result['disabled_providers']==['free'] and result['complete']


def test_partial_sources_are_never_combined_or_called_complete():
    result=route(['A'],[('one',lambda t:dict(roe=20)),('yahoo',lambda t:dict(eps=3))],valid)
    assert result['missing']==['A'] and not result['accepted'] and not result['complete']


def test_programming_errors_are_not_hidden_as_provider_failure():
    with pytest.raises(RuntimeError):route(['A'],[('one',Mock(side_effect=RuntimeError('bug')))],valid)


def test_company_validator_rejects_missing_unreviewed_and_mixed_units():
    from datetime import datetime,timezone
    from common.provider_router import validate_company
    now=datetime(2026,12,24,12,tzinfo=timezone.utc)
    info=dict(currentPrice=10,regularMarketTime=now.timestamp(),bookValue=5,trailingEps=1,
              forwardEps=2,returnOnEquity=.2,forwardPE=5,marketCap=1000000,
              numberOfAnalystOpinions=3,currency='USD',financialCurrency='USD')
    package=dict(ticker='A',retrieved_at=now.isoformat(),definition_policy='hoogland_v1_reviewed',info=info)
    validate_company('A',package,now=now)
    for value in [dict(ticker='A'),dict(package,definition_policy='unreviewed'),
                  dict(package,info=dict(info,financialCurrency='EUR')),
                  dict(package,info=dict(info,forwardEps=None))]:
        with pytest.raises(ValueError):validate_company('A',value,now=now)


def test_rejection_reasons_are_useful_but_arbitrary_error_text_is_redacted():
    def reject(ticker,package):raise ValueError('Cutoff coverage unavailable')
    result=route(['A'],[('free',lambda t:{})],reject)
    assert result['attempts'][0]['reason']=='Cutoff coverage unavailable'
    def private_error(ticker,package):raise ValueError('private-token')
    result=route(['A'],[('free',lambda t:{})],private_error)
    assert result['attempts'][0]['reason']=='invalid_package' and 'private-token' not in str(result)
