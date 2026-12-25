"""Pre-registered Scheme 3: Momentum Quality (FIP) + Continuous Portfolio Vol-Target (S1, 2013–2026H1).

Bound to:
  docs/research/2026-12-20-fq-us-fip-voltarget-prereg.md
  PREREG_SHA256 = f3b7ffc6dada93799c57048c67f258e3cf31b8b84e47c08c8d1e360f858c765f

Primary trials (fq_us K = 55, 56, 57):
  - LONG100_FIP_TOP50 (K=55): Top-30% momentum filtered to smoothest 2/3 by FIP ID (exact matched count)
  - LONG100_VOL15     (K=56): LONG100_UNGATED scaled by causal clip(0.15 / realized_vol20, 0.25, 1.00)
  - LONG100_FIP_VOL15 (K=57): Combined FIP + continuous 15% vol target

All backtests execute via scripts/backtest/nt_engine.py (NautilusTrader 1.222.0 + QuantStats).
Placebos run inside isolated worker processes (max_workers=2, max_tasks_per_child=1).
Holdout (2026-06-18+) is strictly sealed.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import datetime as dt
import gc
import hashlib
import json
import math
from pathlib import Path
import pickle
import tempfile
import time
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import (
    cross_asset_tsmom_s1_study as s2,
    evolution_ledger,
    fq_us_beta_trend_s1_study as bt1,
    fq_us_live_vs_qlib_s1_study as lvq,
    fq_us_momentum_study as mom_s1,
    nt_engine,
    p0_qlib_rank_mvo_s1_study as p0,
    us_sue4_walkforward_s1_study as wf,
)
from scripts.factor_mining import qlib_s1_study, quant_targets

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-20-fq-us-fip-voltarget-prereg.md"
PREREG_SHA256 = "f3b7ffc6dada93799c57048c67f258e3cf31b8b84e47c08c8d1e360f858c765f"
RESULTS_JSON = REPO / "docs/research/2026-12-20-fq-us-fip-voltarget-results.json"
REPORT_MD = REPO / "docs/research/2026-12-20-fq-us-fip-voltarget-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

SEED = 20261221
PLACEBO_DRAWS = 20
REBAL_DAYS = 20
VOL_WINDOW = 20
SCALE_MIN = 0.25
SCALE_MAX = 1.00


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _compute_fip_id(close_df: pd.DataFrame, signal_df: pd.DataFrame) -> pd.DataFrame:
    """Da-Gurun-Warachka (2014) Information Discreteness strictly over [t-252 .. t-21]."""
    ret_1d = close_df.pct_change(fill_method=None)
    pos = (ret_1d > 0).astype(float).where(ret_1d.notna())
    neg = (ret_1d < 0).astype(float).where(ret_1d.notna())
    # Exact 12-1m formation window: 231 trading days ending at t-21
    pos_frac = pos.rolling(231, min_periods=180).mean().shift(21)
    neg_frac = neg.rolling(231, min_periods=180).mean().shift(21)
    sign_pret = np.sign(signal_df)
    return sign_pret * (neg_frac - pos_frac)


def _build_fip_targets(
    feats: dict[str, pd.DataFrame],
    fip_id: pd.DataFrame,
    present: list[str],
    rebal_dates: pd.DatetimeIndex,
    *,
    mode: str,  # "long100" | "fip" | "random_fip" | "live"
    rng: np.random.Generator | None = None,
) -> pd.DataFrame:
    rows: dict[pd.Timestamp, dict[str, float]] = {}
    for d in rebal_dates:
        dn = pd.Timestamp(d).tz_localize(None) if pd.Timestamp(d).tzinfo is not None else pd.Timestamp(d)
        ts_utc = pd.Timestamp(dn, tz="UTC")
        if dn not in feats["eligible"].index:
            continue
        dec = mom_s1.decision_at(feats, dn)
        n_elig = int(dec["eligible_count"])
        if n_elig < mom_s1.PARAMS["min_eligible"]:
            rows[ts_utc] = {}
            continue
        n_q = int(dec["quintile_count"])
        if mode == "live":
            vol = pd.Series(dec["volatility"], dtype=float)
            parts = [
                quant_targets._capped_invvol(vol.loc[list(dec["long"])], 0.50, 0.10),
                -quant_targets._capped_invvol(vol.loc[list(dec["short"])], 0.50, 0.10),
            ]
            w = pd.concat(parts)
            rows[ts_utc] = {str(s): float(v) for s, v in w.items() if abs(float(v)) > 1e-12}
            continue

        if mode == "long100":
            longs = list(dec["long"])
        else:
            # Top 30% eligible pool by 12-1m momentum
            sig_row = feats["signal"].loc[dn, list(dec["eligible"])].dropna()
            n_pool = max(n_q, int(math.ceil(0.30 * len(sig_row))))
            pool = list(sig_row.sort_values(ascending=False).index[:n_pool])
            if mode == "fip":
                id_vals = fip_id.loc[dn, pool].replace([np.inf, -np.inf], np.nan)
                # Penalize missing ID lightly so valid smooth names win cleanly
                id_filled = id_vals.fillna(1.0)
                longs = list(id_filled.sort_values(ascending=True).index[:n_q])
            elif mode == "random_fip":
                assert rng is not None
                perm = rng.permutation(len(pool))
                longs = [pool[i] for i in perm[:n_q]]
            else:
                raise ValueError(f"Unknown mode: {mode}")

        vol_all = feats["volatility"].loc[dn, longs]
        w = quant_targets._capped_invvol(vol_all, 1.00, 0.20)
        rows[ts_utc] = {str(s): float(v) for s, v in w.items() if abs(float(v)) > 1e-12}
    return pd.DataFrame.from_dict(rows, orient="index").reindex(columns=present, fill_value=0.0).sort_index()


def _compute_causal_vol_scales(
    base_targets: pd.DataFrame,
    ref_equity: pd.Series,
    oos_dates: pd.DatetimeIndex,
    *,
    target_vol: float,
) -> tuple[pd.Series, list[float]]:
    """Strictly causal trailing 20d portfolio realized vol scaling at each rebalance."""
    eq = s2._norm_equity(ref_equity, oos_dates)
    rets = eq.pct_change().dropna()
    scales: list[float] = []
    idx_list = list(base_targets.index)
    for ts in idx_list:
        dn = pd.Timestamp(ts).tz_convert("UTC").tz_localize(None)
        hist = rets.loc[:dn].tail(VOL_WINDOW)
        if len(hist) < VOL_WINDOW:
            scales.append(1.0)
            continue
        vol_ann = float(hist.std(ddof=1) * np.sqrt(252.0))
        if not np.isfinite(vol_ann) or vol_ann <= 1e-6:
            scales.append(1.0)
        else:
            scales.append(float(np.clip(target_vol / vol_ann, SCALE_MIN, SCALE_MAX)))
    return pd.Series(scales, index=base_targets.index, dtype=float), scales


def _scale_targets(targets: pd.DataFrame, scales: pd.Series) -> pd.DataFrame:
    return targets.mul(scales, axis=0)


def _placebo_worker(args: tuple[str, dict[str, Any]]) -> tuple[str, float, float]:
    pkl_path, task = args
    with open(pkl_path, "rb") as fh:
        bundle = pickle.load(fh)
    setup = {
        "market": "us",
        "horizon": REBAL_DAYS,
        "periods_per_year": 252,
        "risk_overlay": nt_engine.PortfolioRiskOverlay(
            long_stop_pct=0.20,
            short_stop_pct=0.00,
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
    eq = s2._norm_equity(res["equity"], bundle["oos_dates"])
    em = lvq._equity_metrics(eq)
    return task["key"], float(em["sharpe"]), float(em["calmar"])


def _classify(
    *,
    cand: dict[str, Any],
    live: dict[str, Any],
    long100: dict[str, Any],
    paired_live: dict[str, Any],
    placebo_ok: bool,
    subperiods: dict[str, dict[str, Any]],
    arm_name: str,
) -> tuple[str, dict[str, Any]]:
    ret_gt_live = float(cand["total_return"]) > float(live["total_return"])
    sr_gt_live = float(cand["sharpe"]) > float(live["sharpe"])
    cal_gt_live = float(cand["calmar"]) > float(live["calmar"])
    delta = paired_live.get("mean_diff_bps")
    zw = paired_live.get("z_week")
    z_live_ok = delta is not None and float(delta) > 0.0 and zw is not None and float(zw) >= 1.65

    sr_inc_003 = float(cand["sharpe"]) >= float(long100["sharpe"]) + 0.03
    cal_inc_003 = float(cand["calmar"]) >= float(long100["calmar"]) + 0.03
    inc_003 = sr_inc_003 or cal_inc_003
    inc_any = (
        float(cand["sharpe"]) > float(long100["sharpe"])
        or float(cand["calmar"]) > float(long100["calmar"])
        or abs(float(cand["max_drawdown"])) < abs(float(long100["max_drawdown"]))
    )
    pos_subs = sum(1 for k, _, _ in s2.SUB_RANGES if float(subperiods[k][arm_name]["ret"] or 0.0) > 0.0)
    sub_ok = pos_subs == 3

    gates = {
        "beats_live_all": ret_gt_live and sr_gt_live and cal_gt_live and z_live_ok,
        "sr_inc_003_vs_long100": sr_inc_003,
        "cal_inc_003_vs_long100": cal_inc_003,
        "inc_any_vs_long100": inc_any,
        "placebo_ok": placebo_ok,
        "pos_subperiods": pos_subs,
        "subperiod_3_of_3": sub_ok,
    }
    if ret_gt_live and sr_gt_live and cal_gt_live and z_live_ok and inc_003 and placebo_ok and sub_ok:
        return "screen_pass", gates
    if z_live_ok and inc_any:
        return "partial", gates
    return "fail", gates


def run_study(root: Path) -> dict[str, Any]:
    print("1/4 Loading us_broad (541 syms, 2011-11..2026-06, holdout sealed) & computing FIP ID...", flush=True)
    panels_obj, _ = bt1._build_panels_from_2011(root)
    cal = panels_obj.mask.index
    oos_mask = (cal >= pd.Timestamp(s2.EXTENDED_START)) & (cal <= pd.Timestamp(s2.OOS_END))
    oos_dates = cal[oos_mask]
    s0 = int(np.flatnonzero(oos_mask)[0])
    s1 = min(len(cal) - 1, int(np.flatnonzero(oos_mask)[-1]) + 6)
    bt_dates = cal[s0 : s1 + 1]
    rebal_dates = oos_dates[::REBAL_DAYS]

    broad_cols = list(panels_obj.mask.columns)
    feats, present = bt1._prepare_mom_features(panels_obj, broad_cols)
    close_df = panels_obj.fields["close"][present]
    fip_id = _compute_fip_id(close_df, feats["signal"])
    frames = lvq._make_nt_frames(panels_obj, present, bt_dates)

    spy_bh_eq = 100_000.0 * (panels_obj.benchmark_close.reindex(oos_dates) / panels_obj.benchmark_close.reindex(oos_dates).iloc[0])
    spy_bh = lvq._equity_metrics(spy_bh_eq)
    spy_bh.update({"avg_turnover": 0.0, "avg_gross": 1.0, "equity": spy_bh_eq})

    print("2/4 Running base arms (LIVE_EXACT, LIVE_NO_DD, LONG100_UNGATED, LONG100_FIP_TOP50)...", flush=True)
    t_live = _build_fip_targets(feats, fip_id, present, rebal_dates, mode="live")
    t_long = _build_fip_targets(feats, fip_id, present, rebal_dates, mode="long100")
    t_fip = _build_fip_targets(feats, fip_id, present, rebal_dates, mode="fip")

    def _run_l(tgt: pd.DataFrame, *, ls: float = 0.20, ss: float = 0.00, dd: bool = False) -> dict[str, Any]:
        raw = bt1._run_arm_wrapped(
            panels_obj=panels_obj, frames=frames, targets=tgt, oos_dates=oos_dates,
            long_stop_pct=ls, short_stop_pct=ss, drawdown_scale=dd,
        )
        eq = s2._norm_equity(raw["equity"], oos_dates)
        em = lvq._equity_metrics(eq)
        em["avg_turnover"] = raw.get("avg_turnover", 0.0)
        em["avg_gross"] = round(float(tgt.abs().sum(axis=1).mean()), 4)
        em["equity"] = eq
        return em

    live_exact = _run_l(t_live, ls=0.20, ss=0.20, dd=True)
    live_nodd = _run_l(t_live, ls=0.20, ss=0.20, dd=False)
    long_ung = _run_l(t_long)
    long_fip = _run_l(t_fip)

    # Causal continuous vol scaling from each sleeve's own ungated equity
    sc_long_v15, sc_long_list = _compute_causal_vol_scales(t_long, long_ung["equity"], oos_dates, target_vol=0.15)
    sc_fip_v15, sc_fip_list = _compute_causal_vol_scales(t_fip, long_fip["equity"], oos_dates, target_vol=0.15)
    sc_live_v10, sc_live_list = _compute_causal_vol_scales(t_live, live_nodd["equity"], oos_dates, target_vol=0.10)

    print(
        f"  vol-scale averages: LONG100_VOL15={np.mean(sc_long_list):.3f}, "
        f"FIP_VOL15={np.mean(sc_fip_list):.3f}, LIVE_VOL10={np.mean(sc_live_list):.3f}",
        flush=True,
    )
    long_vol15 = _run_l(_scale_targets(t_long, sc_long_v15))
    fip_vol15 = _run_l(_scale_targets(t_fip, sc_fip_v15))
    live_vol10 = _run_l(_scale_targets(t_live, sc_live_v10), ls=0.20, ss=0.20, dd=False)

    print("3/4 Running 40 isolated placebos (20 random-FIP + 20 circular-vol-scale, max_workers=2)...", flush=True)
    tasks: list[dict[str, Any]] = []
    for idx in range(PLACEBO_DRAWS):
        rng_f = np.random.default_rng(SEED + 100 + idx)
        t_rf = _build_fip_targets(feats, fip_id, present, rebal_dates, mode="random_fip", rng=rng_f)
        tasks.append({"key": f"rf_{idx}", "targets": t_rf})

        rng_v = np.random.default_rng(SEED + 200 + idx)
        shift = int(rng_v.integers(1, len(sc_long_list)))
        sc_pl = pd.Series(np.roll(np.asarray(sc_long_list, dtype=float), shift), index=t_long.index)
        tasks.append({"key": f"rv_{idx}", "targets": _scale_targets(t_long, sc_pl)})

    done_sr: dict[str, float] = {}
    done_cal: dict[str, float] = {}
    with tempfile.TemporaryDirectory(prefix="nofx_fip_pl_") as td:
        pkl_path = str(Path(td) / "frames.pkl")
        with open(pkl_path, "wb") as fh:
            pickle.dump({"frames": frames, "oos_dates": oos_dates}, fh, protocol=pickle.HIGHEST_PROTOCOL)
        del panels_obj, frames
        gc.collect()
        with ProcessPoolExecutor(max_workers=2, max_tasks_per_child=1) as ex:
            futs = [ex.submit(_placebo_worker, (pkl_path, tk)) for tk in tasks]
            for i_done, fut in enumerate(as_completed(futs), 1):
                k, sr, cal_v = fut.result()
                done_sr[k] = sr
                done_cal[k] = cal_v
                if i_done % 10 == 0 or i_done == len(tasks):
                    print(f"  placebo progress: {i_done}/{len(tasks)} done", flush=True)

    rf_sr = [done_sr[f"rf_{i}"] for i in range(PLACEBO_DRAWS)]
    rv_sr = [done_sr[f"rv_{i}"] for i in range(PLACEBO_DRAWS)]
    rv_cal = [done_cal[f"rv_{i}"] for i in range(PLACEBO_DRAWS)]

    placebos = {
        "random_fip_20": {
            "draws": PLACEBO_DRAWS,
            "median_sharpe": round(float(np.median(rf_sr)), 4),
            "p_value_fip_sharpe": round(float(sum(1 for s in rf_sr if s >= float(long_fip["sharpe"])) + 1) / (PLACEBO_DRAWS + 1), 4),
        },
        "random_volscale_20": {
            "draws": PLACEBO_DRAWS,
            "median_sharpe": round(float(np.median(rv_sr)), 4),
            "median_calmar": round(float(np.median(rv_cal)), 4),
            "p_value_vol15_sharpe": round(float(sum(1 for s in rv_sr if s >= float(long_vol15["sharpe"])) + 1) / (PLACEBO_DRAWS + 1), 4),
            "p_value_vol15_calmar": round(float(sum(1 for c in rv_cal if c >= float(long_vol15["calmar"])) + 1) / (PLACEBO_DRAWS + 1), 4),
            "p_value_fip_vol15_sharpe": round(float(sum(1 for s in rv_sr if s >= float(fip_vol15["sharpe"])) + 1) / (PLACEBO_DRAWS + 1), 4),
        },
    }

    print("4/4 Computing paired stats, sub-periods & verdicts...", flush=True)
    arms_map = {
        "LIVE_EXACT": live_exact,
        "LIVE_VOL10": live_vol10,
        "LONG100_UNGATED": long_ung,
        "LONG100_FIP_TOP50": long_fip,
        "LONG100_VOL15": long_vol15,
        "LONG100_FIP_VOL15": fip_vol15,
        "SPY_BH": spy_bh,
    }
    subperiods = s2._subperiod_table(arms_map, live_exact["equity"])
    subperiods["2018-2026H1"] = {
        name: {
            "ret": wf._subperiod_metrics(a["equity"], live_exact["equity"], "2018-01-02", "2026-06-08").get("cand_ret"),
            "sharpe": wf._subperiod_metrics(a["equity"], live_exact["equity"], "2018-01-02", "2026-06-08").get("cand_sharpe"),
            "dd": wf._subperiod_metrics(a["equity"], live_exact["equity"], "2018-01-02", "2026-06-08").get("cand_dd"),
        }
        for name, a in arms_map.items()
    }
    paired = {
        "fip_vs_live": qlib_s1_study._weekly_paired_stats(long_fip["equity"], live_exact["equity"]),
        "fip_vs_long100": qlib_s1_study._weekly_paired_stats(long_fip["equity"], long_ung["equity"]),
        "vol15_vs_live": qlib_s1_study._weekly_paired_stats(long_vol15["equity"], live_exact["equity"]),
        "vol15_vs_long100": qlib_s1_study._weekly_paired_stats(long_vol15["equity"], long_ung["equity"]),
        "fip_vol15_vs_live": qlib_s1_study._weekly_paired_stats(fip_vol15["equity"], live_exact["equity"]),
        "fip_vol15_vs_long100": qlib_s1_study._weekly_paired_stats(fip_vol15["equity"], long_ung["equity"]),
        "live_vol10_vs_live": qlib_s1_study._weekly_paired_stats(live_vol10["equity"], live_exact["equity"]),
    }

    v_fip, g_fip = _classify(
        cand=long_fip, live=live_exact, long100=long_ung,
        paired_live=paired["fip_vs_live"],
        placebo_ok=(placebos["random_fip_20"]["p_value_fip_sharpe"] <= 0.10),
        subperiods=subperiods, arm_name="LONG100_FIP_TOP50",
    )
    v_vol, g_vol = _classify(
        cand=long_vol15, live=live_exact, long100=long_ung,
        paired_live=paired["vol15_vs_live"],
        placebo_ok=(min(placebos["random_volscale_20"]["p_value_vol15_sharpe"], placebos["random_volscale_20"]["p_value_vol15_calmar"]) <= 0.10),
        subperiods=subperiods, arm_name="LONG100_VOL15",
    )
    v_cmb, g_cmb = _classify(
        cand=fip_vol15, live=live_exact, long100=long_ung,
        paired_live=paired["fip_vol15_vs_live"],
        placebo_ok=(placebos["random_volscale_20"]["p_value_fip_vol15_sharpe"] <= 0.10),
        subperiods=subperiods, arm_name="LONG100_FIP_VOL15",
    )

    return {
        "track": "fq_us",
        "window": [str(oos_dates[0].date()), str(oos_dates[-1].date())],
        "oos_days": int(len(oos_dates)),
        "us_broad_size": int(len(present)),
        "vol_scale_means": {
            "LONG100_VOL15": round(float(np.mean(sc_long_list)), 4),
            "LONG100_FIP_VOL15": round(float(np.mean(sc_fip_list)), 4),
            "LIVE_VOL10": round(float(np.mean(sc_live_list)), 4),
        },
        "arms": {k: s2._strip_eq(v) for k, v in arms_map.items()},
        "paired": paired,
        "subperiods": subperiods,
        "placebos": placebos,
        "trials": {
            "long100_fip_top50": {"idea_id": "fq-us-long100-fip-top50-v1", "gates": g_fip, "verdict": v_fip},
            "long100_vol15": {"idea_id": "fq-us-long100-cont-vol15-v1", "gates": g_vol, "verdict": v_vol},
            "long100_fip_vol15": {"idea_id": "fq-us-long100-fip-cont-vol15-v1", "gates": g_cmb, "verdict": v_cmb},
        },
    }


def append_to_ledger(payload: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    live = payload["arms"]["LIVE_EXACT"]
    long100 = payload["arms"]["LONG100_UNGATED"]
    specs = [
        ("long100_fip_top50", "LONG100_FIP_TOP50", "fip_vs_live", payload["placebos"]["random_fip_20"]["p_value_fip_sharpe"]),
        ("long100_vol15", "LONG100_VOL15", "vol15_vs_live", min(payload["placebos"]["random_volscale_20"]["p_value_vol15_sharpe"], payload["placebos"]["random_volscale_20"]["p_value_vol15_calmar"])),
        ("long100_fip_vol15", "LONG100_FIP_VOL15", "fip_vol15_vs_live", payload["placebos"]["random_volscale_20"]["p_value_fip_vol15_sharpe"]),
    ]
    for tkey, akey, pkey, pp in specs:
        tr = payload["trials"][tkey]
        arm = payload["arms"][akey]
        paired = payload["paired"][pkey]
        dk = f"fq_us:{tr['idea_id']}:{prereg_sha[:12]}"
        metrics = {
            "live_total_return": round(float(live["total_return"]), 6),
            "long100_sharpe": round(float(long100["sharpe"]), 4),
            "cand_total_return": round(float(arm["total_return"]), 6),
            "cand_sharpe": round(float(arm["sharpe"]), 4),
            "cand_max_drawdown": round(float(arm["max_drawdown"]), 6),
            "cand_calmar": round(float(arm["calmar"]), 4),
            "paired_vs_live_bps": paired.get("mean_diff_bps"),
            "paired_vs_live_z": paired.get("z_week"),
            "placebo_p": pp,
        }

        def _build(_k: int, previous: list[dict[str, Any]], _id=tr["idea_id"], _v=tr["verdict"], _dk=dk, _m=metrics) -> dict[str, Any]:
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
    order = ["LIVE_EXACT", "LIVE_VOL10", "LONG100_UNGATED", "LONG100_FIP_TOP50", "LONG100_VOL15", "LONG100_FIP_VOL15", "SPY_BH"]
    t1 = payload["trials"]["long100_fip_top50"]
    t2 = payload["trials"]["long100_vol15"]
    t3 = payload["trials"]["long100_fip_vol15"]
    arms = payload["arms"]
    paired = payload["paired"]
    pl = payload["placebos"]
    lines = [
        "# Scheme 3: Momentum Quality (FIP) + Continuous Portfolio Vol-Target (S1 Report)",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-20-fq-us-fip-voltarget-prereg.md` (`SHA-256: {prereg_sha}`)",
        f"- **Window**: `{payload['window'][0]} .. {payload['window'][1]}` (`{payload['oos_days']}` trading days, `us_broad` `{payload['us_broad_size']}` syms, `holdout 2026-06-18+` **SEALED**)",
        f"- **Vol-Scale Means**: `{payload['vol_scale_means']}`",
        "",
        "## Verdicts",
        f"- `LONG100_FIP_TOP50` (`K=55`): **`{t1['verdict']}`** — `{t1['gates']}`",
        f"- `LONG100_VOL15` (`K=56`): **`{t2['verdict']}`** — `{t2['gates']}`",
        f"- `LONG100_FIP_VOL15` (`K=57`): **`{t3['verdict']}`** — `{t3['gates']}`",
        "",
        "## 1. Full 13.4-Year Performance",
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
        "## 2. Paired Comparisons & Matched Placebos (`N=20`)",
        f"- `FIP` vs `LIVE_EXACT`: `{paired['fip_vs_live']['mean_diff_bps']:+.2f} bps/d (z={paired['fip_vs_live']['z_week']:+.2f})` | vs `LONG100`: `{paired['fip_vs_long100']['mean_diff_bps']:+.2f} bps/d (z={paired['fip_vs_long100']['z_week']:+.2f})` | `random_fip_20` med SR `{pl['random_fip_20']['median_sharpe']:.3f}` (`p={pl['random_fip_20']['p_value_fip_sharpe']}`)",
        f"- `VOL15` vs `LIVE_EXACT`: `{paired['vol15_vs_live']['mean_diff_bps']:+.2f} bps/d (z={paired['vol15_vs_live']['z_week']:+.2f})` | vs `LONG100`: `{paired['vol15_vs_long100']['mean_diff_bps']:+.2f} bps/d (z={paired['vol15_vs_long100']['z_week']:+.2f})` | `random_volscale_20` med SR `{pl['random_volscale_20']['median_sharpe']:.3f}` (`p_sr={pl['random_volscale_20']['p_value_vol15_sharpe']}, p_cal={pl['random_volscale_20']['p_value_vol15_calmar']}`)",
        f"- `FIP+VOL15` vs `LIVE_EXACT`: `{paired['fip_vol15_vs_live']['mean_diff_bps']:+.2f} bps/d (z={paired['fip_vol15_vs_live']['z_week']:+.2f})` | vs `LONG100`: `{paired['fip_vol15_vs_long100']['mean_diff_bps']:+.2f} bps/d (z={paired['fip_vol15_vs_long100']['z_week']:+.2f})` | `p_vs_rv={pl['random_volscale_20']['p_value_fip_vol15_sharpe']}`",
        f"- `LIVE_VOL10` vs `LIVE_EXACT`: `{paired['live_vol10_vs_live']['mean_diff_bps']:+.2f} bps/d (z={paired['live_vol10_vs_live']['z_week']:+.2f})`",
        "",
        "## 3. Sub-Periods & 2022 Isolation (Return / Sharpe / MaxDD)",
        "",
        "| Arm | `2013-2017` | `2018-2021` | `2022-2026H1` | `2018-2026H1` | `2022 only` |",
        "|---|---|---|---|---|---|",
    ])
    for name in order:
        cells = []
        for sk in ("2013-2017", "2018-2021", "2022-2026H1", "2018-2026H1", "2022_only"):
            d = payload["subperiods"][sk][name]
            cells.append(f"{d['ret']*100:+.2f}% / {d['sharpe']:.2f} / {d['dd']*100:.1f}%")
        lines.append(f"| `{name}` | " + " | ".join(cells) + " |")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(REPO / "data/factor_mining"))
    ap.add_argument("--append-ledger", action="store_true")
    args = ap.parse_args()
    t0 = time.monotonic()
    sha = guard_prereg()
    res = run_study(Path(args.root))
    res["generated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    res["prereg_sha256"] = sha
    res["elapsed_sec"] = round(time.monotonic() - t0, 2)
    RESULTS_JSON.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report(res, sha, REPORT_MD)
    if args.append_ledger:
        written = append_to_ledger(res, sha)
        print("Appended ledger:", [(r.get("track"), r.get("idea_id"), r.get("K"), r.get("verdict")) for r in written])
    for k in ("LIVE_EXACT", "LIVE_VOL10", "LONG100_UNGATED", "LONG100_FIP_TOP50", "LONG100_VOL15", "LONG100_FIP_VOL15", "SPY_BH"):
        m = res["arms"][k]
        print(f"{k:22s}: ret={m['total_return']*100:+7.2f}% cagr={m['cagr']*100:+6.2f}% sr={m['sharpe']:+.3f} dd={m['max_drawdown']*100:6.2f}% cal={m['calmar']:.3f}")
    print(f"VERDICTS: FIP={res['trials']['long100_fip_top50']['verdict']} | VOL15={res['trials']['long100_vol15']['verdict']} | FIP+VOL15={res['trials']['long100_fip_vol15']['verdict']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
