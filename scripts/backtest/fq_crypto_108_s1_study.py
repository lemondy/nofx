"""Frozen fq_crypto S1 study for 108-YAML Phase B1 train winners (K=19 & K=20).

H1 (K=19, Type E, ssrn/7115459.yaml): 30d TSMOM over MAJORS7 with crash-state halving.
H2 (K=20, Type E, arxiv/2305.06961.yaml): 1h BTC-referenced EG Copula pairs stat-arb.

All executions run via scripts/backtest/nt_engine.py (NautilusTrader + QuantStats).
Importing this module performs no data access. CLI ledger writes are opt-in and
sequential. Exits 1 on invalid arm, 2 if requires_replan triggers, 0 otherwise.
"""
from __future__ import annotations

import argparse
import atexit
from concurrent.futures import ProcessPoolExecutor
import datetime as dt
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
    fq_crypto_108_train_screen as b1,
    fq_crypto_squeeze_cooldown_study as squeeze,
    fq_crypto_yaml_s1_study as fq_yaml,
    incremental_filter,
    ltw_crypto_study as ltw,
    nt_engine,
)
from scripts.factor_mining import ensemble, panel


REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-11-27-fq-crypto-108-winners-s1-prereg.md"
PREREG_SHA256 = "f1f055c679007dd5d69e7365ae5d1cd083ad80cbb1cc6c3468df40989e8b870f"
LEDGER = REPO / "data/evolution/ledger.jsonl"
DEFAULT_OUT_DIR = Path("/Volumes/homes/liz/nofx_data/backtest_runs/2026-11-27-fq-crypto-108-s1")
NAS_1H_CACHE_NAME = "nas_1h_val_holdout_cache.pkl.gz"

SEED_H1 = 2026112701
SEED_H2 = 2026112702
MIN_PLACEBO_DRAWS = 200
PLACEBO_BATCH_PER_WORKER = 10

INITIAL_CAPITAL = fq_yaml.INITIAL_CAPITAL
COMMISSION = fq_yaml.COMMISSION
SLIPPAGE = fq_yaml.SLIPPAGE
STOP_PCT = fq_yaml.STOP_PCT
HORIZON = fq_yaml.HORIZON

BAR_1H_WARMUP_START = "2025-05-01"
BAR_1H_MAX_END = "2026-11-18"
H2_HOLDOUT_CAP = "2026-11-17"

ARM_SPECS: dict[str, tuple[int, str, str]] = {
    "H1": (19, "E", "fq-crypto-yaml-c1-tsmom30-majors7-v1"),
    "H2": (20, "E", "fq-crypto-yaml-c6-copula-1h-eg-v1"),
}

FROZEN_SNAPSHOT: dict[str, Any] = {
    "start": "2019-09-08",
    "end": "2026-11-25",
    "days": 2636,
    "symbols": 100,
    "windows": {
        "val": ["2025-05-30", "2026-05-24", 360],
        "holdout": ["2026-05-30", "2026-11-24", 179],
    },
}

FROZEN_1H_SNAPSHOT: dict[str, Any] = {
    "start": "2025-05-01 00:00:00+00:00",
    "end": "2026-11-18 23:00:00+00:00",
    "bars_per_symbol": 13608,
    "symbols": 20,
    "holdout_cap": H2_HOLDOUT_CAP,
}


def verify_prereg() -> bytes:
    """Verify frozen S1 preregistration SHA-256 before any data access."""
    raw = PREREG.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: {digest} != {PREREG_SHA256}")
    return raw


def verify_1h_snapshot(frames_1h: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """Validate 20-symbol 1h val+holdout snapshot bounds and complete hourly cadence."""
    expected_syms = set(b1.TOP20_PRETRAIN_1H)
    if set(frames_1h.keys()) != expected_syms:
        raise ValueError(f"1h symbol set mismatch: {sorted(frames_1h)} != {sorted(expected_syms)}")
    counts = {len(df) for df in frames_1h.values()}
    starts = {str(df.index.min()) for df in frames_1h.values()}
    ends = {str(df.index.max()) for df in frames_1h.values()}
    snap = {
        "start": min(starts),
        "end": max(ends),
        "bars_per_symbol": min(counts) if len(counts) == 1 else -1,
        "symbols": len(frames_1h),
        "holdout_cap": H2_HOLDOUT_CAP,
    }
    if snap != FROZEN_1H_SNAPSHOT:
        raise ValueError(f"Frozen 1h snapshot mismatch: {snap} != {FROZEN_1H_SNAPSHOT}")
    return snap


# ---------------------------------------------------------------------------
# Matched Placebo Generators
# ---------------------------------------------------------------------------
def prepare_h1_placebo_data(
    panels_obj: panel.Panels,
    m_mult: pd.Series,
    dates: list[pd.Timestamp],
    *,
    universe_filter: set[str] | None = None,
    lookback: int = 30,
    horizon: int = HORIZON,
) -> dict[str, Any]:
    """Precompute binary TSMOM matrix, eligibility mask, and m_t vector on rebalance dates."""
    target_syms = sorted(
        s for s in panels_obj.mask.columns
        if universe_filter is None or s in universe_filter
    )
    close = panels_obj.fields["close"].reindex(columns=target_syms)
    close = close.where(np.isfinite(close) & close.gt(0))
    mom = np.log(close / close.shift(lookback))
    rebal = [b1._naive(d) for d in dates[::horizon]]
    mask_sub = panels_obj.mask.reindex(index=rebal, columns=target_syms).fillna(False).to_numpy(dtype=bool)
    mom_sub = mom.reindex(index=rebal, columns=target_syms).to_numpy(dtype=float)
    elig = mask_sub & np.isfinite(mom_sub)
    sig = elig & (mom_sub > 0.0)
    m_vec = m_mult.reindex(rebal).fillna(1.0).to_numpy(dtype=float)
    return {
        "rebal": rebal,
        "columns": target_syms,
        "elig": elig,
        "sig": sig,
        "m_vec": m_vec,
    }


def draw_h1_placebo_targets(
    h1_data: dict[str, Any],
    rng: np.random.Generator,
    *,
    columns: list[str] | None = None,
) -> pd.DataFrame:
    """Circularly shift each major's timing signal & crash multiplier within the split."""
    rebal = h1_data["rebal"]
    syms = h1_data["columns"]
    elig = h1_data["elig"]
    sig = h1_data["sig"]
    m_vec = h1_data["m_vec"]
    n_reb = len(rebal)
    out_cols = columns if columns is not None else list(syms)
    if n_reb <= 1:
        return fq_yaml._targets_frame({}, rebal, out_cols)

    min_shift = min(10, max(1, n_reb // 4))
    hi_shift = n_reb - min_shift
    if hi_shift <= min_shift:
        low, high = 1, max(2, n_reb)
    else:
        low, high = min_shift, hi_shift

    shift_m = int(rng.integers(low, high)) % n_reb
    m_shifted = np.roll(m_vec, shift_m)
    sig_shifted = np.empty_like(sig)
    for j in range(len(syms)):
        shift_j = int(rng.integers(low, high)) % n_reb
        sig_shifted[:, j] = np.roll(sig[:, j], shift_j)

    rows: dict[pd.Timestamp, dict[str, float]] = {}
    n_active_row = elig.sum(axis=1)
    for r, dn in enumerate(rebal):
        n_tot = int(n_active_row[r])
        if n_tot == 0:
            rows[dn] = {}
            continue
        m_t = float(m_shifted[r])
        rows[dn] = {
            syms[j]: round(m_t / n_tot, 6)
            for j in range(len(syms))
            if elig[r, j] and sig_shifted[r, j]
        }
    return fq_yaml._targets_frame(rows, rebal, out_cols)


def generate_h1_placebo_targets(
    panels_obj: panel.Panels,
    m_mult: pd.Series,
    dates: list[pd.Timestamp],
    rng: np.random.Generator,
    *,
    universe_filter: set[str] | None = None,
    lookback: int = 30,
    horizon: int = HORIZON,
    columns: list[str] | None = None,
) -> pd.DataFrame:
    """Convenience entry point generating one matched circular-shift H1 placebo target table."""
    filt = set(b1.MAJORS7) if universe_filter is None else universe_filter
    data = prepare_h1_placebo_data(
        panels_obj, m_mult, dates, universe_filter=filt, lookback=lookback, horizon=horizon
    )
    out_cols = list(panels_obj.mask.columns) if columns is None else columns
    return draw_h1_placebo_targets(data, rng, columns=sorted(out_cols))


def extract_h2_active_weeks(targets_1h: pd.DataFrame, trading_hours: int = 168) -> list[dict[str, Any]]:
    """Extract per-168h active week pair & hourly weight trajectories from H2 targets."""
    if targets_1h.empty:
        return []
    n_rows = len(targets_1h)
    active_weeks: list[dict[str, Any]] = []
    for start_pos in range(0, n_rows, trading_hours):
        end_pos = min(n_rows, start_pos + trading_hours)
        block = targets_1h.iloc[start_pos:end_pos]
        nz_cols = [c for c in block.columns if (block[c].abs() > 0.0).any()]
        if not nz_cols:
            continue
        if len(nz_cols) != 2:
            raise ValueError(f"Expected 2 active symbols in week block {start_pos}..{end_pos}, got {nz_cols}")
        s1, s2 = nz_cols[0], nz_cols[1]
        active_weeks.append(
            {
                "start": start_pos,
                "end": end_pos,
                "s1": s1,
                "s2": s2,
                "w1": block[s1].to_numpy(dtype=float).copy(),
                "w2": block[s2].to_numpy(dtype=float).copy(),
            }
        )
    return active_weeks


def generate_h2_placebo_targets(
    targets_1h: pd.DataFrame,
    alt_syms: list[str],
    rng: np.random.Generator,
    *,
    trading_hours: int = 168,
    active_weeks: list[dict[str, Any]] | None = None,
) -> pd.DataFrame:
    """Randomly swap traded pair + direction sign in each active week while preserving cadence."""
    if len(alt_syms) < 2:
        raise ValueError("Need at least 2 altcoins for H2 placebo pair draw")
    weeks = active_weeks if active_weeks is not None else extract_h2_active_weeks(targets_1h, trading_hours)
    arr = np.zeros(targets_1h.shape, dtype=float)
    col_to_idx = {c: idx for idx, c in enumerate(targets_1h.columns)}
    alt_pool = np.array(sorted(alt_syms), dtype=object)

    for wk in weeks:
        chosen = rng.choice(alt_pool, size=2, replace=False)
        r1, r2 = str(chosen[0]), str(chosen[1])
        flip = -1.0 if int(rng.integers(0, 2)) == 0 else 1.0
        s_i, e_i = int(wk["start"]), int(wk["end"])
        arr[s_i:e_i, col_to_idx[r1]] = flip * wk["w1"]
        arr[s_i:e_i, col_to_idx[r2]] = flip * wk["w2"]

    return pd.DataFrame(arr, index=targets_1h.index, columns=targets_1h.columns)


# ---------------------------------------------------------------------------
# Engine Execution & Paired Evaluation Helpers
# ---------------------------------------------------------------------------
def _clip_daily_bt(
    bt: dict[str, Any], eval_dates: list[pd.Timestamp], *, compute_full_metrics: bool = True
) -> dict[str, Any]:
    s_anchor = b1._utc(eval_dates[0])
    e_anchor = b1._utc(eval_dates[-1])
    clipped = bt["equity"].loc[s_anchor:e_anchor]
    if not clipped.index.equals(pd.DatetimeIndex([b1._utc(d) for d in eval_dates])):
        raise ValueError("Daily backtest equity dates mismatch expected evaluation dates")
    prior = bt["equity"].loc[bt["equity"].index < s_anchor]
    start_cap = float(prior.iloc[-1]) if len(prior) else INITIAL_CAPITAL
    out = dict(bt)
    out["equity"] = clipped
    out["start_cap"] = start_cap
    if compute_full_metrics:
        out["metrics"] = nt_engine.compute_metrics(clipped, periods_per_year=365, initial_capital=start_cap)
    return out


def run_daily_split(
    frames: dict[str, pd.DataFrame],
    targets: pd.DataFrame,
    eval_dates: list[pd.Timestamp],
    carry: nt_engine.CarryConfig,
    *,
    stop_pct: float | None = STOP_PCT,
    risk_overlay: nt_engine.PortfolioRiskOverlay | None = None,
) -> dict[str, Any]:
    """Run one 1d split via nt_engine.py with identical costs, carry, and stop settings."""
    if not eval_dates:
        raise ValueError("Empty daily evaluation split")
    overlay = risk_overlay
    if overlay is None and stop_pct is not None and stop_pct > 0:
        overlay = nt_engine.PortfolioRiskOverlay(long_stop_pct=stop_pct, short_stop_pct=stop_pct)
    return b1._run_daily(frames, targets, eval_dates, carry, stop_pct=stop_pct, risk_overlay=overlay)


def run_daily_pair(
    frames: dict[str, pd.DataFrame],
    targets_pair: list[pd.DataFrame],
    splits: list[list[pd.Timestamp]],
    carry: nt_engine.CarryConfig,
    *,
    stop_pct: float | None = STOP_PCT,
    overlays: list[nt_engine.PortfolioRiskOverlay] | None = None,
) -> list[dict[str, Any]]:
    return [
        run_daily_split(
            frames,
            tgt,
            dates,
            carry,
            stop_pct=stop_pct,
            risk_overlay=overlays[i] if overlays is not None else None,
        )
        for i, (tgt, dates) in enumerate(zip(targets_pair, splits))
    ]


def _extract_h2_split_bt(
    bt: dict[str, Any], split_dates: list[pd.Timestamp], *, compute_full_metrics: bool = True
) -> dict[str, Any]:
    s_1h = b1._utc(split_dates[0])
    e_1h = b1._utc(split_dates[-1]) + dt.timedelta(hours=23)
    eq_full = bt["equity"]
    if bt.get("bankrupt") or len(eq_full) < 2 or not np.isfinite(eq_full).all() or (eq_full <= 0).any():
        raise ValueError("Invalid/bankrupt 1h portfolio equity")
    eq_eval = eq_full.loc[s_1h:e_1h]
    expected_hours = len(split_dates) * 24
    if len(eq_eval) != expected_hours:
        raise ValueError(f"1h split expected {expected_hours} hourly bars, got {len(eq_eval)}")
    prior = eq_full.loc[eq_full.index < s_1h]
    start_cap = float(prior.iloc[-1]) if len(prior) else INITIAL_CAPITAL
    eq_daily = eq_eval.resample("1D").last().dropna()
    eq_daily.index = eq_daily.index.tz_convert("UTC").normalize()
    if not eq_daily.index.equals(pd.DatetimeIndex([b1._utc(d) for d in split_dates])):
        raise ValueError("Resampled 1h daily EOD dates mismatch expected split dates")

    out = dict(bt)
    out["hourly_equity"] = eq_eval
    out["hourly_metrics"] = dict(bt.get("metrics") or {})
    out["equity"] = eq_daily
    out["start_cap"] = start_cap
    if compute_full_metrics:
        out["metrics"] = nt_engine.compute_metrics(eq_daily, periods_per_year=365, initial_capital=start_cap)
    return out


def run_h2_1h_split(
    frames_1h: dict[str, pd.DataFrame],
    targets_1h: pd.DataFrame,
    split_dates: list[pd.Timestamp],
    carry: nt_engine.CarryConfig,
    *,
    risk_overlay: nt_engine.PortfolioRiskOverlay | None = None,
) -> dict[str, Any]:
    """Run one 1h split via PortfolioEngineSession and resample UTC EOD equity to 1d."""
    if not split_dates:
        raise ValueError("Empty 1h split dates")
    s_1h = b1._utc(split_dates[0])
    e_1h = b1._utc(split_dates[-1]) + dt.timedelta(hours=23)
    max_frame_ts = max(f.index.max() for f in frames_1h.values())
    nt_start = s_1h - dt.timedelta(days=2)
    nt_end = min(e_1h + dt.timedelta(days=2), max_frame_ts)
    trimmed = {
        s: f.loc[nt_start:nt_end]
        for s, f in frames_1h.items()
        if not f.loc[nt_start:nt_end].empty
    }
    cols = sorted(trimmed)
    tgt = b1._safe_targets(targets_1h, s_1h, cols)
    with nt_engine.PortfolioEngineSession(
        trimmed,
        market="crypto",
        bar_interval="1h",
        initial_capital=INITIAL_CAPITAL,
        execution="next_open",
        commission=COMMISSION,
        slippage=SLIPPAGE,
        carry=carry,
    ) as sess:
        bt = sess.run(tgt, risk_overlay=risk_overlay, compute_full_metrics=True)
    return _extract_h2_split_bt(bt, split_dates, compute_full_metrics=True)


def run_h2_1h_pair(
    frames_1h: dict[str, pd.DataFrame],
    targets_pair: list[pd.DataFrame],
    splits_1h: list[list[pd.Timestamp]],
    carry: nt_engine.CarryConfig,
    *,
    risk_overlay: nt_engine.PortfolioRiskOverlay | None = None,
) -> list[dict[str, Any]]:
    return [
        run_h2_1h_split(frames_1h, tgt, dates, carry, risk_overlay=risk_overlay)
        for tgt, dates in zip(targets_pair, splits_1h)
    ]


def _returns_pair(pair: list[dict[str, Any]]) -> list[pd.Series]:
    result = []
    for bt in pair:
        eq = bt["equity"]
        if bt.get("bankrupt") or len(eq) < 2 or not np.isfinite(eq).all() or (eq <= 0).any():
            raise ValueError("Invalid/bankrupt portfolio equity")
        result.append(eq.pct_change(fill_method=None).dropna())
    return result


def _summarize_pair_with_daily_and_hourly(pair: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize val/holdout/combined metrics using start_cap normalization."""
    returns = _returns_pair(pair)
    out: dict[str, Any] = {}
    for label, bt in zip(("val", "holdout"), pair):
        m = bt["metrics"]
        risk_stats = bt.get("risk_stats") or {}
        carry_stats = bt.get("carry") or {}
        item: dict[str, Any] = {
            "total_return": round(float(m["total_return"]), 6),
            "cagr": round(float(m.get("cagr", 0.0)), 6),
            "sharpe": round(float(m["sharpe"]), 3),
            "sortino": round(float(m["sortino"]), 3),
            "max_drawdown": round(float(m["max_drawdown"]), 6),
            "calmar": round(float(m["calmar"]), 3),
            "volatility": round(float(m.get("volatility", 0.0)), 6),
            "win_rate": round(float(m.get("win_rate", 0.0)), 6),
            "fills": int(bt["fill_count"]),
            "stops": int(risk_stats.get("stop_loss_count", 0)),
            "rolling_exits": int(risk_stats.get("rolling_exit_count", 0)),
            "dd_trims": int(risk_stats.get("dd_trim_count", 0)),
            "commission": round(float(bt["commission"]), 2),
            "funding": round(float(carry_stats.get("funding_paid", 0.0)), 2),
            "turnover": round(float(bt["turnover"]), 2),
        }
        if bt.get("hourly_metrics"):
            hm = bt["hourly_metrics"]
            item["sharpe_hourly"] = round(float(hm.get("sharpe", 0.0)), 3)
            item["n_hours"] = int(len(bt["hourly_equity"]))
        out[label] = item

    comb_r = pd.concat(returns)
    comb_eq = (1.0 + comb_r).cumprod() * INITIAL_CAPITAL
    cm = nt_engine.compute_metrics(comb_eq, periods_per_year=365, initial_capital=INITIAL_CAPITAL)
    combined: dict[str, Any] = {
        "n_days": int(len(comb_r)),
        "total_return": round(float(cm["total_return"]), 6),
        "cagr": round(float(cm.get("cagr", 0.0)), 6),
        "sharpe": round(float(cm["sharpe"]), 3),
        "sortino": round(float(cm["sortino"]), 3),
        "max_drawdown": round(float(cm["max_drawdown"]), 6),
        "calmar": round(float(cm["calmar"]), 3),
        "total_fills": sum(int(bt["fill_count"]) for bt in pair),
        "total_stops": sum(int((bt.get("risk_stats") or {}).get("stop_loss_count", 0)) for bt in pair),
        "total_commission": round(sum(float(bt["commission"]) for bt in pair), 2),
        "total_funding": round(sum(float((bt.get("carry") or {}).get("funding_paid", 0.0)) for bt in pair), 2),
        "total_turnover": round(sum(float(bt["turnover"]) for bt in pair), 2),
    }
    if all(bt.get("hourly_equity") is not None for bt in pair):
        hr_returns = pd.concat([bt["hourly_equity"].pct_change(fill_method=None).dropna() for bt in pair])
        hr_eq = (1.0 + hr_returns).cumprod() * INITIAL_CAPITAL
        hm_comb = nt_engine.compute_metrics(hr_eq, periods_per_year=8760, initial_capital=INITIAL_CAPITAL)
        combined["sharpe_hourly"] = round(float(hm_comb["sharpe"]), 3)
        combined["n_hours"] = sum(int(len(bt["hourly_equity"])) for bt in pair)
    out["combined"] = combined
    return out


def compute_blend_summary(r_cand_pair: list[pd.Series], r_base_pair: list[pd.Series]) -> dict[str, Any]:
    """Compute exact 50/50 daily capital blend metrics over aligned val & holdout returns."""
    blend_splits: list[pd.Series] = []
    aligned_base: list[pd.Series] = []
    for rc, rb in zip(r_cand_pair, r_base_pair):
        rb_a = rb.loc[rc.index]
        if not rc.index.equals(rb_a.index):
            raise ValueError("Return indices mismatch during 50/50 capital blend computation")
        aligned_base.append(rb_a)
        blend_splits.append(0.5 * rb_a + 0.5 * rc)

    out: dict[str, Any] = {}
    for label, rb_split, r_split in zip(("val", "holdout"), aligned_base, blend_splits):
        eq_s = (1.0 + r_split).cumprod() * INITIAL_CAPITAL
        m = nt_engine.compute_metrics(eq_s, periods_per_year=365, initial_capital=INITIAL_CAPITAL)
        eq_b = (1.0 + rb_split).cumprod() * INITIAL_CAPITAL
        mb = nt_engine.compute_metrics(eq_b, periods_per_year=365, initial_capital=INITIAL_CAPITAL)
        out[label] = {
            "n_days": int(len(r_split)),
            "total_return": round(float(m["total_return"]), 6),
            "sharpe": round(float(m["sharpe"]), 3),
            "sortino": round(float(m["sortino"]), 3),
            "max_drawdown": round(float(m["max_drawdown"]), 6),
            "calmar": round(float(m["calmar"]), 3),
            "base_total_return": round(float(mb["total_return"]), 6),
            "base_sharpe": round(float(mb["sharpe"]), 3),
            "base_max_drawdown": round(float(mb["max_drawdown"]), 6),
        }
    comb_b = pd.concat(aligned_base)
    comb_r = pd.concat(blend_splits)
    cm = nt_engine.compute_metrics((1.0 + comb_r).cumprod() * INITIAL_CAPITAL, periods_per_year=365, initial_capital=INITIAL_CAPITAL)
    cmb = nt_engine.compute_metrics((1.0 + comb_b).cumprod() * INITIAL_CAPITAL, periods_per_year=365, initial_capital=INITIAL_CAPITAL)
    out["combined"] = {
        "n_days": int(len(comb_r)),
        "total_return": round(float(cm["total_return"]), 6),
        "sharpe": round(float(cm["sharpe"]), 3),
        "sortino": round(float(cm["sortino"]), 3),
        "max_drawdown": round(float(cm["max_drawdown"]), 6),
        "calmar": round(float(cm["calmar"]), 3),
        "base_total_return": round(float(cmb["total_return"]), 6),
        "base_sharpe": round(float(cmb["sharpe"]), 3),
        "base_max_drawdown": round(float(cmb["max_drawdown"]), 6),
    }
    return out


# ---------------------------------------------------------------------------
# Spawned Placebo Worker Pool (Reusing One Session per Split per Batch)
# ---------------------------------------------------------------------------
_WORKER_CTX: dict[str, Any] = {}


def _close_worker_sessions() -> None:
    sessions = _WORKER_CTX.get("sessions") or {}
    for arm_sessions in sessions.values():
        for sess in arm_sessions:
            try:
                sess.dispose()
            except Exception:
                pass


def _init_placebo_worker(context: dict[str, Any]) -> None:
    global _WORKER_CTX
    _WORKER_CTX = dict(context)
    sessions: dict[str, list[nt_engine.PortfolioEngineSession]] = {}

    if "H1" in context.get("active_arms", ()):
        h1_frames = context["h1_frames"]
        h1_splits = context["h1_splits"]
        carry = context["carry"]
        h1_sess: list[nt_engine.PortfolioEngineSession] = []
        for dates in h1_splits:
            start_iso = (b1._utc(dates[0]) - dt.timedelta(days=2)).strftime("%Y-%m-%d")
            end_iso = (b1._utc(dates[-1]) + dt.timedelta(days=5)).strftime("%Y-%m-%d")
            trimmed = {s: f.loc[start_iso:end_iso] for s, f in h1_frames.items() if not f.loc[start_iso:end_iso].empty}
            h1_sess.append(
                nt_engine.PortfolioEngineSession(
                    trimmed,
                    market="crypto",
                    bar_interval="1d",
                    initial_capital=INITIAL_CAPITAL,
                    execution="next_open",
                    commission=COMMISSION,
                    slippage=SLIPPAGE,
                    carry=carry,
                )
            )
        sessions["H1"] = h1_sess

    if "H2" in context.get("active_arms", ()):
        f1h = context["frames_1h"]
        h2_splits = context["h2_splits"]
        carry = context["carry"]
        max_frame_ts = max(f.index.max() for f in f1h.values())
        h2_sess: list[nt_engine.PortfolioEngineSession] = []
        for dates in h2_splits:
            s_1h = b1._utc(dates[0])
            e_1h = b1._utc(dates[-1]) + dt.timedelta(hours=23)
            nt_start = s_1h - dt.timedelta(days=2)
            nt_end = min(e_1h + dt.timedelta(days=2), max_frame_ts)
            trimmed = {s: f.loc[nt_start:nt_end] for s, f in f1h.items() if not f.loc[nt_start:nt_end].empty}
            h2_sess.append(
                nt_engine.PortfolioEngineSession(
                    trimmed,
                    market="crypto",
                    bar_interval="1h",
                    initial_capital=INITIAL_CAPITAL,
                    execution="next_open",
                    commission=COMMISSION,
                    slippage=SLIPPAGE,
                    carry=carry,
                )
            )
        sessions["H2"] = h2_sess

    _WORKER_CTX["sessions"] = sessions
    atexit.register(_close_worker_sessions)


def _run_placebo_draw(task: tuple[str, int]) -> float:
    arm, draw = task
    ctx = _WORKER_CTX
    sess_list = ctx["sessions"][arm]
    rng = np.random.default_rng((SEED_H1 if arm == "H1" else SEED_H2) + draw)
    rets: list[pd.Series] = []

    if arm == "H1":
        overlay = nt_engine.PortfolioRiskOverlay(long_stop_pct=STOP_PCT, short_stop_pct=STOP_PCT)
        cols = sorted(ctx["h1_frames"])
        for sess, dates, h1_data in zip(sess_list, ctx["h1_splits"], ctx["h1_placebo_data"]):
            raw_tgt = draw_h1_placebo_targets(h1_data, rng, columns=cols)
            tgt = b1._safe_targets(raw_tgt, dates[0], cols)
            bt = sess.run(tgt, risk_overlay=overlay, compute_full_metrics=False)
            clipped = _clip_daily_bt(bt, dates, compute_full_metrics=False)
            rets.extend(_returns_pair([clipped]))
        base_rets = ctx["base_returns_h1"]
    else:
        alt_syms = ctx["h2_alt_syms"]
        cols = sorted(ctx["frames_1h"])
        for sess, dates, h2_tgt, active_wks in zip(
            sess_list, ctx["h2_splits"], ctx["h2_targets"], ctx["h2_active_weeks"]
        ):
            raw_tgt = generate_h2_placebo_targets(h2_tgt, alt_syms, rng, active_weeks=active_wks)
            tgt = b1._safe_targets(raw_tgt, b1._utc(dates[0]), cols)
            bt = sess.run(tgt, risk_overlay=None, compute_full_metrics=False)
            ext = _extract_h2_split_bt(bt, dates, compute_full_metrics=False)
            rets.extend(_returns_pair([ext]))
        base_rets = ctx["base_returns_h2"]

    return float(fq_yaml.paired_statistics(rets[0], rets[1], base_rets[0], base_rets[1])["mean_delta_raw"])


def placebo_distributions(context: dict[str, Any], placebo_n: int, workers: int) -> dict[str, list[float]]:
    """Run n matched full nt_engine placebos for active arms in spawn pools."""
    result: dict[str, list[float]] = {arm: [] for arm in ARM_SPECS}
    active_arms = list(context.get("active_arms", ()))
    if placebo_n <= 0 or not active_arms:
        return result
    tasks = [(arm, i) for arm in active_arms for i in range(placebo_n)]
    if workers == 1:
        _init_placebo_worker(context)
        try:
            values = [_run_placebo_draw(t) for t in tasks]
        finally:
            _close_worker_sessions()
    else:
        values = []
        batch_size = max(1, workers * PLACEBO_BATCH_PER_WORKER)
        t0 = time.monotonic()
        mp_ctx = multiprocessing.get_context("spawn")
        for start in range(0, len(tasks), batch_size):
            chunk = tasks[start:start + batch_size]
            with ProcessPoolExecutor(
                max_workers=workers,
                mp_context=mp_ctx,
                initializer=_init_placebo_worker,
                initargs=(context,),
            ) as pool:
                values.extend(pool.map(_run_placebo_draw, chunk))
            print(
                f"[placebo-108] {len(values)}/{len(tasks)} draws done ({time.monotonic() - t0:.1f}s)",
                file=sys.stderr,
                flush=True,
            )
    for (arm, _), val in zip(tasks, values):
        result[arm].append(val)
    return result


# ---------------------------------------------------------------------------
# Decision Gate & Ledger Persistence
# ---------------------------------------------------------------------------
def needs_replan(paired: dict[str, Any], verdict: str, candidate_summary: dict[str, Any] | None) -> bool:
    """Trigger re-plan on split-metric divergence OR non-positive standalone net return on pass."""
    week = paired.get("z_week")
    if paired.get("z_stat", 0.0) >= 1.0 and week is not None and week < 1.0:
        return True
    if verdict in ("screen_pass", "strong") and candidate_summary is not None:
        if float(candidate_summary["combined"]["total_return"]) <= 0.0:
            return True
    return False


def evaluate_arm(
    arm: str,
    candidate_pair: list[dict[str, Any]] | None,
    base_pair: list[dict[str, Any]] | None,
    placebo_deltas: list[float],
    *,
    invalid_reason: str | None = None,
) -> dict[str, Any]:
    k, change_type, idea_id = ARM_SPECS[arm]
    result: dict[str, Any] = {
        "planned_k": k,
        "change_type": change_type,
        "idea_id": idea_id,
        "z_k": incremental_filter.z_threshold(k),
        "counts_toward_k": False,
        "verdict": "invalid",
        "paired": {},
        "candidate": None,
        "blend_50_50": None,
        "requires_replan": False,
        "placebo": {"n": len(placebo_deltas), "percentile": None, "mean_deltas": placebo_deltas},
    }
    if invalid_reason is not None:
        result["invalid_reason"] = invalid_reason
        return result
    if candidate_pair is None or base_pair is None:
        result["invalid_reason"] = "data_or_backtest_failed"
        return result

    try:
        cand_r = _returns_pair(candidate_pair)
        raw_base_r = _returns_pair(base_pair)
        aligned_base_r = [rb.loc[rc.index] for rc, rb in zip(cand_r, raw_base_r)]
        paired = fq_yaml.paired_statistics(cand_r[0], cand_r[1], aligned_base_r[0], aligned_base_r[1])
        comb_c = pd.concat(cand_r)
        comb_b = pd.concat(aligned_base_r)
        paired["corr_with_base"] = float(comb_c.corr(comb_b)) if comb_c.std() > 0 and comb_b.std() > 0 else 0.0

        if not all(math.isfinite(d) for d in placebo_deltas):
            raise ValueError("Nonfinite placebo outcome")
        pct: float | None = None
        if placebo_deltas:
            pct = sum(d < paired["mean_delta_raw"] for d in placebo_deltas) / len(placebo_deltas)
            paired["placebo_pct"] = pct
        else:
            paired["placebo_pct"] = None

        cand_summary = _summarize_pair_with_daily_and_hourly(candidate_pair)
        blend_summary = compute_blend_summary(cand_r, aligned_base_r)
        verdict = ltw._compute_s1_verdict(
            z_stat=paired["z_stat"],
            z_k=result["z_k"],
            val_delta=paired["val_delta_raw"],
            ho_delta=paired["ho_delta_raw"],
            placebo_pct=pct,
            placebo_n=len(placebo_deltas),
            min_placebo_n=MIN_PLACEBO_DRAWS,
        )
        replan = needs_replan(paired, verdict, cand_summary)
        result.update(
            paired=paired,
            candidate=cand_summary,
            blend_50_50=blend_summary,
            counts_toward_k=True,
            verdict=verdict,
            requires_replan=replan,
            placebo_pct=pct,
        )
        result["placebo"]["percentile"] = pct
    except (ValueError, KeyError) as exc:
        result.update(verdict="invalid", counts_toward_k=False, invalid_reason=str(exc))
    return result


def write_ledger_results(result: dict[str, Any], *, ledger_path: Path | None = None) -> list[dict[str, Any]]:
    """Sequentially append valid K=19 (H1) and K=20 (H2) events to evolution ledger."""
    arms = result["arms"]
    if any(arms[a]["verdict"] == "invalid" or arms[a]["placebo"]["n"] < MIN_PLACEBO_DRAWS for a in ARM_SPECS):
        raise ValueError("Sequential K=19/20 ledger writes require both valid arms and >=200 placebos each")
    target_ledger = LEDGER if ledger_path is None else Path(ledger_path)
    rows: list[dict[str, Any]] = []
    for arm, (planned, change, idea) in ARM_SPECS.items():
        info = arms[arm]
        paired = info["paired"]
        blend_comb = (info.get("blend_50_50") or {}).get("combined", {})

        def build(k_now: int, _previous: list[dict[str, Any]]) -> dict[str, Any]:
            if k_now != planned:
                raise ValueError(f"Expected fq_crypto next_k={planned}, got {k_now}")
            return {
                "stage": "S1",
                "change_type": change,
                "idea_id": idea,
                "baseline_version": "ls_invvol_protected_v1_s20",
                "verdict": info["verdict"],
                "preregistered_K": planned,
                "planned_arm_K": planned,
                "actual_ledger_K": k_now,
                "delta": paired["mean_delta_raw"],
                "z": paired["z_stat"],
                "daily_z": paired["z_stat"],
                "z_week": paired["z_week"],
                "z_nw3": paired["z_nw3"],
                "n_days": paired["n_days"],
                "z_threshold": incremental_filter.z_threshold(planned),
                "val_delta": paired["val_delta_raw"],
                "holdout_delta": paired["ho_delta_raw"],
                "placebo_pct": info["placebo"]["percentile"],
                "placebo_n": info["placebo"]["n"],
                "requires_replan": info["requires_replan"],
                "combined_sharpe_base": result["baseline"]["combined"]["sharpe"],
                "combined_sharpe_cand": info["candidate"]["combined"]["sharpe"],
                "combined_maxdd_base": result["baseline"]["combined"]["max_drawdown"],
                "combined_maxdd_cand": info["candidate"]["combined"]["max_drawdown"],
                "blend_50_50_sharpe": blend_comb.get("sharpe"),
                "blend_50_50_maxdd": blend_comb.get("max_drawdown"),
                "prereg_path": str(PREREG.relative_to(REPO)),
                "prereg_sha256": PREREG_SHA256,
                "engine": f"nautilus_trader {nt_engine.nt_version()}",
            }

        rows.append(evolution_ledger.append_event(target_ledger, "fq_crypto", build))
    return rows


# ---------------------------------------------------------------------------
# Companion Non-K Diagnostics (D1 - D4)
# ---------------------------------------------------------------------------
def _majors_bh_targets(
    panels_obj: panel.Panels, dates: list[pd.Timestamp], cols: list[str], *, universe_filter: set[str]
) -> pd.DataFrame:
    rebal = [b1._naive(d) for d in dates[::HORIZON]]
    rows: dict[pd.Timestamp, dict[str, float]] = {}
    for dn in rebal:
        elig = panels_obj.mask.loc[dn] & panels_obj.mask.columns.isin(universe_filter)
        active = list(elig.index[elig])
        rows[dn] = {s: round(1.0 / len(active), 6) for s in active} if active else {}
    return fq_yaml._targets_frame(rows, rebal, cols)


def _btc_crash_multiplier(panels_obj: panel.Panels, crash_thresh: float = -0.15, mult: float = 0.5) -> pd.Series:
    btc = panels_obj.fields["close"]["BTCUSDT"].where(panels_obj.mask["BTCUSDT"]).dropna()
    dd = btc / btc.cummax() - 1.0
    return pd.Series(np.where(dd < crash_thresh, mult, 1.0), index=btc.index, dtype=float).reindex(
        panels_obj.mask.index
    ).fillna(1.0)


def _diagnostics(
    panels_obj: panel.Panels,
    z_base: pd.DataFrame,
    frames: dict[str, pd.DataFrame],
    splits: list[list[pd.Timestamp]],
    carry: nt_engine.CarryConfig,
    base_bundles: list[dict[str, Any]],
    base_pair: list[dict[str, Any]],
    h1_targets: list[pd.DataFrame],
    h1_pair: list[dict[str, Any]] | None,
    frames_1h: dict[str, pd.DataFrame],
    h2_targets: list[pd.DataFrame],
    h2_splits: list[list[pd.Timestamp]],
    h2_pair: list[dict[str, Any]] | None,
    h2_meta: list[dict[str, Any]],
) -> dict[str, Any]:
    cols = sorted(frames)
    majors = set(b1.MAJORS7)
    regimes = squeeze.compute_btc_regimes(frames["BTCUSDT"])
    vol30, atr14 = squeeze.precompute_causal_vol_atr(frames)
    tilted = [fq_yaml.build_split_targets(panels_obj, z_base, z_base, dates, regimes=regimes) for dates in splits]
    all4_overlays: dict[str, list[dict[str, Any]]] = {}
    for overlay_name, adaptive in (("ALL4_live_paper", True), ("ALL4_minus_vol_adaptive", False)):
        risks = []
        for b in tilted:
            meta = b["base_daily"]
            risks.append(
                nt_engine.PortfolioRiskOverlay(
                    long_stop_pct=STOP_PCT,
                    short_stop_pct=STOP_PCT,
                    horizon=HORIZON,
                    vol_adaptive_stop=adaptive,
                    drawdown_scale=True,
                    rolling_exit=True,
                    daily_pct={d.date(): w for d, w in meta["pct"].items()},
                    daily_targets={d.date(): w for d, w in meta["weights"].items()},
                    daily_excluded={d.date(): w for d, w in meta["excluded"].items()},
                    vol30=vol30 if adaptive else {},
                    atr14=atr14 if adaptive else {},
                )
            )
        all4_overlays[overlay_name] = run_daily_pair(
            frames, [b["targets"]["B_S20"] for b in tilted], splits, carry, overlays=risks
        )

    # D1: Netted 50/50 target weights (B_S20 + H1) & ALL4 references
    netted_50_50 = [
        0.5 * b["targets"]["B_S20"].reindex(columns=cols, fill_value=0.0)
        + 0.5 * h1_t.reindex(columns=cols, fill_value=0.0)
        for b, h1_t in zip(base_bundles, h1_targets)
    ]
    bt_netted = run_daily_pair(frames, netted_50_50, splits, carry, stop_pct=STOP_PCT)
    r_netted = _returns_pair(bt_netted)
    r_base = _returns_pair(base_pair)
    d1 = {
        "netted_50_50_B_S20_plus_H1": {
            "summary": _summarize_pair_with_daily_and_hourly(bt_netted),
            "paired_vs_B_S20": fq_yaml.paired_statistics(r_netted[0], r_netted[1], r_base[0], r_base[1]),
        },
        "ALL4_live_paper": _summarize_pair_with_daily_and_hourly(all4_overlays["ALL4_live_paper"]),
        "ALL4_minus_vol_adaptive": _summarize_pair_with_daily_and_hourly(all4_overlays["ALL4_minus_vol_adaptive"]),
    }

    # D2: H1 crash-multiplier sensitivity & Majors-7 EW buy-and-hold
    m_ew = b1.compute_c1_market_multiplier(panels_obj)
    m_btc = _btc_crash_multiplier(panels_obj)
    m_unit = pd.Series(1.0, index=panels_obj.mask.index, dtype=float)
    t_btc = [b1.build_c1_tsmom_targets(panels_obj, m_btc, d, universe_filter=majors) for d in splits]
    t_unscaled = [b1.build_c1_tsmom_targets(panels_obj, m_unit, d, universe_filter=majors) for d in splits]
    t_bh = [_majors_bh_targets(panels_obj, d, cols, universe_filter=majors) for d in splits]
    bt_btc = run_daily_pair(frames, t_btc, splits, carry, stop_pct=STOP_PCT)
    bt_unscaled = run_daily_pair(frames, t_unscaled, splits, carry, stop_pct=STOP_PCT)
    bt_bh_s20 = run_daily_pair(frames, t_bh, splits, carry, stop_pct=STOP_PCT)
    bt_bh_nostop = run_daily_pair(frames, t_bh, splits, carry, stop_pct=None)

    rebal_val = [b1._naive(d) for d in splits[0][::HORIZON]]
    rebal_ho = [b1._naive(d) for d in splits[1][::HORIZON]]
    d2 = {
        "crash_halved_days": {
            "EW100_val": f"{int((m_ew.loc[rebal_val] < 1.0).sum())}/{len(rebal_val)}",
            "EW100_holdout": f"{int((m_ew.loc[rebal_ho] < 1.0).sum())}/{len(rebal_ho)}",
            "BTC_val": f"{int((m_btc.loc[rebal_val] < 1.0).sum())}/{len(rebal_val)}",
            "BTC_holdout": f"{int((m_btc.loc[rebal_ho] < 1.0).sum())}/{len(rebal_ho)}",
        },
        "H1_BTC_cummax": _summarize_pair_with_daily_and_hourly(bt_btc),
        "H1_unscaled_m1": _summarize_pair_with_daily_and_hourly(bt_unscaled),
        "Majors7_EW_BH_S20": _summarize_pair_with_daily_and_hourly(bt_bh_s20),
        "Majors7_EW_BH_nostop": _summarize_pair_with_daily_and_hourly(bt_bh_nostop),
    }

    # D3: H2 with +/-20% STOP_MARKET, per-split attribution, and 50/50 vs ALL4 overlays
    h2_stop_overlay = nt_engine.PortfolioRiskOverlay(long_stop_pct=STOP_PCT, short_stop_pct=STOP_PCT)
    bt_h2_s20 = run_h2_1h_pair(frames_1h, h2_targets, h2_splits, carry, risk_overlay=h2_stop_overlay)
    r_h2_s20 = _returns_pair(bt_h2_s20)
    r_b_530 = [rb.loc[rh.index] for rb, rh in zip(r_base, r_h2_s20)]
    sym_attr = []
    for label, tgt in zip(("val", "holdout"), h2_targets):
        counts = (tgt.abs() > 0).sum()
        sym_attr.append({"split": label, "active_symbol_hours": {k: int(v) for k, v in counts[counts > 0].items()}})
    d3: dict[str, Any] = {
        "h2_split_meta": h2_meta,
        "h2_symbol_attribution": sym_attr,
        "H2_S20_stop": {
            "summary": _summarize_pair_with_daily_and_hourly(bt_h2_s20),
            "paired_vs_B_S20": fq_yaml.paired_statistics(r_h2_s20[0], r_h2_s20[1], r_b_530[0], r_b_530[1]),
        },
    }
    if h2_pair is not None:
        r_h2 = _returns_pair(h2_pair)
        for ov_name, ov_pair in all4_overlays.items():
            d3[f"blend_50_50_H2_with_{ov_name}"] = compute_blend_summary(r_h2, _returns_pair(ov_pair))

    # D4: 3-sleeve equal-capital blend (1/3 B_S20 + 1/3 H1 + 1/3 H2) & correlations
    d4: dict[str, Any] = {}
    if h1_pair is not None and h2_pair is not None:
        r_h1 = _returns_pair(h1_pair)
        r_h2 = _returns_pair(h2_pair)
        r_all4_live = _returns_pair(all4_overlays["ALL4_live_paper"])
        r_all4_novol = _returns_pair(all4_overlays["ALL4_minus_vol_adaptive"])
        blend3_splits = []
        base530_splits = []
        for rb, rh1, rh2 in zip(r_base, r_h1, r_h2):
            idx = rh2.index
            base530_splits.append(rb.loc[idx])
            blend3_splits.append((rb.loc[idx] + rh1.loc[idx] + rh2) / 3.0)
        eq_val = (1.0 + blend3_splits[0]).cumprod() * INITIAL_CAPITAL
        eq_ho = (1.0 + blend3_splits[1]).cumprod() * INITIAL_CAPITAL
        comb_3 = pd.concat(blend3_splits)
        eq_comb = (1.0 + comb_3).cumprod() * INITIAL_CAPITAL
        df_corr = pd.DataFrame(
            {
                "B_S20": pd.concat([r.loc[i.index] for r, i in zip(r_base, r_h2)]),
                "H1": pd.concat([r.loc[i.index] for r, i in zip(r_h1, r_h2)]),
                "H2": pd.concat(r_h2),
                "ALL4_live_paper": pd.concat([r.loc[i.index] for r, i in zip(r_all4_live, r_h2)]),
                "ALL4_minus_vol_adaptive": pd.concat([r.loc[i.index] for r, i in zip(r_all4_novol, r_h2)]),
            }
        )
        corr_dict = {
            r_k: {c_k: (round(float(v), 4) if math.isfinite(float(v)) else None) for c_k, v in row.items()}
            for r_k, row in df_corr.corr().to_dict().items()
        }
        d4 = {
            "blend_3_sleeve_summary": {
                "val": nt_engine.compute_metrics(eq_val, periods_per_year=365, initial_capital=INITIAL_CAPITAL),
                "holdout": nt_engine.compute_metrics(eq_ho, periods_per_year=365, initial_capital=INITIAL_CAPITAL),
                "combined": nt_engine.compute_metrics(eq_comb, periods_per_year=365, initial_capital=INITIAL_CAPITAL),
            },
            "blend_3_sleeve_paired_vs_B_S20": fq_yaml.paired_statistics(
                blend3_splits[0], blend3_splits[1], base530_splits[0], base530_splits[1]
            ),
            "pairwise_daily_correlations_530d": corr_dict,
        }

    return {
        "counts_toward_k": False,
        "D1_netted_and_ALL4": d1,
        "D2_h1_sensitivity_and_majors_bh": d2,
        "D3_h2_stop_attr_and_ALL4_blends": d3,
        "D4_3sleeve_blend_and_correlations": d4,
    }


# ---------------------------------------------------------------------------
# Top-Level Study Orchestrator
# ---------------------------------------------------------------------------
def run_study(
    *,
    placebo_n: int = 200,
    workers: int = 6,
    write_ledger: bool = False,
    panels_obj: panel.Panels | None = None,
    factors: list[dict[str, Any]] | None = None,
    frames_1h: dict[str, pd.DataFrame] | None = None,
    cache_dir: Path = DEFAULT_OUT_DIR,
    skip_snapshot_check: bool = False,
    ledger_path: Path | None = None,
) -> dict[str, Any]:
    """Execute frozen S1 evaluation for H1 (K=19) and H2 (K=20) on val+holdout."""
    t0 = time.monotonic()
    verify_prereg()
    if placebo_n < 0 or workers < 1:
        raise ValueError("placebo_n must be nonnegative and workers must be positive")
    if write_ledger and placebo_n < MIN_PLACEBO_DRAWS:
        raise ValueError(f"Formal S1 ledger write requires placebo_n >= {MIN_PLACEBO_DRAWS}")

    p_obj = panels_obj if panels_obj is not None else panel.load_panels("crypto", tier="all")
    frozen_factors = factors if factors is not None else b1.load_current_frozen_factors()
    masks = panel.make_splits(p_obj.mask.index, h=HORIZON, windows=p_obj.windows)
    val_dates = list(p_obj.mask.index[masks["val"]])
    max_dec = p_obj.mask.index.max() - dt.timedelta(days=1)
    ho_dates = [d for d in p_obj.mask.index[masks["holdout"]] if d <= max_dec]
    splits = [val_dates, ho_dates]
    if any(len(s) < 2 for s in splits):
        raise ValueError("Both evaluation splits require at least two decision dates")

    windows = {
        label: [str(dates[0].date()), str(dates[-1].date()), len(dates)]
        for label, dates in zip(("val", "holdout"), splits)
    }
    snapshot = {
        "start": str(p_obj.mask.index.min().date()),
        "end": str(p_obj.mask.index.max().date()),
        "days": len(p_obj.mask),
        "symbols": p_obj.mask.shape[1],
        "windows": windows,
    }
    if not skip_snapshot_check and snapshot != FROZEN_SNAPSHOT:
        raise ValueError(f"Frozen snapshot mismatch: {snapshot} != {FROZEN_SNAPSHOT}")

    f1h = frames_1h if frames_1h is not None else b1.load_or_fetch_nas_1h_train_frames(
        cache_path=(cache_dir / NAS_1H_CACHE_NAME if cache_dir is not None else None),
        start=BAR_1H_WARMUP_START,
        end=BAR_1H_MAX_END,
    )
    snap_1h = None
    if not skip_snapshot_check:
        snap_1h = verify_1h_snapshot(f1h)

    h2_cap_ts = pd.Timestamp(H2_HOLDOUT_CAP) if not skip_snapshot_check else (
        pd.Timestamp(str(max(f.index.max() for f in f1h.values()).date())) - dt.timedelta(days=1)
    )
    h2_ho_dates = [d for d in ho_dates if d <= h2_cap_ts]
    h2_splits = [val_dates, h2_ho_dates]
    if any(len(s) < 2 for s in h2_splits):
        raise ValueError("Insufficient H2 holdout dates before 1h frame cap")

    frames = fq_yaml.frames_from_panels(p_obj)
    carry = ltw._build_crypto_carry(p_obj)
    cols = sorted(frames)
    z_base = ensemble.ensemble_scores(frozen_factors, p_obj)

    base_bundles = [fq_yaml.build_split_targets(p_obj, z_base, z_base, d) for d in splits]
    base_targets = [b["targets"]["B_S20"] for b in base_bundles]

    m_ew = b1.compute_c1_market_multiplier(p_obj)
    majors = set(b1.MAJORS7)
    h1_targets = [
        b1.build_c1_tsmom_targets(p_obj, m_ew, d, universe_filter=majors, lookback=30, horizon=HORIZON)
        for d in splits
    ]

    h2_targets: list[pd.DataFrame] = []
    h2_meta: list[dict[str, Any]] = []
    for label, d_list in zip(("val", "holdout"), h2_splits):
        tgt1h, meta1h = b1.build_c6_1h_targets(f1h, d_list, method="eg")
        meta1h["split"] = label
        meta1h["n_days"] = len(d_list)
        h2_targets.append(tgt1h)
        h2_meta.append(meta1h)

    total_active_weeks = sum(int(m["active_weeks"]) for m in h2_meta)

    primary: dict[str, list[dict[str, Any]] | None] = {}
    errors: dict[str, str] = {}

    try:
        primary["B_S20"] = run_daily_pair(frames, base_targets, splits, carry, stop_pct=STOP_PCT)
        _returns_pair(primary["B_S20"])
    except Exception as exc:
        primary["B_S20"] = None
        errors["B_S20"] = f"{type(exc).__name__}: {exc}"

    try:
        primary["H1"] = run_daily_pair(frames, h1_targets, splits, carry, stop_pct=STOP_PCT)
        _returns_pair(primary["H1"])
    except Exception as exc:
        primary["H1"] = None
        errors["H1"] = f"{type(exc).__name__}: {exc}"

    if total_active_weeks == 0:
        primary["H2"] = None
        errors["H2"] = "zero_active_weeks_across_val_and_holdout"
    else:
        try:
            primary["H2"] = run_h2_1h_pair(f1h, h2_targets, h2_splits, carry, risk_overlay=None)
            _returns_pair(primary["H2"])
        except Exception as exc:
            primary["H2"] = None
            errors["H2"] = f"{type(exc).__name__}: {exc}"

    placebos: dict[str, list[float]] = {arm: [] for arm in ARM_SPECS}
    invalid_reasons: dict[str, str | None] = {arm: None for arm in ARM_SPECS}
    if total_active_weeks == 0:
        invalid_reasons["H2"] = "zero_active_weeks_across_val_and_holdout"
    if all(c.reindex(columns=cols, fill_value=0.0).equals(b.reindex(columns=cols, fill_value=0.0))
           for c, b in zip(h1_targets, base_targets)):
        invalid_reasons["H1"] = "candidate_targets_identical_to_baseline"

    if primary["B_S20"] is not None:
        r_base_full = _returns_pair(primary["B_S20"])
        active_arms = [
            arm for arm in ARM_SPECS
            if primary[arm] is not None and invalid_reasons[arm] is None
        ]
        h1_frames_subset = {s: frames[s] for s in sorted(majors) if s in frames}
        h1_placebo_data = [
            prepare_h1_placebo_data(p_obj, m_ew, d, universe_filter=majors, lookback=30, horizon=HORIZON)
            for d in splits
        ]
        h2_alt_syms = [s for s in sorted(f1h.keys()) if s != "BTCUSDT"]
        h2_active_weeks = [extract_h2_active_weeks(t) for t in h2_targets]
        r_base_530 = [rb.loc[rh.index] for rb, rh in zip(r_base_full, _returns_pair(primary["H2"]))] if primary["H2"] is not None else []
        ctx = {
            "active_arms": active_arms,
            "carry": carry,
            "h1_frames": h1_frames_subset,
            "h1_splits": splits,
            "h1_placebo_data": h1_placebo_data,
            "base_returns_h1": r_base_full,
            "frames_1h": f1h,
            "h2_splits": h2_splits,
            "h2_targets": h2_targets,
            "h2_alt_syms": h2_alt_syms,
            "h2_active_weeks": h2_active_weeks,
            "base_returns_h2": r_base_530,
        }
        try:
            placebos = placebo_distributions(ctx, placebo_n, workers)
        except Exception as exc:
            for arm in active_arms:
                primary[arm] = None
                errors[arm] = f"Placebo failed: {type(exc).__name__}: {exc}"
                invalid_reasons[arm] = errors[arm]

    arms = {
        arm: evaluate_arm(arm, primary[arm], primary["B_S20"], placebos[arm], invalid_reason=invalid_reasons[arm])
        for arm in ARM_SPECS
    }
    if arms["H2"].get("candidate") is not None:
        arms["H2"]["split_meta"] = h2_meta

    diagnostics: dict[str, Any] = {"counts_toward_k": False, "status": "skipped", "reason": "primary_backtest_failed"}
    if primary["B_S20"] is not None:
        try:
            diagnostics = _diagnostics(
                p_obj, z_base, frames, splits, carry, base_bundles, primary["B_S20"],
                h1_targets, primary["H1"], f1h, h2_targets, h2_splits, primary["H2"], h2_meta,
            )
        except Exception as exc:
            diagnostics = {"counts_toward_k": False, "status": "invalid", "reason": f"{type(exc).__name__}: {exc}"}

    result: dict[str, Any] = {
        "prereg_sha256": PREREG_SHA256,
        "factor_artifact_sha256": b1.ARTIFACT_SHA256_20261127,
        "factor_ids": [f["id"] for f in frozen_factors],
        "engine": f"nautilus_trader {nt_engine.nt_version()}",
        "elapsed_sec": round(time.monotonic() - t0, 2),
        "data_snapshot": snapshot,
        "snapshot_1h": snap_1h,
        "parameters": {
            "horizon": HORIZON,
            "stop_pct": STOP_PCT,
            "seed_h1": SEED_H1,
            "seed_h2": SEED_H2,
            "placebo_n": placebo_n,
            "execution": "next_open",
            "commission": COMMISSION,
            "slippage": SLIPPAGE,
            "initial_capital": INITIAL_CAPITAL,
            "periods_per_year": 365,
            "rf": 0.0,
        },
        "baseline": _summarize_pair_with_daily_and_hourly(primary["B_S20"]) if primary["B_S20"] is not None else None,
        "arms": arms,
        "backtest_errors": errors,
        "requires_replan": any(info["requires_replan"] for info in arms.values()),
        "diagnostics": diagnostics,
    }
    if write_ledger:
        result["ledger_rows"] = write_ledger_results(result, ledger_path=ledger_path)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--placebo-n", type=int, default=200)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--write-ledger", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args(argv)

    result = run_study(
        placebo_n=args.placebo_n,
        workers=args.workers,
        write_ledger=args.write_ledger,
        cache_dir=args.cache_dir,
    )
    output = json.dumps(evolution_ledger.json_safe(result), indent=2, ensure_ascii=False, allow_nan=False)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(output + "\n", encoding="utf-8")
    print(output)
    if any(info.get("verdict") == "invalid" for info in result.get("arms", {}).values()):
        return 1
    if result.get("requires_replan"):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
