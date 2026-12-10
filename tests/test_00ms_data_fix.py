"""Offline regressietests voor de Minervini-livegegevensstroom."""
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from test_00kr_data_fix import history
from strats import bot_00ms as bot


class MinerviniTests(unittest.TestCase):
    def universe(self):
        frames = []
        for ticker, growth in (("EU.PA", 0.2), ("US", 0.4)):
            frame = history(400)
            price = 100 + np.arange(len(frame)) * growth
            for col, offset in (("Open", 0), ("Close", 0), ("High", 2), ("Low", -2)):
                frame[col] = price + offset
            frame["Ticker"] = ticker
            frames.append(frame)
        return pd.concat(frames, ignore_index=True)

    def polluted(self, frame):
        extra = frame.loc[frame["Ticker"] == "EU.PA"].iloc[[-1]].copy()
        extra["Date"] += pd.Timedelta(days=1)
        extra[["Open", "High", "Low", "Close"]] = np.nan
        extra["Volume"] = 0
        return pd.concat([frame, extra], ignore_index=True)

    def test_rs_includes_europe_after_empty_final_row(self):
        clean = self.universe()
        expected = bot.compute_rs_ratings(clean)
        actual = bot.compute_rs_ratings(self.polluted(clean))
        self.assertEqual(set(actual), {"EU.PA", "US"})
        self.assertEqual(actual, expected)

    def test_indicators_ignore_empty_calendar_row_and_sort_before_rolling(self):
        clean = self.universe()
        ratings = bot.compute_rs_ratings(clean)
        expected = bot.add_indicators(clean, ratings)
        actual = bot.add_indicators(self.polluted(clean).iloc[::-1], ratings)
        pd.testing.assert_frame_equal(actual, expected)

    def test_rs_rejects_short_history(self):
        frame = history(100)
        frame["Ticker"] = "SHORT"
        self.assertEqual(bot.compute_rs_ratings(frame), {})

    def test_missing_rs_is_explicitly_unavailable(self):
        result = bot.add_indicators(self.universe(), {})
        self.assertTrue(result["RS"].isna().all())

    def run_offline(self, candidate=False):
        frame = self.universe()
        signal = bot.SEPASignaal(
            ticker="EU.PA", price=179.8, trend_passed=True, trend_details=[],
            vcp_score=2, vcp_details=[], pivot=180, stop=170, rs=80,
            pct_from_high=0, pct_from_low=30, atr=4, total_score=70)
        output = io.StringIO()
        old_cwd = Path.cwd()
        with tempfile.TemporaryDirectory() as directory:
            try:
                os.chdir(directory)
                with patch.object(bot, "bouw_bestandslijst", return_value=["tickers_042x.txt"]), \
                     patch.object(bot, "load_tickers_from_file", return_value=["EU.PA", "MISSING"]), \
                     patch.object(bot, "download_history", return_value=frame), \
                     patch.object(bot, "analyse_ticker", return_value=signal if candidate else None), \
                     patch.object(bot, "log_selectie"), \
                     patch("common.send_telegram") as telegram, \
                     patch.object(bot, "send_email", return_value=True), \
                     contextlib.redirect_stdout(output):
                    bot.run_live_engine()
                    telegram.assert_not_called()
                    self.assertNotIn("send_telegram", bot.__dict__)
                return output.getvalue(), pd.read_csv(f"ms_signalen_{bot.today_str()}.csv")
            finally:
                os.chdir(old_cwd)

    def test_live_writes_candidates_with_telegram_disabled(self):
        output, csv = self.run_offline(candidate=True)
        self.assertEqual(csv["ticker"].tolist(), ["EU.PA"])
        self.assertIn("Telegram uitgeschakeld", output)
        self.assertIn("1 beoordeeld", output)
        self.assertIn("1 zonder koersdata", output)

    def test_live_distinguishes_rejection_from_missing_data(self):
        output, csv = self.run_offline()
        self.assertTrue(csv.empty)
        self.assertIn("1 voldoen niet aan SEPA", output)
        self.assertIn("ticker", csv.columns)


if __name__ == "__main__":
    unittest.main()


import pytest

@pytest.fixture(autouse=True)
def explicit_csv_export_tests(monkeypatch):
    monkeypatch.setenv('CSV_EXPORT_ENABLED', '1')


@pytest.mark.parametrize('current_a,expected_equity', [(200.,1100.), (None,1000.)])
def test_backtest_sizes_entries_with_current_scan_prices(monkeypatch,current_a,expected_equity):
    from types import SimpleNamespace
    first=pd.Timestamp('2026-01-05');second=pd.Timestamp('2026-01-12')
    rows=[dict(Date=day,Ticker=t,Close=price) for day in (first,second)
          for t,price in [('A',100.),('B',50.),('C',100.)]]
    frame=pd.DataFrame(rows)
    if current_a is None:
        frame=frame.loc[~((frame.Ticker=='A') & (frame.Date==second))]
    else:
        frame.loc[(frame.Ticker=='A') & (frame.Date==second),'Close']=current_a
    monkeypatch.setattr(bot,'bouw_bestandslijst',lambda:['test'])
    monkeypatch.setattr(bot,'load_tickers_from_file',lambda _:['A','B','C'])
    monkeypatch.setattr(bot,'download_history',lambda *a,**kw:frame.copy())
    monkeypatch.setattr(bot,'compute_rs_ratings',lambda _: {})
    monkeypatch.setattr(bot,'add_indicators',lambda df,rs:df)
    monkeypatch.setattr(bot,'START_CAPITAL',1000.)
    monkeypatch.setattr(bot,'SLIPPAGE_PCT',0.)
    monkeypatch.setattr(bot,'trade_cost',lambda _:0.)
    def signal(ticker,group):
        if ticker=='C' and group.Date.max()==first:return None
        return SimpleNamespace(price=float(group.Close.iloc[-1]),stop=1.,pivot=1e6,atr=2.)
    monkeypatch.setattr(bot,'analyse_ticker',signal)
    sized=[]
    def size(equity,entry,stop):
        sized.append(equity)
        return 1,0.
    monkeypatch.setattr(bot,'bereken_positie',size)
    bot.run_backtest()
    # First-day B must include A; next week's C must mark A at today's price.
    # Without a current quote, retain the existing entry-price fallback.
    assert sized==[1000.,1000.,expected_equity]
