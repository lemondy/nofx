"""Pre-registered DBMF Hedge Fund Replication (60d Rolling Ridge) & 60/40 Blend (S1, 2019-2026H1).

Bound to:
  docs/research/2026-12-24-dbmf-replication-s1-prereg.md
  PREREG_SHA256 = 0923878c952a019a2cb054ba56b358e344cb36f87e66f8ad3335ebc4d92bc425

Primary trials (fq_us K=61..64):
  - K=61 DBMF_REPL_60D            (H1a: 60d t-1 lagged Ridge on 7 TradFi ETFs, gross<=2.0x)
  - K=62 DBMF_REPL_60D_CAP1X      (H1b: unlevered gross<=1.0x variant)
  - K=63 BLEND_60_40_LONG100_DBMF_BH   (H2a: 60% LONG100_UNGATED + 40% DBMF_BH)
  - K=64 BLEND_60_40_LONG100_DBMF_REPL (H2b: 60% LONG100_UNGATED + 40% DBMF_REPL_60D)

All portfolio backtests execute via scripts/backtest/nt_engine.py (NautilusTrader 1.222.0 + QuantStats).
Holdout (2026-06-18+) is strictly sealed and excluded from all loaded series.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gc
import hashlib
import json
from pathlib import Path
import time
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import (
    cross_asset_tsmom_s1_study as s2,
    evolution_ledger,
    fq_us_beta_trend_s1_study as bt1,
    fq_us_live_vs_qlib_s1_study as lvq,
    ls_selection_upgrade_s1_study as ls_up,
    nt_engine,
    us_sue4_walkforward_s1_study as wf,
)
from scripts.factor_mining import qlib_s1_study

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-24-dbmf-replication-s1-prereg.md"
PREREG_SHA256 = "0923878c952a019a2cb054ba56b358e344cb36f87e66f8ad3335ebc4d92bc425"
RESULTS_JSON = REPO / "docs/research/2026-12-24-dbmf-replication-s1-results.json"
REPORT_MD = REPO / "docs/research/2026-12-24-dbmf-replication-s1-report.md"
CROSS_DIR = REPO / "data/factor_mining/cross_asset"
LEDGER = REPO / "data/evolution/ledger.jsonl"

TRADFI_SYMS = list(s2.TRADFI_SYMS)  # SPY, EFA, IEF, TLT, GLD, DBC, UUP
ALL_SYMS = list(s2.ALL_SYMS)        # 7 TradFi + BTC, ETH
LOAD_SYMS = ALL_SYMS + ["DBMF", "KMLM"]

INITIAL_CAPITAL = 100_000.0
COMMISSION_1X = 0.0005
SLIPPAGE_1X = 0.0003
COMMISSION_2X = 0.0010
SLIPPAGE_2X = 0.0006

RIDGE_WINDOW = 60
ALPHA_RIDGE = 6.0  # 0.10 * 60
STD_FLOOR = 1e-8
WEIGHT_CAP = 0.50
REBAL_DAYS = 20
SEED = 20261224
PLACEBO_DRAWS = 20

DBMF_OOS_START = "2019-08-05"
KMLM_OOS_START = "2021-03-03"
OOS_END = "2026-06-08"
SEALED_HOLDOUT_START = "2026-06-18"

SUB_RANGES = [
    ("2019-2021", "2019-08-05", "2021-12-31"),
    ("2022_only", "2022-01-03", "2022-12-30"),
    ("2023-2026H1", "2023-01-03", "2026-06-08"),
]


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _strip_eq(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if k != "equity"}


def _build_ridge_targets(
    closes: pd.DataFrame,
    target_sym: str,
    factor_syms: list[str],
    rebal_dates: pd.DatetimeIndex,
    *,
    window: int = RIDGE_WINDOW,
    alpha_ridge: float = ALPHA_RIDGE,
    weight_cap: float = WEIGHT_CAP,
    gross_cap: float = 2.0,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    rets = closes.pct_change(fill_method=None)
    idx_map = {d: i for i, d in enumerate(rets.index)}
    rows: dict[pd.Timestamp, dict[str, float]] = {}
    r2_is_list: list[float] = []
    for d in rebal_dates:
        pos = idx_map[d]
        start = pos - window
        # Strict t-1 lag: [pos - window .. pos - 1] (inclusive, length = window)
        if start < 1:
            rows[pd.Timestamp(d, tz="UTC")] = {}
            continue
        sub = rets.iloc[start:pos]
        y_raw = sub[target_sym].to_numpy(dtype=float)
        X_raw = sub[factor_syms].to_numpy(dtype=float)
        if not np.isfinite(y_raw).all() or not np.isfinite(X_raw).all():
            rows[pd.Timestamp(d, tz="UTC")] = {}
            continue
        y_mean = float(y_raw.mean())
        y_std = max(float(y_raw.std(ddof=1)), STD_FLOOR)
        X_mean = X_raw.mean(axis=0)
        X_std = np.maximum(X_raw.std(axis=0, ddof=1), STD_FLOOR)
        z_y = (y_raw - y_mean) / y_std
        Z_X = (X_raw - X_mean) / X_std
        p = len(factor_syms)
        b = np.linalg.solve(Z_X.T @ Z_X + alpha_ridge * np.eye(p), Z_X.T @ z_y)
        pred_z = Z_X @ b
        var_z = float(np.var(z_y))
        if var_z > 1e-12:
            r2_is_list.append(1.0 - float(np.var(z_y - pred_z) / var_z))
        w_raw = b * (y_std / X_std)
        w_clip = np.clip(w_raw, -weight_cap, weight_cap)
        gross = float(np.abs(w_clip).sum())
        if gross > gross_cap and gross > 0.0:
            w_clip = w_clip * (gross_cap / gross)
        rows[pd.Timestamp(d, tz="UTC")] = {
            s: float(w_clip[j]) for j, s in enumerate(factor_syms) if abs(w_clip[j]) > 1e-12
        }
    tgt = pd.DataFrame.from_dict(rows, orient="index").reindex(columns=factor_syms, fill_value=0.0).sort_index()
    meta = {
        "n_rebal": len(r2_is_list),
        "mean_is_r2": round(float(np.mean(r2_is_list)), 4) if r2_is_list else None,
        "median_is_r2": round(float(np.median(r2_is_list)), 4) if r2_is_list else None,
    }
    return tgt, meta


def _circular_shift_weights(targets: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    arr = targets.to_numpy(dtype=float).copy()
    n = arr.shape[0]
    if n >= 2:
        for j in range(arr.shape[1]):
            shift = int(rng.integers(1, n))
            arr[:, j] = np.roll(arr[:, j], shift)
    return pd.DataFrame(arr, index=targets.index, columns=targets.columns)


def _run_etf_arm(
    *,
    frames_all: dict[str, pd.DataFrame],
    targets: pd.DataFrame,
    oos_dates: pd.DatetimeIndex,
    leverage: float,
    commission: float = COMMISSION_1X,
    slippage: float = SLIPPAGE_1X,
) -> dict[str, Any]:
    active = [c for c in targets.columns if c in frames_all and (targets[c].abs() > 0).any()]
    sub_frames = {s: frames_all[s] for s in active}
    bt = nt_engine.run_portfolio(
        sub_frames,
        targets[active],
        market="equity",
        bar_interval="1d",
        initial_capital=INITIAL_CAPITAL,
        execution="next_open",
        commission=commission,
        slippage=slippage,
        leverage=leverage,
        carry=None,
        risk_overlay=None,
        fractional=True,
        periods_per_year=252,
    )
    eq = s2._norm_equity(bt["equity"], oos_dates)
    em = lvq._equity_metrics(eq)
    gross_series = targets.abs().sum(axis=1)
    net_series = targets.sum(axis=1)
    m = bt["metrics"]
    return {
        "total_return": em["total_return"],
        "cagr": em["cagr"],
        "ann_vol": em["ann_vol"],
        "sharpe": em["sharpe"],
        "max_drawdown": em["max_drawdown"],
        "calmar": em["calmar"],
        "nt_total_return": round(float(m.get("total_return", 0.0)), 6),
        "nt_sharpe": round(float(m.get("sharpe", 0.0)), 4),
        "nt_max_drawdown": round(float(m.get("max_drawdown", 0.0)), 6),
        "fills": int(m.get("fills", 0)),
        "avg_turnover": round(float(ls_up._compute_turnover(targets)), 6),
        "avg_gross": round(float(gross_series.mean()), 4),
        "max_gross": round(float(gross_series.max()), 4),
        "avg_net": round(float(net_series.mean()), 4),
        "equity": eq,
    }


def _bh_targets(sym: str, start_date: pd.Timestamp) -> pd.DataFrame:
    return pd.DataFrame({sym: [1.0]}, index=pd.DatetimeIndex([pd.Timestamp(start_date, tz="UTC")]))


def _blend_multi(parts: list[tuple[pd.Series, float]], oos_dates: pd.DatetimeIndex) -> tuple[pd.Series, dict[str, Any]]:
    aligned = [eq.reindex(oos_dates).dropna() for eq, _ in parts]
    common = aligned[0].index
    for s in aligned[1:]:
        common = common.intersection(s.index)
    rp = pd.Series(0.0, index=common)
    for eq, w in parts:
        rp = rp + w * eq.reindex(common).pct_change().fillna(0.0)
    eq_out = INITIAL_CAPITAL * (1.0 + rp).cumprod()
    em = lvq._equity_metrics(eq_out)
    em["equity"] = eq_out
    return eq_out, em


def _tracking_stats(cand_eq: pd.Series, ref_eq: pd.Series) -> dict[str, Any]:
    common = cand_eq.index.intersection(ref_eq.index)
    rc = cand_eq.loc[common].pct_change().dropna()
    rr = ref_eq.loc[common].pct_change().dropna()
    idx = rc.index.intersection(rr.index)
    x = rr.loc[idx].to_numpy(dtype=float)
    y = rc.loc[idx].to_numpy(dtype=float)
    if len(idx) < 10 or np.std(x) < 1e-12 or np.std(y) < 1e-12:
        return {}
    corr = float(np.corrcoef(x, y)[0, 1])
    var_x = float(np.var(x, ddof=1))
    cov_xy = float(np.cov(x, y, ddof=1)[0, 1])
    beta = cov_xy / var_x
    alpha_daily = float(np.mean(y) - beta * np.mean(x))
    diff = y - x
    te_ann = float(np.std(diff, ddof=1) * np.sqrt(252.0))
    r2_vs_ref = 1.0 - float(np.var(diff, ddof=1) / max(var_x, 1e-12))
    return {
        "n_days": int(len(idx)),
        "corr": round(corr, 4),
        "corr_sq": round(corr * corr, 4),
        "r2_tracking": round(r2_vs_ref, 4),
        "te_ann": round(te_ann, 4),
        "beta_to_ref": round(beta, 4),
        "alpha_ann_vs_ref": round(alpha_daily * 252.0, 4),
    }


def _weight_summary(targets: pd.DataFrame) -> dict[str, Any]:
    idx_naive = pd.DatetimeIndex(targets.index).tz_convert("UTC").tz_localize(None)
    t = targets.copy()
    t.index = idx_naive
    t22 = t[(t.index >= pd.Timestamp("2022-01-01")) & (t.index <= pd.Timestamp("2022-12-31"))]
    return {
        "full_mean_weight": {c: round(float(t[c].mean()), 4) for c in t.columns},
        "full_mean_abs_weight": {c: round(float(t[c].abs().mean()), 4) for c in t.columns},
        "y2022_mean_weight": {c: round(float(t22[c].mean()), 4) for c in t.columns} if not t22.empty else {},
    }


def _subperiod_table(arms_map: dict[str, dict[str, Any]], live_eq: pd.Series) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for label, ss, se in SUB_RANGES:
        out[label] = {}
        for name, a in arms_map.items():
            sm = wf._subperiod_metrics(a["equity"], live_eq, ss, se)
            out[label][name] = {
                "ret": sm.get("cand_ret"),
                "sharpe": sm.get("cand_sharpe"),
                "dd": sm.get("cand_dd"),
            }
    return out


def _corr_matrix(arms_map: dict[str, dict[str, Any]], names: list[str]) -> dict[str, dict[str, float]]:
    df = pd.DataFrame({n: arms_map[n]["equity"].pct_change() for n in names}).dropna()
    c = df.corr()
    return {r: {col: round(float(c.at[r, col]), 3) for col in names} for r in names}


def _classify_h1(
    *,
    cand: dict[str, Any],
    cand_2x: dict[str, Any],
    live: dict[str, Any],
    dbmf_bh: dict[str, Any],
    tracking: dict[str, Any],
    paired_live: dict[str, Any],
    placebo_p: float,
    subperiods: dict[str, dict[str, Any]],
    arm_name: str,
) -> tuple[str, dict[str, Any]]:
    corr = float(tracking.get("corr", 0.0))
    delta = paired_live.get("mean_diff_bps")
    zw = paired_live.get("z_week")
    pos_subs = sum(1 for k, _, _ in SUB_RANGES if float(subperiods[k][arm_name]["ret"] or 0.0) > 0.0)
    gates = {
        "corr_ge_050": corr >= 0.50,
        "sr_gt_live": float(cand["sharpe"]) > float(live["sharpe"]),
        "ret_gt_live": float(cand["total_return"]) > float(live["total_return"]),
        "z_week_ok": delta is not None and float(delta) > 0.0 and zw is not None and float(zw) >= 1.65,
        "sr_vs_dbmf_bh_ok": float(cand["sharpe"]) >= float(dbmf_bh["sharpe"]) - 0.10,
        "cost_2x_pos": float(cand_2x["total_return"]) > 0.0,
        "placebo_ok": float(placebo_p) <= 0.10,
        "pos_subperiods": pos_subs,
        "subperiod_ok": pos_subs >= 2,
    }
    if all([
        gates["corr_ge_050"], gates["sr_gt_live"], gates["ret_gt_live"], gates["z_week_ok"],
        gates["sr_vs_dbmf_bh_ok"], gates["cost_2x_pos"], gates["placebo_ok"], gates["subperiod_ok"],
    ]):
        return "screen_pass", gates
    if corr >= 0.40 and gates["sr_gt_live"] and gates["ret_gt_live"]:
        return "partial", gates
    return "fail", gates


def _classify_h2(
    *,
    cand: dict[str, Any],
    live: dict[str, Any],
    long100: dict[str, Any],
    spy_bh: dict[str, Any],
    blend_lc: dict[str, Any],
    paired_live: dict[str, Any],
    subperiods: dict[str, dict[str, Any]],
    arm_name: str,
) -> tuple[str, dict[str, Any]]:
    delta = paired_live.get("mean_diff_bps")
    zw = paired_live.get("z_week")
    pos_subs = sum(1 for k, _, _ in SUB_RANGES if float(subperiods[k][arm_name]["ret"] or 0.0) > 0.0)
    gates = {
        "sr_gt_live": float(cand["sharpe"]) > float(live["sharpe"]),
        "ret_gt_live": float(cand["total_return"]) > float(live["total_return"]),
        "cal_gt_live": float(cand["calmar"]) > float(live["calmar"]),
        "z_week_ok": delta is not None and float(delta) > 0.0 and zw is not None and float(zw) >= 1.65,
        "dd_vs_spy_minus_8pp": abs(float(cand["max_drawdown"])) <= abs(float(spy_bh["max_drawdown"])) - 0.08,
        "cal_gt_long100": float(cand["calmar"]) > float(long100["calmar"]),
        "beats_lc_blend_hurdle": (
            float(cand["sharpe"]) >= float(blend_lc["sharpe"])
            or abs(float(cand["max_drawdown"])) < abs(float(blend_lc["max_drawdown"])) - 0.01
        ),
        "pos_subperiods": pos_subs,
        "subperiod_3_of_3": pos_subs == 3,
    }
    if all([
        gates["sr_gt_live"], gates["ret_gt_live"], gates["cal_gt_live"], gates["z_week_ok"],
        gates["dd_vs_spy_minus_8pp"], gates["cal_gt_long100"], gates["beats_lc_blend_hurdle"],
        gates["subperiod_3_of_3"],
    ]):
        return "screen_pass", gates
    if gates["z_week_ok"] and gates["dd_vs_spy_minus_8pp"]:
        return "partial", gates
    return "fail", gates


def run_study(root: Path) -> dict[str, Any]:
    print("1/5 Loading cross-asset + DBMF/KMLM bars (holdout 2026-06-18+ sealed)...", flush=True)
    aligned, calendar = s2._load_cross_asset_bars(CROSS_DIR, LOAD_SYMS)
    oos_mask = (calendar >= pd.Timestamp(DBMF_OOS_START)) & (calendar <= pd.Timestamp(OOS_END))
    oos_dates = calendar[oos_mask]
    assert str(oos_dates[0].date()) == DBMF_OOS_START, f"Expected {DBMF_OOS_START}, got {oos_dates[0].date()}"
    s0 = int(np.flatnonzero(oos_mask)[0])
    s1 = min(len(calendar) - 1, int(np.flatnonzero(oos_mask)[-1]) + 6)
    bt_dates = calendar[s0 : s1 + 1]
    rebal_dates = oos_dates[::REBAL_DAYS]
    print(f"  DBMF window: {oos_dates[0].date()}..{oos_dates[-1].date()} ({len(oos_dates)} days, {len(rebal_dates)} rebalances)", flush=True)

    frames_all: dict[str, pd.DataFrame] = {}
    for sym in LOAD_SYMS:
        sub = aligned[sym].reindex(bt_dates).dropna().copy()
        sub.index = pd.DatetimeIndex(sub.index).tz_localize("UTC")
        frames_all[sym] = sub.astype(float)

    closes_full = pd.DataFrame({s: aligned[s]["close"] for s in LOAD_SYMS}, index=calendar, dtype=float)

    print("2/5 Running DBMF Ridge replication (1x, 2x cost), benchmarks & TSMOM...", flush=True)
    t_repl_2x, meta_repl_2x = _build_ridge_targets(closes_full, "DBMF", TRADFI_SYMS, rebal_dates, gross_cap=2.0)
    t_repl_1x, meta_repl_1x = _build_ridge_targets(closes_full, "DBMF", TRADFI_SYMS, rebal_dates, gross_cap=1.0)

    dbmf_repl_2x = _run_etf_arm(frames_all=frames_all, targets=t_repl_2x, oos_dates=oos_dates, leverage=2.0)
    dbmf_repl_2x_c2 = _run_etf_arm(
        frames_all=frames_all, targets=t_repl_2x, oos_dates=oos_dates, leverage=2.0,
        commission=COMMISSION_2X, slippage=SLIPPAGE_2X,
    )
    dbmf_repl_1x = _run_etf_arm(frames_all=frames_all, targets=t_repl_1x, oos_dates=oos_dates, leverage=1.0)
    dbmf_repl_1x_c2 = _run_etf_arm(
        frames_all=frames_all, targets=t_repl_1x, oos_dates=oos_dates, leverage=1.0,
        commission=COMMISSION_2X, slippage=SLIPPAGE_2X,
    )
    dbmf_bh = _run_etf_arm(frames_all=frames_all, targets=_bh_targets("DBMF", oos_dates[0]), oos_dates=oos_dates, leverage=1.0)
    spy_bh = _run_etf_arm(frames_all=frames_all, targets=_bh_targets("SPY", oos_dates[0]), oos_dates=oos_dates, leverage=1.0)

    feats_9 = s2._build_features(aligned, ALL_SYMS, calendar)
    t_tsmom_bi, _ = s2._make_tsmom_targets(feats_9, ALL_SYMS, rebal_dates, mode="bi", gross_cap=2.0)
    t_tsmom_lc, _ = s2._make_tsmom_targets(feats_9, ALL_SYMS, rebal_dates, mode="long_cash", gross_cap=1.0)
    tsmom_bi = _run_etf_arm(frames_all=frames_all, targets=t_tsmom_bi, oos_dates=oos_dates, leverage=2.0)
    tsmom_lc = _run_etf_arm(frames_all=frames_all, targets=t_tsmom_lc, oos_dates=oos_dates, leverage=1.0)

    print(f"3/5 Running {PLACEBO_DRAWS} circular-shift placebos (SEED={SEED}) + KMLM check...", flush=True)
    pl_sr_2x: list[float] = []
    pl_sr_1x: list[float] = []
    for idx in range(PLACEBO_DRAWS):
        t_pl2 = _circular_shift_weights(t_repl_2x, np.random.default_rng(SEED + 100 + idx))
        r_pl2 = _run_etf_arm(frames_all=frames_all, targets=t_pl2, oos_dates=oos_dates, leverage=2.0)
        pl_sr_2x.append(float(r_pl2["sharpe"]))

        t_pl1 = _circular_shift_weights(t_repl_1x, np.random.default_rng(SEED + 200 + idx))
        r_pl1 = _run_etf_arm(frames_all=frames_all, targets=t_pl1, oos_dates=oos_dates, leverage=1.0)
        pl_sr_1x.append(float(r_pl1["sharpe"]))
    placebo_p_2x = (1 + sum(s >= float(dbmf_repl_2x["sharpe"]) for s in pl_sr_2x)) / (1 + PLACEBO_DRAWS)
    placebo_p_1x = (1 + sum(s >= float(dbmf_repl_1x["sharpe"]) for s in pl_sr_1x)) / (1 + PLACEBO_DRAWS)

    kmlm_mask = (calendar >= pd.Timestamp(KMLM_OOS_START)) & (calendar <= pd.Timestamp(OOS_END))
    kmlm_oos = calendar[kmlm_mask]
    assert str(kmlm_oos[0].date()) == KMLM_OOS_START, f"Expected {KMLM_OOS_START}, got {kmlm_oos[0].date()}"
    kmlm_rebal = kmlm_oos[::REBAL_DAYS]
    t_kmlm_repl, meta_kmlm = _build_ridge_targets(closes_full, "KMLM", TRADFI_SYMS, kmlm_rebal, gross_cap=2.0)
    kmlm_repl = _run_etf_arm(frames_all=frames_all, targets=t_kmlm_repl, oos_dates=kmlm_oos, leverage=2.0)
    kmlm_bh = _run_etf_arm(frames_all=frames_all, targets=_bh_targets("KMLM", kmlm_oos[0]), oos_dates=kmlm_oos, leverage=1.0)
    kmlm_track = _tracking_stats(kmlm_repl["equity"], kmlm_bh["equity"])

    print("4/5 Running US broad 541 LIVE_EXACT & LONG100_UNGATED over exact same window...", flush=True)
    panels_obj, _ = bt1._build_panels_from_2011(root)
    broad_cols = list(panels_obj.mask.columns)
    feats_us, present_us = bt1._prepare_mom_features(panels_obj, broad_cols)
    us_frames = lvq._make_nt_frames(panels_obj, present_us, bt_dates)

    t_live = bt1._build_gated_targets(feats_us, present_us, rebal_dates, long_gross=0.50, short_gross=0.50, trend_on_map=None)
    t_long = bt1._build_gated_targets(feats_us, present_us, rebal_dates, long_gross=1.00, short_gross=0.00, trend_on_map=None)

    live_raw = bt1._run_arm_wrapped(
        panels_obj=panels_obj, frames=us_frames, targets=t_live, oos_dates=oos_dates,
        long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=True,
    )
    long_raw = bt1._run_arm_wrapped(
        panels_obj=panels_obj, frames=us_frames, targets=t_long, oos_dates=oos_dates,
        long_stop_pct=0.20, short_stop_pct=0.00, drawdown_scale=False,
    )
    del panels_obj, feats_us, us_frames
    gc.collect()

    live_eq = s2._norm_equity(live_raw["equity"], oos_dates)
    long_eq = s2._norm_equity(long_raw["equity"], oos_dates)
    live_exact = {**lvq._equity_metrics(live_eq), "avg_turnover": live_raw.get("avg_turnover", 0.0), "avg_gross": 1.0, "avg_net": 0.0, "equity": live_eq}
    long_ung = {**lvq._equity_metrics(long_eq), "avg_turnover": long_raw.get("avg_turnover", 0.0), "avg_gross": 1.0, "avg_net": 1.0, "equity": long_eq}

    print("5/5 Computing blends, tracking stats, sub-periods, correlations & verdicts...", flush=True)
    _, blend_lc = _blend_multi([(long_eq, 0.60), (tsmom_lc["equity"], 0.40)], oos_dates)
    blend_lc.update({
        "avg_turnover": round(0.60 * float(long_ung["avg_turnover"]) + 0.40 * float(tsmom_lc["avg_turnover"]), 6),
        "avg_gross": round(0.60 * 1.0 + 0.40 * float(tsmom_lc["avg_gross"]), 4),
        "avg_net": round(0.60 * 1.0 + 0.40 * float(tsmom_lc["avg_net"]), 4),
    })
    _, blend_dbmf_bh = _blend_multi([(long_eq, 0.60), (dbmf_bh["equity"], 0.40)], oos_dates)
    blend_dbmf_bh.update({
        "avg_turnover": round(0.60 * float(long_ung["avg_turnover"]), 6),
        "avg_gross": 1.0,
        "avg_net": round(0.60 * 1.0 + 0.40 * 1.0, 4),
    })
    _, blend_dbmf_repl = _blend_multi([(long_eq, 0.60), (dbmf_repl_2x["equity"], 0.40)], oos_dates)
    blend_dbmf_repl.update({
        "avg_turnover": round(0.60 * float(long_ung["avg_turnover"]) + 0.40 * float(dbmf_repl_2x["avg_turnover"]), 6),
        "avg_gross": round(0.60 * 1.0 + 0.40 * float(dbmf_repl_2x["avg_gross"]), 4),
        "avg_net": round(0.60 * 1.0 + 0.40 * float(dbmf_repl_2x["avg_net"]), 4),
    })
    _, blend_60_20_20 = _blend_multi([(long_eq, 0.60), (tsmom_lc["equity"], 0.20), (dbmf_bh["equity"], 0.20)], oos_dates)
    blend_60_20_20.update({
        "avg_turnover": round(0.60 * float(long_ung["avg_turnover"]) + 0.20 * float(tsmom_lc["avg_turnover"]), 6),
        "avg_gross": round(0.60 * 1.0 + 0.20 * float(tsmom_lc["avg_gross"]) + 0.20 * 1.0, 4),
        "avg_net": round(0.60 * 1.0 + 0.20 * float(tsmom_lc["avg_net"]) + 0.20 * 1.0, 4),
    })

    arms_map = {
        "LIVE_EXACT": live_exact,
        "LONG100_UNGATED": long_ung,
        "TSMOM_BI_VOL15": tsmom_bi,
        "TSMOM_LONG_CASH_VOL15": tsmom_lc,
        "DBMF_BH": dbmf_bh,
        "DBMF_REPL_60D": dbmf_repl_2x,
        "DBMF_REPL_60D_CAP1X": dbmf_repl_1x,
        "DBMF_REPL_60D_2XCOST": dbmf_repl_2x_c2,
        "DBMF_REPL_60D_CAP1X_2XCOST": dbmf_repl_1x_c2,
        "BLEND_60_40_LONG100_LC": blend_lc,
        "BLEND_60_40_LONG100_DBMF_BH": blend_dbmf_bh,
        "BLEND_60_40_LONG100_DBMF_REPL": blend_dbmf_repl,
        "BLEND_60_20_20": blend_60_20_20,
        "SPY_BH": spy_bh,
    }

    tracking = {
        "DBMF_REPL_60D_vs_DBMF_BH": {**_tracking_stats(dbmf_repl_2x["equity"], dbmf_bh["equity"]), **meta_repl_2x},
        "DBMF_REPL_60D_CAP1X_vs_DBMF_BH": {**_tracking_stats(dbmf_repl_1x["equity"], dbmf_bh["equity"]), **meta_repl_1x},
        "TSMOM_BI_vs_DBMF_BH": _tracking_stats(tsmom_bi["equity"], dbmf_bh["equity"]),
        "TSMOM_LC_vs_DBMF_BH": _tracking_stats(tsmom_lc["equity"], dbmf_bh["equity"]),
        "KMLM_REPL_60D_vs_KMLM_BH": {**kmlm_track, **meta_kmlm},
    }

    subperiods = _subperiod_table(arms_map, live_eq)
    corr_names = ["LIVE_EXACT", "LONG100_UNGATED", "TSMOM_LONG_CASH_VOL15", "DBMF_BH", "DBMF_REPL_60D", "SPY_BH"]
    corr_matrix = _corr_matrix(arms_map, corr_names)

    paired = {
        "repl_2x_vs_live": qlib_s1_study._weekly_paired_stats(dbmf_repl_2x["equity"], live_eq),
        "repl_2x_vs_dbmf_bh": qlib_s1_study._weekly_paired_stats(dbmf_repl_2x["equity"], dbmf_bh["equity"]),
        "repl_1x_vs_live": qlib_s1_study._weekly_paired_stats(dbmf_repl_1x["equity"], live_eq),
        "repl_1x_vs_dbmf_bh": qlib_s1_study._weekly_paired_stats(dbmf_repl_1x["equity"], dbmf_bh["equity"]),
        "blend_dbmf_bh_vs_live": qlib_s1_study._weekly_paired_stats(blend_dbmf_bh["equity"], live_eq),
        "blend_dbmf_bh_vs_lc": qlib_s1_study._weekly_paired_stats(blend_dbmf_bh["equity"], blend_lc["equity"]),
        "blend_dbmf_repl_vs_live": qlib_s1_study._weekly_paired_stats(blend_dbmf_repl["equity"], live_eq),
        "blend_dbmf_repl_vs_lc": qlib_s1_study._weekly_paired_stats(blend_dbmf_repl["equity"], blend_lc["equity"]),
        "blend_60_20_20_vs_live": qlib_s1_study._weekly_paired_stats(blend_60_20_20["equity"], live_eq),
        "blend_60_20_20_vs_lc": qlib_s1_study._weekly_paired_stats(blend_60_20_20["equity"], blend_lc["equity"]),
    }

    v_h1a, g_h1a = _classify_h1(
        cand=dbmf_repl_2x, cand_2x=dbmf_repl_2x_c2, live=live_exact, dbmf_bh=dbmf_bh,
        tracking=tracking["DBMF_REPL_60D_vs_DBMF_BH"], paired_live=paired["repl_2x_vs_live"],
        placebo_p=placebo_p_2x, subperiods=subperiods, arm_name="DBMF_REPL_60D",
    )
    v_h1b, g_h1b = _classify_h1(
        cand=dbmf_repl_1x, cand_2x=dbmf_repl_1x_c2, live=live_exact, dbmf_bh=dbmf_bh,
        tracking=tracking["DBMF_REPL_60D_CAP1X_vs_DBMF_BH"], paired_live=paired["repl_1x_vs_live"],
        placebo_p=placebo_p_1x, subperiods=subperiods, arm_name="DBMF_REPL_60D_CAP1X",
    )
    v_h2a, g_h2a = _classify_h2(
        cand=blend_dbmf_bh, live=live_exact, long100=long_ung, spy_bh=spy_bh,
        blend_lc=blend_lc, paired_live=paired["blend_dbmf_bh_vs_live"],
        subperiods=subperiods, arm_name="BLEND_60_40_LONG100_DBMF_BH",
    )
    v_h2b, g_h2b = _classify_h2(
        cand=blend_dbmf_repl, live=live_exact, long100=long_ung, spy_bh=spy_bh,
        blend_lc=blend_lc, paired_live=paired["blend_dbmf_repl_vs_live"],
        subperiods=subperiods, arm_name="BLEND_60_40_LONG100_DBMF_REPL",
    )

    return {
        "track": "fq_us",
        "window": [str(oos_dates[0].date()), str(oos_dates[-1].date())],
        "oos_days": int(len(oos_dates)),
        "rebal_count": int(len(rebal_dates)),
        "arms": {k: _strip_eq(v) for k, v in arms_map.items()},
        "kmlm_diag": {
            "window": [str(kmlm_oos[0].date()), str(kmlm_oos[-1].date())],
            "oos_days": int(len(kmlm_oos)),
            "KMLM_BH": _strip_eq(kmlm_bh),
            "KMLM_REPL_60D": _strip_eq(kmlm_repl),
            "tracking": tracking["KMLM_REPL_60D_vs_KMLM_BH"],
        },
        "tracking": tracking,
        "weights": {
            "DBMF_REPL_60D": _weight_summary(t_repl_2x),
            "DBMF_REPL_60D_CAP1X": _weight_summary(t_repl_1x),
        },
        "placebos": {
            "DBMF_REPL_60D": {
                "n": PLACEBO_DRAWS,
                "seed": SEED,
                "median_sharpe": round(float(np.median(pl_sr_2x)), 4),
                "max_sharpe": round(float(np.max(pl_sr_2x)), 4),
                "p_value": round(float(placebo_p_2x), 4),
            },
            "DBMF_REPL_60D_CAP1X": {
                "n": PLACEBO_DRAWS,
                "seed": SEED,
                "median_sharpe": round(float(np.median(pl_sr_1x)), 4),
                "max_sharpe": round(float(np.max(pl_sr_1x)), 4),
                "p_value": round(float(placebo_p_1x), 4),
            },
        },
        "corr_matrix": corr_matrix,
        "paired": paired,
        "subperiods": subperiods,
        "trials": {
            "h1a_dbmf_repl_60d": {
                "idea_id": "fq-us-dbmf-repl-60d-v1",
                "change_type": "E",
                "arm": "DBMF_REPL_60D",
                "gates": g_h1a,
                "verdict": v_h1a,
            },
            "h1b_dbmf_repl_60d_cap1x": {
                "idea_id": "fq-us-dbmf-repl-60d-cap1x-v1",
                "change_type": "E",
                "arm": "DBMF_REPL_60D_CAP1X",
                "gates": g_h1b,
                "verdict": v_h1b,
            },
            "h2a_blend_long100_dbmf_bh": {
                "idea_id": "fq-us-blend-60-40-long100-dbmf-bh-v1",
                "change_type": "B",
                "arm": "BLEND_60_40_LONG100_DBMF_BH",
                "gates": g_h2a,
                "verdict": v_h2a,
            },
            "h2b_blend_long100_dbmf_repl": {
                "idea_id": "fq-us-blend-60-40-long100-dbmf-repl-v1",
                "change_type": "B",
                "arm": "BLEND_60_40_LONG100_DBMF_REPL",
                "gates": g_h2b,
                "verdict": v_h2b,
            },
        },
    }


def append_to_ledger(payload: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    live = payload["arms"]["LIVE_EXACT"]
    specs = [
        ("h1a_dbmf_repl_60d", "repl_2x_vs_live", "DBMF_REPL_60D_vs_DBMF_BH"),
        ("h1b_dbmf_repl_60d_cap1x", "repl_1x_vs_live", "DBMF_REPL_60D_CAP1X_vs_DBMF_BH"),
        ("h2a_blend_long100_dbmf_bh", "blend_dbmf_bh_vs_live", None),
        ("h2b_blend_long100_dbmf_repl", "blend_dbmf_repl_vs_live", None),
    ]
    for tkey, pkey, trkey in specs:
        tr = payload["trials"][tkey]
        arm = payload["arms"][tr["arm"]]
        paired = payload["paired"][pkey]
        dk = f"fq_us:{tr['idea_id']}:{prereg_sha[:12]}"
        metrics = {
            "live_total_return": round(float(live["total_return"]), 6),
            "cand_total_return": round(float(arm["total_return"]), 6),
            "live_sharpe": round(float(live["sharpe"]), 4),
            "cand_sharpe": round(float(arm["sharpe"]), 4),
            "cand_max_drawdown": round(float(arm["max_drawdown"]), 6),
            "cand_calmar": round(float(arm["calmar"]), 4),
            "dbmf_bh_sharpe": round(float(payload["arms"]["DBMF_BH"]["sharpe"]), 4),
            "blend_lc_sharpe": round(float(payload["arms"]["BLEND_60_40_LONG100_LC"]["sharpe"]), 4),
            "paired_mean_diff_bps": paired.get("mean_diff_bps"),
            "paired_z_week": paired.get("z_week"),
        }
        if trkey:
            metrics["track_corr"] = payload["tracking"][trkey].get("corr")
            metrics["track_te_ann"] = payload["tracking"][trkey].get("te_ann")

        def _build(
            _k: int,
            previous: list[dict[str, Any]],
            _id=tr["idea_id"],
            _ct=tr["change_type"],
            _v=tr["verdict"],
            _dk=dk,
            _m=metrics,
        ) -> dict[str, Any]:
            if any(r.get("dedupe_key") == _dk for r in previous):
                raise RuntimeError(f"duplicate:{_dk}")
            return {
                "stage": "S1",
                "change_type": _ct,
                "idea_id": _id,
                "baseline_version": "fq_us_live:mom_ls_invvol_v1:stop20_ddscale",
                "verdict": _v,
                "dedupe_key": _dk,
                "prereg": str(PREREG.relative_to(REPO)),
                "prereg_sha256": prereg_sha,
                "report": str(REPORT_MD.relative_to(REPO)),
                "metrics": _m,
            }

        try:
            written.append(evolution_ledger.append_event(ledger_path, "fq_us", _build))
        except RuntimeError as exc:
            if not str(exc).startswith("duplicate:"):
                raise
    return written


def write_report(payload: dict[str, Any], prereg_sha: str, path: Path) -> None:
    order = [
        "LIVE_EXACT", "LONG100_UNGATED", "TSMOM_BI_VOL15", "TSMOM_LONG_CASH_VOL15",
        "DBMF_BH", "DBMF_REPL_60D", "DBMF_REPL_60D_CAP1X",
        "DBMF_REPL_60D_2XCOST", "DBMF_REPL_60D_CAP1X_2XCOST",
        "BLEND_60_40_LONG100_LC", "BLEND_60_40_LONG100_DBMF_BH",
        "BLEND_60_40_LONG100_DBMF_REPL", "BLEND_60_20_20", "SPY_BH",
    ]
    arms = payload["arms"]
    paired = payload["paired"]
    tr = payload["trials"]
    tk = payload["tracking"]
    pl = payload["placebos"]
    lines = [
        "# DBMF Hedge Fund Replication (60-Day Rolling Ridge) & 60/40 Crisis-Alpha Blend (S1 Report)",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-24-dbmf-replication-s1-prereg.md` (`SHA-256: {prereg_sha}`)",
        f"- **Window**: `{payload['window'][0]} .. {payload['window'][1]}` (`{payload['oos_days']}` trading days, `{payload['rebal_count']}` 20td rebalances, `holdout 2026-06-18+` **SEALED**)",
        f"- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader `1.222.0` + QuantStats `0.0.86`, `next_open`, `5bp/3bp` + `2×` cost stress)",
        "",
        "## Verdicts (`fq_us K=61–64`)",
        f"- `DBMF_REPL_60D` (`K=61`, H1a): **`{tr['h1a_dbmf_repl_60d']['verdict']}`** — `{tr['h1a_dbmf_repl_60d']['gates']}`",
        f"- `DBMF_REPL_60D_CAP1X` (`K=62`, H1b): **`{tr['h1b_dbmf_repl_60d_cap1x']['verdict']}`** — `{tr['h1b_dbmf_repl_60d_cap1x']['gates']}`",
        f"- `BLEND_60_40_LONG100_DBMF_BH` (`K=63`, H2a): **`{tr['h2a_blend_long100_dbmf_bh']['verdict']}`** — `{tr['h2a_blend_long100_dbmf_bh']['gates']}`",
        f"- `BLEND_60_40_LONG100_DBMF_REPL` (`K=64`, H2b): **`{tr['h2b_blend_long100_dbmf_repl']['verdict']}`** — `{tr['h2b_blend_long100_dbmf_repl']['gates']}`",
        "",
        "## 1. Full-Window Performance (`2019-08-05 .. 2026-06-08`)",
        "",
        "| Arm | Total Ret | CAGR | Ann Vol | Sharpe | MaxDD | Calmar | Avg Gross | Avg Turn |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in order:
        m = arms[name]
        lines.append(
            f"| `{name}` | {m['total_return']*100:+.2f}% | {m['cagr']*100:+.2f}% | {m['ann_vol']*100:.2f}% | "
            f"{m['sharpe']:.3f} | {m['max_drawdown']*100:.2f}% | {m['calmar']:.3f} | "
            f"{m.get('avg_gross', 0):.2f}x | {m.get('avg_turnover', 0):.3f} |"
        )
    lines.extend([
        "",
        "## 2. Tracking Fidelity, Cost Stress & Placebos",
        "",
        "| Pair | Corr | Corr² | R² Track | TE Ann | Beta | Alpha Ann | IS R² (mean) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for k in ("DBMF_REPL_60D_vs_DBMF_BH", "DBMF_REPL_60D_CAP1X_vs_DBMF_BH", "TSMOM_BI_vs_DBMF_BH", "TSMOM_LC_vs_DBMF_BH", "KMLM_REPL_60D_vs_KMLM_BH"):
        d = tk[k]
        is_r2 = f"{d['mean_is_r2']:.3f}" if d.get("mean_is_r2") is not None else "-"
        lines.append(
            f"| `{k}` | {d.get('corr', 0):.3f} | {d.get('corr_sq', 0):.3f} | {d.get('r2_tracking', 0):.3f} | "
            f"{d.get('te_ann', 0)*100:.2f}% | {d.get('beta_to_ref', 0):.3f} | {d.get('alpha_ann_vs_ref', 0)*100:+.2f}% | {is_r2} |"
        )
    kd = payload["kmlm_diag"]
    lines.extend([
        "",
        f"- **Placebo `DBMF_REPL_60D`** (`N={pl['DBMF_REPL_60D']['n']}`, seed `{SEED}`): median SR `{pl['DBMF_REPL_60D']['median_sharpe']:.3f}`, max `{pl['DBMF_REPL_60D']['max_sharpe']:.3f}`, **`p={pl['DBMF_REPL_60D']['p_value']:.4f}`**",
        f"- **Placebo `DBMF_REPL_60D_CAP1X`**: median SR `{pl['DBMF_REPL_60D_CAP1X']['median_sharpe']:.3f}`, max `{pl['DBMF_REPL_60D_CAP1X']['max_sharpe']:.3f}`, **`p={pl['DBMF_REPL_60D_CAP1X']['p_value']:.4f}`**",
        f"- **`KMLM` generalization (`{kd['window'][0]}..{kd['window'][1]}`)**: `KMLM_BH {kd['KMLM_BH']['total_return']*100:+.2f}% / SR {kd['KMLM_BH']['sharpe']:.3f} / DD {kd['KMLM_BH']['max_drawdown']*100:.2f}%` vs `KMLM_REPL_60D {kd['KMLM_REPL_60D']['total_return']*100:+.2f}% / SR {kd['KMLM_REPL_60D']['sharpe']:.3f} / DD {kd['KMLM_REPL_60D']['max_drawdown']*100:.2f}%`",
        "",
        "## 3. Paired Weekly-Clustered Comparisons (`z_week`)",
        "",
    ])
    for pk in (
        "repl_2x_vs_live", "repl_2x_vs_dbmf_bh", "repl_1x_vs_live", "repl_1x_vs_dbmf_bh",
        "blend_dbmf_bh_vs_live", "blend_dbmf_bh_vs_lc",
        "blend_dbmf_repl_vs_live", "blend_dbmf_repl_vs_lc",
        "blend_60_20_20_vs_live", "blend_60_20_20_vs_lc",
    ):
        d = paired[pk]
        lines.append(f"- `{pk}`: `{d['mean_diff_bps']:+.2f} bps/d (z={d['z_week']:+.2f})`")

    lines.extend([
        "",
        "## 4. Sub-Periods (Return / Sharpe / MaxDD)",
        "",
        "| Arm | `2019-2021` | `2022_only` | `2023-2026H1` |",
        "|---|---|---|---|",
    ])
    for name in order:
        cells = []
        for sk, _, _ in SUB_RANGES:
            d = payload["subperiods"][sk][name]
            cells.append(f"{d['ret']*100:+.2f}% / {d['sharpe']:.2f} / {d['dd']*100:.1f}%")
        lines.append(f"| `{name}` | " + " | ".join(cells) + " |")

    cnames = list(payload["corr_matrix"].keys())
    lines.extend([
        "",
        "## 5. Daily Return Correlation Matrix",
        "",
        "| | " + " | ".join(f"`{n}`" for n in cnames) + " |",
        "|---|" + "---:|" * len(cnames),
    ])
    for r in cnames:
        lines.append(f"| `{r}` | " + " | ".join(f"{payload['corr_matrix'][r][c]:.3f}" for c in cnames) + " |")

    ws = payload["weights"]["DBMF_REPL_60D"]
    lines.extend([
        "",
        "## 6. `DBMF_REPL_60D` Average Weights",
        "",
        "| ETF | Full Mean | Full Mean |w| | 2022 Mean |",
        "|---|---:|---:|---:|",
    ])
    for s in TRADFI_SYMS:
        lines.append(
            f"| `{s}` | {ws['full_mean_weight'][s]:+.3f} | {ws['full_mean_abs_weight'][s]:.3f} | {ws['y2022_mean_weight'].get(s, 0.0):+.3f} |"
        )
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", type=Path, default=REPO / "data/factor_mining")
    parser.add_argument("--no-ledger", action="store_true")
    args = parser.parse_args()

    t0 = time.time()
    prereg_sha = guard_prereg()
    payload = run_study(args.data_root)
    payload["generated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    payload["elapsed_s"] = round(time.time() - t0, 1)
    payload["prereg_sha256"] = prereg_sha

    RESULTS_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report(payload, prereg_sha, REPORT_MD)

    if not args.no_ledger:
        rows = append_to_ledger(payload, prereg_sha)
        print(f"Appended {len(rows)} ledger rows: {[(r['K'], r['idea_id'], r['verdict']) for r in rows]}", flush=True)
    print(f"Done in {payload['elapsed_s']}s -> {REPORT_MD.relative_to(REPO)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
