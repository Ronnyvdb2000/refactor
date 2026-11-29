"""Durable collection before publication. No automatic retry of uncertain publication."""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import importlib
import json
import math
import os
import time

BOTS = {'hoogl': ('strats.bot_01hoogl', 'run_01hoogl_full.yml', 'HooglSignaal'),
        'beurssign': ('strats.bot_01beurssign', 'run_01beurssignfull.yml', 'BeursSigSignaal')}


def encode(value):
    if type(value).__module__.startswith("numpy") and hasattr(value, "item"):
        return encode(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return {'__float__': str(value)}
    if isinstance(value, dict):
        return {k: encode(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [encode(v) for v in value]
    return value


def decode(value):
    if isinstance(value, dict):
        if set(value) == {'__float__'}:
            return float(value['__float__'])
        return {k: decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [decode(v) for v in value]
    return value


def key(ticker, us):
    return json.dumps([ticker, us], separators=(',', ':'))


def collect(conn, bot, cycle, module, batch_size=200, delay=1.0):
    from psycopg2.extras import Json
    run = os.environ['GITHUB_RUN_ID']
    sha = os.environ['GITHUB_SHA']
    cfg = module.MODUS_CFG['full']
    config_hash = hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()
    files = module.bouw_bestandslijst(cfg['bestand_suffix'])
    universe = {}
    for filename in files:
        tickers = sorted(set(module.load_tickers_from_file(filename)))
        if not tickers:
            raise RuntimeError(f'Lege bronlijst: {filename}')
        universe[filename] = tickers
    with conn.cursor() as cur:
        # One cycle per bot may collect/publish at a time, including manual starts.
        cur.execute('SELECT pg_advisory_xact_lock(741206,70)')
        cur.execute("SELECT cycle_id FROM public.source_bot_cycles WHERE bot=%s AND cycle_id<>%s AND status IN ('running','paused','publishing','needs_review')", (bot, cycle))
        if cur.fetchone():
            raise RuntimeError('Een eerdere cyclus vereist hervatting of beoordeling')
        cur.execute("INSERT INTO public.source_bot_cycles(cycle_id,bot,status,origin_run_id,source_sha,universe,config_hash,total,last_run_id) VALUES (%s,%s,'paused',%s,%s,%s,%s,0,%s) ON CONFLICT DO NOTHING", (cycle, bot, run, sha, Json(universe), config_hash, run))
        cur.execute('SELECT bot,status,source_sha,universe,config_hash,next_allowed_at FROM public.source_bot_cycles WHERE cycle_id=%s FOR UPDATE', (cycle,))
        saved_bot, status, saved_sha, saved_universe, saved_hash, due = cur.fetchone()
        if saved_bot != bot or saved_sha != sha or saved_universe != universe or saved_hash != config_hash:
            raise RuntimeError('Cycluscode, configuratie of tickerlijsten gewijzigd; beoordeling vereist')
        if status == 'completed':
            conn.commit()
            return None
        if status != 'paused' or due > datetime.now(timezone.utc):
            raise RuntimeError('Cyclus nog niet beschikbaar voor hervatting')
        cur.execute("SELECT max(next_allowed_at) FROM public.source_bot_cycles WHERE detail LIKE 'Yahoo-limiet%' AND next_allowed_at>now()")
        provider_due = cur.fetchone()[0]
        if provider_due is not None:
            print(f'Yahoo-rust geldt voor beide bots tot {provider_due.isoformat()}', flush=True)
            conn.commit()
            return None
        items = {}
        for filename, tickers in universe.items():
            us = module.is_us_beurs(filename) if bot == 'beurssign' else False
            for ticker in tickers:
                items[key(ticker, us)] = (ticker, us)
        cur.execute("UPDATE public.source_bot_cycles SET status='running',total=%s,last_run_id=%s,updated_at=now() WHERE cycle_id=%s", (len(items), run, cycle))
        cur.execute("INSERT INTO public.source_bot_attempts(run_id,cycle_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (run, cycle))
    conn.commit()
    def state(status, detail='', cooldown=0):
        print(f'{cycle}: {status}; {detail}; rust {cooldown}s', flush=True)
        with conn.cursor() as cur:
            cur.execute("UPDATE public.source_bot_cycles SET status=%s,detail=%s,next_allowed_at=now()+(%s * interval '1 second'),updated_at=now(),processed=(SELECT count(*) FROM public.source_bot_items WHERE cycle_id=%s) WHERE cycle_id=%s", (status, detail, cooldown, cycle, cycle))
        conn.commit()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT item_key,payload FROM public.source_bot_items WHERE cycle_id=%s', (cycle,))
            cached = dict(cur.fetchall())
        print(f'{cycle}: hervat vanaf {len(cached)}/{len(items)}; maximaal {batch_size} nieuwe analyses', flush=True)
        added = 0
        fx_cache = {}
        for item, (ticker, us) in items.items():
            if item in cached:
                continue
            if added >= batch_size:
                state('paused', 'Batch afgerond', 120)
                return None
            try:
                if bot == 'hoogl':
                    signal, limited = module.analyse_met_herpoging(ticker, cfg, fx_cache)
                    if limited:
                        state('paused', f'Yahoo-limiet bij {ticker}', 3600)
                        return None
                else:
                    signal = module.analyse_with_cooldown(ticker, cfg, us)
            except Exception as exc:
                if bot == 'beurssign' and isinstance(exc, module.DataUnavailable):
                    signal = None
                elif type(exc).__name__ in ('YFRateLimitError', 'YahooRateLimited'):
                    state('paused', f'Yahoo-limiet bij {ticker}', 3600)
                    return None
                else:
                    raise
            payload = encode(asdict(signal)) if signal is not None else None
            with conn.cursor() as cur:
                cur.execute('INSERT INTO public.source_bot_items(cycle_id,item_key,payload) VALUES (%s,%s,%s)', (cycle, item, Json(payload)))
                cur.execute('UPDATE public.source_bot_cycles SET processed=processed+1,updated_at=now() WHERE cycle_id=%s', (cycle,))
            conn.commit()
            cached[item] = payload
            added += 1
            if added % 25 == 0:
                print(f'{cycle}: {len(cached)}/{len(items)} opgeslagen', flush=True)
            time.sleep(delay)
        from common.source_manifest import build_manifest
        # Freeze the complete database representation before any selection is published.
        with conn.cursor() as cur:
            cur.execute('SELECT origin_run_id FROM public.source_bot_cycles WHERE cycle_id=%s FOR UPDATE', (cycle,))
            origin = cur.fetchone()[0]
            cur.execute('SELECT item_key,payload,observed_at FROM public.source_bot_items WHERE cycle_id=%s', (cycle,))
            source_rows = cur.fetchall()
            manifest, manifest_hash = build_manifest(cycle_id=cycle, bot=bot,
                universe=universe, expected_keys=items, config_hash=config_hash,
                rows=source_rows, available_at=datetime.now(timezone.utc),
                origin_run_id=origin, publication_run_id=run, publication_sha=sha)
            if cfg.get('strategie'):
                cur.execute('SELECT 1 FROM public.selecties WHERE strategie=%s AND datum=%s LIMIT 1',
                            (cfg['strategie'], manifest['decision_date']))
                if cur.fetchone():
                    raise RuntimeError('Bestaande selecties voor deze strategie en beslisdag vereisen controle; geen nieuwe publicatie')
            cur.execute('INSERT INTO public.source_bot_manifests(cycle_id,manifest,manifest_hash) VALUES (%s,%s,%s)',
                        (cycle, Json(manifest), manifest_hash))
        state('publishing', 'Verzameling en beslismoment bevroren; publicatie gestart')
        observations = {item: observed.isoformat() for item, payload, observed in source_rows}
        original_logger = getattr(module, 'log_selectie', None)
        if original_logger is not None:
            exchange_us = {module.label_voor(filename): module.is_us_beurs(filename)
                           for filename in universe} if bot == 'beurssign' else {}
            def dated_selection(**kwargs):
                item = key(kwargs['ticker'], exchange_us.get(kwargs['beurs'], False))
                parameters = dict(kwargs.get('parameters') or {})
                parameters.update(source_cycle_id=cycle, source_manifest_hash=manifest_hash,
                    source_observed_at=observations[item], source_available_at=manifest['available_at'],
                    source_signal_date=kwargs['datum'])
                kwargs.update(datum=manifest['decision_date'], parameters=parameters)
                return original_logger(**kwargs)
            module.log_selectie = dated_selection
        cls = getattr(module, BOTS[bot][2])
        def result(ticker, us=False):
            payload = cached[key(ticker, us)]
            return cls(**decode(payload)) if payload is not None else None
        # Replay the exact frozen universe, without further Yahoo calls.
        module.bouw_bestandslijst = lambda suffix: list(universe)
        module.load_tickers_from_file = lambda filename: universe[filename]
        if bot == 'hoogl':
            module.analyse_met_herpoging = lambda ticker, cfg, fx_cache: (result(ticker), False)
        else:
            def replay(ticker, cfg, us):
                signal = result(ticker, us)
                if signal is None:
                    raise module.DataUnavailable('Bewaarde analyse zonder bruikbare data')
                return signal
            module.analyse_with_cooldown = replay
        module.MODUS_CFG['full'] = dict(cfg, throttle_sec=0, pause_every=0)
        try:
            module.run_engine('full')
        finally:
            module.MODUS_CFG['full'] = cfg
            if original_logger is not None:
                module.log_selectie = original_logger
        state('completed', 'Verzameling en publicatie bevestigd')
        return True
    except BaseException:
        conn.rollback()
        state('needs_review', 'Onzekere of mislukte verwerking; controleer GitHub-log voor hervatting')
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bot', choices=BOTS)
    parser.add_argument('--cycle', default='')
    args = parser.parse_args()
    import psycopg2
    cycle = args.cycle or f"{args.bot}:{os.environ['GITHUB_RUN_ID']}"
    with psycopg2.connect(os.environ['SUPABASE_DB_URL'], connect_timeout=30) as conn:
        collect(conn, args.bot, cycle, importlib.import_module(BOTS[args.bot][0]))


if __name__ == '__main__':
    main()
