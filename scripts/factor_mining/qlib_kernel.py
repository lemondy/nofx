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
import logging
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

logger = logging.getLogger(__name__)

REPO = Path(__file__).resolve().parents[2]
QLIB_WINDOWS = (5, 10, 20, 30, 60)
DEFAULT_HORIZONS = {'crypto': 3, 'us': 5, 'hk': 20}
# Conservative defaults: keep unconfirmed single-window research upgrades opt-in.
DEFAULT_SCORE_MODELS = {'crypto': 'ensemble', 'us': 'LinearModel', 'hk': 'LinearModel'}
DEFAULT_INCLUDE_FUNDAMENTALS = {'crypto': False, 'us': False, 'hk': False}
DEFAULT_OVERNIGHT_INTRADAY = {'crypto': False, 'us': False, 'hk': False}
DEFAULT_COSTS_BY_MARKET: dict[str, tuple[float, float]] = {
    'crypto': (0.0005, 0.0003),
    'us': (0.0005, 0.0003),
    'hk': (0.0005, 0.0003),
}
DEFAULT_ADR_LEADLAG = {'crypto': False, 'us': False, 'hk': False}
DEFAULT_CARRY_PLUS = {'crypto': False, 'us': False, 'hk': False}
DEFAULT_CRYPTO_MICROSTRUCTURE = {'crypto': False, 'us': False, 'hk': False}
DEFAULT_CRYPTO_MICROSTRUCTURE_SUBSET = 'micro12'
DEFAULT_AP_EVENTS = {'crypto': False, 'us': False, 'hk': False}
DEFAULT_AP_EVENTS_SUBSET = 'us_events7'
AP_US_EVENTS_SUBSETS: dict[str, tuple[str, ...]] = {
    'us_sue4': ('AP_EPS_SURP', 'AP_EPS_SURP_DECAY', 'AP_EPS_SURP_CHG', 'AP_EARN_FRESH'),
    'us_events7': (
        'AP_EPS_SURP', 'AP_EPS_SURP_DECAY', 'AP_EPS_SURP_CHG', 'AP_EARN_FRESH',
        'AP_INSIDER_NET90', 'AP_INSIDER_BUY_LOG90', 'AP_DIV_YIELD',
    ),
}
DEFAULT_AP_CRYPTO = {'crypto': False, 'us': False, 'hk': False}
DEFAULT_AP_CRYPTO_SUBSET = 'crypto_oi_spot11'
AP_CRYPTO_SUBSETS: dict[str, tuple[str, ...]] = {
    'crypto_oi7': (
        'AP_OI_CHG1', 'AP_OI_CHG5', 'AP_OI_CHG20', 'AP_OI_PRICE_INTER5',
        'AP_TOP_POS_Z20', 'AP_SMART_DIV', 'AP_SMART_DIV_CHG5',
    ),
    'crypto_oi_spot11': (
        'AP_OI_CHG1', 'AP_OI_CHG5', 'AP_OI_CHG20', 'AP_OI_PRICE_INTER5',
        'AP_TOP_POS_Z20', 'AP_SMART_DIV', 'AP_SMART_DIV_CHG5',
        'AP_SPOT_PERP_BASIS', 'AP_SPOT_PERP_BASIS_Z20', 'AP_SPOT_VOL_SHARE5', 'AP_SPOT_TBR5',
    ),
}
CRYPTO_MICROSTRUCTURE_SUBSETS: dict[str, tuple[str, ...]] = {
    'ofi7': ('TBR1', 'TBR5', 'TBR20', 'TBR_REV5', 'TBR_Z20', 'OF_RET_CORR20', 'NET_BUY_VOL_RATIO5'),
    'activity5': ('CNT_CHG5', 'CNT_CHG20', 'ATS_CHG5', 'ATS_CHG20', 'ATS_TBR_INTER5'),
    'micro12': (
        'TBR1', 'TBR5', 'TBR20', 'TBR_REV5', 'TBR_Z20', 'OF_RET_CORR20', 'NET_BUY_VOL_RATIO5',
        'CNT_CHG5', 'CNT_CHG20', 'ATS_CHG5', 'ATS_CHG20', 'ATS_TBR_INTER5',
    ),
}
DEFAULT_US_MACRO = {'crypto': False, 'us': False, 'hk': False}
DEFAULT_US_MACRO_SUBSET = 'risk4'
US_MACRO_SUBSETS: dict[str, tuple[str, ...]] = {
    'rates4': ('RATE10_BETA60', 'RATE2_BETA60', 'RATE10_SHOCK5', 'RATE10_SHOCK20'),
    'risk4': ('VIX_BETA60', 'VIX_SHOCK5', 'CREDIT_BETA60', 'DXY_BETA60'),
    'core6': ('RATE10_BETA60', 'RATE10_SHOCK5', 'VIX_BETA60', 'CREDIT_BETA60', 'DXY_BETA60', 'OIL_BETA60'),
}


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


def compute_overnight_intraday_features(fields: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Causal Overnight (Open[t]/Close[t-1]) vs Intraday (Close[t]/Open[t]) decomposition."""
    o = fields['open'].astype(np.float64)
    c = fields['close'].astype(np.float64)
    prev_c = c.shift(1)
    eps = 1e-12
    on1 = np.log(o.where(o > 0) / prev_c.where(prev_c > 0))
    id1 = np.log(c.where(c > 0) / o.where(o > 0))
    feats: dict[str, pd.DataFrame] = {'ON1': on1, 'ID1': id1}
    for w in (5, 10, 20, 60):
        min_p = max(3, w // 2)
        min_v = max(4, w // 2)
        on_s = on1.rolling(w, min_periods=min_p).sum()
        id_s = id1.rolling(w, min_periods=min_p).sum()
        on_v = on1.rolling(w, min_periods=min_v).std(ddof=1)
        id_v = id1.rolling(w, min_periods=min_v).std(ddof=1)
        feats[f'ON_SUM{w}'] = on_s
        feats[f'ID_SUM{w}'] = id_s
        feats[f'ONI_SPREAD{w}'] = on_s - id_s
        feats[f'ON_VOL_SHARE{w}'] = on_v / (on_v + id_v + eps)
    return feats


def compute_hk_adr_leadlag_features(
    fields: dict[str, pd.DataFrame],
    root: str | Path,
    benchmark_close: pd.Series | None = None,
) -> dict[str, pd.DataFrame]:
    """Strictly causal US-ADR / US-Tech overnight lead-lag features aligned via us_date < hk_date."""
    c = fields['close'].astype(np.float64)
    calendar = c.index
    us_dir = Path(root) / 'us' / 'daily'

    def _us_basket_ret(syms: tuple[str, ...]) -> pd.Series:
        rets = []
        for s in syms:
            df = panel._read_symbol(us_dir / f'{s}.json')
            if df.empty or 'close' not in df:
                continue
            sc = df['close'].astype(np.float64)
            rets.append(np.log(sc.where(sc > 0) / sc.shift(1).where(sc.shift(1) > 0)))
        if not rets:
            return pd.Series(dtype=np.float64)
        return pd.concat(rets, axis=1).mean(axis=1).dropna().sort_index()

    adr_r = _us_basket_ret(('BABA', 'PDD'))
    tech_r = _us_basket_ret(('NVDA', 'TSM'))
    if adr_r.empty or tech_r.empty:
        logger.warning('HK ADR lead-lag features enabled but US cache missing or empty under %s', us_dir)
        return {}

    def _align_strict_prev(sr: pd.Series) -> tuple[pd.Series, pd.Series]:
        sr5 = sr.rolling(5, min_periods=3).sum()
        us_idx = sr.index.to_numpy()
        hk_idx = calendar.to_numpy()
        pos = np.searchsorted(us_idx, hk_idx, side='left') - 1
        vals1 = np.where(pos >= 0, sr.to_numpy()[np.maximum(pos, 0)], np.nan)
        vals5 = np.where(pos >= 0, sr5.to_numpy()[np.maximum(pos, 0)], np.nan)
        return pd.Series(vals1, index=calendar, dtype=np.float64), pd.Series(vals5, index=calendar, dtype=np.float64)

    adr_lag1, adr_lag5 = _align_strict_prev(adr_r)
    tech_lag1, tech_lag5 = _align_strict_prev(tech_r)

    ret_hk = np.log(c.where(c > 0) / c.shift(1).where(c.shift(1) > 0))
    cov_adr = ret_hk.rolling(60, min_periods=30).cov(adr_lag1)
    var_adr = adr_lag1.rolling(60, min_periods=30).var(ddof=1)
    beta_adr = cov_adr.div(var_adr.where(var_adr > 1e-10), axis=0).clip(-2.0, 2.0).fillna(0.0)
    corr_adr = ret_hk.rolling(60, min_periods=30).corr(adr_lag1).fillna(0.0)

    cov_tech = ret_hk.rolling(60, min_periods=30).cov(tech_lag1)
    var_tech = tech_lag1.rolling(60, min_periods=30).var(ddof=1)
    beta_tech = cov_tech.div(var_tech.where(var_tech > 1e-10), axis=0).clip(-2.0, 2.0).fillna(0.0)

    if benchmark_close is not None and not benchmark_close.dropna().empty:
        bm = benchmark_close.reindex(calendar).astype(np.float64)
        bm_r = np.log(bm.where(bm > 0) / bm.shift(1).where(bm.shift(1) > 0))
    else:
        bm_r = ret_hk.mean(axis=1)
    hk_bm5 = bm_r.rolling(5, min_periods=3).sum()

    return {
        'ADR_BETA60': beta_adr,
        'TECH_BETA60': beta_tech,
        'ADR_CORR60': corr_adr,
        'ADR_LEAD1': beta_adr.mul(adr_lag1, axis=0),
        'ADR_LEAD5': beta_adr.mul(adr_lag5, axis=0),
        'TECH_LEAD1': beta_tech.mul(tech_lag1, axis=0),
        'TECH_LEAD5': beta_tech.mul(tech_lag5, axis=0),
        'ADR_REL_HK5': beta_adr.mul(adr_lag5 - hk_bm5, axis=0),
    }


def compute_crypto_carry_plus_features(
    fields: dict[str, pd.DataFrame],
    base_feats: dict[str, pd.DataFrame],
) -> dict[str, pd.DataFrame]:
    """Causal multi-horizon carry, basis z-score/reversion, and funding-momentum features."""
    out: dict[str, pd.DataFrame] = {}
    if 'funding' in fields:
        fnd = fields['funding'].astype(np.float64)
        fnd_mu30 = fnd.rolling(30, min_periods=10).mean()
        fnd_sd30 = fnd.rolling(30, min_periods=10).std(ddof=1)
        out['FUND_SUM3'] = fnd.rolling(3, min_periods=2).sum()
        out['FUND_SUM14'] = fnd.rolling(14, min_periods=7).sum()
        out['FUND_SUM30'] = fnd.rolling(30, min_periods=10).sum()
        out['FUND_Z30'] = (fnd - fnd_mu30) / (fnd_sd30 + 1e-6)
        if 'FUND7' in base_feats and 'ROC10' in base_feats:
            out['CARRY_MOM10'] = base_feats['FUND7'] * base_feats['ROC10']
        if 'FUND7' in base_feats and 'VMA10' in base_feats:
            out['FUND_CROWD10'] = base_feats['FUND7'] * base_feats['VMA10']
    if 'premium' in fields:
        prm = fields['premium'].astype(np.float64)
        prm_mu30 = prm.rolling(30, min_periods=10).mean()
        prm_sd30 = prm.rolling(30, min_periods=10).std(ddof=1)
        out['PREM_MA3'] = prm.rolling(3, min_periods=2).mean()
        if 'PREM7' in base_feats:
            out['PREM_REV3'] = prm - base_feats['PREM7']
            if 'STD20' in base_feats:
                out['BASIS_VOL20'] = base_feats['PREM7'] / (base_feats['STD20'] + 1e-6)
        out['PREM_Z30'] = (prm - prm_mu30) / (prm_sd30 + 1e-6)
    if not out:
        logger.warning('Crypto carry-plus features enabled but funding/premium fields are absent')
    return out


def compute_crypto_microstructure_features(
    fields: dict[str, pd.DataFrame],
    root: str | Path,
    subset: str = DEFAULT_CRYPTO_MICROSTRUCTURE_SUBSET,
) -> dict[str, pd.DataFrame]:
    """Strictly causal crypto order-flow & trade-intensity microstructure features."""
    from . import microstructure_data

    c = fields['close'].astype(np.float64)
    v = fields['volume'].astype(np.float64)
    vwap = fields.get('vwap', (fields['high'] + fields['low'] + c) / 3.0).astype(np.float64)
    qv = (v * vwap).where((v > 0) & (vwap > 0))
    eps = 1e-12

    micro = microstructure_data.load_crypto_microstructure_fields(c.index, c.columns, root=root)
    if not micro:
        logger.warning(
            'Crypto microstructure features enabled but cache missing or empty under %s',
            Path(root) / 'crypto' / 'alt_daily',
        )
        return {}

    out: dict[str, pd.DataFrame] = {}
    ret1 = c / (c.shift(1) + eps) - 1.0

    tbr5 = None
    if 'taker_buy_volume' in micro:
        tbv = micro['taker_buy_volume']
        tbr = (tbv / (v.where(v > 0) + eps)).clip(0.0, 1.0)
        ofi = 2.0 * tbr - 1.0
        tbr5 = ofi.rolling(5, min_periods=3).mean()
        tbr20 = ofi.rolling(20, min_periods=10).mean()
        tbr_sd20 = ofi.rolling(20, min_periods=10).std(ddof=1)
        out['TBR1'] = ofi
        out['TBR5'] = tbr5
        out['TBR20'] = tbr20
        out['TBR_REV5'] = ofi - tbr5
        out['TBR_Z20'] = (ofi - tbr20) / (tbr_sd20 + 1e-6)
        out['OF_RET_CORR20'] = ofi.rolling(20, min_periods=10).corr(ret1)

    if 'taker_buy_quote_volume' in micro:
        tbqv = micro['taker_buy_quote_volume']
        net_buy_q = (2.0 * tbqv - qv).where(qv > 0)
        num = net_buy_q.rolling(5, min_periods=3).sum()
        den = qv.rolling(5, min_periods=3).sum() + eps
        out['NET_BUY_VOL_RATIO5'] = (num / den).clip(-1.0, 1.0)

    if 'trade_count' in micro:
        cnt = micro['trade_count'].where(micro['trade_count'] > 0)
        log_cnt = np.log(cnt + 1.0)
        out['CNT_CHG5'] = log_cnt - log_cnt.rolling(5, min_periods=3).mean()
        out['CNT_CHG20'] = log_cnt - log_cnt.rolling(20, min_periods=10).mean()

        avg_trade_usd = (qv / (cnt + eps)).where((qv > 0) & (cnt > 0))
        log_ats = np.log(avg_trade_usd + 1.0)
        ats_chg5 = log_ats - log_ats.rolling(5, min_periods=3).mean()
        out['ATS_CHG5'] = ats_chg5
        out['ATS_CHG20'] = log_ats - log_ats.rolling(20, min_periods=10).mean()
        if tbr5 is not None:
            out['ATS_TBR_INTER5'] = ats_chg5 * tbr5

    if subset != 'all' and subset in CRYPTO_MICROSTRUCTURE_SUBSETS:
        keep = set(CRYPTO_MICROSTRUCTURE_SUBSETS[subset])
        out = {k: df for k, df in out.items() if k in keep}
    return out


def compute_us_ap_events_features(
    fields: dict[str, pd.DataFrame],
    subset: str = DEFAULT_AP_EVENTS_SUBSET,
    ap_dir: str | Path | None = None,
) -> dict[str, pd.DataFrame]:
    """Strictly PIT-causal US earnings surprise, insider flow, and dividend yield features."""
    from . import alphapilot_data

    resolved_ap_dir = alphapilot_data.DEFAULT_AP_DIR if ap_dir is None else ap_dir
    c = fields['close'].astype(np.float64)
    ev = alphapilot_data.load_us_ap_event_panels(c.index, c.columns, ap_dir=resolved_ap_dir)
    if not ev:
        logger.warning('US AlphaPilot event features enabled but cache missing or empty under %s', resolved_ap_dir)
        return {}
    out: dict[str, pd.DataFrame] = {}
    if 'eps_surprise' in ev and 'days_since_earnings' in ev:
        surp = ev['eps_surprise'].clip(-1.0, 1.0)
        age = ev['days_since_earnings'].clip(lower=0.0)
        out['AP_EPS_SURP'] = surp
        out['AP_EPS_SURP_DECAY'] = surp * np.exp(-age / 45.0)
        out['AP_EPS_SURP_CHG'] = surp - surp.shift(63)
        out['AP_EARN_FRESH'] = np.sign(surp) * np.exp(-age / 20.0)
    if 'insider_buy_90d' in ev and 'insider_sell_90d' in ev:
        ib = ev['insider_buy_90d'].clip(lower=0.0)
        isell = ev['insider_sell_90d'].clip(lower=0.0)
        out['AP_INSIDER_NET90'] = (ib - isell) / (ib + isell + 1.0)
        out['AP_INSIDER_BUY_LOG90'] = np.log1p(ib)
    if 'dividend_ttm' in ev:
        div = ev['dividend_ttm'].clip(lower=0.0)
        out['AP_DIV_YIELD'] = (div / (c.where(c > 0) + 1e-12)).clip(0.0, 0.25)

    if subset != 'all' and subset in AP_US_EVENTS_SUBSETS:
        keep = set(AP_US_EVENTS_SUBSETS[subset])
        out = {k: df for k, df in out.items() if k in keep}
    return out


def compute_crypto_ap_features(
    fields: dict[str, pd.DataFrame],
    root: str | Path,
    subset: str = DEFAULT_AP_CRYPTO_SUBSET,
) -> dict[str, pd.DataFrame]:
    """Strictly causal crypto OI, smart-money positioning, and spot-perp flow features."""
    from . import alphapilot_data

    c = fields['close'].astype(np.float64)
    v = fields['volume'].astype(np.float64)
    vwap = fields.get('vwap', (fields['high'] + fields['low'] + c) / 3.0).astype(np.float64)
    perp_usd = (v * vwap).where((v > 0) & (vwap > 0))
    eps = 1e-12

    ap = alphapilot_data.load_crypto_ap_fields(c.index, c.columns, root=root)
    if not ap:
        logger.warning(
            'Crypto AlphaPilot features enabled but cache missing or empty under %s',
            Path(root) / 'crypto' / 'alt_daily',
        )
        return {}
    out: dict[str, pd.DataFrame] = {}
    ret5 = c / (c.shift(5) + eps) - 1.0

    if 'ap_open_interest' in ap:
        oi = ap['ap_open_interest'].where(ap['ap_open_interest'] > 0)
        oi1 = np.log(oi / oi.shift(1)).clip(-1.0, 1.0)
        oi5 = np.log(oi / oi.shift(5)).clip(-2.0, 2.0)
        oi20 = np.log(oi / oi.shift(20)).clip(-3.0, 3.0)
        out['AP_OI_CHG1'] = oi1
        out['AP_OI_CHG5'] = oi5
        out['AP_OI_CHG20'] = oi20
        out['AP_OI_PRICE_INTER5'] = oi5 * ret5

    if 'ap_top_position_ratio' in ap:
        tpr = ap['ap_top_position_ratio'].where(ap['ap_top_position_ratio'] > 0)
        ltpr = np.log(tpr)
        mu20 = ltpr.rolling(20, min_periods=10).mean()
        sd20 = ltpr.rolling(20, min_periods=10).std(ddof=1)
        out['AP_TOP_POS_Z20'] = ((ltpr - mu20) / (sd20 + 1e-6)).clip(-3.0, 3.0)
        if 'ap_account_ratio' in ap:
            ar = ap['ap_account_ratio'].where(ap['ap_account_ratio'] > 0)
            sdiv = (ltpr - np.log(ar)).clip(-3.0, 3.0)
            out['AP_SMART_DIV'] = sdiv
            out['AP_SMART_DIV_CHG5'] = sdiv - sdiv.shift(5)

    if 'ap_spot_close' in ap:
        sc = ap['ap_spot_close'].where(ap['ap_spot_close'] > 0)
        basis = np.log(c.where(c > 0) / sc).clip(-0.10, 0.10)
        bmu = basis.rolling(20, min_periods=10).mean()
        bsd = basis.rolling(20, min_periods=10).std(ddof=1)
        out['AP_SPOT_PERP_BASIS'] = basis
        out['AP_SPOT_PERP_BASIS_Z20'] = ((basis - bmu) / (bsd + 1e-6)).clip(-3.0, 3.0)
        if 'ap_spot_volume' in ap:
            sv = ap['ap_spot_volume'].clip(lower=0.0)
            spot_usd = sv * sc
            s5 = spot_usd.rolling(5, min_periods=3).sum()
            p5 = perp_usd.rolling(5, min_periods=3).sum()
            out['AP_SPOT_VOL_SHARE5'] = s5 / (s5 + p5 + eps)
            if 'ap_spot_taker_buy_volume' in ap:
                stbv = ap['ap_spot_taker_buy_volume'].clip(lower=0.0)
                stbr = (stbv / (sv.where(sv > 0) + eps)).clip(0.0, 1.0)
                sofi = 2.0 * stbr - 1.0
                out['AP_SPOT_TBR5'] = sofi.rolling(5, min_periods=3).mean()

    if subset != 'all' and subset in AP_CRYPTO_SUBSETS:
        keep = set(AP_CRYPTO_SUBSETS[subset])
        out = {k: df for k, df in out.items() if k in keep}
    return out


def _causal_z252(sr: pd.Series) -> pd.Series:
    """Strictly causal trailing 252-day z-score clipped to [-3, 3]."""
    mu = sr.rolling(252, min_periods=60).mean()
    sd = sr.rolling(252, min_periods=60).std(ddof=1)
    return ((sr - mu) / (sd + 1e-8)).clip(-3.0, 3.0).fillna(0.0)


def _rolling_macro_beta60(ret_df: pd.DataFrame, dx: pd.Series) -> pd.DataFrame:
    """Strictly causal 60d rolling stock return beta to macro daily change ``dx``."""
    cov = ret_df.rolling(60, min_periods=30).cov(dx)
    var = dx.rolling(60, min_periods=30).var(ddof=1)
    return cov.div(var.where(var > 1e-10), axis=0).clip(-3.0, 3.0).fillna(0.0)


def compute_us_macro_features(
    fields: dict[str, pd.DataFrame],
    root: str | Path,
    base_feats: dict[str, pd.DataFrame],
    benchmark_close: pd.Series | None = None,
    subset: str = 'all',
) -> dict[str, pd.DataFrame]:
    """20 strictly causal PIT US macro & cross-asset sensitivity/interaction features."""
    from . import macro_data

    c = fields['close'].astype(np.float64)
    calendar = c.index
    macro = macro_data.load_us_macro_panel(calendar, root=root)
    if macro.empty:
        logger.warning('US macro features enabled but cache missing or empty under %s', Path(root) / 'us' / 'macro')
        return {}

    ret = np.log(c.where(c > 0) / c.shift(1).where(c.shift(1) > 0))
    roc20 = base_feats.get('ROC20', c / c.shift(20) - 1.0)
    std20 = base_feats.get('STD20', ret.rolling(20, min_periods=10).std(ddof=1))

    if benchmark_close is not None and not benchmark_close.dropna().empty:
        bm = benchmark_close.reindex(calendar).astype(np.float64)
        bm_r = np.log(bm.where(bm > 0) / bm.shift(1).where(bm.shift(1) > 0))
    else:
        bm_r = ret.mean(axis=1)
    beta60_mkt = _rolling_macro_beta60(ret, bm_r)

    out: dict[str, pd.DataFrame] = {}

    # Pillar 1: Monetary Policy & Treasury Yield Curve (7)
    if 'DGS10' in macro:
        dgs10 = macro['DGS10']
        r10_beta = _rolling_macro_beta60(ret, dgs10.diff(1))
        out['RATE10_BETA60'] = r10_beta
        out['RATE10_SHOCK5'] = r10_beta.mul(dgs10.diff(5).fillna(0.0), axis=0)
        out['RATE10_SHOCK20'] = r10_beta.mul(dgs10.diff(20).fillna(0.0), axis=0)
    if 'DGS2' in macro:
        out['RATE2_BETA60'] = _rolling_macro_beta60(ret, macro['DGS2'].diff(1))
    if 'T10Y2Y' in macro:
        out['CURVE_MOM20'] = roc20.mul(_causal_z252(macro['T10Y2Y']), axis=0)
    if 'DFF' in macro:
        out['POLICY_VOL20'] = std20.mul(macro['DFF'].diff(60).clip(-1.0, 1.0).fillna(0.0), axis=0)
    if 'DFII10' in macro:
        out['REAL_RATE_BETA60'] = _rolling_macro_beta60(ret, macro['DFII10'].diff(1))

    # Pillar 2: Labor Market & Inflation Regime (5, strictly PIT release-lagged)
    if 'UNRATE' in macro:
        out['UNEMP_MOM20'] = roc20.mul(_causal_z252(macro['UNRATE'].diff(63)), axis=0)
    if 'PAYEMS' in macro:
        pay_yoy = np.log(macro['PAYEMS'].where(macro['PAYEMS'] > 0)).diff(252)
        out['PAYROLL_VOL20'] = std20.mul(_causal_z252(pay_yoy), axis=0)
    if 'EMRATIO' in macro:
        out['EMRATIO_BETA_INTER'] = beta60_mkt.mul(_causal_z252(macro['EMRATIO'].diff(63)), axis=0)
    if 'ICSA' in macro:
        icsa_d20 = np.log(macro['ICSA'].where(macro['ICSA'] > 0)).diff(20)
        out['CLAIMS_MOM20'] = roc20.mul(_causal_z252(icsa_d20), axis=0)
    if 'CPIAUCSL' in macro and 'RATE10_BETA60' in out:
        cpi_yoy = np.log(macro['CPIAUCSL'].where(macro['CPIAUCSL'] > 0)).diff(252)
        out['CPI_DUR_INTER'] = out['RATE10_BETA60'].mul(_causal_z252(cpi_yoy), axis=0)

    # Pillar 3: Volatility & Credit Conditions (4)
    if 'VIXCLS' in macro:
        lvix = np.log(macro['VIXCLS'].where(macro['VIXCLS'] > 0))
        vix_beta = _rolling_macro_beta60(ret, lvix.diff(1))
        out['VIX_BETA60'] = vix_beta
        out['VIX_SHOCK5'] = vix_beta.mul(lvix.diff(5).fillna(0.0), axis=0)
    if 'HYG' in macro and 'LQD' in macro:
        hyg = macro['HYG'].where(macro['HYG'] > 0)
        lqd = macro['LQD'].where(macro['LQD'] > 0)
        credit_proxy = -np.log(hyg / lqd)
        out['CREDIT_BETA60'] = _rolling_macro_beta60(ret, credit_proxy.diff(1))
        out['CREDIT_VOL20'] = std20.mul(_causal_z252(credit_proxy), axis=0)

    # Pillar 4: USD & Commodities Exposure (4)
    if 'DXY' in macro:
        ldxy = np.log(macro['DXY'].where(macro['DXY'] > 0))
        dxy_beta = _rolling_macro_beta60(ret, ldxy.diff(1))
        out['DXY_BETA60'] = dxy_beta
        out['DXY_SHOCK20'] = dxy_beta.mul(ldxy.diff(20).fillna(0.0), axis=0)
    if 'WTI' in macro:
        lwti = np.log(macro['WTI'].where(macro['WTI'] > 0))
        out['OIL_BETA60'] = _rolling_macro_beta60(ret, lwti.diff(1))
    if 'GOLD' in macro:
        lgold = np.log(macro['GOLD'].where(macro['GOLD'] > 0))
        out['GOLD_BETA60'] = _rolling_macro_beta60(ret, lgold.diff(1))

    if subset != 'all':
        if subset not in US_MACRO_SUBSETS:
            raise ValueError(f'unknown US macro subset: {subset!r}')
        keep = US_MACRO_SUBSETS[subset]
        out = {k: out[k] for k in keep if k in out}

    return out


def compute_us_macro_stress_scale(
    calendar: pd.DatetimeIndex,
    root: str | Path = data_fetch.ROOT,
) -> pd.Series:
    """Strictly causal macro stress exposure scaler in [0.5, 1.0] (H2 overlay)."""
    from . import macro_data

    macro = macro_data.load_us_macro_panel(calendar, root=root)
    if macro.empty:
        logger.warning('US macro stress scale requested but cache missing or empty under %s', Path(root) / 'us' / 'macro')
        return pd.Series(1.0, index=calendar, dtype=np.float64)
    comps: list[pd.Series] = []
    if 'VIXCLS' in macro:
        comps.append(_causal_z252(macro['VIXCLS']).clip(lower=0.0))
    if 'HYG' in macro and 'LQD' in macro:
        credit_proxy = -np.log(macro['HYG'].where(macro['HYG'] > 0) / macro['LQD'].where(macro['LQD'] > 0))
        comps.append(_causal_z252(credit_proxy).clip(lower=0.0))
    if 'UNRATE' in macro:
        comps.append(_causal_z252(macro['UNRATE'].diff(63)).clip(lower=0.0))
    if 'T10Y2Y' in macro:
        comps.append(_causal_z252(-macro['T10Y2Y']).clip(lower=0.0))
    if not comps:
        return pd.Series(1.0, index=calendar, dtype=np.float64)
    stress = pd.concat(comps, axis=1).mean(axis=1).fillna(0.0)
    scale = (1.0 - 0.25 * (stress - 0.5).clip(lower=0.0)).clip(0.5, 1.0)
    return scale.astype(np.float64)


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
        logger.warning('PIT fundamentals enabled but directory missing: %s', pv1)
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
    include_lambdarank: bool = False,
    include_overnight_intraday: bool | None = None,
    include_adr_leadlag: bool | None = None,
    include_carry_plus: bool | None = None,
    include_microstructure: bool | None = None,
    microstructure_subset: str = DEFAULT_CRYPTO_MICROSTRUCTURE_SUBSET,
    include_ap_events: bool | None = None,
    ap_events_subset: str = DEFAULT_AP_EVENTS_SUBSET,
    include_ap_crypto: bool | None = None,
    ap_crypto_subset: str = DEFAULT_AP_CRYPTO_SUBSET,
    include_macro: bool | None = None,
    macro_subset: str = DEFAULT_US_MACRO_SUBSET,
    score_model: str | None = None,
    seed: int = 42,
    save_outputs: bool = True,
    scores_out_npz: str | Path | None = None,
    now: dt.datetime | None = None,
    preloaded_us_panels: tuple | None = None,
) -> dict[str, Any]:
    """Build features, run native pyqlib worker, and optionally persist summary & scores."""
    root = Path(root)
    h = int(horizon or DEFAULT_HORIZONS[market])
    use_fundamentals = (
        DEFAULT_INCLUDE_FUNDAMENTALS.get(market, False)
        if include_fundamentals is None
        else bool(include_fundamentals)
    )
    use_onid = (
        DEFAULT_OVERNIGHT_INTRADAY.get(market, False)
        if include_overnight_intraday is None
        else bool(include_overnight_intraday)
    )
    use_adr = (
        DEFAULT_ADR_LEADLAG.get(market, False)
        if include_adr_leadlag is None
        else bool(include_adr_leadlag)
    )
    use_carry_plus = (
        DEFAULT_CARRY_PLUS.get(market, False)
        if include_carry_plus is None
        else bool(include_carry_plus)
    )
    use_microstructure = (
        DEFAULT_CRYPTO_MICROSTRUCTURE.get(market, False)
        if include_microstructure is None
        else bool(include_microstructure)
    )
    use_ap_events = (
        DEFAULT_AP_EVENTS.get(market, False)
        if include_ap_events is None
        else bool(include_ap_events)
    )
    use_ap_crypto = (
        DEFAULT_AP_CRYPTO.get(market, False)
        if include_ap_crypto is None
        else bool(include_ap_crypto)
    )
    use_macro = (
        DEFAULT_US_MACRO.get(market, False)
        if include_macro is None
        else bool(include_macro)
    )
    selected_score_model = str(score_model or DEFAULT_SCORE_MODELS.get(market, 'ensemble'))
    now_ts = pd.Timestamp(now if now is not None else dt.datetime.now(dt.timezone.utc))
    now_ts = now_ts.tz_localize('UTC') if now_ts.tzinfo is None else now_ts.tz_convert('UTC')

    if market == 'us':
        if preloaded_us_panels is not None:
            panels, tradable_mask, n_train_u, n_eval_u, n_trad = preloaded_us_panels
        else:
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
    if use_onid:
        feats.update(compute_overnight_intraday_features(panels.fields))
    if use_adr and market == 'hk':
        feats.update(compute_hk_adr_leadlag_features(panels.fields, root, panels.benchmark_close))
    if use_carry_plus and market == 'crypto':
        feats.update(compute_crypto_carry_plus_features(panels.fields, feats))
    if use_microstructure and market == 'crypto':
        feats.update(compute_crypto_microstructure_features(panels.fields, root, subset=microstructure_subset))
    if use_ap_crypto and market == 'crypto':
        feats.update(compute_crypto_ap_features(panels.fields, root, subset=ap_crypto_subset))
    if use_macro and market == 'us':
        feats.update(compute_us_macro_features(panels.fields, root, feats, panels.benchmark_close, subset=macro_subset))
    if use_ap_events and market == 'us':
        feats.update(compute_us_ap_events_features(panels.fields, subset=ap_events_subset))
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
    fee, slip = DEFAULT_COSTS_BY_MARKET.get(market, (0.0005, 0.0003))
    feature_flags = {
        'include_fundamentals': use_fundamentals,
        'include_overnight_intraday': use_onid,
        'include_adr_leadlag': use_adr,
        'include_carry_plus': use_carry_plus,
        'include_microstructure': use_microstructure,
        'microstructure_subset': microstructure_subset if use_microstructure else None,
        'include_ap_events': use_ap_events,
        'ap_events_subset': ap_events_subset if use_ap_events else None,
        'include_ap_crypto': use_ap_crypto,
        'ap_crypto_subset': ap_crypto_subset if use_ap_crypto else None,
        'include_macro': use_macro,
        'macro_subset': macro_subset if use_macro else None,
        'include_lambdarank': bool(include_lambdarank),
    }
    meta = {
        'market': market,
        'horizon': h,
        'score_model': selected_score_model,
        **feature_flags,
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
            **feature_flags,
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
    parser.add_argument('--include-macro', dest='include_macro', action='store_true', default=None)
    parser.add_argument('--no-macro', dest='include_macro', action='store_false')
    parser.add_argument('--macro-subset', default=DEFAULT_US_MACRO_SUBSET, choices=('all',) + tuple(US_MACRO_SUBSETS))
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args(argv)
    out = run_qlib_market(
        args.market,
        root=args.root,
        horizon=args.horizon,
        include_fundamentals=args.include_fundamentals,
        include_macro=args.include_macro,
        macro_subset=args.macro_subset,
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
