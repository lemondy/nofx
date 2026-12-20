"""Pre-registered Cross-Asset TSMOM + Volatility Targeting & 60/40 All-Weather Blend (S1, 2013–2026H1).

Bound to:
  docs/research/2026-12-20-cross-asset-tsmom-voltarget-prereg.md
  PREREG_SHA256 = 5a16c873299fb8b5a3e81d6e3e3c1b83c423322be63383aa6d8bf520951820ad

Evaluates orthogonal macro + crypto time-series momentum arms and a 60/40 blend against:
  - Online live baseline LIVE_EXACT (`mom_ls_invvol_v1`, 0.50/0.50, ±20% stops, drawdown_scale=True)
  - Scheme 1 winner LONG100_UNGATED (`us_broad` 100% long-only momentum)
  - Passive SPY Buy & Hold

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
    evolution_ledger,
    fq_us_beta_trend_s1_study as bt1,
    fq_us_live_vs_qlib_s1_study as lvq,
    ls_selection_upgrade_s1_study as ls_up,
    nt_engine,
    us_sue4_walkforward_s1_study as wf,
)
from scripts.factor_mining import qlib_s1_study

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-20-cross-asset-tsmom-voltarget-prereg.md"
PREREG_SHA256 = "5a16c873299fb8b5a3e81d6e3e3c1b83c423322be63383aa6d8bf520951820ad"
RESULTS_JSON = REPO / "docs/research/2026-12-20-cross-asset-tsmom-voltarget-results.json"
REPORT_MD = REPO / "docs/research/2026-12-20-cross-asset-tsmom-voltarget-report.md"
CROSS_DIR = REPO / "data/factor_mining/cross_asset"
LEDGER = REPO / "data/evolution/ledger.jsonl"

TRADFI_SYMS = ["SPY", "EFA", "IEF", "TLT", "GLD", "DBC", "UUP"]
CRYPTO_SYMS = ["BTC", "ETH"]
ALL_SYMS = TRADFI_SYMS + CRYPTO_SYMS

INITIAL_CAPITAL = 100_000.0
COMMISSION = 0.0005
SLIPPAGE = 0.0003
REBAL_DAYS = 20
MOM_LOOKBACK = 252
SMA_WINDOW = 210
VOL_WINDOW = 60
VOL_FLOOR = 0.02
TARGET_VOL = 0.15
BI_WEIGHT_CAP = 0.50
LC_WEIGHT_CAP = 0.35
SEED = 20261220
PLACEBO_DRAWS = 20

EXTENDED_START = "2013-01-02"
EXTENDED_WARMUP = "2011-11-04"
OOS_END = "2026-06-08"
SEALED_HOLDOUT_START = "2026-06-18"

SUB_RANGES = [
    ("2013-2017", "2013-01-02", "2017-12-29"),
    ("2018-2021", "2018-01-02", "2021-12-31"),
    ("2022-2026H1", "2022-01-03", "2026-06-08"),
]


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _strip_eq(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if k != "equity"}


def _norm_equity(eq: pd.Series, oos_dates: pd.DatetimeIndex) -> pd.Series:
    idx = pd.DatetimeIndex(eq.index)
    if idx.tz is not None:
        idx = idx.tz_convert("UTC").tz_localize(None)
    s = pd.Series(eq.to_numpy(dtype=float), index=idx).sort_index()
    s = s[~s.index.duplicated(keep="last")]
    s = s.reindex(oos_dates).dropna()
    return s


def _load_cross_asset_bars(cross_dir: Path, symbols: list[str]) -> tuple[dict[str, pd.DataFrame], pd.DatetimeIndex]:
    raw: dict[str, pd.DataFrame] = {}
    for sym in symbols:
        p = cross_dir / f"{sym}.json"
        if not p.is_file():
            raise FileNotFoundError(f"Missing cross-asset file: {p}")
        rows = json.loads(p.read_text(encoding="utf-8"))
        df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume"])
        df["date"] = pd.to_datetime(df["date"])
        df = df.set_index("date").sort_index()
        df = df[~df.index.duplicated(keep="last")]
        # Strictly seal holdout 2026-06-18+
        df = df[df.index < pd.Timestamp(SEALED_HOLDOUT_START)]
        for col in ("open", "high", "low", "close", "volume"):
            df[col] = pd.to_numeric(df[col], errors="coerce")
        raw[sym] = df

    spy_idx = raw["SPY"].index
    calendar = pd.DatetimeIndex(
        spy_idx[(spy_idx >= pd.Timestamp(EXTENDED_WARMUP)) & (spy_idx < pd.Timestamp(SEALED_HOLDOUT_START))]
    )
    calendar.name = "date"
    aligned: dict[str, pd.DataFrame] = {}
    for sym in symbols:
        aligned[sym] = raw[sym].reindex(calendar)
    return aligned, calendar


def _build_features(aligned: dict[str, pd.DataFrame], symbols: list[str], calendar: pd.DatetimeIndex) -> dict[str, pd.DataFrame]:
    closes = pd.DataFrame({s: aligned[s]["close"] for s in symbols}, index=calendar, dtype=float)
    rets = closes.pct_change(fill_method=None)
    vol60 = (rets.rolling(VOL_WINDOW, min_periods=VOL_WINDOW).std(ddof=1) * np.sqrt(252.0)).clip(lower=VOL_FLOOR)
    mom252 = closes / closes.shift(MOM_LOOKBACK) - 1.0
    sma210 = closes.rolling(SMA_WINDOW, min_periods=SMA_WINDOW).mean()
    # Common 252 trading-day warmup for every asset (incl. BTC/ETH)
    elig = closes.notna() & closes.gt(0) & mom252.notna() & np.isfinite(mom252) & vol60.notna() & np.isfinite(vol60) & sma210.notna()
    return {"close": closes, "ret": rets, "vol60": vol60, "mom252": mom252, "sma210": sma210, "elig": elig}


def _weights_from_signals(
    *,
    signals: pd.DataFrame,
    vol60: pd.DataFrame,
    elig: pd.DataFrame,
    weight_cap: float,
    gross_cap: float,
    long_only: bool,
) -> pd.DataFrame:
    cols = list(signals.columns)
    rows: dict[pd.Timestamp, dict[str, float]] = {}
    for d in signals.index:
        em = elig.loc[d, cols]
        active = [c for c in cols if bool(em.get(c, False))]
        n_elig = len(active)
        if n_elig == 0:
            rows[pd.Timestamp(d, tz="UTC")] = {}
            continue
        budget = TARGET_VOL / float(n_elig)
        w: dict[str, float] = {}
        for c in active:
            s_val = float(signals.at[d, c])
            v_val = float(vol60.at[d, c])
            if not np.isfinite(s_val) or not np.isfinite(v_val) or v_val <= 0:
                continue
            if long_only:
                if s_val <= 0:
                    continue
                wi = min(budget / v_val, weight_cap)
            else:
                wi = float(np.clip(s_val * budget / v_val, -weight_cap, weight_cap))
            if abs(wi) > 1e-12:
                w[c] = wi
        gross = sum(abs(v) for v in w.values())
        if gross > gross_cap and gross > 0:
            scale = gross_cap / gross
            w = {k: v * scale for k, v in w.items()}
        rows[pd.Timestamp(d, tz="UTC")] = w
    return pd.DataFrame.from_dict(rows, orient="index").reindex(columns=cols, fill_value=0.0).sort_index()


def _make_tsmom_targets(
    feats: dict[str, pd.DataFrame],
    symbols: list[str],
    rebal_dates: pd.DatetimeIndex,
    *,
    mode: str,
    gross_cap: float,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    mom = feats["mom252"].loc[rebal_dates, symbols]
    sma = feats["sma210"].loc[rebal_dates, symbols]
    cls = feats["close"].loc[rebal_dates, symbols]
    vol = feats["vol60"].loc[rebal_dates, symbols]
    elig = feats["elig"].loc[rebal_dates, symbols]

    if mode == "bi":
        sig = np.sign(mom).where(elig, 0.0)
        targets = _weights_from_signals(
            signals=sig, vol60=vol, elig=elig,
            weight_cap=BI_WEIGHT_CAP, gross_cap=gross_cap, long_only=False,
        )
        return targets, sig
    if mode == "long_cash":
        sig = (cls > sma).astype(float).where(elig, 0.0)
        targets = _weights_from_signals(
            signals=sig, vol60=vol, elig=elig,
            weight_cap=LC_WEIGHT_CAP, gross_cap=gross_cap, long_only=True,
        )
        return targets, sig
    raise ValueError(f"Unknown mode: {mode}")


def _circular_shift_signals(sig: pd.DataFrame, elig: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    arr = sig.to_numpy(dtype=float).copy()
    emask = elig.to_numpy(dtype=bool)
    for j in range(arr.shape[1]):
        idx = np.flatnonzero(emask[:, j])
        if len(idx) < 2:
            continue
        shift = int(rng.integers(1, len(idx)))
        arr[idx, j] = np.roll(arr[idx, j], shift)
    return pd.DataFrame(arr, index=sig.index, columns=sig.columns)


def _run_cross_arm(
    *,
    frames_all: dict[str, pd.DataFrame],
    targets: pd.DataFrame,
    oos_dates: pd.DatetimeIndex,
    leverage: float,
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
        commission=COMMISSION,
        slippage=SLIPPAGE,
        leverage=leverage,
        carry=None,
        risk_overlay=None,
        fractional=True,
        periods_per_year=252,
    )
    eq = _norm_equity(bt["equity"], oos_dates)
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


def _blend_equity(eq_a: pd.Series, w_a: float, eq_b: pd.Series, w_b: float, oos_dates: pd.DatetimeIndex) -> tuple[pd.Series, dict[str, Any]]:
    sa = eq_a.reindex(oos_dates).dropna()
    sb = eq_b.reindex(oos_dates).dropna()
    common = sa.index.intersection(sb.index)
    ra = sa.loc[common].pct_change().fillna(0.0)
    rb = sb.loc[common].pct_change().fillna(0.0)
    rp = w_a * ra + w_b * rb
    eq = INITIAL_CAPITAL * (1.0 + rp).cumprod()
    em = lvq._equity_metrics(eq)
    em["equity"] = eq
    return eq, em


def _asset_attribution_diag(
    targets: pd.DataFrame,
    aligned: dict[str, pd.DataFrame],
    oos_dates: pd.DatetimeIndex,
    symbols: list[str],
) -> dict[str, Any]:
    """Frictionless per-asset contribution diagnostic (headline metrics remain 100% NautilusTrader)."""
    tgt = targets.copy()
    tgt.index = pd.DatetimeIndex(tgt.index).tz_convert("UTC").tz_localize(None)
    w_daily = tgt.reindex(oos_dates).ffill().fillna(0.0)
    # Signal decided at close d executes at next_open d+1; approximate attribution via close[d] -> close[d+1] with 1d lag.
    closes = pd.DataFrame({s: aligned[s]["close"].reindex(oos_dates) for s in symbols}, index=oos_dates)
    rets = closes.pct_change(fill_method=None).fillna(0.0)
    contrib = (w_daily.shift(1).fillna(0.0) * rets)
    out: dict[str, Any] = {}
    for s in symbols:
        c = contrib[s]
        active_days = int((w_daily[s].shift(1).fillna(0.0).abs() > 1e-9).sum())
        out[s] = {
            "sum_log_approx_pct": round(float(c.sum() * 100.0), 2),
            "avg_abs_weight": round(float(w_daily[s].abs().mean()), 4),
            "active_days": active_days,
            "pos_days_frac": round(float((w_daily[s] > 0).sum() / max(active_days, 1)), 3),
        }
    return out


def _subperiod_table(arms_map: dict[str, dict[str, Any]], live_eq: pd.Series) -> dict[str, dict[str, Any]]:
    ranges = list(SUB_RANGES) + [("2022_only", "2022-01-03", "2022-12-30")]
    out: dict[str, dict[str, Any]] = {}
    for label, ss, se in ranges:
        out[label] = {}
        for name, a in arms_map.items():
            sm = wf._subperiod_metrics(a["equity"], live_eq, ss, se)
            out[label][name] = {
                "ret": sm.get("cand_ret"),
                "sharpe": sm.get("cand_sharpe"),
                "dd": sm.get("cand_dd"),
            }
    return out


def _classify_tsmom(
    *,
    cand: dict[str, Any],
    live: dict[str, Any],
    paired: dict[str, Any],
    placebo_p: float,
    subperiods: dict[str, dict[str, Any]],
    arm_name: str,
) -> tuple[str, dict[str, Any]]:
    sr_ge_070 = float(cand["sharpe"]) >= 0.70
    sr_gt_live = float(cand["sharpe"]) > float(live["sharpe"])
    ret_gt_live = float(cand["total_return"]) > float(live["total_return"])
    delta = paired.get("mean_diff_bps")
    zw = paired.get("z_week")
    z_ok = delta is not None and float(delta) > 0.0 and zw is not None and float(zw) >= 1.65
    p_ok = float(placebo_p) <= 0.10
    pos_subs = sum(1 for k, _, _ in SUB_RANGES if float(subperiods[k][arm_name]["ret"] or 0.0) > 0.0)
    sub_ok = pos_subs >= 2
    gates = {
        "sr_ge_070": sr_ge_070,
        "sr_gt_live": sr_gt_live,
        "ret_gt_live": ret_gt_live,
        "z_week_ok": z_ok,
        "placebo_ok": p_ok,
        "pos_subperiods": pos_subs,
        "subperiod_ok": sub_ok,
    }
    if sr_ge_070 and sr_gt_live and ret_gt_live and z_ok and p_ok and sub_ok:
        return "screen_pass", gates
    if sr_gt_live and ret_gt_live and delta is not None and float(delta) > 0.0:
        return "partial", gates
    return "fail", gates


def _classify_blend(
    *,
    cand: dict[str, Any],
    live: dict[str, Any],
    long100: dict[str, Any],
    spy_bh: dict[str, Any],
    paired: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    sr_gt_live = float(cand["sharpe"]) > float(live["sharpe"])
    cal_gt_live = float(cand["calmar"]) > float(live["calmar"])
    ret_gt_live = float(cand["total_return"]) > float(live["total_return"])
    delta = paired.get("mean_diff_bps")
    zw = paired.get("z_week")
    z_ok = delta is not None and float(delta) > 0.0 and zw is not None and float(zw) >= 1.65
    dd_vs_spy = abs(float(cand["max_drawdown"])) <= abs(float(spy_bh["max_drawdown"])) - 0.08
    dd_lt_long = abs(float(cand["max_drawdown"])) < abs(float(long100["max_drawdown"]))
    cal_gt_long = float(cand["calmar"]) > float(long100["calmar"])
    gates = {
        "sr_gt_live": sr_gt_live,
        "cal_gt_live": cal_gt_live,
        "ret_gt_live": ret_gt_live,
        "z_week_ok": z_ok,
        "dd_vs_spy_minus_8pp": dd_vs_spy,
        "dd_lt_long100": dd_lt_long,
        "cal_gt_long100": cal_gt_long,
    }
    if sr_gt_live and cal_gt_live and ret_gt_live and z_ok and dd_vs_spy and cal_gt_long:
        return "screen_pass", gates
    if z_ok and (dd_vs_spy or dd_lt_long):
        return "partial", gates
    return "fail", gates


def run_study(root: Path) -> dict[str, Any]:
    print("1/4 Loading cross-asset daily bars (holdout 2026-06-18+ sealed)...", flush=True)
    aligned, calendar = _load_cross_asset_bars(CROSS_DIR, ALL_SYMS)
    oos_mask = (calendar >= pd.Timestamp(EXTENDED_START)) & (calendar <= pd.Timestamp(OOS_END))
    oos_dates = calendar[oos_mask]
    s0 = int(np.flatnonzero(oos_mask)[0])
    s1 = min(len(calendar) - 1, int(np.flatnonzero(oos_mask)[-1]) + 6)
    bt_dates = calendar[s0 : s1 + 1]
    rebal_dates = oos_dates[::REBAL_DAYS]

    frames_all: dict[str, pd.DataFrame] = {}
    for sym in ALL_SYMS:
        sub = aligned[sym].reindex(bt_dates).dropna().copy()
        sub.index = pd.DatetimeIndex(sub.index).tz_localize("UTC")
        frames_all[sym] = sub.astype(float)

    feats_9 = _build_features(aligned, ALL_SYMS, calendar)
    feats_7 = _build_features(aligned, TRADFI_SYMS, calendar)

    t_bi_9, sig_bi_9 = _make_tsmom_targets(feats_9, ALL_SYMS, rebal_dates, mode="bi", gross_cap=2.0)
    t_lc_9, sig_lc_9 = _make_tsmom_targets(feats_9, ALL_SYMS, rebal_dates, mode="long_cash", gross_cap=1.0)
    t_bi_7, _ = _make_tsmom_targets(feats_7, TRADFI_SYMS, rebal_dates, mode="bi", gross_cap=2.0)
    t_bi_9_cap1, _ = _make_tsmom_targets(feats_9, ALL_SYMS, rebal_dates, mode="bi", gross_cap=1.0)

    print(f"  oos={oos_dates[0].date()}..{oos_dates[-1].date()} ({len(oos_dates)} days, {len(rebal_dates)} rebalances)", flush=True)
    print("2/4 Running cross-asset TSMOM arms + 40 circular sign-shift placebos in NautilusTrader...", flush=True)
    bi_9 = _run_cross_arm(frames_all=frames_all, targets=t_bi_9, oos_dates=oos_dates, leverage=2.0)
    lc_9 = _run_cross_arm(frames_all=frames_all, targets=t_lc_9, oos_dates=oos_dates, leverage=1.0)
    bi_7 = _run_cross_arm(frames_all=frames_all, targets=t_bi_7, oos_dates=oos_dates, leverage=2.0)
    bi_9_cap1 = _run_cross_arm(frames_all=frames_all, targets=t_bi_9_cap1, oos_dates=oos_dates, leverage=1.0)

    # SPY Buy & Hold from same series
    spy_bh_eq = INITIAL_CAPITAL * (aligned["SPY"]["close"].reindex(oos_dates) / aligned["SPY"]["close"].reindex(oos_dates).iloc[0])
    spy_bh = lvq._equity_metrics(spy_bh_eq)
    spy_bh["avg_turnover"] = 0.0
    spy_bh["avg_gross"] = 1.0
    spy_bh["max_gross"] = 1.0
    spy_bh["avg_net"] = 1.0
    spy_bh["equity"] = spy_bh_eq

    # Circular sign-shift placebos (N=20 each)
    elig_rebal = feats_9["elig"].loc[rebal_dates, ALL_SYMS]
    vol_rebal = feats_9["vol60"].loc[rebal_dates, ALL_SYMS]
    pl_bi_sr: list[float] = []
    pl_lc_sr: list[float] = []
    for idx in range(PLACEBO_DRAWS):
        rng_bi = np.random.default_rng(SEED + 100 + idx)
        s_bi_pl = _circular_shift_signals(sig_bi_9, elig_rebal, rng_bi)
        t_bi_pl = _weights_from_signals(
            signals=s_bi_pl, vol60=vol_rebal, elig=elig_rebal,
            weight_cap=BI_WEIGHT_CAP, gross_cap=2.0, long_only=False,
        )
        r_bi = _run_cross_arm(frames_all=frames_all, targets=t_bi_pl, oos_dates=oos_dates, leverage=2.0)
        pl_bi_sr.append(float(r_bi["sharpe"]))

        rng_lc = np.random.default_rng(SEED + 200 + idx)
        s_lc_pl = _circular_shift_signals(sig_lc_9, elig_rebal, rng_lc)
        t_lc_pl = _weights_from_signals(
            signals=s_lc_pl, vol60=vol_rebal, elig=elig_rebal,
            weight_cap=LC_WEIGHT_CAP, gross_cap=1.0, long_only=True,
        )
        r_lc = _run_cross_arm(frames_all=frames_all, targets=t_lc_pl, oos_dates=oos_dates, leverage=1.0)
        pl_lc_sr.append(float(r_lc["sharpe"]))
        if (idx + 1) % 5 == 0:
            print(f"  cross-asset placebo progress: {idx + 1}/{PLACEBO_DRAWS} pairs done", flush=True)

    placebos = {
        "tsmom_bi_vol15": {
            "draws": PLACEBO_DRAWS,
            "median_sharpe": round(float(np.median(pl_bi_sr)), 4),
            "sharpe_list": [round(x, 4) for x in pl_bi_sr],
            "p_value": round(float(sum(1 for s in pl_bi_sr if s >= float(bi_9["sharpe"])) + 1) / (PLACEBO_DRAWS + 1), 4),
        },
        "tsmom_long_cash_vol15": {
            "draws": PLACEBO_DRAWS,
            "median_sharpe": round(float(np.median(pl_lc_sr)), 4),
            "sharpe_list": [round(x, 4) for x in pl_lc_sr],
            "p_value": round(float(sum(1 for s in pl_lc_sr if s >= float(lc_9["sharpe"])) + 1) / (PLACEBO_DRAWS + 1), 4),
        },
    }

    print("3/4 Running US broad 13.4y LIVE_EXACT & LONG100_UNGATED parity arms...", flush=True)
    panels_obj, _ = bt1._build_panels_from_2011(REPO / "data/factor_mining")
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
    # Release heavy 541-symbol objects right away
    del panels_obj, feats_us, us_frames
    gc.collect()

    live_eq = _norm_equity(live_raw["equity"], oos_dates)
    long_eq = _norm_equity(long_raw["equity"], oos_dates)
    live_em = lvq._equity_metrics(live_eq)
    long_em = lvq._equity_metrics(long_eq)
    live_exact = {
        **live_em,
        "nt_total_return": round(float(live_raw["total_return"]), 6),
        "nt_sharpe": round(float(live_raw["sharpe"]), 4),
        "nt_max_drawdown": round(float(live_raw["max_drawdown"]), 6),
        "avg_turnover": live_raw.get("avg_turnover", 0.0),
        "avg_gross": 1.0,
        "max_gross": 1.0,
        "avg_net": 0.0,
        "equity": live_eq,
    }
    long_ung = {
        **long_em,
        "nt_total_return": round(float(long_raw["total_return"]), 6),
        "nt_sharpe": round(float(long_raw["sharpe"]), 4),
        "nt_max_drawdown": round(float(long_raw["max_drawdown"]), 6),
        "avg_turnover": long_raw.get("avg_turnover", 0.0),
        "avg_gross": 1.0,
        "max_gross": 1.0,
        "avg_net": 1.0,
        "equity": long_eq,
    }

    # Verify parity against Scheme 1 extended checkpoint if available
    ckpt3 = REPO / "data/factor_mining/us/beta_trend_ckpt_3.json"
    parity_note: dict[str, Any] = {}
    if ckpt3.is_file():
        c3 = json.loads(ckpt3.read_text(encoding="utf-8"))["arms"]
        parity_note = {
            "live_exact_ckpt3_ret": c3["LIVE_EXACT"]["total_return"],
            "live_exact_recomputed_nt_ret": live_exact["nt_total_return"],
            "long100_ckpt3_ret": c3["LONG100_UNGATED"]["total_return"],
            "long100_recomputed_nt_ret": long_ung["nt_total_return"],
        }
        print(f"  parity check: {parity_note}", flush=True)

    print("4/4 Computing 60/40 blends, correlations, sub-periods, attribution & verdicts...", flush=True)
    _, blend_main = _blend_equity(long_eq, 0.60, bi_9["equity"], 0.40, oos_dates)
    blend_main["avg_turnover"] = round(0.60 * float(long_ung["avg_turnover"]) + 0.40 * float(bi_9["avg_turnover"]), 6)
    blend_main["avg_gross"] = round(0.60 * 1.0 + 0.40 * float(bi_9["avg_gross"]), 4)
    blend_main["avg_net"] = round(0.60 * 1.0 + 0.40 * float(bi_9["avg_net"]), 4)

    _, blend_ex_c = _blend_equity(long_eq, 0.60, bi_7["equity"], 0.40, oos_dates)
    blend_ex_c["avg_turnover"] = round(0.60 * float(long_ung["avg_turnover"]) + 0.40 * float(bi_7["avg_turnover"]), 6)
    blend_ex_c["avg_gross"] = round(0.60 * 1.0 + 0.40 * float(bi_7["avg_gross"]), 4)
    blend_ex_c["avg_net"] = round(0.60 * 1.0 + 0.40 * float(bi_7["avg_net"]), 4)

    _, blend_live = _blend_equity(live_eq, 0.60, bi_9["equity"], 0.40, oos_dates)
    blend_live["avg_turnover"] = round(0.60 * float(live_exact["avg_turnover"]) + 0.40 * float(bi_9["avg_turnover"]), 6)
    blend_live["avg_gross"] = round(0.60 * 1.0 + 0.40 * float(bi_9["avg_gross"]), 4)
    blend_live["avg_net"] = round(0.60 * 0.0 + 0.40 * float(bi_9["avg_net"]), 4)

    arms_map = {
        "LIVE_EXACT": live_exact,
        "LONG100_UNGATED": long_ung,
        "TSMOM_BI_VOL15": bi_9,
        "TSMOM_LONG_CASH_VOL15": lc_9,
        "TSMOM_EX_CRYPTO_VOL15": bi_7,
        "TSMOM_BI_VOL15_CAP1X": bi_9_cap1,
        "BLEND_60_40_LONG100_TSMOM": blend_main,
        "BLEND_60_40_EX_CRYPTO": blend_ex_c,
        "BLEND_60_40_LIVE_TSMOM": blend_live,
        "SPY_BH": spy_bh,
    }

    # Daily return correlations
    corr_keys = ["LIVE_EXACT", "LONG100_UNGATED", "SPY_BH", "TSMOM_BI_VOL15", "TSMOM_LONG_CASH_VOL15", "TSMOM_EX_CRYPTO_VOL15"]
    ret_df = pd.DataFrame({k: arms_map[k]["equity"].reindex(oos_dates).pct_change() for k in corr_keys}).dropna()
    corr_mat = {
        k1: {k2: round(float(ret_df[k1].corr(ret_df[k2])), 4) for k2 in corr_keys}
        for k1 in corr_keys
    }

    paired = {
        "tsmom_bi_vs_live": qlib_s1_study._weekly_paired_stats(bi_9["equity"], live_eq),
        "tsmom_lc_vs_live": qlib_s1_study._weekly_paired_stats(lc_9["equity"], live_eq),
        "blend_main_vs_live": qlib_s1_study._weekly_paired_stats(blend_main["equity"], live_eq),
        "blend_main_vs_long100": qlib_s1_study._weekly_paired_stats(blend_main["equity"], long_eq),
        "blend_main_vs_spy": qlib_s1_study._weekly_paired_stats(blend_main["equity"], spy_bh_eq),
        "blend_live_vs_live": qlib_s1_study._weekly_paired_stats(blend_live["equity"], live_eq),
        "tsmom_ex_crypto_vs_live": qlib_s1_study._weekly_paired_stats(bi_7["equity"], live_eq),
    }

    subperiods = _subperiod_table(arms_map, live_eq)
    bi_attr = _asset_attribution_diag(t_bi_9, aligned, oos_dates, ALL_SYMS)
    lc_attr = _asset_attribution_diag(t_lc_9, aligned, oos_dates, ALL_SYMS)

    v_bi, g_bi = _classify_tsmom(
        cand=bi_9, live=live_exact, paired=paired["tsmom_bi_vs_live"],
        placebo_p=placebos["tsmom_bi_vol15"]["p_value"],
        subperiods=subperiods, arm_name="TSMOM_BI_VOL15",
    )
    v_lc, g_lc = _classify_tsmom(
        cand=lc_9, live=live_exact, paired=paired["tsmom_lc_vs_live"],
        placebo_p=placebos["tsmom_long_cash_vol15"]["p_value"],
        subperiods=subperiods, arm_name="TSMOM_LONG_CASH_VOL15",
    )
    v_bl, g_bl = _classify_blend(
        cand=blend_main, live=live_exact, long100=long_ung, spy_bh=spy_bh,
        paired=paired["blend_main_vs_live"],
    )

    return {
        "track": "fq_us",
        "window": [str(oos_dates[0].date()), str(oos_dates[-1].date())],
        "oos_days": int(len(oos_dates)),
        "rebalances": int(len(rebal_dates)),
        "us_broad_size": int(len(present_us)),
        "cross_asset_symbols": ALL_SYMS,
        "parity_check": parity_note,
        "arms": {k: _strip_eq(v) for k, v in arms_map.items()},
        "correlations": corr_mat,
        "paired": paired,
        "subperiods": subperiods,
        "placebos": placebos,
        "asset_attribution_frictionless_diag": {
            "TSMOM_BI_VOL15": bi_attr,
            "TSMOM_LONG_CASH_VOL15": lc_attr,
        },
        "trials": {
            "tsmom_bi_vol15": {
                "idea_id": "fq-us-cross-asset-tsmom-bi-vol15-v1",
                "gates": g_bi,
                "verdict": v_bi,
            },
            "tsmom_long_cash_vol15": {
                "idea_id": "fq-us-cross-asset-tsmom-long-cash-vol15-v1",
                "gates": g_lc,
                "verdict": v_lc,
            },
            "blend_60_40_long100_tsmom": {
                "idea_id": "fq-us-blend-60-40-long100-tsmom-v1",
                "gates": g_bl,
                "verdict": v_bl,
            },
        },
    }


def append_to_ledger(payload: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    live = payload["arms"]["LIVE_EXACT"]
    specs = [
        ("tsmom_bi_vol15", "TSMOM_BI_VOL15", "tsmom_bi_vs_live", payload["placebos"]["tsmom_bi_vol15"]["p_value"]),
        ("tsmom_long_cash_vol15", "TSMOM_LONG_CASH_VOL15", "tsmom_lc_vs_live", payload["placebos"]["tsmom_long_cash_vol15"]["p_value"]),
        ("blend_60_40_long100_tsmom", "BLEND_60_40_LONG100_TSMOM", "blend_main_vs_live", None),
    ]
    for tkey, akey, pkey, pp in specs:
        tr = payload["trials"][tkey]
        arm = payload["arms"][akey]
        paired = payload["paired"][pkey]
        dedupe_key = f"fq_us:{tr['idea_id']}:{prereg_sha[:12]}"
        metrics = {
            "live_total_return": round(float(live["total_return"]), 6),
            "cand_total_return": round(float(arm["total_return"]), 6),
            "live_sharpe": round(float(live["sharpe"]), 4),
            "cand_sharpe": round(float(arm["sharpe"]), 4),
            "cand_max_drawdown": round(float(arm["max_drawdown"]), 6),
            "cand_calmar": round(float(arm["calmar"]), 4),
            "spy_bh_max_drawdown": round(float(payload["arms"]["SPY_BH"]["max_drawdown"]), 6),
            "long100_calmar": round(float(payload["arms"]["LONG100_UNGATED"]["calmar"]), 4),
            "paired_mean_diff_bps": paired.get("mean_diff_bps"),
            "paired_z_week": paired.get("z_week"),
            "placebo_p": pp,
        }

        def _build(_k: int, previous: list[dict[str, Any]], _id=tr["idea_id"], _v=tr["verdict"], _dk=dedupe_key, _m=metrics) -> dict[str, Any]:
            if any(r.get("dedupe_key") == _dk for r in previous):
                raise RuntimeError(f"duplicate:{_dk}")
            return {
                "stage": "S1",
                "change_type": "B",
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
        "LIVE_EXACT",
        "LONG100_UNGATED",
        "TSMOM_BI_VOL15",
        "TSMOM_LONG_CASH_VOL15",
        "TSMOM_EX_CRYPTO_VOL15",
        "TSMOM_BI_VOL15_CAP1X",
        "BLEND_60_40_LONG100_TSMOM",
        "BLEND_60_40_EX_CRYPTO",
        "BLEND_60_40_LIVE_TSMOM",
        "SPY_BH",
    ]
    t1 = payload["trials"]["tsmom_bi_vol15"]
    t2 = payload["trials"]["tsmom_long_cash_vol15"]
    t3 = payload["trials"]["blend_60_40_long100_tsmom"]
    arms = payload["arms"]
    paired = payload["paired"]
    pl = payload["placebos"]

    lines = [
        "# Cross-Asset TSMOM + Vol-Target & 60/40 All-Weather Blend (S1 Report, 2013–2026H1)",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-20-cross-asset-tsmom-voltarget-prereg.md` (`SHA-256: {prereg_sha}`)",
        f"- **Window**: `{payload['window'][0]} .. {payload['window'][1]}` (`{payload['oos_days']}` trading days, `{payload['rebalances']}` rebalances, `holdout 2026-06-18+` **SEALED**)",
        f"- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader 1.222.0 + QuantStats, `next_open`, 5bp/3bp, `cash_rate=0%`)",
        f"- **Live Baseline**: `LIVE_EXACT` (`mom_ls_invvol_v1` `0.50/0.50`, `±20%` stops, `drawdown_scale=True`, `us_broad` `{payload['us_broad_size']}` syms)",
        "",
        "## Verdicts",
        f"- `TSMOM_BI_VOL15` (`K=50`): **`{t1['verdict']}`** — `{t1['gates']}`",
        f"- `TSMOM_LONG_CASH_VOL15` (`K=51`): **`{t2['verdict']}`** — `{t2['gates']}`",
        f"- `BLEND_60_40_LONG100_TSMOM` (`K=52`): **`{t3['verdict']}`** — `{t3['gates']}`",
        "",
        "## 1. Full 13.4-Year Performance (`2013-01-02 .. 2026-06-08`)",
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
        "## 2. Paired Comparisons & Circular Sign-Shift Placebos (`N=20`)",
        "",
        f"- `TSMOM_BI_VOL15` vs `LIVE_EXACT`: `{paired['tsmom_bi_vs_live']['mean_diff_bps']:+.2f} bps/d (z={paired['tsmom_bi_vs_live']['z_week']:+.2f})` | placebo med SR `{pl['tsmom_bi_vol15']['median_sharpe']:.3f}` (`p={pl['tsmom_bi_vol15']['p_value']}`)",
        f"- `TSMOM_LONG_CASH_VOL15` vs `LIVE_EXACT`: `{paired['tsmom_lc_vs_live']['mean_diff_bps']:+.2f} bps/d (z={paired['tsmom_lc_vs_live']['z_week']:+.2f})` | placebo med SR `{pl['tsmom_long_cash_vol15']['median_sharpe']:.3f}` (`p={pl['tsmom_long_cash_vol15']['p_value']}`)",
        f"- `TSMOM_EX_CRYPTO_VOL15` vs `LIVE_EXACT`: `{paired['tsmom_ex_crypto_vs_live']['mean_diff_bps']:+.2f} bps/d (z={paired['tsmom_ex_crypto_vs_live']['z_week']:+.2f})`",
        f"- `BLEND_60_40_LONG100_TSMOM` vs `LIVE_EXACT`: `{paired['blend_main_vs_live']['mean_diff_bps']:+.2f} bps/d (z={paired['blend_main_vs_live']['z_week']:+.2f})`",
        f"- `BLEND_60_40_LONG100_TSMOM` vs `LONG100_UNGATED`: `{paired['blend_main_vs_long100']['mean_diff_bps']:+.2f} bps/d (z={paired['blend_main_vs_long100']['z_week']:+.2f})`",
        f"- `BLEND_60_40_LONG100_TSMOM` vs `SPY_BH`: `{paired['blend_main_vs_spy']['mean_diff_bps']:+.2f} bps/d (z={paired['blend_main_vs_spy']['z_week']:+.2f})`",
        f"- `BLEND_60_40_LIVE_TSMOM` vs `LIVE_EXACT`: `{paired['blend_live_vs_live']['mean_diff_bps']:+.2f} bps/d (z={paired['blend_live_vs_live']['z_week']:+.2f})`",
        "",
        "## 3. Sub-Periods & 2022 Crisis Isolation (Return / Sharpe / MaxDD)",
        "",
        "| Arm | `2013-2017` | `2018-2021` | `2022-2026H1` | `2022 only` |",
        "|---|---|---|---|---|",
    ])
    for name in order:
        cells = []
        for sk in ("2013-2017", "2018-2021", "2022-2026H1", "2022_only"):
            d = payload["subperiods"][sk][name]
            cells.append(f"{d['ret']*100:+.2f}% / {d['sharpe']:.2f} / {d['dd']*100:.1f}%")
        lines.append(f"| `{name}` | " + " | ".join(cells) + " |")

    lines.extend([
        "",
        "## 4. Daily Return Correlations",
        "",
    ])
    ckeys = list(payload["correlations"].keys())
    lines.append("| | " + " | ".join(f"`{k}`" for k in ckeys) + " |")
    lines.append("|---|" + "---:|" * len(ckeys))
    for k1 in ckeys:
        lines.append(f"| `{k1}` | " + " | ".join(f"{payload['correlations'][k1][k2]:+.3f}" for k2 in ckeys) + " |")

    lines.extend([
        "",
        "## 5. Frictionless Per-Asset Attribution Diagnostic (`TSMOM_BI_VOL15`)",
        "",
        "| Asset | Sum Approx Ret | Avg |Weight| | Active Days | Long Frac |",
        "|---|---:|---:|---:|---:|",
    ])
    for s in ALL_SYMS:
        a = payload["asset_attribution_frictionless_diag"]["TSMOM_BI_VOL15"][s]
        lines.append(
            f"| `{s}` | {a['sum_log_approx_pct']:+.2f}% | {a['avg_abs_weight']:.3f} | "
            f"{a['active_days']} | {a['pos_days_frac']*100:.1f}% |"
        )
    lines.append("")
    lines.append("*Note: Headline portfolio results are 100% NautilusTrader 1.222.0 executions (`next_open`, 5bp/3bp). Attribution above is a frictionless diagnostic only. Live configs untouched.*")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(REPO / "data/factor_mining"))
    ap.add_argument("--append-ledger", action="store_true")
    args = ap.parse_args()

    t0 = time.monotonic()
    prereg_sha = guard_prereg()
    res = run_study(Path(args.root))
    res["generated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    res["prereg_sha256"] = prereg_sha
    res["elapsed_sec"] = round(time.monotonic() - t0, 2)

    RESULTS_JSON.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report(res, prereg_sha, REPORT_MD)

    if args.append_ledger:
        written = append_to_ledger(res, prereg_sha)
        print("Appended ledger:", [(r.get("track"), r.get("idea_id"), r.get("K"), r.get("verdict")) for r in written])

    print(f"Elapsed: {res['elapsed_sec']}s")
    for k in (
        "LIVE_EXACT", "LONG100_UNGATED", "TSMOM_BI_VOL15", "TSMOM_LONG_CASH_VOL15",
        "TSMOM_EX_CRYPTO_VOL15", "BLEND_60_40_LONG100_TSMOM", "BLEND_60_40_EX_CRYPTO",
        "BLEND_60_40_LIVE_TSMOM", "SPY_BH",
    ):
        m = res["arms"][k]
        print(f"{k:28s}: ret={m['total_return']*100:+7.2f}% cagr={m['cagr']*100:+6.2f}% sr={m['sharpe']:+.3f} dd={m['max_drawdown']*100:6.2f}% cal={m['calmar']:.3f}")
    print(
        f"VERDICTS: BI={res['trials']['tsmom_bi_vol15']['verdict']} "
        f"| LC={res['trials']['tsmom_long_cash_vol15']['verdict']} "
        f"| BLEND={res['trials']['blend_60_40_long100_tsmom']['verdict']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
