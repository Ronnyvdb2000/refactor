"""Enrich sel_par directly; no reads/writes of the three legacy feature stores."""
from datetime import date, datetime, timedelta, timezone
import math
import time

import pandas as pd
import numpy as np

from maintenance.sel_par_batches import EnrichmentBatch

HORIZONS = (5, 10, 20, 30, 60)
TECH = ('atr14 atr14_pct rsi14 ibs ma50 ma200 pct_from_ma50 pct_from_ma200 '
        'vol_ratio_20d high52w pct_from_high52w macd macd_signaal macd_hist '
        'bb_breedte bb_percent_b stoch_k stoch_d adx14 rel_sterkte_20d hv20 hv60 '
        'dagen_sinds_low52w vol_ratio_50d ema8 ema20 pct_from_ema8 pct_from_ema20 '
        'ema8_minus_ema20').split()
REQUIRED = TECH[:11]


class DataUnavailable(ValueError):
    """A source instrument has no usable history; not a database/system failure."""


class LabelReview(ValueError):
    """Preserve existing targets and flag their split basis for review."""


def database_value(value):
    """psycopg2 must receive native values, never NumPy 2 scalar reprs."""
    if isinstance(value,np.generic):
        value=value.item()
    if isinstance(value,float) and not math.isfinite(value):
        return None
    return value


def finite(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def technical_repair_needed(row):
    from common.model_inputs import technical_day
    return (not row.get('technicals_aanwezig')
            or any(finite(row.get('tech_'+name)) is None for name in REQUIRED)
            or str(row.get('tech_koersdatum') or row['datum']) != str(technical_day(row['datum']).date()))


def snapshot_rejection_reasons(row):
    from common.model_inputs import technical_day
    if not row['selection_seeded']:return ['selection_not_seeded']
    reasons=[]
    if any(finite(row.get('tech_'+name)) is None for name in REQUIRED):
        reasons.append('missing_or_nonfinite_features')
    if row['bar_datum'] != str(technical_day(row['datum']).date()):
        reasons.append('wrong_technical_date')
    quote=finite(row.get('koers_selectiedatum'))
    if quote is None or quote<=0:reasons.append('invalid_selection_price')
    return reasons


def fundamental_values(data, selection_day, observed):
    values = {'fund_'+key: value if isinstance(value,bool) else finite(value)
              for key,value in data.items()}
    values.update(fund_observatiedatum=observed.date(),fund_bijgewerkt_op=observed,
                  fundamentals_aanwezig=True,
                  fundamentals_tijdig_bekend=observed.date()<=date.fromisoformat(selection_day))
    return values


def closed_history(history, cutoff):
    out = history.copy()
    out.index = pd.to_datetime(out.index).tz_localize(None).normalize()
    if out.index.has_duplicates or out.index.hasnans:
        raise DataUnavailable('Dubbele of ongeldige koersdatums')
    out = out.sort_index()
    return out.loc[out.index <= pd.Timestamp(cutoff)]


def labels(history, row, cutoff, diagnostics=None):
    """Count observed sessions, preserve split basis, record actual target dates."""
    diagnostics = {} if diagnostics is None else diagnostics
    diagnostics.update({str(h): 'unresolved_input' for h in HORIZONS})
    hist = closed_history(history, cutoff)
    target = pd.Timestamp(row['datum'])
    pos = hist.index.searchsorted(target, side='right') - 1
    if pos < 0 or (target-hist.index[pos]).days > 7:
        return {}, {}
    entry = finite(row.get('koers_selectiedatum'))
    if entry is None or entry <= 0:
        return {}, {}
    # Yahoo Close history is split adjusted. Use the existing repository's split
    # convention and stop on suspect unit changes rather than guess a correction.
    splits = hist.get('Stock Splits', pd.Series(0.0, index=hist.index))
    subsequent = pd.to_numeric(splits.iloc[pos+1:], errors='coerce')
    factor = float(subsequent.loc[subsequent > 0].prod())
    if not math.isfinite(factor) or factor <= 0:
        return {}, {}
    basis = entry / factor
    if not math.isfinite(basis) or basis <= 0:
        return {}, {}
    existing_basis = finite(row.get('rendement_basis_koers'))
    if existing_basis is None and factor != 1 and any(row.get(f'koers_{h}d') is not None for h in HORIZONS):
        raise LabelReview('Gekopieerde labels met onbekende splitbasis vereisen controle')
    # A later split changes the scale of downloaded history. Never mix that new
    # scale with earlier stored targets; flag for explicit review instead.
    if existing_basis and not math.isclose(existing_basis, basis, rel_tol=1e-6):
        raise LabelReview('Splitbasis gewijzigd; bestaande labels vereisen controle')
    values, dates = {}, {}
    for h in HORIZONS:
        complete = row.get(f'koers_{h}d') is not None and row.get(f'rendement_{h}d_pct') is not None
        if complete and (row.get('koersdatums') or {}).get(str(h)):
            diagnostics[str(h)] = 'stored_label_preserved'
            continue
        end = pos+h
        if end >= len(hist):
            diagnostics[str(h)] = 'insufficient_observed_sessions'
            continue
        window = pd.to_numeric(hist.Close.iloc[pos:end+1], errors='coerce')
        if (not window.map(lambda x: math.isfinite(x) and x > 0).all()
                or window.index.to_series().diff().dt.days.gt(7).any()):
            diagnostics[str(h)] = 'invalid_price_or_history_gap'
            continue
        close = float(window.iloc[-1])
        ratio = close/basis
        if not math.isfinite(ratio) or not math.isfinite((ratio-1)*100):
            diagnostics[str(h)] = 'nonfinite_return'
            continue
        # A finite observed crash or large gain is an outcome, not a data error.
        # Split/unit checks remain independent of return magnitude.
        # Existing copied values are retained. Do not fill a missing return from
        # a different freshly downloaded close without checking consistency.
        stored = finite(row.get(f'koers_{h}d'))
        if complete and stored is None:
            diagnostics[str(h)] = 'invalid_stored_label'
            continue
        if stored is not None and not math.isclose(stored, close, rel_tol=1e-6):
            diagnostics[str(h)] = 'stored_price_conflict'
            continue
        if complete:
            stored_return = finite(row.get(f'rendement_{h}d_pct'))
            diagnostics[str(h)] = 'stored_return_conflict'
            if stored_return is not None and math.isclose(stored_return, (ratio-1)*100, rel_tol=1e-6, abs_tol=1e-6):
                dates[str(h)] = hist.index[end].date().isoformat()
                diagnostics[str(h)] = 'stored_label_verified'
            continue  # Preserve both original values, including conflicting labels.
        values.update({f'koers_{h}d': close, f'rendement_{h}d_pct': (ratio-1)*100,
                       f'status_{h}d': 'rechtstreeks_berekend'})
        dates[str(h)] = hist.index[end].date().isoformat()
        diagnostics[str(h)] = 'computed'
    if values or dates:
        values['rendement_basis_koers'] = basis
        values['forward_bron_aanwezig'] = True
        values['forward_bijgewerkt_op'] = datetime.now(timezone.utc).replace(tzinfo=None)
    return values, dates


def technical_values(indicators, selection_day):
    from common.model_inputs import technical_day
    target = technical_day(selection_day)
    pos = indicators.index.searchsorted(target, side='right')-1
    if pos < 251 or indicators.index[pos] != target:
        return {}
    row = indicators.iloc[pos]
    values = {f'tech_{name}': finite(row.get(name.upper())) for name in TECH}
    if any(values['tech_'+name] is None for name in REQUIRED):
        return {}
    values['tech_dagen_sinds_low52w'] = (int(values['tech_dagen_sinds_low52w'])
                                       if values['tech_dagen_sinds_low52w'] is not None else None)
    values['tech_koersdatum'] = indicators.index[pos].date()
    values['tech_bijgewerkt_op'] = datetime.now(timezone.utc).replace(tzinfo=None)
    values['technicals_aanwezig'] = True
    return values


def update_row(conn, row, values, dates=None, status=None):
    from psycopg2 import sql
    from psycopg2.extras import Json
    # Keep one attempt per UTC day for retry ordering, without publishing an
    # identical status-only row again on every rerun of the same day.
    if not values and not dates and status:
        previous = row.get('verrijking_status') or {}
        same = all(previous.get(k) == v for k,v in status.items() if k != 'geprobeerd_op')
        same_day = str(previous.get('geprobeerd_op', ''))[:10] == str(status.get('geprobeerd_op', ''))[:10]
        if same and same_day:
            return False
    if not values and not dates and not status:
        return False
    assignments, args = [], []
    # Technical rows form one coherent snapshot; partial old rows must not be
    # silently mixed with adjusted values from a different observation.
    for key, value in values.items():
        if key.startswith('koers_') or key.startswith('rendement_'):
            assignments.append(sql.SQL('{0}=COALESCE({0},%s)').format(sql.Identifier(key)))
        else:
            assignments.append(sql.SQL('{}=%s').format(sql.Identifier(key)))
        args.append(database_value(value))
    if dates:
        assignments.append(sql.SQL('koersdatums=koersdatums || %s'))
        args.append(Json(dates))
    if status:
        assignments.append(sql.SQL('verrijking_status=verrijking_status || %s'))
        args.append(Json(status))
    args.extend([database_value(row['ticker']), database_value(row['datum'])])
    with conn.cursor() as cur:
        cur.execute(sql.SQL('UPDATE public.sel_par SET {} WHERE ticker=%s AND datum=%s')
                    .format(sql.SQL(',').join(assignments)), args)
    return True


def enrichment_plan(conn, cutoff):
    """Select pending rows identically for preparation and current-head publication."""
    from psycopg2.extras import RealDictCursor
    from common.model_inputs import technical_day_sql
    clauses = ["NOT coalesce(technicals_aanwezig,false)",
               "NOT coalesce(fundamentals_aanwezig,false)"]
    clauses.extend('tech_'+name+' IS NULL' for name in REQUIRED)
    clauses.extend("tech_"+name+"::text IN ('NaN','Infinity','-Infinity')" for name in REQUIRED)
    clauses.append('coalesce(tech_koersdatum,datum::date) IS DISTINCT FROM '+technical_day_sql('datum'))
    for h in HORIZONS:
        clauses.append(f"(selectiedatum <= %s::date - {math.ceil(h*7/5)} "
                       f"AND koers_selectiedatum>0 AND (koers_{h}d IS NULL OR rendement_{h}d_pct IS NULL "
                       f"OR NULLIF(koersdatums->>'{h}','') IS NULL))")
    # Strategy snapshots are large JSON values and are never needed to enrich
    # a row. Do not fetch/decode every strategy payload again for this plan.
    columns = ['ticker','datum','koers_selectiedatum','technicals_aanwezig',
               'fundamentals_aanwezig','tech_koersdatum','koersdatums',
               'rendement_basis_koers','verrijking_status']
    columns += ['tech_'+name for name in REQUIRED]
    columns += [name for h in HORIZONS for name in (f'koers_{h}d',f'rendement_{h}d_pct')]
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute('SELECT '+','.join(columns)+' FROM public.sel_par WHERE selectiedatum<=%s AND ('+
                    ' OR '.join(clauses)+') ORDER BY '
                    "verrijking_status->>'geprobeerd_op' NULLS FIRST,ticker,datum", [cutoff]*6)
        rows = cur.fetchall()
    grouped = {}
    for row in rows:
        grouped.setdefault(row['ticker'], []).append(dict(row))
    return rows, grouped


def enrich(conn, cutoff, max_tickers=2000, budget_minutes=150):
    import yfinance as yf
    from psycopg2.extras import RealDictCursor
    from common.yahoo import stop_on_throttle, YahooRateLimited
    from common.model_inputs import technical_day_sql
    from scripts.bouw_generieke_technicals import bereken_indicatoren
    from scripts.bouw_generieke_fundamentals import haal_fundamentals_op
    plan_started = time.monotonic()
    rows, grouped = enrichment_plan(conn, cutoff)
    plan_seconds = time.monotonic()-plan_started
    report = dict(tickers_pending=len(grouped), tickers_processed=0, technical_rows=0,
                  fundamental_rows=0, label_rows=0, errors=[], review=[], deferred=0)
    if not grouped:
        report['complete_execution'] = True
        return report
    import os
    from maintenance.sel_par_prepared import PreparedInputs
    cache = PreparedInputs(os.environ['SEL_PAR_PREPARED_INPUTS'], cutoff) if os.getenv('SEL_PAR_PREPARED_INPUTS') else None
    if cache:
        cache.require_tickers(dict(list(grouped.items())[:max_tickers]))
    report['provider_io_under_writer'] = not bool(cache)
    batch = EnrichmentBatch(conn, enabled=bool(cache))
    timings = dict(plan_seconds=plan_seconds, prepared_load_seconds=0.0, calculation_seconds=0.0, sql_seconds=0.0)
    started_at = time.monotonic()
    deadline = started_at+budget_minutes*60
    index = None
    earliest = min((r['datum'] for r in rows), default=cutoff.isoformat())
    start = (date.fromisoformat(earliest)-timedelta(days=550)).isoformat()
    end = (cutoff+timedelta(days=1)).isoformat()
    # Include the same benchmark used by the existing indicator calculator.
    if cache:
        benchmark = None
    else:
        with stop_on_throttle():
            benchmark = yf.Ticker('^GSPC').history(start=start,end=end,auto_adjust=True,timeout=20)
    if benchmark is not None and not benchmark.empty:
        index = closed_history(benchmark, cutoff).Close
    for ticker, selections in grouped.items():
        if report['tickers_processed'] >= max_tickers:
            report['stop_reason'] = 'ticker_limit'
            break
        if time.monotonic() >= deadline:
            report['stop_reason'] = 'time_budget'
            break
        report['tickers_processed'] += 1
        changed = dict(technical_rows=0, fundamental_rows=0, label_rows=0)
        batch.begin()
        try:
            if '/' in ticker:
                raise DataUnavailable('Pairsymbool: geen afzonderlijk aandeel')
            load_started = time.monotonic()
            prepared = cache.load(ticker, selections) if cache else None
            timings['prepared_load_seconds'] += time.monotonic()-load_started
            if cache:
                hist = prepared['history']
            else:
                with stop_on_throttle():
                    hist = yf.Ticker(ticker).history(start=start,end=end,auto_adjust=False,timeout=20)
            if hist is None or hist.empty:
                raise DataUnavailable('Geen koershistorie')
            hist = closed_history(hist, cutoff)
            adjusted = hist.copy()
            if 'Adj Close' in hist:
                factor = hist['Adj Close']/hist['Close']
                for column in ('Open','High','Low','Close'):
                    adjusted[column] = hist[column]*factor
            indicators = prepared['indicators'] if cache else bereken_indicatoren(adjusted, index)
            fund, fund_status = None, 'niet_nodig'
            if any(not r.get('fundamentals_aanwezig') for r in selections):
                if cache:
                    fund, fund_status = prepared['fundamentals'], prepared['fund_status']
                else:
                    with stop_on_throttle():
                        fund, fund_status = haal_fundamentals_op(ticker)
                if fund_status == 'rate_limit':
                    raise YahooRateLimited('Fundamentals providerstop')
            for row in selections:
                calculation_started = time.monotonic()
                values, status = {}, {'geprobeerd_op':datetime.now(timezone.utc).isoformat()}
                if technical_repair_needed(row):
                    tech = technical_values(indicators, row['datum'])
                    values.update(tech)
                    status['technicals'] = 'aangevuld' if tech else 'onvoldoende_historie_of_features'
                    if not tech:
                        target = pd.Timestamp(row['datum'])
                        pos = indicators.index.searchsorted(target, side='right')-1
                        status['technical_details'] = dict(
                            available_sessions=int(max(0, pos+1)), required_sessions=252,
                            missing_features=([name for name in REQUIRED
                                if finite(indicators.iloc[pos].get(name.upper())) is None]
                                if pos >= 0 else list(REQUIRED)),
                            price_quality=prepared.get('price_quality', {}) if cache else {})
                    changed['technical_rows'] += bool(tech)
                if not row.get('fundamentals_aanwezig'):
                    if fund:
                        observed = datetime.fromisoformat(prepared['observed_at']) if cache else datetime.now(timezone.utc)
                        values.update(fundamental_values(fund,row['datum'],observed))
                        changed['fundamental_rows'] += 1
                    status['fundamentals'] = fund_status
                try:
                    label_diagnostics = {}
                    newlabels, dates = labels(hist, row, cutoff, diagnostics=label_diagnostics)
                    status['label_horizons'] = label_diagnostics
                except LabelReview as exc:
                    # A historical target requiring review must not roll back valid
                    # technical/fundamental snapshots or unrelated stocks.
                    newlabels, dates = {}, {}
                    status['labels_review'] = str(exc)
                    status['label_horizons'] = {str(h): 'basis_requires_review' for h in HORIZONS}
                    report['review'].append({'ticker':ticker,'datum':row['datum'],'reason':str(exc)})
                values.update(newlabels)
                changed['label_rows'] += bool(newlabels)
                timings['calculation_seconds'] += time.monotonic()-calculation_started
                sql_started = time.monotonic()
                update_row(conn,row,values,dates,status)
                timings['sql_seconds'] += time.monotonic()-sql_started
            batch.finish(len(selections))
            for key, value in changed.items():
                report[key] += value
        except YahooRateLimited:
            batch.abort()
            report['stop_reason'] = 'provider_stop'
            report['errors'].append({'ticker':ticker,'reason':'providerstop'})
            break
        except DataUnavailable as exc:
            batch.rollback_ticker()
            report['review'].append({'ticker':ticker,'reason':str(exc)})
            try:
                for row in selections:
                    update_row(conn,row,{},status={'data_review':str(exc),
                               'label_horizons':{str(h): 'history_or_input_unavailable' for h in HORIZONS},
                               'geprobeerd_op':datetime.now(timezone.utc).isoformat()})
            except Exception as review_error:
                batch.abort()
                report['errors'].append({'ticker':ticker,'reason':str(review_error)[:180]})
            else:
                batch.finish(len(selections))
        except Exception as exc:
            batch.abort()
            report['errors'].append({'ticker':ticker,'reason':str(exc)[:180]})
        if not cache:
            time.sleep(0.3)
    batch.flush()  # Also acknowledge the final short batch after a limit/error.
    report['timings'] = dict(**{k:round(v,3) for k,v in timings.items()},
        commit_seconds=round(batch.commit_seconds,3), batches=batch.commits,
        total_seconds=round(time.monotonic()-plan_started,3))
    report['deferred'] = max(0,len(grouped)-report['tickers_processed'])
    report['complete_execution'] = not report['errors'] and not report['deferred']
    return report


def exchange_suffix(ticker):
    """Yahoo-style exchange suffix; tickers without suffix are US listings."""
    return str(ticker).rsplit('.', 1)[1].upper() if '.' in str(ticker) else 'US'


def rejection_context(rejected):
    """Per selection date: which technical dates and exchanges explain the rejections.

    Pure aggregation for the diagnostics file; it never influences the release decision.
    """
    out = {}
    for item in rejected:
        day = out.setdefault(item['selection_date'], dict(technical_dates={}, exchanges={}))
        suffix = exchange_suffix(item['ticker'])
        for reason in item['reasons']:
            if reason == 'wrong_technical_date':
                dates = day['technical_dates']
                dates[str(item['technical_date'])] = dates.get(str(item['technical_date']), 0) + 1
            by_exchange = day['exchanges'].setdefault(reason, {})
            by_exchange[suffix] = by_exchange.get(suffix, 0) + 1
    return out


PRICE_QUERY = ('SELECT ticker,datum,count(*) AS rows,'
               'count(*) FILTER (WHERE koers IS NULL) AS null_rows,'
               'count(*) FILTER (WHERE koers<=0) AS nonpositive_rows,'
               'count(DISTINCT koers) FILTER (WHERE koers>0) AS distinct_positive,'
               'min(koers) FILTER (WHERE koers>0) AS min_koers,'
               'max(koers) FILTER (WHERE koers>0) AS max_koers,'
               'count(DISTINCT strategie) AS strategies FROM public.selecties '
               "WHERE position('/' in ticker)=0 AND datum::date BETWEEN %s AND %s GROUP BY ticker,datum")


def classify_price_rows(price_rows, invalid_keys):
    """Explain rejected `invalid_selection_price` rows from the canonical source selections.

    Categories (per ticker/day): no_positive_price (every source price missing or <=0),
    multiple_prices (several different positive prices, i.e. strategies disagree),
    single_price_but_invalid (one positive source price although sel_par has none).
    Diagnostics only: nothing here changes which rows are released.
    """
    days = {}
    found = set()
    for row in price_rows:
        key = (row.get('ticker'), str(row.get('datum')))
        if key not in invalid_keys:
            continue
        found.add(key)
        day = days.setdefault(key[1], dict(invalid_price_rows=0, no_positive_price=0, multiple_prices=0,
                                          single_price_but_invalid=0, not_found_in_selecties=0, _spreads=[]))
        day['invalid_price_rows'] += 1
        distinct = int(row.get('distinct_positive') or 0)
        if distinct == 0:
            day['no_positive_price'] += 1
        elif distinct > 1:
            day['multiple_prices'] += 1
            low, high = finite(row.get('min_koers')), finite(row.get('max_koers'))
            if low and high and low > 0:
                day['_spreads'].append(round(100 * (high - low) / low, 4))
        else:
            day['single_price_but_invalid'] += 1
    for ticker, day_text in invalid_keys - found:
        day = days.setdefault(day_text, dict(invalid_price_rows=0, no_positive_price=0, multiple_prices=0,
                                            single_price_but_invalid=0, not_found_in_selecties=0, _spreads=[]))
        day['invalid_price_rows'] += 1
        day['not_found_in_selecties'] += 1
    for day in days.values():
        spreads = sorted(day.pop('_spreads'))
        day['spread_pct'] = (dict(median=spreads[len(spreads) // 2],
                                  p95=spreads[min(len(spreads) - 1, int(len(spreads) * .95))],
                                  max=spreads[-1]) if spreads else None)
    return days


def price_diagnostics(conn, cutoff, rejected):
    """Read-only cause analysis; a failure here is reported but never blocks or changes the release."""
    invalid_keys = {(item['ticker'], item['selection_date']) for item in rejected
                    if 'invalid_selection_price' in item['reasons']}
    if not invalid_keys:
        return {}
    try:
        from psycopg2.extras import RealDictCursor
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(PRICE_QUERY, (cutoff - timedelta(days=3), cutoff))
            rows = cur.fetchall()
        return classify_price_rows(rows, invalid_keys)
    except Exception as error:  # noqa: BLE001 - diagnostics must not block the release path
        try:
            conn.rollback()
        except Exception as rollback_error:  # noqa: BLE001
            return dict(error=type(error).__name__, rollback_error=type(rollback_error).__name__)
        return dict(error=type(error).__name__)



def publish_input_manifest(conn, cutoff, *, required_parts, source_manifests=None, source_coverage=None):
    """Release scoring only for sufficiently covered, correctly dated sel_par rows."""
    import os
    from psycopg2.extras import RealDictCursor
    from common.feature_pipeline import write_feature_manifest
    from common.model_inputs import technical_day
    if not os.environ.get('FEATURE_BUILD_MANIFEST'):
        return
    columns=','.join('p.tech_'+name for name in REQUIRED)
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        # The denominator comes from canonical source selections, never just the
        # successfully copied sel_par subset. Missing seed rows remain pending.
        cur.execute('SELECT s.ticker,s.datum,p.koers_selectiedatum,p.verrijking_status, '
                    '(p.ticker IS NOT NULL) AS selection_seeded, '
                    'coalesce(p.tech_koersdatum::text,p.datum) bar_datum,'+columns+
                    ' FROM (SELECT DISTINCT ticker,datum FROM public.selecties '
                    "WHERE position('/' in ticker)=0 AND datum::date BETWEEN %s AND %s) s "
                    'LEFT JOIN public.sel_par p ON p.ticker=s.ticker AND p.datum=s.datum',
                    (cutoff-timedelta(days=3),cutoff))
        rows=cur.fetchall()
    diagnosis=[]
    rejected=[]
    from collections import Counter
    reason_counts={}
    coverage={}
    seen=set()
    from common.market_calendar import market_closed, all_markets_closed
    closed_rows=0
    for row in rows:
        # Beurs dicht volgens de kalender: er kon geen koers zijn, dus niet meetellen.
        if market_closed(row['ticker'],date.fromisoformat(str(row['datum']))):
            closed_rows+=1
            continue
        key=(row['ticker'],row['datum'])
        if key in seen:
            raise ValueError('Dubbele ticker/peildatum in vrijgave')
        seen.add(key)
        reasons=snapshot_rejection_reasons(row)
        ready=not reasons
        quote=finite(row['koers_selectiedatum'])
        if reasons:
            counter=reason_counts.setdefault(str(row['datum']),Counter())
            counter.update(reasons)
            rejected.append(dict(ticker=row['ticker'],selection_date=str(row['datum']),
                                 technical_date=row['bar_datum'],reasons=reasons,
                                 missing_features=[name for name in REQUIRED if finite(row.get('tech_'+name)) is None],
                                 enrichment_status=row.get('verrijking_status') or {}))
        diagnosis.append(dict(status='geschreven' if ready else 'ontbreekt',
                              koersdatum=row['bar_datum']))
        counts=coverage.setdefault(row['datum'],dict(expected_tickers=0,valid_tickers=0,excluded_tickers=0,pending_tickers=0))
        counts['expected_tickers']+=1
        counts['valid_tickers']+=int(ready)
        status=row.get('verrijking_status') or {}
        confirmed=row['selection_seeded'] and (ready or bool(status.get('geprobeerd_op') or status.get('data_review')) or quote is None or quote<=0)
        counts['excluded_tickers']+=int(not ready and confirmed)
        counts['pending_tickers']+=int(not confirmed)
    if not coverage:
        raise ValueError('Geen recente selecties voor vrijgave van sel_par')
    import json
    from pathlib import Path
    diagnostics=Path('results/sel_par_input_diagnostics.json')
    diagnostics.parent.mkdir(parents=True,exist_ok=True)
    diagnostics.write_text(json.dumps(dict(coverage=coverage,rejection_reasons=reason_counts,
                                           rejection_context=rejection_context(rejected),
                                           price_diagnostics=price_diagnostics(conn,cutoff,rejected),
                                           rejected_snapshots=rejected),default=str,indent=2)+'\n')
    latest=max(coverage)
    # Dagen na de nieuwste dekkingsdag waarop geen enkele beurs open was.
    from common.selection_dates import technical_date
    closed_days,probe=[],technical_date(cutoff)
    while str(probe)>str(latest) and all_markets_closed(probe):
        closed_days.append(probe.isoformat())
        probe=technical_date(probe-timedelta(days=1))
    if closed_rows:
        print(f'::notice::{closed_rows} selectierijen niet meegeteld: beurs gesloten volgens de kalender',flush=True)
    good,total=coverage[latest]['valid_tickers'],coverage[latest]['expected_tickers']
    from common.feature_coverage import publication_policy
    minimum, exception = publication_policy(cutoff, latest, coverage[latest], os.environ)
    if good/total < minimum:
        raise ValueError(f'Nieuwste selectiedatum {latest}: slechts {good}/{total} bruikbare technische snapshots; geen vrijgave')
    os.environ['FEATURE_SELECTION_CUTOFF']=cutoff.isoformat()
    provenance = {'source_manifests': source_manifests} if source_manifests else {}
    if exception is not None:
        provenance['technical_coverage'] = exception
        print(f'::warning::Expliciet gedeeltelijk technisch herstel: {good}/{total} complete snapshots; overige tickers uitgesloten', flush=True)
    if closed_days:
        provenance['market_closed_days'] = closed_days
    if source_coverage is not None:
        provenance['source_coverage'] = source_coverage
    for day, counts in sorted(coverage.items()):
        if day != latest and counts['valid_tickers']/counts['expected_tickers'] < .80:
            print(f"::warning::Historische dekking {day}: {counts['valid_tickers']}/{counts['expected_tickers']}; onbruikbare rijen blijven uitgesloten", flush=True)
    return write_feature_manifest(diagnosis,minimum,readiness=dict(
        latest_selection_date=latest, minimum_coverage=minimum,
        coverage_by_selection_date=coverage,required_parts=required_parts,**provenance))
