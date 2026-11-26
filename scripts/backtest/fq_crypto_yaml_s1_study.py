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
