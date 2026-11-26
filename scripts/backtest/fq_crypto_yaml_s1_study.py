"""Frozen fq_crypto YAML H1 (K=17) / H2 (K=18) offline S1 study.

All executions use nt_engine (NautilusTrader + QuantStats); importing this
module performs no data access. CLI ledger writes are opt-in and sequential.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import evolution_ledger, incremental_filter, ltw_crypto_study as ltw, nt_engine
from scripts.backtest import fq_crypto_squeeze_cooldown_study as squeeze
from scripts.factor_mining import ensemble, panel, quant_targets
from scripts.factor_mining.expr import evaluate_expr


REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-11-26-fq-crypto-yaml-tsrank-tranche-s1-prereg.md"
PREREG_SHA256 = "f317667c2912630d8d318425dca8680708f1e10dd6e6d2a2225192bd76e3e12b"
LEDGER = REPO / "data/evolution/ledger.jsonl"
SEED_H1 = 20261126
SEED_H2 = 20261127
MIN_PLACEBO_DRAWS = 200
INITIAL_CAPITAL = 100_000.0
COMMISSION = 0.0005
SLIPPAGE = 0.0003
STOP_PCT = 0.20
HORIZON = 3
ARTIFACT_SHA256 = {
    "zoo.json": "306ad9a974766c9d58670214862b96550b641bb301aaac9fe0b1c4fd0d881c3f",
    "ensemble.json": "42dac1d083886de28044d5e79e1821bf52e62c4b15654c71087e05703ff1354c",
}
ARM_SPECS = {
    "H1": (17, "E", "fq-crypto-yaml-ts-own-rank-v1"),
    "H2": (18, "C", "fq-crypto-yaml-overlapping-tranche-h3-v1"),
}


def verify_prereg() -> bytes:
    raw = PREREG.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: {digest} != {PREREG_SHA256}")
    return raw


def _utc(value) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def _naive(value) -> pd.Timestamp:
    return _utc(value).tz_localize(None)


def compute_ts_own_rank_scores(
    factors, panels_obj, window=364, min_history=182,
) -> pd.DataFrame:
    """Signed own-history mid-rank; the current observation never enters history.

    The rolling window counts calendar positions, then drops nonfinite history.
    Available factors receive equal weight independently at each asset/date.
    """
    if window < 1 or min_history < 1 or min_history > window:
        raise ValueError("Require 1 <= min_history <= window")
    total = np.zeros(panels_obj.mask.shape, dtype=float)
    count = np.zeros_like(total, dtype=int)
    for factor in factors:
        raw = (evaluate_expr(factor["expr"], panels_obj.fields) * factor["direction"])
        values = raw.reindex_like(panels_obj.mask).where(panels_obj.mask).to_numpy(dtype=float)
        for col in range(values.shape[1]):
            x = values[:, col]
            for t in range(min_history, len(x)):
                if not np.isfinite(x[t]):
                    continue
                hist = x[max(0, t - window):t]
                hist = hist[np.isfinite(hist)]
                n = len(hist)
                if n < min_history:
                    continue
                rank = (np.count_nonzero(hist < x[t]) + .5 * np.count_nonzero(hist == x[t]) + .5) / (n + 1.)
                total[t, col] += 2. * (rank - .5)
                count[t, col] += 1
    scores = np.full_like(total, np.nan)
    np.divide(total, count, out=scores, where=count > 0)
    return pd.DataFrame(scores, index=panels_obj.mask.index, columns=panels_obj.mask.columns)


def _target_from_scores(panels_obj, scores: pd.Series, date) -> dict:
    """Use exactly the existing study's four-decimal live-score snapshot."""
    d = _naive(date)
    row = scores.where(panels_obj.mask.loc[d] & np.isfinite(scores)).dropna()
    pct = row.rank(pct=True)
    entry = {"factor_ids": ["fq-crypto-h3"], "scores": {
        str(s): {"z": round(float(z), 4), "pct": round(float(pct[s]), 4)} for s, z in row.items()}}
    snap = {"as_of": d.strftime("%Y-%m-%d"), "run_id": "fq-yaml-s1", "horizons": {"3": entry}}
    return quant_targets.build_targets("crypto", snap, panels_obj, now=d + dt.timedelta(days=1))


def build_daily_targets(panels_obj, scores: pd.DataFrame, dates, *, regimes=None) -> dict:
    """Causal daily weights and rolling-exit metadata, including two warmup days.

    Only status=ok/nonempty dictionaries enter the tranche denominator. Metadata
    remains keyed by Timestamp here and is converted to date for native overlays.
    """
    daily = dict(weights={}, pct={}, excluded={}, status={})
    if not len(dates):
        return daily
    calendar = pd.date_range(_naive(dates[0]) - dt.timedelta(days=2), _naive(dates[-1]))
    close = panels_obj.fields["close"].reindex(columns=panels_obj.mask.columns)
    for d in calendar:
        if d not in panels_obj.mask.index or d not in scores.index:
            continue
        tgt = _target_from_scores(panels_obj, scores.loc[d], d)
        daily["status"][d] = tgt["status"]
        if tgt.get("status") != "ok" or not tgt.get("weights"):
            continue
        w = dict(tgt["weights"])
        if regimes is not None:
            w = squeeze._apply_go_regime_tilt(
                tgt, regime=regimes.get(d.date(), "unknown"), close_slice=close.loc[:d], date=d)
        daily["weights"][d] = w
        daily["pct"][d] = dict(tgt["pct"])
        daily["excluded"][d] = set(tgt["excluded"])
    return daily


def _targets_frame(rows: dict, dates, columns=None) -> pd.DataFrame:
    # Filling existing NaNs as well as missing columns is essential: absent names
    # mean liquidation, whereas NaN targets would keep stale positions in engine.
    df = pd.DataFrame.from_dict(rows, orient="index", dtype=float)
    df = df.reindex(index=list(dates), columns=columns).fillna(0.)
    df.index = pd.DatetimeIndex([_utc(d) for d in dates])
    return df.sort_index()


def build_overlapping_tranche_targets(daily_targets_by_date, dates, horizon=3) -> pd.DataFrame:
    if horizon < 1:
        raise ValueError("horizon must be positive")
    daily = {_naive(d): w for d, w in daily_targets_by_date.items() if w}
    columns = sorted({s for w in daily.values() for s in w})
    rows = {}
    for date in dates:
        d = _naive(date)
        active = [daily[u] for j in range(horizon) if (u := d - dt.timedelta(days=j)) in daily]
        w = {s: round(sum(t.get(s, 0.) for t in active) / len(active), 6)
             for s in columns} if active else {}
        rows[d] = {s: v for s, v in w.items() if v != 0.}
    return _targets_frame(rows, [_naive(d) for d in dates], columns)


def _vol30(panels_obj) -> pd.DataFrame:
    close = panels_obj.fields["close"].where(lambda x: np.isfinite(x) & x.gt(0))
    return close.pct_change(fill_method=None).rolling(30, min_periods=30).std(ddof=1)


def h1_placebo_scores(panels_obj, z_base, s_ts, date, rng, *, vol30=None) -> pd.Series:
    d = _naive(date)
    vol = (vol30 if vol30 is not None else _vol30(panels_obj)).loc[d]
    eligible = (panels_obj.mask.loc[d] & np.isfinite(vol) & vol.gt(0)
                & np.isfinite(z_base.loc[d]) & np.isfinite(s_ts.loc[d]))
    p_base = z_base.loc[d, eligible].rank(pct=True)
    p_h1 = s_ts.loc[d, eligible].rank(pct=True)
    return p_base + rng.permutation((p_h1 - p_base).to_numpy())


def generate_h1_placebo_targets(panels_obj, z_base, s_ts, dates, rng) -> pd.DataFrame:
    rows = {}
    vol = _vol30(panels_obj)
    for d in dates[::HORIZON]:
        scores = h1_placebo_scores(panels_obj, z_base, s_ts, d, rng, vol30=vol)
        tgt = _target_from_scores(panels_obj, scores, d)
        if tgt.get("status") == "ok" and tgt.get("weights"):
            rows[_naive(d)] = tgt["weights"]
    return _targets_frame(rows, sorted(rows), sorted(panels_obj.mask.columns))


def generate_h2_placebo_daily_targets(daily_targets_by_date, eligible_syms, anchor_set, rng) -> dict:
    """Randomize only intermediate tranche symbols, preserving signed weights.

    A single without-replacement sample for both sleeves guarantees that no
    replacement name can appear on both the long and short side of a tranche.
    """
    anchors = {_naive(d) for d in anchor_set}
    pools = {_naive(d): list(s) for d, s in eligible_syms.items()}
    result = {}
    for date, weights in sorted(daily_targets_by_date.items()):
        d = _naive(date)
        if d in anchors or not weights:
            result[d] = dict(weights)
            continue
        longs = [w for w in weights.values() if w > 0]
        shorts = [w for w in weights.values() if w < 0]
        pool = pools.get(d, [])
        n = len(longs) + len(shorts)
        if len(set(pool)) != len(pool) or len(pool) < n:
            raise ValueError(f"Insufficient unique H2 placebo universe at {d}: {len(set(pool))} < {n}")
        names = rng.choice(pool, size=n, replace=False)
        result[d] = dict(zip(names.tolist(), longs + shorts))
    return result


def _anchor_targets(daily, dates, columns, phase=0) -> pd.DataFrame:
    rows = {d: daily["weights"][d] for d in dates[phase::HORIZON] if d in daily["weights"]}
    return _targets_frame(rows, sorted(rows), columns)


def build_split_targets(panels_obj, z_base, s_ts, dates, *, regimes=None) -> dict:
    cols = sorted(panels_obj.mask.columns)
    base_daily = build_daily_targets(panels_obj, z_base, dates, regimes=regimes)
    h1_daily = build_daily_targets(panels_obj, s_ts, dates, regimes=regimes)
    vol = _vol30(panels_obj)
    eligible = {}
    for d in base_daily["weights"]:
        ok = panels_obj.mask.loc[d] & np.isfinite(z_base.loc[d]) & np.isfinite(vol.loc[d]) & vol.loc[d].gt(0)
        eligible[d] = list(panels_obj.mask.columns[ok])
    return {
        "dates": list(dates), "base_daily": base_daily, "h1_daily": h1_daily, "eligible": eligible,
        "targets": {"B_S20": _anchor_targets(base_daily, dates, cols),
                    "H1": _anchor_targets(h1_daily, dates, cols),
                    "H2": build_overlapping_tranche_targets(base_daily["weights"], dates).reindex(columns=cols, fill_value=0.)},
    }


def frames_from_panels(panels_obj) -> dict[str, pd.DataFrame]:
    fields = ("open", "high", "low", "close", "volume")
    frames = {}
    for sym in sorted(panels_obj.mask.columns):
        frame = pd.DataFrame({key: panels_obj.fields[key][sym] for key in fields}).dropna()
        frame.index = pd.DatetimeIndex(frame.index).tz_localize("UTC")
        if not frame.empty:
            frames[sym] = frame.astype(float)
    if not frames:
        raise ValueError("No usable local OHLCV frames")
    return frames


def run_split(frames, targets, dates, carry, *, risk_overlay=None) -> dict:
    if not dates:
        raise ValueError("Empty evaluation split")
    overlay = risk_overlay if risk_overlay is not None else nt_engine.PortfolioRiskOverlay(
        long_stop_pct=STOP_PCT, short_stop_pct=STOP_PCT)
    return squeeze._run_nt_with_overlay(
        frames, targets, eval_start=dates[0], eval_end=dates[-1], carry=carry, risk_overlay=overlay)


def paired_statistics(r_cand_val, r_cand_ho, r_base_val, r_base_ho) -> dict:
    deltas = []
    for cand, base in ((r_cand_val, r_base_val), (r_cand_ho, r_base_ho)):
        if not cand.index.equals(base.index) or not np.isfinite(cand).all() or not np.isfinite(base).all():
            raise ValueError("Candidate/baseline returns must have identical finite daily observations")
        deltas.append(cand - base)
    values = pd.concat(deltas)
    n = len(values)
    if n < 2 or any(d.empty for d in deltas):
        raise ValueError("Insufficient paired daily observations")
    mean = float(values.mean())
    se = float(values.std(ddof=1)) / math.sqrt(n)
    weekly = incremental_filter.weekly_statistics([(d.to_pydatetime(), float(v)) for d, v in values.items()])
    wse = weekly["se"]
    nw = ltw.newey_west_ols(values.to_numpy(), np.ones((n, 1)), lags=3)
    nw_z = float(nw["t"][0])
    return dict(n_days=n, mean_delta_raw=mean, val_delta_raw=float(deltas[0].mean()),
                ho_delta_raw=float(deltas[1].mean()), mean_delta_daily_bps=mean * 1e4,
                val_delta_daily_bps=float(deltas[0].mean()) * 1e4,
                ho_delta_daily_bps=float(deltas[1].mean()) * 1e4,
                z_stat=mean / se if se > 0 else 0.,
                z_week=mean / wse if wse is not None and wse > 0 else None,
                z_nw3=nw_z if math.isfinite(nw_z) else None, weekly=weekly)
