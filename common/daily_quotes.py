"""Optional native daily quote adapter; no object-storage imports when disabled."""
import os
import pandas as pd


def prepared_daily(tickers,consumer,*,start=None,end=None):
    if not os.getenv('SHARED_QUOTES_SUBSET_PATH'):return [],pd.DataFrame()
    from common.provider_subset import prepared_daily as materialized
    return materialized(tickers,consumer,start=start,end=end)
