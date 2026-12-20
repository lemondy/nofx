"""Pre-registered P0 S1 study: Qlib LambdaRank + Convex Beta-Neutral L1-Turnover MVO.

Bound to:
  docs/research/2026-12-09-p0-qlib-rank-mvo-prereg.md
  PREREG_SHA256 = caec165f616a7438be1b7360b891d356879a7ec9db2d7cb46962e99c86fe9b53

Hypotheses (9 primary trials across fq_us, fq_crypto, fq_hk):
  H1a: LGBMRanker(objective='lambdarank') vs LinearModel baseline (same stateless invvol)
  H1b: 0.5*z(LinearModel) + 0.5*z(LambdaRank) blend vs LinearModel baseline (same stateless invvol)
  H2:  Convex MVO (cvxpy, Beta-neutral |b^T w|<=0.05, gamma_turn=0.25, lambda_risk=1.0)
       vs stateless Top/Bottom 20% invvol (same LinearModel scores)

All backtests execute exclusively via scripts/backtest/nt_engine.py (NautilusTrader + QuantStats).
Holdout splits remain strictly sealed and untouched.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import tempfile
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
from scripts.factor_mining import convex_mvo, panel, qlib_kernel, qlib_s1_study

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-09-p0-qlib-rank-mvo-prereg.md"
PREREG_SHA256 = "caec165f616a7438be1b7360b891d356879a7ec9db2d7cb46962e99c86fe9b53"
RESULTS_JSON = REPO / "docs/research/2026-12-09-p0-qlib-rank-mvo-results.json"
REPORT_MD = REPO / "docs/research/2026-12-09-p0-qlib-rank-mvo-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

SEED = 20261209
INITIAL_CAPITAL = 100_000.0
COMMISSION = 0.0005
SLIPPAGE = 0.0003
PLACEBO_DRAWS = 20
LAMBDA_RISK = 1.0
GAMMA_TURN = 0.25
BETA_LIMIT = 0.05
MIN_WEIGHT_PRUNE = 0.002


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _market_setup(root: Path, market: str) -> dict[str, Any]:
    if market == "us":
        panels_obj, tradable_mask, _, _, _ = qlib_kernel._build_us_broad_transfer_panels(root)
        eval_mask_df = pd.DataFrame(tradable_mask, index=panels_obj.mask.index, columns=panels_obj.mask.columns)
        active_cols = [c for c in eval_mask_df.columns if bool(eval_mask_df[c].any())]
        return {
            "market": "us",
            "horizon": 5,
            "periods_per_year": 252,
            "panels": panels_obj,
            "eval_mask_df": eval_mask_df[active_cols],
            "active_cols": active_cols,
            "risk_overlay": nt_engine.PortfolioRiskOverlay(
                long_stop_pct=0.0, short_stop_pct=0.20,
                vol_adaptive_stop=False, rolling_exit=False, drawdown_scale=False,
            ),
            "carry": None,
            "min_names": 4,
            "baseline_ver": "qlib-us-linear-h5-stateless-invvol-asym0_20",
        }
    if market == "hk":
        panels_obj = panel.load_panels("hk", root)
        tradable_arr, _ = qlib_kernel._hk_tradable_mask(panels_obj)
        eval_mask_df = pd.DataFrame(tradable_arr, index=panels_obj.mask.index, columns=panels_obj.mask.columns)
        active_cols = [c for c in eval_mask_df.columns if bool(eval_mask_df[c].any())]
        return {
            "market": "hk",
            "horizon": 20,
            "periods_per_year": 252,
            "panels": panels_obj,
            "eval_mask_df": eval_mask_df[active_cols],
            "active_cols": active_cols,
            "risk_overlay": None,
            "carry": None,
            "min_names": 4,
            "baseline_ver": "qlib-hk-linear-h20-stateless-invvol",
        }
    if market == "crypto":
        panels_obj = panel.load_panels("crypto", root, tier="all")
        active_cols = list(panels_obj.mask.columns)
        return {
            "market": "crypto",
            "horizon": 3,
            "periods_per_year": 365,
            "panels": panels_obj,
            "eval_mask_df": panels_obj.mask[active_cols],
            "active_cols": active_cols,
            "risk_overlay": nt_engine.PortfolioRiskOverlay(
                long_stop_pct=0.20, short_stop_pct=0.20,
                vol_adaptive_stop=False, rolling_exit=False, drawdown_scale=False,
            ),
            "carry": ltw._build_crypto_carry(panels_obj),
            "min_names": 15,
            "baseline_ver": "qlib-crypto-linear-h3-stateless-invvol-protected",
        }
    raise ValueError(f"Unsupported market: {market}")


def _build_crypto_protected_invvol(
    panels_obj: panel.Panels,
    scores_df: pd.DataFrame,
    rebal_dates: pd.DatetimeIndex,
) -> pd.DataFrame:
    df, _ = ls_up.build_crypto_backfill_targets(
        panels_obj,
        scores_df,
        list(rebal_dates),
        backfill=False,
    )
    return df


def _build_equity_stateless_invvol(
    scores_df: pd.DataFrame,
    eval_mask_df: pd.DataFrame,
    vol30_df: pd.DataFrame,
    rebal_dates: pd.DatetimeIndex,
    min_names: int,
) -> pd.DataFrame:
    df = ls_up.build_stateless_invvol_targets(
        scores_df,
        eval_mask_df,
        vol30_df,
        rebal_dates,
        quantile=0.20,
        max_topk=10,
        min_names=min_names,
    )
    df.index = pd.DatetimeIndex(df.index).tz_localize("UTC") if df.index.tz is None else df.index
    return df


def _build_mvo_targets(
    *,
    market: str,
    panels_obj: panel.Panels,
    scores_df: pd.DataFrame,
    eval_mask_df: pd.DataFrame,
    vol30_df: pd.DataFrame,
    beta60_df: pd.DataFrame,
    bm_vol_sr: pd.Series,
    rebal_dates: pd.DatetimeIndex,
    min_names: int,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    close = panels_obj.fields["close"][eval_mask_df.columns].where(lambda x: np.isfinite(x) & x.gt(0))
    history = close.notna().cumsum()
    prev_w: dict[str, float] = {}
    rows: dict[pd.Timestamp, dict[str, float]] = {}
    net_betas: list[float] = []
    pos_counts: list[int] = []

    for d in rebal_dates:
        dn = pd.Timestamp(d).tz_localize(None) if pd.Timestamp(d).tzinfo is not None else pd.Timestamp(d)
        if dn not in eval_mask_df.index or dn not in scores_df.index:
            continue
        m_row = eval_mask_df.loc[dn].fillna(False)
        s_row = scores_df.loc[dn]
        v_row = vol30_df.loc[dn]
        b_row = beta60_df.loc[dn]
        elig = [
            str(sym)
            for sym in eval_mask_df.columns
            if bool(m_row.get(sym, False))
            and np.isfinite(s_row.get(sym, np.nan))
            and np.isfinite(v_row.get(sym, np.nan))
            and float(v_row.get(sym, 0.0)) > 0
        ]
        n_total = len(elig)
        if n_total < min_names:
            continue

        can_short = np.ones(n_total, dtype=bool)
        if market == "crypto":
            d_prev = dn - pd.Timedelta(days=7)
            ret7_map: dict[str, float] = {}
            for sym in elig:
                if d_prev in close.index and np.isfinite(close.at[dn, sym]) and np.isfinite(close.at[d_prev, sym]) and float(close.at[d_prev, sym]) > 0:
                    ret7_map[sym] = float(close.at[dn, sym]) / float(close.at[d_prev, sym]) - 1.0
            ret7_thr = float(np.quantile(list(ret7_map.values()), 0.90)) if ret7_map else math.inf
            h_row = history.loc[dn]
            for idx, sym in enumerate(elig):
                if float(h_row.get(sym, 0.0)) < 90 or (sym in ret7_map and ret7_map[sym] >= ret7_thr):
                    can_short[idx] = False

        leg_n = max(1, min(10, int(math.floor(n_total * 0.20)) or 1))
        if leg_n * 2 > n_total:
            leg_n = n_total // 2
        eff_max_w = 0.10
        if leg_n > 0 and leg_n * 0.10 < 0.50:
            eff_max_w = min(0.25, round(0.50 / leg_n, 6))

        bm_v = float(bm_vol_sr.loc[dn]) if (dn in bm_vol_sr.index and np.isfinite(bm_vol_sr.loc[dn])) else float("nan")
        w_map = convex_mvo.solve_convex_ls_weights(
            elig,
            np.asarray([float(s_row[sym]) for sym in elig], dtype=float),
            np.asarray([float(v_row[sym]) for sym in elig], dtype=float),
            np.asarray([float(b_row[sym]) if np.isfinite(b_row.get(sym, np.nan)) else 1.0 for sym in elig], dtype=float),
            bm_v,
            prev_weights=prev_w,
            can_short=can_short,
            long_gross=0.50,
            short_gross=0.50,
            max_name_weight=eff_max_w,
            lambda_risk=LAMBDA_RISK,
            gamma_turn=GAMMA_TURN,
            beta_limit=BETA_LIMIT,
            min_weight_prune=MIN_WEIGHT_PRUNE,
        )
        if w_map:
            prev_w = w_map
            rows[pd.Timestamp(dn, tz="UTC")] = w_map
            pos_counts.append(len(w_map))
            nb = sum(
                w * (float(b_row[sym]) if np.isfinite(b_row.get(sym, np.nan)) else 1.0)
                for sym, w in w_map.items()
            )
            net_betas.append(abs(nb))

    df = pd.DataFrame.from_dict(rows, orient="index").reindex(columns=eval_mask_df.columns, fill_value=0.0).sort_index()
    return df, {
        "rebalances": len(rows),
        "avg_positions": round(float(np.mean(pos_counts)), 2) if pos_counts else 0.0,
        "mean_abs_net_beta": round(float(np.mean(net_betas)), 4) if net_betas else None,
    }


def _run_nt(
    *,
    setup: dict[str, Any],
    frames: dict[str, pd.DataFrame],
    targets: pd.DataFrame,
    val_dates: pd.DatetimeIndex,
) -> dict[str, Any]:
    if setup["market"] == "crypto":
        bt = squeeze._run_nt_with_overlay(
            frames,
            targets,
            eval_start=val_dates[0],
            eval_end=val_dates[-1],
            carry=setup["carry"],
            risk_overlay=setup["risk_overlay"],
        )
        m = bt["metrics"]
        return {
            "total_return": round(float(m.get("total_return", 0.0)), 6),
            "annual_return": round(float(m.get("annual_return", 0.0)), 6),
            "sharpe": round(float(m.get("sharpe", 0.0)), 4),
            "calmar": round(float(m.get("calmar", 0.0)), 4),
            "max_drawdown": round(float(m.get("max_drawdown", 0.0)), 6),
            "fills": int(bt.get("fill_count", m.get("fills", 0))),
            "funding_paid": round(float(bt.get("carry", {}).get("funding_paid", 0.0)), 2),
            "avg_turnover": round(ls_up._compute_turnover(targets), 6),
            "equity": bt["equity"],
        }
    tz_targets = targets.copy()
    tz_targets.index = pd.DatetimeIndex(tz_targets.index).tz_localize("UTC") if tz_targets.index.tz is None else tz_targets.index
    active = [c for c in tz_targets.columns if c in frames and (tz_targets[c].abs() > 0).any()]
    sub_frames = {s: frames[s] for s in active}
    bt = nt_engine.run_portfolio(
        sub_frames,
        tz_targets[active],
        market="equity",
        bar_interval="1d",
        initial_capital=INITIAL_CAPITAL,
        execution="next_open",
        commission=COMMISSION,
        slippage=SLIPPAGE,
        leverage=1.0,
        risk_overlay=setup["risk_overlay"],
        periods_per_year=setup["periods_per_year"],
    )
    m = bt["metrics"]
    return {
        "total_return": round(float(m.get("total_return", 0.0)), 6),
        "annual_return": round(float(m.get("annual_return", 0.0)), 6),
        "sharpe": round(float(m.get("sharpe", 0.0)), 4),
        "calmar": round(float(m.get("calmar", 0.0)), 4),
        "max_drawdown": round(float(m.get("max_drawdown", 0.0)), 6),
        "fills": int(m.get("fills", 0)),
        "avg_turnover": round(ls_up._compute_turnover(tz_targets), 6),
        "equity": bt["equity"],
    }


def _random_scores_df(template: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    arr = rng.normal(size=template.shape)
    return pd.DataFrame(arr, index=template.index, columns=template.columns)


def _classify_p0(
    *,
    paired: dict[str, Any],
    cand_m: dict[str, Any],
    base_m: dict[str, Any],
    placebo_p: float | None,
    ic_summary: dict[str, Any] | None = None,
    market: str = "",
) -> str:
    if ic_summary is not None:
        ic_neut = float((ic_summary.get("val_neutral") or {}).get("rank_ic") or 0.0)
        if ic_neut <= 0.0:
            return "fail"
        if market == "us":
            ic_trad = float((ic_summary.get("val_tradable") or {}).get("rank_ic") or 0.0)
            if ic_trad <= 0.0:
                return "partial" if float(paired.get("mean_diff_bps") or 0.0) > 0 else "fail"

    delta = paired.get("mean_diff_bps")
    z_week = paired.get("z_week")
    cand_sr = float(cand_m["sharpe"])
    base_sr = float(base_m["sharpe"])
    cand_dd = abs(float(cand_m["max_drawdown"]))
    base_dd = abs(float(base_m["max_drawdown"]))

    if delta is None or float(delta) <= 0.0 or cand_sr <= base_sr:
        if ic_summary is not None:
            ic_neut = float((ic_summary.get("val_neutral") or {}).get("rank_ic") or 0.0)
            # Note: strictly requires paired NT delta > 0 & sharpe > base per prereg, unless IC helps
            return "fail"
        return "fail"

    dd_ok = cand_dd <= 0.25 or cand_dd <= base_dd
    z_ok = z_week is not None and float(z_week) >= 1.65
    placebo_ok = True if placebo_p is None else (placebo_p <= 0.10)
    if z_ok and dd_ok and placebo_ok:
        return "screen_pass"
    return "partial"


def run_market_p0(root: Path, market: str, *, placebos: int = PLACEBO_DRAWS) -> dict[str, Any]:
    setup = _market_setup(root, market)
    panels_obj: panel.Panels = setup["panels"]
    h = int(setup["horizon"])
    active_cols: list[str] = setup["active_cols"]
    eval_mask_df: pd.DataFrame = setup["eval_mask_df"]

    splits = panel.make_splits(panels_obj.mask.index, h, panels_obj.windows)
    val_mask = splits["val"].to_numpy(dtype=bool)
    val_dates = panels_obj.mask.index[val_mask]
    val_start = int(np.flatnonzero(val_mask)[0])
    val_end = int(np.flatnonzero(val_mask)[-1])
    bt_end = min(len(panels_obj.mask.index) - 1, val_end + h + 1)
    bt_dates = panels_obj.mask.index[val_start : bt_end + 1]
    rebal_dates = val_dates[::h]

    with tempfile.TemporaryDirectory(prefix=f"nofx_p0_{market}_") as tmpdir:
        npz_path = Path(tmpdir) / f"{market}_scores.npz"
        q_out = qlib_kernel.run_qlib_market(
            market,
            root=root,
            horizon=h,
            include_fundamentals=False,
            include_lambdarank=True,
            score_model="LinearModel",
            seed=SEED,
            save_outputs=False,
            scores_out_npz=npz_path,
        )
        with np.load(npz_path, allow_pickle=False) as zf:
            score_arrays = {k: zf[k] for k in zf.files}

    model_summaries = {m["name"]: m for m in q_out["summary"]["models"]}
    scores_map = {
        name: pd.DataFrame(score_arrays[name], index=panels_obj.mask.index, columns=panels_obj.mask.columns)[active_cols]
        for name in ("LinearModel", "LambdaRank", "LinearLambdaRankBlend")
    }

    close_sub = panels_obj.fields["close"][active_cols].astype(float)
    vol30_df, beta60_df, bm_vol_sr = convex_mvo.compute_causal_style_inputs(
        close_sub,
        panels_obj.benchmark_close,
        vol_window=30,
        beta_window=60,
        min_beta_periods=30,
    )

    if market == "crypto":
        frames = yaml_study.frames_from_panels(panels_obj)
        build_invvol = lambda sc: _build_crypto_protected_invvol(panels_obj, sc, rebal_dates)
    else:
        frames = {}
        for sym in active_cols:
            sub = pd.DataFrame(
                {
                    "open": panels_obj.fields["open"][sym].reindex(bt_dates),
                    "high": panels_obj.fields["high"][sym].reindex(bt_dates),
                    "low": panels_obj.fields["low"][sym].reindex(bt_dates),
                    "close": panels_obj.fields["close"][sym].reindex(bt_dates),
                    "volume": panels_obj.fields["volume"][sym].reindex(bt_dates),
                },
                index=bt_dates,
            ).dropna()
            if len(sub) >= 10:
                sub.index = pd.DatetimeIndex(sub.index).tz_localize("UTC")
                frames[sym] = sub.astype(float)
        build_invvol = lambda sc: _build_equity_stateless_invvol(sc, eval_mask_df, vol30_df, rebal_dates, setup["min_names"])

    base_targets = build_invvol(scores_map["LinearModel"])
    rank_targets = build_invvol(scores_map["LambdaRank"])
    blend_targets = build_invvol(scores_map["LinearLambdaRankBlend"])
    mvo_targets, mvo_diag = _build_mvo_targets(
        market=market,
        panels_obj=panels_obj,
        scores_df=scores_map["LinearModel"],
        eval_mask_df=eval_mask_df,
        vol30_df=vol30_df,
        beta60_df=beta60_df,
        bm_vol_sr=bm_vol_sr,
        rebal_dates=rebal_dates,
        min_names=setup["min_names"],
    )

    base_nt = _run_nt(setup=setup, frames=frames, targets=base_targets, val_dates=val_dates)
    rank_nt = _run_nt(setup=setup, frames=frames, targets=rank_targets, val_dates=val_dates)
    blend_nt = _run_nt(setup=setup, frames=frames, targets=blend_targets, val_dates=val_dates)
    mvo_nt = _run_nt(setup=setup, frames=frames, targets=mvo_targets, val_dates=val_dates)

    paired_rank = qlib_s1_study._weekly_paired_stats(rank_nt["equity"], base_nt["equity"])
    paired_blend = qlib_s1_study._weekly_paired_stats(blend_nt["equity"], base_nt["equity"])
    paired_mvo = qlib_s1_study._weekly_paired_stats(mvo_nt["equity"], base_nt["equity"])

    # Placebos: matched random scores under invvol (for H1a/H1b) and MVO (for H2)
    invvol_placebos: list[float] = []
    mvo_placebos: list[float] = []
    offset = {"us": 1000, "crypto": 2000, "hk": 3000}[market]
    for idx in range(placebos):
        rng_i = np.random.default_rng(SEED + offset + idx)
        rnd_sc = _random_scores_df(scores_map["LinearModel"], rng_i)
        p_inv = build_invvol(rnd_sc)
        p_inv_nt = _run_nt(setup=setup, frames=frames, targets=p_inv, val_dates=val_dates)
        invvol_placebos.append(float(p_inv_nt["sharpe"]))

        p_mvo, _ = _build_mvo_targets(
            market=market,
            panels_obj=panels_obj,
            scores_df=rnd_sc,
            eval_mask_df=eval_mask_df,
            vol30_df=vol30_df,
            beta60_df=beta60_df,
            bm_vol_sr=bm_vol_sr,
            rebal_dates=rebal_dates,
            min_names=setup["min_names"],
        )
        p_mvo_nt = _run_nt(setup=setup, frames=frames, targets=p_mvo, val_dates=val_dates)
        mvo_placebos.append(float(p_mvo_nt["sharpe"]))

    def _p_val(sharpe: float, pool: list[float]) -> float | None:
        return (float(sum(1 for s in pool if s >= sharpe) + 1) / (len(pool) + 1)) if pool else None

    def _strip_eq(m: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in m.items() if k != "equity"}

    p_rank = _p_val(float(rank_nt["sharpe"]), invvol_placebos)
    p_blend = _p_val(float(blend_nt["sharpe"]), invvol_placebos)
    p_mvo = _p_val(float(mvo_nt["sharpe"]), mvo_placebos)

    return {
        "market": market,
        "track": f"fq_{market}",
        "horizon": h,
        "val_window": [str(val_dates[0].date()), str(val_dates[-1].date())],
        "rebalances": int(len(rebal_dates)),
        "baseline_version": setup["baseline_ver"],
        "baseline_qlib": model_summaries["LinearModel"],
        "baseline_nt": _strip_eq(base_nt),
        "h1a_lambdarank": {
            "idea_id": f"qlib-{market}-lambdarank-v1",
            "change_type": "A",
            "qlib": model_summaries["LambdaRank"],
            "nt": _strip_eq(rank_nt),
            "paired_vs_baseline": paired_rank,
            "placebo": {
                "draws": placebos,
                "median_sharpe": round(float(np.median(invvol_placebos)), 4) if invvol_placebos else None,
                "p90_sharpe": round(float(np.quantile(invvol_placebos, 0.90)), 4) if invvol_placebos else None,
                "placebo_p": round(p_rank, 4) if p_rank is not None else None,
            },
            "verdict": _classify_p0(
                paired=paired_rank, cand_m=rank_nt, base_m=base_nt,
                placebo_p=p_rank, ic_summary=model_summaries["LambdaRank"], market=market,
            ),
        },
        "h1b_blend": {
            "idea_id": f"qlib-{market}-lin-lambdarank-blend-v1",
            "change_type": "A",
            "qlib": model_summaries["LinearLambdaRankBlend"],
            "nt": _strip_eq(blend_nt),
            "paired_vs_baseline": paired_blend,
            "placebo": {
                "draws": placebos,
                "median_sharpe": round(float(np.median(invvol_placebos)), 4) if invvol_placebos else None,
                "p90_sharpe": round(float(np.quantile(invvol_placebos, 0.90)), 4) if invvol_placebos else None,
                "placebo_p": round(p_blend, 4) if p_blend is not None else None,
            },
            "verdict": _classify_p0(
                paired=paired_blend, cand_m=blend_nt, base_m=base_nt,
                placebo_p=p_blend, ic_summary=model_summaries["LinearLambdaRankBlend"], market=market,
            ),
        },
        "h2_convex_mvo": {
            "idea_id": f"fq-{market}-convex-mvo-v1",
            "change_type": "B",
            "diag": mvo_diag,
            "nt": _strip_eq(mvo_nt),
            "paired_vs_baseline": paired_mvo,
            "placebo": {
                "draws": placebos,
                "median_sharpe": round(float(np.median(mvo_placebos)), 4) if mvo_placebos else None,
                "p90_sharpe": round(float(np.quantile(mvo_placebos, 0.90)), 4) if mvo_placebos else None,
                "placebo_p": round(p_mvo, 4) if p_mvo is not None else None,
            },
            "verdict": _classify_p0(
                paired=paired_mvo, cand_m=mvo_nt, base_m=base_nt, placebo_p=p_mvo, market=market,
            ),
        },
    }


def append_results_to_ledger(all_res: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    for market in ("us", "crypto", "hk"):
        m_res = all_res["markets"][market]
        track = m_res["track"]
        base_ver = m_res["baseline_version"]
        for key in ("h1a_lambdarank", "h1b_blend", "h2_convex_mvo"):
            sub = m_res[key]
            summary_payload = {
                "horizon": m_res["horizon"],
                "val_window": m_res["val_window"],
                "baseline_nt": m_res["baseline_nt"],
                "candidate_nt": sub["nt"],
                "paired_vs_baseline": sub["paired_vs_baseline"],
                "placebo": sub["placebo"],
                "verdict": sub["verdict"],
            }
            if "qlib" in sub:
                summary_payload["baseline_val_neutral"] = (m_res["baseline_qlib"] or {}).get("val_neutral")
                summary_payload["candidate_val_neutral"] = (sub["qlib"] or {}).get("val_neutral")
            if "diag" in sub:
                summary_payload["diag"] = sub["diag"]
            dedupe_key = f"{track}:{sub['idea_id']}:{prereg_sha[:12]}"

            def _build(
                _k: int,
                previous: list[dict[str, Any]],
                _ct=sub["change_type"],
                _id=sub["idea_id"],
                _bv=base_ver,
                _v=sub["verdict"],
                _dk=dedupe_key,
                _ps=prereg_sha,
                _sp=summary_payload,
            ) -> dict[str, Any]:
                if any(row.get("dedupe_key") == _dk for row in previous):
                    raise RuntimeError(f"duplicate:{_dk}")
                return {
                    "stage": "S1",
                    "change_type": _ct,
                    "idea_id": _id,
                    "baseline_version": _bv,
                    "verdict": _v,
                    "dedupe_key": _dk,
                    "prereg": str(PREREG.relative_to(REPO)),
                    "prereg_sha256": _ps,
                    "report": str(REPORT_MD.relative_to(REPO)),
                    "summary": _sp,
                }

            try:
                ev = evolution_ledger.append_event(ledger_path, track, _build)
                written.append(ev)
            except RuntimeError as exc:
                if not str(exc).startswith("duplicate:"):
                    raise
    return written


def write_markdown_report(all_res: dict[str, Any], *, path: Path = REPORT_MD) -> None:
    lines = [
        "# P0 S1 Study Report: Qlib LambdaRank & Convex Beta-Neutral L1-Turnover MVO (2026-12-09)",
        "",
        f"- **Preregistration**: `{all_res['prereg']}` (`sha256: {all_res['prereg_sha256']}`)",
        f"- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader + QuantStats, `next_open`, 5 bps commission + 3 bps slippage, `holdout` strictly **SEALED**)",
        f"- **Elapsed**: `{all_res['elapsed_sec']}s`",
        "",
        "| Market | Trial | Baseline IC / Cand IC | Base NT (Ret / SR / DD / Turn) | Cand NT (Ret / SR / DD / Turn) | Paired bps/d (z_week) | Placebo p | Verdict |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for market in ("us", "crypto", "hk"):
        mr = all_res["markets"][market]
        bnt = mr["baseline_nt"]
        bic = ((mr.get("baseline_qlib") or {}).get("val_neutral") or {}).get("rank_ic")
        b_str = f"{bnt['total_return']:+.2%} / {bnt['sharpe']:.3f} / {bnt['max_drawdown']:.2%} / {bnt['avg_turnover']:.3f}"
        for label, key in (("H1a LambdaRank", "h1a_lambdarank"), ("H1b Blend", "h1b_blend"), ("H2 Convex MVO", "h2_convex_mvo")):
            sub = mr[key]
            cnt = sub["nt"]
            c_str = f"{cnt['total_return']:+.2%} / {cnt['sharpe']:.3f} / {cnt['max_drawdown']:.2%} / {cnt['avg_turnover']:.3f}"
            cic = ((sub.get("qlib") or {}).get("val_neutral") or {}).get("rank_ic") if "qlib" in sub else bic
            ic_str = f"{bic} -> {cic}" if "qlib" in sub else f"{bic} (same)"
            pr = sub["paired_vs_baseline"]
            d_bps = pr.get("mean_diff_bps")
            zw = pr.get("z_week")
            pr_str = f"{d_bps:+.2f} ({zw:+.2f})" if d_bps is not None and zw is not None else "n/a"
            pp = sub["placebo"].get("placebo_p")
            lines.append(
                f"| `{market}` (h={mr['horizon']}) | `{label}` | {ic_str} | {b_str} | {c_str} | {pr_str} | {pp} | **{sub['verdict']}** |"
            )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run pre-registered P0 S1 study")
    parser.add_argument("--root", default=str(REPO / "data/factor_mining"))
    parser.add_argument("--placebos", type=int, default=PLACEBO_DRAWS)
    parser.add_argument("--record-ledger", action="store_true")
    parser.add_argument("--record-from-results", action="store_true")
    args = parser.parse_args(argv)

    prereg_sha = guard_prereg()
    if args.record_from_results:
        payload = json.loads(RESULTS_JSON.read_text(encoding="utf-8"))
        if payload.get("prereg_sha256") != prereg_sha:
            raise ValueError("Existing results JSON prereg_sha256 mismatch")
        written = append_results_to_ledger(payload, prereg_sha)
        print(f"Appended {len(written)} S1 events from {RESULTS_JSON} to {LEDGER}")
        return 0
    t0 = time.monotonic()
    root = Path(args.root)
    markets_out = {}
    for market in ("us", "crypto", "hk"):
        markets_out[market] = run_market_p0(root, market, placebos=int(args.placebos))

    payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "prereg": str(PREREG.relative_to(REPO)),
        "prereg_sha256": prereg_sha,
        "nt_version": nt_engine.nt_version(),
        "placebos": int(args.placebos),
        "elapsed_sec": round(time.monotonic() - t0, 2),
        "markets": markets_out,
    }
    RESULTS_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_markdown_report(payload)
    if args.record_ledger:
        written = append_results_to_ledger(payload, prereg_sha)
        print(f"Appended {len(written)} S1 events to {LEDGER}")
    print(REPORT_MD.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
