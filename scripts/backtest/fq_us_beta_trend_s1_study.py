"""Pre-registered US Trend-Gated Net-Long Momentum vs Live Baseline `mom_ls_invvol_v1` (S1).

Bound to:
  docs/research/2026-12-19-fq-us-beta-trend-s1-prereg.md
  PREREG_SHA256 = 0da46ed5999a865aeb6620121804a6abd47c3ae402838b460e64c4f53e367174

Primary decision gate uses low-survivorship `us_broad` (~541 S&P 500 stocks) over
2018-01-02 .. 2026-06-08 (holdout 2026-06-18+ strictly sealed), alongside:
  - Live bStock 88-symbol parity table (2018-01-02 .. 2026-06-08)
  - Extended 13.4-year `us_broad` stress window (2013-01-02 .. 2026-06-08)
  - SPY + SMA210 passive benchmark & SPY Buy & Hold
  - 20 matched random-timing placebos + 20 matched random-stock selection placebos

All backtests run via scripts/backtest/nt_engine.py (NautilusTrader 1.222.0 + QuantStats).
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import datetime as dt
import gc
import hashlib
import json
from pathlib import Path
import pickle
import tempfile
import time
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import (
    evolution_ledger,
    fq_us_live_vs_qlib_s1_study as lvq,
    fq_us_momentum_study as mom_s1,
    nt_engine,
    p0_qlib_rank_mvo_s1_study as p0,
    us_sue4_walkforward_s1_study as wf,
)
from scripts.factor_mining import (
    config as fm_config,
    data_fetch,
    panel,
    qlib_s1_study,
    quant_targets,
)

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-19-fq-us-beta-trend-s1-prereg.md"
PREREG_SHA256 = "0da46ed5999a865aeb6620121804a6abd47c3ae402838b460e64c4f53e367174"
RESULTS_JSON = REPO / "docs/research/2026-12-19-fq-us-beta-trend-s1-results.json"
REPORT_MD = REPO / "docs/research/2026-12-19-fq-us-beta-trend-s1-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

SEED = 20261219
PLACEBO_DRAWS = 20
SMA_WINDOW = 210
REBAL_DAYS = 20
PRIMARY_START = "2018-01-02"
EXTENDED_START = "2013-01-02"
OOS_END = "2026-06-08"
EXTENDED_WARMUP = "2011-11-04"
SEALED_HOLDOUT_START = "2026-06-18"


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _strip_eq(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if k != "equity"}


def _build_panels_from_2011(root: Path) -> tuple[panel.Panels, list[str]]:
    """Load `us_broad` + tradable bStocks starting 2011-11-04 (holdout 2026-06-18+ strictly sealed)."""
    us_dir = root / "us" / "daily"
    broad_dir = root / "us_broad" / "daily"

    local_us: dict[str, pd.DataFrame] = {}
    for p in sorted(us_dir.glob("*.json")):
        df = panel._read_symbol(p)
        if not df.empty:
            local_us[p.stem] = df[df.index < pd.Timestamp(SEALED_HOLDOUT_START)]
    spy_local = local_us.pop("SPY", pd.DataFrame())
    spy_nas = wf._fetch_nas_us_frames(["SPY"], EXTENDED_WARMUP, "2021-01-01").get("SPY", pd.DataFrame())
    spy_df = spy_local.combine_first(spy_nas).sort_index()
    spy_df = spy_df[(spy_df.index >= pd.Timestamp(EXTENDED_WARMUP)) & (spy_df.index < pd.Timestamp(SEALED_HOLDOUT_START))]
    calendar = pd.DatetimeIndex(spy_df.index)
    calendar.name = "date"

    inv_alias = {v: k for k, v in data_fetch.US_YAHOO_ALIAS.items()}
    broad_frames: dict[str, pd.DataFrame] = {}
    for p in sorted(broad_dir.glob("*.json")):
        df = panel._read_symbol(p)
        if not df.empty:
            broad_frames[inv_alias.get(p.stem, p.stem)] = df[df.index < pd.Timestamp(SEALED_HOLDOUT_START)]

    tradable_syms = sorted(s for s in local_us if s not in data_fetch.US_EXCLUDED)
    need_nas = [s for s in tradable_syms if s not in broad_frames]
    nas_backfill = wf._fetch_nas_us_frames(need_nas, EXTENDED_WARMUP, "2021-01-01")

    all_syms = sorted((set(broad_frames) | set(tradable_syms)) - set(data_fetch.US_EXCLUDED))
    merged: dict[str, dict[str, pd.Series]] = {f: {} for f in panel.FIELD_NAMES}
    for s in all_syms:
        lf, bf, nf = local_us.get(s), broad_frames.get(s), nas_backfill.get(s)
        for name in panel.FIELD_NAMES:
            sr = pd.Series(np.nan, index=calendar, dtype=float)
            if lf is not None and name in lf:
                sr = sr.combine_first(lf[name].reindex(calendar))
            if bf is not None and name in bf:
                sr = sr.combine_first(bf[name].reindex(calendar))
            if nf is not None and name in nf:
                sr = sr.combine_first(nf[name].reindex(calendar))
            merged[name][s] = sr

    fields = {
        name: pd.DataFrame({s: merged[name][s] for s in all_syms}, index=calendar, dtype=float)
        for name in panel.FIELD_NAMES
    }
    zero_vol = fields["volume"].le(0)
    if zero_vol.to_numpy().any():
        for name in panel.FIELD_NAMES:
            fields[name] = fields[name].mask(zero_vol)

    observed = fields["close"].notna()
    cfg = fm_config.MARKETS["us"]
    mask = (observed & observed.cumsum().ge(cfg["min_history"])).astype(bool)
    panels_obj = panel.Panels(
        fields=fields,
        mask=mask,
        benchmark_close=spy_df["close"].reindex(calendar),
        benchmark_open=spy_df["open"].reindex(calendar),
        meta={"market": "us", "symbols": len(all_syms), "start": str(calendar[0].date()), "end": str(calendar[-1].date())},
        windows=dict(cfg["windows"]),
    )
    active_tradable = [s for s in tradable_syms if s in all_syms and bool(mask[s].any())]
    return panels_obj, active_tradable


def _prepare_mom_features(panels_obj: panel.Panels, universe: list[str]) -> tuple[dict[str, pd.DataFrame], list[str]]:
    cal = panels_obj.mask.index
    frames_pd: dict[str, pd.DataFrame] = {}
    for s in universe:
        if s not in panels_obj.fields["close"].columns:
            continue
        df = pd.DataFrame(
            {k: panels_obj.fields[k][s] for k in ("open", "high", "low", "close", "volume")},
            index=cal,
        )
        frames_pd[s] = df.where(mom_s1.valid_rows(df), np.nan)
    present = sorted(frames_pd.keys())
    feats = mom_s1.build_features(frames_pd, present, cal)
    feats["eligible"] = (
        feats["eligible"]
        & np.isfinite(feats["signal"])
        & np.isfinite(feats["volatility"])
        & feats["volatility"].gt(0)
    )
    return feats, present


def _build_gated_targets(
    feats: dict[str, pd.DataFrame],
    present: list[str],
    rebal_dates: pd.DatetimeIndex,
    *,
    long_gross: float,
    short_gross: float,
    trend_on_map: dict[pd.Timestamp, bool] | None = None,
    random_pick_rng: np.random.Generator | None = None,
) -> pd.DataFrame:
    """Build exact proportional-cap momentum weights with optional causal trend gate."""
    l_cap = 0.20 * long_gross if long_gross > 0 else 0.0
    s_cap = 0.20 * short_gross if short_gross > 0 else 0.0
    rows: dict[pd.Timestamp, dict[str, float]] = {}

    for d in rebal_dates:
        dn = pd.Timestamp(d).tz_localize(None) if pd.Timestamp(d).tzinfo is not None else pd.Timestamp(d)
        ts_utc = pd.Timestamp(dn, tz="UTC")
        if trend_on_map is not None and not trend_on_map.get(dn, False):
            rows[ts_utc] = {}
            continue
        if dn not in feats["eligible"].index:
            continue
        dec = mom_s1.decision_at(feats, dn)
        if dec["eligible_count"] < mom_s1.PARAMS["min_eligible"]:
            rows[ts_utc] = {}
            continue

        if random_pick_rng is not None:
            pool = list(dec["eligible"])
            n_pick = int(dec["quintile_count"])
            perm = random_pick_rng.permutation(len(pool))
            longs = [pool[i] for i in perm[:n_pick]]
            shorts = [pool[i] for i in perm[n_pick : 2 * n_pick]]
            vol = feats["volatility"].loc[dn, sorted(set(longs + shorts))]
        else:
            longs = list(dec["long"])
            shorts = list(dec["short"])
            vol = pd.Series(dec["volatility"], dtype=float)

        parts: list[pd.Series] = []
        if long_gross > 0 and longs:
            parts.append(quant_targets._capped_invvol(vol.loc[longs], long_gross, l_cap))
        if short_gross > 0 and shorts:
            parts.append(-quant_targets._capped_invvol(vol.loc[shorts], short_gross, s_cap))
        if not parts:
            rows[ts_utc] = {}
            continue
        w = pd.concat(parts)
        rows[ts_utc] = {str(s): float(val) for s, val in w.items() if abs(float(val)) > 1e-12}

    return pd.DataFrame.from_dict(rows, orient="index").reindex(columns=present, fill_value=0.0).sort_index()


def _build_spy_trend_targets(
    rebal_dates: pd.DatetimeIndex,
    trend_on_map: dict[pd.Timestamp, bool],
) -> pd.DataFrame:
    rows = {
        pd.Timestamp(d.tz_localize(None) if d.tzinfo is not None else d, tz="UTC"): {
            "SPY": 1.0 if trend_on_map.get(d.tz_localize(None) if d.tzinfo is not None else d, False) else 0.0
        }
        for d in rebal_dates
    }
    return pd.DataFrame.from_dict(rows, orient="index").fillna(0.0).sort_index()


def _run_spy_arm(
    panels_obj: panel.Panels,
    spy_frame: pd.DataFrame,
    targets: pd.DataFrame,
    oos_dates: pd.DatetimeIndex,
) -> dict[str, Any]:
    return _run_arm_wrapped(
        panels_obj=panels_obj,
        frames={"SPY": spy_frame},
        targets=targets,
        oos_dates=oos_dates,
        long_stop_pct=0.0,
        short_stop_pct=0.0,
        drawdown_scale=False,
    )


def _run_arm_wrapped(
    *,
    panels_obj: panel.Panels,
    frames: dict[str, pd.DataFrame],
    targets: pd.DataFrame,
    oos_dates: pd.DatetimeIndex,
    long_stop_pct: float,
    short_stop_pct: float,
    drawdown_scale: bool,
) -> dict[str, Any]:
    res = lvq._run_arm(
        panels_obj=panels_obj,
        frames=frames,
        targets=targets,
        oos_dates=oos_dates,
        horizon=REBAL_DAYS,
        long_stop_pct=long_stop_pct,
        short_stop_pct=short_stop_pct,
        drawdown_scale=drawdown_scale,
    )
    em = lvq._equity_metrics(res["equity"])
    for k in ("cagr", "ann_vol", "calmar"):
        res[k] = em.get(k, 0.0)
    gc.collect()
    return res


def _placebo_worker(args: tuple[str, dict[str, Any]]) -> tuple[str, float]:
    """Run one NautilusTrader placebo in an isolated fresh process (zero RAM leak)."""
    pkl_path, task = args
    with open(pkl_path, "rb") as fh:
        bundle = pickle.load(fh)
    setup = {
        "market": "us",
        "horizon": REBAL_DAYS,
        "periods_per_year": 252,
        "risk_overlay": nt_engine.PortfolioRiskOverlay(
            long_stop_pct=task["long_stop_pct"],
            short_stop_pct=task["short_stop_pct"],
            vol_adaptive_stop=False,
            rolling_exit=False,
            drawdown_scale=False,
            horizon=REBAL_DAYS,
        ),
        "carry": None,
    }
    res = p0._run_nt(
        setup=setup,
        frames=bundle["frames"],
        targets=task["targets"],
        val_dates=bundle["oos_dates"],
    )
    return task["key"], float(res["sharpe"])


def _run_universe_window(
    *,
    panels_obj: panel.Panels,
    universe: list[str],
    spy_df_full: pd.DataFrame,
    trend_on_map: dict[pd.Timestamp, bool],
    start_date: str,
    end_date: str,
    run_placebos: bool = False,
) -> dict[str, Any]:
    cal = panels_obj.mask.index
    oos_mask = (cal >= pd.Timestamp(start_date)) & (cal <= pd.Timestamp(end_date))
    oos_dates = cal[oos_mask]
    s0 = int(np.flatnonzero(oos_mask)[0])
    s1 = min(len(cal) - 1, int(np.flatnonzero(oos_mask)[-1]) + 6)
    bt_dates = cal[s0 : s1 + 1]
    rebal_dates = oos_dates[::REBAL_DAYS]

    trend_on_ratio = float(np.mean([1.0 if trend_on_map.get(d, False) else 0.0 for d in rebal_dates]))

    feats, present = _prepare_mom_features(panels_obj, universe)
    frames = lvq._make_nt_frames(panels_obj, present, bt_dates)

    spy_bt = spy_df_full.reindex(bt_dates).dropna().copy()
    spy_bt.index = pd.DatetimeIndex(spy_bt.index).tz_localize("UTC")

    t_live = _build_gated_targets(feats, present, rebal_dates, long_gross=0.50, short_gross=0.50, trend_on_map=None)
    t_h1 = _build_gated_targets(feats, present, rebal_dates, long_gross=1.00, short_gross=0.00, trend_on_map=trend_on_map)
    t_h2 = _build_gated_targets(feats, present, rebal_dates, long_gross=0.70, short_gross=0.30, trend_on_map=trend_on_map)
    t_long_ung = _build_gated_targets(feats, present, rebal_dates, long_gross=1.00, short_gross=0.00, trend_on_map=None)
    t_130_30 = _build_gated_targets(feats, present, rebal_dates, long_gross=1.30, short_gross=0.30, trend_on_map=trend_on_map)
    t_spy_tr = _build_spy_trend_targets(rebal_dates, trend_on_map)

    live_exact = _run_arm_wrapped(
        panels_obj=panels_obj, frames=frames, targets=t_live, oos_dates=oos_dates,
        long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=True,
    )
    live_nodd = _run_arm_wrapped(
        panels_obj=panels_obj, frames=frames, targets=t_live, oos_dates=oos_dates,
        long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=False,
    )
    h1_long_tr = _run_arm_wrapped(
        panels_obj=panels_obj, frames=frames, targets=t_h1, oos_dates=oos_dates,
        long_stop_pct=0.20, short_stop_pct=0.00, drawdown_scale=False,
    )
    h1_long_tr_dd = _run_arm_wrapped(
        panels_obj=panels_obj, frames=frames, targets=t_h1, oos_dates=oos_dates,
        long_stop_pct=0.20, short_stop_pct=0.00, drawdown_scale=True,
    )
    h2_70_30_tr = _run_arm_wrapped(
        panels_obj=panels_obj, frames=frames, targets=t_h2, oos_dates=oos_dates,
        long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=False,
    )
    long_ung = _run_arm_wrapped(
        panels_obj=panels_obj, frames=frames, targets=t_long_ung, oos_dates=oos_dates,
        long_stop_pct=0.20, short_stop_pct=0.00, drawdown_scale=False,
    )
    mom_130_30 = _run_arm_wrapped(
        panels_obj=panels_obj, frames=frames, targets=t_130_30, oos_dates=oos_dates,
        long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=False,
    )
    spy_trend = _run_spy_arm(panels_obj, spy_bt, t_spy_tr, oos_dates)

    spy_bh_close = panels_obj.benchmark_close.reindex(oos_dates).dropna()
    spy_bh = lvq._equity_metrics(spy_bh_close)
    spy_bh["equity"] = spy_bh_close

    arms_map = {
        "LIVE_EXACT": live_exact,
        "LIVE_NO_DD": live_nodd,
        "H1_LONG100_TREND210": h1_long_tr,
        "H1_LONG100_TREND210_DD": h1_long_tr_dd,
        "H2_NETLONG_70_30_TREND210": h2_70_30_tr,
        "LONG100_UNGATED": long_ung,
        "MOM_130_30_TREND210": mom_130_30,
        "SPY_TREND210": spy_trend,
        "SPY_BH": spy_bh,
    }

    paired = {
        "h1_vs_live_exact": qlib_s1_study._weekly_paired_stats(h1_long_tr["equity"], live_exact["equity"]),
        "h2_vs_live_exact": qlib_s1_study._weekly_paired_stats(h2_70_30_tr["equity"], live_exact["equity"]),
        "h1_vs_spy_trend210": qlib_s1_study._weekly_paired_stats(h1_long_tr["equity"], spy_trend["equity"]),
        "h2_vs_spy_trend210": qlib_s1_study._weekly_paired_stats(h2_70_30_tr["equity"], spy_trend["equity"]),
        "h1_vs_live_nodd": qlib_s1_study._weekly_paired_stats(h1_long_tr["equity"], live_nodd["equity"]),
        "h2_vs_live_nodd": qlib_s1_study._weekly_paired_stats(h2_70_30_tr["equity"], live_nodd["equity"]),
    }

    # Sub-period breakdown
    sub_ranges = [
        ("2018-2021", "2018-01-02", "2021-12-31"),
        ("2022-2026H1", "2022-01-03", "2026-06-08"),
    ]
    if start_date <= "2013-02-01":
        sub_ranges.insert(0, ("2013-2017", "2013-01-02", "2017-12-29"))
    subperiods: dict[str, dict[str, Any]] = {}
    for label, ss, se in sub_ranges:
        subperiods[label] = {
            name: {
                "ret": wf._subperiod_metrics(a["equity"], live_exact["equity"], ss, se).get("cand_ret"),
                "sharpe": wf._subperiod_metrics(a["equity"], live_exact["equity"], ss, se).get("cand_sharpe"),
                "dd": wf._subperiod_metrics(a["equity"], live_exact["equity"], ss, se).get("cand_dd"),
            }
            for name, a in arms_map.items()
        }

    placebos_out: dict[str, Any] = {}
    if run_placebos:
        print(f"Running {PLACEBO_DRAWS} random-timing + {PLACEBO_DRAWS} random-stock placebos (isolated worker procs, max_workers=2)...", flush=True)
        n_on = sum(1 for d in rebal_dates if trend_on_map.get(d, False))
        rt_h1_sr: list[float] = []
        rt_h2_sr: list[float] = []
        rs_h1_sr: list[float] = []
        tasks: list[dict[str, Any]] = []
        for idx in range(PLACEBO_DRAWS):
            rng_t = np.random.default_rng(SEED + 700 + idx)
            on_idx = set(rng_t.choice(len(rebal_dates), size=n_on, replace=False).tolist())
            rnd_gate = {d: (i in on_idx) for i, d in enumerate(rebal_dates)}
            tasks.append({
                "key": f"rt_h1_{idx}",
                "targets": _build_gated_targets(feats, present, rebal_dates, long_gross=1.00, short_gross=0.00, trend_on_map=rnd_gate),
                "long_stop_pct": 0.20, "short_stop_pct": 0.00,
            })
            tasks.append({
                "key": f"rt_h2_{idx}",
                "targets": _build_gated_targets(feats, present, rebal_dates, long_gross=0.70, short_gross=0.30, trend_on_map=rnd_gate),
                "long_stop_pct": 0.20, "short_stop_pct": 0.20,
            })
            rng_s = np.random.default_rng(SEED + 800 + idx)
            tasks.append({
                "key": f"rs_h1_{idx}",
                "targets": _build_gated_targets(
                    feats, present, rebal_dates, long_gross=1.00, short_gross=0.00,
                    trend_on_map=trend_on_map, random_pick_rng=rng_s,
                ),
                "long_stop_pct": 0.20, "short_stop_pct": 0.00,
            })

        done_map: dict[str, float] = {}
        with tempfile.TemporaryDirectory(prefix="nofx_bt_pl_") as td:
            pkl_path = str(Path(td) / "frames.pkl")
            with open(pkl_path, "wb") as fh:
                pickle.dump({"frames": frames, "oos_dates": oos_dates}, fh, protocol=pickle.HIGHEST_PROTOCOL)
            # Release main-process refs while workers execute, then rely on OS page cache
            with ProcessPoolExecutor(max_workers=2, max_tasks_per_child=1) as ex:
                futs = [ex.submit(_placebo_worker, (pkl_path, tk)) for tk in tasks]
                for i_done, fut in enumerate(as_completed(futs), 1):
                    k, sr = fut.result()
                    done_map[k] = sr
                    if i_done % 10 == 0 or i_done == len(tasks):
                        print(f"  placebo progress: {i_done}/{len(tasks)} done", flush=True)

        rt_h1_sr = [done_map[f"rt_h1_{i}"] for i in range(PLACEBO_DRAWS)]
        rt_h2_sr = [done_map[f"rt_h2_{i}"] for i in range(PLACEBO_DRAWS)]
        rs_h1_sr = [done_map[f"rs_h1_{i}"] for i in range(PLACEBO_DRAWS)]

        placebos_out = {
            "random_timing_h1": {
                "draws": PLACEBO_DRAWS,
                "median_sharpe": round(float(np.median(rt_h1_sr)), 4),
                "p_value": round(float(sum(1 for s in rt_h1_sr if s >= float(h1_long_tr["sharpe"])) + 1) / (PLACEBO_DRAWS + 1), 4),
            },
            "random_timing_h2": {
                "draws": PLACEBO_DRAWS,
                "median_sharpe": round(float(np.median(rt_h2_sr)), 4),
                "p_value": round(float(sum(1 for s in rt_h2_sr if s >= float(h2_70_30_tr["sharpe"])) + 1) / (PLACEBO_DRAWS + 1), 4),
            },
            "random_stock_h1": {
                "draws": PLACEBO_DRAWS,
                "median_sharpe": round(float(np.median(rs_h1_sr)), 4),
                "p_value": round(float(sum(1 for s in rs_h1_sr if s >= float(h1_long_tr["sharpe"])) + 1) / (PLACEBO_DRAWS + 1), 4),
            },
        }

    return {
        "window": [str(oos_dates[0].date()), str(oos_dates[-1].date())],
        "oos_days": int(len(oos_dates)),
        "rebalances": int(len(rebal_dates)),
        "universe_size": len(present),
        "trend_on_ratio": round(trend_on_ratio, 4),
        "arms": {k: _strip_eq(v) for k, v in arms_map.items()},
        "paired": paired,
        "subperiods": subperiods,
        "placebos": placebos_out,
    }


def _classify_primary(
    *,
    cand: dict[str, Any],
    live: dict[str, Any],
    spy_bh: dict[str, Any],
    spy_trend: dict[str, Any],
    paired: dict[str, Any],
    sub_2018_2021_c: float,
    sub_2018_2021_l: float,
    sub_2022_2026_c: float,
    sub_2022_2026_l: float,
    timing_placebo_p: float,
) -> tuple[str, dict[str, bool]]:
    sr_ok = float(cand["sharpe"]) > float(live["sharpe"])
    cal_ok = float(cand["calmar"]) > float(live["calmar"])
    ret_ok = float(cand["total_return"]) > float(live["total_return"])
    dd_vs_spy = abs(float(cand["max_drawdown"])) <= abs(float(spy_bh["max_drawdown"])) - 0.08
    delta = paired.get("mean_diff_bps")
    zw = paired.get("z_week")
    z_ok = delta is not None and float(delta) > 0.0 and zw is not None and float(zw) >= 1.65
    sub_ok = (sub_2018_2021_c > sub_2018_2021_l) and (sub_2022_2026_c > sub_2022_2026_l)
    p_ok = timing_placebo_p <= 0.10
    beats_spy_tr = float(cand["sharpe"]) > float(spy_trend["sharpe"]) and float(cand["total_return"]) > float(spy_trend["total_return"])

    gates = {
        "sr_ok": sr_ok,
        "cal_ok": cal_ok,
        "ret_ok": ret_ok,
        "dd_vs_spy_minus_8pp": dd_vs_spy,
        "z_ok": z_ok,
        "subperiod_both_ok": sub_ok,
        "timing_placebo_ok": p_ok,
        "beats_spy_trend210": beats_spy_tr,
    }
    pass_gates = [sr_ok, cal_ok, ret_ok, dd_vs_spy, z_ok, sub_ok, p_ok]
    if all(pass_gates):
        return "screen_pass", gates
    if sr_ok and ret_ok and delta is not None and float(delta) > 0.0:
        return "partial", gates
    return "fail", gates


def run_study(root: Path) -> dict[str, Any]:
    panels_obj, active_tradable = _build_panels_from_2011(root)
    broad_cols = list(panels_obj.mask.columns)

    spy_close = panels_obj.benchmark_close.astype(float)
    spy_sma210 = spy_close.rolling(SMA_WINDOW, min_periods=SMA_WINDOW).mean()
    trend_on_sr = (spy_close > spy_sma210) & spy_sma210.notna()
    trend_on_map = {pd.Timestamp(d).tz_localize(None): bool(v) for d, v in trend_on_sr.items()}

    spy_df_full = pd.DataFrame(
        {
            "open": panels_obj.benchmark_open,
            "high": np.maximum(panels_obj.benchmark_open, spy_close),
            "low": np.minimum(panels_obj.benchmark_open, spy_close),
            "close": spy_close,
            "volume": 1e7,
        },
        index=panels_obj.mask.index,
    ).dropna()

    print("1/3 Running primary low-survivorship us_broad 2018-2026H1 + placebos...", flush=True)
    broad_primary = _run_universe_window(
        panels_obj=panels_obj, universe=broad_cols, spy_df_full=spy_df_full,
        trend_on_map=trend_on_map, start_date=PRIMARY_START, end_date=OOS_END, run_placebos=True,
    )
    ckpt1 = REPO / "data/factor_mining/us/beta_trend_ckpt_1.json"
    ckpt1.write_text(json.dumps(broad_primary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  saved {ckpt1}", flush=True)
    gc.collect()

    print("2/3 Running live bStock 88-symbol parity 2018-2026H1...", flush=True)
    bstock_parity = _run_universe_window(
        panels_obj=panels_obj, universe=active_tradable, spy_df_full=spy_df_full,
        trend_on_map=trend_on_map, start_date=PRIMARY_START, end_date=OOS_END, run_placebos=False,
    )
    ckpt2 = REPO / "data/factor_mining/us/beta_trend_ckpt_2.json"
    ckpt2.write_text(json.dumps(bstock_parity, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  saved {ckpt2}", flush=True)
    gc.collect()

    print("3/3 Running extended 13.4y us_broad stress window 2013-2026H1...", flush=True)
    broad_extended = _run_universe_window(
        panels_obj=panels_obj, universe=broad_cols, spy_df_full=spy_df_full,
        trend_on_map=trend_on_map, start_date=EXTENDED_START, end_date=OOS_END, run_placebos=False,
    )
    ckpt3 = REPO / "data/factor_mining/us/beta_trend_ckpt_3.json"
    ckpt3.write_text(json.dumps(broad_extended, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  saved {ckpt3}", flush=True)

    ba = broad_primary["arms"]
    sp = broad_primary["subperiods"]
    bp = broad_primary["paired"]
    pl = broad_primary["placebos"]

    h1_v, h1_g = _classify_primary(
        cand=ba["H1_LONG100_TREND210"], live=ba["LIVE_EXACT"],
        spy_bh=ba["SPY_BH"], spy_trend=ba["SPY_TREND210"],
        paired=bp["h1_vs_live_exact"],
        sub_2018_2021_c=float(sp["2018-2021"]["H1_LONG100_TREND210"]["ret"]),
        sub_2018_2021_l=float(sp["2018-2021"]["LIVE_EXACT"]["ret"]),
        sub_2022_2026_c=float(sp["2022-2026H1"]["H1_LONG100_TREND210"]["ret"]),
        sub_2022_2026_l=float(sp["2022-2026H1"]["LIVE_EXACT"]["ret"]),
        timing_placebo_p=float(pl["random_timing_h1"]["p_value"]),
    )
    h2_v, h2_g = _classify_primary(
        cand=ba["H2_NETLONG_70_30_TREND210"], live=ba["LIVE_EXACT"],
        spy_bh=ba["SPY_BH"], spy_trend=ba["SPY_TREND210"],
        paired=bp["h2_vs_live_exact"],
        sub_2018_2021_c=float(sp["2018-2021"]["H2_NETLONG_70_30_TREND210"]["ret"]),
        sub_2018_2021_l=float(sp["2018-2021"]["LIVE_EXACT"]["ret"]),
        sub_2022_2026_c=float(sp["2022-2026H1"]["H2_NETLONG_70_30_TREND210"]["ret"]),
        sub_2022_2026_l=float(sp["2022-2026H1"]["LIVE_EXACT"]["ret"]),
        timing_placebo_p=float(pl["random_timing_h2"]["p_value"]),
    )

    return {
        "track": "fq_us",
        "broad_primary_2018_2026h1": broad_primary,
        "bstock_parity_2018_2026h1": bstock_parity,
        "broad_extended_2013_2026h1": broad_extended,
        "trials": {
            "h1_long100_trend210": {
                "idea_id": "fq-us-mom-long100-trend210-vs-live-v1",
                "gates": h1_g,
                "verdict": h1_v,
            },
            "h2_netlong_70_30_trend210": {
                "idea_id": "fq-us-mom-70-30-trend210-vs-live-v1",
                "gates": h2_g,
                "verdict": h2_v,
            },
        },
    }


def append_to_ledger(payload: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    bp = payload["broad_primary_2018_2026h1"]
    live = bp["arms"]["LIVE_EXACT"]
    specs = [
        ("h1_long100_trend210", "H1_LONG100_TREND210", "h1_vs_live_exact", bp["placebos"]["random_timing_h1"]["p_value"]),
        ("h2_netlong_70_30_trend210", "H2_NETLONG_70_30_TREND210", "h2_vs_live_exact", bp["placebos"]["random_timing_h2"]["p_value"]),
    ]
    for tkey, akey, pkey, pp in specs:
        tr = payload["trials"][tkey]
        arm = bp["arms"][akey]
        paired = bp["paired"][pkey]
        dedupe_key = f"fq_us:{tr['idea_id']}:{prereg_sha[:12]}"
        metrics = {
            "broad_live_ret": round(float(live["total_return"]), 6),
            "broad_cand_ret": round(float(arm["total_return"]), 6),
            "broad_live_sharpe": round(float(live["sharpe"]), 4),
            "broad_cand_sharpe": round(float(arm["sharpe"]), 4),
            "broad_cand_calmar": round(float(arm["calmar"]), 4),
            "broad_cand_max_drawdown": round(float(arm["max_drawdown"]), 6),
            "spy_bh_max_drawdown": round(float(bp["arms"]["SPY_BH"]["max_drawdown"]), 6),
            "paired_mean_diff_bps": paired.get("mean_diff_bps"),
            "paired_z_week": paired.get("z_week"),
            "timing_placebo_p": pp,
            "beats_spy_trend210": tr["gates"]["beats_spy_trend210"],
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


def _fmt_table(sec: dict[str, Any], order: list[str]) -> list[str]:
    lines = [
        "| Arm | Total Ret | CAGR | Ann Vol | Sharpe | MaxDD | Calmar | Avg Turn |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in order:
        m = sec["arms"][name]
        lines.append(
            f"| `{name}` | {m['total_return']*100:+.2f}% | {m.get('cagr', 0)*100:+.2f}% | "
            f"{m.get('ann_vol', 0)*100:.2f}% | {m['sharpe']:.3f} | {m['max_drawdown']*100:.2f}% | "
            f"{m.get('calmar', 0):.3f} | {m.get('avg_turnover', 0):.3f} |"
        )
    return lines


def write_report(payload: dict[str, Any], prereg_sha: str, path: Path) -> None:
    bp = payload["broad_primary_2018_2026h1"]
    bs = payload["bstock_parity_2018_2026h1"]
    bx = payload["broad_extended_2013_2026h1"]
    t1 = payload["trials"]["h1_long100_trend210"]
    t2 = payload["trials"]["h2_netlong_70_30_trend210"]
    order = [
        "LIVE_EXACT", "LIVE_NO_DD", "H1_LONG100_TREND210", "H1_LONG100_TREND210_DD",
        "H2_NETLONG_70_30_TREND210", "LONG100_UNGATED", "MOM_130_30_TREND210",
        "SPY_TREND210", "SPY_BH",
    ]

    lines = [
        "# US Trend-Gated Net-Long Momentum vs Live Baseline `mom_ls_invvol_v1` (S1 Report)",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-19-fq-us-beta-trend-s1-prereg.md` (`SHA-256: {prereg_sha}`)",
        f"- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader 1.222.0 + QuantStats, `next_open`, 5bp/3bp, `cash_rate=0%`, `holdout 2026-06-18+` **SEALED**)",
        f"- **Verdicts (Decision Gate = `us_broad` 2018–2026H1)**:",
        f"  - `H1_LONG100_TREND210` (`K=48`): **`{t1['verdict']}`** — gates: `{t1['gates']}`",
        f"  - `H2_NETLONG_70_30_TREND210` (`K=49`): **`{t2['verdict']}`** — gates: `{t2['gates']}`",
        "",
        f"## 1. Primary Decision Gate: Low-Survivorship S&P 500 Broad (`{bp['universe_size']}` syms, `{bp['window'][0]}..{bp['window'][1]}`, trend-on `{bp['trend_on_ratio']*100:.1f}%`)",
        "",
        *_fmt_table(bp, order),
        "",
        f"- Paired `H1` vs `LIVE_EXACT`: `{bp['paired']['h1_vs_live_exact']['mean_diff_bps']:+.2f} bps/d (z={bp['paired']['h1_vs_live_exact']['z_week']:+.2f})` | vs `SPY_TREND210`: `{bp['paired']['h1_vs_spy_trend210']['mean_diff_bps']:+.2f} bps/d (z={bp['paired']['h1_vs_spy_trend210']['z_week']:+.2f})`",
        f"- Paired `H2` vs `LIVE_EXACT`: `{bp['paired']['h2_vs_live_exact']['mean_diff_bps']:+.2f} bps/d (z={bp['paired']['h2_vs_live_exact']['z_week']:+.2f})` | vs `SPY_TREND210`: `{bp['paired']['h2_vs_spy_trend210']['mean_diff_bps']:+.2f} bps/d (z={bp['paired']['h2_vs_spy_trend210']['z_week']:+.2f})`",
        f"- Placebos (`N=20`): random-timing `H1` med SR `{bp['placebos']['random_timing_h1']['median_sharpe']:.3f}` (`p={bp['placebos']['random_timing_h1']['p_value']}`), `H2` med SR `{bp['placebos']['random_timing_h2']['median_sharpe']:.3f}` (`p={bp['placebos']['random_timing_h2']['p_value']}`), random-stock `H1` med SR `{bp['placebos']['random_stock_h1']['median_sharpe']:.3f}` (`p={bp['placebos']['random_stock_h1']['p_value']}`)",
        "",
        f"## 2. Live bStock Parity (`{bs['universe_size']}` syms, `{bs['window'][0]}..{bs['window'][1]}` — survivor bias disclosed)",
        "",
        *_fmt_table(bs, order),
        "",
        f"## 3. Extended 13.4-Year Multi-Cycle Stress Test (`us_broad`, `{bx['window'][0]}..{bx['window'][1]}`, trend-on `{bx['trend_on_ratio']*100:.1f}%`)",
        "",
        *_fmt_table(bx, order),
        "",
        "### Extended Sub-Periods (`us_broad`: Return / Sharpe / MaxDD)",
        "",
        "| Arm | `2013-2017` | `2018-2021` | `2022-2026H1` |",
        "|---|---|---|---|",
    ]
    for name in ("LIVE_EXACT", "H1_LONG100_TREND210", "H2_NETLONG_70_30_TREND210", "LONG100_UNGATED", "SPY_TREND210", "SPY_BH"):
        row_cells = []
        for sp_k in ("2013-2017", "2018-2021", "2022-2026H1"):
            d = bx["subperiods"][sp_k][name]
            row_cells.append(f"{d['ret']*100:+.2f}% / {d['sharpe']:.2f} / {d['dd']*100:.1f}%")
        lines.append(f"| `{name}` | " + " | ".join(row_cells) + " |")
    lines.append("")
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

    bp = res["broad_primary_2018_2026h1"]["arms"]
    for name in ("LIVE_EXACT", "H1_LONG100_TREND210", "H2_NETLONG_70_30_TREND210", "SPY_TREND210", "SPY_BH"):
        m = bp[name]
        print(f"[broad 18-26] {name:26s}: ret={m['total_return']*100:+7.2f}% sr={m['sharpe']:+.3f} dd={m['max_drawdown']*100:6.2f}% cal={m['calmar']:.3f}")
    print(f"VERDICTS: H1={res['trials']['h1_long100_trend210']['verdict']} | H2={res['trials']['h2_netlong_70_30_trend210']['verdict']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
