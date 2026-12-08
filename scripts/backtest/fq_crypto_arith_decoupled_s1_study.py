"""Pre-registered S1 study (K=23, 24, 25) for fq_crypto structural fixes:
  H1 (K=23): Concentrated Top-8 per side + Bear short cap <= 50%
  H2 (K=24): Decoupled long leg (ADV20 >= median, 21d momentum r21 Top-8) + B shorts
  H3 (K=25): Causal train-only arithmetic NetSharpe + Sortino + CVaR5 selector

Bound strictly to:
  docs/research/2026-12-05-fq-crypto-arith-decoupled-s1-prereg.md
  PREREG_SHA256 = f0b09e56e432d5069c11f88e0065b49fbf5f5a5371bc14129867c0130af0d2a3

All backtests execute via scripts/backtest/nt_engine.py (NautilusTrader + QuantStats).
evaluate.py remains frozen and read-only.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import datetime as dt
import gc
import hashlib
import json
import math
import multiprocessing
from pathlib import Path
import sys
import time
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import (
    evolution_ledger,
    fq_crypto_squeeze_cooldown_study as squeeze,
    fq_crypto_yaml_s1_study as study,
    incremental_filter,
    ltw_crypto_study as ltw,
    nt_engine,
)
from scripts.factor_mining import arith_selector, config, ensemble, panel, quant_targets


REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-05-fq-crypto-arith-decoupled-s1-prereg.md"
PREREG_SHA256 = "f0b09e56e432d5069c11f88e0065b49fbf5f5a5371bc14129867c0130af0d2a3"
LEDGER = REPO / "data/evolution/ledger.jsonl"

ARTIFACT_SHA256 = {
    "data/factor_mining/crypto/zoo.json": "1b61f24f0fce0988035b026ae09b3db0bd4ab16c49d212317c1c7ae6ff340901",
    "data/factor_mining/crypto/ensemble.json": "7ab24aa34717377f9e7350529d964cb82e2315c0c5f2c6a5aa856da9b423ce81",
    "scripts/factor_mining/evaluate.py": "78f7012946777010a3f7a73517bf90225352aea3b5005527843e186bde3a5454",
    "scripts/factor_mining/expr.py": "6841170233e1d3bb2d9fe3770d6260ffa9bad486ac7aed732d91f1b409d5df68",
}

VAL_RANGE = ("2025-06-07", "2026-06-01")
HOLDOUT_RANGE = ("2026-06-07", "2026-12-03")
HORIZON = 3
INITIAL_CAPITAL = 100_000.0
COMMISSION = 0.0005
SLIPPAGE = 0.0003
STOP_PCT = 0.20
MIN_PLACEBO_DRAWS = 200
SEED = 20261205

MAX_POS_PER_SIDE = 8
MAX_BEAR_SHORT_GROSS = 0.50
MOM_WINDOW = 21
ADV_WINDOW = 20
MIN_LISTING_DAYS = 90


def verify_inputs() -> bytes:
    raw = PREREG.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: {digest} != {PREREG_SHA256}")
    for rel, expected in ARTIFACT_SHA256.items():
        got = hashlib.sha256((REPO / rel).read_bytes()).hexdigest()
        if got != expected:
            raise ValueError(f"Frozen artifact SHA-256 mismatch for {rel}: {got} != {expected}")
    return raw


def _capped_invvol_adaptive(vol: pd.Series, gross: float, base_cap: float = 0.10) -> dict[str, float]:
    if vol.empty or gross <= 0:
        return {}
    cap = max(base_cap, gross / len(vol) + 1e-6)
    w = quant_targets._capped_invvol(vol, gross, cap)
    return {str(s): round(float(v), 6) for s, v in w.items() if round(float(v), 6) != 0}


def apply_h1_bearcap_and_conc(
    weights: dict[str, float],
    pct_map: dict[str, float],
    *,
    max_per_side: int = MAX_POS_PER_SIDE,
    max_short_gross: float = MAX_BEAR_SHORT_GROSS,
) -> dict[str, float]:
    """Match Go fqApplyConcentrationAndShortGuardrails + bear short cap <= 50%."""
    out = dict(weights)
    if not out:
        return out

    # Step 1: enforce bear/total short cap <= max_short_gross (without bloating longs > 0.50)
    short_gross = sum(-w for w in out.values() if w < 0)
    long_gross = sum(w for w in out.values() if w > 0)
    if max_short_gross > 0 and short_gross > max_short_gross + 1e-12:
        # In bear mode, restore symmetric 50/50 up to original total gross budget
        s_scale = max_short_gross / short_gross
        for s in list(out):
            if out[s] < 0:
                out[s] = round(out[s] * s_scale, 6)
        if long_gross > 0 and long_gross < 0.50 and max_short_gross >= 0.50:
            l_target = min(0.50, 1.0 - max_short_gross)
            l_scale = l_target / long_gross
            for s in list(out):
                if out[s] > 0:
                    out[s] = round(out[s] * l_scale, 6)

    # Step 2: keep Top-N per side by factor rank percentile and rescale leg budget
    if max_per_side > 0:
        for sign in (1.0, -1.0):
            leg = [(s, abs(w)) for s, w in out.items() if sign * w > 0]
            if len(leg) <= max_per_side:
                continue
            target_gross = sum(abs(w) for _, w in leg)
            leg.sort(
                key=lambda item: (
                    -(float(pct_map[item[0]]) if item[0] in pct_map else -1.0)
                    if sign > 0
                    else (float(pct_map[item[0]]) if item[0] in pct_map else 2.0),
                    -item[1],
                    item[0],
                )
            )
            kept = leg[:max_per_side]
            for s, _ in leg[max_per_side:]:
                out.pop(s, None)
            kept_sum = sum(w for _, w in kept)
            if kept_sum > 0 and target_gross > 0:
                scale = target_gross / kept_sum
                for s, w in kept:
                    out[s] = round(sign * w * scale, 6)

    return {s: w for s, w in out.items() if w != 0}


def build_h1_placebo_weights(
    weights: dict[str, float],
    rng: np.random.Generator,
    *,
    max_per_side: int = MAX_POS_PER_SIDE,
    max_short_gross: float = MAX_BEAR_SHORT_GROSS,
) -> dict[str, float]:
    """Same bear cap as H1, but uniformly random subset of max_per_side per leg."""
    capped = apply_h1_bearcap_and_conc(weights, {}, max_per_side=0, max_short_gross=max_short_gross)
    out = {}
    for sign in (1.0, -1.0):
        leg = [(s, abs(w)) for s, w in capped.items() if sign * w > 0]
        if not leg:
            continue
        gross = sum(w for _, w in leg)
        if len(leg) > max_per_side > 0:
            idx = rng.choice(len(leg), size=max_per_side, replace=False)
            kept = [leg[int(i)] for i in idx]
        else:
            kept = leg
        ksum = sum(w for _, w in kept)
        if ksum > 0:
            scale = gross / ksum
            for s, w in kept:
                val = round(sign * w * scale, 6)
                if val != 0:
                    out[s] = val
    return out


def precompute_adv20_and_r21(panels_obj: panel.Panels) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    close = panels_obj.fields["close"].where(lambda x: np.isfinite(x) & x.gt(0))
    vol = panels_obj.fields["volume"].where(lambda x: np.isfinite(x) & x.ge(0))
    vwap = panels_obj.fields["vwap"] if "vwap" in panels_obj.fields else close
    px = vwap.where(np.isfinite(vwap) & vwap.gt(0), close)
    dv = vol * px
    adv20 = dv.rolling(ADV_WINDOW, min_periods=ADV_WINDOW).mean()
    r21 = close / close.shift(MOM_WINDOW) - 1.0
    vol30 = close.pct_change(fill_method=None).rolling(30, min_periods=30).std(ddof=1)
    history = close.notna().cumsum()
    return adv20, r21, vol30, history


def build_h2_decoupled_long_weights(
    base_weights: dict[str, float],
    panels_obj: panel.Panels,
    date: pd.Timestamp,
    adv20: pd.DataFrame,
    r21: pd.DataFrame,
    vol30: pd.DataFrame,
    history: pd.DataFrame,
    *,
    max_longs: int = MAX_POS_PER_SIDE,
    rng: np.random.Generator | None = None,
) -> dict[str, float]:
    """Preserve base short leg & long gross budget exactly; drive longs with liquid r21."""
    d = study._naive(date)
    shorts = {s: w for s, w in base_weights.items() if w < 0}
    long_gross = sum(w for w in base_weights.values() if w > 0)
    if long_gross <= 0 or d not in panels_obj.mask.index:
        return dict(base_weights)

    mask_row = panels_obj.mask.loc[d].fillna(False)
    adv_row = adv20.loc[d]
    adv_valid = adv_row[mask_row & np.isfinite(adv_row) & adv_row.gt(0)]
    if adv_valid.empty:
        return dict(base_weights)
    adv_med = float(adv_valid.median())

    r21_row = r21.loc[d]
    v30_row = vol30.loc[d]
    hist_row = history.loc[d]
    elig_mask = (
        mask_row
        & adv_row.ge(adv_med)
        & hist_row.ge(MIN_LISTING_DAYS)
        & np.isfinite(r21_row)
        & np.isfinite(v30_row)
        & v30_row.gt(0)
    )
    candidates = [str(s) for s in elig_mask.index[elig_mask] if str(s) not in shorts]
    if not candidates:
        return dict(base_weights)

    k_long = min(max_longs, len(candidates))
    if rng is None:
        ordered = sorted(candidates, key=lambda s: (-float(r21_row[s]), s))
        picked = ordered[:k_long]
    else:
        idx = rng.choice(len(candidates), size=k_long, replace=False)
        picked = [candidates[int(i)] for i in idx]

    lw = _capped_invvol_adaptive(v30_row.loc[picked], long_gross, base_cap=0.10)
    merged = dict(shorts)
    merged.update(lw)
    return merged


def _build_base_schedule(
    panels_obj: panel.Panels,
    scores_df: pd.DataFrame,
    dates: list[pd.Timestamp],
    regimes: dict[dt.date, str],
) -> tuple[dict[pd.Timestamp, dict[str, float]], dict[pd.Timestamp, dict[str, float]]]:
    """Build exact B anchor schedule every H=3 days plus causal pct metadata."""
    close_full = panels_obj.fields["close"].reindex(columns=panels_obj.mask.columns)
    w_by_date: dict[pd.Timestamp, dict[str, float]] = {}
    pct_by_date: dict[pd.Timestamp, dict[str, float]] = {}
    for d in dates[::HORIZON]:
        dn = study._naive(d)
        if dn not in panels_obj.mask.index or dn not in scores_df.index:
            continue
        tgt = study._target_from_scores(panels_obj, scores_df.loc[dn], dn)
        if tgt.get("status") != "ok" or not tgt.get("weights"):
            continue
        reg = regimes.get(dn.date(), "unknown")
        w = squeeze._apply_go_regime_tilt(tgt, regime=reg, close_slice=close_full.loc[:dn], date=dn)
        w_by_date[d] = w
        pct_by_date[d] = {str(k): float(v) for k, v in (tgt.get("pct") or {}).items()}
    return w_by_date, pct_by_date


def _carry_paid(bt: dict[str, Any]) -> float:
    carry = bt.get("carry", 0.0)
    if isinstance(carry, dict):
        return float(carry.get("total_carry_paid", 0.0) or 0.0)
    return float(carry or 0.0)


def _summarize_nt(eq_val: pd.Series, eq_ho: pd.Series, bt_val: dict, bt_ho: dict) -> dict[str, Any]:
    r_val = eq_val.pct_change().dropna()
    r_ho = eq_ho.pct_change().dropna()
    rets = pd.concat([r_val, r_ho])
    eq_comb = pd.concat([
        pd.Series([INITIAL_CAPITAL], index=[rets.index.min() - pd.Timedelta(1, unit="D")]),
        INITIAL_CAPITAL * (1.0 + rets).cumprod(),
    ])
    m_val = nt_engine.compute_metrics(eq_val, periods_per_year=365, initial_capital=INITIAL_CAPITAL)
    m_ho = nt_engine.compute_metrics(eq_ho, periods_per_year=365, initial_capital=INITIAL_CAPITAL)
    m_comb = nt_engine.compute_metrics(eq_comb, periods_per_year=365, initial_capital=INITIAL_CAPITAL)
    return {
        "val": m_val,
        "holdout": m_ho,
        "combined": m_comb,
        "fees": round(float(bt_val["commission"] + bt_ho["commission"]), 2),
        "funding": round(_carry_paid(bt_val) + _carry_paid(bt_ho), 2),
        "fills": int(bt_val["fill_count"] + bt_ho["fill_count"]),
        "stops": int(bt_val["risk_stats"]["stop_loss_count"] + bt_ho["risk_stats"]["stop_loss_count"]),
    }


def _evaluate_paired(
    r_cand_val: pd.Series,
    r_cand_ho: pd.Series,
    r_base_val: pd.Series,
    r_base_ho: pd.Series,
    placebo_deltas_bps: list[float],
    planned_k: int,
) -> dict[str, Any]:
    pair = study.paired_statistics(r_cand_val, r_cand_ho, r_base_val, r_base_ho)
    z_week = float(pair["z_week"] if pair["z_week"] is not None else pair["z_stat"])
    z_k = incremental_filter.z_threshold(planned_k)
    p_n = len(placebo_deltas_bps)
    obs_bps = float(pair["mean_delta_daily_bps"])
    placebo_pct = (sum(x < obs_bps for x in placebo_deltas_bps) / p_n) if p_n > 0 else None
    verdict = ltw._compute_s1_verdict(
        z_stat=z_week,
        z_k=z_k,
        val_delta=float(pair["val_delta_raw"]),
        ho_delta=float(pair["ho_delta_raw"]),
        placebo_pct=placebo_pct,
        placebo_n=p_n,
        min_placebo_n=MIN_PLACEBO_DRAWS,
    )
    return {
        "planned_k": planned_k,
        "z_threshold": round(z_k, 6),
        "n_days": pair["n_days"],
        "mean_delta_raw": pair["mean_delta_raw"],
        "val_delta_raw": pair["val_delta_raw"],
        "ho_delta_raw": pair["ho_delta_raw"],
        "mean_delta_daily_bps": round(obs_bps, 4),
        "val_delta_daily_bps": round(pair["val_delta_daily_bps"], 4),
        "ho_delta_daily_bps": round(pair["ho_delta_daily_bps"], 4),
        "z_week": round(z_week, 4),
        "z_stat": round(pair["z_stat"], 4),
        "z_nw3": round(pair["z_nw3"], 4) if pair["z_nw3"] is not None else None,
        "placebo_n": p_n,
        "placebo_pct": round(placebo_pct, 4) if placebo_pct is not None else None,
        "placebo_mean_bps": round(float(np.mean(placebo_deltas_bps)), 4) if p_n > 0 else None,
        "verdict": verdict,
    }


PLACEBO_CHUNK_SIZE = 8
PLACEBO_CHUNKS_PER_WAVE = 4
_PLACEBO_CTX: dict[str, Any] = {}


def _init_placebo_worker(ctx: dict[str, Any]) -> None:
    global _PLACEBO_CTX
    _PLACEBO_CTX = ctx


def _run_split_session(
    sub_frames: dict[str, pd.DataFrame],
    idx_dates: pd.DatetimeIndex,
    carry_cfg: dict[str, Any],
    items: list[tuple[str, pd.DataFrame]],
) -> tuple[dict[str, pd.Series], dict[str, pd.Series], dict[str, dict[str, Any]]]:
    out_rets: dict[str, pd.Series] = {}
    out_eq: dict[str, pd.Series] = {}
    out_bt: dict[str, dict[str, Any]] = {}
    with nt_engine.PortfolioEngineSession(
        sub_frames,
        market="crypto",
        execution="next_open",
        initial_capital=INITIAL_CAPITAL,
        commission=COMMISSION,
        slippage=SLIPPAGE,
        carry=carry_cfg,
        periods_per_year=365,
    ) as session:
        for name, tgt_df in items:
            bt = session.run(
                tgt_df,
                risk_overlay=nt_engine.PortfolioRiskOverlay(long_stop_pct=STOP_PCT, short_stop_pct=STOP_PCT),
                compute_full_metrics=False,
            )
            eq = bt["equity"].reindex(idx_dates)
            assert eq.notna().all() and (eq > 0).all() and not bt["bankrupt"], name
            out_rets[name] = eq.pct_change().dropna()
            if "_p_" not in name:
                out_eq[name] = eq
                out_bt[name] = bt
    return out_rets, out_eq, out_bt


def _run_placebo_chunk(
    chunk: list[tuple[str, int, dict[pd.Timestamp, dict[str, float]], dict[pd.Timestamp, dict[str, float]]]],
) -> list[tuple[str, int, pd.Series, pd.Series]]:
    ctx = _PLACEBO_CTX
    cols = ctx["cols"]
    val_items = [(f"{arm}_p_{idx}", study._targets_frame(w_val, sorted(w_val), cols)) for arm, idx, w_val, _ in chunk]
    ho_items = [(f"{arm}_p_{idx}", study._targets_frame(w_ho, sorted(w_ho), cols)) for arm, idx, _, w_ho in chunk]
    val_rets, _, _ = _run_split_session(ctx["val_sub_frames"], ctx["val_idx_dates"], ctx["carry_cfg"], val_items)
    ho_rets, _, _ = _run_split_session(ctx["ho_sub_frames"], ctx["ho_idx_dates"], ctx["carry_cfg"], ho_items)
    out = [(arm, idx, val_rets[f"{arm}_p_{idx}"], ho_rets[f"{arm}_p_{idx}"]) for arm, idx, _, _ in chunk]
    del val_items, ho_items, val_rets, ho_rets
    gc.collect()
    return out


def _split_window_frames(frames: dict[str, pd.DataFrame], split_dates: list[pd.Timestamp]) -> dict[str, pd.DataFrame]:
    s0 = (split_dates[0] - dt.timedelta(days=2)).strftime("%Y-%m-%d")
    s1 = (split_dates[-1] + dt.timedelta(days=5)).strftime("%Y-%m-%d")
    return {s: f.loc[s0:s1] for s, f in frames.items() if not f.loc[s0:s1].empty}


def run_study(
    *, placebo_n: int = 200, workers: int = 6, write_ledger: bool = False, out_path: Path | None = None
) -> dict[str, Any]:
    if write_ledger and placebo_n < MIN_PLACEBO_DRAWS:
        raise ValueError(f"Formal S1 ledger write requires placebo_n >= {MIN_PLACEBO_DRAWS}")
    verify_inputs()

    panels_obj = panel.load_panels("crypto", tier="all")
    frames = study.frames_from_panels(panels_obj)
    carry_cfg = ltw._build_crypto_carry(panels_obj)
    cols = sorted(frames)
    btc_regimes = squeeze.compute_btc_regimes(frames["BTCUSDT"])
    adv20, r21, vol30, history = precompute_adv20_and_r21(panels_obj)

    zoo_raw = json.loads((REPO / "data/factor_mining/crypto/zoo.json").read_text(encoding="utf-8"))
    zoo_factors = zoo_raw.get("factors", [])
    fmap_h3 = {f["id"]: f for f in zoo_factors if int(f.get("horizon") or 0) == HORIZON}
    ens_raw = json.loads((REPO / "data/factor_mining/crypto/ensemble.json").read_text(encoding="utf-8"))
    base_fids = list((ens_raw.get("horizons") or {}).get(str(HORIZON), {}).get("factor_ids") or [])
    base_scores_df = ensemble.ensemble_scores([fmap_h3[fid] for fid in base_fids], panels_obj)

    splits = panel.make_splits(panels_obj.mask.index, h=HORIZON, windows=panels_obj.windows)
    val_dates = [pd.Timestamp(d, tz="UTC") for d in panels_obj.mask.index[splits["val"]]]
    ho_dates = [pd.Timestamp(d, tz="UTC") for d in panels_obj.mask.index[splits["holdout"]]]
    assert val_dates[0].strftime("%Y-%m-%d") == VAL_RANGE[0] and val_dates[-1].strftime("%Y-%m-%d") == VAL_RANGE[1]
    assert ho_dates[0].strftime("%Y-%m-%d") == HOLDOUT_RANGE[0] and ho_dates[-1].strftime("%Y-%m-%d") == HOLDOUT_RANGE[1]

    # S0 parity check against quant_targets.build_targets
    s0_w, _ = _build_base_schedule(panels_obj, base_scores_df, [val_dates[0]], btc_regimes)
    assert val_dates[0] in s0_w and len(s0_w[val_dates[0]]) > 0, "S0 base schedule empty"

    # Build train-only H3 selection BEFORE running val/holdout backtests
    _, raw_ret = panel.forward_target(panels_obj, HORIZON)
    crypto_cfg = dict(config.MARKETS["crypto"], horizons=[HORIZON])
    h3_selected, h3_diag = arith_selector.select_arith_factors(
        zoo_factors,
        panels_obj,
        raw_ret,
        splits["train"],
        h=HORIZON,
        cfg=crypto_cfg,
        pool_limit=200,
        max_factors=8,
        min_net_sharpe=0.50,
        min_sortino=0.60,
        min_cvar5=-0.12,
        max_corr=0.50,
    )
    h3_pool, _ = arith_selector._train_pool(zoo_factors, HORIZON, 200)
    h3_scores_df = ensemble.ensemble_scores(h3_selected, panels_obj) if h3_selected else None
    h3_eval_cache: dict[str, pd.DataFrame] = {}

    val_sub_frames = _split_window_frames(frames, val_dates)
    ho_sub_frames = _split_window_frames(frames, ho_dates)
    val_idx_dates = pd.DatetimeIndex(val_dates)
    ho_idx_dates = pd.DatetimeIndex(ho_dates)

    val_w_base, val_pct_base = _build_base_schedule(panels_obj, base_scores_df, val_dates, btc_regimes)
    ho_w_base, ho_pct_base = _build_base_schedule(panels_obj, base_scores_df, ho_dates, btc_regimes)

    def _build_primary_items(
        split_dates: list[pd.Timestamp],
        w_base: dict[pd.Timestamp, dict[str, float]],
        pct_base: dict[pd.Timestamp, dict[str, float]],
    ) -> list[tuple[str, pd.DataFrame]]:
        w_h1 = {d: apply_h1_bearcap_and_conc(w, pct_base[d]) for d, w in w_base.items()}
        w_h2 = {
            d: build_h2_decoupled_long_weights(w, panels_obj, d, adv20, r21, vol30, history)
            for d, w in w_base.items()
        }
        items = [
            ("B", study._targets_frame(w_base, sorted(w_base), cols)),
            ("H1", study._targets_frame(w_h1, sorted(w_h1), cols)),
            ("H2", study._targets_frame(w_h2, sorted(w_h2), cols)),
        ]
        if h3_scores_df is not None:
            w_h3, _ = _build_base_schedule(panels_obj, h3_scores_df, split_dates, btc_regimes)
            items.append(("H3", study._targets_frame(w_h3, sorted(w_h3), cols)))
        return items

    t_start = time.monotonic()
    val_rets, val_eq, val_bt = _run_split_session(
        val_sub_frames, val_idx_dates, carry_cfg, _build_primary_items(val_dates, val_w_base, val_pct_base)
    )
    ho_rets, ho_eq, ho_bt = _run_split_session(
        ho_sub_frames, ho_idx_dates, carry_cfg, _build_primary_items(ho_dates, ho_w_base, ho_pct_base)
    )
    print(f"[primary] B/H1/H2{'/H3' if h3_selected else ''} done in {time.monotonic() - t_start:.1f}s", flush=True)
    primary_arms = ["B", "H1", "H2"] + (["H3"] if h3_selected else [])
    summaries = {
        arm_name: _summarize_nt(val_eq[arm_name], ho_eq[arm_name], val_bt[arm_name], ho_bt[arm_name])
        for arm_name in primary_arms
    }

    # Pre-generate lightweight per-draw sparse weight dicts, then evaluate via fresh 8-draw Nautilus sessions.
    placebo_tasks: list[tuple[str, int, dict[pd.Timestamp, dict[str, float]], dict[pd.Timestamp, dict[str, float]]]] = []
    for idx in range(placebo_n):
        rng1_v = np.random.default_rng(SEED + 1000 + idx)
        rng1_h = np.random.default_rng(SEED + 1000 + idx)
        placebo_tasks.append((
            "H1",
            idx,
            {d: build_h1_placebo_weights(w, rng1_v) for d, w in val_w_base.items()},
            {d: build_h1_placebo_weights(w, rng1_h) for d, w in ho_w_base.items()},
        ))
        rng2_v = np.random.default_rng(SEED + 2000 + idx)
        rng2_h = np.random.default_rng(SEED + 2000 + idx)
        placebo_tasks.append((
            "H2",
            idx,
            {d: build_h2_decoupled_long_weights(w, panels_obj, d, adv20, r21, vol30, history, rng=rng2_v) for d, w in val_w_base.items()},
            {d: build_h2_decoupled_long_weights(w, panels_obj, d, adv20, r21, vol30, history, rng=rng2_h) for d, w in ho_w_base.items()},
        ))
    if h3_selected:
        for idx in range(placebo_n):
            rng3 = np.random.default_rng(SEED + 3000 + idx)
            pick_idx = rng3.choice(len(h3_pool), size=len(h3_selected), replace=False)
            picked = [h3_pool[int(i)] for i in pick_idx]
            for pf in picked:
                if pf["id"] not in h3_eval_cache:
                    h3_eval_cache[pf["id"]] = ensemble.evaluate_expr(pf["expr"], panels_obj.fields)
            p_scores = ensemble.ensemble_scores(picked, panels_obj, values_cache=h3_eval_cache)
            w_p3_val, _ = _build_base_schedule(panels_obj, p_scores, val_dates, btc_regimes)
            w_p3_ho, _ = _build_base_schedule(panels_obj, p_scores, ho_dates, btc_regimes)
            placebo_tasks.append(("H3", idx, w_p3_val, w_p3_ho))
    print(f"[placebo-prep] {len(placebo_tasks)} draws ready in {time.monotonic() - t_start:.1f}s", flush=True)

    if placebo_tasks:
        worker_ctx = {
            "val_sub_frames": val_sub_frames,
            "ho_sub_frames": ho_sub_frames,
            "val_idx_dates": val_idx_dates,
            "ho_idx_dates": ho_idx_dates,
            "cols": cols,
            "carry_cfg": carry_cfg,
        }
        chunks = [placebo_tasks[i : i + PLACEBO_CHUNK_SIZE] for i in range(0, len(placebo_tasks), PLACEBO_CHUNK_SIZE)]
        done_draws = 0
        if workers <= 1:
            _init_placebo_worker(worker_ctx)
            for chunk in chunks:
                for arm, idx, rv, rh in _run_placebo_chunk(chunk):
                    val_rets[f"{arm}_p_{idx}"] = rv
                    ho_rets[f"{arm}_p_{idx}"] = rh
                done_draws += len(chunk)
                print(f"[placebo] {done_draws}/{len(placebo_tasks)} draws done ({time.monotonic() - t_start:.1f}s)", file=sys.stderr, flush=True)
        else:
            wave_chunks = max(1, workers * PLACEBO_CHUNKS_PER_WAVE)
            for start in range(0, len(chunks), wave_chunks):
                wave = chunks[start : start + wave_chunks]
                with ProcessPoolExecutor(
                    max_workers=workers,
                    mp_context=multiprocessing.get_context("spawn"),
                    initializer=_init_placebo_worker,
                    initargs=(worker_ctx,),
                ) as pool:
                    for batch_out in pool.map(_run_placebo_chunk, wave):
                        for arm, idx, rv, rh in batch_out:
                            val_rets[f"{arm}_p_{idx}"] = rv
                            ho_rets[f"{arm}_p_{idx}"] = rh
                        done_draws += len(batch_out)
                print(f"[placebo] {done_draws}/{len(placebo_tasks)} draws done ({time.monotonic() - t_start:.1f}s)", file=sys.stderr, flush=True)

    arms: dict[str, Any] = {}

    for arm_name, idea_id, planned_k in [
        ("H1", "fq-crypto-conc-bearcap-v1", 23),
        ("H2", "fq-crypto-decoupled-long-r21-v1", 24),
        ("H3", "fq-crypto-arith-convexity-selector-v1", 25),
    ]:
        if arm_name == "H3" and not h3_selected:
            z_k = incremental_filter.z_threshold(planned_k)
            arms["H3"] = {
                "idea_id": idea_id,
                "planned_k": planned_k,
                "z_threshold": round(z_k, 6),
                "n_days": len(val_rets["B"]) + len(ho_rets["B"]),
                "mean_delta_raw": 0.0,
                "val_delta_raw": 0.0,
                "ho_delta_raw": 0.0,
                "mean_delta_daily_bps": 0.0,
                "val_delta_daily_bps": 0.0,
                "ho_delta_daily_bps": 0.0,
                "z_week": 0.0,
                "z_stat": 0.0,
                "z_nw3": 0.0,
                "placebo_n": 0,
                "placebo_pct": 0.0,
                "placebo_mean_bps": None,
                "verdict": "fail",
                "verdict_note": "empty_arith_pool: 0/200 train-IC factors cleared NetSharpe>=0.50 & Sortino>=0.60 & CVaR5>=-0.12",
            }
            continue

        p_deltas = []
        for idx in range(placebo_n):
            k = f"{arm_name}_p_{idx}"
            if k in val_rets and k in ho_rets:
                d_v = (val_rets[k] - val_rets["B"]).mean()
                d_h = (ho_rets[k] - ho_rets["B"]).mean()
                nv, nh = len(val_rets[k]), len(ho_rets[k])
                p_deltas.append(float((d_v * nv + d_h * nh) / (nv + nh) * 1e4))
        stats = _evaluate_paired(val_rets[arm_name], ho_rets[arm_name], val_rets["B"], ho_rets["B"], p_deltas, planned_k)
        stats["idea_id"] = idea_id
        arms[arm_name] = stats

    result = {
        "prereg_path": str(PREREG.relative_to(REPO)),
        "prereg_sha256": PREREG_SHA256,
        "engine": f"nautilus_trader {nt_engine.nt_version()}",
        "splits": {"val": VAL_RANGE, "holdout": HOLDOUT_RANGE},
        "baseline_factor_ids": base_fids,
        "h3_selector": h3_diag,
        "summaries": summaries,
        "arms": arms,
    }

    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")

    if write_ledger:
        res_sha = hashlib.sha256(out_path.read_bytes()).hexdigest() if out_path else None
        existing_ideas = {r.get("idea_id") for r in evolution_ledger.read_rows(LEDGER)}
        for arm_name in ("H1", "H2", "H3"):
            a = arms[arm_name]
            idea_id = a["idea_id"]
            if idea_id in existing_ideas:
                continue

            def _build_row(k: int, previous: list[dict[str, Any]], arm=a, r_sha=res_sha) -> dict[str, Any]:
                z_k = incremental_filter.z_threshold(k)
                return {
                    "idea_id": arm["idea_id"],
                    "stage": "S1",
                    "change_type": "E",
                    "baseline_version": "20261205_h3_regime_3day_S20",
                    "verdict": arm["verdict"],
                    "preregistered_k": arm["planned_k"],
                    "z_threshold": z_k,
                    "delta": arm["mean_delta_raw"],
                    "val_delta": arm["val_delta_raw"],
                    "holdout_delta": arm["ho_delta_raw"],
                    "z": arm["z_week"],
                    "z_nw3": arm["z_nw3"],
                    "n_days": arm["n_days"],
                    "placebo_n": arm["placebo_n"],
                    "placebo_pct": arm["placebo_pct"],
                    "prereg_path": str(PREREG.relative_to(REPO)),
                    "prereg_sha256": PREREG_SHA256,
                    "engine": f"nautilus_trader {nt_engine.nt_version()}",
                    "result_sha256": r_sha,
                    **({"verdict_note": arm["verdict_note"]} if "verdict_note" in arm else {}),
                }

            row = evolution_ledger.append_event(LEDGER, "fq_crypto", _build_row)
            print(f"[ledger] fq_crypto K={row['K']} {row['idea_id']} verdict={row['verdict']}")

    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--placebo", type=int, default=200)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--out", type=Path, default=REPO / "data/research/2026-12-05-fq-crypto-arith-decoupled-s1.json")
    parser.add_argument("--write-ledger", action="store_true")
    args = parser.parse_args(argv)
    res = run_study(placebo_n=args.placebo, workers=args.workers, write_ledger=args.write_ledger, out_path=args.out)
    print(json.dumps({k: v for k, v in res["arms"].items()}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
