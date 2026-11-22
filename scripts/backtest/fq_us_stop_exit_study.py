"""Frozen fq_us S1 (K=14 No-Stop, K=15 Wide-Stop 30%) & Exit Switch Study.

Strictly bound to frozen pre-registration:
  docs/research/2026-11-21-fq-us-stop-exit-s1-prereg.md
  PREREG_SHA256 = e7ee60f558ca69a5cac1f03b8d1b45bfa06b21b41b7e1b0f885362c9513ad83e

All portfolio backtests execute strictly through ``scripts/backtest/nt_engine.py``
(NautilusTrader 1.222.0 + QuantStats 0.0.86) with ``execution="next_open"``,
``CarryConfig(market="us")``, and native ``PortfolioRiskOverlay`` (``STOP_MARKET``,
``vol_adaptive_stop``, ``rolling_exit``).
"""
from __future__ import annotations

import argparse
from bisect import bisect_left
from concurrent.futures import ProcessPoolExecutor, as_completed
import datetime as dt
import gc
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import (
    evolution_ledger,
    fq_us_momentum_study as s1,
    fq_us_resmom_decrowd_study as resmom,
    fq_us_volscale_study as vs,
    incremental_filter,
    nt_engine,
)
from scripts.factor_mining.quant_targets import _capped_invvol


REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-11-21-fq-us-stop-exit-s1-prereg.md"
PREREG_SHA256 = "e7ee60f558ca69a5cac1f03b8d1b45bfa06b21b41b7e1b0f885362c9513ad83e"
LEDGER = REPO / "data/evolution/ledger.jsonl"

K_NOSTOP = 14
K_WIDESTOP30 = 15
US_HORIZON = 28  # Matches live data/factor_mining/us/quant_targets.json (28 cal days ~= 20 trading days)

SEED_D3 = 20261121
SEED_D2 = 20261122
PLACEBO_N_D3 = 40
PLACEBO_N_D2 = 100

INITIAL_CAPITAL = 100_000.0
COMMISSION = 0.0010  # 10 bp one-way (midpoint of 13 bp long / 7 bp short)
SLIPPAGE = 0.0
US_CARRY = nt_engine.CarryConfig(
    market="us",
    us_short_borrow_annual=0.005,
    us_margin_finance_annual=0.05,
)


def verify_prereg() -> bytes:
    raw = PREREG.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: {digest} != {PREREG_SHA256}")
    return raw


def precompute_causal_vol_atr(
    frames: dict[str, pd.DataFrame],
    universe: list[str],
    s_start: pd.Timestamp,
    s_end: pd.Timestamp,
) -> tuple[dict[dt.date, dict[str, float]], dict[dt.date, dict[str, float]]]:
    """Strictly causal daily vol30 (ddof=1) and ATR14 maps over [s_start, s_end]."""
    vol30_by_day: dict[dt.date, dict[str, float]] = {}
    atr14_by_day: dict[dt.date, dict[str, float]] = {}
    for sym in universe:
        f = frames.get(sym)
        if f is None or f.empty:
            continue
        close = f["close"].astype(float)
        high = f["high"].astype(float)
        low = f["low"].astype(float)
        prev_c = close.shift(1)
        rets = close.pct_change(fill_method=None)
        v30 = rets.rolling(30, min_periods=30).std(ddof=1)
        tr = pd.concat(
            [(high - low).abs(), (high - prev_c).abs(), (low - prev_c).abs()],
            axis=1,
        ).max(axis=1)
        atr = tr.rolling(14, min_periods=14).mean()
        v30_sub = v30.loc[s_start:s_end].dropna()
        atr_sub = atr.loc[s_start:s_end].dropna()
        for ts, val in v30_sub.items():
            fv = float(val)
            if math.isfinite(fv) and fv > 0:
                vol30_by_day.setdefault(pd.Timestamp(ts).date(), {})[sym] = fv
        for ts, val in atr_sub.items():
            fv = float(val)
            if math.isfinite(fv) and fv > 0:
                atr14_by_day.setdefault(pd.Timestamp(ts).date(), {})[sym] = fv
    return vol30_by_day, atr14_by_day


def precompute_daily_rolling_maps(
    frames: dict[str, pd.DataFrame],
    universe: list[str],
    calendar: pd.DatetimeIndex,
    s_start: pd.Timestamp,
    s_end: pd.Timestamp,
) -> tuple[dict[dt.date, dict[str, float]], dict[dt.date, dict[str, float]]]:
    """Strictly causal daily rank percentiles & mom_ls_invvol_v1 targets for rolling_exit parity."""
    features = s1.build_features(frames, universe, calendar)
    daily_pct: dict[dt.date, dict[str, float]] = {}
    daily_targets: dict[dt.date, dict[str, float]] = {}
    eval_days = calendar[(calendar >= s_start) & (calendar <= s_end)]
    for d in eval_days:
        elig_row = features["eligible"].loc[d]
        elig_syms = sorted(elig_row.index[elig_row])
        if len(elig_syms) < s1.PARAMS["min_eligible"]:
            continue
        sig = features["signal"].loc[d, elig_syms].dropna()
        if len(sig) < s1.PARAMS["min_eligible"]:
            continue
        ranks = sig.rank(pct=True)
        day = pd.Timestamp(d).date()
        daily_pct[day] = {str(s): round(float(p), 6) for s, p in ranks.items()}
        ordered = sig.sort_values(kind="stable")
        n = max(1, math.floor(0.2 * len(ordered)))
        longs = list(ordered.index[-n:])
        shorts = list(ordered.index[:n])
        vol = features["volatility"].loc[d, sorted(set(longs + shorts))]
        lw = _capped_invvol(vol.loc[longs], 0.5, 0.10)
        sw = -_capped_invvol(vol.loc[shorts], 0.5, 0.10)
        daily_targets[day] = {
            str(s): round(float(w), 6)
            for s, w in pd.concat([lw, sw]).items()
            if round(float(w), 6) != 0
        }
    return daily_pct, daily_targets


def _make_us_next_open_session(
    frames: dict[str, pd.DataFrame],
    universe: list[str],
    *,
    sessions_start: pd.Timestamp,
    sessions_end: pd.Timestamp,
) -> nt_engine.PortfolioEngineSession:
    s_iso = (sessions_start - dt.timedelta(days=5)).strftime("%Y-%m-%d")
    e_iso = sessions_end.strftime("%Y-%m-%d")
    trimmed = {
        s: frames[s].loc[s_iso:e_iso]
        for s in universe
        if s in frames and not frames[s].loc[s_iso:e_iso].empty
    }
    if not trimmed:
        raise ValueError("Empty US frames for session")
    return nt_engine.PortfolioEngineSession(
        trimmed,
        market="us",
        initial_capital=INITIAL_CAPITAL,
        execution="next_open",
        commission=COMMISSION,
        slippage=SLIPPAGE,
        carry=US_CARRY,
        periods_per_year=252,
    )


def _run_us_nt(
    session: nt_engine.PortfolioEngineSession,
    targets: pd.DataFrame,
    *,
    sessions_start: pd.Timestamp,
    sessions_end: pd.Timestamp,
    risk_overlay: nt_engine.PortfolioRiskOverlay | None = None,
    compute_full_metrics: bool = True,
) -> dict[str, Any]:
    bt = session.run(targets, risk_overlay=risk_overlay, compute_full_metrics=compute_full_metrics)
    s_utc = pd.Timestamp(sessions_start, tz="UTC")
    e_utc = pd.Timestamp(sessions_end, tz="UTC")
    eq = bt["equity"].loc[s_utc:e_utc]
    bt["equity"] = eq
    if compute_full_metrics:
        bt["metrics"] = nt_engine.compute_metrics(eq, periods_per_year=252, initial_capital=INITIAL_CAPITAL)
    return bt


def period_returns_from_equity(eq: pd.Series, rebal_dates: list[pd.Timestamp]) -> np.ndarray:
    """Net returns over each complete 20-trading-day period (d_p, d_{p+1}]."""
    vals = []
    for i in range(len(rebal_dates) - 1):
        t0 = pd.Timestamp(rebal_dates[i], tz="UTC")
        t1 = pd.Timestamp(rebal_dates[i + 1], tz="UTC")
        if t0 in eq.index and t1 in eq.index and float(eq.loc[t0]) > 0:
            vals.append(float(eq.loc[t1]) / float(eq.loc[t0]) - 1.0)
    return np.asarray(vals, dtype=float)


def paired_period_stats(arm_p: np.ndarray, base_p: np.ndarray) -> dict[str, Any]:
    deltas = arm_p - base_p
    n = len(deltas)
    mean = float(deltas.mean()) if n else 0.0
    sd = float(deltas.std(ddof=1)) if n >= 2 else 0.0
    se = sd / math.sqrt(n) if n >= 2 else 0.0
    z = (mean / se) if se > 0 else 0.0
    half = n // 2
    h1 = float(deltas[:half].mean()) if half > 0 else 0.0
    h2 = float(deltas[half:].mean()) if n - half > 0 else 0.0
    return {
        "n_periods": int(n),
        "mean_delta_bps": round(mean * 1e4, 2),
        "half1_delta_bps": round(h1 * 1e4, 2),
        "half2_delta_bps": round(h2 * 1e4, 2),
        "mean_delta_raw": mean,
        "half1_delta_raw": h1,
        "half2_delta_raw": h2,
        "se_bps": round(se * 1e4, 2),
        "z_stat": round(z, 3),
    }


def analyze_stops(
    fills: list[dict[str, Any]],
    frames: dict[str, pd.DataFrame],
    rebal_dates: list[pd.Timestamp],
    cal_dates: list[dt.date],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Extract per-period stop events and post-stop-to-rebalance rebound anatomy."""
    r_dates = [pd.Timestamp(d).date() for d in rebal_dates]
    cal_pos = {d: i for i, d in enumerate(cal_dates)}
    events: list[dict[str, Any]] = []
    long_post: list[float] = []
    short_post: list[float] = []
    day1_stops = 0
    periods_hit: set[int] = set()

    for f in fills:
        if f.get("reason") != "stop_loss":
            continue
        sym = str(f["symbol"])
        leg = "long" if f["side"] == "SELL" else "short"
        exit_day = pd.Timestamp(f["ts"]).date()
        # Find period p such that r_dates[p] < exit_day <= r_dates[p+1]
        idx = bisect_left(r_dates, exit_day) - 1
        if idx < 0 or idx >= len(r_dates) - 1:
            continue
        p_start = r_dates[idx]
        p_end = r_dates[idx + 1]
        periods_hit.add(idx)

        exit_cal_i = cal_pos.get(exit_day)
        start_cal_i = cal_pos.get(p_start)
        if exit_cal_i is None or start_cal_i is None:
            continue
        if exit_cal_i - 1 <= start_cal_i:
            day1_stops += 1
            # Map rare Day-1 stop to earliest intermediate trigger bar (d_p + 1 -> executes d_p + 2 open)
            trigger_day = cal_dates[min(start_cal_i + 1, len(cal_dates) - 1)]
        else:
            trigger_day = cal_dates[exit_cal_i - 1]

        stop_px = float(f["price"])
        post_ret = None
        df_s = frames.get(sym)
        if df_s is not None and stop_px > 0:
            sub = df_s.loc[: pd.Timestamp(p_end), "close"].dropna()
            if not sub.empty:
                end_px = float(sub.iloc[-1])
                raw = end_px / stop_px - 1.0
                post_ret = raw if leg == "long" else -raw
                if math.isfinite(post_ret):
                    if leg == "long":
                        long_post.append(post_ret)
                    else:
                        short_post.append(post_ret)

        events.append(
            {
                "period": idx,
                "leg": leg,
                "symbol": sym,
                "exit_day": exit_day,
                "trigger_day": trigger_day,
                "stop_px": stop_px,
                "post_ret": post_ret,
            }
        )

    all_post = long_post + short_post

    def _agg(vals: list[float]) -> dict[str, Any]:
        if not vals:
            return {"count": 0, "mean_post_ret_pct": None, "median_post_ret_pct": None, "rebound_rate": None}
        arr = np.asarray(vals, dtype=float)
        return {
            "count": int(len(arr)),
            "mean_post_ret_pct": round(float(arr.mean()) * 100.0, 2),
            "median_post_ret_pct": round(float(np.median(arr)) * 100.0, 2),
            "rebound_rate": round(float((arr > 0).mean()), 4),
        }

    summary = {
        "total_stops": len(events),
        "long_stops": sum(1 for e in events if e["leg"] == "long"),
        "short_stops": sum(1 for e in events if e["leg"] == "short"),
        "periods_with_stop": len(periods_hit),
        "n_periods": max(0, len(r_dates) - 1),
        "stops_per_period": round(len(events) / max(1, len(r_dates) - 1), 3),
        "day1_stops": day1_stops,
        "post_stop_all": _agg(all_post),
        "post_stop_long": _agg(long_post),
        "post_stop_short": _agg(short_post),
    }
    return summary, events


def _summarize_bt(bt: dict[str, Any], stop_anatomy: dict[str, Any] | None = None) -> dict[str, Any]:
    m = bt["metrics"]
    out: dict[str, Any] = {
        "total_return": round(float(m["total_return"]), 4),
        "cagr": round(float(m["cagr"]), 4),
        "sharpe": round(float(m["sharpe"]), 3),
        "sortino": round(float(m["sortino"]), 3),
        "calmar": round(float(m["calmar"]), 3),
        "max_drawdown": round(float(m["max_drawdown"]), 4),
        "volatility": round(float(m["volatility"]), 4),
        "win_rate": round(float(m["win_rate"]), 4),
        "commission": round(float(bt["commission"]), 2),
        "borrow": round(float(bt["carry"].get("borrow_paid", 0.0)), 2),
        "financing": round(float(bt["carry"].get("financing_paid", 0.0)), 2),
        "fills": int(bt["fill_count"]),
        "risk_stats": dict(bt["risk_stats"]),
    }
    if stop_anatomy is not None:
        out["stop_anatomy"] = stop_anatomy
    return out


_ARM_CTX: dict[str, Any] = {}


def _init_arm_worker(ctx: dict[str, Any]) -> None:
    global _ARM_CTX
    _ARM_CTX = dict(ctx)
    _ARM_CTX["session"] = _make_us_next_open_session(
        ctx["frames"],
        ctx["universe"],
        sessions_start=ctx["s_start"],
        sessions_end=ctx["s_end"],
    )


def _run_single_arm(arm_name: str) -> tuple[str, dict[str, Any], np.ndarray, list[dict[str, Any]]]:
    ctx = _ARM_CTX
    tgt_df = ctx["tgt_vs"] if arm_name.startswith("VS_") else ctx["tgt_base"]
    ov_cfg = ctx["overlay_configs"][arm_name]
    overlay = None
    if ov_cfg is not None:
        overlay = nt_engine.PortfolioRiskOverlay(
            long_stop_pct=ov_cfg["long_stop_pct"],
            short_stop_pct=ov_cfg["short_stop_pct"],
            vol_adaptive_stop=ov_cfg.get("vol_adaptive_stop", False),
            horizon=US_HORIZON,
            rolling_exit=ov_cfg.get("rolling_exit", False),
            daily_pct=ctx["daily_pct"] if ov_cfg.get("rolling_exit") else {},
            daily_targets=ctx["daily_targets"] if ov_cfg.get("rolling_exit") else {},
            vol30=ctx["vol30_map"] if ov_cfg.get("vol_adaptive_stop") else {},
            atr14=ctx["atr14_map"] if ov_cfg.get("vol_adaptive_stop") else {},
        )
    bt = _run_us_nt(
        ctx["session"],
        tgt_df,
        sessions_start=ctx["s_start"],
        sessions_end=ctx["s_end"],
        risk_overlay=overlay,
    )
    p_rets = period_returns_from_equity(bt["equity"], ctx["rebal_dates"])
    stop_anat, evs = analyze_stops(bt["fills"], ctx["frames"], ctx["rebal_dates"], ctx["cal_dates"])
    return arm_name, _summarize_bt(bt, stop_anat), p_rets, evs


def _eval_dataset(name: str, *, workers: int = 1) -> dict[str, Any]:
    ds = vs.load_dataset(name)
    frames, calendar = ds["frames"], ds["calendar"]
    universe = [s for s in ds["requested"] if s in frames]

    tgt_base, metas_base, crowd_base = resmom.build_arm_targets(
        frames, universe, calendar, signal_mode="raw", weight_mode="invvol", volscale=False
    )
    tgt_vs, _, _ = resmom.build_arm_targets(
        frames, universe, calendar, signal_mode="raw", weight_mode="invvol", volscale=True
    )

    s_start = pd.Timestamp(crowd_base["sessions_start"])
    s_end = pd.Timestamp(crowd_base["sessions_end"])
    rebal_dates = [pd.Timestamp(m["date"]) for m in metas_base]
    cal_dates = [pd.Timestamp(d).date() for d in calendar]

    vol30_map, atr14_map = precompute_causal_vol_atr(frames, universe, s_start, s_end)
    daily_pct, daily_targets = precompute_daily_rolling_maps(frames, universe, calendar, s_start, s_end)

    arm_order = [
        ("B_S20", "base"),
        ("S15", "base"),
        ("S25", "base"),
        ("H2_S30", "base"),
        ("H1_S0", "base"),
        ("S_short30_only", "base"),
        ("B_S20_vol_adapt", "base"),
        ("B_S20_rolling", "base"),
        ("H1_S0_rolling", "base"),
        ("VS_S20", "vs"),
        ("VS_S30", "vs"),
        ("VS_S0", "vs"),
        ("VS_short30_only", "vs"),
    ]
    overlay_configs: dict[str, dict[str, Any] | None] = {
        "B_S20": {"long_stop_pct": 0.20, "short_stop_pct": 0.20},
        "S15": {"long_stop_pct": 0.15, "short_stop_pct": 0.15},
        "S25": {"long_stop_pct": 0.25, "short_stop_pct": 0.25},
        "H2_S30": {"long_stop_pct": 0.30, "short_stop_pct": 0.30},
        "H1_S0": None,
        "S_short30_only": {"long_stop_pct": 0.0, "short_stop_pct": 0.30},
        "B_S20_vol_adapt": {"long_stop_pct": 0.20, "short_stop_pct": 0.20, "vol_adaptive_stop": True},
        "B_S20_rolling": {"long_stop_pct": 0.20, "short_stop_pct": 0.20, "rolling_exit": True},
        "H1_S0_rolling": {"long_stop_pct": 0.0, "short_stop_pct": 0.0, "rolling_exit": True},
        "VS_S20": {"long_stop_pct": 0.20, "short_stop_pct": 0.20},
        "VS_S30": {"long_stop_pct": 0.30, "short_stop_pct": 0.30},
        "VS_S0": None,
        "VS_short30_only": {"long_stop_pct": 0.0, "short_stop_pct": 0.30},
    }

    s_iso = (s_start - dt.timedelta(days=5)).strftime("%Y-%m-%d")
    e_iso = s_end.strftime("%Y-%m-%d")
    trimmed_frames = {
        s: frames[s].loc[s_iso:e_iso]
        for s in universe
        if s in frames and not frames[s].loc[s_iso:e_iso].empty
    }
    arm_ctx = {
        "frames": trimmed_frames,
        "universe": universe,
        "tgt_base": tgt_base,
        "tgt_vs": tgt_vs,
        "s_start": s_start,
        "s_end": s_end,
        "rebal_dates": rebal_dates,
        "cal_dates": cal_dates,
        "vol30_map": vol30_map,
        "atr14_map": atr14_map,
        "daily_pct": daily_pct,
        "daily_targets": daily_targets,
        "overlay_configs": overlay_configs,
    }

    print(
        f"[fq_us] Evaluating dataset {name} ({len(universe)} syms, {len(rebal_dates)-1} periods, "
        f"{s_start.date()}..{s_end.date()}, workers={workers})...",
        flush=True,
    )
    raw_out: dict[str, tuple[dict[str, Any], np.ndarray, list[dict[str, Any]]]] = {}
    if workers <= 1:
        _init_arm_worker(arm_ctx)
        try:
            for arm_name, _ in arm_order:
                k_arm, summ, p_rets, evs = _run_single_arm(arm_name)
                raw_out[k_arm] = (summ, p_rets, evs)
                st = summ["stop_anatomy"]
                print(
                    f"  [{name}] {k_arm:16s}: Ret={summ['total_return']*100:+6.1f}% Sh={summ['sharpe']:+.3f} "
                    f"MDD={summ['max_drawdown']*100:6.1f}% Stops={st['total_stops']:4d} (L={st['long_stops']},S={st['short_stops']})",
                    flush=True,
                )
        finally:
            if "session" in _ARM_CTX:
                _ARM_CTX["session"].close()
    else:
        with ProcessPoolExecutor(max_workers=workers, initializer=_init_arm_worker, initargs=(arm_ctx,)) as pool:
            futs = {pool.submit(_run_single_arm, arm_name): arm_name for arm_name, _ in arm_order}
            for f in as_completed(futs):
                k_arm, summ, p_rets, evs = f.result()
                raw_out[k_arm] = (summ, p_rets, evs)
                st = summ["stop_anatomy"]
                print(
                    f"  [{name}] {k_arm:16s}: Ret={summ['total_return']*100:+6.1f}% Sh={summ['sharpe']:+.3f} "
                    f"MDD={summ['max_drawdown']*100:6.1f}% Stops={st['total_stops']:4d} (L={st['long_stops']},S={st['short_stops']})",
                    flush=True,
                )

    base_p = raw_out["B_S20"][1]
    vs_base_p = raw_out["VS_S20"][1]
    h1_p = raw_out["H1_S0"][1]
    events_s20 = raw_out["B_S20"][2]
    events_s30 = raw_out["H2_S30"][2]

    results: dict[str, Any] = {}
    for arm_name, group in arm_order:
        summ, p_rets, _ = raw_out[arm_name]
        entry: dict[str, Any] = {"summary": summ}
        if group == "base" and arm_name != "B_S20":
            entry["paired_vs_B_S20"] = paired_period_stats(p_rets, base_p)
        elif group == "vs" and arm_name != "VS_S20":
            entry["paired_vs_VS_S20"] = paired_period_stats(p_rets, vs_base_p)
        results[arm_name] = entry

    period_holdings = [
        {"long": list(m["longs"]), "short": list(m["shorts"])}
        for m in metas_base[:-1]
    ]
    return {
        "name": name,
        "n_symbols": len(universe),
        "n_periods": len(rebal_dates) - 1,
        "sessions_start": str(s_start.date()),
        "sessions_end": str(s_end.date()),
        "results": results,
        "placebo_meta": {
            "h1_p": [float(x) for x in h1_p],
            "events_s20": [(int(e["period"]), str(e["leg"]), str(e["trigger_day"])) for e in events_s20],
            "events_s30": [(int(e["period"]), str(e["leg"]), str(e["trigger_day"])) for e in events_s30],
        },
        "placebo_ctx": {
            "frames": trimmed_frames,
            "universe": universe,
            "tgt_base": tgt_base,
            "s_start": s_start,
            "s_end": s_end,
            "rebal_dates": rebal_dates,
            "h1_p": h1_p,
            "period_holdings": period_holdings,
            "events_s20": [(e["period"], e["leg"], e["trigger_day"]) for e in events_s20],
            "events_s30": [(e["period"], e["leg"], e["trigger_day"]) for e in events_s30],
        },
    }


def _rebuild_placebo_ctx(name: str, placebo_meta: dict[str, Any]) -> dict[str, Any]:
    """Rebuild lean worker context from frozen dataset + cached main-arm stop schedule."""
    ds = vs.load_dataset(name)
    frames, calendar = ds["frames"], ds["calendar"]
    universe = [s for s in ds["requested"] if s in frames]
    tgt_base, metas_base, crowd_base = resmom.build_arm_targets(
        frames, universe, calendar, signal_mode="raw", weight_mode="invvol", volscale=False
    )
    s_start = pd.Timestamp(crowd_base["sessions_start"])
    s_end = pd.Timestamp(crowd_base["sessions_end"])
    rebal_dates = [pd.Timestamp(m["date"]) for m in metas_base]
    s_iso = (s_start - dt.timedelta(days=5)).strftime("%Y-%m-%d")
    e_iso = s_end.strftime("%Y-%m-%d")
    trimmed_frames = {
        s: frames[s].loc[s_iso:e_iso]
        for s in universe
        if s in frames and not frames[s].loc[s_iso:e_iso].empty
    }
    period_holdings = [
        {"long": list(m["longs"]), "short": list(m["shorts"])}
        for m in metas_base[:-1]
    ]
    return {
        "frames": trimmed_frames,
        "universe": universe,
        "tgt_base": tgt_base,
        "s_start": s_start,
        "s_end": s_end,
        "rebal_dates": rebal_dates,
        "h1_p": np.asarray(placebo_meta["h1_p"], dtype=float),
        "period_holdings": period_holdings,
        "events_s20": [(int(p), str(l), dt.date.fromisoformat(d)) for p, l, d in placebo_meta["events_s20"]],
        "events_s30": [(int(p), str(l), dt.date.fromisoformat(d)) for p, l, d in placebo_meta["events_s30"]],
    }


# --- Parallel Matched-Exit-Rate Random Stop Placebo Workers ---
_PLAC_CTX: dict[str, Any] = {}


def _init_placebo_worker(ctx: dict[str, Any]) -> None:
    global _PLAC_CTX
    _PLAC_CTX = dict(ctx)
    _PLAC_CTX["session"] = _make_us_next_open_session(
        ctx["frames"],
        ctx["universe"],
        sessions_start=ctx["s_start"],
        sessions_end=ctx["s_end"],
    )
    # Group real stop trigger_days by (period, leg)
    g20: dict[tuple[int, str], list[dt.date]] = {}
    for p, leg, tday in ctx["events_s20"]:
        g20.setdefault((p, leg), []).append(tday)
    g30: dict[tuple[int, str], list[dt.date]] = {}
    for p, leg, tday in ctx["events_s30"]:
        g30.setdefault((p, leg), []).append(tday)
    _PLAC_CTX["g20"] = g20
    _PLAC_CTX["g30"] = g30
    _PLAC_CTX["pct_neutral"] = {sym: 0.50 for sym in ctx["universe"]}


def _build_random_exit_overlay(
    excl_by_day: dict[dt.date, set[str]],
    pct_neutral: dict[str, float],
) -> nt_engine.PortfolioRiskOverlay | None:
    if not excl_by_day:
        return None
    daily_pct = {day: pct_neutral for day in excl_by_day}
    daily_targets = {day: {"__DUMMY__": 0.0} for day in excl_by_day}
    return nt_engine.PortfolioRiskOverlay(
        long_stop_pct=0.0,
        short_stop_pct=0.0,
        rolling_exit=True,
        horizon=US_HORIZON,
        daily_pct=daily_pct,
        daily_targets=daily_targets,
        daily_excluded=excl_by_day,
    )


def _run_placebo_draw(args: tuple[int, int]) -> tuple[int, float, float]:
    draw_idx, base_seed = args
    ctx = _PLAC_CTX
    rng = np.random.default_rng(base_seed + draw_idx)
    holdings = ctx["period_holdings"]
    g20 = ctx["g20"]
    g30 = ctx["g30"]

    excl_20: dict[dt.date, set[str]] = {}
    excl_30: dict[dt.date, set[str]] = {}

    for p_idx, h in enumerate(holdings):
        for leg in ("long", "short"):
            held = h[leg]
            if not held:
                continue
            ev20 = g20.get((p_idx, leg), [])
            ev30 = g30.get((p_idx, leg), [])
            m = min(len(ev20), len(held))
            k = min(len(ev30), len(held))

            chosen20: list[str] = []
            if m > 0:
                idx20 = rng.choice(len(held), size=m, replace=False)
                chosen20 = [held[int(i)] for i in idx20]
                for sym, tday in zip(chosen20, ev20[:m]):
                    excl_20.setdefault(tday, set()).add(sym)

            if k > 0:
                if k <= m:
                    sub_i = rng.choice(m, size=k, replace=False)
                    chosen30 = [chosen20[int(i)] for i in sub_i]
                else:
                    rem = [s for s in held if s not in set(chosen20)]
                    extra_n = min(k - m, len(rem))
                    extra = [rem[int(i)] for i in rng.choice(len(rem), size=extra_n, replace=False)] if extra_n > 0 else []
                    chosen30 = chosen20 + extra
                for sym, tday in zip(chosen30, ev30[: len(chosen30)]):
                    excl_30.setdefault(tday, set()).add(sym)

    ov20 = _build_random_exit_overlay(excl_20, ctx["pct_neutral"])
    bt20 = _run_us_nt(
        ctx["session"],
        ctx["tgt_base"],
        sessions_start=ctx["s_start"],
        sessions_end=ctx["s_end"],
        risk_overlay=ov20,
        compute_full_metrics=False,
    )
    r20 = period_returns_from_equity(bt20["equity"], ctx["rebal_dates"])

    if not excl_30:
        r30 = ctx["h1_p"]
    else:
        ov30 = _build_random_exit_overlay(excl_30, ctx["pct_neutral"])
        bt30 = _run_us_nt(
            ctx["session"],
            ctx["tgt_base"],
            sessions_start=ctx["s_start"],
            sessions_end=ctx["s_end"],
            risk_overlay=ov30,
            compute_full_metrics=False,
        )
        r30 = period_returns_from_equity(bt30["equity"], ctx["rebal_dates"])

    delta_h1 = float((ctx["h1_p"] - r20).mean())
    delta_h2 = float((r30 - r20).mean())
    return draw_idx, delta_h1, delta_h2


def _run_dataset_placebos(
    ds_name: str,
    pctx: dict[str, Any],
    *,
    placebo_n: int,
    seed: int,
    workers: int,
    ckpt_path: Path | None,
    draw_start: int = 0,
    draw_end: int | None = None,
) -> dict[str, list[float]]:
    ckpt: dict[str, dict[str, list[float]]] = {}
    if ckpt_path is not None and ckpt_path.exists():
        ckpt = json.loads(ckpt_path.read_text(encoding="utf-8"))
    ds_ckpt = ckpt.setdefault(ds_name, {})

    def _save() -> None:
        if ckpt_path is not None:
            ckpt_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = ckpt_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(ckpt, sort_keys=True), encoding="utf-8")
            tmp.replace(ckpt_path)

    lo = max(0, int(draw_start))
    hi = min(placebo_n, int(draw_end) if draw_end is not None else placebo_n)
    todo = [i for i in range(lo, hi) if str(i) not in ds_ckpt]
    if todo:
        print(
            f"[fq_us] Running {len(todo)} draws [{lo}..{hi}) of {placebo_n} matched-exit random stop placebos on {ds_name} (workers={workers})...",
            flush=True,
        )
        if workers <= 1:
            _init_placebo_worker(pctx)
            try:
                for i in todo:
                    _, d1, d2 = _run_placebo_draw((i, seed))
                    ds_ckpt[str(i)] = [d1, d2]
                    if len(ds_ckpt) % 3 == 0 or len(ds_ckpt) == placebo_n:
                        _save()
                        print(f"  [{ds_name}] placebo {len(ds_ckpt)}/{placebo_n}", flush=True)
            finally:
                if "session" in _PLAC_CTX:
                    _PLAC_CTX["session"].close()
        else:
            with ProcessPoolExecutor(max_workers=workers, initializer=_init_placebo_worker, initargs=(pctx,)) as pool:
                futs = {pool.submit(_run_placebo_draw, (i, seed)): i for i in todo}
                done = 0
                for f in as_completed(futs):
                    idx, d1, d2 = f.result()
                    ds_ckpt[str(idx)] = [d1, d2]
                    done += 1
                    if done % 3 == 0 or done == len(todo):
                        _save()
                        print(f"  [{ds_name}] placebo {len(ds_ckpt)}/{placebo_n} (+{done}/{len(todo)})", flush=True)
        _save()

    h1_draws = [float(ds_ckpt[str(i)][0]) for i in range(placebo_n) if str(i) in ds_ckpt]
    h2_draws = [float(ds_ckpt[str(i)][1]) for i in range(placebo_n) if str(i) in ds_ckpt]
    return {"h1": h1_draws, "h2": h2_draws}


def _grade_candidate(
    *,
    k_num: int,
    d3_paired: dict[str, Any],
    d3_draws: list[float],
    min_placebo_n: int,
    d2_paired: dict[str, Any],
    d2_mdd_cand: float,
    d2_mdd_base: float,
    d2_draws: list[float],
) -> dict[str, Any]:
    z_k = float(incremental_filter.z_threshold(k_num))
    z_stat = float(d3_paired["z_stat"])
    h1_d = float(d3_paired["half1_delta_raw"])
    h2_d = float(d3_paired["half2_delta_raw"])
    obs_d3 = float(d3_paired["mean_delta_raw"])
    pct_d3 = float(sum(1 for d in d3_draws if d < obs_d3) / len(d3_draws)) if d3_draws else None

    obs_d2 = float(d2_paired["mean_delta_raw"])
    pct_d2 = float(sum(1 for d in d2_draws if d < obs_d2) / len(d2_draws)) if d2_draws else None

    # Secondary deployability gate on D2 (bStock 90)
    d2_delta_bps = float(d2_paired["mean_delta_bps"])
    d2_mdd_diff = float(d2_mdd_cand - d2_mdd_base)
    d2_pass = (d2_delta_bps >= -20.0) and (d2_mdd_cand >= d2_mdd_base - 0.10)

    # Pre-registered strict first-match verdict rule
    if z_stat < 1.0 or h1_d <= 0.0 or h2_d <= 0.0:
        verdict = "fail"
        reason = "d3_primary_z_or_half_fail"
    elif len(d3_draws) < min_placebo_n or pct_d3 is None:
        verdict = "insufficient_placebo"
        reason = "insufficient_placebo"
    elif pct_d3 < 0.90:
        verdict = "fewer_trades"
        reason = "d3_placebo_below_90pct"
    elif not d2_pass:
        verdict = "fail"
        reason = "d2_deployability_veto"
    elif z_stat >= z_k:
        verdict = "strong"
        reason = "d3_strong_and_d2_pass"
    else:
        verdict = "screen_pass"
        reason = "d3_screen_pass_and_d2_pass"

    return {
        "k": k_num,
        "z_k": round(z_k, 4),
        "d3_paired": d3_paired,
        "d3_placebo": {
            "n": len(d3_draws),
            "percentile": round(pct_d3, 4) if pct_d3 is not None else None,
            "mean_delta_bps": round(float(np.mean(d3_draws)) * 1e4, 2) if d3_draws else None,
            "p90_delta_bps": round(float(np.quantile(d3_draws, 0.90)) * 1e4, 2) if d3_draws else None,
        },
        "d2_paired": d2_paired,
        "d2_deployability": {
            "pass": d2_pass,
            "d2_delta_bps": d2_delta_bps,
            "d2_mdd_cand": d2_mdd_cand,
            "d2_mdd_base": d2_mdd_base,
            "d2_mdd_diff_pp": round(d2_mdd_diff * 100.0, 2),
        },
        "d2_placebo": {
            "n": len(d2_draws),
            "percentile": round(pct_d2, 4) if pct_d2 is not None else None,
            "mean_delta_bps": round(float(np.mean(d2_draws)) * 1e4, 2) if d2_draws else None,
            "p90_delta_bps": round(float(np.quantile(d2_draws, 0.90)) * 1e4, 2) if d2_draws else None,
        },
        "verdict": verdict,
        "verdict_reason": reason,
    }


def _load_main_cache(path: Path | None) -> dict[str, Any]:
    if path is None or not path.exists():
        return {"prereg_sha256": PREREG_SHA256, "engine": f"nautilus_trader {nt_engine.nt_version()}"}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("prereg_sha256") != PREREG_SHA256:
        raise RuntimeError("Main cache prereg_sha256 mismatch")
    return data


def _save_main_cache(path: Path | None, data: dict[str, Any]) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def run_study(
    *,
    stage: str = "all",
    placebo_d3: int = PLACEBO_N_D3,
    placebo_d2: int = PLACEBO_N_D2,
    workers_d3: int = 3,
    workers_d2: int = 4,
    main_cache: Path | None = None,
    checkpoint: Path | None = None,
    draw_start: int = 0,
    draw_end: int | None = None,
    write_ledger: bool = False,
) -> dict[str, Any]:
    verify_prereg()
    vs.guard_hashes(("D1", "D2", "D3"), allow_input_drift=False)
    cache = _load_main_cache(main_cache)

    if stage in ("all", "main-d3"):
        d3 = _eval_dataset("D3", workers=workers_d3)
        cache["D3"] = {k: v for k, v in d3.items() if k != "placebo_ctx"}
        _save_main_cache(main_cache, cache)
        if stage == "main-d3":
            return cache

    if stage in ("all", "main-d2"):
        d2 = _eval_dataset("D2", workers=workers_d2)
        cache["D2"] = {k: v for k, v in d2.items() if k != "placebo_ctx"}
        _save_main_cache(main_cache, cache)
        if stage == "main-d2":
            return cache

    if stage in ("all", "main-d1"):
        d1 = _eval_dataset("D1", workers=workers_d3)
        cache["D1"] = {k: v for k, v in d1.items() if k != "placebo_ctx"}
        _save_main_cache(main_cache, cache)
        if stage == "main-d1":
            return cache

    if stage in ("all", "placebo-d2"):
        if "D2" not in cache:
            raise RuntimeError("D2 main results required before placebo-d2")
        pctx2 = _rebuild_placebo_ctx("D2", cache["D2"]["placebo_meta"])
        _run_dataset_placebos(
            "D2",
            pctx2,
            placebo_n=placebo_d2,
            seed=SEED_D2,
            workers=workers_d2,
            ckpt_path=checkpoint,
            draw_start=draw_start,
            draw_end=draw_end,
        )
        del pctx2
        gc.collect()
        if stage == "placebo-d2":
            return {"status": "placebo-d2-done"}

    if stage in ("all", "placebo-d3"):
        if "D3" not in cache:
            raise RuntimeError("D3 main results required before placebo-d3")
        pctx3 = _rebuild_placebo_ctx("D3", cache["D3"]["placebo_meta"])
        _run_dataset_placebos(
            "D3",
            pctx3,
            placebo_n=placebo_d3,
            seed=SEED_D3,
            workers=workers_d3,
            ckpt_path=checkpoint,
            draw_start=draw_start,
            draw_end=draw_end,
        )
        del pctx3
        gc.collect()
        if stage == "placebo-d3":
            return {"status": "placebo-d3-done"}

    # Finalize (stage in ("all", "finalize"))
    for k_ds in ("D3", "D2", "D1"):
        if k_ds not in cache:
            raise RuntimeError(f"Missing {k_ds} in main cache")
    ckpt = json.loads(checkpoint.read_text(encoding="utf-8")) if (checkpoint is not None and checkpoint.exists()) else {}
    d3_c = ckpt.get("D3", {})
    d2_c = ckpt.get("D2", {})
    d3_h1 = [float(d3_c[str(i)][0]) for i in range(placebo_d3) if str(i) in d3_c]
    d3_h2 = [float(d3_c[str(i)][1]) for i in range(placebo_d3) if str(i) in d3_c]
    d2_h1 = [float(d2_c[str(i)][0]) for i in range(placebo_d2) if str(i) in d2_c]
    d2_h2 = [float(d2_c[str(i)][1]) for i in range(placebo_d2) if str(i) in d2_c]

    if write_ledger and (len(d3_h1) < PLACEBO_N_D3 or len(d2_h1) < PLACEBO_N_D2):
        raise ValueError(
            f"Formal ledger write requires {PLACEBO_N_D3} D3 placebos (got {len(d3_h1)}) "
            f"and {PLACEBO_N_D2} D2 placebos (got {len(d2_h1)})"
        )

    d3_res = cache["D3"]
    d2_res = cache["D2"]
    d1_res = cache["D1"]

    grade_h1 = _grade_candidate(
        k_num=K_NOSTOP,
        d3_paired=d3_res["results"]["H1_S0"]["paired_vs_B_S20"],
        d3_draws=d3_h1,
        min_placebo_n=PLACEBO_N_D3,
        d2_paired=d2_res["results"]["H1_S0"]["paired_vs_B_S20"],
        d2_mdd_cand=float(d2_res["results"]["H1_S0"]["summary"]["max_drawdown"]),
        d2_mdd_base=float(d2_res["results"]["B_S20"]["summary"]["max_drawdown"]),
        d2_draws=d2_h1,
    )
    grade_h2 = _grade_candidate(
        k_num=K_WIDESTOP30,
        d3_paired=d3_res["results"]["H2_S30"]["paired_vs_B_S20"],
        d3_draws=d3_h2,
        min_placebo_n=PLACEBO_N_D3,
        d2_paired=d2_res["results"]["H2_S30"]["paired_vs_B_S20"],
        d2_mdd_cand=float(d2_res["results"]["H2_S30"]["summary"]["max_drawdown"]),
        d2_mdd_base=float(d2_res["results"]["B_S20"]["summary"]["max_drawdown"]),
        d2_draws=d2_h2,
    )

    out = {
        "prereg_path": str(PREREG.relative_to(REPO)),
        "prereg_sha256": PREREG_SHA256,
        "engine": f"nautilus_trader {nt_engine.nt_version()}",
        "execution": "next_open",
        "s1_primary": {
            "H1_nostop_K14": grade_h1,
            "H2_widestop30_K15": grade_h2,
        },
        "D3": {k: v for k, v in d3_res.items() if k != "placebo_meta"},
        "D2": {k: v for k, v in d2_res.items() if k != "placebo_meta"},
        "D1": {k: v for k, v in d1_res.items() if k != "placebo_meta"},
    }

    if write_ledger:
        rows = evolution_ledger.read_rows(LEDGER)
        next_k_val = evolution_ledger.next_k(rows, "fq_us")
        if next_k_val != K_NOSTOP:
            raise RuntimeError(f"Expected next_k={K_NOSTOP} for fq_us, found {next_k_val}")

        for idea_id, exp_k, gr, arm_key in [
            ("fq-us-nostop-v1", K_NOSTOP, grade_h1, "H1_S0"),
            ("fq-us-widestop30-v1", K_WIDESTOP30, grade_h2, "H2_S30"),
        ]:
            def _build(k_assigned: int, _prev: list[dict[str, Any]], *, _idea=idea_id, _exp_k=exp_k, _gr=gr, _arm=arm_key) -> dict[str, Any]:
                if k_assigned != _exp_k:
                    raise RuntimeError(f"Ledger K mismatch: got {k_assigned}, expected {_exp_k}")
                return {
                    "baseline_version": "mom_ls_invvol_v1+S20",
                    "change_type": "C",
                    "stage": "S1",
                    "idea_id": _idea,
                    "verdict": _gr["verdict"],
                    "prereg_path": str(PREREG.relative_to(REPO)),
                    "prereg_sha256": PREREG_SHA256,
                    "engine": f"nautilus_trader {nt_engine.nt_version()}",
                    "execution": "next_open",
                    "z_k": _gr["z_k"],
                    "d3_paired": _gr["d3_paired"],
                    "d3_placebo": _gr["d3_placebo"],
                    "d2_deployability": _gr["d2_deployability"],
                    "d2_placebo": _gr["d2_placebo"],
                    "d3_summary": d3_res["results"][_arm]["summary"],
                    "d2_summary": d2_res["results"][_arm]["summary"],
                    "d1_summary": d1_res["results"][_arm]["summary"],
                    "verdict_reason": _gr["verdict_reason"],
                }

            appended = evolution_ledger.append_event(LEDGER, "fq_us", _build)
            print(f"[ledger] Appended fq_us K={appended['K']} {idea_id} verdict={appended['verdict']}", flush=True)

    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Frozen fq_us S1 stop-loss & exit switch study (K=14..15)")
    ap.add_argument(
        "--stage",
        choices=("all", "main-d3", "main-d2", "main-d1", "placebo-d2", "placebo-d3", "finalize"),
        default="all",
    )
    ap.add_argument("--placebo-d3", type=int, default=PLACEBO_N_D3)
    ap.add_argument("--placebo-d2", type=int, default=PLACEBO_N_D2)
    ap.add_argument("--workers-d3", type=int, default=3)
    ap.add_argument("--workers-d2", type=int, default=4)
    ap.add_argument("--main-cache", type=Path, default=None)
    ap.add_argument("--checkpoint", type=Path, default=None)
    ap.add_argument("--draw-start", type=int, default=0)
    ap.add_argument("--draw-end", type=int, default=None)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--write-ledger", action="store_true")
    args = ap.parse_args()

    res = run_study(
        stage=args.stage,
        placebo_d3=args.placebo_d3,
        placebo_d2=args.placebo_d2,
        workers_d3=args.workers_d3,
        workers_d2=args.workers_d2,
        main_cache=args.main_cache,
        checkpoint=args.checkpoint,
        draw_start=args.draw_start,
        draw_end=args.draw_end,
        write_ledger=args.write_ledger,
    )
    if args.out is not None and args.stage in ("all", "finalize"):
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[fq_us] Wrote full results JSON to {args.out}", flush=True)

    if args.stage in ("all", "finalize"):
        print("\n=== PRIMARY S1 VERDICTS ===")
        for k, v in res["s1_primary"].items():
            print(
                f"  {k}: verdict={v['verdict']} ({v['verdict_reason']}) | "
                f"D3 Δ={v['d3_paired']['mean_delta_bps']:+.2f}bp z={v['d3_paired']['z_stat']:+.3f} (z_K={v['z_k']}) "
                f"H1={v['d3_paired']['half1_delta_bps']:+.2f} H2={v['d3_paired']['half2_delta_bps']:+.2f} "
                f"plac={v['d3_placebo']['percentile']} (n={v['d3_placebo']['n']}) | "
                f"D2 Δ={v['d2_paired']['mean_delta_bps']:+.2f}bp MDDdiff={v['d2_deployability']['d2_mdd_diff_pp']:+.2f}pp "
                f"plac={v['d2_placebo']['percentile']} (n={v['d2_placebo']['n']})"
            )


if __name__ == "__main__":
    main()
