"""Lightgbm v2 data.

Runtime settings and collaborators are explicit keyword dependencies.
The original entry module supplies these to retain its public API.
"""

from common.sel_par_inputs import sel_par_query, input_columns

import pandas as pd

def heeft_kolom(conn, tabel, kolom, *, input_columns=input_columns, sel_par_query=sel_par_query):
    projection = input_columns(tabel)
    if projection is not None:
        return kolom in projection
    with conn.cursor() as cur:
        cur.execute(
            sel_par_query("SELECT 1 FROM information_schema.columns "
            "WHERE table_name = %s AND column_name = %s LIMIT 1"),
            (tabel, kolom),
        )

        return cur.fetchone() is not None


def bouw_query(met_strategie, uitsluiten):
    where = ""
    params = None

    order = "ORDER BY ticker, datum"

    if met_strategie:
        order = "ORDER BY ticker, datum, strategie"

        if uitsluiten:
            where = "WHERE strategie <> ALL(%(uitsluiten)s)"
            params = {"uitsluiten": list(uitsluiten)}

    query = f"""
    WITH fr_dedup AS (
        SELECT DISTINCT ON (ticker, datum)
            ticker,
            datum,
            fwd_ret_10d,
            fwd_ret_30d,
            fwd_ret_60d,
            label_end_10d, label_end_30d, label_end_60d, labels_review
        FROM forward_returns
        {where}
        {order}
    )
    SELECT
        gt.ticker,
        gt.datum,
        gt.atr14,
        gt.atr14_pct,
        gt.rsi14,
        gt.ibs,
        gt.ma50,
        gt.ma200,
        gt.pct_from_ma50,
        gt.pct_from_ma200,
        gt.vol_ratio_20d,
        gt.high52w,
        gt.pct_from_high52w,
        fr_dedup.fwd_ret_10d,
        fr_dedup.fwd_ret_30d,
        fr_dedup.fwd_ret_60d,
        fr_dedup.label_end_10d, fr_dedup.label_end_30d, fr_dedup.label_end_60d, fr_dedup.labels_review
    FROM generieke_technicals gt
    JOIN fr_dedup
        ON fr_dedup.ticker = gt.ticker
        AND fr_dedup.datum = gt.datum
    ORDER BY gt.datum, gt.ticker
    """

    return query, params


def get_training_data(conn, uitsluiten, *, bouw_query, heeft_kolom, sel_par_query=sel_par_query):
    print()
    print("=" * 70)
    print("DATASET OPHALEN")
    print("=" * 70)

    met_strategie = heeft_kolom(
        conn,
        "forward_returns",
        "strategie",
    )

    if uitsluiten and not met_strategie:
        print(
            "WAARSCHUWING: forward_returns heeft geen kolom "
            "'strategie'; --exclude-strategie wordt genegeerd."
        )

        uitsluiten = []

    print(
        f"forward_returns.strategie aanwezig : {met_strategie}"
    )
    print(
        f"Uitgesloten strategieen            : {uitsluiten or '-'}"
    )

    query, params = bouw_query(met_strategie, uitsluiten)

    df = pd.read_sql(
        sel_par_query(query),
        conn,
        params=params,
    )

    if df.empty:
        raise RuntimeError(
            "Supabase gaf 0 rijen terug uit "
            "generieke_technicals + forward_returns."
        )

    df["datum"] = pd.to_datetime(
        df["datum"],
        errors="coerce",
    )

    df = df.dropna(subset=["datum"])

    print(f"Rijen opgehaald : {len(df):,}")
    print(f"Tickers         : {df['ticker'].nunique():,}")
    print(f"Datums          : {df['datum'].nunique():,}")
    print(f"Van             : {df['datum'].min()}")
    print(f"Tot             : {df['datum'].max()}")

    for h in ("10d", "30d", "60d"):
        kolom = f"fwd_ret_{h}"

        if kolom in df.columns:
            aantal = df[kolom].notna().sum()

            print(
                f"Rijen met {kolom:<11}: {aantal:,}"
            )

    return df


def preflight_report(df, horizons, *, MIN_DATUMS, MIN_RIJEN_TEST, MIN_RIJEN_TRAINING):
    rapport = {}

    print()
    print("=" * 70)
    print("PREFLIGHT — DATA-BESCHIKBAARHEID PER HORIZON")
    print("=" * 70)

    print(
        f"{'Horizon':>8} | {'Rijen':>9} | "
        f"{'Datums':>7} | Status"
    )

    print("-" * 70)

    min_rijen = MIN_RIJEN_TRAINING + MIN_RIJEN_TEST

    for horizon in horizons:
        kolom = f"fwd_ret_{horizon}"

        if kolom not in df.columns:
            rapport[horizon] = (
                False,
                f"kolom {kolom} ontbreekt",
                0,
                0,
            )

            print(
                f"{horizon:>8} | {'-':>9} | "
                f"{'-':>7} | KOLOM ONTBREEKT"
            )

            continue

        mask = df[kolom].notna()

        n_rijen = int(mask.sum())

        n_datums = (
            int(df.loc[mask, "datum"].nunique())
            if n_rijen
            else 0
        )

        if n_rijen < min_rijen:
            status = f"TE WEINIG RIJEN (min {min_rijen})"
            reden = f"te weinig bruikbare rijen: {n_rijen}"

        elif n_datums < MIN_DATUMS:
            status = f"TE WEINIG DATUMS (min {MIN_DATUMS})"
            reden = (
                f"slechts {n_datums} verschillende datums"
            )

        else:
            status = "OK"
            reden = ""

        rapport[horizon] = (
            status == "OK",
            reden,
            n_rijen,
            n_datums,
        )

        print(
            f"{horizon:>8} | {n_rijen:>9,} | "
            f"{n_datums:>7,} | {status}"
        )

    print("=" * 70)

    return rapport


def prepare_horizon_data(
    df,
    horizon,
    target_mode,
    *,
    FEATURE_COLUMNS,
    MIN_RIJEN_PER_DATUM,
):
    target_column = f"fwd_ret_{horizon}"

    if target_column not in df.columns:
        raise RuntimeError(
            f"Doelkolom ontbreekt: {target_column}"
        )

    work = df.copy()

    work["datum"] = pd.to_datetime(
        work["datum"],
        errors="coerce",
    )

    work = work.drop_duplicates(
        subset=["ticker", "datum"],
        keep="first",
    )

    work[target_column] = pd.to_numeric(
        work[target_column],
        errors="coerce",
    )

    work = work.dropna(
        subset=[target_column, "datum"]
    )

    for feature in FEATURE_COLUMNS:
        work[feature] = pd.to_numeric(
            work[feature],
            errors="coerce",
        )

    work = work.dropna(
        subset=FEATURE_COLUMNS
    )

    work["is_profitable"] = (
        work[target_column] > 0
    ).astype(int)

    if target_mode == "excess":
        aantal = (
            work.groupby("datum")[target_column]
            .transform("size")
        )

        work = work[
            aantal >= MIN_RIJEN_PER_DATUM
        ].copy()

        mediaan = (
            work.groupby("datum")[target_column]
            .transform("median")
        )

        work["target"] = (
            work[target_column] > mediaan
        ).astype(int)

    else:
        work["target"] = work["is_profitable"]

    work = (
        work.sort_values(["datum", "ticker"])
        .reset_index(drop=True)
    )

    work.attrs['target_mode'] = target_mode
    return work


def time_split(
    df,
    horizon,
    embargo=True,
    *,
    DATUMS_WAARSCHUWING,
    MIN_DATUMS,
    MIN_RIJEN_PER_DATUM,
    MIN_RIJEN_TEST,
    MIN_RIJEN_TRAINING,
    TRAIN_FRACTIE,
    embargo_kalenderdagen,
    purged_training,
):
    min_rijen = (
        MIN_RIJEN_TRAINING + MIN_RIJEN_TEST
    )

    if len(df) < min_rijen:
        raise RuntimeError(
            f"Te weinig bruikbare rijen: {len(df)}. "
            f"Minimaal {min_rijen} vereist."
        )

    dates = (
        df["datum"]
        .drop_duplicates()
        .sort_values()
        .reset_index(drop=True)
    )

    if len(dates) < MIN_DATUMS:
        raise RuntimeError(
            f"Slechts {len(dates)} verschillende datums; "
            f"minimaal {MIN_DATUMS} nodig voor "
            f"een zinvolle tijdssplit."
        )

    if len(dates) < DATUMS_WAARSCHUWING:
        print(
            f"[{horizon}] WAARSCHUWING: maar "
            f"{len(dates)} datums. "
            f"De testset beslaat dan een heel korte periode "
            f"(een of twee marktregimes); "
            f"interpreteer AUC/top-20% "
            f"met grote voorzichtigheid."
        )

    split_index = max(
        0,
        int(len(dates) * TRAIN_FRACTIE) - 1,
    )

    split_date = dates.iloc[split_index]

    if embargo:
        train_einde = split_date - pd.Timedelta(
            days=embargo_kalenderdagen(horizon)
        )
    else:
        train_einde = split_date

    train_df = df[
        df["datum"] <= train_einde
    ].copy()

    test_df = df[
        df["datum"] > split_date
    ].copy()

    train_df = purged_training(train_df, horizon, test_df.datum.min(), target_mode=df.attrs.get('target_mode','abs'), min_per_date=MIN_RIJEN_PER_DATUM)

    if len(train_df) < MIN_RIJEN_TRAINING:
        raise RuntimeError(
            f"Trainingsset te klein na embargo: "
            f"{len(train_df)}."
        )

    if len(test_df) < MIN_RIJEN_TEST:
        raise RuntimeError(
            f"Testset te klein: {len(test_df)}."
        )

    if train_df["target"].nunique() < 2:
        raise RuntimeError(
            "Trainingsset bevat slechts één klasse."
        )

    return (
        train_df,
        test_df,
        split_date,
        train_einde,
    )


def split_validatie(
    train_df,
    horizon,
    embargo=True,
    *,
    MIN_RIJEN_PER_DATUM,
    MIN_RIJEN_TRAINING,
    MIN_RIJEN_VALIDATIE,
    VALIDATIE_FRACTIE,
    embargo_kalenderdagen,
    purged_training,
):
    dates = (
        train_df["datum"]
        .drop_duplicates()
        .sort_values()
        .reset_index(drop=True)
    )

    if len(dates) < 10:
        return train_df, None

    idx = int(
        len(dates) * (1 - VALIDATIE_FRACTIE)
    )

    val_start = dates.iloc[
        min(idx, len(dates) - 1)
    ]

    if embargo:
        fit_einde = val_start - pd.Timedelta(
            days=embargo_kalenderdagen(horizon)
        )
    else:
        fit_einde = val_start

    fit_df = train_df[
        train_df["datum"] <= fit_einde
    ]

    val_df = train_df[
        train_df["datum"] >= val_start
    ]

    fit_df = purged_training(fit_df, horizon, val_start, target_mode=train_df.attrs.get('target_mode','abs'), min_per_date=MIN_RIJEN_PER_DATUM)

    if (
        len(fit_df) < MIN_RIJEN_TRAINING
        or len(val_df) < MIN_RIJEN_VALIDATIE
        or fit_df["target"].nunique() < 2
        or val_df["target"].nunique() < 2
    ):
        return train_df, None

    return fit_df, val_df
