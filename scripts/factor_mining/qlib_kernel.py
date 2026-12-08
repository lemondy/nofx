"""Microsoft Qlib Multi-Factor + Neutralization Kernel for Factor Mining & S1 Validation.

Constructs Qlib Alpha158 features (+ optional PIT SEC fundamentals for US broad
universe and style/risk covariates for cross-sectional neutralization), bridges to
``.venv-qlib`` (``qlib_worker.py``) so native ``pyqlib`` models train cleanly,
and writes ``{market}/qlib_summary.json`` and ``{market}/qlib_scores.json``.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any

import numpy as np
import pandas as pd

from . import data_fetch, panel, store
from .config import MARKETS

REPO = Path(__file__).resolve().parents[2]
QLIB_WINDOWS = (5, 10, 20, 30, 60)
DEFAULT_HORIZONS = {'crypto': 3, 'us': 5, 'hk': 20}
DEFAULT_SCORE_MODELS = {'crypto': 'ensemble', 'us': 'LinearModel', 'hk': 'LinearModel'}
DEFAULT_INCLUDE_FUNDAMENTALS = {'crypto': False, 'us': False, 'hk': False}


def find_qlib_python() -> str | None:
    """Locate the Python interpreter that has ``pyqlib`` installed."""
    env_py = os.environ.get('FM_QLIB_PYTHON', '').strip()
    if env_py and Path(env_py).is_file():
        return env_py
    for root in (REPO, Path('/Users/zhangyun/workspace/nofx')):
        cand = root / '.venv-qlib' / 'bin' / 'python'
        if cand.is_file():
            return str(cand)
    return None


def _rolling_ols_stats(y_arr: np.ndarray, window: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorized rolling OLS slope, R^2, and end-point residual vs linear time index."""
    t_len, n_sym = y_arr.shape
    slope = np.full((t_len, n_sym), np.nan, dtype=np.float64)
    rsqr = np.full((t_len, n_sym), np.nan, dtype=np.float64)
    resi = np.full((t_len, n_sym), np.nan, dtype=np.float64)
    if t_len < window or window < 2:
        return slope, rsqr, resi

    x = np.arange(window, dtype=np.float64)
    x_mean = x.mean()
    xc = x - x_mean
    sxx = float(np.dot(xc, xc))

    # [T - w + 1, N, w]
    win_view = np.lib.stride_tricks.sliding_window_view(y_arr, window_shape=window, axis=0)
    # Require finite windows cleanly without slow per-cell Python loops
    fin_mask = np.isfinite(win_view).all(axis=2)  # [T-w+1, N]
    safe = np.where(np.isfinite(win_view), win_view, 0.0)
    y_mean = safe.mean(axis=2)
    yc = safe - y_mean[:, :, None]
    sxy = np.einsum('tnw,w->tn', yc, xc)
    syy = np.einsum('tnw,tnw->tn', yc, yc)

    b = sxy / sxx
    r2 = np.where(syy > 1e-18, (sxy * sxy) / (sxx * np.maximum(syy, 1e-18)), 0.0)
    y_hat_end = y_mean + b * (window - 1 - x_mean)
    res_end = safe[:, :, -1] - y_hat_end

    slope[window - 1:] = np.where(fin_mask, b, np.nan)
    rsqr[window - 1:] = np.where(fin_mask, np.clip(r2, 0.0, 1.0), np.nan)
    resi[window - 1:] = np.where(fin_mask, res_end, np.nan)
    return slope, rsqr, resi


def compute_alpha158_features(fields: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Compute Qlib Alpha158 OHLCV feature family cleanly using vectorized numpy/pandas."""
    o = fields['open'].astype(np.float64)
    h = fields['high'].astype(np.float64)
    l = fields['low'].astype(np.float64)
    c = fields['close'].astype(np.float64)
    v = fields['volume'].astype(np.float64)
    vwap = fields.get('vwap', (h + l + c) / 3.0).astype(np.float64)

    eps = 1e-12
    hl_span = (h - l) + eps
    feats: dict[str, pd.DataFrame] = {}

    # 9 KBar candlestick & VWAP microstructure features
    feats['KMID'] = (c - o) / (o + eps)
    feats['KLEN'] = (h - l) / (o + eps)
    feats['KMID2'] = (c - o) / hl_span
    max_oc = np.maximum(o, c)
    min_oc = np.minimum(o, c)
    feats['KUP'] = (h - max_oc) / (o + eps)
    feats['KUP2'] = (h - max_oc) / hl_span
    feats['KLOW'] = (min_oc - l) / (o + eps)
    feats['KLOW2'] = (min_oc - l) / hl_span
    feats['KSFT'] = (2.0 * c - h - l) / (o + eps)
    feats['KSFT2'] = (2.0 * c - h - l) / hl_span
    feats['OPEN0'] = o / (c + eps) - 1.0
    feats['HIGH0'] = h / (c + eps) - 1.0
    feats['LOW0'] = l / (c + eps) - 1.0
    feats['VWAP0'] = vwap / (c + eps) - 1.0

    prev_c = c.shift(1)
    ret1 = c / (prev_c + eps) - 1.0
    pos_ret = ret1.clip(lower=0.0)
    neg_ret = (-ret1).clip(lower=0.0)
    abs_ret = ret1.abs()

    log_v = np.log(v + 1.0)
    v_prev = v.shift(1)
    v_diff = v - v_prev
    v_pos = v_diff.clip(lower=0.0)
    v_neg = (-v_diff).clip(lower=0.0)
    v_abs = v_diff.abs()
    v_ret_w = abs_ret * v
    log_v_chg = np.log((v + 1.0) / (v_prev + 1.0))

    c_arr = c.to_numpy(dtype=np.float64)
    idx, cols = c.index, c.columns

    for w in QLIB_WINDOWS:
        feats[f'ROC{w}'] = c.shift(w) / (c + eps) - 1.0
        feats[f'MA{w}'] = c.rolling(w, min_periods=w).mean() / (c + eps) - 1.0
        feats[f'STD{w}'] = c.rolling(w, min_periods=w).std(ddof=1) / (c + eps)
        slope_arr, rsqr_arr, resi_arr = _rolling_ols_stats(c_arr, w)
        feats[f'BETA{w}'] = pd.DataFrame(slope_arr, index=idx, columns=cols) / (c + eps)
        feats[f'RSQR{w}'] = pd.DataFrame(rsqr_arr, index=idx, columns=cols)
        feats[f'RESI{w}'] = pd.DataFrame(resi_arr, index=idx, columns=cols) / (c + eps)

        roll_max = h.rolling(w, min_periods=w).max()
        roll_min = l.rolling(w, min_periods=w).min()
        feats[f'MAX{w}'] = roll_max / (c + eps) - 1.0
        feats[f'MIN{w}'] = roll_min / (c + eps) - 1.0
        feats[f'QTLU{w}'] = c.rolling(w, min_periods=w).quantile(0.8) / (c + eps) - 1.0
        feats[f'QTLD{w}'] = c.rolling(w, min_periods=w).quantile(0.2) / (c + eps) - 1.0
        feats[f'RANK{w}'] = c.rolling(w, min_periods=w).rank(pct=True)
        feats[f'RSV{w}'] = (c - roll_min) / (roll_max - roll_min + eps)

        # Argmax / Argmin normalized age (vectorized over sliding window)
        if len(idx) >= w:
            h_win = np.lib.stride_tricks.sliding_window_view(h.to_numpy(dtype=np.float64), w, axis=0)
            l_win = np.lib.stride_tricks.sliding_window_view(l.to_numpy(dtype=np.float64), w, axis=0)
            h_ok = np.isfinite(h_win).all(axis=2)
            l_ok = np.isfinite(l_win).all(axis=2)
            imax_arr = np.full((len(idx), len(cols)), np.nan)
            imin_arr = np.full((len(idx), len(cols)), np.nan)
            imax_arr[w - 1:] = np.where(h_ok, np.argmax(np.nan_to_num(h_win, nan=-1e30), axis=2) / float(w), np.nan)
            imin_arr[w - 1:] = np.where(l_ok, np.argmin(np.nan_to_num(l_win, nan=1e30), axis=2) / float(w), np.nan)
        else:
            imax_arr = np.full((len(idx), len(cols)), np.nan)
            imin_arr = np.full((len(idx), len(cols)), np.nan)
        feats[f'IMAX{w}'] = pd.DataFrame(imax_arr, index=idx, columns=cols)
        feats[f'IMIN{w}'] = pd.DataFrame(imin_arr, index=idx, columns=cols)
        feats[f'IMXD{w}'] = feats[f'IMAX{w}'] - feats[f'IMIN{w}']

        feats[f'CORR{w}'] = c.rolling(w, min_periods=w).corr(log_v)
        feats[f'CORD{w}'] = ret1.rolling(w, min_periods=w).corr(log_v_chg)
        cntp = (c > prev_c).astype(float).where(c.notna() & prev_c.notna()).rolling(w, min_periods=w).mean()
        cntn = (c < prev_c).astype(float).where(c.notna() & prev_c.notna()).rolling(w, min_periods=w).mean()
        feats[f'CNTP{w}'] = cntp
        feats[f'CNTN{w}'] = cntn
        feats[f'CNTD{w}'] = cntp - cntn

        sum_abs = abs_ret.rolling(w, min_periods=w).sum() + eps
        sump = pos_ret.rolling(w, min_periods=w).sum() / sum_abs
        sumn = neg_ret.rolling(w, min_periods=w).sum() / sum_abs
        feats[f'SUMP{w}'] = sump
        feats[f'SUMN{w}'] = sumn
        feats[f'SUMD{w}'] = sump - sumn

        v_mean = v.rolling(w, min_periods=w).mean()
        feats[f'VMA{w}'] = v_mean / (v + eps) - 1.0
        feats[f'VSTD{w}'] = v.rolling(w, min_periods=w).std(ddof=1) / (v + eps)
        feats[f'WVMA{w}'] = v_ret_w.rolling(w, min_periods=w).std(ddof=1) / (v_ret_w.rolling(w, min_periods=w).mean() + eps)
        vsum_tot = v_abs.rolling(w, min_periods=w).sum() + eps
        vsump = v_pos.rolling(w, min_periods=w).sum() / vsum_tot
        vsumn = v_neg.rolling(w, min_periods=w).sum() / vsum_tot
        feats[f'VSUMP{w}'] = vsump
        feats[f'VSUMN{w}'] = vsumn
        feats[f'VSUMD{w}'] = vsump - vsumn

    # Add optional crypto funding/premium features when available
    if 'funding' in fields:
        fnd = fields['funding'].astype(np.float64)
        feats['FUND1'] = fnd
        feats['FUND7'] = fnd.rolling(7, min_periods=3).mean()
        feats['FUND30'] = fnd.rolling(30, min_periods=10).mean()
        feats['FUND_CHG'] = feats['FUND7'] - feats['FUND30']
    if 'premium' in fields:
        prm = fields['premium'].astype(np.float64)
        feats['PREM1'] = prm
        feats['PREM7'] = prm.rolling(7, min_periods=3).mean()

    return feats


def compute_style_exposures(
    panels: panel.Panels,
    market: str,
    market_cap: pd.DataFrame | None = None,
) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """Compute causal risk style exposures: Beta60, SizeProxy, Vol30, Liq30."""
    c = panels.fields['close'].astype(np.float64)
    v = panels.fields['volume'].astype(np.float64)
    ret = c / c.shift(1) - 1.0

    if market in ('us', 'hk') and panels.benchmark_close is not None:
        bm = panels.benchmark_close.reindex(c.index).astype(np.float64)
        bm_ret = bm / bm.shift(1) - 1.0
    else:
        bm_ret = ret.where(panels.mask).mean(axis=1)

    cov60 = ret.rolling(60, min_periods=30).cov(bm_ret)
    var60 = bm_ret.rolling(60, min_periods=30).var(ddof=1)
    beta60 = cov60.div(var60.where(var60 > 1e-12), axis=0)

    dvol30 = (c * v).rolling(30, min_periods=15).mean()
    liq30 = np.log(dvol30.clip(lower=1.0))

    if market_cap is not None and not market_cap.empty:
        mc_aligned = market_cap.reindex(index=c.index, columns=c.columns)
        size_proxy = np.log(mc_aligned.where(mc_aligned > 0)).fillna(liq30)
    else:
        size_proxy = liq30

    vol30 = ret.rolling(30, min_periods=15).std(ddof=1)

    styles = {
        'beta_60': beta60,
        'size_proxy': size_proxy,
        'vol_30': vol30,
        'liq_30': liq30,
    }
    return styles, list(styles.keys())


def _load_pit_fundamentals(
    root: Path,
    index: pd.DatetimeIndex,
    columns: pd.Index,
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame | None]:
    """Load strictly aligned PIT SEC fundamentals (us_broad only) when available."""
    pv1 = root / 'fundamentals' / 'panel_v1'
    if not pv1.is_dir():
        return {}, None

    def _rd(name: str) -> pd.DataFrame | None:
        p = pv1 / f'{name}.pkl.gz'
        if not p.is_file():
            return None
        try:
            df = pd.read_pickle(p)
            df.index = pd.to_datetime(df.index).tz_localize(None)
            return df.reindex(index=index, columns=columns).astype(np.float64)
        except Exception:
            return None

    mcap = _rd('market_cap')
    eq = _rd('equity')
    assets = _rd('assets')
    eq_prev = _rd('equity_prev_year')
    ni = _rd('ttm_net_income')
    rev = _rd('ttm_revenue')
    cfo = _rd('ttm_cfo')
    gp = _rd('ttm_gross_profit')
    assets_prev = _rd('assets_prev_year')

    feats: dict[str, pd.DataFrame] = {}
    if gp is not None and assets is not None:
        feats['FUND_GPA'] = gp / assets.where(assets > 0)
    if ni is not None and eq is not None:
        feats['FUND_ROE'] = ni / eq.where(eq > 0)
    if eq is not None and mcap is not None:
        feats['FUND_BM'] = eq / mcap.where(mcap > 0)
    if ni is not None and mcap is not None:
        feats['FUND_EP'] = ni / mcap.where(mcap > 0)
    if rev is not None and mcap is not None:
        feats['FUND_SP'] = rev / mcap.where(mcap > 0)
    if ni is not None and cfo is not None and assets is not None:
        feats['FUND_ACC'] = (ni - cfo) / assets.where(assets > 0)
    if assets is not None and assets_prev is not None:
        feats['FUND_AG'] = assets / assets_prev.where(assets_prev > 0) - 1.0
    if eq is not None and eq_prev is not None:
        feats['FUND_EG'] = eq / eq_prev.where(eq_prev > 0) - 1.0
    return feats, mcap


def _build_us_broad_transfer_panels(root: Path) -> tuple[panel.Panels, np.ndarray, int, int, int]:
    """Load S&P 500 us_broad training universe merged with cleaned Binance US tradable targets."""
    broad_dir = root / 'us_broad' / 'daily'
    us_panels = panel.load_panels('us', root)
    tradable_syms = sorted(us_panels.mask.columns[us_panels.mask.iloc[-1] | us_panels.mask.any(axis=0)])

    if not broad_dir.is_dir():
        tradable_arr = us_panels.mask.to_numpy(dtype=bool)
        return us_panels, tradable_arr, len(us_panels.mask.columns), len(us_panels.mask.columns), len(tradable_syms)

    # Read S&P 500 broad symbols aligned to US SPY calendar
    calendar = us_panels.mask.index
    broad_frames = {}
    inverse_alias = {v: k for k, v in data_fetch.US_YAHOO_ALIAS.items()}
    for p in sorted(broad_dir.glob('*.json')):
        df = panel._read_symbol(p)
        if not df.empty:
            sym_key = inverse_alias.get(p.stem, p.stem)
            broad_frames[sym_key] = df

    # Overlay us_panels observations (which extend into late Nov / Dec 2026) and exclude US_EXCLUDED
    merged_fields: dict[str, dict[str, pd.Series]] = {f: {} for f in panel.FIELD_NAMES}
    all_syms = sorted(set(broad_frames) | set(us_panels.mask.columns))
    for s in all_syms:
        if s in data_fetch.US_EXCLUDED:
            continue
        bf = broad_frames.get(s)
        for name in panel.FIELD_NAMES:
            if s in us_panels.fields[name].columns:
                sr = us_panels.fields[name][s].copy()
                if bf is not None:
                    b_re = bf[name].reindex(calendar)
                    sr = sr.combine_first(b_re)
            elif bf is not None:
                sr = bf[name].reindex(calendar)
            else:
                continue
            merged_fields[name][s] = sr

    cols = sorted(merged_fields['close'])
    fields = {
        name: pd.DataFrame({s: merged_fields[name][s] for s in cols}, index=calendar, dtype=float)
        for name in panel.FIELD_NAMES
    }
    zero_vol = fields['volume'].le(0)
    if zero_vol.to_numpy().any():
        for name in panel.FIELD_NAMES:
            fields[name] = fields[name].mask(zero_vol)

    observed = fields['close'].notna()
    cfg = MARKETS['us']
    mask = observed & observed.cumsum().ge(cfg['min_history'])
    tradable_set = set(tradable_syms)
    tradable_mask = mask.copy()
    for col in cols:
        if col not in tradable_set:
            tradable_mask[col] = False

    combined = panel.Panels(
        fields,
        mask.astype(bool),
        us_panels.benchmark_close,
        us_panels.benchmark_open,
        dict(us_panels.meta, symbols=len(cols), universe_mode='broad_to_tradable'),
        us_panels.windows,
    )
    return combined, tradable_mask.to_numpy(dtype=bool), len(broad_frames), len(cols), len(tradable_set & set(cols))


def _hk_tradable_mask(panels: panel.Panels) -> tuple[np.ndarray, int]:
    try:
        cfg = data_fetch._load_hk_universe_config()
        targets = set((cfg.get('binance_map') or {}).values())
    except OSError:
        targets = set()
    tm = panels.mask.copy()
    matched = 0
    for col in tm.columns:
        if col in targets:
            matched += 1
        else:
            tm[col] = False
    return tm.to_numpy(dtype=bool), matched


def run_qlib_market(
    market: str,
    *,
    root: str | Path = data_fetch.ROOT,
    horizon: int | None = None,
    include_fundamentals: bool | None = None,
    score_model: str | None = None,
    seed: int = 42,
    save_outputs: bool = True,
    scores_out_npz: str | Path | None = None,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    """Build features, run native pyqlib worker, and optionally persist summary & scores."""
    root = Path(root)
    h = int(horizon or DEFAULT_HORIZONS[market])
    use_fundamentals = (
        DEFAULT_INCLUDE_FUNDAMENTALS.get(market, False)
        if include_fundamentals is None
        else bool(include_fundamentals)
    )
    selected_score_model = str(score_model or DEFAULT_SCORE_MODELS.get(market, 'ensemble'))
    now_ts = pd.Timestamp(now if now is not None else dt.datetime.now(dt.timezone.utc))
    now_ts = now_ts.tz_localize('UTC') if now_ts.tzinfo is None else now_ts.tz_convert('UTC')

    if market == 'us':
        panels, tradable_mask, n_train_u, n_eval_u, n_trad = _build_us_broad_transfer_panels(root)
        universe_mode = 'broad_to_tradable' if n_train_u > n_trad else 'cleaned_equity'
    elif market == 'hk':
        panels = panel.load_panels('hk', root)
        tradable_mask, n_trad = _hk_tradable_mask(panels)
        n_train_u = len(panels.mask.columns)
        n_eval_u = n_train_u
        universe_mode = 'expanded_clean_hk'
    else:
        panels = panel.load_panels(market, root)
        tradable_mask = panels.mask.to_numpy(dtype=bool)
        n_train_u = len(panels.mask.columns)
        n_eval_u = n_train_u
        n_trad = n_train_u
        universe_mode = 'direct'

    splits = panel.make_splits(panels.mask.index, h, panels.windows)
    train_days = splits['train'].to_numpy(dtype=bool)
    val_days = splits['val'].to_numpy(dtype=bool)
    # Inference row uses the latest closed trading session strictly before today (never tunes on holdout)
    if market == 'hk':
        cutoff = data_fetch.hk_cutoff_date(int(now_ts.timestamp() * 1000))
        closed_mask = panels.mask.index < pd.Timestamp(cutoff)
    else:
        closed_mask = pd.to_datetime(panels.mask.index, utc=True) < now_ts.normalize()
    closed_idx = np.flatnonzero(closed_mask & panels.mask.any(axis=1).to_numpy())
    infer_days = np.zeros(len(panels.mask.index), dtype=bool)
    if len(closed_idx):
        infer_days[closed_idx[-1]] = True

    feats = compute_alpha158_features(panels.fields)
    market_cap = None
    if market == 'us' and use_fundamentals:
        fund_feats, market_cap = _load_pit_fundamentals(root, panels.mask.index, panels.mask.columns)
        feats.update(fund_feats)
    styles, style_names = compute_style_exposures(panels, market, market_cap=market_cap)

    excess_target, _ = panel.forward_target(panels, h)
    # forward_target zeroes holdout as NaN cleanly (sealed holdout)

    feat_names = sorted(feats.keys())
    dates_str = np.asarray([d.strftime('%Y-%m-%d') for d in panels.mask.index])
    syms_str = np.asarray([str(c) for c in panels.mask.columns])

    x_cube = np.stack([feats[name].to_numpy(dtype=np.float32) for name in feat_names], axis=2)
    z_cube = np.stack([styles[name].to_numpy(dtype=np.float32) for name in style_names], axis=2)

    arrays = {
        'dates': dates_str,
        'symbols': syms_str,
        'X': x_cube,
        'Z': z_cube,
        'y_raw': excess_target.to_numpy(dtype=np.float32),
        'mask': panels.mask.to_numpy(dtype=bool),
        'tradable_mask': tradable_mask,
        'open': panels.fields['open'].to_numpy(dtype=np.float32),
    }
    fee = 0.0005 if market == 'crypto' else 0.0005
    slip = 0.0003 if market == 'crypto' else 0.0003
    meta = {
        'market': market,
        'horizon': h,
        'score_model': selected_score_model,
        'include_fundamentals': use_fundamentals,
        'seed': seed,
        'feature_names': feat_names,
        'neutralizers': style_names,
        'train_days': train_days.tolist(),
        'val_days': val_days.tolist(),
        'infer_days': infer_days.tolist(),
        'holdout_sealed': bool(panel.HOLDOUT_SEALED),
        'universe_mode': universe_mode,
        'train_symbols': int(n_train_u),
        'eval_symbols': int(n_eval_u),
        'tradable_subset_symbols': int(n_trad) if market in ('us', 'hk') else None,
        'topk': 10 if market != 'hk' or n_eval_u >= 50 else 5,
        'n_drop': 3 if market != 'hk' or n_eval_u >= 50 else 1,
        'commission': fee,
        'slippage': slip,
    }

    qlib_py = find_qlib_python()
    with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
        tmp_p = Path(tmp)
        npz_path = tmp_p / 'qlib_in.npz'
        meta_path = tmp_p / 'qlib_meta.json'
        out_path = tmp_p / 'qlib_out.json'
        np.savez_compressed(npz_path, **arrays)
        meta_path.write_text(json.dumps(meta), encoding='utf-8')

        if qlib_py and Path(sys.executable).resolve() != Path(qlib_py).resolve():
            cmd = [qlib_py, '-m', 'scripts.factor_mining.qlib_worker',
                   '--input', str(npz_path), '--meta', str(meta_path), '--output', str(out_path)]
            if scores_out_npz:
                cmd.extend(['--scores-out', str(scores_out_npz)])
            env = dict(os.environ)
            env['PYTHONPATH'] = f"{REPO}:{env.get('PYTHONPATH', '')}".rstrip(':')
            env['PYTHONHASHSEED'] = str(seed)
            proc = subprocess.run(cmd, cwd=str(REPO), env=env, capture_output=True, text=True, timeout=600)
            if proc.returncode != 0:
                raise RuntimeError(f'qlib_worker exited {proc.returncode}: {proc.stderr[-6000:]}')
            payload = json.loads(out_path.read_text(encoding='utf-8'))
        else:
            from . import qlib_worker
            res = qlib_worker.run_qlib_job(arrays, meta)
            payload = {'summary': res['summary'], 'latest_scores': res['latest_scores']}
            if scores_out_npz:
                np.savez_compressed(scores_out_npz, **res['score_arrays'])

    if save_outputs:
        store.write_json(root / market / 'qlib_summary.json', payload['summary'])
        store.write_json(root / market / 'qlib_scores.json', {
            'market': market,
            'horizon': h,
            'score_model': selected_score_model,
            'include_fundamentals': use_fundamentals,
            'generated_at': payload['summary']['generated_at'],
            'as_of': payload['summary']['topk_dropout']['latest_as_of'],
            'scores': payload['latest_scores'],
            'top_long': payload['summary']['topk_dropout']['top_long'],
            'top_short': payload['summary']['topk_dropout']['top_short'],
        })
    return payload


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Run Qlib multi-factor modeling & neutralization kernel')
    parser.add_argument('--market', required=True, choices=tuple(MARKETS))
    parser.add_argument('--root', default=str(data_fetch.ROOT))
    parser.add_argument('--horizon', type=int)
    parser.add_argument('--score-model', choices=('LinearModel', 'LGBModel', 'DEnsembleModel', 'ensemble'))
    parser.add_argument('--include-fundamentals', dest='include_fundamentals', action='store_true', default=None)
    parser.add_argument('--ohlcv-only', dest='include_fundamentals', action='store_false')
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args(argv)
    out = run_qlib_market(
        args.market,
        root=args.root,
        horizon=args.horizon,
        include_fundamentals=args.include_fundamentals,
        score_model=args.score_model,
        seed=args.seed,
    )
    selected_name = out['summary'].get('score_model') or 'ensemble'
    ens = next((m for m in out['summary']['models'] if m['name'] == selected_name), {})
    print(json.dumps({
        'market': args.market,
        'horizon': out['summary']['horizon'],
        'score_model': selected_name,
        'include_fundamentals': out['summary'].get('include_fundamentals'),
        'val_raw': ens.get('val_raw'),
        'val_neutral': ens.get('val_neutral'),
        'val_tradable': ens.get('val_tradable'),
    }, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
