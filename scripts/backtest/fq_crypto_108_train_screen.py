"""Phase B1 train-only backtest screen for all 6 executable crypto YAML strategies.

Strictly truncates all daily and 1h market data to train dates
(2022-05-31 ~ 2025-05-24 decision dates, max bar timestamp 2025-05-25) BEFORE
computing any signals, parameters, or portfolio equity curves. Never touches val,
holdout, live/paper configs, data/data.db, or data/evolution/ledger.jsonl.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import math
from pathlib import Path
import pickle
import sys
import time
from typing import Any

import numpy as np
import pandas as pd
from scipy import optimize, special, stats
from scipy.sparse import csgraph

from scripts.backtest import (
    fq_crypto_squeeze_cooldown_study as squeeze,
    fq_crypto_yaml_s1_study as fq_yaml,
    incremental_filter,
    ltw_crypto_study as ltw,
    nas_klines,
    nt_engine,
)
from scripts.factor_mining import ensemble, panel, quant_targets


REPO = Path(__file__).resolve().parents[2]
DEFAULT_OUT_DIR = Path("/Volumes/homes/liz/nofx_data/backtest_runs/2026-11-27-crypto-108-train-screen")
NAS_1H_CACHE_NAME = "nas_1h_train_cache.pkl.gz"

TRAIN_START = "2022-05-31"
TRAIN_END = "2025-05-24"
MAX_BAR_DATE = "2025-05-25"
BAR_1H_WARMUP_START = "2022-05-01"
BAR_1H_MAX_END = "2025-05-25"

INITIAL_CAPITAL = 100_000.0
COMMISSION = 0.0005
SLIPPAGE = 0.0003
STOP_PCT = 0.20
HORIZON = 3

MAJORS7 = ("BTCUSDT", "ETHUSDT", "BNBUSDT", "XRPUSDT", "ADAUSDT", "SOLUSDT", "DOGEUSDT")
TOP20_PRETRAIN_1H = (
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "NEARUSDT", "1000SHIBUSDT",
    "ADAUSDT", "AVAXUSDT", "XRPUSDT", "DOGEUSDT", "SANDUSDT",
    "BNBUSDT", "DOTUSDT", "ZILUSDT", "LINKUSDT", "ETCUSDT",
    "LTCUSDT", "FILUSDT", "CRVUSDT", "AAVEUSDT", "OGNUSDT",
)
ARTIFACT_SHA256_20261127 = {
    "zoo.json": "cf6731c0048bc0560323f19ecd6deee88d832001522c25cd9ef23c47d0b020e2",
    "ensemble.json": "fa0ba38791ca7b46dbe25ec7dab199ec7879c04f435fb3cdd5afde99c2a17614",
}


def load_current_frozen_factors(root: Path | None = None) -> list[dict[str, Any]]:
    """Load and SHA-256-verify the live 2026-11-27 crypto h=3 ensemble factors."""
    base = Path(root) if root is not None else REPO / "data/factor_mining/crypto"
    docs: dict[str, Any] = {}
    for filename, expected in ARTIFACT_SHA256_20261127.items():
        raw = (base / filename).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != expected:
            raise ValueError(f"Frozen 2026-11-27 factor artifact SHA-256 mismatch: {filename}: {digest} != {expected}")
        docs[filename] = json.loads(raw)
    ids = docs["ensemble.json"]["horizons"]["3"]["factor_ids"]
    lookup = {f["id"]: f for f in docs["zoo.json"]["factors"] if f["horizon"] == HORIZON}
    if not ids or any(fid not in lookup for fid in ids):
        raise ValueError("Frozen 2026-11-27 h=3 ensemble contains missing factors")
    return [{k: lookup[fid][k] for k in ("id", "horizon", "expr", "direction")} for fid in ids]


def _utc(value: Any) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def _naive(value: Any) -> pd.Timestamp:
    return _utc(value).tz_localize(None)


def truncate_panels_to_train(panels_obj: panel.Panels, max_bar_date: str = MAX_BAR_DATE) -> panel.Panels:
    """Return a copy of panels stripped strictly to rows <= max_bar_date."""
    cutoff = pd.Timestamp(max_bar_date)
    fields = {k: v.loc[:cutoff].copy() for k, v in panels_obj.fields.items()}
    mask = panels_obj.mask.loc[:cutoff].copy()
    if mask.empty:
        raise ValueError(f"Empty mask after truncating to {max_bar_date}")
    bc = panels_obj.benchmark_close.loc[:cutoff].copy() if panels_obj.benchmark_close is not None else None
    bo = panels_obj.benchmark_open.loc[:cutoff].copy() if panels_obj.benchmark_open is not None else None
    return panel.Panels(fields=fields, mask=mask, benchmark_close=bc, benchmark_open=bo,
                        meta=panels_obj.meta, windows=panels_obj.windows)


def _daily_returns(bt: dict[str, Any]) -> pd.Series:
    eq = bt["equity"]
    if bt.get("bankrupt") or len(eq) < 2 or not np.isfinite(eq).all() or (eq <= 0).any():
        raise ValueError("Invalid/bankrupt portfolio equity")
    return eq.pct_change(fill_method=None).dropna()


def _summarize_daily_bt(bt: dict[str, Any], eval_dates: list[pd.Timestamp], initial_cap: float) -> dict[str, Any]:
    r = _daily_returns(bt)
    m = nt_engine.compute_metrics(bt["equity"], periods_per_year=365, initial_capital=initial_cap)
    return {
        "n_days": int(len(r)),
        "eval_start": str(pd.Timestamp(eval_dates[0]).date()),
        "eval_end": str(pd.Timestamp(eval_dates[-1]).date()),
        "total_return": round(float(m["total_return"]), 4),
        "sharpe": round(float(m["sharpe"]), 3),
        "sortino": round(float(m["sortino"]), 3),
        "max_drawdown": round(float(m["max_drawdown"]), 4),
        "calmar": round(float(m["calmar"]), 3),
        "win_rate": round(float(m["win_rate"]), 4),
        "fills": int(bt["fill_count"]),
        "stops": int(bt["risk_stats"]["stop_loss_count"]),
        "rolling_exits": int(bt["risk_stats"]["rolling_exit_count"]),
        "dd_trims": int(bt["risk_stats"]["dd_trim_count"]),
        "commission": round(float(bt["commission"]), 2),
        "funding": round(float(bt.get("carry", {}).get("funding_paid", 0.0)), 2),
        "turnover": round(float(bt["turnover"]), 2),
    }


def _paired_vs_base(r_cand: pd.Series, r_base: pd.Series, *, is_sleeve: bool = False) -> dict[str, Any]:
    common = r_cand.index.intersection(r_base.index)
    if len(common) < 10:
        raise ValueError(f"Insufficient aligned daily returns ({len(common)})")
    rc = r_cand.loc[common].astype(float)
    rb = r_base.loc[common].astype(float)
    if not np.isfinite(rc).all() or not np.isfinite(rb).all():
        raise ValueError("Nonfinite aligned daily returns")
    delta = rc - rb
    n = len(delta)
    mean = float(delta.mean())
    se = float(delta.std(ddof=1)) / math.sqrt(n)
    weekly = incremental_filter.weekly_statistics([(d.to_pydatetime(), float(v)) for d, v in delta.items()])
    wse = weekly["se"]
    nw = ltw.newey_west_ols(delta.to_numpy(), np.ones((n, 1)), lags=3)
    corr = float(rc.corr(rb)) if rc.std() > 0 and rb.std() > 0 else 0.0
    out: dict[str, Any] = {
        "n_days": n,
        "mean_delta_daily_bps": round(mean * 1e4, 4),
        "z_stat": round(mean / se, 4) if se > 0 else 0.0,
        "z_week": round(mean / wse, 4) if wse is not None and wse > 0 else None,
        "z_nw3": round(float(nw["t"][0]), 4) if math.isfinite(float(nw["t"][0])) else None,
        "corr_with_base": round(corr, 4),
    }
    if is_sleeve:
        r_blend = 0.5 * rb + 0.5 * rc
        eq_blend = (1.0 + r_blend).cumprod() * INITIAL_CAPITAL
        m_blend = nt_engine.compute_metrics(eq_blend, periods_per_year=365, initial_capital=INITIAL_CAPITAL)
        b_delta = r_blend - rb
        bw = incremental_filter.weekly_statistics([(d.to_pydatetime(), float(v)) for d, v in b_delta.items()])
        bwse = bw["se"]
        out.update(
            blend_50_50_return=round(float(m_blend["total_return"]), 4),
            blend_50_50_sharpe=round(float(m_blend["sharpe"]), 3),
            blend_50_50_maxdd=round(float(m_blend["max_drawdown"]), 4),
            blend_50_50_delta_bps=round(float(b_delta.mean()) * 1e4, 4),
            blend_50_50_z_week=round(float(b_delta.mean()) / bwse, 4) if bwse and bwse > 0 else None,
        )
    return out


def _safe_targets(targets: pd.DataFrame, first_date: pd.Timestamp, columns: list[str]) -> pd.DataFrame:
    df = targets.reindex(columns=columns).fillna(0.0)
    first_ts = _utc(first_date)
    if df.empty or first_ts not in df.index:
        zero_row = pd.DataFrame(0.0, index=pd.DatetimeIndex([first_ts]), columns=columns)
        df = pd.concat([zero_row, df]).sort_index()
        df = df[~df.index.duplicated(keep="last")]
    return df


def _run_daily(
    frames: dict[str, pd.DataFrame],
    targets: pd.DataFrame,
    eval_dates: list[pd.Timestamp],
    carry: nt_engine.CarryConfig,
    *,
    stop_pct: float | None = STOP_PCT,
    risk_overlay: nt_engine.PortfolioRiskOverlay | None = None,
) -> dict[str, Any]:
    cols = sorted(frames)
    tgt = _safe_targets(targets, eval_dates[0], cols)
    if risk_overlay is None:
        if stop_pct is not None and stop_pct > 0:
            risk_overlay = nt_engine.PortfolioRiskOverlay(long_stop_pct=stop_pct, short_stop_pct=stop_pct)
    s_anchor = _utc(eval_dates[0])
    e_anchor = _utc(eval_dates[-1])
    start_iso = (min(s_anchor, tgt.index.min()) - dt.timedelta(days=2)).strftime("%Y-%m-%d")
    end_iso = (max(e_anchor, tgt.index.max()) + dt.timedelta(days=5)).strftime("%Y-%m-%d")
    trimmed = {s: f.loc[start_iso:end_iso] for s, f in frames.items() if not f.loc[start_iso:end_iso].empty}
    tgt = tgt[[c for c in tgt.columns if c in trimmed]]
    bt = nt_engine.run_portfolio(
        trimmed, tgt, market="crypto", bar_interval="1d", initial_capital=INITIAL_CAPITAL,
        execution="next_open", commission=COMMISSION, slippage=SLIPPAGE,
        carry=carry, risk_overlay=risk_overlay, periods_per_year=365,
    )
    clipped = bt["equity"].loc[s_anchor:e_anchor]
    if not clipped.index.equals(pd.DatetimeIndex([_utc(d) for d in eval_dates])):
        raise ValueError("Daily backtest equity dates mismatch evaluation dates")
    prior = bt["equity"].loc[bt["equity"].index < s_anchor]
    start_cap = float(prior.iloc[-1]) if len(prior) else INITIAL_CAPITAL
    bt["equity"] = clipped
    bt["start_cap"] = start_cap
    bt["metrics"] = nt_engine.compute_metrics(clipped, periods_per_year=365, initial_capital=start_cap)
    return bt


# ---------------------------------------------------------------------------
# Paper #1 (C1: ssrn/7115459.yaml) - Crash-state halving & 30d long/cash TSMOM
# ---------------------------------------------------------------------------
def compute_c1_market_multiplier(
    panels_obj: panel.Panels, crash_thresh: float = -0.15, mult: float = 0.5,
) -> pd.Series:
    """Strictly causal equal-weight crypto basket index drawdown multiplier m_t."""
    close = panels_obj.fields["close"].reindex(columns=panels_obj.mask.columns)
    close = close.where(np.isfinite(close) & close.gt(0))
    ret = close.pct_change(fill_method=None)
    valid = panels_obj.mask & np.isfinite(ret)
    r_mkt = ret.where(valid).mean(axis=1).fillna(0.0)
    idx = (1.0 + r_mkt).cumprod()
    peak = idx.cummax()
    dd = idx / peak - 1.0
    return pd.Series(np.where(dd < crash_thresh, mult, 1.0), index=panels_obj.mask.index, dtype=float)


def build_c1_tsmom_targets(
    panels_obj: panel.Panels, m_mult: pd.Series, dates: list[pd.Timestamp],
    *, universe_filter: set[str] | None = None, lookback: int = 30, horizon: int = HORIZON,
) -> pd.DataFrame:
    """Strictly causal 30d long/cash TSMOM with unallocated cash slots (w_i = m_t * s_i / N_t)."""
    close = panels_obj.fields["close"].reindex(columns=panels_obj.mask.columns)
    close = close.where(np.isfinite(close) & close.gt(0))
    mom = np.log(close / close.shift(lookback))
    cols = sorted(panels_obj.mask.columns)
    rows: dict[pd.Timestamp, dict[str, float]] = {}
    for d in dates[::horizon]:
        dn = _naive(d)
        elig = panels_obj.mask.loc[dn] & np.isfinite(mom.loc[dn])
        if universe_filter is not None:
            elig = elig & elig.index.isin(universe_filter)
        active = list(elig.index[elig])
        n_tot = len(active)
        if n_tot == 0:
            rows[dn] = {}
            continue
        m_t = float(m_mult.loc[dn])
        w = {s: round(m_t / n_tot, 6) for s in active if float(mom.loc[dn, s]) > 0.0}
        rows[dn] = w
    return fq_yaml._targets_frame(rows, [_naive(d) for d in dates[::horizon]], cols)


# ---------------------------------------------------------------------------
# Paper #2 (C2: arxiv/2303.02613.yaml) - Drawdown Modulation with HWM Restart
# ---------------------------------------------------------------------------
def _dd_mod_simulate_path(returns: np.ndarray, gamma: float, *, d_max: float, alpha: float,
                          eps: float, horizon_n: int) -> tuple[float, int]:
    """Causal drawdown modulation feedback loop returning terminal V(N)/V(0) & restart count."""
    v = 1.0
    v_peak = 1.0
    decay = 1.0
    restarts = 0
    for k, x in enumerate(returns):
        d_k = max(0.0, (v_peak - v) / v_peak) if v_peak > 0 else 1.0
        if d_k + eps > d_max:
            v_peak = v
            d_k = 0.0
            decay = math.exp(-float(k) / float(max(1, horizon_n)))
            restarts += 1
        m_k = max(0.0, (d_max - d_k) / max(1e-9, 1.0 - d_k))
        gain = max(-1.0, min(1.0, alpha * gamma * decay * m_k))
        v *= max(1e-9, 1.0 + gain * float(x))
        if v > v_peak:
            v_peak = v
    return v, restarts


def calibrate_dd_modulation_gamma(
    x_calib: np.ndarray, *, seed: int = 20261127, n_paths: int = 400, n_steps: int = 365,
    d_max: float = 0.20, alpha: float = 0.50, eps: float = 0.02,
) -> dict[str, float]:
    """Strictly causal train-slice MC calibration of Eq.(2) gain gamma*."""
    x = np.asarray(x_calib, dtype=float)
    x = x[np.isfinite(x)]
    if len(x) < 30:
        raise ValueError("Need >= 30 calibration returns")
    x_min = float(min(-1e-4, x.min()))
    x_max = float(max(1e-4, x.max()))
    g_lo = -1.0 / x_max
    g_hi = 1.0 / abs(x_min)
    grid = np.linspace(max(0.0, g_lo), g_hi, 35)
    rng = np.random.default_rng(seed)
    paths = rng.choice(x, size=(n_paths, n_steps), replace=True)
    best_gamma, best_score = 0.0, -1.0
    for g in grid:
        vals = [_dd_mod_simulate_path(row, float(g), d_max=d_max, alpha=alpha, eps=eps, horizon_n=n_steps)[0]
                for row in paths]
        mean_val = float(np.mean(vals))
        if mean_val > best_score + 1e-6:
            best_score, best_gamma = mean_val, float(g)
    return {"gamma_star": round(best_gamma, 6), "x_min": x_min, "x_max": x_max,
            "g_lo": g_lo, "g_hi": g_hi, "mc_expected_growth": round(best_score, 6)}


def build_c2_dd_mod_targets(
    base_daily_weights: dict[pd.Timestamp, dict[str, float]],
    b_s20_returns_oos: pd.Series,
    test_dates: list[pd.Timestamp],
    columns: list[str],
    *,
    gamma_star: float, d_max: float = 0.20, alpha: float = 0.50, eps: float = 0.02,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Build strictly causal daily drawdown-modulated targets on test_dates."""
    v = 1.0
    v_peak = 1.0
    decay = 1.0
    restarts = 0
    k_series: list[float] = []
    n_tot = len(test_dates)
    active_w: dict[str, float] = {}
    rows: dict[pd.Timestamp, dict[str, float]] = {}
    rebal_anchor = {_naive(d) for d in test_dates[::HORIZON]}

    for k, dt_item in enumerate(test_dates):
        dn = _naive(dt_item)
        if dn in rebal_anchor and dn in base_daily_weights:
            active_w = dict(base_daily_weights[dn])
        elif not active_w and dn in base_daily_weights:
            active_w = dict(base_daily_weights[dn])

        d_k = max(0.0, (v_peak - v) / v_peak) if v_peak > 0 else 1.0
        if d_k + eps > d_max:
            v_peak = v
            d_k = 0.0
            decay = math.exp(-float(k) / float(max(1, n_tot)))
            restarts += 1
        m_k = max(0.0, (d_max - d_k) / max(1e-9, 1.0 - d_k))
        mult = max(0.0, min(1.0, alpha * gamma_star * decay * m_k))
        k_series.append(mult)
        rows[dn] = {s: round(w * mult, 6) for s, w in active_w.items() if round(w * mult, 6) != 0.0}

        utc_d = _utc(dt_item)
        if utc_d in b_s20_returns_oos.index:
            x_k = float(b_s20_returns_oos.loc[utc_d])
            v *= max(1e-9, 1.0 + mult * x_k)
            if v > v_peak:
                v_peak = v

    meta = {"restarts": restarts, "mean_k": round(float(np.mean(k_series)), 4),
            "min_k": round(float(np.min(k_series)), 4), "max_k": round(float(np.max(k_series)), 4)}
    return fq_yaml._targets_frame(rows, [_naive(d) for d in test_dates], columns), meta


# ---------------------------------------------------------------------------
# Paper #3 (C3: arxiv/1904.00890.yaml) - Momentum x Amihud Double Sort
# ---------------------------------------------------------------------------
def compute_c3_amihud_and_mom(
    panels_obj: panel.Panels, *, mom_window: int = 14, illiq_window: int = 14, min_listing_days: int = 182,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Strictly causal 14d return momentum, 14d Amihud illiquidity, and >=182d listing mask."""
    close = panels_obj.fields["close"].reindex(columns=panels_obj.mask.columns)
    close = close.where(np.isfinite(close) & close.gt(0))
    vol = panels_obj.fields["volume"].reindex(columns=panels_obj.mask.columns)
    vwap = panels_obj.fields["vwap"].reindex(columns=panels_obj.mask.columns)
    ret = close / close.shift(1) - 1.0
    usd_vol = (vol * vwap).where((vol > 0) & np.isfinite(vwap) & (vwap > 0), (vol * close).where((vol > 0) & close.gt(0)))
    illiq_daily = ret.abs() / usd_vol.where(usd_vol > 0)
    i14 = illiq_daily.rolling(illiq_window, min_periods=illiq_window).mean()
    c14 = close / close.shift(mom_window) - 1.0
    listing_ok = close.notna().cumsum() >= min_listing_days
    return c14, i14, listing_ok


def build_c3_targets(
    panels_obj: panel.Panels, z_base: pd.DataFrame, dates: list[pd.Timestamp],
) -> dict[str, pd.DataFrame]:
    """Build T05 blended h=3 scores and T06/T07 h=14 double-sort zero-cost targets."""
    c14, i14, listing_ok = compute_c3_amihud_and_mom(panels_obj)
    cols = sorted(panels_obj.mask.columns)
    t05_rows, t06_rows, t07_rows = {}, {}, {}

    for d in dates[::HORIZON]:
        dn = _naive(d)
        elig = (panels_obj.mask.loc[dn] & listing_ok.loc[dn]
                & np.isfinite(z_base.loc[dn]) & np.isfinite(c14.loc[dn]) & np.isfinite(i14.loc[dn]) & i14.loc[dn].gt(0))
        if int(elig.sum()) < 15:
            continue
        q_i = i14.loc[dn, elig].rank(pct=True)
        c_signed = 2.0 * c14.loc[dn, elig].rank(pct=True) - 1.0
        cond = pd.Series(np.where(q_i <= 0.30, c_signed, np.where(q_i >= 0.70, -c_signed, 0.0)), index=q_i.index)
        blended = 0.5 * z_base.loc[dn, elig].rank(pct=True) + 0.5 * cond.rank(pct=True)
        tgt = fq_yaml._target_from_scores(panels_obj, blended.reindex(panels_obj.mask.columns), dn)
        if tgt.get("status") == "ok" and tgt.get("weights"):
            t05_rows[dn] = tgt["weights"]

    for d in dates[::14]:
        dn = _naive(d)
        elig = panels_obj.mask.loc[dn] & listing_ok.loc[dn] & np.isfinite(c14.loc[dn]) & np.isfinite(i14.loc[dn]) & i14.loc[dn].gt(0)
        if int(elig.sum()) < 15:
            t06_rows[dn], t07_rows[dn] = {}, {}
            continue
        c_s, i_s = c14.loc[dn, elig], i14.loc[dn, elig]
        c30, c70 = np.nanpercentile(c_s.to_numpy(), [30.0, 70.0])
        i30, i70 = np.nanpercentile(i_s.to_numpy(), [30.0, 70.0])
        liq_win = list(c_s.index[(i_s <= i30) & (c_s >= c70)])
        liq_los = list(c_s.index[(i_s <= i30) & (c_s <= c30)])
        ill_los = list(c_s.index[(i_s >= i70) & (c_s <= c30)])
        t06_rows[dn] = _equal_ls_weights(liq_win, liq_los)
        t07_rows[dn] = _equal_ls_weights(ill_los, liq_los)

    return {
        "T05_C3_amihud_cond_blend_h3": fq_yaml._targets_frame(t05_rows, [_naive(d) for d in dates[::HORIZON]], cols),
        "T06_C3_umd_liquid_h14": fq_yaml._targets_frame(t06_rows, [_naive(d) for d in dates[::14]], cols),
        "T07_C3_iml_losers_h14": fq_yaml._targets_frame(t07_rows, [_naive(d) for d in dates[::14]], cols),
    }


def _equal_ls_weights(longs: list[str], shorts: list[str], gross_half: float = 0.5) -> dict[str, float]:
    if not longs or not shorts:
        return {}
    w = {s: round(gross_half / len(longs), 6) for s in longs}
    for s in shorts:
        if s not in w:
            w[s] = round(-gross_half / len(shorts), 6)
    return w


# ---------------------------------------------------------------------------
# Paper #4 (C4: arxiv/2604.00415.yaml) - Double Linear Policy SMPC
# ---------------------------------------------------------------------------
def _prod_and_grad(factors: np.ndarray, d_factors: np.ndarray) -> tuple[float, np.ndarray]:
    """Compute prod(factors) and d(prod)/d(w_j) without division-by-zero."""
    h = len(factors)
    pref = np.ones(h, dtype=float)
    suff = np.ones(h, dtype=float)
    for j in range(1, h):
        pref[j] = pref[j - 1] * factors[j - 1]
    for j in range(h - 2, -1, -1):
        suff[j] = suff[j + 1] * factors[j + 1]
    return float(pref[-1] * factors[-1]) if h > 0 else 1.0, pref * suff * d_factors


def dlp_smpc_moments_and_grads(
    w: np.ndarray, v_l: float, v_s: float, mu: float, sigma2: float,
) -> tuple[float, float, np.ndarray, np.ndarray]:
    """Exact Lemma 3.2 moments E[y_{k+H}], var(y_{k+H}) and Theorem 4.1 analytical gradients."""
    m2 = mu * mu + sigma2
    ap = 1.0 + w * mu
    am = 1.0 - w * mu
    p_plus, dp_plus = _prod_and_grad(ap, np.full_like(w, mu))
    p_minus, dp_minus = _prod_and_grad(am, np.full_like(w, -mu))

    bp = ap * ap + (w * w) * sigma2
    bm = am * am + (w * w) * sigma2
    b0 = 1.0 - (w * w) * m2
    dbp_dw = 2.0 * ap * mu + 2.0 * w * sigma2
    dbm_dw = -2.0 * am * mu + 2.0 * w * sigma2
    db0_dw = -2.0 * w * m2

    q_plus, dq_plus = _prod_and_grad(bp, dbp_dw)
    q_minus, dq_minus = _prod_and_grad(bm, dbm_dw)
    q_zero, dq_zero = _prod_and_grad(b0, db0_dw)

    mean_y = v_l * p_plus + v_s * p_minus
    d_mean = v_l * dp_plus + v_s * dp_minus
    second_y = (v_l * v_l) * q_plus + 2.0 * v_l * v_s * q_zero + (v_s * v_s) * q_minus
    d_second = (v_l * v_l) * dq_plus + 2.0 * v_l * v_s * dq_zero + (v_s * v_s) * dq_minus

    var_y = max(0.0, second_y - mean_y * mean_y)
    d_var = d_second - 2.0 * mean_y * d_mean
    return mean_y, var_y, d_mean, d_var


def solve_dlp_smpc_step(
    v_l: float, v_s: float, mu: float, sigma2: float, horizon_h: int, gamma: float, w_max: float,
    *, init_w: np.ndarray | None = None,
) -> np.ndarray:
    """Solve Algorithm 1/2 Augmented Lagrangian SMPC optimization returning w^* in [0, w_max]^H."""
    y_k = v_l + v_s
    if y_k <= 0 or w_max <= 0 or sigma2 < 0:
        return np.zeros(horizon_h, dtype=float)
    bounds = [(0.0, float(w_max))] * horizon_h
    w = np.full(horizon_h, min(0.1, float(w_max)), dtype=float) if init_w is None else np.clip(init_w, 0.0, w_max)
    # Check feasibility at w=0: zero leverage gives zero variance and exact h(0)=0.
    rho, lam = 2.0, 0.0
    for _ in range(5):
        def obj_and_grad(x: np.ndarray) -> tuple[float, np.ndarray]:
            mean_y, var_y, d_mean, d_var = dlp_smpc_moments_and_grads(x, v_l, v_s, mu, sigma2)
            h_val = mean_y - y_k
            viol = max(0.0, -h_val + lam / rho)
            loss = -(mean_y - gamma * var_y) + 0.5 * rho * viol * viol
            grad = -(d_mean - gamma * d_var) - rho * viol * d_mean
            return float(loss), grad

        res = optimize.minimize(obj_and_grad, w, jac=True, method="L-BFGS-B", bounds=bounds,
                                options={"maxiter": 60, "ftol": 1e-10})
        w = np.clip(res.x, 0.0, w_max)
        h_val = dlp_smpc_moments_and_grads(w, v_l, v_s, mu, sigma2)[0] - y_k
        if h_val >= -1e-6:
            break
        lam = max(0.0, lam - rho * h_val)
        rho *= 5.0
    mean_y, var_y, _, _ = dlp_smpc_moments_and_grads(w, v_l, v_s, mu, sigma2)
    if mean_y - y_k < -1e-5 or (mean_y - gamma * var_y) <= y_k:
        return np.zeros(horizon_h, dtype=float)
    return w


def build_c4_dlp_smpc_targets(panels_obj: panel.Panels, dates: list[pd.Timestamp]) -> pd.DataFrame:
    """Build T08_C4_dlp_smpc_btc_eth 50/50 daily net weights on BTCUSDT (L=18,H=29) & ETHUSDT (L=15,H=11)."""
    cfg = {"BTCUSDT": (18, 29, 0.1), "ETHUSDT": (15, 11, 0.1)}
    close = panels_obj.fields["close"]
    ret = close.pct_change(fill_method=None)
    rows: dict[pd.Timestamp, dict[str, float]] = {_naive(d): {} for d in dates}

    for sym, (lookback, h_step, gamma) in cfg.items():
        if sym not in close.columns:
            continue
        r_s = ret[sym]
        x_max_roll = r_s.abs().rolling(365, min_periods=60).max()
        v_l, v_s = 0.5, 0.5
        prev_w = None
        for idx_pos, d in enumerate(dates):
            dn = _naive(d)
            hist = r_s.loc[:dn].dropna().tail(lookback)
            xm = x_max_roll.loc[dn] if dn in x_max_roll.index else np.nan
            if len(hist) < lookback or not np.isfinite(xm) or xm <= 0:
                continue
            mu = float(hist.mean())
            sigma2 = float(hist.var(ddof=1))
            w_max = min(1.0, 1.0 / float(xm))
            w_seq = solve_dlp_smpc_step(v_l, v_s, mu, sigma2, h_step, gamma, w_max, init_w=prev_w)
            prev_w = w_seq
            w_k = float(w_seq[0])
            net_w = 0.5 * w_k * (v_l - v_s) / max(1e-12, v_l + v_s)
            if abs(net_w) > 1e-6:
                rows[dn][sym] = round(net_w, 6)
            if idx_pos + 1 < len(dates):
                d_next = _naive(dates[idx_pos + 1])
                x_next = float(r_s.loc[d_next]) if np.isfinite(r_s.loc[d_next]) else 0.0
                v_l = max(1e-9, v_l * (1.0 + w_k * x_next))
                v_s = max(1e-9, v_s * (1.0 - w_k * x_next))
    return fq_yaml._targets_frame(rows, [_naive(d) for d in dates], sorted(panels_obj.mask.columns))


# ---------------------------------------------------------------------------
# Paper #5 (C5: arxiv/2408.11739.yaml) - MST Louvain Community Quota & Centrality
# ---------------------------------------------------------------------------
def _louvain_communities(adj: np.ndarray) -> list[int]:
    """Deterministic Phase-1 + Phase-2 weighted Louvain modularity optimization."""
    n = adj.shape[0]
    if n == 0:
        return []
    m2 = float(adj.sum())
    if m2 <= 0:
        return list(range(n))

    w_mat = adj.astype(float).copy()
    node_to_orig = [[i] for i in range(n)]
    while True:
        k_nodes = w_mat.shape[0]
        total_w = float(w_mat.sum())
        deg = w_mat.sum(axis=1)
        comm = list(range(k_nodes))
        tot_deg = deg.copy()
        improved_outer = False
        while True:
            moved = False
            for i in range(k_nodes):
                c_i = comm[i]
                k_i = deg[i]
                if k_i <= 0:
                    continue
                tot_deg[c_i] -= k_i
                w_to_comm: dict[int, float] = {}
                row = w_mat[i]
                for j in np.flatnonzero(row):
                    if j == i:
                        continue
                    c_j = comm[j]
                    w_to_comm[c_j] = w_to_comm.get(c_j, 0.0) + float(row[j])
                best_c = c_i
                best_gain = w_to_comm.get(c_i, 0.0) - tot_deg[c_i] * k_i / total_w
                for cand_c in sorted(w_to_comm):
                    gain = w_to_comm[cand_c] - tot_deg[cand_c] * k_i / total_w
                    if gain > best_gain + 1e-12:
                        best_gain, best_c = gain, cand_c
                comm[i] = best_c
                tot_deg[best_c] += k_i
                if best_c != c_i:
                    moved = True
                    improved_outer = True
            if not moved:
                break
        unique_comms = sorted(set(comm))
        if not improved_outer or len(unique_comms) == k_nodes:
            final_comm = [0] * n
            remap = {c: idx for idx, c in enumerate(unique_comms)}
            for node_idx, c in enumerate(comm):
                cid = remap[c]
                for orig_i in node_to_orig[node_idx]:
                    final_comm[orig_i] = cid
            return final_comm
        remap = {c: idx for idx, c in enumerate(unique_comms)}
        q_new = len(unique_comms)
        new_orig = [[] for _ in range(q_new)]
        for node_idx, c in enumerate(comm):
            new_orig[remap[c]].extend(node_to_orig[node_idx])
        agg = np.zeros((q_new, q_new), dtype=float)
        for a in range(k_nodes):
            ca = remap[comm[a]]
            for b in range(k_nodes):
                agg[ca, remap[comm[b]]] += w_mat[a, b]
        w_mat = agg
        node_to_orig = new_orig


def mst_communities_and_centrality(
    log_ret_window: pd.DataFrame, eligible_syms: list[str], *, min_obs: int = 182,
) -> tuple[dict[str, int], pd.Series]:
    """Compute trailing 365d Pearson MST Louvain communities and closeness centrality C_C."""
    cols = [s for s in eligible_syms if s in log_ret_window.columns]
    sub = log_ret_window[cols]
    keep = [s for s in cols if int(np.isfinite(sub[s]).sum()) >= min_obs and float(sub[s].std(ddof=1) or 0.0) > 0.0]
    if len(keep) < 4:
        return {s: 0 for s in cols}, pd.Series(dtype=float)
    corr = sub[keep].corr(min_periods=min_obs).fillna(0.0).to_numpy(dtype=float)
    np.fill_diagonal(corr, 1.0)
    corr = np.clip(corr, -1.0, 1.0)
    dist = np.sqrt(np.maximum(0.0, 2.0 * (1.0 - corr)))
    np.fill_diagonal(dist, 0.0)

    mst = csgraph.minimum_spanning_tree(dist).toarray()
    mst_sym = mst + mst.T
    sp = csgraph.shortest_path(mst_sym, directed=False)
    n = len(keep)
    cc_vals = np.full(n, np.nan, dtype=float)
    for i in range(n):
        finite = np.isfinite(sp[i]) & (sp[i] > 0)
        denom = float(sp[i, finite].sum())
        if finite.any() and denom > 0:
            cc_vals[i] = float(finite.sum()) / denom

    adj = np.where(mst_sym > 0, 1.0 / np.maximum(mst_sym, 1e-4), 0.0)
    comm_ids = _louvain_communities(adj)
    return dict(zip(keep, comm_ids)), pd.Series(cc_vals, index=keep, dtype=float).dropna()


def _select_with_community_quota(ranked_syms: list[str], count: int, comm_map: dict[str, int]) -> list[str]:
    q_count = max(1, len({comm_map.get(s, -1) for s in ranked_syms if s in comm_map}))
    cap = max(1, math.ceil(count / q_count))
    chosen: list[str] = []
    used: dict[int, int] = {}
    fallback: list[str] = []
    for s in ranked_syms:
        if len(chosen) >= count:
            break
        cid = comm_map.get(s)
        if cid is None or used.get(cid, 0) < cap:
            chosen.append(s)
            if cid is not None:
                used[cid] = used.get(cid, 0) + 1
        else:
            fallback.append(s)
    for s in fallback:
        if len(chosen) >= count:
            break
        chosen.append(s)
    return chosen


def build_c5_targets(
    panels_obj: panel.Panels, z_base: pd.DataFrame, dates: list[pd.Timestamp],
) -> dict[str, pd.DataFrame]:
    """Build T09 community-quota h=3 overlay and T10 monthly MST peripheral-vs-central L/S."""
    close = panels_obj.fields["close"].reindex(columns=panels_obj.mask.columns)
    close = close.where(np.isfinite(close) & close.gt(0))
    log_ret = np.log(close / close.shift(1))
    vol30 = close.pct_change(fill_method=None).rolling(30, min_periods=30).std(ddof=1)
    rule = quant_targets._rule("crypto")
    cols = sorted(panels_obj.mask.columns)

    monthly_dates = [_naive(d) for d in dates[::30]]
    graph_by_month: dict[pd.Timestamp, tuple[dict[str, int], pd.Series]] = {}
    for md in monthly_dates:
        win = log_ret.loc[:md].tail(365)
        elig = list(panels_obj.mask.columns[panels_obj.mask.loc[md]])
        graph_by_month[md] = mst_communities_and_centrality(win, elig, min_obs=182)

    t09_rows: dict[pd.Timestamp, dict[str, float]] = {}
    for d in dates[::HORIZON]:
        dn = _naive(d)
        prev_months = [md for md in monthly_dates if md <= dn]
        comm_map = graph_by_month[prev_months[-1]][0] if prev_months else {}
        elig = panels_obj.mask.loc[dn] & np.isfinite(z_base.loc[dn]) & np.isfinite(vol30.loc[dn]) & vol30.loc[dn].gt(0)
        sc = z_base.loc[dn, elig]
        if len(sc) < 15:
            continue
        ordered = sc.sort_values(kind="stable")
        count = max(1, int(np.floor(len(ordered) * rule["quantile"])))
        longs = _select_with_community_quota(list(ordered.index[::-1]), count, comm_map)
        shorts = _select_with_community_quota(list(ordered.index), count, comm_map)
        close_sub = close.loc[:dn]
        if dn - dt.timedelta(days=7) in close_sub.index:
            ret7 = (close_sub.loc[dn] / close_sub.loc[dn - dt.timedelta(days=7)] - 1.0).reindex(sc.index)
        else:
            ret7 = pd.Series(np.nan, index=sc.index)
        thresh = ret7.quantile(rule["short_exclude_ret7_quantile"]) if np.isfinite(ret7).any() else np.nan
        hist_cnt = close_sub.notna().sum()
        shorts = [s for s in shorts
                  if not (np.isfinite(ret7[s]) and np.isfinite(thresh) and ret7[s] >= thresh)
                  and not (hist_cnt[s] < rule["min_listing_days"])]
        if not longs:
            continue
        v_day = vol30.loc[dn]
        w_l = quant_targets._capped_invvol(v_day.loc[longs], rule["long_gross"], rule["max_name_weight"])
        w_s = -quant_targets._capped_invvol(v_day.loc[shorts], rule["short_gross"], rule["max_name_weight"]) if shorts else pd.Series(dtype=float)
        combined = pd.concat([w_l, w_s])
        t09_rows[dn] = {str(s): round(float(val), 6) for s, val in combined.items() if round(float(val), 6) != 0.0}

    t10_rows: dict[pd.Timestamp, dict[str, float]] = {}
    for md in monthly_dates:
        cc = graph_by_month[md][1]
        if len(cc) < 15:
            t10_rows[md] = {}
            continue
        scores = (-cc).reindex(cols)  # lowest C_C (peripheral) gets highest score -> long
        tgt = fq_yaml._target_from_scores(panels_obj, scores, md)
        t10_rows[md] = tgt["weights"] if tgt.get("status") == "ok" and tgt.get("weights") else {}

    return {
        "T09_C5_mst_community_quota_overlay": fq_yaml._targets_frame(t09_rows, [_naive(d) for d in dates[::HORIZON]], cols),
        "T10_C5_mst_peripheral_ls_h30": fq_yaml._targets_frame(t10_rows, monthly_dates, cols),
    }


# ---------------------------------------------------------------------------
# Paper #6 (C6: arxiv/2305.06961.yaml) - 1h Cointegrated Copula Pairs Stat-Arb
# ---------------------------------------------------------------------------
def _eg_adf_tstat(series: np.ndarray, max_lag: int = 4) -> float:
    """No-constant ADF t-statistic with lag selected by BIC."""
    s = np.asarray(series, dtype=float)
    ds = np.diff(s)
    best_bic, best_t = math.inf, 0.0
    for p in range(max_lag + 1):
        n = len(ds) - p
        if n <= p + 5:
            continue
        y = ds[p:]
        cols = [s[p:-1]] + [ds[p - k:len(ds) - k] for k in range(1, p + 1)]
        x = np.column_stack(cols)
        beta, _, _, _ = np.linalg.lstsq(x, y, rcond=None)
        resid = y - x @ beta
        sse = float(resid @ resid)
        s2 = sse / max(1, n - x.shape[1])
        if sse <= 0 or s2 <= 0:
            continue
        bic = n * math.log(sse / n) + x.shape[1] * math.log(n)
        try:
            cov = s2 * np.linalg.inv(x.T @ x)
            se0 = math.sqrt(max(1e-18, float(cov[0, 0])))
            t_val = float(beta[0]) / se0
        except np.linalg.LinAlgError:
            continue
        if bic < best_bic:
            best_bic, best_t = bic, t_val
    return best_t


def _kss_tstat(series: np.ndarray) -> float:
    """Eq.(10) KSS nonlinear unit-root t-statistic on Delta S_t = delta * S_{t-1}^3."""
    s = np.asarray(series, dtype=float)
    y = np.diff(s)
    x = s[:-1] ** 3
    xx = float(x @ x)
    if xx <= 1e-18 or len(y) < 10:
        return 0.0
    delta = float(x @ y) / xx
    resid = y - delta * x
    s2 = float(resid @ resid) / max(1, len(y) - 1)
    se = math.sqrt(max(1e-18, s2 / xx))
    return delta / se


def _fit_marginal(values: np.ndarray) -> tuple[str, tuple[float, ...]]:
    """Select Gaussian / Student-t / Cauchy marginal by minimum AIC."""
    x = np.asarray(values, dtype=float)
    n = len(x)
    best_name, best_params, best_aic = "norm", (float(x.mean()), max(1e-6, float(x.std(ddof=1)))), math.inf
    for name, dist, n_k in (("norm", stats.norm, 2), ("cauchy", stats.cauchy, 2)):
        try:
            params = dist.fit(x)
            ll = float(np.sum(dist.logpdf(x, *params)))
            aic = 2 * n_k - 2 * ll
            if math.isfinite(aic) and aic < best_aic:
                best_name, best_params, best_aic = name, params, aic
        except Exception:
            pass
    try:
        mu0, sd0 = float(np.median(x)), max(1e-6, float(x.std(ddof=1)))
        res = optimize.minimize_scalar(
            lambda df: -float(np.sum(stats.t.logpdf(x, df, loc=mu0, scale=sd0 * math.sqrt((df - 2.0) / df)))),
            bounds=(2.3, 45.0), method="bounded", options={"maxiter": 30},
        )
        df_hat = float(res.x)
        t_params = (df_hat, mu0, sd0 * math.sqrt((df_hat - 2.0) / df_hat))
        ll = float(np.sum(stats.t.logpdf(x, *t_params)))
        aic = 2 * 3 - 2 * ll
        if math.isfinite(aic) and aic < best_aic:
            best_name, best_params, best_aic = "t", t_params, aic
    except Exception:
        pass
    return best_name, best_params


def _marginal_cdf(name: str, params: tuple[float, ...], values: np.ndarray) -> np.ndarray:
    dist = {"norm": stats.norm, "t": stats.t, "cauchy": stats.cauchy}[name]
    return np.clip(dist.cdf(values, *params), 1e-5, 1.0 - 1e-5)


def copula_logpdf_and_h(
    family: str, rot: int, params: tuple[float, ...], u1: np.ndarray, u2: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Evaluate exact copula log-density, h_{1|2} = dC/du2, and h_{2|1} = dC/du1."""
    u = np.clip(np.asarray(u1, dtype=float), 1e-5, 1.0 - 1e-5)
    v = np.clip(np.asarray(u2, dtype=float), 1e-5, 1.0 - 1e-5)
    if family == "indep":
        return np.zeros_like(u), u, v

    ut = (1.0 - u) if rot in (90, 180) else u
    vt = (1.0 - v) if rot in (180, 270) else v

    if family == "gaussian":
        rho = float(np.clip(params[0], -0.98, 0.98))
        x, y = stats.norm.ppf(ut), stats.norm.ppf(vt)
        omr = 1.0 - rho * rho
        logc = -0.5 * math.log(omr) - (rho * rho * (x * x + y * y) - 2.0 * rho * x * y) / (2.0 * omr)
        h12 = stats.norm.cdf((x - rho * y) / math.sqrt(omr))
        h21 = stats.norm.cdf((y - rho * x) / math.sqrt(omr))
    elif family == "t":
        rho = float(np.clip(params[0], -0.98, 0.98))
        nu = float(np.clip(params[1], 2.1, 60.0))
        x, y = stats.t.ppf(ut, nu), stats.t.ppf(vt, nu)
        omr = 1.0 - rho * rho
        c0 = (special.gammaln(0.5 * (nu + 2.0)) + special.gammaln(0.5 * nu)
              - 2.0 * special.gammaln(0.5 * (nu + 1.0)) - 0.5 * math.log(omr))
        quad = (x * x + y * y - 2.0 * rho * x * y) / (nu * omr)
        logc = (c0 - 0.5 * (nu + 2.0) * np.log1p(quad)
                + 0.5 * (nu + 1.0) * (np.log1p(x * x / nu) + np.log1p(y * y / nu)))
        h12 = stats.t.cdf((x - rho * y) / np.sqrt((nu + y * y) * omr / (nu + 1.0)), nu + 1.0)
        h21 = stats.t.cdf((y - rho * x) / np.sqrt((nu + x * x) * omr / (nu + 1.0)), nu + 1.0)
    elif family == "clayton":
        th = float(max(1e-3, params[0]))
        lx, ly = -np.log(ut), -np.log(vt)
        mx = np.maximum(th * lx, th * ly)
        # s = exp(mx) * (exp(th*lx - mx) + exp(th*ly - mx) - exp(-mx))
        log_s = mx + np.log(np.maximum(1e-30, np.exp(th * lx - mx) + np.exp(th * ly - mx) - np.exp(-mx)))
        logc = math.log(1.0 + th) + (th + 1.0) * (lx + ly) - (2.0 + 1.0 / th) * log_s
        h12 = np.exp((th + 1.0) * ly - (1.0 + 1.0 / th) * log_s)
        h21 = np.exp((th + 1.0) * lx - (1.0 + 1.0 / th) * log_s)
    elif family == "gumbel":
        th = float(max(1.001, params[0]))
        x = np.maximum(1e-12, -np.log(ut))
        y = np.maximum(1e-12, -np.log(vt))
        s = (x ** th + y ** th) ** (1.0 / th)
        ls = np.log(s)
        logc = (-s + (th - 1.0) * (np.log(x) + np.log(y)) - np.log(ut) - np.log(vt)
                + (1.0 - 2.0 * th) * ls + np.log(s + th - 1.0))
        h12 = np.exp(-s + (1.0 - th) * ls + (th - 1.0) * np.log(y) - np.log(vt))
        h21 = np.exp(-s + (1.0 - th) * ls + (th - 1.0) * np.log(x) - np.log(ut))
    elif family == "frank":
        th = float(params[0])
        if abs(th) < 1e-3:
            return np.zeros_like(u), ut, vt
        a = -math.expm1(-th)
        eu = -np.expm1(-th * ut)
        ev = -np.expm1(-th * vt)
        denom = np.where(np.abs(a - eu * ev) > 1e-12, a - eu * ev, 1e-12)
        num_c = th * a * np.exp(-th * (ut + vt))
        logc = np.log(np.maximum(1e-30, num_c)) - 2.0 * np.log(np.abs(denom))
        h12 = np.clip((np.exp(-th * vt) * eu) / denom, 1e-6, 1.0 - 1e-6)
        h21 = np.clip((np.exp(-th * ut) * ev) / denom, 1e-6, 1.0 - 1e-6)
    else:
        raise ValueError(f"Unknown copula family: {family}")

    if rot == 180:
        return logc, 1.0 - h12, 1.0 - h21
    if rot == 90:
        return logc, 1.0 - h12, h21
    if rot == 270:
        return logc, h12, 1.0 - h21
    return logc, h12, h21


def fit_best_copula(u1: np.ndarray, u2: np.ndarray) -> tuple[str, int, tuple[float, ...]]:
    """Select bivariate copula family + rotation maximizing AIC on formation PITs."""
    tau = float(stats.kendalltau(u1, u2).statistic)
    if not math.isfinite(tau):
        return ("indep", 0, ())
    tau = float(np.clip(tau, -0.92, 0.92))
    rho0 = math.sin(0.5 * math.pi * tau)
    best = ("indep", 0, (), 0.0)  # (family, rot, params, aic)

    def _try(fam: str, rot: int, lo: float, hi: float, k_p: int) -> None:
        nonlocal best
        res = optimize.minimize_scalar(
            lambda p: -float(np.sum(copula_logpdf_and_h(fam, rot, (p,), u1, u2)[0])),
            bounds=(lo, hi), method="bounded", options={"maxiter": 25},
        )
        ll = -float(res.fun)
        aic = 2 * k_p - 2.0 * ll
        if math.isfinite(aic) and aic < best[3]:
            best = (fam, rot, (float(res.x),), aic)

    _try("gaussian", 0, -0.97, 0.97, 1)
    _try("frank", 0, -24.0, 24.0, 1)
    if tau >= 0:
        for rot in (0, 180):
            _try("clayton", rot, 1e-3, 20.0, 1)
            _try("gumbel", rot, 1.005, 15.0, 1)
    else:
        for rot in (90, 270):
            _try("clayton", rot, 1e-3, 20.0, 1)
            _try("gumbel", rot, 1.005, 15.0, 1)

    # Student-t fixed rho0 + df profile optimization
    try:
        res_t = optimize.minimize_scalar(
            lambda nu: -float(np.sum(copula_logpdf_and_h("t", 0, (rho0, nu), u1, u2)[0])),
            bounds=(2.5, 40.0), method="bounded", options={"maxiter": 20},
        )
        aic_t = 4.0 + 2.0 * float(res_t.fun)
        if math.isfinite(aic_t) and aic_t < best[3]:
            best = ("t", 0, (rho0, float(res_t.x)), aic_t)
    except Exception:
        pass
    return best[0], best[1], best[2]


def _validate_1h_frames(frames: dict[str, pd.DataFrame], max_end_ts: pd.Timestamp) -> None:
    """Ensure cached or fetched 1h OHLCV frames preserve exact hourly UTC cadence and zero leakage."""
    if not frames:
        raise ValueError("1h frames dictionary must be non-empty")
    for sym, frame in frames.items():
        if frame.empty:
            raise ValueError(f"{sym}: 1h frame is empty")
        if not frame.index.is_unique:
            raise ValueError(f"{sym}: 1h index contains duplicate timestamps")
        if not bool((frame.index.minute == 0).all() and (frame.index.second == 0).all()):
            raise ValueError(f"{sym}: 1h timestamps must lie on top-of-hour boundaries")
        if len(frame.index) >= 2:
            diffs = frame.index.to_series().diff().dropna()
            if diffs.median() != pd.Timedelta(hours=1):
                raise ValueError(f"{sym}: median 1h step is {diffs.median()}, expected 1h")
        if frame.index.max() > max_end_ts:
            raise ValueError(f"{sym}: 1h max bar {frame.index.max()} exceeds {max_end_ts}")


def load_or_fetch_nas_1h_train_frames(
    symbols: tuple[str, ...] = TOP20_PRETRAIN_1H, *, cache_path: Path | None = None,
    start: str = BAR_1H_WARMUP_START, end: str = BAR_1H_MAX_END,
) -> dict[str, pd.DataFrame]:
    """Fetch strictly <= BAR_1H_MAX_END Binance UM 1h OHLCV frames via nas_klines and cache."""
    max_end_ts = pd.Timestamp(end + " 23:59:59", tz="UTC")
    if cache_path is not None and cache_path.is_file():
        try:
            with gzip.open(cache_path, "rb") as fh:
                frames = pickle.load(fh)
            _validate_1h_frames(frames, max_end_ts)
            return frames
        except (OSError, EOFError, pickle.PickleError, ValueError):
            pass

    cfg = nas_klines.load_config(timeout=60.0)
    end_ms = int(max_end_ts.timestamp() * 1000)
    frames: dict[str, pd.DataFrame] = {}
    with nas_klines.ReadOnlyMysqlClient(cfg) as cli:
        for sym in symbols:
            rows = nas_klines.fetch_crypto_bars(
                sym, interval="1h", start=start, end=end_ms,
                market="binance_um", closed_only=True,
                now_ms=end_ms + 3_600_000, fmt="market_cache", client=cli,
            )
            if not rows:
                continue
            df = pd.DataFrame(
                [r[:6] for r in rows],
                columns=["open_ms", "open", "high", "low", "close", "volume"],
            )
            df["date"] = pd.to_datetime(df["open_ms"].astype("int64"), unit="ms", utc=True)
            df = df.drop(columns=["open_ms"]).set_index("date").sort_index()
            df = df.loc[:max_end_ts].astype(float)
            if not df.empty:
                frames[sym] = df
    _validate_1h_frames(frames, max_end_ts)
    if cache_path is not None and frames:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(cache_path, "wb") as fh:
            pickle.dump(frames, fh)
    return frames


def build_c6_1h_targets(
    frames_1h: dict[str, pd.DataFrame],
    train_dates: list[pd.Timestamp],
    *,
    method: str = "eg",
    alpha1: float = 0.10,
    alpha2: float = 0.10,
    formation_hours: int = 504,
    trading_hours: int = 168,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Build strictly causal 1h copula pairs targets (Paper #6) using EG or KSS cointegration."""
    if "BTCUSDT" not in frames_1h:
        raise ValueError("BTCUSDT 1h frame required for C6")
    closes = pd.DataFrame({s: f["close"] for s, f in frames_1h.items()}).sort_index()
    if not closes.index.is_unique:
        raise ValueError("C6 1h close matrix index must have unique timestamps")
    alt_syms = [s for s in sorted(closes.columns) if s != "BTCUSDT"]
    start_ts = _utc(train_dates[0])
    end_ts = _utc(train_dates[-1]) + dt.timedelta(hours=23)
    all_hours = closes.loc[start_ts:end_ts].index
    if len(all_hours) < trading_hours:
        raise ValueError("Insufficient 1h bars inside train window")
    if (all_hours[1] - all_hours[0]) != pd.Timedelta(hours=1):
        raise ValueError(f"Expected 1h bar step, got {all_hours[1] - all_hours[0]}")

    rows: dict[pd.Timestamp, dict[str, float]] = {}
    active_weeks = 0
    total_weeks = 0
    week_starts = all_hours[::trading_hours]
    cols = sorted(closes.columns)

    for w_start in week_starts:
        total_weeks += 1
        form_mask = (closes.index < w_start) & (closes.index >= w_start - dt.timedelta(hours=formation_hours))
        trade_mask = (closes.index >= w_start) & (closes.index < w_start + dt.timedelta(hours=trading_hours))
        trade_mask &= closes.index <= end_ts
        form_df = closes.loc[form_mask].dropna(how="any")
        trade_df = closes.loc[trade_mask]
        if len(form_df) < formation_hours // 2 or trade_df.empty:
            continue
        btc_f = form_df["BTCUSDT"].to_numpy(dtype=float)

        passed: list[tuple[float, str, float, np.ndarray]] = []
        for sym in alt_syms:
            p_f = form_df[sym].to_numpy(dtype=float)
            denom = float(p_f @ p_f)
            if denom <= 0:
                continue
            beta = float(btc_f @ p_f) / denom
            if beta <= 0 or not math.isfinite(beta):
                continue
            spread = btc_f - beta * p_f
            ok = (_eg_adf_tstat(spread) < -3.04) if method == "eg" else (_kss_tstat(spread) < -1.92)
            if ok:
                tau = float(stats.kendalltau(btc_f, p_f).statistic)
                if math.isfinite(tau):
                    passed.append((tau, sym, beta, spread))
        if len(passed) < 2:
            for ts in trade_df.index:
                rows[ts] = {}
            continue

        passed.sort(key=lambda x: x[0], reverse=True)
        (_, s1, b1, sp1), (_, s2, b2, sp2) = passed[0], passed[1]
        m1 = _fit_marginal(sp1)
        m2 = _fit_marginal(sp2)
        u1_f = _marginal_cdf(*m1, sp1)
        u2_f = _marginal_cdf(*m2, sp2)
        fam, rot, cparams = fit_best_copula(u1_f, u2_f)

        btc_t = trade_df["BTCUSDT"].to_numpy(dtype=float)
        p1_t = trade_df[s1].to_numpy(dtype=float)
        p2_t = trade_df[s2].to_numpy(dtype=float)
        u1_t = _marginal_cdf(*m1, btc_t - b1 * p1_t)
        u2_t = _marginal_cdf(*m2, btc_t - b2 * p2_t)
        _, h12_t, h21_t = copula_logpdf_and_h(fam, rot, cparams, u1_t, u2_t)

        active_weeks += 1
        pos = 0
        last_idx = len(trade_df) - 1
        for k, ts in enumerate(trade_df.index):
            h12, h21 = float(h12_t[k]), float(h21_t[k])
            if k == last_idx:
                pos = 0
            elif pos == 0:
                if h12 < alpha1 and h21 > 1.0 - alpha1:
                    pos = 1
                elif h12 > 1.0 - alpha1 and h21 < alpha1:
                    pos = -1
            else:
                if abs(h12 - 0.5) < alpha2 and abs(h21 - 0.5) < alpha2:
                    pos = 0

            if pos == 0:
                rows[ts] = {}
            else:
                n1 = abs(b1 * float(p1_t[k]))
                n2 = abs(b2 * float(p2_t[k]))
                tot = n1 + n2
                if tot <= 0:
                    rows[ts] = {}
                else:
                    # pos=+1 => long S^1, short S^2 => long P^2, short P^1 so BTCUSDT cancels
                    rows[ts] = {
                        s1: round(-pos * n1 / tot, 6),
                        s2: round(pos * n2 / tot, 6),
                    }

    tgt_df = pd.DataFrame.from_dict(rows, orient="index", dtype=float).reindex(index=all_hours, columns=cols).fillna(0.0)
    return tgt_df.sort_index(), {"method": method, "total_weeks": total_weeks, "active_weeks": active_weeks}


def run_screen(
    *,
    panels_obj: panel.Panels | None = None,
    factors: list[dict[str, Any]] | None = None,
    frames_1h: dict[str, pd.DataFrame] | None = None,
    cache_dir: Path = DEFAULT_OUT_DIR,
) -> dict[str, Any]:
    """Run strictly zero-leakage train-only backtests for B_S20 and T01..T12."""
    t0 = time.monotonic()
    raw_panels = panels_obj if panels_obj is not None else panel.load_panels("crypto", tier="all")
    train_panels = truncate_panels_to_train(raw_panels, MAX_BAR_DATE)
    del raw_panels
    assert train_panels.mask.index.max() <= pd.Timestamp(MAX_BAR_DATE)

    train_dates = [
        d for d in train_panels.mask.index
        if pd.Timestamp(TRAIN_START) <= d <= pd.Timestamp(TRAIN_END)
    ]
    if len(train_dates) < 30:
        raise ValueError(f"Insufficient train dates: {len(train_dates)}")

    frozen_factors = factors if factors is not None else load_current_frozen_factors()
    frames = fq_yaml.frames_from_panels(train_panels)
    carry = ltw._build_crypto_carry(train_panels)
    z_base = ensemble.ensemble_scores(frozen_factors, train_panels)
    cols = sorted(frames)

    print(f"[train-screen] Loaded {len(train_dates)} train dates ({train_dates[0].date()}..{train_dates[-1].date()}), "
          f"panel max_bar={train_panels.mask.index.max().date()}", file=sys.stderr, flush=True)

    # Baseline B_S20 + ALL4_minus_vol_adaptive reference
    base_daily = fq_yaml.build_daily_targets(train_panels, z_base, train_dates)
    tgt_base = fq_yaml._anchor_targets(base_daily, train_dates, cols)
    bt_base = _run_daily(frames, tgt_base, train_dates, carry, stop_pct=STOP_PCT)
    r_base = _daily_returns(bt_base)

    regimes = squeeze.compute_btc_regimes(frames["BTCUSDT"])
    vol30, atr14 = squeeze.precompute_causal_vol_atr(frames)
    all4_daily = fq_yaml.build_daily_targets(train_panels, z_base, train_dates, regimes=regimes)
    tgt_all4 = fq_yaml._anchor_targets(all4_daily, train_dates, cols)
    overlay_all4 = nt_engine.PortfolioRiskOverlay(
        long_stop_pct=STOP_PCT, short_stop_pct=STOP_PCT, horizon=HORIZON,
        vol_adaptive_stop=False, drawdown_scale=True, rolling_exit=True,
        daily_pct={d.date(): w for d, w in all4_daily["pct"].items()},
        daily_targets={d.date(): w for d, w in all4_daily["weights"].items()},
        daily_excluded={d.date(): w for d, w in all4_daily["excluded"].items()},
        vol30={}, atr14={},
    )
    bt_all4 = _run_daily(frames, tgt_all4, train_dates, carry, risk_overlay=overlay_all4)
    r_all4 = _daily_returns(bt_all4)

    trials: dict[str, dict[str, Any]] = {}

    def _record_daily(name: str, paper: str, target_df: pd.DataFrame, *, eval_dates: list[pd.Timestamp] = train_dates,
                      ref_r: pd.Series = r_base, init_cap: float = INITIAL_CAPITAL,
                      stop_pct: float | None = STOP_PCT, is_sleeve: bool = False, extra: dict[str, Any] | None = None) -> None:
        bt = _run_daily(frames, target_df, eval_dates, carry, stop_pct=stop_pct)
        r = _daily_returns(bt)
        entry = {
            "paper": paper,
            "kind": "standalone_sleeve" if is_sleeve else "overlay_or_blend",
            "metrics": _summarize_daily_bt(bt, eval_dates, bt["start_cap"]),
            "vs_B_S20": _paired_vs_base(r, ref_r, is_sleeve=is_sleeve),
        }
        if extra:
            entry["meta"] = extra
        trials[name] = entry
        print(f"[train-screen] {name}: ret={entry['metrics']['total_return']:+.2%} "
              f"SR={entry['metrics']['sharpe']:+.3f} MaxDD={entry['metrics']['max_drawdown']:.2%} "
              f"zw={entry['vs_B_S20']['z_week']}", file=sys.stderr, flush=True)

    # C1 (ssrn/7115459.yaml): T01, T02, T03
    m_mult = compute_c1_market_multiplier(train_panels)
    t01_rows = {dn: {s: round(w * float(m_mult.loc[dn]), 6) for s, w in base_daily["weights"][dn].items()}
                for dn in (_naive(d) for d in train_dates[::HORIZON]) if dn in base_daily["weights"]}
    tgt_t01 = fq_yaml._targets_frame(t01_rows, [_naive(d) for d in train_dates[::HORIZON]], cols)
    _record_daily("T01_C1_crash_halving_overlay", "ssrn/7115459.yaml", tgt_t01,
                  extra={"halved_rebal_days": int((m_mult.loc[[_naive(d) for d in train_dates[::HORIZON]]] < 1.0).sum())})
    _record_daily("T02_C1_tsmom30_all", "ssrn/7115459.yaml",
                  build_c1_tsmom_targets(train_panels, m_mult, train_dates), is_sleeve=True)
    _record_daily("T03_C1_tsmom30_majors7", "ssrn/7115459.yaml",
                  build_c1_tsmom_targets(train_panels, m_mult, train_dates, universe_filter=set(MAJORS7)), is_sleeve=True)

    # C2 (arxiv/2303.02613.yaml): T04 (first 365d calibration, remainder OOS-within-train)
    calib_len = min(365, len(train_dates) // 2)
    calib_dates = train_dates[:calib_len]
    test_dates_c2 = train_dates[calib_len:]
    x_calib = r_base.loc[_utc(calib_dates[0]):_utc(calib_dates[-1])].to_numpy()
    c2_calib = calibrate_dd_modulation_gamma(x_calib, n_steps=len(x_calib))
    sub_b_rows = {_naive(d): base_daily["weights"][_naive(d)]
                  for d in train_dates[::HORIZON] if _naive(d) >= _naive(test_dates_c2[0]) and _naive(d) in base_daily["weights"]}
    tgt_b_c2 = fq_yaml._targets_frame(sub_b_rows, sorted(sub_b_rows), cols)
    bt_b_c2 = _run_daily(frames, tgt_b_c2, test_dates_c2, carry, stop_pct=STOP_PCT)
    r_b_c2 = _daily_returns(bt_b_c2)
    tgt_t04, t04_meta = build_c2_dd_mod_targets(
        base_daily["weights"], r_b_c2, test_dates_c2, cols, gamma_star=c2_calib["gamma_star"])
    t04_meta.update(c2_calib)
    t04_meta["base_subwindow"] = _summarize_daily_bt(bt_b_c2, test_dates_c2, bt_b_c2["start_cap"])
    _record_daily("T04_C2_dd_modulation_overlay", "arxiv/2303.02613.yaml", tgt_t04,
                  eval_dates=test_dates_c2, ref_r=r_b_c2, extra=t04_meta)

    # C3 (arxiv/1904.00890.yaml): T05, T06, T07
    c3_tgts = build_c3_targets(train_panels, z_base, train_dates)
    _record_daily("T05_C3_amihud_cond_blend_h3", "arxiv/1904.00890.yaml", c3_tgts["T05_C3_amihud_cond_blend_h3"])
    _record_daily("T06_C3_umd_liquid_h14", "arxiv/1904.00890.yaml", c3_tgts["T06_C3_umd_liquid_h14"], is_sleeve=True)
    _record_daily("T07_C3_iml_losers_h14", "arxiv/1904.00890.yaml", c3_tgts["T07_C3_iml_losers_h14"], is_sleeve=True)

    # C4 (arxiv/2604.00415.yaml): T08
    tgt_t08 = build_c4_dlp_smpc_targets(train_panels, train_dates)
    _record_daily("T08_C4_dlp_smpc_btc_eth", "arxiv/2604.00415.yaml", tgt_t08, stop_pct=None, is_sleeve=True)

    # C5 (arxiv/2408.11739.yaml): T09, T10
    c5_tgts = build_c5_targets(train_panels, z_base, train_dates)
    _record_daily("T09_C5_mst_community_quota_overlay", "arxiv/2408.11739.yaml", c5_tgts["T09_C5_mst_community_quota_overlay"])
    _record_daily("T10_C5_mst_peripheral_ls_h30", "arxiv/2408.11739.yaml", c5_tgts["T10_C5_mst_peripheral_ls_h30"], is_sleeve=True)

    # C6 (arxiv/2305.06961.yaml): T11, T12 (1h Binance UM inside nt_engine)
    f1h = frames_1h if frames_1h is not None else load_or_fetch_nas_1h_train_frames(
        cache_path=(cache_dir / NAS_1H_CACHE_NAME if cache_dir else None),
    )
    end_1h_cap = pd.Timestamp(MAX_BAR_DATE + " 23:59:59", tz="UTC")
    f1h_trim = {s: f.loc[:end_1h_cap] for s, f in f1h.items()}
    s_1h = _utc(train_dates[0])
    e_1h = _utc(train_dates[-1]) + dt.timedelta(hours=23)
    nt_start_1h = s_1h - dt.timedelta(days=2)
    f1h_nt = {s: f.loc[nt_start_1h:end_1h_cap] for s, f in f1h_trim.items() if not f.loc[nt_start_1h:end_1h_cap].empty}
    with nt_engine.PortfolioEngineSession(
        f1h_nt, market="crypto", bar_interval="1h", initial_capital=INITIAL_CAPITAL,
        execution="next_open", commission=COMMISSION, slippage=SLIPPAGE, carry=carry,
    ) as sess1h:
        for tname, method in (("T11_C6_copula_1h_eg", "eg"), ("T12_C6_copula_1h_kss", "kss")):
            tgt1h, c6_meta = build_c6_1h_targets(f1h_trim, train_dates, method=method)
            bt1h = sess1h.run(tgt1h, risk_overlay=None, compute_full_metrics=True)
            eq_full = bt1h["equity"]
            eq_eval = eq_full.loc[s_1h:e_1h]
            prior_1h = eq_full.loc[eq_full.index < s_1h]
            start_cap_1h = float(prior_1h.iloc[-1]) if len(prior_1h) else INITIAL_CAPITAL
            eq_daily = eq_eval.resample("1D").last().dropna()
            eq_daily.index = eq_daily.index.tz_convert("UTC").normalize()
            r_1h_daily = eq_daily.pct_change(fill_method=None).dropna()
            m_d = nt_engine.compute_metrics(eq_daily, periods_per_year=365, initial_capital=start_cap_1h)
            metrics_1h = {
                "n_hours": int(len(eq_eval)),
                "n_days": int(len(r_1h_daily)),
                "total_return": round(float(m_d["total_return"]), 4),
                "sharpe": round(float(m_d["sharpe"]), 3),
                "sortino": round(float(m_d["sortino"]), 3),
                "max_drawdown": round(float(m_d["max_drawdown"]), 4),
                "calmar": round(float(m_d["calmar"]), 3),
                "sharpe_hourly": round(float(bt1h["metrics"]["sharpe"]), 3),
                "fills": int(bt1h["fill_count"]),
                "commission": round(float(bt1h["commission"]), 2),
                "funding": round(float(bt1h.get("carry", {}).get("funding_paid", 0.0)), 2),
                "turnover": round(float(bt1h["turnover"]), 2),
            }
            paired_1h = _paired_vs_base(r_1h_daily, r_base, is_sleeve=True)
            trials[tname] = {
                "paper": "arxiv/2305.06961.yaml",
                "kind": "standalone_sleeve",
                "metrics": metrics_1h,
                "vs_B_S20": paired_1h,
                "meta": c6_meta,
            }
            print(f"[train-screen] {tname}: ret={metrics_1h['total_return']:+.2%} "
                  f"SR={metrics_1h['sharpe']:+.3f} MaxDD={metrics_1h['max_drawdown']:.2%} "
                  f"blendSR={paired_1h['blend_50_50_sharpe']:+.3f} zw={paired_1h['z_week']}",
                  file=sys.stderr, flush=True)

    return {
        "stage": "Phase_B1_train_only_screen",
        "zero_leakage_guard": {
            "train_start": str(train_dates[0].date()),
            "train_end": str(train_dates[-1].date()),
            "n_train_dates": int(len(train_dates)),
            "daily_panel_max_bar": str(train_panels.mask.index.max().date()),
            "1h_max_bar": str(max(f.index.max() for f in f1h_trim.values())),
            "val_or_holdout_touched": False,
        },
        "engine": f"nautilus_trader {nt_engine.nt_version()}",
        "factor_ids": [f["id"] for f in frozen_factors],
        "artifact_sha256": ARTIFACT_SHA256_20261127,
        "elapsed_sec": round(time.monotonic() - t0, 2),
        "baseline_B_S20": _summarize_daily_bt(bt_base, train_dates, bt_base["start_cap"]),
        "ref_ALL4_minus_vol_adaptive": {
            "metrics": _summarize_daily_bt(bt_all4, train_dates, bt_all4["start_cap"]),
            "vs_B_S20": _paired_vs_base(r_all4, r_base, is_sleeve=False),
        },
        "trials": trials,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args(argv)
    result = run_screen(cache_dir=args.cache_dir)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
