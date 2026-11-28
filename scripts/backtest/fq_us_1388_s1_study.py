"""Frozen fq_us S1 study for 1,388 YAML audit winners (K=16 DRvol0_VS, K=17 -BBM, K=18 ClosedLoop).

Strictly bound to frozen pre-registration:
  docs/research/2026-11-28-fq-us-1388-winners-s1-prereg.md
  PREREG_SHA256 = 0e38dad7a43f2a5da1197b67e0d59d75af320c8779ba23e6ef0637ad6e847131

All portfolio backtests execute strictly through ``scripts/backtest/nt_engine.py``
(NautilusTrader 1.222.0 + QuantStats 0.0.86) with ``execution="next_open"``,
``commission=0.0010``, and ``CarryConfig(market="us", us_short_borrow_annual=0.005,
us_margin_finance_annual=0.05)``.
"""

from __future__ import annotations

import argparse
import atexit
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
    fq_us_1388_train_screen as ts,
    fq_us_momentum_study as s1,
    fq_us_stop_exit_study as stop_exit,
    fq_us_volscale_study as vs,
    incremental_filter,
    nt_engine,
)
from scripts.factor_mining.quant_targets import _capped_invvol

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-11-28-fq-us-1388-winners-s1-prereg.md"
PREREG_SHA256 = "0e38dad7a43f2a5da1197b67e0d59d75af320c8779ba23e6ef0637ad6e847131"
LEDGER = REPO / "data/evolution/ledger.jsonl"
RUN_DIR = Path("/Volumes/homes/liz/nofx_data/backtest_runs/2026-11-28-fq-us-1388-s1")

K_DRVOL0 = 16
K_NEGBBM = 17
K_CLOSEDLOOP = 18

PLACEBO_N_D3 = 40
PLACEBO_N_D2 = 100
SEED_D3 = 2026112801
SEED_D2 = 2026112802

INITIAL_CAPITAL = 100_000.0
COMMISSION = 0.0010
SLIPPAGE = 0.0
US_CARRY = nt_engine.CarryConfig(
    market="us",
    us_short_borrow_annual=0.005,
    us_margin_finance_annual=0.05,
)

PRIMARY_ARMS = ("B_S20", "VS_S20", "H1_DRvol0_VS", "H2_negBBM_S20", "H3_ClosedLoop_S20")
DIAG_ARMS = ("H1_diag_DRvol0_B", "H2_diag_negBBM_VS", "H2_diag_MomBBM_VS")
ALL_ARMS = PRIMARY_ARMS + DIAG_ARMS


def verify_prereg(prereg_path: Path = PREREG, expected_sha: str = PREREG_SHA256) -> bytes:
    """Verify frozen preregistration SHA-256 matches hardcoded digest."""
    raw = prereg_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != expected_sha:
        raise ValueError(f"Preregistration SHA-256 mismatch: {digest} != {expected_sha}")
    return raw


def _build_arm_targets_for_dataset(
    frames: dict[str, pd.DataFrame],
    universe: list[str],
    calendar: pd.DatetimeIndex,
) -> dict[str, Any]:
    """Build strictly causal target DataFrames and placebo building blocks for all frozen arms."""
    feats = s1.build_features(frames, universe, calendar)
    sessions, base_decs = s1.rebalance_schedule(feats, calendar)
    rebal_dates = [pd.Timestamp(d["date"]) for d in base_decs]
    close_df = feats["close"]

    sig_mom = feats["signal"]
    sig_neg_bbm, _ = ts.compute_bbm_signals(close_df, window=21, delta=0.13, min_obs=15)
    sig_mom_bbm = ts.build_cross_sectional_rank_blend(sig_mom, sig_neg_bbm, feats["eligible"])

    tgt_b, metas_b = ts.build_cs_targets(sig_mom, feats, rebal_dates, weight_mode="invvol", scale_mode=None)
    tgt_vs, _ = ts.build_cs_targets(sig_mom, feats, rebal_dates, weight_mode="invvol", scale_mode="volscale_126")
    tgt_dr_vs, _ = ts.build_cs_targets(sig_mom, feats, rebal_dates, weight_mode="drvol0", scale_mode="volscale_126")
    tgt_dr_b, _ = ts.build_cs_targets(sig_mom, feats, rebal_dates, weight_mode="drvol0", scale_mode=None)
    tgt_bbm_s20, _ = ts.build_cs_targets(sig_neg_bbm, feats, rebal_dates, weight_mode="invvol", scale_mode=None)
    tgt_bbm_vs, _ = ts.build_cs_targets(sig_neg_bbm, feats, rebal_dates, weight_mode="invvol", scale_mode="volscale_126")
    tgt_mom_bbm_vs, _ = ts.build_cs_targets(sig_mom_bbm, feats, rebal_dates, weight_mode="invvol", scale_mode="volscale_126")
    tgt_cl, _ = ts.build_cs_targets(sig_mom, feats, rebal_dates, weight_mode="invvol", scale_mode="closed_loop_126")

    # Extract causal scale sequences & eligible snapshots for exact matched placebos
    decs_b: list[dict[str, Any]] = []
    for d, m in zip(rebal_dates, metas_b, strict=True):
        if not m["longs"] or not m["shorts"]:
            decs_b.append({"date": str(d.date()), "long": {}, "short": {}})
            continue
        vol = feats["volatility"].loc[d, sorted(set(m["longs"] + m["shorts"]))]
        lw = _capped_invvol(vol.loc[m["longs"]], 0.5, 0.10)
        sw = -_capped_invvol(vol.loc[m["shorts"]], 0.5, 0.10)
        decs_b.append(
            {
                "date": str(d.date()),
                "long": {str(k): round(float(v) * 2.0, 6) for k, v in lw.items()},
                "short": {str(k): round(float(v) * 2.0, 6) for k, v in sw.items()},
            }
        )
    active_decs = [d for d in decs_b if d["long"] or d["short"]]
    close_sub = close_df.loc[pd.Timestamp(active_decs[0]["date"]) : pd.Timestamp(active_decs[-1]["date"])]
    u_rets = vs.unscaled_returns(close_sub, active_decs)
    vs_scales = ts.compute_exposure_scales_from_unscaled(u_rets, "volscale_126")
    cl_scales = ts.compute_exposure_scales_from_unscaled(u_rets, "closed_loop_126")

    # Pre-cache per-rebalance eligible + volatility maps for fast K=17 score-permutation placebo
    rebal_snap: list[dict[str, Any]] = []
    for d, m in zip(rebal_dates, metas_b, strict=True):
        elig_bbm_mask = feats["eligible"].loc[d] & sig_neg_bbm.loc[d].notna()
        elig_bbm = [str(s) for s in elig_bbm_mask.index[elig_bbm_mask]]
        vol_bbm = {str(s): float(feats["volatility"].loc[d, s]) for s in elig_bbm}
        d_str = str(d.date())
        rebal_snap.append(
            {
                "date": d_str,
                "longs_mom": list(m["longs"]),
                "shorts_mom": list(m["shorts"]),
                "vs_scale": float(vs_scales.get(d_str, 1.0)),
                "cl_scale": float(cl_scales.get(d_str, 1.0)),
                "elig_bbm": elig_bbm,
                "vol_bbm": vol_bbm,
            }
        )

    return {
        "s_start": pd.Timestamp(sessions[0]),
        "s_end": pd.Timestamp(sessions[-1]),
        "rebal_dates": rebal_dates,
        "targets": {
            "B_S20": tgt_b,
            "VS_S20": tgt_vs,
            "H1_DRvol0_VS": tgt_dr_vs,
            "H1_diag_DRvol0_B": tgt_dr_b,
            "H2_negBBM_S20": tgt_bbm_s20,
            "H2_diag_negBBM_VS": tgt_bbm_vs,
            "H2_diag_MomBBM_VS": tgt_mom_bbm_vs,
            "H3_ClosedLoop_S20": tgt_cl,
        },
        "rebal_snap": rebal_snap,
    }


def make_placebo_targets(
    kind: str,
    rebal_snap: list[dict[str, Any]],
    tgt_b: pd.DataFrame,
    rng: np.random.Generator,
) -> pd.DataFrame:
    """Generate one matched placebo target DataFrame for K=16, K=17, or K=18."""
    rows: dict[pd.Timestamp, dict[str, float]] = {}
    if kind == "K16_dirichlet":
        for snap in rebal_snap:
            ts_utc = pd.Timestamp(snap["date"], tz="UTC")
            longs, shorts, k_vs = snap["longs_mom"], snap["shorts_mom"], snap["vs_scale"]
            if not longs or not shorts:
                rows[ts_utc] = {}
                continue
            wl = ts.project_simplex_capped(rng.dirichlet(np.ones(len(longs))), target_sum=0.5, max_w=0.10)
            ws = ts.project_simplex_capped(rng.dirichlet(np.ones(len(shorts))), target_sum=0.5, max_w=0.10)
            row = {s: round(float(w) * k_vs, 6) for s, w in zip(longs, wl)}
            for s, w in zip(shorts, ws):
                row[s] = round(-float(w) * k_vs, 6)
            rows[ts_utc] = row
    elif kind == "K17_perm_bbm":
        for snap in rebal_snap:
            ts_utc = pd.Timestamp(snap["date"], tz="UTC")
            elig = snap["elig_bbm"]
            if len(elig) < s1.PARAMS["min_eligible"]:
                rows[ts_utc] = {}
                continue
            perm = [elig[int(i)] for i in rng.permutation(len(elig))]
            n = max(1, math.floor(0.2 * len(perm)))
            longs, shorts = perm[-n:], perm[:n]
            vol_map = snap["vol_bbm"]
            lw = _capped_invvol(pd.Series({s: vol_map[s] for s in longs}), 0.5, 0.10)
            sw = -_capped_invvol(pd.Series({s: vol_map[s] for s in shorts}), 0.5, 0.10)
            row = {str(s): round(float(v), 6) for s, v in lw.items()}
            for s, v in sw.items():
                row[str(s)] = round(float(v), 6)
            rows[ts_utc] = row
    elif kind == "K18_perm_scale":
        scales = np.array([snap["cl_scale"] for snap in rebal_snap], dtype=float)
        # Keep initial pre-252d (~first 13 rebalances) fixed at 1.0 just like real ClosedLoop, permute active scales
        warm_idx = 13 if len(scales) > 20 else 0
        shuffled = scales.copy()
        shuffled[warm_idx:] = rng.permutation(scales[warm_idx:])
        cols = list(tgt_b.columns)
        mat = tgt_b.to_numpy(dtype=float).copy()
        for r_i in range(min(len(mat), len(shuffled))):
            mat[r_i, :] = np.round(mat[r_i, :] * shuffled[r_i], 6)
        return pd.DataFrame(mat, index=tgt_b.index, columns=cols)
    else:
        raise ValueError(f"Unknown placebo kind: {kind}")

    cols = sorted({s for r in rows.values() for s in r})
    return pd.DataFrame.from_dict(rows, orient="index").reindex(columns=cols, fill_value=0.0).sort_index()


def grade_candidate(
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
    """Frozen S1 grading logic matching fq_us_stop_exit_study.py & preregistration."""
    z_k = float(incremental_filter.z_threshold(k_num))
    d3_mean = float(d3_paired["mean_delta_raw"])
    d3_z = float(d3_paired["z_stat"])
    d3_h1 = float(d3_paired["half1_delta_bps"])
    d3_h2 = float(d3_paired["half2_delta_bps"])
    d3_pct = float(sum(d < d3_mean for d in d3_draws) / len(d3_draws)) if d3_draws else 0.0

    d2_delta_bps = float(d2_paired["mean_delta_bps"])
    d2_mean = float(d2_paired["mean_delta_raw"])
    d2_pct = float(sum(d < d2_mean for d in d2_draws) / len(d2_draws)) if d2_draws else 0.0
    d2_mdd_diff = float(d2_mdd_cand - d2_mdd_base)

    d3_pass = (
        d3_z >= z_k
        and d3_h1 > 0.0
        and d3_h2 > 0.0
        and len(d3_draws) >= min_placebo_n
        and d3_pct >= 0.90
    )
    d2_veto_pass = (d2_delta_bps >= -20.0) and (d2_mdd_diff >= -0.10)
    d2_strong = (d2_delta_bps > 0.0) and (d2_pct >= 0.90)

    if d3_pass and d2_veto_pass and d2_strong:
        verdict, reason = "strong", "d3_and_d2_strong_pass"
    elif d3_pass and d2_veto_pass:
        verdict, reason = "screen_pass", "d3_pass_d2_non_veto"
    elif d3_pass:
        verdict, reason = "fail", "d2_deployability_veto"
    else:
        verdict, reason = "fail", "d3_primary_z_half_or_placebo_fail"

    return {
        "K": k_num,
        "z_k": round(z_k, 4),
        "d3_paired": d3_paired,
        "d3_placebo": {
            "n": len(d3_draws),
            "percentile": round(d3_pct, 4),
            "mean_delta_bps": round(float(np.mean(d3_draws)) * 1e4, 2) if d3_draws else None,
            "p90_delta_bps": round(float(np.quantile(d3_draws, 0.90)) * 1e4, 2) if d3_draws else None,
        },
        "d2_deployability": {
            "pass": d2_veto_pass,
            "d2_delta_bps": round(d2_delta_bps, 2),
            "d2_mdd_cand": round(d2_mdd_cand, 4),
            "d2_mdd_base": round(d2_mdd_base, 4),
            "d2_mdd_diff_pp": round(d2_mdd_diff * 100.0, 2),
        },
        "d2_placebo": {
            "n": len(d2_draws),
            "percentile": round(d2_pct, 4),
            "mean_delta_bps": round(float(np.mean(d2_draws)) * 1e4, 2) if d2_draws else None,
            "p90_delta_bps": round(float(np.quantile(d2_draws, 0.90)) * 1e4, 2) if d2_draws else None,
        },
        "verdict": verdict,
        "verdict_reason": reason,
    }


_S1_CTX: dict[str, Any] = {}


def _close_s1_worker() -> None:
    sess = _S1_CTX.pop("session", None)
    if sess is not None:
        sess.close()


def _init_s1_worker(ctx: dict[str, Any]) -> None:
    global _S1_CTX
    _S1_CTX = dict(ctx)
    _S1_CTX["session"] = stop_exit._make_us_next_open_session(
        ctx["frames"],
        ctx["universe"],
        sessions_start=ctx["s_start"],
        sessions_end=ctx["s_end"],
    )
    atexit.register(_close_s1_worker)


def _run_main_arm_task(task: tuple[str, pd.DataFrame]) -> tuple[str, dict[str, Any], np.ndarray]:
    arm_name, tgt_df = task
    ctx = _S1_CTX
    s20_ov = nt_engine.PortfolioRiskOverlay(long_stop_pct=0.20, short_stop_pct=0.20, horizon=stop_exit.US_HORIZON)
    bt = stop_exit._run_us_nt(
        ctx["session"],
        tgt_df,
        sessions_start=ctx["s_start"],
        sessions_end=ctx["s_end"],
        risk_overlay=s20_ov,
    )
    p_rets = stop_exit.period_returns_from_equity(bt["equity"], ctx["rebal_dates"])
    stop_anat, _ = stop_exit.analyze_stops(bt["fills"], ctx["frames"], ctx["rebal_dates"], ctx["cal_dates"])
    return arm_name, stop_exit._summarize_bt(bt, stop_anat), p_rets


def _run_placebo_task(task: tuple[str, int, int]) -> tuple[str, int, float]:
    kind, draw_idx, seed = task
    ctx = _S1_CTX
    rng = np.random.default_rng(seed + draw_idx)
    tgt_p = make_placebo_targets(kind, ctx["rebal_snap"], ctx["tgt_b"], rng)
    s20_ov = nt_engine.PortfolioRiskOverlay(long_stop_pct=0.20, short_stop_pct=0.20, horizon=stop_exit.US_HORIZON)
    bt = stop_exit._run_us_nt(
        ctx["session"],
        tgt_p,
        sessions_start=ctx["s_start"],
        sessions_end=ctx["s_end"],
        risk_overlay=s20_ov,
        compute_full_metrics=False,
    )
    p_rets = stop_exit.period_returns_from_equity(bt["equity"], ctx["rebal_dates"])
    delta_raw = float((p_rets - ctx["base_p"]).mean())
    return kind, draw_idx, delta_raw


def _eval_dataset(name: str, *, workers: int = 4) -> dict[str, Any]:
    ds = vs.load_dataset(name)
    frames, calendar = ds["frames"], ds["calendar"]
    universe = [s for s in ds["requested"] if s in frames]

    built = _build_arm_targets_for_dataset(frames, universe, calendar)
    s_start: pd.Timestamp = built["s_start"]
    s_end: pd.Timestamp = built["s_end"]
    rebal_dates: list[pd.Timestamp] = built["rebal_dates"]
    cal_dates = [pd.Timestamp(d).date() for d in calendar]

    s_iso = (s_start - dt.timedelta(days=5)).strftime("%Y-%m-%d")
    e_iso = s_end.strftime("%Y-%m-%d")
    trimmed_frames = {s: frames[s].loc[s_iso:e_iso] for s in universe if s in frames and not frames[s].loc[s_iso:e_iso].empty}

    ctx = {
        "frames": trimmed_frames,
        "universe": universe,
        "s_start": s_start,
        "s_end": s_end,
        "rebal_dates": rebal_dates,
        "cal_dates": cal_dates,
    }
    tasks = [(arm, built["targets"][arm]) for arm in ALL_ARMS]
    print(f"[fq_us S1] Main arms on {name} ({len(universe)} syms, {len(rebal_dates)-1} periods, workers={workers})...", flush=True)
    raw_out: dict[str, tuple[dict[str, Any], np.ndarray]] = {}
    if workers <= 1:
        _init_s1_worker(ctx)
        try:
            for t in tasks:
                nm, sm, pr = _run_main_arm_task(t)
                raw_out[nm] = (sm, pr)
                print(f"  [{name}] {nm:20s}: Ret={sm['total_return']*100:+6.1f}% Sh={sm['sharpe']:+.3f} MDD={sm['max_drawdown']*100:6.1f}%", flush=True)
        finally:
            _close_s1_worker()
    else:
        with ProcessPoolExecutor(max_workers=workers, initializer=_init_s1_worker, initargs=(ctx,)) as pool:
            futs = {pool.submit(_run_main_arm_task, t): t[0] for t in tasks}
            for f in as_completed(futs):
                nm, sm, pr = f.result()
                raw_out[nm] = (sm, pr)
                print(f"  [{name}] {nm:20s}: Ret={sm['total_return']*100:+6.1f}% Sh={sm['sharpe']:+.3f} MDD={sm['max_drawdown']*100:6.1f}%", flush=True)

    base_p = raw_out["B_S20"][1]
    vs_p = raw_out["VS_S20"][1]
    results: dict[str, Any] = {}
    for arm in ALL_ARMS:
        sm, pr = raw_out[arm]
        entry: dict[str, Any] = {"summary": sm}
        if arm != "B_S20":
            entry["paired_vs_B_S20"] = stop_exit.paired_period_stats(pr, base_p)
        if arm != "VS_S20":
            entry["paired_vs_VS_S20"] = stop_exit.paired_period_stats(pr, vs_p)
        results[arm] = entry

    return {
        "name": name,
        "n_symbols": len(universe),
        "n_periods": len(rebal_dates) - 1,
        "sessions_start": str(s_start.date()),
        "sessions_end": str(s_end.date()),
        "results": results,
        "placebo_meta": {
            "rebal_snap": built["rebal_snap"],
            "tgt_b": built["targets"]["B_S20"],
            "base_p": base_p.tolist(),
        },
    }


def _run_dataset_placebos(
    name: str,
    *,
    placebo_n: int,
    seed: int,
    workers: int,
    ckpt_path: Path,
) -> dict[str, list[float]]:
    ds = vs.load_dataset(name)
    frames, calendar = ds["frames"], ds["calendar"]
    universe = [s for s in ds["requested"] if s in frames]
    built = _build_arm_targets_for_dataset(frames, universe, calendar)
    s_start, s_end = built["s_start"], built["s_end"]
    rebal_dates = built["rebal_dates"]

    s_iso = (s_start - dt.timedelta(days=5)).strftime("%Y-%m-%d")
    e_iso = s_end.strftime("%Y-%m-%d")
    trimmed = {s: frames[s].loc[s_iso:e_iso] for s in universe if s in frames and not frames[s].loc[s_iso:e_iso].empty}

    # Get base_p from B_S20 cleanly inside one quick run or cache
    main_cache = json.loads((RUN_DIR / "main_cache.json").read_text(encoding="utf-8"))
    base_p = np.asarray(main_cache[name]["base_p"], dtype=float)

    ckpt: dict[str, Any] = {}
    if ckpt_path.is_file():
        ckpt = json.loads(ckpt_path.read_text(encoding="utf-8"))
    ds_ckpt: dict[str, dict[str, float]] = ckpt.setdefault(name, {})

    kinds = ("K16_dirichlet", "K17_perm_bbm", "K18_perm_scale")
    todo: list[tuple[str, int, int]] = []
    for k_i, kind in enumerate(kinds):
        k_map = ds_ckpt.setdefault(kind, {})
        for idx in range(placebo_n):
            if str(idx) not in k_map:
                todo.append((kind, idx, seed + k_i * 10000))

    if todo:
        print(f"[fq_us S1] Placebos {name}: {len(todo)} remaining sims (workers={workers})...", flush=True)
        pctx = {
            "frames": trimmed,
            "universe": universe,
            "s_start": s_start,
            "s_end": s_end,
            "rebal_dates": rebal_dates,
            "rebal_snap": built["rebal_snap"],
            "tgt_b": built["targets"]["B_S20"],
            "base_p": base_p,
        }
        done = 0
        if workers <= 1:
            _init_s1_worker(pctx)
            try:
                for t in todo:
                    kind, idx, d_raw = _run_placebo_task(t)
                    ds_ckpt[kind][str(idx)] = d_raw
                    done += 1
                    if done % 20 == 0 or done == len(todo):
                        ckpt_path.write_text(json.dumps(ckpt, indent=2), encoding="utf-8")
                        print(f"  [{name}] placebo progress: {done}/{len(todo)}", flush=True)
            finally:
                _close_s1_worker()
        else:
            with ProcessPoolExecutor(max_workers=workers, initializer=_init_s1_worker, initargs=(pctx,)) as pool:
                futs = {pool.submit(_run_placebo_task, t): t for t in todo}
                for f in as_completed(futs):
                    kind, idx, d_raw = f.result()
                    ds_ckpt[kind][str(idx)] = d_raw
                    done += 1
                    if done % 20 == 0 or done == len(todo):
                        tmp = ckpt_path.with_suffix(".tmp")
                        tmp.write_text(json.dumps(ckpt, indent=2), encoding="utf-8")
                        tmp.replace(ckpt_path)
                        print(f"  [{name}] placebo progress: {done}/{len(todo)}", flush=True)

    return {
        kind: [float(ds_ckpt[kind][str(i)]) for i in range(placebo_n)]
        for kind in kinds
    }


def _save_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def run_study(*, stage: str = "all", workers_d3: int = 4, workers_d2: int = 6, write_ledger: bool = False) -> dict[str, Any]:
    """Run staged frozen S1 evaluation and optionally append K=16, 17, 18 ledger rows."""
    verify_prereg()
    input_hashes = vs.guard_hashes(("D1", "D2", "D3"), allow_input_drift=False)[0]
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    main_cache_path = RUN_DIR / "main_cache.json"
    ckpt_path = RUN_DIR / "placebo_ckpt.json"

    cache: dict[str, Any] = (
        json.loads(main_cache_path.read_text(encoding="utf-8"))
        if main_cache_path.is_file()
        else {"prereg_sha256": PREREG_SHA256, "engine": f"nautilus_trader {nt_engine.nt_version()}", "input_hashes": input_hashes}
    )
    if cache.get("prereg_sha256") != PREREG_SHA256:
        raise RuntimeError("Main cache prereg_sha256 mismatch")

    if stage in ("all", "main-d3"):
        d3 = _eval_dataset("D3", workers=workers_d3)
        cache["D3"] = {
            "name": d3["name"],
            "n_symbols": d3["n_symbols"],
            "n_periods": d3["n_periods"],
            "sessions_start": d3["sessions_start"],
            "sessions_end": d3["sessions_end"],
            "results": d3["results"],
            "base_p": d3["placebo_meta"]["base_p"],
        }
        _save_json(main_cache_path, cache)
        gc.collect()
        if stage == "main-d3":
            return cache

    if stage in ("all", "main-d2"):
        d2 = _eval_dataset("D2", workers=workers_d2)
        cache["D2"] = {
            "name": d2["name"],
            "n_symbols": d2["n_symbols"],
            "n_periods": d2["n_periods"],
            "sessions_start": d2["sessions_start"],
            "sessions_end": d2["sessions_end"],
            "results": d2["results"],
            "base_p": d2["placebo_meta"]["base_p"],
        }
        _save_json(main_cache_path, cache)
        gc.collect()
        if stage == "main-d2":
            return cache

    if stage in ("all", "main-d1"):
        d1 = _eval_dataset("D1", workers=workers_d3)
        cache["D1"] = {
            "name": d1["name"],
            "n_symbols": d1["n_symbols"],
            "n_periods": d1["n_periods"],
            "sessions_start": d1["sessions_start"],
            "sessions_end": d1["sessions_end"],
            "results": d1["results"],
        }
        _save_json(main_cache_path, cache)
        gc.collect()
        if stage == "main-d1":
            return cache

    if stage in ("all", "placebo-d2"):
        _run_dataset_placebos("D2", placebo_n=PLACEBO_N_D2, seed=SEED_D2, workers=workers_d2, ckpt_path=ckpt_path)
        gc.collect()
        if stage == "placebo-d2":
            return {"status": "placebo-d2-done"}

    if stage in ("all", "placebo-d3"):
        _run_dataset_placebos("D3", placebo_n=PLACEBO_N_D3, seed=SEED_D3, workers=workers_d3, ckpt_path=ckpt_path)
        gc.collect()
        if stage == "placebo-d3":
            return {"status": "placebo-d3-done"}

    for ds_k in ("D3", "D2", "D1"):
        if ds_k not in cache:
            raise RuntimeError(f"Missing {ds_k} in {main_cache_path}")
    d3_plac = _run_dataset_placebos("D3", placebo_n=PLACEBO_N_D3, seed=SEED_D3, workers=workers_d3, ckpt_path=ckpt_path)
    d2_plac = _run_dataset_placebos("D2", placebo_n=PLACEBO_N_D2, seed=SEED_D2, workers=workers_d2, ckpt_path=ckpt_path)

    d3_res = cache["D3"]["results"]
    d2_res = cache["D2"]["results"]
    d1_res = cache["D1"]["results"]

    specs = [
        ("H1_DRvol0_VS", "K16_dirichlet", K_DRVOL0, "fq-us-drvol0-vs-v1", "E"),
        ("H2_negBBM_S20", "K17_perm_bbm", K_NEGBBM, "fq-us-negbbm-reversal-v1", "E"),
        ("H3_ClosedLoop_S20", "K18_perm_scale", K_CLOSEDLOOP, "fq-us-closedloop-volctrl-v1", "C"),
    ]
    grades: dict[str, Any] = {}
    for arm, p_kind, k_num, _, _ in specs:
        gr = grade_candidate(
            k_num=k_num,
            d3_paired=d3_res[arm]["paired_vs_B_S20"],
            d3_draws=d3_plac[p_kind],
            min_placebo_n=PLACEBO_N_D3,
            d2_paired=d2_res[arm]["paired_vs_B_S20"],
            d2_mdd_cand=float(d2_res[arm]["summary"]["max_drawdown"]),
            d2_mdd_base=float(d2_res["B_S20"]["summary"]["max_drawdown"]),
            d2_draws=d2_plac[p_kind],
        )
        gr["d3_vs_VS_S20"] = d3_res[arm]["paired_vs_VS_S20"]
        gr["d2_vs_VS_S20"] = d2_res[arm]["paired_vs_VS_S20"]
        grades[arm] = gr

    out = {
        "prereg_path": str(PREREG.relative_to(REPO)),
        "prereg_sha256": PREREG_SHA256,
        "engine": f"nautilus_trader {nt_engine.nt_version()}",
        "execution": "next_open",
        "input_hashes": input_hashes,
        "s1_primary": grades,
        "D3": {k: v for k, v in cache["D3"].items() if k != "base_p"},
        "D2": {k: v for k, v in cache["D2"].items() if k != "base_p"},
        "D1": cache["D1"],
    }
    _save_json(RUN_DIR / "final_s1_report.json", out)

    if write_ledger:
        rows = evolution_ledger.read_rows(LEDGER)
        next_k_val = evolution_ledger.next_k(rows, "fq_us")
        if next_k_val != K_DRVOL0:
            raise RuntimeError(f"Expected next_k={K_DRVOL0} for fq_us, found {next_k_val}")

        for arm, _, k_num, idea_id, c_type in specs:
            gr = grades[arm]

            def _build(k_assigned: int, _prev: list[dict[str, Any]], *, _arm=arm, _exp=k_num, _gr=gr, _idea=idea_id, _ct=c_type) -> dict[str, Any]:
                if k_assigned != _exp:
                    raise RuntimeError(f"Ledger K mismatch: got {k_assigned}, expected {_exp}")
                return {
                    "baseline_version": "mom_ls_invvol_v1+S20",
                    "change_type": _ct,
                    "stage": "S1",
                    "idea_id": _idea,
                    "verdict": _gr["verdict"],
                    "prereg_path": str(PREREG.relative_to(REPO)),
                    "prereg_sha256": PREREG_SHA256,
                    "engine": f"nautilus_trader {nt_engine.nt_version()}",
                    "execution": "next_open",
                    "input_hashes": input_hashes,
                    "z_k": _gr["z_k"],
                    "d3_paired": _gr["d3_paired"],
                    "d3_vs_VS_S20": _gr["d3_vs_VS_S20"],
                    "d3_placebo": _gr["d3_placebo"],
                    "d2_deployability": _gr["d2_deployability"],
                    "d2_vs_VS_S20": _gr["d2_vs_VS_S20"],
                    "d2_placebo": _gr["d2_placebo"],
                    "d3_summary": d3_res[_arm]["summary"],
                    "d2_summary": d2_res[_arm]["summary"],
                    "d1_summary": d1_res[_arm]["summary"],
                    "verdict_reason": _gr["verdict_reason"],
                }

            appended = evolution_ledger.append_event(LEDGER, "fq_us", _build)
            print(f"[ledger] Appended fq_us K={appended['K']} {idea_id} verdict={appended['verdict']}", flush=True)

    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--stage",
        default="all",
        choices=("all", "main-d3", "main-d2", "main-d1", "placebo-d2", "placebo-d3", "finalize"),
    )
    ap.add_argument("--workers-d3", type=int, default=4)
    ap.add_argument("--workers-d2", type=int, default=6)
    ap.add_argument("--write-ledger", action="store_true")
    args = ap.parse_args(argv)
    run_study(stage=args.stage, workers_d3=args.workers_d3, workers_d2=args.workers_d2, write_ledger=args.write_ledger)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
