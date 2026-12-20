"""Qlib Multi-Factor ML & Cross-Sectional Neutralization Worker.

Executes inside ``.venv-qlib`` (or any environment with ``pyqlib`` installed) so
all preprocessing (``DataHandlerLP``, ``RobustZScoreNorm``, ``Fillna``,
``CSZScoreNorm``, ``DropnaLabel``), dataset slicing (``DatasetH``), and model
training (``LinearModel``, ``LGBModel``, ``DEnsembleModel``) directly reuse
native Microsoft Qlib implementations while keeping main ``.venv`` untouched.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
from pathlib import Path
import random
import tempfile
from typing import Any

import numpy as np
import pandas as pd

os.environ.setdefault('MLFLOW_DISABLE_AGENT_HINT', '1')
os.environ.setdefault('MLFLOW_ALLOW_FILE_STORE', 'true')


def _clip_mad(x: np.ndarray, k: float = 3.5) -> np.ndarray:
    med = np.nanmedian(x)
    mad = np.nanmedian(np.abs(x - med)) * 1.4826
    if not np.isfinite(mad) or mad <= 1e-12:
        return x
    return np.clip(x, med - k * mad, med + k * mad)


def cross_sectional_neutralize(
    values: np.ndarray,
    styles: np.ndarray,
    mask: np.ndarray,
    min_names: int = 12,
    ridge: float = 1e-4,
) -> np.ndarray:
    """Orthogonalize 2D/3D cross-sections [T, N(, F)] against styles [T, N, S].

    Strictly causal per date ``t``: solves OLS on finite masked assets at date
    ``t`` only, after MAD winsorization and cross-sectional z-scoring of style
    covariates (intercept + normalized styles). Masked-out cells stay NaN.
    """
    is_2d = values.ndim == 2
    arr = values[:, :, None].astype(np.float64) if is_2d else values.astype(np.float64, copy=True)
    t_len, n_sym, n_feat = arr.shape
    out = np.full_like(arr, np.nan, dtype=np.float64)
    n_style = styles.shape[2] if styles.ndim == 3 and styles.size else 0

    for t in range(t_len):
        m = mask[t]
        if int(m.sum()) < min_names:
            continue
        if n_style == 0:
            sub = arr[t, m, :]
            mu = np.nanmean(sub, axis=0, keepdims=True)
            out[t, m, :] = sub - mu
            continue

        z_raw = styles[t, m, :].astype(np.float64)
        z_cols = [np.ones((int(m.sum()), 1), dtype=np.float64)]
        for s in range(n_style):
            col = z_raw[:, s].copy()
            fin = np.isfinite(col)
            if int(fin.sum()) < max(6, min_names // 2):
                continue
            clipped = _clip_mad(col[fin])
            c_mu = float(np.mean(clipped))
            c_sd = float(np.std(clipped))
            normed = np.zeros_like(col)
            if c_sd > 1e-12:
                normed[fin] = (clipped - c_mu) / c_sd
            z_cols.append(normed[:, None])
        z_mat = np.hstack(z_cols)
        gram = z_mat.T @ z_mat + ridge * np.eye(z_mat.shape[1], dtype=np.float64)
        try:
            proj_inv = np.linalg.pinv(gram) @ z_mat.T  # [P, M]
        except np.linalg.LinAlgError:
            proj_inv = None

        for f in range(n_feat):
            y_col = arr[t, m, f]
            fin_y = np.isfinite(y_col)
            n_fin = int(fin_y.sum())
            if n_fin < min_names:
                continue
            y_sub = _clip_mad(y_col[fin_y])
            if proj_inv is not None and n_fin == z_mat.shape[0]:
                beta = proj_inv @ y_sub
                resid = y_sub - z_mat @ beta
            elif proj_inv is not None:
                z_sub = z_mat[fin_y]
                g_sub = z_sub.T @ z_sub + ridge * np.eye(z_sub.shape[1], dtype=np.float64)
                try:
                    beta = np.linalg.solve(g_sub, z_sub.T @ y_sub)
                    resid = y_sub - z_sub @ beta
                except np.linalg.LinAlgError:
                    resid = y_sub - np.mean(y_sub)
            else:
                resid = y_sub - np.mean(y_sub)
            tmp = np.full(z_mat.shape[0], np.nan, dtype=np.float64)
            tmp[fin_y] = resid
            out[t, m, f] = tmp

    return out[:, :, 0] if is_2d else out


def _rank_ic_series(pred_df: pd.DataFrame, target_df: pd.DataFrame, mask_df: pd.DataFrame, min_names: int = 10) -> pd.Series:
    """Compute daily cross-sectional Spearman RankIC across masked finite pairs."""
    ics = {}
    for d in pred_df.index:
        m = mask_df.loc[d].to_numpy(dtype=bool)
        p = pred_df.loc[d].to_numpy(dtype=np.float64)
        y = target_df.loc[d].to_numpy(dtype=np.float64)
        ok = m & np.isfinite(p) & np.isfinite(y)
        if int(ok.sum()) < min_names:
            continue
        pr = pd.Series(p[ok]).rank(method='average').to_numpy()
        yr = pd.Series(y[ok]).rank(method='average').to_numpy()
        if np.std(pr) <= 1e-12 or np.std(yr) <= 1e-12:
            continue
        ics[d] = float(np.corrcoef(pr, yr)[0, 1])
    return pd.Series(ics, dtype=np.float64)


def _newey_west_t(series: pd.Series, lag: int) -> float:
    x = series.dropna().to_numpy(dtype=np.float64)
    n = len(x)
    if n < 5:
        return 0.0
    mu = float(np.mean(x))
    centered = x - mu
    var = float(np.dot(centered, centered) / n)
    max_lag = min(max(0, int(lag)), n - 1)
    for k in range(1, max_lag + 1):
        w = 1.0 - k / (max_lag + 1.0)
        cov = float(np.dot(centered[k:], centered[:-k]) / n)
        var += 2.0 * w * cov
    if var <= 1e-18:
        return 0.0
    se = math.sqrt(var / n)
    return float(mu / se) if se > 1e-18 else 0.0


def _topk_dropout_ls_metrics(
    score_df: pd.DataFrame,
    open_df: pd.DataFrame | None,
    target_df: pd.DataFrame,
    mask_df: pd.DataFrame,
    horizon: int,
    topk: int = 10,
    n_drop: int = 3,
    fee: float = 0.0005,
    slippage: float = 0.0003,
    min_names: int = 10,
) -> dict[str, Any]:
    """Simulate Qlib-style TopkDropout Long-Short portfolio every ``horizon`` bars."""
    dates = list(score_df.index)
    if not dates:
        return {'ls_ret': None, 'ls_sharpe': None, 'turnover': None}

    cost_rate = float(fee + slippage)
    prev_w: dict[str, float] = {}
    held_long: list[str] = []
    held_short: list[str] = []
    period_rets: list[float] = []
    turnovers: list[float] = []

    step = max(1, int(horizon))
    rebal_positions = range(0, len(dates), step)
    for pos in rebal_positions:
        d = dates[pos]
        m = mask_df.loc[d].to_numpy(dtype=bool)
        sc = score_df.loc[d]
        yt = target_df.loc[d]
        valid = pd.Series(m, index=sc.index) & np.isfinite(sc)
        avail = sc[valid].sort_values(ascending=False)
        n_avail = len(avail)
        if n_avail < min_names:
            continue

        k_side = max(2, min(int(topk), n_avail // 3 if n_avail >= 9 else n_avail // 2))
        drop_k = max(1, min(int(n_drop), k_side))

        # TopkDropout Long leg (Qlib TopkDropout logic)
        cur_long = [s for s in held_long if s in avail.index]
        cur_long_sorted = sorted(cur_long, key=lambda s: float(avail[s]), reverse=True)
        non_long = [s for s in avail.index if s not in set(cur_long_sorted)]
        if not cur_long_sorted:
            next_long = list(avail.index[:k_side])
        else:
            keep = cur_long_sorted[:max(0, len(cur_long_sorted) - drop_k)]
            drop_pool = cur_long_sorted[len(keep):]
            need = max(0, k_side - len(keep))
            candidates = sorted(drop_pool + non_long[:need + drop_k], key=lambda s: float(avail[s]), reverse=True)
            next_long = (keep + candidates)[:k_side]

        # Symmetric TopkDropout Short leg (bottom ranks)
        avail_asc = avail.sort_values(ascending=True)
        long_set = set(next_long)
        cur_short = [s for s in held_short if s in avail_asc.index and s not in long_set]
        cur_short_sorted = sorted(cur_short, key=lambda s: float(avail_asc[s]))
        non_short = [s for s in avail_asc.index if s not in set(cur_short_sorted) and s not in long_set]
        if not cur_short_sorted:
            next_short = list(non_short[:k_side])
        else:
            keep_s = cur_short_sorted[:max(0, len(cur_short_sorted) - drop_k)]
            drop_s = cur_short_sorted[len(keep_s):]
            need_s = max(0, k_side - len(keep_s))
            cands_s = sorted(drop_s + non_short[:need_s + drop_k], key=lambda s: float(avail_asc[s]))
            next_short = (keep_s + cands_s)[:k_side]

        new_w: dict[str, float] = {}
        if next_long:
            wl = 0.5 / len(next_long)
            for s in next_long:
                new_w[s] = new_w.get(s, 0.0) + wl
        if next_short:
            ws = -0.5 / len(next_short)
            for s in next_short:
                new_w[s] = new_w.get(s, 0.0) + ws

        held_long, held_short = next_long, next_short
        all_syms = set(prev_w) | set(new_w)
        turnover = sum(abs(new_w.get(s, 0.0) - prev_w.get(s, 0.0)) for s in all_syms)
        turnovers.append(turnover)
        prev_w = new_w

        # Forward return from signal t+1 open to t+1+h open matches target_df[d] when available.
        gross = 0.0
        for s, w in new_w.items():
            val = float(yt[s]) if s in yt.index and np.isfinite(yt[s]) else 0.0
            gross += w * val
        net = gross - turnover * cost_rate
        period_rets.append(net)

    if len(period_rets) < 4:
        return {'ls_ret': None, 'ls_sharpe': None, 'turnover': None}
    arr = np.asarray(period_rets, dtype=np.float64)
    periods_yr = 252.0 / step
    mean_r = float(np.mean(arr))
    std_r = float(np.std(arr, ddof=1))
    ls_ret = mean_r * periods_yr
    ls_sharpe = (mean_r / std_r * math.sqrt(periods_yr)) if std_r > 1e-12 else 0.0
    return {
        'ls_ret': round(ls_ret, 4),
        'ls_sharpe': round(ls_sharpe, 4),
        'turnover': round(float(np.mean(turnovers)) / 2.0, 4) if turnovers else None,
    }


def _eval_segment(
    pred_df: pd.DataFrame,
    target_df: pd.DataFrame,
    mask_df: pd.DataFrame,
    horizon: int,
    *,
    open_df: pd.DataFrame | None = None,
    topk: int = 10,
    n_drop: int = 3,
    fee: float = 0.0005,
    slippage: float = 0.0003,
    min_names: int = 10,
    with_portfolio: bool = True,
) -> dict[str, Any] | None:
    ics = _rank_ic_series(pred_df, target_df, mask_df, min_names=min_names)
    if len(ics) < 5:
        return None
    mu = float(ics.mean())
    sd = float(ics.std(ddof=1))
    icir = (mu / sd) if sd > 1e-12 else 0.0
    nw_t = _newey_west_t(ics, lag=max(0, int(horizon) - 1))
    monthly = ics.groupby(ics.index.to_period('M')).mean()
    pos_month_pct = float((monthly > 0).mean()) if len(monthly) else None
    out: dict[str, Any] = {
        'rank_ic': round(mu, 5),
        'icir': round(icir, 4),
        'nw_t': round(nw_t, 3),
        'pos_month_pct': round(pos_month_pct, 4) if pos_month_pct is not None else None,
        'n': int(len(ics)),
    }
    if with_portfolio:
        out.update(_topk_dropout_ls_metrics(
            pred_df, open_df, target_df, mask_df, horizon,
            topk=topk, n_drop=n_drop, fee=fee, slippage=slippage, min_names=min_names,
        ))
    return out


def _cs_zscore_df(df: pd.DataFrame) -> pd.DataFrame:
    arr = df.to_numpy(dtype=np.float64, copy=True)
    for i in range(arr.shape[0]):
        row = arr[i]
        fin = np.isfinite(row)
        if int(fin.sum()) < 2:
            arr[i, :] = 0.0
            continue
        mu = float(np.mean(row[fin]))
        sd = float(np.std(row[fin]))
        if sd > 1e-12:
            arr[i, fin] = (row[fin] - mu) / sd
            arr[i, ~fin] = np.nan
        else:
            arr[i, fin] = 0.0
    return pd.DataFrame(arr, index=df.index, columns=df.columns)


def _series_to_panel(pred: pd.Series, index: pd.DatetimeIndex, columns: pd.Index) -> pd.DataFrame:
    unstacked = pred.unstack(level='instrument')
    return unstacked.reindex(index=index, columns=columns)


def _quantize_rank_relevance(df_seg: pd.DataFrame, bins: int = 10) -> tuple[np.ndarray, np.ndarray, list[int], pd.MultiIndex]:
    """Prepare contiguous date-grouped features and 0..(bins-1) decile labels for LGBMRanker."""
    feats = df_seg['feature']
    labels = df_seg['label'].iloc[:, 0].astype(np.float64)
    valid = np.isfinite(labels.to_numpy(dtype=np.float64))
    feats = feats.loc[valid]
    labels = labels.loc[valid]

    dt_vals = feats.index.get_level_values('datetime')
    inst_vals = feats.index.get_level_values('instrument')
    order = np.lexsort((inst_vals.astype(str), dt_vals.to_numpy()))
    feats = feats.iloc[order]
    labels = labels.iloc[order]

    dt_sorted = feats.index.get_level_values('datetime')
    groups: list[int] = []
    rel_parts: list[np.ndarray] = []
    keep_idx: list[int] = []
    start = 0
    dt_arr = dt_sorted.to_numpy()
    n_rows = len(dt_arr)
    while start < n_rows:
        end = start + 1
        while end < n_rows and dt_arr[end] == dt_arr[start]:
            end += 1
        cnt = end - start
        if cnt >= 5:
            y_slice = labels.iloc[start:end].to_numpy(dtype=np.float64)
            pct = pd.Series(y_slice).rank(method='average', pct=True).to_numpy(dtype=np.float64)
            rel = np.clip(np.floor(pct * bins - 1e-9), 0, bins - 1).astype(np.int32)
            groups.append(int(cnt))
            rel_parts.append(rel)
            keep_idx.extend(range(start, end))
        start = end

    if not groups:
        raise ValueError('Insufficient date groups for LGBMRanker')
    sub_feats = feats.iloc[keep_idx]
    return sub_feats.to_numpy(dtype=np.float32), np.concatenate(rel_parts), groups, sub_feats.index


def _fit_lambdarank_panels(
    ds_inner: Any,
    in_va_dates: pd.DatetimeIndex,
    dates: pd.DatetimeIndex,
    sym_idx: pd.Index,
    seed: int,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Fit bagged LightGBM LambdaRank strictly inside ds_inner and return (oof_panel, full_panel)."""
    import lightgbm as lgb
    from qlib.data.dataset.handler import DataHandlerLP

    df_tr = ds_inner.prepare('train', col_set=['feature', 'label'], data_key=DataHandlerLP.DK_L)
    df_va = ds_inner.prepare('valid', col_set=['feature', 'label'], data_key=DataHandlerLP.DK_L)
    df_te = ds_inner.prepare('test', col_set='feature', data_key=DataHandlerLP.DK_I)

    x_tr, y_tr, g_tr, _ = _quantize_rank_relevance(df_tr, bins=10)
    x_va, y_va, g_va, idx_va = _quantize_rank_relevance(df_va, bins=10)
    x_te = df_te.to_numpy(dtype=np.float32)

    oof_preds: list[pd.DataFrame] = []
    all_preds: list[pd.DataFrame] = []
    for s_i in (seed, seed + 17):
        ranker = lgb.LGBMRanker(
            objective='lambdarank',
            label_gain=list(range(10)),
            ndcg_eval_at=[5, 10],
            n_estimators=320,
            learning_rate=0.03,
            num_leaves=15,
            max_depth=4,
            colsample_bytree=0.65,
            subsample=0.80,
            subsample_freq=1,
            reg_alpha=2.0,
            reg_lambda=25.0,
            min_child_samples=35,
            random_state=int(s_i),
            n_jobs=4,
            verbose=-1,
        )
        ranker.fit(
            x_tr,
            y_tr,
            group=g_tr,
            eval_set=[(x_va, y_va)],
            eval_group=[g_va],
            eval_at=[5, 10],
            callbacks=[lgb.early_stopping(40, verbose=False)],
        )
        p_va = pd.Series(ranker.predict(x_va), index=idx_va)
        p_te = pd.Series(ranker.predict(x_te), index=df_te.index)
        oof_preds.append(_cs_zscore_df(_series_to_panel(p_va, in_va_dates, sym_idx)))
        all_preds.append(_cs_zscore_df(_series_to_panel(p_te, dates, sym_idx)))

    oof_panel = _cs_zscore_df(sum(oof_preds) / len(oof_preds))
    full_panel = _cs_zscore_df(sum(all_preds) / len(all_preds))
    return oof_panel, full_panel


def run_qlib_job(arrays: dict[str, np.ndarray], meta: dict[str, Any]) -> dict[str, Any]:
    """Execute the full Qlib Multi-Factor + Neutralization pipeline on panel arrays."""
    import qlib
    from qlib.data.dataset import DatasetH
    from qlib.data.dataset.handler import DataHandlerLP
    from qlib.data.dataset.loader import StaticDataLoader
    from qlib.data.dataset.processor import (
        CSZScoreNorm,
        DropnaLabel,
        Fillna,
        RobustZScoreNorm,
    )
    from qlib.contrib.model.double_ensemble import DEnsembleModel
    from qlib.contrib.model.gbdt import LGBModel
    from qlib.contrib.model.linear import LinearModel

    seed = int(meta.get('seed', 42))
    random.seed(seed)
    np.random.seed(seed)
    dates = pd.DatetimeIndex(pd.to_datetime([str(d) for d in arrays['dates']]))
    symbols = [str(s) for s in arrays['symbols']]
    feature_names = [str(f) for f in meta['feature_names']]
    neutralizers = list(meta.get('neutralizers') or [])
    horizon = int(meta['horizon'])
    seed = int(meta.get('seed', 42))
    topk = int(meta.get('topk', 10))
    n_drop = int(meta.get('n_drop', 3))
    fee = float(meta.get('commission', 0.0005))
    slippage = float(meta.get('slippage', 0.0003))

    X = arrays['X'].astype(np.float64)
    Z = arrays['Z'].astype(np.float64)
    y_raw = arrays['y_raw'].astype(np.float64)
    mask = arrays['mask'].astype(bool)
    train_days = np.asarray(meta['train_days'], dtype=bool)
    val_days = np.asarray(meta['val_days'], dtype=bool)
    infer_days = np.asarray(meta.get('infer_days', np.zeros(len(dates), dtype=bool)), dtype=bool)
    tradable_mask = arrays['tradable_mask'].astype(bool) if 'tradable_mask' in arrays else None

    min_names = max(8, min(15, len(symbols) // 2))

    # 1. Strictly causal cross-sectional style neutralization
    X_neut = cross_sectional_neutralize(X, Z, mask, min_names=min_names)
    y_neut = cross_sectional_neutralize(y_raw, Z, mask, min_names=min_names)

    # Zero-out train labels outside train_days inside training table so val labels are NEVER touched during learning.
    y_train_only = np.full_like(y_neut, np.nan, dtype=np.float64)
    y_train_only[train_days] = y_neut[train_days]

    # Restrict rows built for Qlib DataHandler to (train | val | infer) eligible dates + masked cells
    active_days = train_days | val_days | infer_days
    active_idx = np.flatnonzero(active_days)
    if len(active_idx) < 40:
        raise ValueError(f'Too few active dates ({len(active_idx)}) for Qlib training')

    train_pos = np.flatnonzero(train_days)
    val_pos = np.flatnonzero(val_days)
    if len(train_pos) < 30 or len(val_pos) < 10:
        raise ValueError(f'Insufficient train ({len(train_pos)}) or val ({len(val_pos)}) bars')

    # Chronological purged inner split STRICTLY inside train window (no val leakage!)
    purge = horizon + 2
    inner_cut = int(len(train_pos) * 0.72)
    inner_va_start_pos = inner_cut + purge
    if inner_va_start_pos + 15 >= len(train_pos):
        inner_cut = max(20, len(train_pos) - purge - 15)
        inner_va_start_pos = min(len(train_pos) - 10, inner_cut + purge)

    tr_start = str(dates[train_pos[0]].date())
    tr_end = str(dates[train_pos[-1]].date())
    in_tr_end = str(dates[train_pos[max(0, inner_cut - 1)]].date())
    in_va_start = str(dates[train_pos[inner_va_start_pos]].date())
    va_start = str(dates[val_pos[0]].date())
    va_end = str(dates[val_pos[-1]].date())
    all_end = str(dates[active_idx[-1]].date())

    # Assemble long MultiIndex DataFrame for DataHandlerLP (masked cells only)
    rows_d, rows_s = np.nonzero(mask & active_days[:, None])
    flat_dates = dates[rows_d]
    flat_syms = np.asarray(symbols)[rows_s]
    flat_X = X_neut[rows_d, rows_s, :]
    flat_y = y_train_only[rows_d, rows_s]

    mi = pd.MultiIndex.from_arrays([flat_dates, flat_syms], names=['datetime', 'instrument'])
    cols = pd.MultiIndex.from_tuples([('feature', f) for f in feature_names] + [('label', 'LABEL0')])
    df_all = pd.DataFrame(np.column_stack([flat_X, flat_y]), index=mi, columns=cols).sort_index()
    active_instruments = sorted({str(s) for s in df_all.index.get_level_values('instrument').unique()})

    with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
        uri = f'file://{tmp}/mlruns'
        qlib.init(
            provider_uri=tmp,
            exp_manager={
                'class': 'MLflowExpManager',
                'module_path': 'qlib.workflow.expm',
                'kwargs': {'uri': uri, 'default_exp_name': 'nofx_fm'},
            },
        )
        try:
            handler = DataHandlerLP(
                instruments=active_instruments,
                start_time=tr_start,
                end_time=all_end,
                data_loader=StaticDataLoader(df_all),
                infer_processors=[
                    RobustZScoreNorm(fit_start_time=tr_start, fit_end_time=tr_end, fields_group='feature', clip_outlier=True),
                    Fillna(fields_group='feature', fill_value=0.0),
                    CSZScoreNorm(fields_group='feature', method='zscore'),
                    Fillna(fields_group='feature', fill_value=0.0),
                ],
                learn_processors=[
                    DropnaLabel(fields_group='label'),
                    CSZScoreNorm(fields_group='label', method='zscore'),
                ],
            )
            # Inner purged dataset: early stopping / hyperparam / OOF never touches val!
            ds_inner = DatasetH(
                handler,
                segments={
                    'train': (tr_start, in_tr_end),
                    'valid': (in_va_start, tr_end),
                    'test': (tr_start, all_end),
                },
            )
            ds_full = DatasetH(
                handler,
                segments={
                    'train': (tr_start, tr_end),
                    'test': (tr_start, all_end),
                },
            )

            # Target frames aligned to calendar
            sym_idx = pd.Index(symbols)
            mask_df = pd.DataFrame(mask, index=dates, columns=sym_idx)
            y_raw_df = pd.DataFrame(y_raw, index=dates, columns=sym_idx)
            y_neut_df = pd.DataFrame(y_neut, index=dates, columns=sym_idx)
            open_df = pd.DataFrame(arrays['open'], index=dates, columns=sym_idx) if 'open' in arrays else None

            in_va_dates = dates[train_pos[inner_va_start_pos:]]
            val_dates = dates[val_days]
            trad_min = max(6, min_names) if tradable_mask is None else 5

            def _score_predictions(pred_series: pd.Series) -> dict[str, pd.DataFrame]:
                panel = _series_to_panel(pred_series, dates, sym_idx)
                return {
                    'full': panel,
                    'oof': panel.reindex(in_va_dates),
                    'val': panel.reindex(val_dates),
                }

            # --- Model 1: Qlib LinearModel (Ridge selected via strictly inner OOF) ---
            best_alpha = 500.0
            best_oof_ic = -999.0
            for alpha in (50.0, 200.0, 1000.0, 5000.0):
                lm_try = LinearModel(estimator='ridge', alpha=alpha, fit_intercept=True, include_valid=False)
                lm_try.fit(ds_inner)
                oof_p = _series_to_panel(lm_try.predict(ds_inner, segment='valid'), in_va_dates, sym_idx)
                oof_eval = _eval_segment(oof_p, y_neut_df.reindex(in_va_dates), mask_df.reindex(in_va_dates),
                                         horizon, min_names=min_names, with_portfolio=False)
                score_ic = oof_eval['rank_ic'] if oof_eval else -999.0
                if score_ic > best_oof_ic:
                    best_oof_ic = score_ic
                    best_alpha = alpha
            lm_oof_model = LinearModel(estimator='ridge', alpha=best_alpha, fit_intercept=True, include_valid=False)
            lm_oof_model.fit(ds_inner)
            lm_oof_pred = lm_oof_model.predict(ds_inner, segment='valid')
            lm_full = LinearModel(estimator='ridge', alpha=best_alpha, fit_intercept=True, include_valid=False)
            lm_full.fit(ds_full)
            lm_all_pred = lm_full.predict(ds_full, segment='test')
            # Stitch OOF strictly on in_va_dates, full-train on val & infer
            lm_full_panel = _series_to_panel(lm_all_pred, dates, sym_idx)
            lm_oof_panel = _series_to_panel(lm_oof_pred, in_va_dates, sym_idx)

            # --- Model 2: Qlib LGBModel (inner-valid early stopping -> bagging, zero val leakage) ---
            linear_only = bool(meta.get('linear_only', False))
            gains = np.zeros(len(feature_names), dtype=np.float64)
            if linear_only:
                model_panels = [('LinearModel', lm_oof_panel, lm_full_panel)]
                score_model = 'LinearModel'
                selected_panel = lm_full_panel
            else:
                lgb_oof_list = []
                lgb_all_list = []
                lgb_seeds = (seed, seed + 17)
                for s_i in lgb_seeds:
                    lgbm = LGBModel(
                        loss='mse',
                        num_boost_round=320,
                        early_stopping_rounds=40,
                        learning_rate=0.03,
                        num_leaves=15,
                        max_depth=4,
                        feature_fraction=0.65,
                        bagging_fraction=0.80,
                        bagging_freq=1,
                        lambda_l1=2.0,
                        lambda_l2=25.0,
                        min_data_in_leaf=35,
                        seed=s_i,
                        n_jobs=4,
                        verbose=-1,
                    )
                    lgbm.fit(ds_inner, verbose_eval=0)
                    lgb_oof_list.append(_series_to_panel(lgbm.predict(ds_inner, segment='valid'), in_va_dates, sym_idx))
                    lgb_all_list.append(_series_to_panel(lgbm.predict(ds_inner, segment='test'), dates, sym_idx))
                    gains += lgbm.model.feature_importance(importance_type='gain')
                gains /= len(lgb_seeds)
                lgb_oof_panel = sum(lgb_oof_list) / len(lgb_oof_list)
                lgb_full_panel = sum(lgb_all_list) / len(lgb_all_list)

                # --- Model 3: Qlib DEnsembleModel (DoubleEnsemble: hard-sample + feature selection) ---
                dem = DEnsembleModel(
                    base_model='gbm',
                    loss='mse',
                    num_models=3,
                    enable_sr=True,
                    enable_fs=True,
                    bins_sr=8,
                    bins_fs=5,
                    decay=0.5,
                    epochs=60,
                    early_stopping_rounds=25,
                    learning_rate=0.03,
                    num_leaves=12,
                    max_depth=4,
                    colsample_bytree=0.70,
                    subsample=0.80,
                    reg_alpha=2.0,
                    reg_lambda=25.0,
                    min_child_samples=35,
                    seed=seed,
                    n_jobs=4,
                    verbose=-1,
                )
                dem.fit(ds_inner)
                de_oof_panel = _series_to_panel(dem.predict(ds_inner, segment='valid'), in_va_dates, sym_idx)
                de_full_panel = _series_to_panel(dem.predict(ds_inner, segment='test'), dates, sym_idx)

                # --- Equal cross-sectional z-score ensemble ---
                ens_oof_panel = (
                    _cs_zscore_df(lm_oof_panel) + _cs_zscore_df(lgb_oof_panel) + _cs_zscore_df(de_oof_panel)
                ) / 3.0
                ens_full_panel = (
                    _cs_zscore_df(lm_full_panel) + _cs_zscore_df(lgb_full_panel) + _cs_zscore_df(de_full_panel)
                ) / 3.0

                model_panels = [
                    ('LinearModel', lm_oof_panel, lm_full_panel),
                    ('LGBModel', lgb_oof_panel, lgb_full_panel),
                    ('DEnsembleModel', de_oof_panel, de_full_panel),
                    ('ensemble', ens_oof_panel, ens_full_panel),
                ]
                if bool(meta.get('include_lambdarank', False)):
                    rank_oof_panel, rank_full_panel = _fit_lambdarank_panels(
                        ds_inner, in_va_dates, dates, sym_idx, seed,
                    )
                    blend_oof_panel = 0.5 * _cs_zscore_df(lm_oof_panel) + 0.5 * _cs_zscore_df(rank_oof_panel)
                    blend_full_panel = 0.5 * _cs_zscore_df(lm_full_panel) + 0.5 * _cs_zscore_df(rank_full_panel)
                    model_panels.extend([
                        ('LambdaRank', rank_oof_panel, rank_full_panel),
                        ('LinearLambdaRankBlend', blend_oof_panel, blend_full_panel),
                    ])
                model_panel_map = {name: pnl for name, _, pnl in model_panels}
                score_model = str(meta.get('score_model') or 'ensemble')
                if score_model not in model_panel_map:
                    score_model = 'ensemble'
                selected_panel = model_panel_map[score_model]

            models_summary = []
            for m_name, oof_p, full_p in model_panels:
                vp = full_p.reindex(val_dates)
                train_oof = _eval_segment(
                    oof_p, y_neut_df.reindex(in_va_dates), mask_df.reindex(in_va_dates),
                    horizon, min_names=min_names, with_portfolio=False,
                )
                val_raw = _eval_segment(
                    vp, y_raw_df.reindex(val_dates), mask_df.reindex(val_dates),
                    horizon, open_df=open_df, topk=topk, n_drop=n_drop, fee=fee,
                    slippage=slippage, min_names=min_names, with_portfolio=True,
                )
                val_neutral = _eval_segment(
                    vp, y_neut_df.reindex(val_dates), mask_df.reindex(val_dates),
                    horizon, open_df=open_df, topk=topk, n_drop=n_drop, fee=fee,
                    slippage=slippage, min_names=min_names, with_portfolio=True,
                )
                val_tradable = None
                if tradable_mask is not None:
                    tm_df = pd.DataFrame(tradable_mask, index=dates, columns=sym_idx).reindex(val_dates)
                    val_tradable = _eval_segment(
                        vp, y_raw_df.reindex(val_dates), tm_df,
                        horizon, open_df=open_df, topk=min(topk, 5), n_drop=max(1, n_drop // 2),
                        fee=fee, slippage=slippage, min_names=max(5, trad_min // 2), with_portfolio=True,
                    )
                models_summary.append({
                    'name': m_name,
                    'train_oof': train_oof,
                    'val_raw': val_raw,
                    'val_neutral': val_neutral,
                    'val_tradable': val_tradable,
                })

            top_idx = np.argsort(-gains)[:15]
            top_features = [
                {'name': feature_names[int(j)], 'importance': round(float(gains[int(j)]), 2)}
                for j in top_idx
                if gains[int(j)] > 0
            ]

            # Latest live picks strictly from non-holdout infer/latest eligible score row (or last infer row)
            infer_idx = np.flatnonzero(infer_days)
            latest_as_of = None
            top_long, top_short = [], []
            latest_scores_map: dict[str, dict[str, float]] = {}
            if len(infer_idx):
                as_of_d = dates[infer_idx[-1]]
                latest_as_of = as_of_d.strftime('%Y-%m-%d')
                row_m = mask_df.loc[as_of_d]
                if tradable_mask is not None:
                    tm_row = pd.Series(tradable_mask[infer_idx[-1]], index=sym_idx)
                    if int((row_m & tm_row).sum()) >= 5:
                        row_m = row_m & tm_row
                row_s = selected_panel.loc[as_of_d]
                row_s = row_s[row_m & np.isfinite(row_s)].sort_values(ascending=False)
                pcts = row_s.rank(pct=True)
                k_prev = min(topk, max(1, len(row_s) // 2))
                top_long = [
                    {'symbol': str(s), 'score': round(float(v), 4)}
                    for s, v in row_s.head(k_prev).items()
                ]
                top_short = [
                    {'symbol': str(s), 'score': round(float(v), 4)}
                    for s, v in row_s.tail(k_prev).iloc[::-1].items()
                ]
                latest_scores_map = {
                    str(s): {'z': round(float(v), 4), 'pct': round(float(pcts[s]), 4)}
                    for s, v in row_s.items()
                }

            score_arrays = {
                name: panel.to_numpy(dtype=np.float32)
                for name, _, panel in model_panels
            }

            summary = {
                'market': str(meta['market']),
                'horizon': horizon,
                'score_model': score_model,
                'linear_only': linear_only,
                'include_fundamentals': bool(meta.get('include_fundamentals', False)),
                'include_overnight_intraday': bool(meta.get('include_overnight_intraday', False)),
                'include_adr_leadlag': bool(meta.get('include_adr_leadlag', False)),
                'include_carry_plus': bool(meta.get('include_carry_plus', False)),
                'include_microstructure': bool(meta.get('include_microstructure', False)),
                'microstructure_subset': meta.get('microstructure_subset') if bool(meta.get('include_microstructure', False)) else None,
                'include_ap_events': bool(meta.get('include_ap_events', False)),
                'ap_events_subset': meta.get('ap_events_subset') if bool(meta.get('include_ap_events', False)) else None,
                'include_ap_crypto': bool(meta.get('include_ap_crypto', False)),
                'ap_crypto_subset': meta.get('ap_crypto_subset') if bool(meta.get('include_ap_crypto', False)) else None,
                'include_macro': bool(meta.get('include_macro', False)),
                'macro_subset': meta.get('macro_subset') if bool(meta.get('include_macro', False)) else None,
                'include_lambdarank': bool(meta.get('include_lambdarank', False)),
                'generated_at': dt.datetime.now(dt.timezone.utc).isoformat(),
                'qlib_version': getattr(qlib, '__version__', '0.9.7'),
                'engine': 'qlib_DataHandlerLP_LinearModel_LGBModel_DEnsembleModel',
                'universe_mode': str(meta.get('universe_mode', 'direct')),
                'train_symbols': int(meta.get('train_symbols', len(symbols))),
                'eval_symbols': int(meta.get('eval_symbols', len(symbols))),
                'tradable_subset_symbols': int(meta['tradable_subset_symbols']) if meta.get('tradable_subset_symbols') is not None else None,
                'feature_count': len(feature_names),
                'neutralizers': neutralizers,
                'linear_alpha': float(best_alpha),
                'split': {
                    'train': [tr_start, tr_end],
                    'val': [va_start, va_end],
                    'holdout_sealed': bool(meta.get('holdout_sealed', True)),
                },
                'models': models_summary,
                'top_features': top_features,
                'topk_dropout': {
                    'topk': topk,
                    'n_drop': n_drop,
                    'latest_as_of': latest_as_of,
                    'top_long': top_long,
                    'top_short': top_short,
                },
            }
            return {'summary': summary, 'latest_scores': latest_scores_map, 'score_arrays': score_arrays}
        finally:
            try:
                qlib.workflow.R.end_exp()
            except Exception:
                pass


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Execute Qlib worker on prepared panel arrays')
    parser.add_argument('--input', required=True, help='Path to compressed .npz payload')
    parser.add_argument('--meta', required=True, help='Path to JSON metadata')
    parser.add_argument('--output', required=True, help='Path to output summary JSON')
    parser.add_argument('--scores-out', help='Optional path to write full predicted score arrays .npz')
    args = parser.parse_args(argv)

    with np.load(args.input, allow_pickle=False) as npz:
        arrays = {k: npz[k] for k in npz.files}
    meta = json.loads(Path(args.meta).read_text(encoding='utf-8'))
    result = run_qlib_job(arrays, meta)
    out_payload = {
        'summary': result['summary'],
        'latest_scores': result['latest_scores'],
    }
    Path(args.output).write_text(json.dumps(out_payload, ensure_ascii=False, indent=2), encoding='utf-8')
    if args.scores_out:
        np.savez_compressed(args.scores_out, **result['score_arrays'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
