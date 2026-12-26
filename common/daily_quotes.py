"""Optional native daily quote adapter; no object-storage imports when disabled."""
import os
import pandas as pd


def prepared_daily(tickers,consumer,*,start=None,end=None):
    if os.getenv('CENTRAL_QUOTES_PATH'):
        from common.central_quote_reader import prepared
        consumed, frame = prepared(tickers, start=start, end=end)
        remaining = [t for t in tickers if t not in set(consumed)]
        if not remaining or not os.getenv('SHARED_QUOTES_SUBSET_PATH'):
            return consumed, frame
        from common.provider_subset import prepared_daily as materialized
        others, extra = materialized(remaining, consumer, start=start, end=end)
        return consumed + others, pd.concat([frame, extra], ignore_index=True)
    if not os.getenv('SHARED_QUOTES_SUBSET_PATH'):return [],pd.DataFrame()
    from common.provider_subset import prepared_daily as materialized
    return materialized(tickers,consumer,start=start,end=end)
