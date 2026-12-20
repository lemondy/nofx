"""Causal Convex MVO Long/Short Portfolio Optimizer (cvxpy with scipy-SLSQP fallback).

Solves on strictly net asset weights ``w`` (partitioned by signal sign so long and
short legs can never wash-cancel) at rebalance date ``t`` using strictly causal
risk/style estimates:
    max  alpha^T w - (lambda_risk / 2) * [sigma_m_tilde^2 * (beta^T w)^2 + sum(sigma_idio_tilde^2 * w^2)]
         - gamma_turn * ||w - w_prev||_1
    s.t. 0 <= w_i <= cap_long      for i in long_pool (alpha_i >= split_thr)
         -cap_short <= w_i <= 0    for i in short_pool (alpha_i < split_thr and can_short_i)
         w_i = 0                   otherwise
         sum_{long} w_i = long_gross,  sum_{short} (-w_i) = short_gross
         |beta^T w| <= beta_limit
"""
from __future__ import annotations

from typing import Iterable

import numpy as np
import pandas as pd
from scipy.optimize import minimize

try:
    import cvxpy as cp
except ImportError:  # pragma: no cover - .venv uses scipy fallback; .venv-qlib uses cvxpy
    cp = None


DEFAULT_LAMBDA_RISK = 1.0
DEFAULT_GAMMA_TURN = 0.25
DEFAULT_BETA_LIMIT = 0.05
DEFAULT_MIN_WEIGHT_PRUNE = 0.002


def compute_causal_style_inputs(
    close_df: pd.DataFrame,
    benchmark_close: pd.Series | None = None,
    *,
    vol_window: int = 30,
    beta_window: int = 60,
    min_beta_periods: int = 30,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """Compute strictly causal daily volatility, shrunk 60d market beta, and market vol."""
    rets = close_df.astype(float).pct_change(fill_method=None)
    vol_df = rets.rolling(vol_window, min_periods=vol_window).std(ddof=1)

    if benchmark_close is not None and len(benchmark_close.dropna()) >= min_beta_periods:
        bm = benchmark_close.reindex(close_df.index).astype(float)
        bm_ret = bm.pct_change(fill_method=None)
    else:
        bm_ret = rets.mean(axis=1)

    bm_var = bm_ret.rolling(beta_window, min_periods=min_beta_periods).var(ddof=1)
    bm_vol = bm_ret.rolling(vol_window, min_periods=min_beta_periods).std(ddof=1)
    cov = rets.rolling(beta_window, min_periods=min_beta_periods).cov(bm_ret)
    raw_beta = cov.div(bm_var.where(bm_var > 1e-12), axis=0)
    beta_df = (0.5 * raw_beta + 0.5 * 1.0).clip(lower=-3.0, upper=3.0).fillna(1.0)
    return vol_df, beta_df, bm_vol


def _renormalize_capped(weights: np.ndarray, gross: float, cap: float) -> np.ndarray:
    """Proportionally rescale non-negative leg weights to sum to ``gross`` within ``cap``."""
    out = np.maximum(0.0, weights.astype(float))
    if gross <= 0 or float(out.sum()) <= 1e-12:
        return np.zeros_like(out)
    active = out > 0
    remaining = float(gross)
    res = np.zeros_like(out)
    while active.any() and remaining > 1e-12:
        sub = out[active]
        s = float(sub.sum())
        if s <= 1e-12:
            break
        prop = sub / s * remaining
        over = prop >= cap - 1e-12
        if not over.any():
            res[active] = prop
            break
        active_idx = np.flatnonzero(active)
        hit_idx = active_idx[over]
        res[hit_idx] = cap
        remaining -= float(len(hit_idx) * cap)
        active[hit_idx] = False
    return res


def _solve_cvxpy(
    alpha: np.ndarray,
    b: np.ndarray,
    m_var_tilde: float,
    idio_tilde: np.ndarray,
    w_prev: np.ndarray,
    long_mask: np.ndarray,
    short_mask: np.ndarray,
    long_gross: float,
    short_gross: float,
    cap_long: float,
    cap_short: float,
    lambda_risk: float,
    gamma_turn: float,
    beta_trials: Iterable[float | None],
) -> np.ndarray | None:
    n = len(alpha)
    w = cp.Variable(n)
    lb = np.where(short_mask, -float(cap_short), 0.0)
    ub = np.where(long_mask, float(cap_long), 0.0)
    beta_port = b @ w
    risk_term = 0.5 * float(lambda_risk) * (
        m_var_tilde * cp.square(beta_port) + cp.sum(cp.multiply(idio_tilde, cp.square(w)))
    )
    turn_term = float(gamma_turn) * cp.norm1(w - w_prev)
    obj = cp.Maximize(alpha @ w - risk_term - turn_term)
    base_cons = [
        w >= lb,
        w <= ub,
        cp.sum(w[long_mask]) == float(long_gross),
        cp.sum(-w[short_mask]) == float(short_gross),
    ]
    for b_lim in beta_trials:
        cons = list(base_cons)
        if b_lim is not None:
            cons.append(beta_port <= float(b_lim))
            cons.append(beta_port >= -float(b_lim))
        prob = cp.Problem(obj, cons)
        for solver in (cp.CLARABEL, cp.OSQP, cp.SCS):
            try:
                prob.solve(solver=solver)
                if prob.status in (cp.OPTIMAL, cp.OPTIMAL_INACCURATE) and w.value is not None:
                    return np.asarray(w.value, dtype=float)
            except Exception:
                continue
    return None


def _solve_scipy_slsqp(
    alpha: np.ndarray,
    b: np.ndarray,
    m_var_tilde: float,
    idio_tilde: np.ndarray,
    w_prev: np.ndarray,
    long_mask: np.ndarray,
    short_mask: np.ndarray,
    long_gross: float,
    short_gross: float,
    cap_long: float,
    cap_short: float,
    lambda_risk: float,
    gamma_turn: float,
    beta_trials: Iterable[float | None],
) -> np.ndarray | None:
    n = len(alpha)
    lam = float(lambda_risk)
    gam = float(gamma_turn)

    def fun_jac(x: np.ndarray) -> tuple[float, np.ndarray]:
        w_v = x[:n]
        dp_v = x[n : 2 * n]
        dn_v = x[2 * n :]
        bw = float(np.dot(b, w_v))
        val = -(
            float(np.dot(alpha, w_v))
            - 0.5 * lam * (m_var_tilde * bw * bw + float(np.sum(idio_tilde * w_v * w_v)))
            - gam * float(np.sum(dp_v + dn_v))
        )
        g_w = -(alpha - lam * m_var_tilde * bw * b - lam * idio_tilde * w_v)
        g_d = np.full(2 * n, gam, dtype=float)
        return val, np.concatenate([g_w, g_d])

    a_eq = np.zeros((2 + n, 3 * n), dtype=float)
    b_eq = np.zeros(2 + n, dtype=float)
    a_eq[0, :n] = long_mask.astype(float)
    b_eq[0] = float(long_gross)
    a_eq[1, :n] = -short_mask.astype(float)
    b_eq[1] = float(short_gross)
    for i in range(n):
        a_eq[2 + i, i] = 1.0
        a_eq[2 + i, n + i] = -1.0
        a_eq[2 + i, 2 * n + i] = 1.0
        b_eq[2 + i] = float(w_prev[i])

    b_row = np.concatenate([b, np.zeros(2 * n, dtype=float)])
    bounds = (
        [
            (
                -float(cap_short) if bool(short_mask[i]) else 0.0,
                float(cap_long) if bool(long_mask[i]) else 0.0,
            )
            for i in range(n)
        ]
        + [(0.0, 2.0)] * (2 * n)
    )
    n_long = max(1, int(long_mask.sum()))
    n_short = max(1, int(short_mask.sum()))
    init_w = np.where(long_mask, float(long_gross) / n_long, np.where(short_mask, -float(short_gross) / n_short, 0.0))
    diff0 = init_w - w_prev
    x0 = np.concatenate([init_w, np.maximum(0.0, diff0), np.maximum(0.0, -diff0)])

    for b_lim in beta_trials:
        cons = [{'type': 'eq', 'fun': lambda x, a=a_eq, rhs=b_eq: a @ x - rhs, 'jac': lambda x, a=a_eq: a}]
        if b_lim is not None:
            lim = float(b_lim)
            cons.append({'type': 'ineq', 'fun': lambda x, r=b_row, l=lim: l - float(np.dot(r, x)), 'jac': lambda x, r=b_row: -r})
            cons.append({'type': 'ineq', 'fun': lambda x, r=b_row, l=lim: l + float(np.dot(r, x)), 'jac': lambda x, r=b_row: r})
        res = minimize(
            fun_jac, x0, jac=True, method='SLSQP', bounds=bounds, constraints=cons,
            options={'ftol': 1e-8, 'maxiter': 250},
        )
        if res.success:
            return res.x[:n].copy()
    return None


def solve_convex_ls_weights(
    symbols: list[str],
    scores: np.ndarray,
    vols: np.ndarray,
    betas: np.ndarray,
    market_vol: float,
    *,
    prev_weights: dict[str, float] | None = None,
    can_short: np.ndarray | None = None,
    long_gross: float = 0.50,
    short_gross: float = 0.50,
    max_name_weight: float = 0.10,
    lambda_risk: float = DEFAULT_LAMBDA_RISK,
    gamma_turn: float = DEFAULT_GAMMA_TURN,
    beta_limit: float | None = DEFAULT_BETA_LIMIT,
    min_weight_prune: float = DEFAULT_MIN_WEIGHT_PRUNE,
) -> dict[str, float]:
    """Solve convex Beta-neutral + L1-turnover L/S allocation on a cross-section."""
    n = len(symbols)
    if n < 2:
        return {}

    raw_s = np.asarray(scores, dtype=float)
    s_mu = float(np.mean(raw_s))
    s_sd = float(np.std(raw_s))
    alpha = np.clip((raw_s - s_mu) / s_sd, -3.0, 3.0) if s_sd > 1e-12 else np.zeros(n, dtype=float)

    short_elig = np.ones(n, dtype=bool) if can_short is None else np.asarray(can_short, dtype=bool)
    long_mask = alpha >= 0.0
    short_mask = (alpha < 0.0) & short_elig
    if int(long_mask.sum()) < 2 or int(short_mask.sum()) < 2:
        med_s = float(np.median(alpha))
        long_mask = alpha >= med_s
        short_mask = (alpha < med_s) & short_elig
    if int(long_mask.sum()) < 1 or int(short_mask.sum()) < 1:
        return {}

    v = np.asarray(vols, dtype=float)
    fin_v = v[np.isfinite(v) & (v > 0)]
    med_v = float(np.median(fin_v)) if len(fin_v) else 0.02
    v = np.where(np.isfinite(v) & (v > 0), v, med_v)
    var_i = v * v
    s0 = max(float(np.median(var_i)), 1e-12)

    b = np.asarray(betas, dtype=float)
    b = np.where(np.isfinite(b), np.clip(b, -3.0, 3.0), 1.0)
    m_var = float(market_vol * market_vol) if (np.isfinite(market_vol) and market_vol > 0) else float(np.median(var_i)) * 0.4
    idio_var = np.maximum(0.20 * var_i, var_i - (b * b) * m_var)

    m_var_tilde = m_var / s0
    idio_tilde = np.maximum(idio_var / s0, 1e-6)

    cap_long = max(float(max_name_weight), float(long_gross) / int(long_mask.sum()) + 1e-5)
    cap_short = max(float(max_name_weight), float(short_gross) / int(short_mask.sum()) + 1e-5)
    w_prev = np.asarray([float((prev_weights or {}).get(sym, 0.0)) for sym in symbols], dtype=float)

    beta_trials: tuple[float | None, ...] = (
        (beta_limit, max(0.15, float(beta_limit) * 3.0), None)
        if beta_limit is not None
        else (None,)
    )

    net = None
    if cp is not None:
        net = _solve_cvxpy(
            alpha, b, m_var_tilde, idio_tilde, w_prev, long_mask, short_mask,
            long_gross, short_gross, cap_long, cap_short,
            lambda_risk, gamma_turn, beta_trials,
        )
    if net is None:
        net = _solve_scipy_slsqp(
            alpha, b, m_var_tilde, idio_tilde, w_prev, long_mask, short_mask,
            long_gross, short_gross, cap_long, cap_short,
            lambda_risk, gamma_turn, beta_trials,
        )
    if net is None:
        return {}

    lp = np.where(long_mask & (net > min_weight_prune), net, 0.0)
    ln = np.where(short_mask & (-net > min_weight_prune), -net, 0.0)
    if float(lp.sum()) <= 1e-8 or float(ln.sum()) <= 1e-8:
        return {}

    lp = _renormalize_capped(lp, long_gross, cap_long)
    ln = _renormalize_capped(ln, short_gross, cap_short)

    out: dict[str, float] = {}
    for i, sym in enumerate(symbols):
        val = round(float(lp[i] - ln[i]), 6)
        if abs(val) > 0.0:
            out[str(sym)] = val
    return out
