import pytest
from yfinance.exceptions import YFPricesMissingError
from common.paper_quotes import optional_quotes
from common.yahoo import YahooRateLimited


def test_missing_instrument_stays_missing_and_other_quotes_are_unchanged(capsys):
    bars=object();calls=[]
    def provider(ticker,start,end):
        calls.append(ticker)
        if ticker=='DV':raise YFPricesMissingError(ticker,'no price data found')
        return bars,'USD'
    fetch=optional_quotes(provider)
    assert fetch('DV','2026-11-27','2026-12-01')==(None,None)
    assert fetch('SPY','2026-11-27','2026-12-01')==(bars,'USD')
    assert calls==['DV','SPY'] and 'missing_paper_quotes' in capsys.readouterr().out


@pytest.mark.parametrize('error',[YahooRateLimited('429'),RuntimeError('database or protocol failure'),TimeoutError('transport failure')])
def test_real_failures_are_not_downgraded_to_missing_prices(error):
    def provider(*args):raise error
    with pytest.raises(type(error)) as caught:optional_quotes(provider)('SPY','start','end')
    assert caught.value is error


def test_logged_missing_ticker_cannot_inject_workflow_log_commands(capsys):
    def provider(ticker,*args):raise YFPricesMissingError(ticker,'missing')
    optional_quotes(provider)('DV\n::error::not-a-command','start','end')
    assert len(capsys.readouterr().out.splitlines())==1
