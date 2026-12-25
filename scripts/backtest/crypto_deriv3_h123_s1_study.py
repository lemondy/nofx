"""Pre-registered H1 -> H2 -> H3 Validation: Zero-OHLCV 3-Dim Crypto Derivatives Strategy.

Bound to:
  docs/research/2026-12-22-crypto-deriv3-h123-prereg.md
  PREREG_SHA256 = 848a5cec35262a75abe0a13f84c2046ae6cf4e672de35326833765eb90ba0d7a

Strictly seals crypto holdout (2026-05-29+) across all 3 stages.
All portfolio simulations execute through scripts/backtest/nt_engine.py
(NautilusTrader 1.222.0 + QuantStats 0.0.86). Live data/data.db is untouched.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import dataclasses
import datetime as dt
import hashlib
import json
from pathlib import Path
import time
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import evolution_ledger, nas_klines as nk, nt_engine
from scripts.factor_mining import alphapilot_data as ad, panel, quant_targets
from scripts.factor_mining.ensemble import ensemble_scores

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-22-crypto-deriv3-h123-prereg.md"
PREREG_SHA256 = "848a5cec35262a75abe0a13f84c2046ae6cf4e672de35326833765eb90ba0d7a"
RESULTS_JSON = REPO / "docs/research/2026-12-22-crypto-deriv3-h123-results.json"
REPORT_MD = REPO / "docs/research/2026-12-22-crypto-deriv3-h123-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"
OI_PARQUET_DIR = Path("/Volumes/homes/liz/nofx_data/datasets/alphapilot/oi/1h/crypto")

SEALED_HOLDOUT = "2026-05-29"
H1_START, H1_END = "2023-11-01", "2026-05-28"
H1_VAL_START, H1_VAL_END = "2025-05-04", "2026-05-28"
H2_WARMUP, H2_START, H2_END = "2023-12-25", "2024-01-01", "2026-05-28"
H3_WARMUP, H3_START, H3_END = "2023-11-15", "2024-01-01", "2026-05-28"

INITIAL_CAPITAL = 100_000.0
COMM_1X, SLIP_1X = 0.0005, 0.0003
COMM_2X, SLIP_2X = 0.0010, 0.0006
SEED = 20261222
PLACEBO_DRAWS = 20


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _cs_zscore(df: pd.DataFrame, *, clip: float = 3.0, min_names: int = 5) -> pd.DataFrame:
    arr = df.to_numpy(dtype=np.float64, copy=True)
    arr[~np.isfinite(arr)] = np.nan
    cnt = np.sum(np.isfinite(arr), axis=1)
    z = np.full_like(arr, np.nan)
    ok = cnt >= min_names
    if np.any(ok):
        sub = arr[ok]
        with np.errstate(invalid="ignore", divide="ignore"):
            mean = np.nanmean(sub, axis=1, keepdims=True)
            std = np.nanstd(sub, axis=1, ddof=1, keepdims=True)
            zs = (sub - mean) / std
        bad_sub = (~np.isfinite(std[:, 0])) | (std[:, 0] <= 1e-12)
        zs[bad_sub, :] = np.nan
        z[ok] = np.clip(zs, -clip, clip)
    return pd.DataFrame(z, index=df.index, columns=df.columns)


def _safe_log(df: pd.DataFrame) -> pd.DataFrame:
    clean = df.where((df > 0.0) & np.isfinite(df))
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.log(clean)


def _build_3dim_pillars(
    tbr: pd.DataFrame,
    ar: pd.DataFrame,
    tar: pd.DataFrame,
    tpr: pd.DataFrame,
    *,
    smooth_w: int = 3,
    min_names: int = 5,
) -> dict[str, pd.DataFrame]:
    min_p = max(1, (smooth_w + 1) // 2)
    p1_raw = tbr.rolling(smooth_w, min_periods=min_p).mean() - 0.5
    z1 = _cs_zscore(p1_raw, min_names=min_names)

    z_ar = _cs_zscore(_safe_log(ar), min_names=min_names)
    z_tar = _cs_zscore(_safe_log(tar), min_names=min_names)
    p2_stack = np.stack([(-z_ar).to_numpy(dtype=np.float64), (-z_tar).to_numpy(dtype=np.float64)], axis=2)
    with np.errstate(invalid="ignore"):
        p2_cnt = np.sum(np.isfinite(p2_stack), axis=2)
        p2_mean = np.nanmean(p2_stack, axis=2)
    p2_mean[p2_cnt < 1] = np.nan
    z2 = _cs_zscore(pd.DataFrame(p2_mean, index=ar.index, columns=ar.columns), min_names=min_names)

    p3_raw = _safe_log(tpr) - _safe_log(ar)
    z3 = _cs_zscore(p3_raw, min_names=min_names)

    stack3 = np.stack([z1.to_numpy(), z2.to_numpy(), z3.to_numpy()], axis=2)
    with np.errstate(invalid="ignore"):
        cnt3 = np.sum(np.isfinite(stack3), axis=2)
        comp3 = np.nanmean(stack3, axis=2)
    comp3[cnt3 < 2] = np.nan
    comp_df = pd.DataFrame(comp3, index=ar.index, columns=ar.columns)

    stack2 = np.stack([z2.to_numpy(), z3.to_numpy()], axis=2)
    with np.errstate(invalid="ignore"):
        cnt2 = np.sum(np.isfinite(stack2), axis=2)
        comp2 = np.nanmean(stack2, axis=2)
    comp2[cnt2 < 1] = np.nan
    p23_df = pd.DataFrame(comp2, index=ar.index, columns=ar.columns)

    return {"P1_TBR": z1, "P2_CROWD": z2, "P3_DIV": z3, "P2_P3": p23_df, "DERIV3": comp_df}


def _cap_leg(w: pd.Series, gross: float, cap: float) -> pd.Series:
    cur = w.copy().astype(float)
    for _ in range(10):
        over = cur > cap
        if not over.any():
            break
        cur[over] = cap
        rem = gross - float(cur[over].sum())
        under = ~over
        if not under.any() or rem <= 0:
            break
        cur[under] = cur[under] / float(cur[under].sum()) * rem
    return cur


def _build_ew_ls_targets(
    scores: pd.DataFrame,
    mask: pd.DataFrame,
    rebal_dates: pd.DatetimeIndex,
    *,
    quantile: float = 0.20,
    gross: float = 0.50,
    min_universe: int = 10,
    random_rng: np.random.Generator | None = None,
) -> pd.DataFrame:
    out = pd.DataFrame(0.0, index=rebal_dates, columns=scores.columns, dtype=float)
    for d in rebal_dates:
        s = scores.loc[d].where(mask.loc[d])
        s = s[np.isfinite(s)]
        if len(s) < min_universe:
            continue
        if random_rng is not None:
            s = pd.Series(random_rng.standard_normal(len(s)), index=s.index)
        s = s.sort_values(kind="stable")
        k = max(1, int(np.floor(len(s) * quantile)))
        out.loc[d, s.index[-k:]] = gross / k
        out.loc[d, s.index[:k]] = -gross / k
    return out


def _cap_targets_per_side(targets: pd.DataFrame, max_per_side: int = 6, max_name_w: float = 0.10) -> pd.DataFrame:
    out = pd.DataFrame(0.0, index=targets.index, columns=targets.columns, dtype=float)
    for d in targets.index:
        row = targets.loc[d]
        pos = row[row > 0].sort_values(ascending=False)[:max_per_side]
        neg = row[row < 0].sort_values(ascending=True)[:max_per_side]
        if not pos.empty:
            w = _cap_leg(pos / pos.sum() * 0.50, 0.50, max_name_w)
            for s, v in w.items():
                out.at[d, s] = float(v)
        if not neg.empty:
            w = _cap_leg((-neg) / (-neg).sum() * 0.50, 0.50, max_name_w)
            for s, v in w.items():
                out.at[d, s] = -float(v)
    return out


def _norm_eq(eq: pd.Series, target_idx: pd.DatetimeIndex, *, intraday: bool = False) -> pd.Series:
    idx = pd.DatetimeIndex(eq.index)
    t_idx = pd.DatetimeIndex(target_idx)
    if idx.tz is not None:
        idx = idx.tz_convert("UTC").tz_localize(None)
    if t_idx.tz is not None:
        t_idx = t_idx.tz_convert("UTC").tz_localize(None)
    s = pd.Series(eq.to_numpy(dtype=float), index=idx).sort_index()
    s = s[~s.index.duplicated(keep="last")]
    if intraday:
        return s.reindex(t_idx).ffill().dropna()
    return s.reindex(t_idx).dropna()


def _metrics(eq: pd.Series, ppy: int) -> dict[str, Any]:
    m = nt_engine.compute_metrics(eq, periods_per_year=ppy, initial_capital=INITIAL_CAPITAL)
    return {
        "total_return": round(float(m.get("total_return", 0.0)), 6),
        "cagr": round(float(m.get("cagr", 0.0)), 6),
        "sharpe": round(float(m.get("sharpe", 0.0)), 4),
        "calmar": round(float(m.get("calmar", 0.0)), 4),
        "max_drawdown": round(float(m.get("max_drawdown", 0.0)), 6),
        "volatility": round(float(m.get("volatility", 0.0)), 6),
    }


def _paired_weekly_diff(cand_eq: pd.Series, base_eq: pd.Series) -> dict[str, Any]:
    idx = cand_eq.index.intersection(base_eq.index)
    r_c = cand_eq.reindex(idx).pct_change().dropna()
    r_b = base_eq.reindex(idx).pct_change().dropna()
    diff = (r_c - r_b).dropna()
    if diff.empty:
        return {"mean_diff_bps": 0.0, "z_week": None, "n_weeks": 0}
    iso = diff.index.isocalendar()
    grp = diff.groupby([iso.year.to_numpy(), iso.week.to_numpy()]).sum()
    n_w = len(grp)
    if n_w < 2:
        return {"mean_diff_bps": round(float(diff.mean()) * 1e4, 4), "z_week": None, "n_weeks": n_w}
    w_se = float(grp.std(ddof=1) / np.sqrt(n_w))
    z_w = float(grp.mean() / w_se) if w_se > 0 else 0.0
    return {"mean_diff_bps": round(float(diff.mean()) * 1e4, 4), "z_week": round(z_w, 3), "n_weeks": int(n_w)}


def _beta_regression(strat_eq: pd.Series, btc_eq: pd.Series, ew_eq: pd.Series, *, ppy: int) -> dict[str, Any]:
    idx = strat_eq.index.intersection(btc_eq.index).intersection(ew_eq.index)
    rs = strat_eq.reindex(idx).pct_change().dropna()
    rb = btc_eq.reindex(idx).pct_change().reindex(rs.index).dropna()
    re = ew_eq.reindex(idx).pct_change().reindex(rb.index).dropna()
    rs = rs.reindex(re.index)
    if len(rs) < 20:
        return {"alpha_ann": None, "t_alpha": None, "beta_btc": None, "beta_ew_alt": None, "r2": None}
    y = rs.to_numpy(dtype=float)
    X = np.column_stack([np.ones(len(y)), rb.to_numpy(dtype=float), re.to_numpy(dtype=float)])
    coef, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ coef
    # Weekly-clustered SE for alpha
    r_df = pd.Series(resid + coef[0], index=rs.index)
    iso = r_df.index.isocalendar()
    # Approximate CR1 weekly SE on alpha using demeaned residuals
    e_s = pd.Series(resid, index=rs.index)
    XtX_inv = np.linalg.inv(X.T @ X)
    w_scores = defaultdict(lambda: np.zeros(3))
    for i, (yr, wk) in enumerate(zip(iso.year.to_numpy(), iso.week.to_numpy())):
        w_scores[(int(yr), int(wk))] += X[i] * resid[i]
    G = len(w_scores)
    if G >= 2:
        meat = sum(np.outer(v, v) for v in w_scores.values())
        cov = (G / (G - 1)) * XtX_inv @ meat @ XtX_inv
        se_a = float(np.sqrt(max(cov[0, 0], 0.0)))
    else:
        se_a = float(np.std(resid, ddof=3) / np.sqrt(len(y)))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    r2 = 1.0 - float(np.sum(resid ** 2)) / ss_tot if ss_tot > 0 else 0.0
    return {
        "alpha_ann": round(float(coef[0] * ppy), 4),
        "t_alpha": round(float(coef[0] / se_a), 3) if se_a > 0 else None,
        "beta_btc": round(float(coef[1]), 3),
        "beta_ew_alt": round(float(coef[2]), 3),
        "r2": round(float(r2), 3),
    }


def _per_coin_pnl_attribution(fills: list[dict[str, Any]], frames: dict[str, pd.DataFrame], end_ts: pd.Timestamp) -> dict[str, Any]:
    """Exact cash-flow + terminal mark-to-market PnL per symbol from NautilusTrader fills."""
    end_naive = pd.Timestamp(end_ts).tz_localize(None) if pd.Timestamp(end_ts).tz is not None else pd.Timestamp(end_ts)
    cash = defaultdict(float)
    pos = defaultdict(float)
    comm = defaultdict(float)
    for f in fills:
        sym = f["symbol"]
        q = float(f["qty"])
        px = float(f["price"])
        c = float(f["commission"])
        if f["side"] == "BUY":
            cash[sym] -= q * px
            pos[sym] += q
        else:
            cash[sym] += q * px
            pos[sym] -= q
        comm[sym] += c
    pnl: dict[str, float] = {}
    for sym in set(cash) | set(pos):
        end_px = 0.0
        df = frames.get(sym)
        if df is not None and not df.empty:
            idx = pd.DatetimeIndex(df.index)
            if idx.tz is not None:
                idx = idx.tz_convert("UTC").tz_localize(None)
            valid = idx[idx <= end_naive]
            if len(valid) > 0:
                end_px = float(df["close"].iloc[len(valid) - 1])
            else:
                end_px = float(df["close"].iloc[-1])
        pnl[sym] = cash[sym] + pos[sym] * end_px - comm[sym]
    ranked = sorted(pnl.items(), key=lambda kv: kv[1], reverse=True)
    tot_pnl = sum(pnl.values())
    top3 = ranked[:3]
    bot3 = ranked[-3:]
    ex_top3 = tot_pnl - sum(v for _, v in top3)
    return {
        "total_pnl_no_funding": round(tot_pnl, 2),
        "ex_top3_pnl_no_funding": round(ex_top3, 2),
        "ex_top3_ret_pct_approx": round(ex_top3 / INITIAL_CAPITAL * 100.0, 2),
        "top_3": [[s, round(v, 2)] for s, v in top3],
        "bottom_3": [[s, round(v, 2)] for s, v in bot3],
    }


def _compute_bh_equity(close_df: pd.DataFrame, syms: list[str], dates: pd.DatetimeIndex) -> pd.Series:
    idx = pd.DatetimeIndex(dates)
    if idx.tz is not None:
        idx = idx.tz_convert("UTC").tz_localize(None)
    cdf = close_df.copy()
    c_idx = pd.DatetimeIndex(cdf.index)
    if c_idx.tz is not None:
        c_idx = c_idx.tz_convert("UTC").tz_localize(None)
    cdf.index = c_idx
    sub = cdf.reindex(index=idx, columns=[s for s in syms if s in cdf.columns])
    rets = sub.pct_change(fill_method=None)
    # Cross-sectional mean of available daily returns (rebalanced equal-weight benchmark).
    ew_r = rets.mean(axis=1, skipna=True).fillna(0.0)
    eq = INITIAL_CAPITAL * (1.0 + ew_r).cumprod()
    return eq


def _placebo_p(placebo_srs: list[float], obs_sr: float) -> float:
    return round(float((sum(1 for p in placebo_srs if p >= obs_sr) + 1) / (len(placebo_srs) + 1)), 4)


def _classify_arm(
    m1: dict[str, Any],
    m2: dict[str, Any],
    paired_vs_base: dict[str, Any],
    placebo_p: float | None,
    ex_top3_ret_pct: float,
    beta_reg: dict[str, Any],
    *,
    break_even_bps: float | None = None,
) -> str:
    z = float(paired_vs_base.get("z_week") or 0.0)
    d_bps = float(paired_vs_base.get("mean_diff_bps") or 0.0)
    t_a = float(beta_reg.get("t_alpha") or 0.0)
    be_ok = True if break_even_bps is None else (break_even_bps >= 16.0)
    pl_ok = True if placebo_p is None else (placebo_p <= 0.10)
    if m1["total_return"] > 0 and m1["sharpe"] > 0 and z >= 1.65 and pl_ok and m2["total_return"] > 0 and ex_top3_ret_pct > 0 and be_ok:
        return "screen_pass"
    if (d_bps > 0 or t_a >= 1.5) and (break_even_bps is None or break_even_bps >= 8.0):
        return "partial"
    return "fail"


def _load_core_crypto(root: Path) -> tuple[panel.Panels, dict[str, pd.DataFrame], pd.DataFrame]:
    cp = panel.load_panels("crypto", root)
    keep = cp.mask.index < pd.Timestamp(SEALED_HOLDOUT)
    cp = panel.Panels(
        fields={k: v.loc[keep] for k, v in cp.fields.items()},
        mask=cp.mask.loc[keep],
        benchmark_close=cp.benchmark_close.loc[keep] if cp.benchmark_close is not None else None,
        benchmark_open=cp.benchmark_open.loc[keep] if cp.benchmark_open is not None else None,
        meta=dict(cp.meta),
        windows=dict(cp.windows),
    )
    ap_fields = ad.load_crypto_ap_fields(cp.mask.index, cp.mask.columns, root=root)
    tbv_dir = root / "crypto" / "alt_daily" / "taker_buy_volume"
    tbv_map = {str(s): panel._read_alt(tbv_dir / f"{s}.json").reindex(cp.mask.index) for s in cp.mask.columns}
    tbv_df = pd.DataFrame(tbv_map, index=cp.mask.index, dtype=np.float64)
    vol_df = cp.fields["volume"].where(cp.fields["volume"] > 0.0)
    tbr_df = (tbv_df / vol_df).clip(0.0, 1.0)
    return cp, ap_fields, tbr_df


def _build_frames_rates_sub(cp: panel.Panels, targets: pd.DataFrame, full_dates: pd.DatetimeIndex):
    syms = list(targets.columns[targets.ne(0).any()])
    if not syms:
        syms = list(targets.columns[:1])
    frames, rates = {}, {}
    funding = cp.fields.get("funding")
    for s in syms:
        df = pd.DataFrame({k: cp.fields[k][s] for k in ("open", "high", "low", "close", "volume")}, index=cp.mask.index).loc[full_dates].dropna()
        if df.empty:
            continue
        frames[s] = df
        if funding is not None:
            r = funding[s].reindex(full_dates).dropna()
            rates[s] = {d.date(): float(v) for d, v in r.items() if np.isfinite(v)}
    keep_cols = [s for s in syms if s in frames]
    return frames, rates, targets[keep_cols]


def run_h1(root: Path) -> dict[str, Any]:
    print("=== H1: ZERO-OHLCV 3-DIM DAILY/H3 STRATEGY (CORE 100, holdout sealed) ===", flush=True)
    cp, ap_fields, tbr_df = _load_core_crypto(root)
    ar = ap_fields["ap_account_ratio"]
    tar = ap_fields["ap_top_account_ratio"]
    tpr = ap_fields["ap_top_position_ratio"]

    pillars = _build_3dim_pillars(tbr_df, ar, tar, tpr, smooth_w=3, min_names=5)
    dates = cp.mask.index[(cp.mask.index >= pd.Timestamp(H1_START)) & (cp.mask.index <= pd.Timestamp(H1_END))]
    val_dates = cp.mask.index[(cp.mask.index >= pd.Timestamp(H1_VAL_START)) & (cp.mask.index <= pd.Timestamp(H1_VAL_END))]
    rebal_dates = dates[::3]
    val_rebal = val_dates[::3]

    alt_syms = [s for s in cp.mask.columns if s != "BTCUSDT"]
    btc_bh = _compute_bh_equity(cp.fields["close"], ["BTCUSDT"], dates)
    ew_alt_bh = _compute_bh_equity(cp.fields["close"], alt_syms, dates)
    btc_bh_val = _compute_bh_equity(cp.fields["close"], ["BTCUSDT"], val_dates)
    ew_alt_val = _compute_bh_equity(cp.fields["close"], alt_syms, val_dates)

    # Coverage stats on H1 window
    cov = {
        k: round(float(df.loc[dates].notna().mean().mean()) * 100.0, 1)
        for k, df in [("tbr", tbr_df), ("ar", ar), ("tar", tar), ("tpr", tpr), ("DERIV3", pillars["DERIV3"])]
    }
    print(f"  H1 coverage ({dates[0].date()}..{dates[-1].date()}): {cov}", flush=True)
    print(f"  Benchmarks full: BTC={float(btc_bh.iloc[-1]/INITIAL_CAPITAL-1)*100:+.2f}%, EW_ALT={float(ew_alt_bh.iloc[-1]/INITIAL_CAPITAL-1)*100:+.2f}%", flush=True)
    print(f"  Benchmarks val : BTC={float(btc_bh_val.iloc[-1]/INITIAL_CAPITAL-1)*100:+.2f}%, EW_ALT={float(ew_alt_val.iloc[-1]/INITIAL_CAPITAL-1)*100:+.2f}%", flush=True)

    # Live baseline (frozen f_0260be50 ls_invvol_protected_v1)
    factors, _ = quant_targets._load_frozen(root)
    live_scores = ensemble_scores(factors, cp)
    t_live_full, _, _ = quant_targets._historical_targets(cp, live_scores, factors, dates)
    t_live_rebal = t_live_full.loc[rebal_dates]
    t_deriv_full, _, _ = quant_targets._historical_targets(cp, pillars["DERIV3"], factors, dates)
    t_deriv_prot = t_deriv_full.loc[rebal_dates]
    t_deriv_cap6 = _cap_targets_per_side(t_deriv_prot, max_per_side=6)
    t_deriv_bare = _build_ew_ls_targets(pillars["DERIV3"], cp.mask, rebal_dates)

    def _run_crypto_arm(tgt_rebal: pd.DataFrame, win_dates: pd.DatetimeIndex, *, comm: float, slip: float, stops: float) -> dict[str, Any]:
        frames, rates, t_sub = _build_frames_rates_sub(cp, tgt_rebal, win_dates)
        ov = nt_engine.PortfolioRiskOverlay(long_stop_pct=stops, short_stop_pct=stops, horizon=3) if stops > 0 else None
        carry = nt_engine.CarryConfig(market="crypto", funding_rates=rates)
        res = nt_engine.run_portfolio(
            frames, t_sub, market="crypto", bar_interval="1d", initial_capital=INITIAL_CAPITAL,
            execution="next_open", commission=comm, slippage=slip, leverage=1.0, carry=carry, risk_overlay=ov, periods_per_year=365,
        )
        eq = _norm_eq(res["equity"], win_dates)
        em = _metrics(eq, 365)
        em["fills"] = int(res["fill_count"])
        em["funding_paid"] = round(float((res.get("carry") or {}).get("total_carry_paid", 0.0)), 2)
        em["attr"] = _per_coin_pnl_attribution(res["fills"], frames, win_dates[-1])
        em["equity"] = eq
        return em

    # Full 2023-11..2026-05 runs (1x & 2x)
    base_full = _run_crypto_arm(t_live_rebal, dates, comm=COMM_1X, slip=SLIP_1X, stops=0.20)
    arms_spec = [
        ("H1_DERIV3_PROT", t_deriv_prot, 0.20),
        ("H1_DERIV3_BARE", t_deriv_bare, 0.0),
        ("H1_DERIV3_CAP6", t_deriv_cap6, 0.20),
    ]
    full_arms = {"CRYPTO_LIVE_BASE": base_full}
    val_arms = {"CRYPTO_LIVE_BASE": _run_crypto_arm(t_live_rebal.loc[(t_live_rebal.index >= val_dates[0]) & (t_live_rebal.index <= val_dates[-1])], val_dates, comm=COMM_1X, slip=SLIP_1X, stops=0.20)}
    cost2x: dict[str, Any] = {}
    paired_full: dict[str, Any] = {}
    paired_val: dict[str, Any] = {}
    beta_full: dict[str, Any] = {}

    for name, tgt_r, st in arms_spec:
        r1 = _run_crypto_arm(tgt_r, dates, comm=COMM_1X, slip=SLIP_1X, stops=st)
        r2 = _run_crypto_arm(tgt_r, dates, comm=COMM_2X, slip=SLIP_2X, stops=st)
        t_val_r = tgt_r.loc[(tgt_r.index >= val_dates[0]) & (tgt_r.index <= val_dates[-1])]
        rv = _run_crypto_arm(t_val_r, val_dates, comm=COMM_1X, slip=SLIP_1X, stops=st)
        full_arms[name] = r1
        val_arms[name] = rv
        cost2x[name] = {k: r2[k] for k in ("total_return", "sharpe", "max_drawdown", "funding_paid")}
        paired_full[name] = _paired_weekly_diff(r1["equity"], base_full["equity"])
        paired_val[name] = _paired_weekly_diff(rv["equity"], val_arms["CRYPTO_LIVE_BASE"]["equity"])
        beta_full[name] = _beta_regression(r1["equity"], btc_bh, ew_alt_bh, ppy=365)
        print(
            f"  [{name:15s}] full={r1['total_return']*100:+6.2f}% SR={r1['sharpe']:+.3f} DD={r1['max_drawdown']*100:+.2f}% "
            f"| 2x={r2['total_return']*100:+6.2f}% | val={rv['total_return']*100:+6.2f}% SR={rv['sharpe']:+.3f} "
            f"| ex3={r1['attr']['ex_top3_ret_pct_approx']:+.1f}% | α={beta_full[name]['alpha_ann']} (t={beta_full[name]['t_alpha']})",
            flush=True,
        )

    # Non-K Single-pillar diagnostics (bare EW, full + val + 2x check)
    pillar_diag: dict[str, Any] = {}
    for pname in ("P1_TBR", "P2_CROWD", "P3_DIV", "P2_P3"):
        tp = _build_ew_ls_targets(pillars[pname], cp.mask, rebal_dates)
        rp = _run_crypto_arm(tp, dates, comm=COMM_1X, slip=SLIP_1X, stops=0.0)
        rp_v = _run_crypto_arm(tp.loc[(tp.index >= val_dates[0]) & (tp.index <= val_dates[-1])], val_dates, comm=COMM_1X, slip=SLIP_1X, stops=0.0)
        rp_2 = _run_crypto_arm(tp, dates, comm=COMM_2X, slip=SLIP_2X, stops=0.0)
        br = _beta_regression(rp["equity"], btc_bh, ew_alt_bh, ppy=365)
        pillar_diag[pname] = {
            "total_return": rp["total_return"], "sharpe": rp["sharpe"], "max_drawdown": rp["max_drawdown"],
            "val_return": rp_v["total_return"], "val_sharpe": rp_v["sharpe"], "cost2x_return": rp_2["total_return"],
            "funding_paid": rp["funding_paid"], "alpha_ann": br["alpha_ann"], "t_alpha": br["t_alpha"],
            "beta_ew_alt": br["beta_ew_alt"], "ex_top3_ret_pct_approx": rp["attr"]["ex_top3_ret_pct_approx"],
            "top_3": rp["attr"]["top_3"],
        }
        print(f"  [diag {pname:8s}] full={rp['total_return']*100:+6.2f}% SR={rp['sharpe']:+.3f} 2x={rp_2['total_return']*100:+6.2f}% val={rp_v['total_return']*100:+6.2f}% (SR={rp_v['sharpe']:+.3f}) ex3={rp['attr']['ex_top3_ret_pct_approx']:+.1f}% α={br['alpha_ann']} (t={br['t_alpha']})", flush=True)

    # 20x matched random-score placebos (bare EW, fast single session!)
    frames_all, rates_all, _ = _build_frames_rates_sub(cp, pd.DataFrame(1.0, index=rebal_dates[:1], columns=cp.mask.columns), dates)
    carry_all = nt_engine.CarryConfig(market="crypto", funding_rates=rates_all)
    pl_srs: list[float] = []
    with nt_engine.PortfolioEngineSession(
        frames_all, market="crypto", bar_interval="1d", initial_capital=INITIAL_CAPITAL,
        execution="next_open", commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=carry_all, periods_per_year=365,
    ) as sess:
        for idx in range(PLACEBO_DRAWS):
            rng = np.random.default_rng(SEED + idx)
            tp = _build_ew_ls_targets(pillars["DERIV3"], cp.mask, rebal_dates, random_rng=rng)
            cols = [c for c in tp.columns if c in frames_all]
            rr = sess.run(tp[cols], compute_full_metrics=False)
            em = _metrics(_norm_eq(rr["equity"], dates), 365)
            pl_srs.append(em["sharpe"])
    placebo = {
        "draws": PLACEBO_DRAWS,
        "median_sharpe": round(float(np.median(pl_srs)), 4),
        "p_prot": _placebo_p(pl_srs, full_arms["H1_DERIV3_PROT"]["sharpe"]),
        "p_bare": _placebo_p(pl_srs, full_arms["H1_DERIV3_BARE"]["sharpe"]),
        "p_cap6": _placebo_p(pl_srs, full_arms["H1_DERIV3_CAP6"]["sharpe"]),
    }
    print(f"  Placebo ({PLACEBO_DRAWS}x): med_SR={placebo['median_sharpe']:+.3f} p_prot={placebo['p_prot']} p_bare={placebo['p_bare']} p_cap6={placebo['p_cap6']}", flush=True)

    verdicts = {
        "H1_DERIV3_PROT": _classify_arm(full_arms["H1_DERIV3_PROT"], cost2x["H1_DERIV3_PROT"], paired_full["H1_DERIV3_PROT"], placebo["p_prot"], full_arms["H1_DERIV3_PROT"]["attr"]["ex_top3_ret_pct_approx"], beta_full["H1_DERIV3_PROT"]),
        "H1_DERIV3_BARE": _classify_arm(full_arms["H1_DERIV3_BARE"], cost2x["H1_DERIV3_BARE"], paired_full["H1_DERIV3_BARE"], placebo["p_bare"], full_arms["H1_DERIV3_BARE"]["attr"]["ex_top3_ret_pct_approx"], beta_full["H1_DERIV3_BARE"]),
        "H1_DERIV3_CAP6": _classify_arm(full_arms["H1_DERIV3_CAP6"], cost2x["H1_DERIV3_CAP6"], paired_full["H1_DERIV3_CAP6"], placebo["p_cap6"], full_arms["H1_DERIV3_CAP6"]["attr"]["ex_top3_ret_pct_approx"], beta_full["H1_DERIV3_CAP6"]),
    }
    strip = lambda d: {k: {kk: vv for kk, vv in v.items() if kk != "equity"} for k, v in d.items()}
    return {
        "window_full": [H1_START, H1_END],
        "window_val": [H1_VAL_START, H1_VAL_END],
        "coverage_pct": cov,
        "benchmarks": {
            "full": {"BTC_BH": round(float(btc_bh.iloc[-1]/INITIAL_CAPITAL - 1), 4), "EW_ALT_BH": round(float(ew_alt_bh.iloc[-1]/INITIAL_CAPITAL - 1), 4)},
            "val": {"BTC_BH": round(float(btc_bh_val.iloc[-1]/INITIAL_CAPITAL - 1), 4), "EW_ALT_BH": round(float(ew_alt_val.iloc[-1]/INITIAL_CAPITAL - 1), 4)},
        },
        "full_arms": strip(full_arms),
        "val_arms": strip(val_arms),
        "cost_2x": cost2x,
        "paired_vs_live_full": paired_full,
        "paired_vs_live_val": paired_val,
        "beta_full": beta_full,
        "pillar_diag": pillar_diag,
        "placebo": placebo,
        "verdicts": verdicts,
    }


def _load_oi_4h_map(target_coins: set[str], start_ym: str, end_ym: str) -> dict[str, pd.DataFrame]:
    """Load AlphaPilot 1h OI parquets strictly at 4h bar closes (UTC hours 03,07,11,15,19,23 -> bar open = dt - 3h)."""
    parts = []
    for pf in sorted(OI_PARQUET_DIR.glob("*.parquet")):
        ym = pf.stem
        if ym < start_ym or ym > end_ym:
            continue
        df = pd.read_parquet(pf, columns=["datetime", "coin", "top_account_ratio", "top_position_ratio", "account_ratio"])
        df = df[df["coin"].isin(target_coins)].copy()
        if df.empty:
            continue
        dts = pd.to_datetime(df["datetime"], utc=True)
        # Keep only the closing hour snapshot of each 4h bar (03,07,11,15,19,23 UTC).
        df = df[dts.dt.hour.isin((3, 7, 11, 15, 19, 23))].copy()
        df["bar_open"] = pd.to_datetime(df["datetime"], utc=True) - pd.Timedelta(hours=3)
        df = df[df["bar_open"] < pd.Timestamp(SEALED_HOLDOUT, tz="UTC")]
        parts.append(df[["bar_open", "coin", "account_ratio", "top_account_ratio", "top_position_ratio"]])
    if not parts:
        return {}
    big = pd.concat(parts, ignore_index=True).drop_duplicates(subset=["bar_open", "coin"], keep="last")
    out = {}
    for col in ("account_ratio", "top_account_ratio", "top_position_ratio"):
        out[col] = big.pivot(index="bar_open", columns="coin", values=col).sort_index()
    return out


def run_h2(root: Path) -> dict[str, Any]:
    print("=== H2: 4H INTRADAY ORDER-FLOW & POSITIONING REVERSAL (CORE 100, holdout sealed) ===", flush=True)
    syms = sorted(p.stem for p in (root / "crypto" / "daily").glob("*.json"))
    coin_map = {s: ad._crypto_symbol_to_ap_coin(s)[0] for s in syms}
    target_coins = set(coin_map.values())

    oi_piv = _load_oi_4h_map(target_coins, "2023-12", "2026-05")
    start_ms = int(pd.Timestamp(H2_WARMUP, tz="UTC").timestamp() * 1000)
    end_ms = int(pd.Timestamp(SEALED_HOLDOUT, tz="UTC").timestamp() * 1000) - 1

    cfg = dataclasses.replace(nk.load_config(), timeout=60.0)
    frames_4h: dict[str, pd.DataFrame] = {}
    tbr_cols: dict[str, pd.Series] = {}
    close_cols: dict[str, pd.Series] = {}
    with nk.ReadOnlyMysqlClient(cfg) as cli:
        for sym in syms:
            cols, rows = cli.query(
                f"SELECT open_time, open, high, low, close, volume, taker_buy_volume "
                f"FROM crypto_klines WHERE market='binance_um' AND symbol='{sym}' AND `interval`='4h' "
                f"AND open_time >= {start_ms} AND open_time <= {end_ms} ORDER BY open_time"
            )
            if not rows:
                continue
            df = pd.DataFrame(rows, columns=cols)
            idx = pd.to_datetime(df["open_time"].astype("int64"), unit="ms", utc=True)
            for c in ("open", "high", "low", "close", "volume", "taker_buy_volume"):
                df[c] = pd.to_numeric(df[c], errors="coerce")
            bar_df = pd.DataFrame(
                {"open": df["open"].to_numpy(), "high": df["high"].to_numpy(), "low": df["low"].to_numpy(),
                 "close": df["close"].to_numpy(), "volume": df["volume"].to_numpy()},
                index=idx,
            )
            bar_df = bar_df[~bar_df.index.duplicated(keep="last")].sort_index()
            frames_4h[sym] = bar_df
            vol = bar_df["volume"].where(bar_df["volume"] > 0.0)
            tbv = pd.Series(df["taker_buy_volume"].to_numpy(), index=idx)
            tbv = tbv[~tbv.index.duplicated(keep="last")].sort_index()
            tbr_cols[sym] = (tbv / vol).clip(0.0, 1.0)
            close_cols[sym] = bar_df["close"]

    all_idx = pd.DatetimeIndex(sorted(set().union(*(f.index for f in frames_4h.values()))))
    eval_idx = all_idx[(all_idx >= pd.Timestamp(H2_START, tz="UTC")) & (all_idx < pd.Timestamp(SEALED_HOLDOUT, tz="UTC"))]
    active_syms = sorted(frames_4h.keys())

    tbr_df = pd.DataFrame({s: tbr_cols[s].reindex(all_idx) for s in active_syms}, index=all_idx)
    close_df = pd.DataFrame({s: close_cols[s].reindex(all_idx) for s in active_syms}, index=all_idx)
    mask_df = close_df.notna() & close_df.gt(0.0)
    ar_df = pd.DataFrame({s: oi_piv["account_ratio"][coin_map[s]].reindex(all_idx) for s in active_syms if coin_map[s] in oi_piv["account_ratio"].columns}, index=all_idx)
    tar_df = pd.DataFrame({s: oi_piv["top_account_ratio"][coin_map[s]].reindex(all_idx) for s in active_syms if coin_map[s] in oi_piv["top_account_ratio"].columns}, index=all_idx)
    tpr_df = pd.DataFrame({s: oi_piv["top_position_ratio"][coin_map[s]].reindex(all_idx) for s in active_syms if coin_map[s] in oi_piv["top_position_ratio"].columns}, index=all_idx)
    ar_df = ar_df.reindex(columns=active_syms)
    tar_df = tar_df.reindex(columns=active_syms)
    tpr_df = tpr_df.reindex(columns=active_syms)

    # Funding rates from cached daily files (strictly applied to Nautilus CarryFundingModule)
    cp_f = panel.load_panels("crypto", root)
    funding_rates = {}
    if "funding" in cp_f.fields:
        for s in active_syms:
            if s in cp_f.fields["funding"].columns:
                sr = cp_f.fields["funding"][s].loc[cp_f.mask.index < pd.Timestamp(SEALED_HOLDOUT)].dropna()
                funding_rates[s] = {d.date(): float(v) for d, v in sr.items() if np.isfinite(v)}
    carry = nt_engine.CarryConfig(market="crypto", funding_rates=funding_rates)

    # Restrict frames strictly to eval window for NT runs
    eval_frames = {s: frames_4h[s].loc[(frames_4h[s].index >= eval_idx[0]) & (frames_4h[s].index <= eval_idx[-1])] for s in active_syms}
    eval_frames = {s: f for s, f in eval_frames.items() if len(f) > 50}
    btc_bh = _compute_bh_equity(close_df, ["BTCUSDT"], eval_idx)
    ew_alt_bh = _compute_bh_equity(close_df, [s for s in active_syms if s != "BTCUSDT"], eval_idx)

    # Pillars: W=1 (4h) and W=6 (24h)
    p4 = _build_3dim_pillars(tbr_df, ar_df, tar_df, tpr_df, smooth_w=1, min_names=5)["DERIV3"].reindex(eval_idx)
    p24 = _build_3dim_pillars(tbr_df, ar_df, tar_df, tpr_df, smooth_w=6, min_names=5)["DERIV3"].reindex(eval_idx)
    m_eval = mask_df.reindex(eval_idx)

    t4 = _build_ew_ls_targets(p4, m_eval, eval_idx, quantile=0.20, gross=0.50)
    rebal_24 = eval_idx[eval_idx.hour == 0]
    t24 = _build_ew_ls_targets(p24, m_eval, rebal_24, quantile=0.20, gross=0.50)

    def _run_4h(sess_obj, tgt: pd.DataFrame, *, keep_eq: bool = True) -> dict[str, Any]:
        cols = [c for c in tgt.columns if c in eval_frames and (tgt[c].abs() > 0).any()]
        res = sess_obj.run(tgt[cols], compute_full_metrics=False)
        eq = _norm_eq(res["equity"], eval_idx, intraday=True)
        if eq.empty:
            raise RuntimeError(f"4h equity empty! raw_idx={res['equity'].index[:3]} vs eval_idx={eval_idx[:3]}")
        em = _metrics(eq, 2190)
        em["fills"] = int(res["fill_count"])
        em["turnover_usd"] = round(float(res["turnover"]), 2)
        em["funding_paid"] = round(float((res.get("carry") or {}).get("total_carry_paid", 0.0)), 2)
        em["commission_paid"] = round(float(res["commission"]), 2)
        if keep_eq:
            em["equity"] = eq
        return em

    # Reuse 3 sessions (gross, net 1x + 20x placebos, net 2x) instead of rebuilding bars 26 times.
    with nt_engine.PortfolioEngineSession(
        eval_frames, market="crypto", bar_interval="4h", initial_capital=INITIAL_CAPITAL,
        execution="next_open", commission=0.0, slippage=0.0, leverage=1.0, carry=carry, periods_per_year=2190,
    ) as sess_g:
        r4_gross = _run_4h(sess_g, t4)
        r24_gross = _run_4h(sess_g, t24)
    print(f"  H2 gross done: 4h={r4_gross['total_return']*100:+.2f}% 24h={r24_gross['total_return']*100:+.2f}%", flush=True)

    with nt_engine.PortfolioEngineSession(
        eval_frames, market="crypto", bar_interval="4h", initial_capital=INITIAL_CAPITAL,
        execution="next_open", commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=carry, periods_per_year=2190,
    ) as sess_1:
        r4_net1 = _run_4h(sess_1, t4)
        r24_net1 = _run_4h(sess_1, t24)
        pl_srs_24: list[float] = []
        for idx_i in range(PLACEBO_DRAWS):
            rng = np.random.default_rng(SEED + 200 + idx_i)
            tp = _build_ew_ls_targets(p24, m_eval, rebal_24, random_rng=rng)
            pl_srs_24.append(_run_4h(sess_1, tp, keep_eq=False)["sharpe"])
    print(f"  H2 net1x + 20x placebos done: 4h={r4_net1['total_return']*100:+.2f}% 24h={r24_net1['total_return']*100:+.2f}%", flush=True)

    with nt_engine.PortfolioEngineSession(
        eval_frames, market="crypto", bar_interval="4h", initial_capital=INITIAL_CAPITAL,
        execution="next_open", commission=COMM_2X, slippage=SLIP_2X, leverage=1.0, carry=carry, periods_per_year=2190,
    ) as sess_2:
        r4_net2 = _run_4h(sess_2, t4)
        r24_net2 = _run_4h(sess_2, t24)

    be_4h = ((float(r4_gross["equity"].iloc[-1]) - INITIAL_CAPITAL) / max(r4_gross["turnover_usd"] / 2.0, 1.0)) * 1e4
    be_24h = ((float(r24_gross["equity"].iloc[-1]) - INITIAL_CAPITAL) / max(r24_gross["turnover_usd"] / 2.0, 1.0)) * 1e4

    b4 = _beta_regression(r4_net1["equity"], btc_bh, ew_alt_bh, ppy=2190)
    b24 = _beta_regression(r24_net1["equity"], btc_bh, ew_alt_bh, ppy=2190)
    p24_val = _placebo_p(pl_srs_24, r24_net1["sharpe"])
    print(f"  [H2_DERIV3_4H ] gross={r4_gross['total_return']*100:+6.2f}% net1={r4_net1['total_return']*100:+6.2f}% net2={r4_net2['total_return']*100:+6.2f}% BE={be_4h:+.1f}bps RT fills={r4_net1['fills']}", flush=True)
    print(f"  [H2_DERIV3_24H] gross={r24_gross['total_return']*100:+6.2f}% net1={r24_net1['total_return']*100:+6.2f}% net2={r24_net2['total_return']*100:+6.2f}% BE={be_24h:+.1f}bps RT placebo_p={p24_val}", flush=True)

    strip1 = lambda x: {k: v for k, v in x.items() if k != "equity"}
    verdicts = {
        "H2_DERIV3_4H": _classify_arm(r4_net1, r4_net2, {"mean_diff_bps": r4_net1["total_return"]*100, "z_week": 0.0}, None, r4_net1["total_return"]*100, b4, break_even_bps=be_4h),
        "H2_DERIV3_24H": _classify_arm(r24_net1, r24_net2, {"mean_diff_bps": r24_net1["total_return"]*100, "z_week": 0.0}, p24_val, r24_net1["total_return"]*100, b24, break_even_bps=be_24h),
    }
    return {
        "window": [H2_START, H2_END],
        "active_symbols": len(eval_frames),
        "bars": len(eval_idx),
        "benchmarks": {"BTC_BH": round(float(btc_bh.iloc[-1]/INITIAL_CAPITAL - 1), 4), "EW_ALT_BH": round(float(ew_alt_bh.iloc[-1]/INITIAL_CAPITAL - 1), 4)},
        "H2_DERIV3_4H": {"gross": strip1(r4_gross), "net_1x": strip1(r4_net1), "net_2x": strip1(r4_net2), "break_even_rt_bps": round(be_4h, 2), "beta": b4},
        "H2_DERIV3_24H": {"gross": strip1(r24_gross), "net_1x": strip1(r24_net1), "net_2x": strip1(r24_net2), "break_even_rt_bps": round(be_24h, 2), "beta": b24, "placebo_med_sr": round(float(np.median(pl_srs_24)), 4), "placebo_p": p24_val},
        "verdicts": verdicts,
    }


def run_h3(root: Path) -> dict[str, Any]:
    print("=== H3: WIDE BINANCE USDT-M UNIVERSE (~500 COINS) VS CORE 100 & SURVIVORSHIP AUDIT ===", flush=True)
    core_syms = {p.stem for p in (root / "crypto" / "daily").glob("*.json")}
    start_ms = int(pd.Timestamp(H3_WARMUP, tz="UTC").timestamp() * 1000)
    end_ms = int(pd.Timestamp(SEALED_HOLDOUT, tz="UTC").timestamp() * 1000) - 1

    # 1. Enumerate all genuine USDT-M perpetuals in NAS MySQL (exclude quarterly _* and *SETTLED aliases)
    cfg = dataclasses.replace(nk.load_config(), timeout=60.0)
    with nk.ReadOnlyMysqlClient(cfg) as cli:
        _, srows = cli.query(
            "SELECT symbol, MAX(open_time) AS mx FROM crypto_klines "
            "WHERE market='binance_um' AND `interval`='1d' GROUP BY symbol"
        )
    all_perp = []
    delisted_syms = []
    cutoff_delist = int(pd.Timestamp("2026-05-01", tz="UTC").timestamp() * 1000)
    for sym, mx in srows:
        s = str(sym)
        if not s.endswith("USDT") or "_" in s or "SETTLED" in s:
            continue
        all_perp.append(s)
        if int(mx) < cutoff_delist:
            delisted_syms.append(s)
    coin_map = {s: ad._crypto_symbol_to_ap_coin(s)[0] for s in all_perp}
    all_coins = set(coin_map.values())

    # 2. Aggregate daily OI snapshots from NAS parquets (2023-11..2026-05, strictly < 2026-05-29)
    parts = []
    for pf in sorted(OI_PARQUET_DIR.glob("*.parquet")):
        ym = pf.stem
        if ym < "2023-11" or ym > "2026-05":
            continue
        df = pd.read_parquet(pf, columns=["datetime", "coin", "account_ratio", "top_account_ratio", "top_position_ratio"])
        df = df[df["coin"].isin(all_coins)].copy()
        if df.empty:
            continue
        df["date"] = pd.to_datetime(df["datetime"], utc=True).dt.tz_localize(None).dt.normalize()
        df = df[df["date"] < pd.Timestamp(SEALED_HOLDOUT)]
        df = df.sort_values("datetime").groupby(["coin", "date"], sort=False).last().reset_index()
        parts.append(df[["date", "coin", "account_ratio", "top_account_ratio", "top_position_ratio"]])
    oi_big = pd.concat(parts, ignore_index=True).drop_duplicates(subset=["date", "coin"], keep="last")
    oi_coins = set(oi_big["coin"].unique())
    overlap_syms = sorted(s for s in all_perp if coin_map[s] in oi_coins)
    overlap_delisted = [s for s in overlap_syms if s in set(delisted_syms)]
    print(f"  NAS 1d perps={len(all_perp)} (delisted={len(delisted_syms)}), overlap with AP OI={len(overlap_syms)} (delisted_in_overlap={len(overlap_delisted)})", flush=True)

    # 3. Bulk load 1d OHLCV + quote_volume + taker_buy_volume for overlap_syms from NAS MySQL
    frames_1d: dict[str, pd.DataFrame] = {}
    tbr_cols, qvol_cols, close_cols = {}, {}, {}
    with nk.ReadOnlyMysqlClient(cfg) as cli:
        for i in range(0, len(overlap_syms), 40):
            chunk = overlap_syms[i : i + 40]
            in_sql = ",".join(f"'{s}'" for s in chunk)
            cols, rows = cli.query(
                f"SELECT symbol, open_time, open, high, low, close, volume, quote_volume, taker_buy_volume "
                f"FROM crypto_klines WHERE market='binance_um' AND `interval`='1d' "
                f"AND symbol IN ({in_sql}) AND open_time >= {start_ms} AND open_time <= {end_ms} ORDER BY symbol, open_time"
            )
            if not rows:
                continue
            df = pd.DataFrame(rows, columns=cols)
            for c in ("open", "high", "low", "close", "volume", "quote_volume", "taker_buy_volume"):
                df[c] = pd.to_numeric(df[c], errors="coerce")
            df["date"] = pd.to_datetime(df["open_time"].astype("int64"), unit="ms", utc=True).dt.tz_localize(None).dt.normalize()
            for sym, grp in df.groupby("symbol", sort=False):
                grp = grp.drop_duplicates(subset=["date"], keep="last").set_index("date").sort_index()
                if len(grp) < 20:
                    continue
                frames_1d[sym] = grp[["open", "high", "low", "close", "volume"]]
                vol = grp["volume"].where(grp["volume"] > 0.0)
                tbr_cols[sym] = (grp["taker_buy_volume"] / vol).clip(0.0, 1.0)
                qvol_cols[sym] = grp["quote_volume"]
                close_cols[sym] = grp["close"]

    active_syms = sorted(frames_1d.keys())
    all_dates = pd.DatetimeIndex(sorted(set().union(*(f.index for f in frames_1d.values()))))
    eval_dates = all_dates[(all_dates >= pd.Timestamp(H3_START)) & (all_dates <= pd.Timestamp(H3_END))]
    rebal_dates = eval_dates[::3]

    tbr_df = pd.DataFrame({s: tbr_cols[s].reindex(all_dates) for s in active_syms}, index=all_dates)
    qvol_df = pd.DataFrame({s: qvol_cols[s].reindex(all_dates) for s in active_syms}, index=all_dates)
    close_df = pd.DataFrame({s: close_cols[s].reindex(all_dates) for s in active_syms}, index=all_dates)
    ar_piv = oi_big.pivot(index="date", columns="coin", values="account_ratio")
    tar_piv = oi_big.pivot(index="date", columns="coin", values="top_account_ratio")
    tpr_piv = oi_big.pivot(index="date", columns="coin", values="top_position_ratio")
    ar_df = pd.DataFrame({s: ar_piv[coin_map[s]].reindex(all_dates) for s in active_syms if coin_map[s] in ar_piv.columns}, index=all_dates).reindex(columns=active_syms)
    tar_df = pd.DataFrame({s: tar_piv[coin_map[s]].reindex(all_dates) for s in active_syms if coin_map[s] in tar_piv.columns}, index=all_dates).reindex(columns=active_syms)
    tpr_df = pd.DataFrame({s: tpr_piv[coin_map[s]].reindex(all_dates) for s in active_syms if coin_map[s] in tpr_piv.columns}, index=all_dates).reindex(columns=active_syms)

    scores = _build_3dim_pillars(tbr_df, ar_df, tar_df, tpr_df, smooth_w=3, min_names=10)["DERIV3"]
    base_mask = close_df.notna() & close_df.gt(0.0) & qvol_df.rolling(30, min_periods=15).mean().notna()
    tail_mask = base_mask & pd.DataFrame({s: s not in core_syms for s in active_syms}, index=[all_dates[0]]).reindex(all_dates, method="ffill")
    core_mask = base_mask & pd.DataFrame({s: s in core_syms for s in active_syms}, index=[all_dates[0]]).reindex(all_dates, method="ffill")

    btc_bh = _compute_bh_equity(close_df, ["BTCUSDT"], eval_dates)
    ew_wide_bh = _compute_bh_equity(close_df, [s for s in active_syms if s != "BTCUSDT"], eval_dates)
    ew_tail_bh = _compute_bh_equity(close_df, [s for s in active_syms if s not in core_syms], eval_dates)
    print(f"  Active wide={len(active_syms)} | Benchmarks: BTC={float(btc_bh.iloc[-1]/INITIAL_CAPITAL-1)*100:+.2f}%, EW_WIDE={float(ew_wide_bh.iloc[-1]/INITIAL_CAPITAL-1)*100:+.2f}%, EW_TAIL={float(ew_tail_bh.iloc[-1]/INITIAL_CAPITAL-1)*100:+.2f}%", flush=True)

    # Funding coverage (only core 100 cached locally; explicitly disclose exact %)
    cp_f = panel.load_panels("crypto", root)
    funding_rates = {}
    if "funding" in cp_f.fields:
        for s in active_syms:
            if s in cp_f.fields["funding"].columns:
                sr = cp_f.fields["funding"][s].loc[cp_f.mask.index < pd.Timestamp(SEALED_HOLDOUT)].dropna()
                funding_rates[s] = {d.date(): float(v) for d, v in sr.items() if np.isfinite(v)}
    fund_cov_pct = round(len(funding_rates) / max(len(active_syms), 1) * 100.0, 1)

    eval_frames = {s: frames_1d[s].loc[(frames_1d[s].index >= eval_dates[0]) & (frames_1d[s].index <= eval_dates[-1])] for s in active_syms}
    eval_frames = {s: f for s, f in eval_frames.items() if len(f) > 10}

    def _run_wide(tgt: pd.DataFrame, comm: float, slip: float) -> dict[str, Any]:
        cols = [c for c in tgt.columns if c in eval_frames and (tgt[c].abs() > 0).any()]
        sub_f = {c: eval_frames[c] for c in cols}
        carry = nt_engine.CarryConfig(market="crypto", funding_rates={c: funding_rates[c] for c in cols if c in funding_rates})
        res = nt_engine.run_portfolio(
            sub_f, tgt[cols], market="crypto", bar_interval="1d", initial_capital=INITIAL_CAPITAL,
            execution="next_open", commission=comm, slippage=slip, leverage=1.0, carry=carry, periods_per_year=365,
        )
        eq = _norm_eq(res["equity"], eval_dates)
        em = _metrics(eq, 365)
        em["fills"] = int(res["fill_count"])
        em["funding_paid"] = round(float((res.get("carry") or {}).get("total_carry_paid", 0.0)), 2)
        em["attr"] = _per_coin_pnl_attribution(res["fills"], sub_f, eval_dates[-1])
        em["equity"] = eq
        return em

    tw = _build_ew_ls_targets(scores, base_mask, rebal_dates, min_universe=20)
    tt = _build_ew_ls_targets(scores, tail_mask, rebal_dates, min_universe=20)
    tc = _build_ew_ls_targets(scores, core_mask, rebal_dates, min_universe=10)

    rw1, rw2 = _run_wide(tw, COMM_1X, SLIP_1X), _run_wide(tw, COMM_2X, SLIP_2X)
    rt1, rt2 = _run_wide(tt, COMM_1X, SLIP_1X), _run_wide(tt, COMM_2X, SLIP_2X)
    rc1 = _run_wide(tc, COMM_1X, SLIP_1X)
    bw = _beta_regression(rw1["equity"], btc_bh, ew_wide_bh, ppy=365)
    bt = _beta_regression(rt1["equity"], btc_bh, ew_tail_bh, ppy=365)
    bc = _beta_regression(rc1["equity"], btc_bh, ew_wide_bh, ppy=365)
    p_w_vs_c = _paired_weekly_diff(rw1["equity"], rc1["equity"])
    p_t_vs_c = _paired_weekly_diff(rt1["equity"], rc1["equity"])

    print(f"  [H3_DERIV3_WIDE] ret1={rw1['total_return']*100:+6.2f}% SR={rw1['sharpe']:+.3f} DD={rw1['max_drawdown']*100:+.2f}% | ret2={rw2['total_return']*100:+6.2f}% | ex3={rw1['attr']['ex_top3_ret_pct_approx']:+.1f}% | α={bw['alpha_ann']} (t={bw['t_alpha']})", flush=True)
    print(f"  [H3_DERIV3_TAIL] ret1={rt1['total_return']*100:+6.2f}% SR={rt1['sharpe']:+.3f} DD={rt1['max_drawdown']*100:+.2f}% | ret2={rt2['total_return']*100:+6.2f}% | ex3={rt1['attr']['ex_top3_ret_pct_approx']:+.1f}% | α={bt['alpha_ann']} (t={bt['t_alpha']})", flush=True)
    print(f"  [diag CORE_100 ] ret1={rc1['total_return']*100:+6.2f}% SR={rc1['sharpe']:+.3f} DD={rc1['max_drawdown']*100:+.2f}% | ex3={rc1['attr']['ex_top3_ret_pct_approx']:+.1f}% | α={bc['alpha_ann']} (t={bc['t_alpha']})", flush=True)

    strip1 = lambda x: {k: v for k, v in x.items() if k != "equity"}
    return {
        "window": [H3_START, H3_END],
        "nas_perps_total": len(all_perp),
        "nas_delisted_count": len(delisted_syms),
        "overlap_symbols": len(active_syms),
        "overlap_delisted_count": len(overlap_delisted),
        "funding_coverage_pct": fund_cov_pct,
        "benchmarks": {
            "BTC_BH": round(float(btc_bh.iloc[-1]/INITIAL_CAPITAL - 1), 4),
            "EW_WIDE_BH": round(float(ew_wide_bh.iloc[-1]/INITIAL_CAPITAL - 1), 4),
            "EW_TAIL_BH": round(float(ew_tail_bh.iloc[-1]/INITIAL_CAPITAL - 1), 4),
        },
        "H3_DERIV3_WIDE": {"net_1x": strip1(rw1), "net_2x": strip1(rw2), "beta": bw, "paired_vs_core": p_w_vs_c},
        "H3_DERIV3_TAIL": {"net_1x": strip1(rt1), "net_2x": strip1(rt2), "beta": bt, "paired_vs_core": p_t_vs_c},
        "CORE_100_DIAG": {"net_1x": strip1(rc1), "beta": bc},
        "verdicts": {
            "H3_DERIV3_WIDE": _classify_arm(rw1, rw2, p_w_vs_c, None, rw1["attr"]["ex_top3_ret_pct_approx"], bw),
            "H3_DERIV3_TAIL": _classify_arm(rt1, rt2, p_t_vs_c, None, rt1["attr"]["ex_top3_ret_pct_approx"], bt),
        },
    }


def _append_ledger(payload: dict[str, Any]) -> list[int]:
    keys: list[int] = []
    entries = []
    if "h1" in payload:
        h1 = payload["h1"]
        for name in ("H1_DERIV3_PROT", "H1_DERIV3_BARE", "H1_DERIV3_CAP6"):
            a = h1["full_arms"][name]
            b = h1["full_arms"]["CRYPTO_LIVE_BASE"]
            entries.append((f"crypto-deriv3-{name.lower()}-v1", "ls_invvol_protected_v1_live", h1["verdicts"][name], h1["paired_vs_live_full"][name]["mean_diff_bps"], h1["paired_vs_live_full"][name]["z_week"], a["total_return"], b["total_return"], a["sharpe"], b["sharpe"]))
    if "h2" in payload:
        h2 = payload["h2"]
        for name in ("H2_DERIV3_4H", "H2_DERIV3_24H"):
            a = h2[name]["net_1x"]
            entries.append((f"crypto-deriv3-{name.lower()}-v1", "zero_ohlcv_4h_screen", h2["verdicts"][name], h2[name]["break_even_rt_bps"], h2[name]["beta"].get("t_alpha"), a["total_return"], 0.0, a["sharpe"], 0.0))
    if "h3" in payload:
        h3 = payload["h3"]
        for name in ("H3_DERIV3_WIDE", "H3_DERIV3_TAIL"):
            a = h3[name]["net_1x"]
            b = h3["CORE_100_DIAG"]["net_1x"]
            entries.append((f"crypto-deriv3-{name.lower()}-v1", "deriv3_core100_2024_2026", h3["verdicts"][name], h3[name]["paired_vs_core"]["mean_diff_bps"], h3[name]["paired_vs_core"]["z_week"], a["total_return"], b["total_return"], a["sharpe"], b["sharpe"]))

    for idea_id, bv, verdict, delta, z, tot, btot, sr, bsr in entries:
        def build(k, _prev, _id=idea_id, _bv=bv, _vd=verdict, _d=delta, _z=z, _t=tot, _bt=btot, _sr=sr, _bsr=bsr):
            return {
                "stage": "S1", "change_type": "A", "idea_id": _id, "baseline_version": _bv,
                "prereg": str(PREREG.relative_to(REPO)), "prereg_sha256": PREREG_SHA256,
                "engine": "nautilus_trader", "nt_version": payload["nt_version"],
                "verdict": _vd, "delta": _d, "z": _z,
                "total_return": _t, "base_total_return": _bt, "sharpe": _sr, "base_sharpe": _bsr,
                "scored_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            }
        ev = evolution_ledger.append_event(str(LEDGER), "fq_crypto", build)
        keys.append(int(ev["K"]))
    return keys


def _write_report(payload: dict[str, Any]) -> None:
    lines = [
        "# 零 K 线 3 维衍生品加密策略验证报告（H1 → H2 → H3）",
        "",
        f"- **日期**：{dt.date.today().isoformat()}",
        f"- **预注册**：[2026-12-22-crypto-deriv3-h123-prereg.md](file:///Users/zhangyun/workspace/nofx/docs/research/2026-12-22-crypto-deriv3-h123-prereg.md)（SHA-256: `{payload['prereg_sha256']}`）",
        f"- **引擎**：`NautilusTrader {payload['nt_version']}` + `QuantStats`（`next_open`，`1×=5bp/3bp`，`2×=10bp/6bp`，真实资金费；`holdout 2026-05-29+` 严格密封）",
        f"- **账本 `fq_crypto`**：`K={payload['ledger_keys']}`（实盘配置 `data/data.db` 零改动）",
        "",
    ]
    if "h1" in payload:
        h1 = payload["h1"]
        lines += [
            f"## H1：零 K 线纯 3 维日频/3 日独立策略（核心 `100` 币，`{h1['window_full'][0]}..{h1['window_full'][1]}`）",
            "",
            f"- 基准：`BTC_BH = {h1['benchmarks']['full']['BTC_BH']*100:+.2f}%` | `EW_ALT_BH = {h1['benchmarks']['full']['EW_ALT_BH']*100:+.2f}%`（`val` 期 `BTC {h1['benchmarks']['val']['BTC_BH']*100:+.2f}%` / `EW_ALT {h1['benchmarks']['val']['EW_ALT_BH']*100:+.2f}%`）",
            f"- 覆盖率：{h1['coverage_pct']}；`20×` 随机安慰剂中位 SR：`{h1['placebo']['median_sharpe']:+.3f}`",
            "",
            "| 策略 | 全期 1× 收益 / SR / DD | 2× 收益 | `val` 1× 收益 / SR | vs 实盘 (`z_w`) | α_ann (`t`) / β_EW | 去 Top-3 币 | 安慰剂 p | 判定 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
        b = h1["full_arms"]["CRYPTO_LIVE_BASE"]
        bv = h1["val_arms"]["CRYPTO_LIVE_BASE"]
        lines.append(f"| `CRYPTO_LIVE_BASE` (实盘) | {b['total_return']*100:+.2f}% / {b['sharpe']:+.3f} / {b['max_drawdown']*100:+.2f}% | — | {bv['total_return']*100:+.2f}% / {bv['sharpe']:+.3f} | baseline | — | {b['attr']['ex_top3_ret_pct_approx']:+.1f}% | — | 基线 |")
        for name, pk in [("H1_DERIV3_PROT", "p_prot"), ("H1_DERIV3_BARE", "p_bare"), ("H1_DERIV3_CAP6", "p_cap6")]:
            a = h1["full_arms"][name]
            av = h1["val_arms"][name]
            c2 = h1["cost_2x"][name]
            pv = h1["paired_vs_live_full"][name]
            br = h1["beta_full"][name]
            lines.append(
                f"| `{name}` | {a['total_return']*100:+.2f}% / {a['sharpe']:+.3f} / {a['max_drawdown']*100:+.2f}% | {c2['total_return']*100:+.2f}% | "
                f"{av['total_return']*100:+.2f}% / {av['sharpe']:+.3f} | {pv['mean_diff_bps']:+.2f} (`{pv['z_week']:+.2f}`) | "
                f"{br['alpha_ann']*100:+.1f}% (`{br['t_alpha']:+.2f}`) / {br['beta_ew_alt']:+.2f} | {a['attr']['ex_top3_ret_pct_approx']:+.1f}% | {h1['placebo'][pk]} | `{h1['verdicts'][name]}` |"
            )
        lines += ["", "### H1 单维度拆解（non-K 诊断，裸等权）", "", "| 维度 | 收益 | SR | DD | α_ann (`t`) | β_EW | 去 Top-3 币 |", "|---|---:|---:|---:|---:|---:|---:|"]
        for pn, pdv in h1["pillar_diag"].items():
            lines.append(f"| `{pn}` | {pdv['total_return']*100:+.2f}% | {pdv['sharpe']:+.3f} | {pdv['max_drawdown']*100:+.2f}% | {pdv['alpha_ann']*100:+.1f}% (`{pdv['t_alpha']:+.2f}`) | {pdv['beta_ew_alt']:+.2f} | {pdv['ex_top3_ret_pct_approx']:+.1f}% |")

    if "h2" in payload:
        h2 = payload["h2"]
        lines += [
            "", f"## H2：`4h` 日内主动买流与拥挤反转（核心 `100` 币，`{h2['window'][0]}..{h2['window'][1]}`）", "",
            f"- 基准：`BTC_BH = {h2['benchmarks']['BTC_BH']*100:+.2f}%` | `EW_ALT_BH = {h2['benchmarks']['EW_ALT_BH']*100:+.2f}%`",
            "",
            "| 策略 | 毛收益 | 1× 净收益 / SR / DD | 2× 净收益 | 盈亏平衡 RT (bps) | 成交笔数 | α_ann (`t`) | 判定 |",
            "|---|---:|---:|---:|---:|---:|---:|---|",
        ]
        for name in ("H2_DERIV3_4H", "H2_DERIV3_24H"):
            d = h2[name]
            n1, n2, gr, br = d["net_1x"], d["net_2x"], d["gross"], d["beta"]
            lines.append(
                f"| `{name}` | {gr['total_return']*100:+.2f}% | {n1['total_return']*100:+.2f}% / {n1['sharpe']:+.3f} / {n1['max_drawdown']*100:+.2f}% | "
                f"{n2['total_return']*100:+.2f}% | {d['break_even_rt_bps']:+.1f} | {n1['fills']} | {br['alpha_ann']*100:+.1f}% (`{br['t_alpha']:+.2f}`) | `{h2['verdicts'][name]}` |"
            )

    if "h3" in payload:
        h3 = payload["h3"]
        lines += [
            "", f"## H3：宽池 (`{h3['overlap_symbols']}` 币) vs 长尾 (`rank 101+`) 与幸存者审计（`{h3['window'][0]}..{h3['window'][1]}`）", "",
            f"- NAS `1d` 永续总数：`{h3['nas_perps_total']}`（已下架 `<2026-05-01`：`{h3['nas_delisted_count']}`）；与 AlphaPilot OI 重叠：`{h3['overlap_symbols']}`（含已下架：`{h3['overlap_delisted_count']}`）；资金费率覆盖率：`{h3['funding_coverage_pct']}%`（⚠️ 未覆盖长尾币按 0 资金费计，实盘结果会更严苛）。",
            f"- 基准：`BTC_BH = {h3['benchmarks']['BTC_BH']*100:+.2f}%` | `EW_WIDE_BH = {h3['benchmarks']['EW_WIDE_BH']*100:+.2f}%` | `EW_TAIL_BH = {h3['benchmarks']['EW_TAIL_BH']*100:+.2f}%`",
            "",
            "| 池子 | 1× 净收益 / SR / DD | 2× 净收益 | 去 Top-3 币 | α_ann (`t`) / β_EW | vs Core-100 (`z_w`) | 判定 |",
            "|---|---:|---:|---:|---:|---:|---|",
        ]
        c = h3["CORE_100_DIAG"]["net_1x"]
        cb = h3["CORE_100_DIAG"]["beta"]
        lines.append(f"| `CORE_100_DIAG` | {c['total_return']*100:+.2f}% / {c['sharpe']:+.3f} / {c['max_drawdown']*100:+.2f}% | — | {c['attr']['ex_top3_ret_pct_approx']:+.1f}% | {cb['alpha_ann']*100:+.1f}% (`{cb['t_alpha']:+.2f}`) / {cb['beta_ew_alt']:+.2f} | baseline | 诊断 |")
        for name in ("H3_DERIV3_WIDE", "H3_DERIV3_TAIL"):
            d = h3[name]
            n1, n2, br, pv = d["net_1x"], d["net_2x"], d["beta"], d["paired_vs_core"]
            lines.append(
                f"| `{name}` | {n1['total_return']*100:+.2f}% / {n1['sharpe']:+.3f} / {n1['max_drawdown']*100:+.2f}% | {n2['total_return']*100:+.2f}% | "
                f"{n1['attr']['ex_top3_ret_pct_approx']:+.1f}% | {br['alpha_ann']*100:+.1f}% (`{br['t_alpha']:+.2f}`) / {br['beta_ew_alt']:+.2f} | "
                f"{pv['mean_diff_bps']:+.2f} (`{pv['z_week']:+.2f}`) | `{h3['verdicts'][name]}` |"
            )
    lines.append("")
    REPORT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=("h1", "h2", "h3", "all"), default="all")
    ap.add_argument("--data-root", default=str(REPO / "data/factor_mining"))
    ap.add_argument("--no-ledger", action="store_true")
    args = ap.parse_args()

    t0 = time.monotonic()
    sha = guard_prereg()
    root = Path(args.data_root)
    payload: dict[str, Any] = {
        "date": dt.date.today().isoformat(),
        "prereg_sha256": sha,
        "nt_version": nt_engine.nt_version(),
        "ledger_keys": [],
    }
    if args.stage in ("h1", "all"):
        payload["h1"] = run_h1(root)
        RESULTS_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        _write_report(payload)
    if args.stage in ("h2", "all"):
        payload["h2"] = run_h2(root)
        RESULTS_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        _write_report(payload)
    if args.stage in ("h3", "all"):
        payload["h3"] = run_h3(root)
        RESULTS_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        _write_report(payload)
    payload["runtime_sec"] = round(time.monotonic() - t0, 1)
    if not args.no_ledger:
        payload["ledger_keys"] = _append_ledger(payload)
    RESULTS_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_report(payload)
    print(f"Done ({args.stage}) in {payload['runtime_sec']}s -> {REPORT_MD}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
