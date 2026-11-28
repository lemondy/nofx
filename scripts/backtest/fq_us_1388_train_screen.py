"""Strictly pre-D3 (<= 2012-10-31) zero-leakage bulk screening for 1,388 YAML audit winners.

Executes strictly through ``scripts/backtest/nt_engine.py`` (NautilusTrader 1.222.0
+ QuantStats 0.0.86) with US ``next_open`` execution, 10 bps one-way commission,
and ``CarryConfig(market="us", us_short_borrow_annual=0.005, us_margin_finance_annual=0.05)``.

Zero D1/D2/D3 datasets are loaded or touched during screening.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import datetime as dt
import gzip
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import norm

from scripts.backtest import (
    fq_us_momentum_study as s1,
    fq_us_stop_exit_study as stop_exit,
    fq_us_volscale_study as vs,
    nt_engine,
)
from scripts.factor_mining.quant_targets import _capped_invvol

REPO = Path(__file__).resolve().parents[2]
PRE_D3_MAX_DATE = "2012-10-31"
PRE_D3_CACHE = Path(
    "/Volumes/homes/liz/nofx_data/backtest_runs/2026-11-28-us-1388-train-screen/pre_d3_us_daily_1998_20121031.json.gz"
)
OUT_DIR = Path("/Volumes/homes/liz/nofx_data/backtest_runs/2026-11-28-us-1388-train-screen")

ETFS = frozenset(
    {
        "SPY",
        "QQQ",
        "IWM",
        "TLT",
        "GLD",
        "EEM",
        "VTI",
        "XLF",
        "XLK",
        "XLE",
        "XLI",
        "XLP",
        "XLU",
        "LQD",
        "HYG",
        "TQQQ",
    }
)
EQUITY_ETFS = ("SPY", "QQQ", "IWM", "XLF", "XLK", "XLE", "XLI", "XLP", "XLU")
MULTI_ASSET_ETFS = ("SPY", "QQQ", "IWM", "TLT", "LQD", "GLD", "EEM", "XLF", "XLK", "XLE", "HYG")

INITIAL_CAPITAL = 100_000.0
COMMISSION = 0.0010
SLIPPAGE = 0.0
US_CARRY = nt_engine.CarryConfig(
    market="us",
    us_short_borrow_annual=0.005,
    us_margin_finance_annual=0.05,
)


def load_pre_d3_frames(cache_path: Path = PRE_D3_CACHE) -> tuple[dict[str, pd.DataFrame], list[str], list[str], pd.DatetimeIndex]:
    """Load strictly pre-D3 (<= 2012-10-31) cached US OHLCV bars and enforce leakage guard."""
    if not cache_path.is_file():
        raise FileNotFoundError(f"Pre-D3 cache not found: {cache_path}")
    with gzip.open(cache_path, "rt", encoding="utf-8") as fh:
        raw: dict[str, list[list[Any]]] = json.load(fh)

    frames: dict[str, pd.DataFrame] = {}
    for sym, rows in sorted(raw.items()):
        if not rows:
            continue
        df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume", "vwap"])
        df["date"] = pd.to_datetime(df["date"])
        df = df.set_index("date").sort_index()
        max_dt = str(df.index[-1].date())
        if max_dt > PRE_D3_MAX_DATE:
            raise ValueError(f"Zero-leakage violation in {sym}: max_date={max_dt} > {PRE_D3_MAX_DATE}")
        for col in ("open", "high", "low", "close", "volume", "vwap"):
            df[col] = df[col].astype(float)
        df = df.loc[s1.valid_rows(df)]
        if not df.empty:
            frames[sym] = df

    if "SPY" not in frames:
        raise ValueError("Missing SPY in pre-D3 cache")
    stock_universe = sorted(s for s in frames if s not in ETFS)
    etf_universe = sorted(s for s in frames if s in ETFS)
    calendar = frames["SPY"].index
    return frames, stock_universe, etf_universe, calendar


def _clean_ret_matrix(rets_df: pd.DataFrame, syms: list[str], end_loc: int, lookback: int, min_obs: int) -> tuple[list[str], np.ndarray]:
    """Return active symbols and clean zero-filled trailing return matrix for covariance estimation."""
    start_loc = max(0, end_loc - lookback + 1)
    sub = rets_df.iloc[start_loc : end_loc + 1][syms]
    valid_counts = sub.notna().sum(axis=0)
    keep = [s for s in syms if int(valid_counts[s]) >= min_obs and float(sub[s].dropna().std(ddof=1)) > 1e-10]
    if not keep:
        return [], np.empty((0, 0), dtype=float)
    mat = sub[keep].dropna(how="any")
    if len(mat) < min_obs:
        # Mean-impute isolated missing days only when symbol passed min_obs individually
        filled = sub[keep].apply(lambda col: col.fillna(col.mean()), axis=0)
        return keep, filled.to_numpy(dtype=float)
    return keep, mat.to_numpy(dtype=float)


def ledoit_wolf_cov(x: np.ndarray) -> np.ndarray:
    """Analytical Ledoit-Wolf shrinkage toward scaled identity covariance."""
    t_len, n_dim = x.shape
    if t_len <= 2 or n_dim == 0:
        return np.eye(n_dim, dtype=float) * 1e-4
    xc = x - x.mean(axis=0, keepdims=True)
    sample = (xc.T @ xc) / float(t_len)
    mu = np.trace(sample) / float(n_dim)
    delta2 = float(np.sum((sample - mu * np.eye(n_dim)) ** 2)) / float(n_dim)
    if delta2 <= 1e-16:
        return np.eye(n_dim, dtype=float) * max(mu, 1e-6)
    x2 = xc * xc
    phi_mat = (x2.T @ x2) / float(t_len) - sample * sample
    beta_raw = float(np.sum(phi_mat)) / (float(n_dim) * float(t_len))
    beta = min(max(beta_raw, 0.0), delta2)
    shrink = beta / delta2
    cov = shrink * (mu * np.eye(n_dim)) + (1.0 - shrink) * sample
    cov = 0.5 * (cov + cov.T) + np.eye(n_dim) * 1e-8
    return cov


def project_simplex_capped(weights: np.ndarray, target_sum: float = 1.0, max_w: float = 0.10) -> np.ndarray:
    """Project non-negative weights onto sum(w) = target_sum with 0 <= w_i <= max_w."""
    n = len(weights)
    if n == 0:
        return weights
    eff_cap = max(max_w, target_sum / float(n) + 1e-9)
    w = np.maximum(weights.astype(float), 0.0)
    s = float(w.sum())
    w = (w / s * target_sum) if s > 1e-12 else np.full(n, target_sum / float(n))
    for _ in range(25):
        over = w > eff_cap + 1e-10
        if not over.any():
            break
        w[over] = eff_cap
        free = ~over
        rem = target_sum - float(w[over].sum())
        if rem <= 1e-12 or not free.any():
            break
        free_sum = float(w[free].sum())
        if free_sum > 1e-12:
            w[free] = w[free] * (rem / free_sum)
        else:
            w[free] = rem / float(free.sum())
    return np.maximum(w, 0.0)


def solve_drvol0_weights(
    ret_mat: np.ndarray,
    *,
    gross_sum: float = 0.5,
    max_w: float = 0.10,
) -> np.ndarray:
    """Schaible Maximum Diversification Ratio DRvol0 portfolio (arxiv/2312.09707 Eq.10)."""
    n = ret_mat.shape[1]
    if n == 0:
        return np.array([], dtype=float)
    if n == 1:
        return np.array([gross_sum], dtype=float)
    cov = ledoit_wolf_cov(ret_mat) * 252.0
    sigmas = np.sqrt(np.maximum(np.diag(cov), 1e-10))

    def obj(y: np.ndarray) -> float:
        return float(y @ cov @ y)

    def grad(y: np.ndarray) -> np.ndarray:
        return 2.0 * (cov @ y)

    y0 = (1.0 / sigmas) / float(np.sum((1.0 / sigmas) * sigmas))  # sum y_i sigma_i = 1
    cons = ({"type": "eq", "fun": lambda y: float(sigmas @ y) - 1.0, "jac": lambda y: sigmas},)
    bounds = [(0.0, None)] * n
    res = minimize(obj, y0, jac=grad, method="SLSQP", bounds=bounds, constraints=cons, options={"maxiter": 200, "ftol": 1e-9})
    y_opt = res.x if res.success and np.isfinite(res.x).all() and float(res.x.sum()) > 1e-10 else y0
    y_opt = np.maximum(y_opt, 0.0)
    raw_w = y_opt / float(y_opt.sum())
    return project_simplex_capped(raw_w * gross_sum, target_sum=gross_sum, max_w=min(max_w, gross_sum))


def solve_rbmv_weights(
    ret_mat: np.ndarray,
    *,
    alpha: float = 0.5,
    gross_sum: float = 0.5,
    max_w: float = 0.10,
    is_short_leg: bool = False,
) -> np.ndarray:
    """Risk-Budgeted Mean-Variance (ssrn/7672259 Eq.12) with RP/MV feasibility fallback."""
    n = ret_mat.shape[1]
    if n == 0:
        return np.array([], dtype=float)
    if n == 1:
        return np.array([gross_sum], dtype=float)
    mu_vec = ret_mat.mean(axis=0) * 252.0
    if is_short_leg:
        mu_vec = -mu_vec
    cov = ledoit_wolf_cov(ret_mat) * 252.0
    eff_cap = max(max_w / gross_sum, 1.0 / float(n) + 1e-6)
    inv_v = 1.0 / np.sqrt(np.maximum(np.diag(cov), 1e-10))
    w_init = project_simplex_capped(inv_v / float(inv_v.sum()), target_sum=1.0, max_w=eff_cap)

    # 1. Equal Risk Parity via log-barrier convex form: min sqrt(x^T Sigma x) s.t. (1/n)*sum log(x) >= 0
    x0 = np.maximum(w_init * float(n), 1e-4)

    def rp_obj(x: np.ndarray) -> float:
        return float(math.sqrt(max(float(x @ cov @ x), 1e-12)))

    res_rp = minimize(
        rp_obj,
        x0,
        method="SLSQP",
        bounds=[(1e-5, None)] * n,
        constraints=({"type": "ineq", "fun": lambda x: float(np.mean(np.log(np.maximum(x, 1e-12))))},),
        options={"maxiter": 180, "ftol": 1e-8},
    )
    if res_rp.success and np.isfinite(res_rp.x).all() and float(res_rp.x.sum()) > 1e-10:
        w_rp = project_simplex_capped(np.maximum(res_rp.x, 0.0) / float(res_rp.x.sum()), target_sum=1.0, max_w=eff_cap)
    else:
        w_rp = w_init

    # 2. MinVol -> sigma_max -> Constrained MV
    res_minv = minimize(
        lambda w: float(w @ cov @ w),
        w_rp,
        method="SLSQP",
        bounds=[(0.0, eff_cap)] * n,
        constraints=({"type": "eq", "fun": lambda w: float(w.sum()) - 1.0},),
        options={"maxiter": 120},
    )
    w_minv = project_simplex_capped(res_minv.x, 1.0, eff_cap) if res_minv.success else w_rp
    sigma_minv = float(math.sqrt(max(float(w_minv @ cov @ w_minv), 1e-10)))
    sigma_max = max(0.20, sigma_minv + 0.02)

    res_mv = minimize(
        lambda w: -float(mu_vec @ w),
        w_minv,
        method="SLSQP",
        bounds=[(0.0, eff_cap)] * n,
        constraints=(
            {"type": "eq", "fun": lambda w: float(w.sum()) - 1.0},
            {"type": "ineq", "fun": lambda w: sigma_max - float(math.sqrt(max(float(w @ cov @ w), 1e-12)))},
        ),
        options={"maxiter": 120},
    )
    w_mv = project_simplex_capped(res_mv.x, 1.0, eff_cap) if res_mv.success else w_minv
    mu_min = alpha * float(mu_vec @ w_mv) + (1.0 - alpha) * float(mu_vec @ w_rp)

    # 3. RBMV solve over simplex with cap, using log-barrier ERC + return floor + vol cap
    def rbmv_obj(w: np.ndarray) -> float:
        vol = float(math.sqrt(max(float(w @ cov @ w), 1e-12)))
        barrier = -1e-3 * float(np.mean(np.log(np.maximum(w, 1e-10))))
        return vol + barrier

    res_rbmv = minimize(
        rbmv_obj,
        w_rp,
        method="SLSQP",
        bounds=[(1e-5, eff_cap)] * n,
        constraints=(
            {"type": "eq", "fun": lambda w: float(w.sum()) - 1.0},
            {"type": "ineq", "fun": lambda w: float(mu_vec @ w) - mu_min},
            {"type": "ineq", "fun": lambda w: sigma_max - float(math.sqrt(max(float(w @ cov @ w), 1e-12)))},
        ),
        options={"maxiter": 160, "ftol": 1e-7},
    )
    w_final = project_simplex_capped(res_rbmv.x, 1.0, eff_cap) if res_rbmv.success else w_rp
    return w_final * gross_sum


def solve_simple_markowitz_etf(
    ret_mat: np.ndarray,
    prev_w: np.ndarray,
    *,
    w_tgt: np.ndarray,
    sigma_tgt: float = 0.07,
    cost_s: float = 0.0005,
) -> np.ndarray:
    """Pure-OHLCV Simple Markowitz (arxiv/2609.07946 Eq.2-3): 252d EWMA + 11d Cov + L1 trust region + cost."""
    n = ret_mat.shape[1]
    if ret_mat.shape[0] < 252 or n == 0:
        return np.zeros(n, dtype=float)
    beta_ewma = math.exp(-math.log(2.0) / 252.0)
    t_len = ret_mat.shape[0]
    exponents = np.arange(t_len - 1, -1, -1, dtype=float)
    raw_decay = np.power(beta_ewma, exponents)
    weights_ewma = raw_decay / float(raw_decay.sum())
    alpha_t = 21.0 * (weights_ewma @ ret_mat)

    r_11 = ret_mat[-11:, :]
    cov_11 = np.cov(r_11, rowvar=False, ddof=1) * 252.0
    if cov_11.ndim == 0:
        cov_11 = np.array([[float(cov_11)]], dtype=float)
    cov_11 = 0.5 * (cov_11 + cov_11.T) + np.eye(n) * 1e-9

    def obj(w: np.ndarray) -> float:
        # Smooth Huber-like L1 turnover penalty for numerical stability
        diff = w - prev_w
        l1_to = float(np.sum(np.sqrt(diff * diff + 1e-10)))
        return -float(alpha_t @ w) + 0.5 * cost_s * l1_to

    w0 = np.minimum(prev_w.copy(), 1.0 / max(n, 1))
    if float(w0.sum()) <= 1e-8:
        w0 = 0.5 * w_tgt.copy()

    def _vol_con(w: np.ndarray) -> float:
        return sigma_tgt - float(math.sqrt(max(float(w @ cov_11 @ w), 1e-12)))

    def _tr_con(w: np.ndarray) -> float:
        s_w = float(w.sum())
        diff = w - s_w * w_tgt
        return s_w - float(np.sum(np.sqrt(diff * diff + 1e-10)))

    res = minimize(
        obj,
        w0,
        method="SLSQP",
        bounds=[(0.0, 1.0)] * n,
        constraints=(
            {"type": "ineq", "fun": lambda w: 1.0 - float(w.sum())},
            {"type": "ineq", "fun": _vol_con},
            {"type": "ineq", "fun": _tr_con},
        ),
        options={"maxiter": 200, "ftol": 1e-8},
    )
    if res.success and np.isfinite(res.x).all():
        w_sol = np.clip(res.x, 0.0, 1.0)
        tot = float(w_sol.sum())
        if tot > 1.0:
            w_sol = w_sol / tot
        return w_sol
    # Fallback to 50/30/20 VC
    port_vol = float(math.sqrt(max(float(w_tgt @ cov_11 @ w_tgt), 1e-12)))
    scale = min(1.0, sigma_tgt / port_vol)
    return w_tgt * scale


def compute_decay_linear_df(df: pd.DataFrame, window: int) -> pd.DataFrame:
    """Strictly causal linear decay weighting sum_{k=0..W-1} (W-k)*x_{t-k} / sum(1..W)."""
    arr = df.to_numpy(dtype=float)
    t_len, n_cols = arr.shape
    out = np.full((t_len, n_cols), np.nan, dtype=float)
    weights = np.arange(1, window + 1, dtype=float)  # oldest=1 .. newest=W
    for i in range(window - 1, t_len):
        sub = arr[i - window + 1 : i + 1, :]
        valid = np.isfinite(sub)
        w_mat = weights[:, None] * valid
        denom = w_mat.sum(axis=0)
        ok = denom > 0.0
        # Require at least 80% valid observations in smoothing window
        ok &= valid.sum(axis=0) >= int(math.ceil(0.8 * window))
        num = np.where(valid, sub, 0.0) * weights[:, None]
        vals = np.where(ok, num.sum(axis=0) / np.where(ok, denom, 1.0), np.nan)
        out[i, :] = vals
    return pd.DataFrame(out, index=df.index, columns=df.columns)


def compute_lagged_maxdd_df(close_df: pd.DataFrame, start_lag: int = 504, end_lag: int = 252) -> pd.DataFrame:
    """Strictly lagged pathwise MaxDD[-24,-12] on daily closes (ssrn/7442431 Eq.1)."""
    arr = close_df.to_numpy(dtype=float)
    t_len, n_cols = arr.shape
    out = np.full((t_len, n_cols), np.nan, dtype=float)
    win_len = start_lag - end_lag + 1
    for i in range(start_lag, t_len):
        sub = arr[i - start_lag : i - end_lag + 1, :]
        if sub.shape[0] < win_len:
            continue
        ok = np.isfinite(sub).all(axis=0) & (sub > 0.0).all(axis=0)
        if not ok.any():
            continue
        sub_ok = sub[:, ok]
        hwm = np.maximum.accumulate(sub_ok, axis=0)
        dd = (hwm - sub_ok) / hwm
        out[i, ok] = dd.max(axis=0)
    return pd.DataFrame(out, index=close_df.index, columns=close_df.columns)


def compute_bbm_signals(close_df: pd.DataFrame, *, window: int = 21, delta: float = 0.13, min_obs: int = 15) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Binary Bias Measure (-BBM) and orthogonalized (-BBM_orth) signals (ssrn/7460480 Eq.1-3)."""
    rets = close_df.pct_change(fill_method=None).to_numpy(dtype=float)
    closes = close_df.to_numpy(dtype=float)
    t_len, n_cols = rets.shape
    neg_bbm = np.full((t_len, n_cols), np.nan, dtype=float)
    neg_bbm_orth = np.full((t_len, n_cols), np.nan, dtype=float)
    base_w = np.exp(delta * np.arange(window, dtype=float))

    for i in range(window, t_len):
        sub_r = rets[i - window + 1 : i + 1, :]
        c_now = closes[i, :]
        valid = np.isfinite(sub_r)
        counts = valid.sum(axis=0)
        ok = (counts >= min_obs) & np.isfinite(c_now) & (c_now >= 1.0)
        if ok.sum() < 5:
            continue
        w_mat = base_w[:, None] * valid[:, ok]
        w_norm = w_mat / np.maximum(w_mat.sum(axis=0, keepdims=True), 1e-12)
        r_ok = np.where(valid[:, ok], sub_r[:, ok], 0.0)
        signs = np.sign(r_ok)
        bbm_val = (w_norm * signs).sum(axis=0)
        wmr_val = (w_norm * r_ok).sum(axis=0)
        neg_bbm[i, ok] = -bbm_val

        # Orthogonalize BBM linearly vs WMR cross-sectionally
        x = wmr_val - wmr_val.mean()
        y = bbm_val - bbm_val.mean()
        var_x = float(np.dot(x, x))
        if var_x > 1e-14:
            beta = float(np.dot(x, y)) / var_x
            resid = bbm_val - (bbm_val.mean() + beta * (wmr_val - wmr_val.mean()))
        else:
            resid = bbm_val - bbm_val.mean()
        neg_bbm_orth[i, ok] = -resid

    return (
        pd.DataFrame(neg_bbm, index=close_df.index, columns=close_df.columns),
        pd.DataFrame(neg_bbm_orth, index=close_df.index, columns=close_df.columns),
    )


def compute_ema2_compound_sigmoid_df(
    close_df: pd.DataFrame,
    *,
    n_alpha: int = 20,
    n_beta: int = 40,
    w_r: float = 0.71,
    w_s: float = 0.30,
    lam: float = 0.75,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Causal risk-normalized EMA2 factor V_n and Compound Sigmoid / Double-Step scores (arxiv/2101.01006)."""
    rets = close_df.pct_change(fill_method=None).to_numpy(dtype=float)
    t_len, n_cols = rets.shape
    v_mat = np.full((t_len, n_cols), np.nan, dtype=float)
    alpha_vol = 1.0 - 1.0 / 20.0
    a_p = 1.0 - 1.0 / float(n_alpha)
    b_p = 1.0 - 1.0 / float(n_beta)
    norm_c = math.sqrt(((1.0 - a_p * a_p) * (1.0 - b_p * b_p) * (1.0 - a_p * b_p)) / (1.0 + a_p * b_p))
    j_len = 251
    lags = np.arange(j_len, dtype=float)
    a_weights = norm_c * (np.power(a_p, lags + 1.0) - np.power(b_p, lags + 1.0)) / (a_p - b_p)

    # Iterate cleanly per column so individual IPO / staggered ETF starts remain causal
    u_mat = np.full((t_len, n_cols), np.nan, dtype=float)
    for col in range(n_cols):
        r_col = rets[:, col]
        valid_idx = np.flatnonzero(np.isfinite(r_col))
        if len(valid_idx) < 25:
            continue
        start_i = int(valid_idx[0])
        var_ema = float(np.nanmean(r_col[start_i : start_i + 20] ** 2))
        if not math.isfinite(var_ema) or var_ema <= 1e-12:
            var_ema = 1e-4
        for idx in range(start_i + 20, t_len):
            r_val = r_col[idx]
            if not math.isfinite(r_val):
                continue
            sig_prev = math.sqrt(max(var_ema, 1e-12))
            u_mat[idx, col] = float(np.clip(r_val / sig_prev, -8.0, 8.0))
            var_ema = alpha_vol * var_ema + (1.0 - alpha_vol) * (r_val * r_val)

    for idx in range(j_len + 20, t_len):
        win = u_mat[idx - j_len + 1 : idx + 1, :][::-1, :]  # lag 0..j_len-1
        ok = np.isfinite(win[-200:, :]).sum(axis=0) >= 180
        ok &= np.isfinite(win[0, :])
        if not ok.any():
            continue
        w_win = np.where(np.isfinite(win[:, ok]), win[:, ok], 0.0)
        v_mat[idx, ok] = a_weights @ w_win

    # Compound Sigmoid activation
    sig_denom = math.sqrt((2.0 / math.pi) * math.atan((lam * lam) / math.sqrt(1.0 + 2.0 * lam * lam)))
    s_term = (2.0 * norm.cdf(lam * v_mat) - 1.0) / sig_denom
    r_term = math.pow(1.0 + 2.0 * lam * lam, 0.75) * v_mat * np.exp(-0.5 * lam * lam * v_mat * v_mat)
    comp_sig = w_s * s_term + w_r * r_term
    # Double step eps=0.6
    eps = 0.6
    c_lam = math.pow(2.0 * norm.cdf(-eps), -0.5)
    dbl_step = np.where(np.isfinite(v_mat), c_lam * ((v_mat > eps).astype(float) - (v_mat < -eps).astype(float)), np.nan)
    return (
        pd.DataFrame(comp_sig, index=close_df.index, columns=close_df.columns),
        pd.DataFrame(dbl_step, index=close_df.index, columns=close_df.columns),
    )


def build_cross_sectional_rank_blend(sig_a: pd.DataFrame, sig_b: pd.DataFrame, elig_mask: pd.DataFrame) -> pd.DataFrame:
    """50/50 cross-sectional percentile rank z-score blend over mutually eligible stocks."""
    both_valid = elig_mask & sig_a.notna() & sig_b.notna()
    ra = sig_a.where(both_valid).rank(axis=1, pct=True)
    rb = sig_b.where(both_valid).rank(axis=1, pct=True)
    za = ra.sub(ra.mean(axis=1), axis=0).div(ra.std(axis=1, ddof=1).clip(lower=1e-8), axis=0)
    zb = rb.sub(rb.mean(axis=1), axis=0).div(rb.std(axis=1, ddof=1).clip(lower=1e-8), axis=0)
    cnt_ok = (both_valid.sum(axis=1) >= 15).to_numpy()[:, None]
    blend = 0.5 * za + 0.5 * zb
    return blend.where(both_valid & cnt_ok)


def compute_spy_regime_maps(spy_frame: pd.DataFrame) -> tuple[dict[dt.date, bool], dict[dt.date, bool]]:
    """Causal daily SPY regime gates: (1) 12m arithmetic M_{SPY} > 0 (ssrn/7318318); (2) P > SMA200 (ssrn/7564983)."""
    close = spy_frame["close"].astype(float)
    rets = close.pct_change(fill_method=None)
    sma200 = close.rolling(200, min_periods=200).mean()
    # 12 calendar-month return average proxy via trailing 252 trading days grouped in 12x21 blocks
    m_mom_gate: dict[dt.date, bool] = {}
    sma_gate: dict[dt.date, bool] = {}
    arr_r = rets.to_numpy(dtype=float)
    dates = close.index
    for i, ts in enumerate(dates):
        d = pd.Timestamp(ts).date()
        if i >= 252:
            blocks = [float(np.prod(1.0 + arr_r[i - (j + 1) * 21 + 1 : i - j * 21 + 1]) - 1.0) for j in range(12)]
            m_mom_gate[d] = (sum(blocks) / 12.0) > 0.0
        s_val = sma200.iloc[i]
        if np.isfinite(s_val):
            sma_gate[d] = bool(float(close.iloc[i]) > float(s_val))
    return m_mom_gate, sma_gate


def compute_exposure_scales_from_unscaled(
    u_rets: pd.Series,
    mode: str,
) -> dict[str, float]:
    """Compute causal portfolio exposure scale k_t in [0, 1] from unscaled L/S daily returns."""
    idx = u_rets.index
    if mode == "volscale_126":
        df = vs.volatility_signal(u_rets)
        return {str(ts.date()): float(v) for ts, v in df["k"].items()}
    if mode == "relvol_21_1260":
        r = u_rets.astype(float)
        sig_short = r.rolling(21, min_periods=21).std(ddof=1)
        sig_long = r.rolling(1260, min_periods=252).std(ddof=1)
        k = pd.Series(1.0, index=idx)
        ready = sig_short.gt(0) & sig_long.notna()
        k.loc[ready] = (sig_long.loc[ready] / sig_short.loc[ready]).clip(lower=0.0, upper=1.0)
        return {str(ts.date()): float(v) for ts, v in k.items()}
    if mode == "cov11_volcap":
        r = u_rets.astype(float)
        sig_11 = r.rolling(11, min_periods=11).std(ddof=1)
        sig_ref = r.rolling(126, min_periods=126).std(ddof=1).expanding(min_periods=252).median()
        k = pd.Series(1.0, index=idx)
        ready = sig_11.gt(0) & sig_ref.notna()
        k.loc[ready] = (sig_ref.loc[ready] / sig_11.loc[ready]).clip(lower=0.0, upper=1.0)
        return {str(ts.date()): float(v) for ts, v in k.items()}
    if mode == "closed_loop_126":
        # arxiv/2603.01298 feedback loop targeting expanding-median 126d baseline vol (capped in [0, 1])
        r_arr = u_rets.fillna(0.0).to_numpy(dtype=float)
        beta = math.exp(-math.log(2.0) / 126.0)
        g, theta = 55.0, 0.6
        sig_ref = u_rets.rolling(126, min_periods=126).std(ddof=1).expanding(min_periods=252).median().to_numpy(dtype=float)
        ewm_var_u = 0.0
        ewm_var_ind = 0.0
        kappa = 0.0
        w_prev = 1.0
        w_prev2 = 1.0
        out: dict[str, float] = {}
        for i, ts in enumerate(idx):
            rk = float(r_arr[i])
            wt_den = 1.0 - math.pow(beta, i + 1)
            ewm_var_u = beta * ewm_var_u + (1.0 - beta) * (rk * rk)
            sig_k = math.sqrt(max(ewm_var_u / max(wt_den, 1e-8), 1e-12))
            r_ind = w_prev2 * rk
            ewm_var_ind = beta * ewm_var_ind + (1.0 - beta) * (r_ind * r_ind)
            sig_ind = math.sqrt(max(ewm_var_ind / max(wt_den, 1e-8), 1e-12))
            ref_k = float(sig_ref[i]) if np.isfinite(sig_ref[i]) else 0.0
            if i >= 252 and ref_k > 0.0:
                e_k = math.log(max(sig_ind, 1e-8) / ref_k)
                kappa = (1.0 - theta) * float(np.clip(-g * e_k, -1.0, 1.0)) + theta * kappa
                w_k = float(np.clip(math.exp(kappa) * ref_k / max(sig_k, 1e-8), 0.0, 1.0))
            else:
                w_k = 1.0
            out[str(pd.Timestamp(ts).date())] = w_k
            w_prev2 = w_prev
            w_prev = w_k
        return out
    raise ValueError(f"Unknown exposure scale mode: {mode}")


def build_cs_targets(
    signal_df: pd.DataFrame,
    features: dict[str, pd.DataFrame],
    rebal_dates: list[pd.Timestamp],
    *,
    weight_mode: str = "invvol",
    scale_mode: str | None = None,
    long_gate_by_day: dict[dt.date, bool] | None = None,
    both_gate_by_day: dict[dt.date, bool] | None = None,
    eval_start: pd.Timestamp | None = None,
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Unified causal L/S target builder matching B_S20 / VS_S20 conventions across Track 1 arms."""
    close_df = features["close"]
    rets_df = close_df.pct_change(fill_method=None)
    calendar = close_df.index
    cal_pos = {d: i for i, d in enumerate(calendar)}

    decisions_out: list[dict[str, Any]] = []
    rebal_rows: dict[pd.Timestamp, dict[str, float]] = {}
    metas: list[dict[str, Any]] = []

    for d in rebal_dates:
        d_loc = cal_pos[d]
        elig_mask = features["eligible"].loc[d]
        sig_s = signal_df.loc[d]
        elig = [str(s) for s in elig_mask.index[elig_mask & sig_s.notna()]]
        dec: dict[str, Any] = {"date": str(d.date()), "long": {}, "short": {}, "eligible": elig}
        if len(elig) < s1.PARAMS["min_eligible"]:
            decisions_out.append(dec)
            metas.append({"date": d, "longs": [], "shorts": []})
            rebal_rows[pd.Timestamp(d.date(), tz="UTC")] = {}
            continue

        ordered = sig_s.loc[elig].sort_values(kind="stable")
        n = max(1, math.floor(0.2 * len(ordered)))
        longs = [str(x) for x in ordered.index[-n:]]
        shorts = [str(x) for x in ordered.index[:n]]
        vol = features["volatility"].loc[d, sorted(set(longs + shorts))]

        if weight_mode == "invvol":
            lw = _capped_invvol(vol.loc[longs], 0.5, 0.10)
            sw = -_capped_invvol(vol.loc[shorts], 0.5, 0.10)
        elif weight_mode in ("drvol0", "rbmv"):
            keep_l, mat_l = _clean_ret_matrix(rets_df, longs, d_loc, 252, 126)
            keep_s, mat_s = _clean_ret_matrix(rets_df, shorts, d_loc, 252, 126)
            if len(keep_l) >= 5:
                wl_arr = solve_drvol0_weights(mat_l, gross_sum=0.5, max_w=0.10) if weight_mode == "drvol0" else solve_rbmv_weights(mat_l, alpha=0.5, gross_sum=0.5, max_w=0.10, is_short_leg=False)
                lw = pd.Series(wl_arr, index=keep_l)
            else:
                lw = _capped_invvol(vol.loc[longs], 0.5, 0.10)
            if len(keep_s) >= 5:
                ws_arr = solve_drvol0_weights(mat_s, gross_sum=0.5, max_w=0.10) if weight_mode == "drvol0" else solve_rbmv_weights(mat_s, alpha=0.5, gross_sum=0.5, max_w=0.10, is_short_leg=True)
                sw = -pd.Series(ws_arr, index=keep_s)
            else:
                sw = -_capped_invvol(vol.loc[shorts], 0.5, 0.10)
        else:
            raise ValueError(f"Unknown weight_mode: {weight_mode}")

        lw_dict = {str(k): round(float(v), 6) for k, v in lw.items() if round(float(v), 6) != 0.0}
        sw_dict = {str(k): round(float(v), 6) for k, v in sw.items() if round(float(v), 6) != 0.0}
        dec["long"] = {k: v * 2.0 for k, v in lw_dict.items()}
        dec["short"] = {k: v * 2.0 for k, v in sw_dict.items()}
        decisions_out.append(dec)
        metas.append({"date": d, "longs": longs, "shorts": shorts})

        day_key = d.date()
        g_both = 1.0 if both_gate_by_day is None else (1.0 if both_gate_by_day.get(day_key, True) else 0.0)
        g_long = 1.0 if long_gate_by_day is None else (1.0 if long_gate_by_day.get(day_key, True) else 0.0)
        merged = {k: round(v * g_both * g_long, 6) for k, v in lw_dict.items()}
        for k, v in sw_dict.items():
            merged[k] = round(v * g_both, 6)
        rebal_rows[pd.Timestamp(day_key, tz="UTC")] = merged

    if scale_mode is not None and decisions_out:
        active_decs = [d for d in decisions_out if d["long"] or d["short"]]
        if active_decs:
            start_d = pd.Timestamp(active_decs[0]["date"])
            end_d = pd.Timestamp(active_decs[-1]["date"])
            close_sub = close_df.loc[start_d:end_d]
            u_rets = vs.unscaled_returns(close_sub, active_decs)
            k_map = compute_exposure_scales_from_unscaled(u_rets, scale_mode)
            for ts in list(rebal_rows):
                k_val = k_map.get(str(ts.date()), 1.0)
                rebal_rows[ts] = {s: round(w * k_val, 6) for s, w in rebal_rows[ts].items()}

    if eval_start is not None:
        eval_utc = pd.Timestamp(eval_start.date(), tz="UTC")
        rebal_rows = {ts: row for ts, row in rebal_rows.items() if ts >= eval_utc}
        metas = [m for m in metas if pd.Timestamp(m["date"]) >= eval_start]

    cols = sorted({s for row in rebal_rows.values() for s in row})
    tgt_df = pd.DataFrame.from_dict(rebal_rows, orient="index").reindex(columns=cols, fill_value=0.0).sort_index()
    return tgt_df, metas


def build_american_tf_exit_overlay(
    frames: dict[str, pd.DataFrame],
    universe: list[str],
    calendar: pd.DatetimeIndex,
    metas: list[dict[str, Any]],
    rebal_dates: list[pd.Timestamp],
    *,
    omega: float = 5.0,
) -> nt_engine.PortfolioRiskOverlay:
    """Build American TF dual-condition trailing stop + 20/250 EWMA offside exit overlay (arxiv/2607.19497)."""
    ema20_by_sym: dict[str, pd.Series] = {}
    ema250_by_sym: dict[str, pd.Series] = {}
    atr33_by_sym: dict[str, pd.Series] = {}
    close_by_sym: dict[str, pd.Series] = {}
    for sym in universe:
        f = frames.get(sym)
        if f is None or f.empty:
            continue
        c = f["close"].astype(float)
        h = f["high"].astype(float)
        l = f["low"].astype(float)
        pc = c.shift(1)
        tr = pd.concat([(h - l).abs(), (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
        atr33_by_sym[sym] = tr.rolling(33, min_periods=33).mean()
        ema20_by_sym[sym] = c.ewm(span=20, adjust=False).mean()
        ema250_by_sym[sym] = c.ewm(span=250, adjust=False).mean()
        close_by_sym[sym] = c

    cal_pos = {d: i for i, d in enumerate(calendar)}
    excl_by_day: dict[dt.date, set[str]] = {}

    for p_idx in range(len(rebal_dates) - 1):
        d_start = rebal_dates[p_idx]
        d_end = rebal_dates[p_idx + 1]
        i0 = cal_pos[d_start]
        i1 = cal_pos[d_end]
        meta = metas[p_idx]
        for leg, syms in (("long", meta["longs"]), ("short", meta["shorts"])):
            for sym in syms:
                c_s = close_by_sym.get(sym)
                a_s = atr33_by_sym.get(sym)
                e20 = ema20_by_sym.get(sym)
                e250 = ema250_by_sym.get(sym)
                if c_s is None or d_start not in c_s.index or d_start not in a_s.index:
                    continue
                atr0 = float(a_s.loc[d_start])
                c0 = float(c_s.loc[d_start])
                if not (math.isfinite(atr0) and math.isfinite(c0) and atr0 > 0):
                    continue
                sl = (c0 - omega * atr0) if leg == "long" else (c0 + omega * atr0)
                for j in range(i0 + 1, i1):
                    day_ts = calendar[j]
                    if day_ts not in c_s.index:
                        continue
                    ct = float(c_s.loc[day_ts])
                    at = float(a_s.loc[day_ts]) if day_ts in a_s.index else atr0
                    f20 = float(e20.loc[day_ts])
                    s250 = float(e250.loc[day_ts])
                    if not (math.isfinite(ct) and math.isfinite(at) and math.isfinite(f20) and math.isfinite(s250)):
                        continue
                    if leg == "long":
                        if ct < sl and f20 <= s250 + omega * at:
                            excl_by_day.setdefault(day_ts.date(), set()).add(sym)
                            break
                        sl = max(sl, ct - omega * at)
                    else:
                        if ct > sl and f20 >= s250 - omega * at:
                            excl_by_day.setdefault(day_ts.date(), set()).add(sym)
                            break
                        sl = min(sl, ct + omega * at)

    return nt_engine.PortfolioRiskOverlay(
        long_stop_pct=0.0,
        short_stop_pct=0.0,
        rolling_exit=True,
        horizon=stop_exit.US_HORIZON,
        daily_pct={day: {sym: 0.50 for sym in universe} for day in excl_by_day},
        daily_targets={day: {"__DUMMY__": 0.0} for day in excl_by_day},
        daily_excluded=excl_by_day,
    )


def build_etf_targets(
    frames: dict[str, pd.DataFrame],
    etf_list: list[str],
    start_ts: pd.Timestamp,
    end_ts: pd.Timestamp,
    strategy_name: str,
) -> pd.DataFrame:
    """Build strictly causal daily/periodic target weights for Track 2 US ETF sleeves."""
    syms = [s for s in etf_list if s in frames]
    close_df = pd.DataFrame({s: frames[s]["close"] for s in syms}).sort_index().ffill()
    open_idx = close_df.index[(close_df.index >= start_ts) & (close_df.index <= end_ts)]
    rets_df = close_df.pct_change(fill_method=None)

    if strategy_name == "ETF_SPY_BH":
        return pd.DataFrame({"SPY": 1.0}, index=[pd.Timestamp(open_idx[0].date(), tz="UTC")])

    if strategy_name == "ETF_EW_Equity":
        rows = {}
        eval_days = open_idx[::20]
        for ts in eval_days:
            avail = [s for s in syms if ts in frames[s].index and np.isfinite(close_df.loc[ts, s])]
            if avail:
                w = round(1.0 / len(avail), 6)
                rows[pd.Timestamp(ts.date(), tz="UTC")] = {s: w for s in avail}
        return pd.DataFrame.from_dict(rows, orient="index").fillna(0.0).sort_index()

    if strategy_name == "ETF_7318318_MktMom_SPY":
        spy_gate, _ = compute_spy_regime_maps(frames["SPY"])
        rows = {}
        # Month-end dates in [start_ts, end_ts]
        month_ends = close_df.loc[start_ts:end_ts].groupby(close_df.loc[start_ts:end_ts].index.to_period("M")).tail(1).index
        for ts in month_ends:
            if ts >= end_ts:
                continue
            rows[pd.Timestamp(ts.date(), tz="UTC")] = {"SPY": 1.0 if spy_gate.get(ts.date(), False) else 0.0}
        return pd.DataFrame.from_dict(rows, orient="index").fillna(0.0).sort_index()

    if strategy_name in ("ETF_7564983_SMARelVol_SPY", "ETF_7564983_SMARelVol_Equity"):
        target_syms = ["SPY"] if strategy_name.endswith("_SPY") else syms
        rows = {}
        for ts in open_idx[:-1]:
            row_w: dict[str, float] = {}
            avail = []
            for s in target_syms:
                sc = frames[s]["close"].loc[:ts]
                if len(sc) < 253:
                    continue
                sr = sc.pct_change(fill_method=None).dropna()
                if len(sr) < 252:
                    continue
                avail.append(s)
            if not avail:
                continue
            alloc = 1.0 / len(avail)
            for s in avail:
                sc = frames[s]["close"].loc[:ts]
                sr = sc.pct_change(fill_method=None).dropna()
                sma200 = float(sc.iloc[-200:].mean())
                sig_r = float(sr.iloc[-21:].std(ddof=1))
                sig_n = float(sr.iloc[-min(1260, len(sr)) :].std(ddof=1))
                gate = 1.0 if float(sc.iloc[-1]) > sma200 else 0.0
                scale = min(sig_n / sig_r, 1.0) if sig_r > 1e-10 else 1.0
                row_w[s] = round(alloc * gate * scale, 6)
            rows[pd.Timestamp(ts.date(), tz="UTC")] = row_w
        return pd.DataFrame.from_dict(rows, orient="index").fillna(0.0).sort_index()

    if strategy_name in ("ETF_2603_01298_ClosedLoop_L10", "ETF_2603_01298_ClosedLoop_L15"):
        lev_cap = 1.5 if strategy_name.endswith("L15") else 1.0
        spy_r = rets_df["SPY"].fillna(0.0)
        beta = math.exp(-math.log(2.0) / 126.0)
        sig_tar = 0.15 / math.sqrt(252.0)
        g, theta = 55.0, 0.6
        ewm_v = 0.0
        ewm_ind = 0.0
        kappa = 0.0
        w_p1, w_p2 = 0.0, 0.0
        rows = {}
        for i, ts in enumerate(spy_r.index):
            rk = float(spy_r.iloc[i])
            den = 1.0 - math.pow(beta, i + 1)
            ewm_v = beta * ewm_v + (1.0 - beta) * (rk * rk)
            sig_k = math.sqrt(max(ewm_v / max(den, 1e-8), 1e-12))
            r_ind = w_p2 * rk
            ewm_ind = beta * ewm_ind + (1.0 - beta) * (r_ind * r_ind)
            sig_ind = math.sqrt(max(ewm_ind / max(den, 1e-8), 1e-12))
            if i >= 10:
                e_k = math.log(max(sig_ind, 1e-8) / sig_tar)
                kappa = (1.0 - theta) * float(np.clip(-g * e_k, -1.0, 1.0)) + theta * kappa
                w_k = float(min(math.exp(kappa) * sig_tar / max(sig_k, 1e-8), lev_cap))
            else:
                w_k = float(min(sig_tar / max(sig_k, 1e-8), lev_cap))
            if ts >= start_ts and ts < end_ts:
                rows[pd.Timestamp(ts.date(), tz="UTC")] = {"SPY": round(w_k, 6)}
            w_p2 = w_p1
            w_p1 = w_k
        return pd.DataFrame.from_dict(rows, orient="index").fillna(0.0).sort_index()

    if strategy_name in ("ETF_2607_19497_TSMOM_LO", "ETF_2607_19497_TSMOM_LS", "ETF_2607_19497_EuroTF_LO", "ETF_2607_19497_EuroTF_LS"):
        is_lo = strategy_name.endswith("_LO")
        is_tsmom = "_TSMOM_" in strategy_name
        nu_sig = 1.0 - 2.0 / 34.0
        nu1 = 1.0 - 2.0 / 251.0
        nu2 = 1.0 - 2.0 / 21.0
        q_norm = math.pow(1.0 / (1.0 - nu1 * nu1) + 1.0 / (1.0 - nu2 * nu2) - 2.0 / (1.0 - nu1 * nu2), -0.5)
        l1 = q_norm / (1.0 - nu1)
        l2 = q_norm / (1.0 - nu2)

        raw_w = pd.DataFrame(0.0, index=close_df.index, columns=syms)
        for col_i, s in enumerate(syms):
            r_s = rets_df[s].to_numpy(dtype=float)
            valid_i = np.flatnonzero(np.isfinite(r_s))
            if len(valid_i) < 120:
                continue
            i0 = int(valid_i[0])
            var_ewm = float(np.mean(r_s[i0 : i0 + 33] ** 2)) if len(valid_i) >= 33 else 1e-4
            l_slow = 0.0
            l_fast = 0.0
            for idx_r in range(i0, len(r_s)):
                rv = float(r_s[idx_r])
                if not math.isfinite(rv):
                    continue
                sig_prev = math.sqrt(max(var_ewm, 1e-10))
                if idx_r >= i0 + 33 and not is_tsmom:
                    z_t = float(np.clip(rv / sig_prev, -8.0, 8.0))
                    l_slow = (1.0 - nu1) * z_t + nu1 * l_slow
                    l_fast = (1.0 - nu2) * z_t + nu2 * l_fast
                    s_val = l1 * l_slow - l2 * l_fast
                    sig_an = math.sqrt(260.0) * math.sqrt(max(nu_sig * var_ewm + (1.0 - nu_sig) * rv * rv, 1e-10))
                    raw_w.iat[idx_r, col_i] = float(np.clip(s_val * 0.15 / sig_an, 0.0 if is_lo else -1.5, 1.5))
                elif idx_r >= i0 + 133 and is_tsmom:
                    sub_r = r_s[idx_r - 99 : idx_r + 1]
                    if np.isfinite(sub_r).all():
                        s_val = float(np.sign(sub_r).sum()) / 10.0
                        sig_an = math.sqrt(260.0) * sig_prev
                        raw_w.iat[idx_r, col_i] = float(np.clip(s_val * 0.15 / sig_an, 0.0 if is_lo else -1.5, 1.5))
                var_ewm = nu_sig * var_ewm + (1.0 - nu_sig) * (rv * rv)

        cadence = 10 if is_tsmom else 1
        eval_days = open_idx[:-1:cadence]
        rows = {}
        for ts in eval_days:
            avail = [s for s in syms if ts in frames[s].index and np.isfinite(close_df.loc[ts, s]) and abs(float(raw_w.loc[ts, s])) > 1e-9]
            active_cnt = max(1, sum(1 for s in syms if ts in frames[s].index and len(frames[s].loc[:ts]) >= 252))
            vec = {s: float(raw_w.loc[ts, s]) / float(active_cnt) for s in avail}
            gross = sum(abs(v) for v in vec.values())
            if gross > 1.0:
                vec = {s: v / gross for s, v in vec.items()}
            rows[pd.Timestamp(ts.date(), tz="UTC")] = {s: round(v, 6) for s, v in vec.items()}
        return pd.DataFrame.from_dict(rows, orient="index").fillna(0.0).sort_index()

    if strategy_name in ("ETF_2101_01006_CompSig_LO", "ETF_2101_01006_CompSig_LS", "ETF_2101_01006_DblStep_LO"):
        is_lo = strategy_name.endswith("_LO")
        comp_df, dbl_df = compute_ema2_compound_sigmoid_df(close_df, n_alpha=20, n_beta=40)
        act_df = dbl_df if "_DblStep_" in strategy_name else comp_df
        vol_df = rets_df.pow(2).ewm(alpha=1.0 / 20.0, adjust=False).mean().apply(np.sqrt) * math.sqrt(252.0)
        rows = {}
        for ts in open_idx[:-1]:
            avail = [s for s in syms if np.isfinite(act_df.loc[ts, s]) and np.isfinite(vol_df.loc[ts, s]) and vol_df.loc[ts, s] > 1e-8]
            if not avail:
                continue
            vec = {}
            for s in avail:
                raw_v = float(act_df.loc[ts, s]) * 0.10 / float(vol_df.loc[ts, s])
                clipped = max(0.0, min(1.0, raw_v)) if is_lo else max(-1.0, min(1.0, raw_v))
                vec[s] = clipped / float(len(avail))
            gross = sum(abs(v) for v in vec.values())
            if gross > 1.0:
                vec = {s: v / gross for s, v in vec.items()}
            rows[pd.Timestamp(ts.date(), tz="UTC")] = {s: round(v, 6) for s, v in vec.items()}
        return pd.DataFrame.from_dict(rows, orient="index").fillna(0.0).sort_index()

    if strategy_name == "ETF_EW_3StockBondGold":
        sub_syms = [s for s in ("SPY", "TLT", "GLD") if s in frames]
        sub_c = pd.DataFrame({s: frames[s]["close"] for s in sub_syms}).dropna(how="any").sort_index()
        valid_days = sub_c.index[(sub_c.index >= start_ts) & (sub_c.index <= end_ts)]
        month_ends = valid_days.to_series().groupby(valid_days.to_period("M")).tail(1).index
        rows = {}
        for ts in month_ends:
            if ts >= end_ts:
                continue
            rows[pd.Timestamp(ts.date(), tz="UTC")] = {s: round(1.0 / len(sub_syms), 6) for s in sub_syms}
        return pd.DataFrame.from_dict(rows, orient="index").fillna(0.0).sort_index()

    if strategy_name.startswith("ETF_2609_07946_"):
        # Multi-asset 50/30/20 VC or Simple Markowitz or 60/40 VC on SPY, bond ETF, GLD
        if strategy_name == "ETF_2609_07946_6040VC_TLT":
            sub_syms = ["SPY", "TLT"]
            w_tgt = np.array([0.60, 0.40], dtype=float)
        elif strategy_name.endswith("_TLT"):
            sub_syms = ["SPY", "TLT", "GLD"]
            w_tgt = np.array([0.50, 0.30, 0.20], dtype=float)
        else:
            sub_syms = ["SPY", "LQD", "GLD"]
            w_tgt = np.array([0.50, 0.30, 0.20], dtype=float)
        sub_c = pd.DataFrame({s: frames[s]["close"] for s in sub_syms}).dropna(how="any").sort_index()
        sub_r = sub_c.pct_change(fill_method=None).dropna()
        valid_days = sub_r.index[(sub_r.index >= start_ts) & (sub_r.index <= end_ts)]
        month_ends = valid_days.to_series().groupby(valid_days.to_period("M")).tail(1).index
        rows = {}
        w_cur = np.zeros(len(sub_syms), dtype=float)
        is_mvo = "_SimpleMVO_" in strategy_name
        for ts in month_ends:
            if ts >= end_ts:
                continue
            hist = sub_r.loc[:ts]
            if len(hist) < (252 if is_mvo else 11):
                continue
            if is_mvo:
                w_cur = solve_simple_markowitz_etf(hist.to_numpy(dtype=float), w_cur, w_tgt=w_tgt, sigma_tgt=0.07, cost_s=0.0005)
            else:
                r11 = hist.iloc[-11:].to_numpy(dtype=float)
                cov11 = np.cov(r11, rowvar=False, ddof=1) * 252.0
                port_vol = float(math.sqrt(max(float(w_tgt @ cov11 @ w_tgt), 1e-12)))
                w_cur = w_tgt * min(1.0, 0.07 / port_vol)
            rows[pd.Timestamp(ts.date(), tz="UTC")] = {s: round(float(w_cur[j]), 6) for j, s in enumerate(sub_syms)}
        return pd.DataFrame.from_dict(rows, orient="index").fillna(0.0).sort_index()

    if strategy_name in ("ETF_2312_09707_DRvol0", "ETF_7672259_RBMV", "ETF_EW_MultiAsset"):
        sub_c = pd.DataFrame({s: frames[s]["close"] for s in syms}).dropna(how="any").sort_index()
        sub_r = sub_c.pct_change(fill_method=None).dropna()
        valid_days = sub_r.index[(sub_r.index >= start_ts) & (sub_r.index <= end_ts)]
        month_ends = valid_days.to_series().groupby(valid_days.to_period("M")).tail(1).index
        rows = {}
        for ts in month_ends:
            if ts >= end_ts:
                continue
            hist = sub_r.loc[:ts]
            if len(hist) < 504:
                continue
            mat = hist.iloc[-504:].to_numpy(dtype=float)
            if strategy_name == "ETF_EW_MultiAsset":
                w_vec = np.full(len(syms), 1.0 / len(syms))
            elif strategy_name == "ETF_2312_09707_DRvol0":
                w_vec = solve_drvol0_weights(mat, gross_sum=1.0, max_w=1.0)
            else:
                w_vec = solve_rbmv_weights(mat, alpha=0.5, gross_sum=1.0, max_w=1.0, is_short_leg=False)
            rows[pd.Timestamp(ts.date(), tz="UTC")] = {s: round(float(w_vec[j]), 6) for j, s in enumerate(syms)}
        return pd.DataFrame.from_dict(rows, orient="index").fillna(0.0).sort_index()

    raise ValueError(f"Unknown ETF strategy: {strategy_name}")


def run_nt_and_summarize(
    session: nt_engine.PortfolioEngineSession,
    tgt_df: pd.DataFrame,
    s_start: pd.Timestamp,
    s_end: pd.Timestamp,
    rebal_dates: list[pd.Timestamp] | None = None,
    risk_overlay: nt_engine.PortfolioRiskOverlay | None = None,
) -> tuple[dict[str, Any], np.ndarray | None, pd.Series]:
    """Run NautilusTrader backtest and extract full + split period metrics."""
    bt = stop_exit._run_us_nt(
        session,
        tgt_df,
        sessions_start=s_start,
        sessions_end=s_end,
        risk_overlay=risk_overlay,
    )
    m = bt["metrics"]
    eq = bt["equity"]
    # Monthly / subwindow CAGR & Sharpe from equity directly
    summary: dict[str, Any] = {
        "total_return": round(float(m["total_return"]), 4),
        "cagr": round(float(m["cagr"]), 4),
        "sharpe": round(float(m["sharpe"]), 3),
        "sortino": round(float(m["sortino"]), 3),
        "calmar": round(float(m["calmar"]), 3),
        "max_drawdown": round(float(m["max_drawdown"]), 4),
        "volatility": round(float(m["volatility"]), 4),
        "fills": int(bt["fill_count"]),
        "commission": round(float(bt["commission"]), 2),
        "borrow": round(float(bt["carry"].get("borrow_paid", 0.0)), 2),
        "financing": round(float(bt["carry"].get("financing_paid", 0.0)), 2),
    }
    split_cut = pd.Timestamp("2006-01-01", tz="UTC")
    for label, sub_eq in (("pre_2006", eq.loc[:split_cut]), ("post_2006", eq.loc[split_cut:])):
        if len(sub_eq) >= 40:
            sub_rets = sub_eq.pct_change().dropna()
            sd = float(sub_rets.std(ddof=1))
            sr = float(sub_rets.mean() / sd * math.sqrt(252.0)) if sd > 1e-12 else 0.0
            tot = float(sub_eq.iloc[-1] / sub_eq.iloc[0] - 1.0)
            mdd = float((sub_eq / sub_eq.cummax() - 1.0).min())
            summary[label] = {"total_return": round(tot, 4), "sharpe": round(sr, 3), "max_drawdown": round(mdd, 4)}
        else:
            summary[label] = None

    p_rets = stop_exit.period_returns_from_equity(eq, rebal_dates) if rebal_dates is not None else None
    return summary, p_rets, eq


_T1_CTX: dict[str, Any] = {}


def _init_t1_worker(ctx: dict[str, Any]) -> None:
    global _T1_CTX
    _T1_CTX = dict(ctx)
    _T1_CTX["session"] = stop_exit._make_us_next_open_session(
        ctx["frames"],
        ctx["universe"],
        sessions_start=ctx["s_start"],
        sessions_end=ctx["s_end"],
    )


def _eval_t1_arm(arm_spec: dict[str, Any]) -> tuple[str, dict[str, Any], np.ndarray]:
    ctx = _T1_CTX
    name = arm_spec["name"]
    tgt_df = arm_spec["tgt_df"]
    overlay = arm_spec.get("overlay")
    summ, p_rets, _ = run_nt_and_summarize(
        ctx["session"],
        tgt_df,
        ctx["s_start"],
        ctx["s_end"],
        rebal_dates=ctx["rebal_dates"],
        risk_overlay=overlay,
    )
    assert p_rets is not None
    return name, summ, p_rets


def run_train_screen(*, workers: int = 4) -> dict[str, Any]:
    """Execute strict pre-D3 (<= 2012-10-31) screening across Track 1 (S&P 500) and Track 2 (US ETFs)."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    frames, stock_universe, etf_universe, calendar = load_pre_d3_frames()

    feats = s1.build_features(frames, stock_universe, calendar)
    _, base_decs = s1.rebalance_schedule(feats, calendar)
    all_rebal_dates = [pd.Timestamp(d["date"]) for d in base_decs]
    # Unified 504d-warmup evaluation start on first rebalance >= 2000-02-01 (using 1999 for causal k_t warmup)
    rebal_dates = [d for d in all_rebal_dates if d >= pd.Timestamp("2000-02-01")]
    s_start = rebal_dates[0]
    s_end = rebal_dates[-1]

    print(f"[pre-D3 screen] Track 1 stocks={len(stock_universe)}, window={s_start.date()}..{s_end.date()} ({len(rebal_dates)-1} periods)")

    close_df = feats["close"]
    sigs: dict[str, pd.DataFrame] = {}
    sigs["mom12_1"] = feats["signal"]
    sigs["maxdd_lag"] = compute_lagged_maxdd_df(close_df, start_lag=504, end_lag=252)
    sigs["neg_bbm"], sigs["neg_bbm_orth"] = compute_bbm_signals(close_df)
    sigs["mom_plus_maxdd"] = build_cross_sectional_rank_blend(sigs["mom12_1"], sigs["maxdd_lag"], feats["eligible"])
    sigs["mom_plus_negbbm"] = build_cross_sectional_rank_blend(sigs["mom12_1"], sigs["neg_bbm"], feats["eligible"])

    rets_df = close_df.pct_change(fill_method=None)
    cs_neg_vol_ret = -rets_df.rolling(20, min_periods=20).std(ddof=1)
    cs_neg_vol_diff = -close_df.diff(1).rolling(20, min_periods=20).std(ddof=1)
    sigs["decay_lowvol_ret"] = compute_decay_linear_df(cs_neg_vol_ret.rank(axis=1, pct=True), 240)
    sigs["decay_lowvol_diff"] = compute_decay_linear_df(cs_neg_vol_diff.rank(axis=1, pct=True), 240)
    sigs["decay_neg_price"] = compute_decay_linear_df((-close_df).rank(axis=1, pct=True), 240)
    sigs["decay_mom60"] = compute_decay_linear_df(sigs["mom12_1"].rank(axis=1, pct=True), 60)
    sigs["ema2_compsig"], _ = compute_ema2_compound_sigmoid_df(close_df, n_alpha=20, n_beta=40)

    spy_12m_gate, spy_sma200_gate = compute_spy_regime_maps(frames["SPY"])

    s20_ov = nt_engine.PortfolioRiskOverlay(long_stop_pct=0.20, short_stop_pct=0.20, horizon=stop_exit.US_HORIZON)

    t1_specs: list[dict[str, Any]] = []
    # Baselines
    tgt_b, metas_b = build_cs_targets(sigs["mom12_1"], feats, all_rebal_dates, weight_mode="invvol", scale_mode=None, eval_start=s_start)
    tgt_vs, _ = build_cs_targets(sigs["mom12_1"], feats, all_rebal_dates, weight_mode="invvol", scale_mode="volscale_126", eval_start=s_start)
    t1_specs.append({"name": "BASE_B_S20", "tgt_df": tgt_b, "overlay": s20_ov})
    t1_specs.append({"name": "BASE_VS_S20", "tgt_df": tgt_vs, "overlay": s20_ov})
    t1_specs.append({"name": "BASE_B_S0", "tgt_df": tgt_b, "overlay": None})

    # New signals
    for arm_name, sig_key, sc_mode in (
        ("H1a_7442431_MaxDD_S20", "maxdd_lag", None),
        ("H1b_7442431_MaxDD_VS", "maxdd_lag", "volscale_126"),
        ("H1c_7442431_MomMaxDD_S20", "mom_plus_maxdd", None),
        ("H1d_7442431_MomMaxDD_VS", "mom_plus_maxdd", "volscale_126"),
        ("H2a_7460480_negBBM_S20", "neg_bbm", None),
        ("H2b_7460480_negBBMorth_S20", "neg_bbm_orth", None),
        ("H2c_7460480_MomBBM_S20", "mom_plus_negbbm", None),
        ("H2d_7460480_MomBBM_VS", "mom_plus_negbbm", "volscale_126"),
        ("H3a_7498983_DecayLVret_S20", "decay_lowvol_ret", None),
        ("H3b_7498983_DecayLVdiff_S20", "decay_lowvol_diff", None),
        ("H3e_NominalLowPrice_Ctrl_S20", "decay_neg_price", None),
        ("H3c_7498983_DecayMom60_S20", "decay_mom60", None),
        ("H3d_7498983_DecayMom60_VS", "decay_mom60", "volscale_126"),
        ("H10a_2101_01006_EMA2CS_S20", "ema2_compsig", None),
    ):
        t_df, _ = build_cs_targets(sigs[sig_key], feats, all_rebal_dates, weight_mode="invvol", scale_mode=sc_mode, eval_start=s_start)
        t1_specs.append({"name": arm_name, "tgt_df": t_df, "overlay": s20_ov})

    # Convex portfolio constructors inside B_S20 / VS_S20 legs
    for arm_name, w_mode, sc_mode in (
        ("H4a_2312_09707_DRvol0_S20", "drvol0", None),
        ("H4b_2312_09707_DRvol0_VS", "drvol0", "volscale_126"),
        ("H5a_7672259_RBMV_S20", "rbmv", None),
        ("H5b_7672259_RBMV_VS", "rbmv", "volscale_126"),
    ):
        t_df, _ = build_cs_targets(sigs["mom12_1"], feats, all_rebal_dates, weight_mode=w_mode, scale_mode=sc_mode, eval_start=s_start)
        t1_specs.append({"name": arm_name, "tgt_df": t_df, "overlay": s20_ov})

    # Exposure scaling & Market-gate overlays on B_S20
    for arm_name, sc_mode, l_gate, b_gate in (
        ("H7_7318318_MktMom_LongGate_S20", None, spy_12m_gate, None),
        ("H8a_7564983_RelVol21_1260_S20", "relvol_21_1260", None, None),
        ("H8b_7564983_SMARelVol_LongGate", "relvol_21_1260", spy_sma200_gate, None),
        ("H9_2603_01298_ClosedLoop_S20", "closed_loop_126", None, None),
        ("H11_2609_07946_Cov11VolScale_S20", "cov11_volcap", None, None),
    ):
        t_df, _ = build_cs_targets(
            sigs["mom12_1"], feats, all_rebal_dates, weight_mode="invvol", scale_mode=sc_mode, long_gate_by_day=l_gate, both_gate_by_day=b_gate, eval_start=s_start
        )
        t1_specs.append({"name": arm_name, "tgt_df": t_df, "overlay": s20_ov})

    # American TF dual-condition exit overlay on B_base and VS_base
    amer_ov = build_american_tf_exit_overlay(frames, stock_universe, calendar, metas_b, rebal_dates, omega=5.0)
    t1_specs.append({"name": "H6a_2607_19497_AmerExit_Base", "tgt_df": tgt_b, "overlay": amer_ov})
    t1_specs.append({"name": "H6b_2607_19497_AmerExit_VS", "tgt_df": tgt_vs, "overlay": amer_ov})

    s_iso = (s_start - dt.timedelta(days=5)).strftime("%Y-%m-%d")
    e_iso = s_end.strftime("%Y-%m-%d")
    trimmed_stocks = {s: frames[s].loc[s_iso:e_iso] for s in stock_universe if not frames[s].loc[s_iso:e_iso].empty}

    t1_ctx = {
        "frames": trimmed_stocks,
        "universe": stock_universe,
        "s_start": s_start,
        "s_end": s_end,
        "rebal_dates": rebal_dates,
    }

    t1_raw: dict[str, tuple[dict[str, Any], np.ndarray]] = {}
    if workers <= 1:
        _init_t1_worker(t1_ctx)
        try:
            for sp in t1_specs:
                nm, sm, pr = _eval_t1_arm(sp)
                t1_raw[nm] = (sm, pr)
                print(f"  [T1] {nm:34s} Ret={sm['total_return']*100:+6.1f}% Sh={sm['sharpe']:+.3f} MDD={sm['max_drawdown']*100:6.1f}%")
        finally:
            if "session" in _T1_CTX:
                _T1_CTX["session"].close()
    else:
        with ProcessPoolExecutor(max_workers=workers, initializer=_init_t1_worker, initargs=(t1_ctx,)) as pool:
            futs = {pool.submit(_eval_t1_arm, sp): sp["name"] for sp in t1_specs}
            for f in as_completed(futs):
                nm, sm, pr = f.result()
                t1_raw[nm] = (sm, pr)
                print(f"  [T1] {nm:34s} Ret={sm['total_return']*100:+6.1f}% Sh={sm['sharpe']:+.3f} MDD={sm['max_drawdown']*100:6.1f}%", flush=True)

    base_p = t1_raw["BASE_B_S20"][1]
    vs_p = t1_raw["BASE_VS_S20"][1]
    t1_results: dict[str, Any] = {}
    for sp in t1_specs:
        nm = sp["name"]
        sm, pr = t1_raw[nm]
        entry: dict[str, Any] = {"summary": sm}
        if nm != "BASE_B_S20":
            entry["paired_vs_B_S20"] = stop_exit.paired_period_stats(pr, base_p)
        if nm != "BASE_VS_S20":
            entry["paired_vs_VS_S20"] = stop_exit.paired_period_stats(pr, vs_p)
        t1_results[nm] = entry

    t1_ckpt = OUT_DIR / "pre_d3_track1_results.json"
    t1_ckpt.write_text(json.dumps(t1_results, indent=2) + "\n", encoding="utf-8")
    print(f"\n[pre-D3 screen] Saved Track 1 checkpoint -> {t1_ckpt}", flush=True)

    # Track 2: Standalone US ETF Sleeves on synchronized sub-universes
    print("\n[pre-D3 screen] Evaluating Track 2 Standalone US ETF sleeves...", flush=True)
    t2_results: dict[str, Any] = {}

    etf_groups = [
        (
            "SPY_2000_2012",
            ["SPY"],
            pd.Timestamp("2000-02-01"),
            pd.Timestamp("2012-10-30"),
            ["ETF_SPY_BH", "ETF_7318318_MktMom_SPY", "ETF_7564983_SMARelVol_SPY", "ETF_2603_01298_ClosedLoop_L10", "ETF_2603_01298_ClosedLoop_L15"],
        ),
        (
            "EquityETFs_2001_2012",
            [s for s in EQUITY_ETFS if s in frames],
            pd.Timestamp("2001-06-01"),
            pd.Timestamp("2012-10-30"),
            ["ETF_EW_Equity", "ETF_7564983_SMARelVol_Equity", "ETF_2607_19497_TSMOM_LO", "ETF_2607_19497_TSMOM_LS", "ETF_2607_19497_EuroTF_LO", "ETF_2607_19497_EuroTF_LS", "ETF_2101_01006_CompSig_LO", "ETF_2101_01006_CompSig_LS", "ETF_2101_01006_DblStep_LO"],
        ),
        (
            "MultiAsset_VC_MVO_2005_2012",
            [s for s in ("SPY", "TLT", "LQD", "GLD") if s in frames],
            pd.Timestamp("2005-12-05"),
            pd.Timestamp("2012-10-30"),
            ["ETF_EW_3StockBondGold", "ETF_2609_07946_503020VC_LQD", "ETF_2609_07946_SimpleMVO_LQD", "ETF_2609_07946_503020VC_TLT", "ETF_2609_07946_SimpleMVO_TLT", "ETF_2609_07946_6040VC_TLT"],
        ),
        (
            "MultiAsset_Conv_2006_2012",
            [s for s in ("SPY", "TLT", "LQD", "GLD") if s in frames],
            pd.Timestamp("2006-12-05"),
            pd.Timestamp("2012-10-30"),
            ["ETF_EW_MultiAsset", "ETF_2312_09707_DRvol0", "ETF_7672259_RBMV"],
        ),
    ]

    for grp_name, u_etfs, g_start, g_end, arm_names in etf_groups:
        g_s_iso = (g_start - dt.timedelta(days=5)).strftime("%Y-%m-%d")
        g_e_iso = g_end.strftime("%Y-%m-%d")
        g_frames = {s: frames[s].loc[g_s_iso:g_e_iso] for s in u_etfs}
        grp_out: dict[str, Any] = {}
        with stop_exit._make_us_next_open_session(g_frames, u_etfs, sessions_start=g_start, sessions_end=g_end) as sess:
            for arm_nm in arm_names:
                tgt_df = build_etf_targets(frames, u_etfs, g_start, g_end, arm_nm)
                assert not tgt_df.empty, f"Empty targets for {arm_nm}"
                sm, _, _ = run_nt_and_summarize(sess, tgt_df, g_start, g_end, rebal_dates=None)
                grp_out[arm_nm] = sm
                print(f"  [T2:{grp_name}] {arm_nm:32s} Ret={sm['total_return']*100:+6.1f}% Sh={sm['sharpe']:+.3f} MDD={sm['max_drawdown']*100:6.1f}%", flush=True)
        t2_results[grp_name] = grp_out

    payload = {
        "window_track1": f"{s_start.date()}..{s_end.date()}",
        "max_date_enforced": PRE_D3_MAX_DATE,
        "n_periods_track1": len(rebal_dates) - 1,
        "n_stocks": len(stock_universe),
        "track1_fq_us": t1_results,
        "track2_us_etf": t2_results,
    }
    out_json = OUT_DIR / "pre_d3_screen_results.json"
    out_json.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved pre-D3 screen results -> {out_json}")
    return payload


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workers", type=int, default=4, help="Parallel NautilusTrader workers for Track 1")
    args = ap.parse_args(argv)
    run_train_screen(workers=args.workers)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
