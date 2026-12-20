"""Pre-registered Crypto Multi-Engine Fusion S1 Study (NautilusTrader 1d + 1h).

Bound to:
  docs/research/2026-12-12-crypto-multi-engine-weekend-s1-prereg.md
  PREREG_SHA256 = ca768f782fc34c194bc7c68bb2bd33bdacebc700c81c2e36563fc4ae8a83d537

Hypotheses (fq_crypto K=32, 33, 34, Type E):
  H1: 0.50 * B_cs_ls + 0.50 * CTA_EMA6_60 (bi-directional EMA6/EMA60 on 10 majors)
  H2: 0.50 * B_cs_ls + 0.50 * Weekend38h  (Sat 00..Sun 14 UTC 1h mean-reversion, 5% 1h stop)
  H3: 0.40 * B_cs_ls + 0.35 * CTA_EMA6_60 + 0.25 * Weekend38h

All backtests execute via scripts/backtest/nt_engine.py (NautilusTrader + QuantStats).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import time
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import (
    evolution_ledger,
    fq_crypto_squeeze_cooldown_study as squeeze,
    fq_crypto_yaml_s1_study as yaml_study,
    ls_selection_upgrade_s1_study as ls_up,
    ltw_crypto_study as ltw,
    nt_engine,
)
from scripts.factor_mining import ensemble, panel, qlib_s1_study, quant_targets

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-12-crypto-multi-engine-weekend-s1-prereg.md"
PREREG_SHA256 = "ca768f782fc34c194bc7c68bb2bd33bdacebc700c81c2e36563fc4ae8a83d537"
CACHE_1H = REPO / "data/backtest_cache/crypto_1h_top10.json"
RESULTS_JSON = REPO / "docs/research/2026-12-12-crypto-multi-engine-weekend-results.json"
REPORT_MD = REPO / "docs/research/2026-12-12-crypto-multi-engine-weekend-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

MAJORS = (
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT",
    "DOGEUSDT", "ADAUSDT", "AVAXUSDT", "LINKUSDT", "LTCUSDT",
)
VAL_RANGE = ("2025-05-30", "2026-05-24")
HO_RANGE = ("2026-05-30", "2026-11-17")
INITIAL_CAPITAL = 100_000.0
COMMISSION = 0.0005
SLIPPAGE = 0.0003
PLACEBO_DRAWS = 20
SEED = 20261212


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _load_1h_frames(cache_path: Path = CACHE_1H) -> dict[str, pd.DataFrame]:
    raw = json.loads(cache_path.read_text(encoding="utf-8"))
    frames: dict[str, pd.DataFrame] = {}
    for sym in MAJORS:
        rows = raw.get(sym) or []
        df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume", "vwap"])
        df["dt"] = pd.to_datetime(df["date"], utc=True)
        df = df.set_index("dt")[["open", "high", "low", "close", "volume"]].astype(float)
        frames[sym] = df[~df.index.duplicated(keep="last")].sort_index()
    return frames


def _build_ema_cta_targets(
    close_1d: pd.DataFrame,
    dates: list[pd.Timestamp],
    *,
    rng: np.random.Generator | None = None,
) -> pd.DataFrame:
    """Bi-directional EMA6/EMA60 volatility-scaled CTA targets across 10 majors."""
    cols = [s for s in MAJORS if s in close_1d.columns]
    c = close_1d[cols].astype(float)
    ema6 = c.ewm(span=6, adjust=False).mean()
    ema60 = c.ewm(span=60, adjust=False).mean()
    vol30 = c.pct_change(fill_method=None).rolling(30, min_periods=20).std(ddof=1)
    sig_df = np.sign(ema6 - ema60)

    if rng is not None:
        # Preserve serial persistence via independent circular time shifts across dates
        sig_sub = sig_df.reindex(dates).copy()
        n_d = len(sig_sub)
        for col in cols:
            shift = int(rng.integers(30, max(31, n_d - 30))) if n_d > 65 else int(rng.integers(1, max(2, n_d)))
            sig_sub[col] = np.roll(sig_sub[col].to_numpy(dtype=float), shift)
        sig_df = sig_sub

    rows: dict[pd.Timestamp, dict[str, float]] = {}
    prev_sigs: dict[str, float] | None = None
    for idx, d in enumerate(dates):
        dn = pd.Timestamp(d).tz_localize(None) if pd.Timestamp(d).tzinfo is not None else pd.Timestamp(d)
        if dn not in sig_df.index or dn not in vol30.index:
            continue
        s_row = sig_df.loc[dn]
        v_row = vol30.loc[dn]
        cur_sigs = {
            sym: float(s_row[sym]) if (np.isfinite(s_row[sym]) and np.isfinite(v_row[sym]) and float(v_row[sym]) > 0) else 0.0
            for sym in cols
        }
        if prev_sigs is not None and idx % 7 != 0 and cur_sigs == prev_sigs:
            continue
        prev_sigs = cur_sigs
        active = {sym: float(v_row[sym]) for sym, sv in cur_sigs.items() if sv != 0.0}
        if not active:
            rows[pd.Timestamp(dn, tz="UTC")] = {sym: 0.0 for sym in cols}
            continue
        w_abs = quant_targets._capped_invvol(pd.Series(active, dtype=float), 1.0, 0.20).to_dict()
        w_row = {sym: round(cur_sigs[sym] * float(w_abs.get(sym, 0.0)), 6) for sym in cols}
        rows[pd.Timestamp(dn, tz="UTC")] = w_row

    return pd.DataFrame.from_dict(rows, orient="index").reindex(columns=cols, fill_value=0.0).sort_index()


def _build_weekend_1h_targets(
    frames_1h: dict[str, pd.DataFrame],
    start_iso: str,
    end_iso: str,
    *,
    rng: np.random.Generator | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Weekend 38h (Sat 00:00..Sun 14:00 UTC) 6h-rebalanced 1h cross-sectional MR."""
    cols = list(MAJORS)
    close_1h = pd.DataFrame({s: frames_1h[s]["close"] for s in cols}).sort_index()
    ret12h = close_1h / close_1h.shift(12) - 1.0
    ex12h = ret12h.sub(ret12h.mean(axis=1), axis=0)
    std72h = ex12h.rolling(72, min_periods=36).std(ddof=1)
    z_mr = ex12h.div(std72h + 1e-8)

    s_ts = pd.Timestamp(start_iso, tz="UTC")
    e_ts = pd.Timestamp(end_iso, tz="UTC") + pd.Timedelta(hours=23)
    sub_idx = close_1h.index[(close_1h.index >= s_ts) & (close_1h.index <= e_ts)]

    rows: dict[pd.Timestamp, dict[str, float]] = {}
    active_rebalances = 0
    flat_rebalances = 0
    for ts in sub_idx:
        wd = int(ts.weekday())
        hr = int(ts.hour)
        if wd == 6 and hr == 13:
            # Flatten cleanly at Sun 14:00 UTC next_open
            rows[ts] = {s: 0.0 for s in cols}
            continue
        is_active_slot = (wd == 5 and hr in (0, 6, 12, 18)) or (wd == 6 and hr in (0, 6, 12))
        if not is_active_slot:
            continue
        z_row = z_mr.loc[ts].dropna()
        if len(z_row) < 6 or (float(z_row.max()) - float(z_row.min())) < 2.5:
            rows[ts] = {s: 0.0 for s in cols}
            flat_rebalances += 1
            continue

        active_rebalances += 1
        if rng is None:
            ordered = z_row.sort_values(ascending=True)
            longs = list(ordered.index[:2])
            shorts = list(ordered.index[-2:])
        else:
            picked = rng.choice(list(z_row.index), size=4, replace=False)
            longs = list(picked[:2])
            shorts = list(picked[2:])

        w_row = {s: 0.0 for s in cols}
        for s in longs:
            w_row[str(s)] = 0.25
        for s in shorts:
            w_row[str(s)] = -0.25
        rows[ts] = w_row

    df = pd.DataFrame.from_dict(rows, orient="index").reindex(columns=cols, fill_value=0.0).sort_index()
    return df, {"active_weekend_slots": active_rebalances, "flat_weekend_slots": flat_rebalances}


def _clip_daily_equity(full_eq: pd.Series, start_iso: str, end_iso: str) -> tuple[pd.Series, dict[str, Any]]:
    s_anchor = pd.Timestamp(start_iso, tz="UTC")
    e_anchor = pd.Timestamp(end_iso, tz="UTC")
    clipped = full_eq.loc[s_anchor:e_anchor]
    prior = full_eq.loc[full_eq.index < s_anchor]
    start_cap = float(prior.iloc[-1]) if len(prior) else INITIAL_CAPITAL
    m = nt_engine.compute_metrics(clipped, periods_per_year=365, initial_capital=start_cap)
    return clipped, m


def _resample_1h_to_daily_equity(eq_1h: pd.Series, start_iso: str, end_iso: str) -> tuple[pd.Series, dict[str, Any]]:
    daily = eq_1h.resample("1D").last().dropna()
    daily.index = pd.DatetimeIndex(daily.index.date, tz="UTC")
    return _clip_daily_equity(daily, start_iso, end_iso)


def _blend_daily_equities(
    weights_by_stream: list[tuple[float, pd.Series]],
    initial_capital: float = INITIAL_CAPITAL,
) -> tuple[pd.Series, dict[str, Any]]:
    rets = [s.pct_change().dropna() for _, s in weights_by_stream]
    common = rets[0].index
    for r in rets[1:]:
        common = common.intersection(r.index)
    common = common.sort_values()
    port_ret = pd.Series(0.0, index=common, dtype=float)
    for (w, _), r in zip(weights_by_stream, rets):
        port_ret = port_ret + float(w) * r.loc[common]
    # Anchor day before first return at initial_capital so compute_metrics counts exact returns
    first_day = common[0] - pd.Timedelta(days=1)
    eq = pd.concat([
        pd.Series([initial_capital], index=pd.DatetimeIndex([first_day])),
        (1.0 + port_ret).cumprod() * initial_capital,
    ])
    m = nt_engine.compute_metrics(eq, periods_per_year=365, initial_capital=initial_capital)
    return eq, m


def _pack_metrics(m: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    out = {
        "total_return": round(float(m.get("total_return", 0.0)), 6),
        "annual_return": round(float(m.get("cagr", 0.0)), 6),
        "sharpe": round(float(m.get("sharpe", 0.0)), 4),
        "calmar": round(float(m.get("calmar", 0.0)), 4),
        "max_drawdown": round(float(m.get("max_drawdown", 0.0)), 6),
    }
    if extra:
        out.update(extra)
    return out


def _weekday_weekend_diag(eq: pd.Series) -> dict[str, Any]:
    r = eq.pct_change().dropna()
    wk = r[r.index.weekday < 5]
    we = r[r.index.weekday >= 5]
    def _seg(sr: pd.Series, periods_yr: float) -> dict[str, Any]:
        if len(sr) < 2:
            return {"n_days": len(sr)}
        mu, sd = float(sr.mean()), float(sr.std(ddof=1))
        return {
            "n_days": int(len(sr)),
            "mean_bps": round(mu * 10000.0, 2),
            "cum_return": round(float((1.0 + sr).prod() - 1.0), 4),
            "sharpe_ann": round(mu / sd * math.sqrt(periods_yr), 3) if sd > 1e-12 else 0.0,
            "win_rate": round(float((sr > 0).mean()), 4),
        }
    return {"weekday_mon_fri": _seg(wk, 260.7), "weekend_sat_sun": _seg(we, 104.3)}


def _classify_verdict(
    *,
    paired_val: dict[str, Any],
    paired_ho: dict[str, Any],
    cand_val_m: dict[str, Any],
    base_val_m: dict[str, Any],
    cand_ho_m: dict[str, Any],
    base_ho_m: dict[str, Any],
    placebo_p: float,
) -> str:
    d_val = paired_val.get("mean_diff_bps")
    z_val = paired_val.get("z_week")
    d_ho = paired_ho.get("mean_diff_bps")
    cand_sr, base_sr = float(cand_val_m["sharpe"]), float(base_val_m["sharpe"])
    cand_dd, base_dd = abs(float(cand_val_m["max_drawdown"])), abs(float(base_val_m["max_drawdown"]))
    dd_ok = cand_dd <= 0.25 or cand_dd <= base_dd

    if d_val is None or float(d_val) <= 0.0:
        return "fail"
    sr_beats = cand_sr > base_sr
    dd_beats_both = cand_dd < base_dd and abs(float(cand_ho_m["max_drawdown"])) < abs(float(base_ho_m["max_drawdown"]))
    if not sr_beats and not dd_beats_both:
        return "fail"
    if (
        sr_beats
        and dd_ok
        and z_val is not None
        and float(z_val) >= 1.65
        and d_ho is not None
        and float(d_ho) >= 0.0
        and placebo_p <= 0.10
    ):
        return "screen_pass"
    return "partial"


def run_study(root: Path, *, placebos: int = PLACEBO_DRAWS) -> dict[str, Any]:
    panels_obj = panel.load_panels("crypto", root=root, tier="all")
    factors, hashes = ls_up._load_crypto_h3_factors(root)
    scores_df = ensemble.ensemble_scores(factors, panels_obj)
    carry_cfg = ltw._build_crypto_carry(panels_obj)
    frames_1d = yaml_study.frames_from_panels(panels_obj)
    frames_1h = _load_1h_frames()

    all_idx = panels_obj.mask.index
    val_dates = [d for d in all_idx if VAL_RANGE[0] <= d.strftime("%Y-%m-%d") <= VAL_RANGE[1]]
    ho_dates = [d for d in all_idx if HO_RANGE[0] <= d.strftime("%Y-%m-%d") <= HO_RANGE[1]]

    overlay_20 = nt_engine.PortfolioRiskOverlay(
        long_stop_pct=0.20, short_stop_pct=0.20,
        vol_adaptive_stop=False, rolling_exit=False, drawdown_scale=False,
    )
    overlay_5_1h = nt_engine.PortfolioRiskOverlay(
        long_stop_pct=0.05, short_stop_pct=0.05,
        vol_adaptive_stop=False, rolling_exit=False, drawdown_scale=False,
    )

    # 1. Baseline B_cs_ls on VAL & HOLDOUT
    t_base_val, _ = ls_up.build_crypto_backfill_targets(panels_obj, scores_df, val_dates[::3], backfill=False)
    t_base_ho, _ = ls_up.build_crypto_backfill_targets(panels_obj, scores_df, ho_dates[::3], backfill=False)
    bt_base_val = squeeze._run_nt_with_overlay(frames_1d, t_base_val, eval_start=val_dates[0], eval_end=val_dates[-1], carry=carry_cfg, risk_overlay=overlay_20)
    bt_base_ho = squeeze._run_nt_with_overlay(frames_1d, t_base_ho, eval_start=ho_dates[0], eval_end=ho_dates[-1], carry=carry_cfg, risk_overlay=overlay_20)

    # 2. H1 Sub-Engine: Bi-directional EMA6/EMA60 CTA on 1d majors (PortfolioEngineSession)
    close_1d = panels_obj.fields["close"]
    val_trim_1d = {
        s: frames_1d[s].loc[(val_dates[0] - dt.timedelta(days=2)).strftime("%Y-%m-%d"):(val_dates[-1] + dt.timedelta(days=5)).strftime("%Y-%m-%d")]
        for s in MAJORS if s in frames_1d
    }
    ho_trim_1d = {
        s: frames_1d[s].loc[(ho_dates[0] - dt.timedelta(days=2)).strftime("%Y-%m-%d"):(ho_dates[-1] + dt.timedelta(days=5)).strftime("%Y-%m-%d")]
        for s in MAJORS if s in frames_1d
    }
    sess_cta_val = nt_engine.PortfolioEngineSession(
        val_trim_1d, market="crypto", bar_interval="1d", initial_capital=INITIAL_CAPITAL,
        execution="next_open", commission=COMMISSION, slippage=SLIPPAGE, carry=carry_cfg, periods_per_year=365,
    )
    sess_cta_ho = nt_engine.PortfolioEngineSession(
        ho_trim_1d, market="crypto", bar_interval="1d", initial_capital=INITIAL_CAPITAL,
        execution="next_open", commission=COMMISSION, slippage=SLIPPAGE, carry=carry_cfg, periods_per_year=365,
    )
    t_cta_val = _build_ema_cta_targets(close_1d, val_dates)
    t_cta_ho = _build_ema_cta_targets(close_1d, ho_dates)
    bt_cta_val = sess_cta_val.run(t_cta_val, risk_overlay=overlay_20)
    bt_cta_ho = sess_cta_ho.run(t_cta_ho, risk_overlay=overlay_20)
    eq_cta_val, m_cta_val = _clip_daily_equity(bt_cta_val["equity"], VAL_RANGE[0], VAL_RANGE[1])
    eq_cta_ho, m_cta_ho = _clip_daily_equity(bt_cta_ho["equity"], HO_RANGE[0], HO_RANGE[1])

    # 3. H2 Sub-Engine: Weekend 38h 1h Mean-Reversion on 1h majors
    val_start_buf = (pd.Timestamp(VAL_RANGE[0]) - dt.timedelta(days=2)).strftime("%Y-%m-%d")
    val_end_buf = (pd.Timestamp(VAL_RANGE[1]) + dt.timedelta(days=2)).strftime("%Y-%m-%d")
    ho_start_buf = (pd.Timestamp(HO_RANGE[0]) - dt.timedelta(days=2)).strftime("%Y-%m-%d")
    ho_end_buf = (pd.Timestamp(HO_RANGE[1]) + dt.timedelta(days=2)).strftime("%Y-%m-%d")

    val_trim_1h = {s: frames_1h[s].loc[val_start_buf:val_end_buf] for s in MAJORS}
    ho_trim_1h = {s: frames_1h[s].loc[ho_start_buf:ho_end_buf] for s in MAJORS}
    sess_we_val = nt_engine.PortfolioEngineSession(
        val_trim_1h, market="crypto", bar_interval="1h", initial_capital=INITIAL_CAPITAL,
        execution="next_open", commission=COMMISSION, slippage=SLIPPAGE, carry=carry_cfg, periods_per_year=8760,
    )
    sess_we_ho = nt_engine.PortfolioEngineSession(
        ho_trim_1h, market="crypto", bar_interval="1h", initial_capital=INITIAL_CAPITAL,
        execution="next_open", commission=COMMISSION, slippage=SLIPPAGE, carry=carry_cfg, periods_per_year=8760,
    )
    t_we_val, diag_we_val = _build_weekend_1h_targets(frames_1h, VAL_RANGE[0], VAL_RANGE[1])
    t_we_ho, diag_we_ho = _build_weekend_1h_targets(frames_1h, HO_RANGE[0], HO_RANGE[1])
    bt_we_val = sess_we_val.run(t_we_val, risk_overlay=overlay_5_1h)
    bt_we_ho = sess_we_ho.run(t_we_ho, risk_overlay=overlay_5_1h)
    eq_we_val, m_we_val = _resample_1h_to_daily_equity(bt_we_val["equity"], VAL_RANGE[0], VAL_RANGE[1])
    eq_we_ho, m_we_ho = _resample_1h_to_daily_equity(bt_we_ho["equity"], HO_RANGE[0], HO_RANGE[1])

    # 4. Blends on VAL & HOLDOUT
    eq_h1_val, m_h1_val = _blend_daily_equities([(0.50, bt_base_val["equity"]), (0.50, eq_cta_val)])
    eq_h1_ho, m_h1_ho = _blend_daily_equities([(0.50, bt_base_ho["equity"]), (0.50, eq_cta_ho)])

    eq_h2_val, m_h2_val = _blend_daily_equities([(0.50, bt_base_val["equity"]), (0.50, eq_we_val)])
    eq_h2_ho, m_h2_ho = _blend_daily_equities([(0.50, bt_base_ho["equity"]), (0.50, eq_we_ho)])

    eq_h3_val, m_h3_val = _blend_daily_equities([(0.40, bt_base_val["equity"]), (0.35, eq_cta_val), (0.25, eq_we_val)])
    eq_h3_ho, m_h3_ho = _blend_daily_equities([(0.40, bt_base_ho["equity"]), (0.35, eq_cta_ho), (0.25, eq_we_ho)])

    paired_h1_val = qlib_s1_study._weekly_paired_stats(eq_h1_val, bt_base_val["equity"])
    paired_h1_ho = qlib_s1_study._weekly_paired_stats(eq_h1_ho, bt_base_ho["equity"])
    paired_h2_val = qlib_s1_study._weekly_paired_stats(eq_h2_val, bt_base_val["equity"])
    paired_h2_ho = qlib_s1_study._weekly_paired_stats(eq_h2_ho, bt_base_ho["equity"])
    paired_h3_val = qlib_s1_study._weekly_paired_stats(eq_h3_val, bt_base_val["equity"])
    paired_h3_ho = qlib_s1_study._weekly_paired_stats(eq_h3_ho, bt_base_ho["equity"])

    # 5. Matched Placebos on VAL (N = 20)
    p_sr_h1, p_sr_h2, p_sr_h3 = [], [], []
    for idx in range(placebos):
        rng_cta = np.random.default_rng(SEED + 100 + idx)
        tp_cta = _build_ema_cta_targets(close_1d, val_dates, rng=rng_cta)
        bp_cta = sess_cta_val.run(tp_cta, risk_overlay=overlay_20)
        ep_cta, _ = _clip_daily_equity(bp_cta["equity"], VAL_RANGE[0], VAL_RANGE[1])

        rng_we = np.random.default_rng(SEED + 200 + idx)
        tp_we, _ = _build_weekend_1h_targets(frames_1h, VAL_RANGE[0], VAL_RANGE[1], rng=rng_we)
        bp_we = sess_we_val.run(tp_we, risk_overlay=overlay_5_1h)
        ep_we, _ = _resample_1h_to_daily_equity(bp_we["equity"], VAL_RANGE[0], VAL_RANGE[1])

        _, mp1 = _blend_daily_equities([(0.50, bt_base_val["equity"]), (0.50, ep_cta)])
        _, mp2 = _blend_daily_equities([(0.50, bt_base_val["equity"]), (0.50, ep_we)])
        _, mp3 = _blend_daily_equities([(0.40, bt_base_val["equity"]), (0.35, ep_cta), (0.25, ep_we)])
        p_sr_h1.append(float(mp1["sharpe"]))
        p_sr_h2.append(float(mp2["sharpe"]))
        p_sr_h3.append(float(mp3["sharpe"]))

    sess_cta_val.close()
    sess_cta_ho.close()
    sess_we_val.close()
    sess_we_ho.close()

    def _p_val(sr: float, pool: list[float]) -> float:
        return round(float(sum(1 for x in pool if x >= sr) + 1) / (len(pool) + 1), 4)

    p1 = _p_val(float(m_h1_val["sharpe"]), p_sr_h1)
    p2 = _p_val(float(m_h2_val["sharpe"]), p_sr_h2)
    p3 = _p_val(float(m_h3_val["sharpe"]), p_sr_h3)

    base_val_p = _pack_metrics(bt_base_val["metrics"], {"fills": int(bt_base_val["fill_count"]), "funding_paid": round(float(bt_base_val["carry"]["funding_paid"]), 2)})
    base_ho_p = _pack_metrics(bt_base_ho["metrics"], {"fills": int(bt_base_ho["fill_count"]), "funding_paid": round(float(bt_base_ho["carry"]["funding_paid"]), 2)})

    def _pack_h(idea_id: str, m_v: dict, m_h: dict, pr_v: dict, pr_h: dict, pp: float, pool: list[float]) -> dict[str, Any]:
        return {
            "idea_id": idea_id,
            "track": "fq_crypto",
            "change_type": "E",
            "baseline_version": "ls_invvol_protected_v1_h3_ensemble",
            "val": _pack_metrics(m_v),
            "holdout": _pack_metrics(m_h),
            "paired_val": pr_v,
            "paired_ho": pr_h,
            "placebo": {
                "draws": placebos,
                "median_sharpe": round(float(np.median(pool)), 4) if pool else None,
                "p90_sharpe": round(float(np.quantile(pool, 0.90)), 4) if pool else None,
                "placebo_p": pp,
            },
            "verdict": _classify_verdict(
                paired_val=pr_v, paired_ho=pr_h,
                cand_val_m=m_v, base_val_m=base_val_p,
                cand_ho_m=m_h, base_ho_m=base_ho_p,
                placebo_p=pp,
            ),
        }

    # Diagnostic correlations between the 3 engines
    r_b = bt_base_val["equity"].pct_change().dropna()
    r_c = eq_cta_val.pct_change().dropna()
    r_w = eq_we_val.pct_change().dropna()
    cmn = r_b.index.intersection(r_c.index).intersection(r_w.index)
    corr_mat = pd.DataFrame({"B_cs_ls": r_b.loc[cmn], "CTA_EMA6_60": r_c.loc[cmn], "Weekend38h": r_w.loc[cmn]}).corr().round(4).to_dict()

    return {
        "track": "fq_crypto",
        "val_window": list(VAL_RANGE),
        "holdout_window": list(HO_RANGE),
        "artifact_sha256": hashes,
        "baseline": {"val": base_val_p, "holdout": base_ho_p},
        "diagnostics": {
            "d1_baseline_weekday_vs_weekend": {
                "val": _weekday_weekend_diag(bt_base_val["equity"]),
                "holdout": _weekday_weekend_diag(bt_base_ho["equity"]),
            },
            "d2_standalone_ema6_60_cta": {
                "val": _pack_metrics(m_cta_val, {"fills": int(bt_cta_val["fill_count"]), "funding_paid": round(float(bt_cta_val["carry"]["funding_paid"]), 2)}),
                "holdout": _pack_metrics(m_cta_ho, {"fills": int(bt_cta_ho["fill_count"]), "funding_paid": round(float(bt_cta_ho["carry"]["funding_paid"]), 2)}),
            },
            "d3_standalone_weekend38h_1h": {
                "val": _pack_metrics(m_we_val, {"fills": int(bt_we_val["fill_count"]), "funding_paid": round(float(bt_we_val["carry"]["funding_paid"]), 2), **diag_we_val}),
                "holdout": _pack_metrics(m_we_ho, {"fills": int(bt_we_ho["fill_count"]), "funding_paid": round(float(bt_we_ho["carry"]["funding_paid"]), 2), **diag_we_ho}),
            },
            "val_daily_return_corr": corr_mat,
        },
        "h1_ema_cta_blend": _pack_h("fq-crypto-ema6-60-blend-v1", m_h1_val, m_h1_ho, paired_h1_val, paired_h1_ho, p1, p_sr_h1),
        "h2_weekend38h_blend": _pack_h("fq-crypto-weekend38h-blend-v1", m_h2_val, m_h2_ho, paired_h2_val, paired_h2_ho, p2, p_sr_h2),
        "h3_multi_engine_3way": _pack_h("fq-crypto-multi-engine-3way-v1", m_h3_val, m_h3_ho, paired_h3_val, paired_h3_ho, p3, p_sr_h3),
    }


def append_to_ledger(res: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    for key in ("h1_ema_cta_blend", "h2_weekend38h_blend", "h3_multi_engine_3way"):
        sub = res[key]
        dedupe_key = f"fq_crypto:{sub['idea_id']}:{prereg_sha[:12]}"

        def _build(_k: int, previous: list[dict[str, Any]], _s=sub, _dk=dedupe_key) -> dict[str, Any]:
            if any(row.get("dedupe_key") == _dk for row in previous):
                raise RuntimeError(f"duplicate:{_dk}")
            return {
                "stage": "S1",
                "change_type": _s["change_type"],
                "idea_id": _s["idea_id"],
                "baseline_version": _s["baseline_version"],
                "verdict": _s["verdict"],
                "dedupe_key": _dk,
                "prereg": str(PREREG.relative_to(REPO)),
                "prereg_sha256": prereg_sha,
                "report": str(REPORT_MD.relative_to(REPO)),
                "summary": {
                    "baseline": res["baseline"],
                    "val": _s["val"],
                    "holdout": _s["holdout"],
                    "paired_val": _s["paired_val"],
                    "paired_ho": _s["paired_ho"],
                    "placebo": _s["placebo"],
                    "verdict": _s["verdict"],
                },
            }

        try:
            written.append(evolution_ledger.append_event(ledger_path, "fq_crypto", _build))
        except RuntimeError as exc:
            if not str(exc).startswith("duplicate:"):
                raise
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Crypto Multi-Engine & Weekend 38h S1 study")
    parser.add_argument("--root", default=str(REPO / "data/factor_mining"))
    parser.add_argument("--placebos", type=int, default=PLACEBO_DRAWS)
    parser.add_argument("--record-ledger", action="store_true")
    args = parser.parse_args(argv)

    prereg_sha = guard_prereg()
    t0 = time.monotonic()
    res = run_study(Path(args.root), placebos=int(args.placebos))
    payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "prereg": str(PREREG.relative_to(REPO)),
        "prereg_sha256": prereg_sha,
        "nt_version": nt_engine.nt_version(),
        "elapsed_sec": round(time.monotonic() - t0, 2),
        "result": res,
    }
    RESULTS_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    b_v, b_h = res["baseline"]["val"], res["baseline"]["holdout"]
    d2_v, d2_h = res["diagnostics"]["d2_standalone_ema6_60_cta"]["val"], res["diagnostics"]["d2_standalone_ema6_60_cta"]["holdout"]
    d3_v, d3_h = res["diagnostics"]["d3_standalone_weekend38h_1h"]["val"], res["diagnostics"]["d3_standalone_weekend38h_1h"]["holdout"]
    lines = [
        "# Crypto Multi-Engine & Weekend 38h S1 Study Report (2026-12-12)",
        "",
        f"- **Preregistration**: `{payload['prereg']}` (`sha256: {prereg_sha}`)",
        f"- **Engine**: `scripts/backtest/nt_engine.py` (`NautilusTrader {payload['nt_version']}` + QuantStats, `1d` + `1h`, `next_open`, 5bp+3bp+Carry)",
        f"- **Elapsed**: `{payload['elapsed_sec']}s`",
        "",
        "## Primary Pre-Registered Trials (`fq_crypto K=32..34`)",
        "",
        "| Portfolio | VAL (Ret / SR / Calmar / MaxDD) | HOLDOUT (Ret / SR / Calmar / MaxDD) | Paired VAL bps/d (z) | Paired HO bps/d (z) | Placebo p | Verdict |",
        "|---|---|---|---|---|---|---|",
        f"| `B_cs_ls` (Baseline) | {b_v['total_return']:+.2%} / {b_v['sharpe']:.3f} / {b_v['calmar']:.3f} / {b_v['max_drawdown']:.2%} | {b_h['total_return']:+.2%} / {b_h['sharpe']:.3f} / {b_h['calmar']:.3f} / {b_h['max_drawdown']:.2%} | baseline | baseline | - | - |",
    ]
    def _fmt_pair(pr: dict[str, Any]) -> str:
        d_bps, zw = pr.get("mean_diff_bps"), pr.get("z_week")
        return f"{d_bps:+.2f} ({zw:+.2f})" if (d_bps is not None and zw is not None) else "n/a"

    for label, key in (("H1 50% Base + 50% EMA6/60", "h1_ema_cta_blend"), ("H2 50% Base + 50% Weekend38h", "h2_weekend38h_blend"), ("H3 3-Engine Fusion", "h3_multi_engine_3way")):
        s = res[key]
        v, h = s["val"], s["holdout"]
        pv, ph = s["paired_val"], s["paired_ho"]
        lines.append(
            f"| `{label}` | {v['total_return']:+.2%} / {v['sharpe']:.3f} / {v['calmar']:.3f} / {v['max_drawdown']:.2%} | "
            f"{h['total_return']:+.2%} / {h['sharpe']:.3f} / {h['calmar']:.3f} / {h['max_drawdown']:.2%} | "
            f"{_fmt_pair(pv)} | {_fmt_pair(ph)} | "
            f"{s['placebo']['placebo_p']} | **{s['verdict']}** |"
        )
    lines.extend([
        "",
        "## Standalone Sub-Engines & Weekend Attribution Diagnostics (Non-K)",
        "",
        f"- **D2 Standalone `EMA6/EMA60` Bi-Dir CTA**: VAL `{d2_v['total_return']:+.2%} / SR {d2_v['sharpe']:.3f} / DD {d2_v['max_drawdown']:.2%}`, HOLDOUT `{d2_h['total_return']:+.2%} / SR {d2_h['sharpe']:.3f} / DD {d2_h['max_drawdown']:.2%}`",
        f"- **D3 Standalone `Weekend 38h (1h)` MR**: VAL `{d3_v['total_return']:+.2%} / SR {d3_v['sharpe']:.3f} / DD {d3_v['max_drawdown']:.2%}` (`fills={d3_v['fills']}`), HOLDOUT `{d3_h['total_return']:+.2%} / SR {d3_h['sharpe']:.3f} / DD {d3_h['max_drawdown']:.2%}` (`fills={d3_h['fills']}`)",
        f"- **D1 `B_cs_ls` Weekday vs Weekend**: VAL={res['diagnostics']['d1_baseline_weekday_vs_weekend']['val']} | HO={res['diagnostics']['d1_baseline_weekday_vs_weekend']['holdout']}",
        f"- **VAL Daily Return Correlations**: `{res['diagnostics']['val_daily_return_corr']}`",
    ])
    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if args.record_ledger:
        written = append_to_ledger(res, prereg_sha)
        print(f"Appended {len(written)} events to {LEDGER}")
    print(REPORT_MD.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
