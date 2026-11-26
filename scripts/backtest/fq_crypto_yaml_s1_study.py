"""Frozen fq_crypto YAML H1 (K=17) / H2 (K=18) offline S1 study.

All executions use nt_engine (NautilusTrader + QuantStats); importing this
module performs no data access. CLI ledger writes are opt-in and sequential.
CLI exits 1 for invalid primary backtests and 2 for the frozen split-metric
escalation; the complete JSON report is still emitted before either exit.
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
FROZEN_SNAPSHOT = dict(start="2019-09-08", end="2026-11-24", days=2635, symbols=100,
                       windows={"val": ["2025-05-29", "2026-05-23", 360],
                                "holdout": ["2026-05-29", "2026-11-23", 179]})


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
    """Exact §4.1 rank perturbation through the unmodified native target rule.

    The native short guards may change realized counts/gross between draws;
    post-filter exposure matching would change the frozen experiment.
    """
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
    Weight/count preservation applies per tranche, before cross-day netting.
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
    result = squeeze._run_nt_with_overlay(
        frames, targets, eval_start=dates[0], eval_end=dates[-1], carry=carry, risk_overlay=overlay)
    if not result["equity"].index.equals(pd.DatetimeIndex([_utc(d) for d in dates])):
        raise ValueError("Backtest did not produce every expected evaluation date")
    return result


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


def load_frozen_factors(root=None) -> list[dict]:
    root = Path(root) if root is not None else REPO / "data/factor_mining/crypto"
    docs = {}
    for filename, expected in ARTIFACT_SHA256.items():
        raw = (root / filename).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != expected:
            raise ValueError(f"Frozen factor artifact SHA-256 mismatch: {filename}: {digest} != {expected}")
        docs[filename] = json.loads(raw)
    ids = docs["ensemble.json"]["horizons"]["3"]["factor_ids"]
    # IDs can be reused across horizons: filter BEFORE constructing the lookup.
    lookup = {f["id"]: f for f in docs["zoo.json"]["factors"] if f["horizon"] == HORIZON}
    if not ids or any(fid not in lookup for fid in ids):
        raise ValueError("Frozen h=3 ensemble contains missing factors")
    return [{key: lookup[fid][key] for key in ("id", "horizon", "expr", "direction")} for fid in ids]


def _returns(pair) -> list[pd.Series]:
    result = []
    for bt in pair:
        equity = bt["equity"]
        if bt.get("bankrupt") or len(equity) < 2 or not np.isfinite(equity).all() or (equity <= 0).any():
            raise ValueError("Invalid/bankrupt portfolio equity")
        result.append(equity.pct_change(fill_method=None).dropna())
    return result


def _summary(pair) -> dict:
    result = squeeze._summarize_pair(*pair)
    returns = pd.concat(_returns(pair))
    combined = nt_engine.compute_metrics((1. + returns).cumprod() * INITIAL_CAPITAL,
                                         periods_per_year=365, initial_capital=INITIAL_CAPITAL)
    for label, bt in zip(("val", "holdout"), pair):
        result[label].update(sortino=bt["metrics"]["sortino"], calmar=bt["metrics"]["calmar"],
                             turnover=bt["turnover"])
    result["combined"].update(sortino=combined["sortino"],
                                total_turnover=sum(bt["turnover"] for bt in pair))
    return result


def _run_pair(frames, targets, splits, carry, overlays=None) -> list[dict]:
    return [run_split(frames, target, dates, carry,
                      risk_overlay=overlays[i] if overlays is not None else None)
            for i, (target, dates) in enumerate(zip(targets, splits))]


def needs_replan(paired) -> bool:
    week = paired.get("z_week")
    return paired.get("z_stat", 0.) >= 1. and week is not None and week < 1.


def evaluate_arm(arm, candidate_pair, base_pair, candidate_targets, base_targets, placebo_deltas) -> dict:
    k = ARM_SPECS[arm][0]
    pct = None
    result = dict(planned_k=k, z_k=incremental_filter.z_threshold(k), counts_toward_k=False,
                  verdict="invalid", paired={}, candidate=None, requires_replan=False,
                  placebo=dict(n=len(placebo_deltas), percentile=None, mean_deltas=placebo_deltas))
    if all(c.equals(b) for c, b in zip(candidate_targets, base_targets)):
        result["invalid_reason"] = "candidate_targets_identical_to_baseline"
        return result
    if candidate_pair is None or base_pair is None:
        result["invalid_reason"] = "data_or_backtest_failed"
        return result
    try:
        cand_r, base_r = _returns(candidate_pair), _returns(base_pair)
        paired = paired_statistics(*cand_r, *base_r)
        if not all(math.isfinite(d) for d in placebo_deltas):
            raise ValueError("Nonfinite placebo outcome")
        if placebo_deltas:
            pct = sum(d < paired["mean_delta_raw"] for d in placebo_deltas) / len(placebo_deltas)
        paired["placebo_pct"] = pct
        result.update(paired=paired, candidate=_summary(candidate_pair), counts_toward_k=True,
                      requires_replan=needs_replan(paired), placebo_pct=pct)
        result["placebo"]["percentile"] = pct
        result["verdict"] = ltw._compute_s1_verdict(
            z_stat=paired["z_stat"], z_k=result["z_k"], val_delta=paired["val_delta_raw"],
            ho_delta=paired["ho_delta_raw"], placebo_pct=pct, placebo_n=len(placebo_deltas),
            min_placebo_n=MIN_PLACEBO_DRAWS)
    except (ValueError, KeyError) as exc:
        result.update(verdict="invalid", counts_toward_k=False, invalid_reason=str(exc))
    return result


_PLACEBO_CONTEXT: dict[str, Any] = {}


def _init_placebo_worker(context) -> None:
    global _PLACEBO_CONTEXT
    _PLACEBO_CONTEXT = context


def _run_placebo_draw(task) -> float:
    arm, draw = task
    ctx = _PLACEBO_CONTEXT
    rng = np.random.default_rng((SEED_H1 if arm == "H1" else SEED_H2) + draw)
    targets = []
    for bundle in ctx["bundles"]:
        dates = bundle["dates"]
        if arm == "H1":
            target = generate_h1_placebo_targets(ctx["panels"], ctx["z_base"], ctx["s_ts"], dates, rng)
        else:
            randomized = generate_h2_placebo_daily_targets(
                bundle["base_daily"]["weights"], bundle["eligible"], set(dates[::HORIZON]), rng)
            target = build_overlapping_tranche_targets(randomized, dates).reindex(
                columns=ctx["columns"], fill_value=0.)
        targets.append(target)
    pair = _run_pair(ctx["frames"], targets, ctx["splits"], ctx["carry"])
    rets = _returns(pair)
    del pair, targets
    import gc
    gc.collect()
    return paired_statistics(*rets, *ctx["base_returns"])["mean_delta_raw"]


PLACEBO_BATCH_PER_WORKER = 8


def placebo_distributions(context, placebo_n, workers) -> dict[str, list[float]]:
    tasks = [(arm, i) for arm in context.get("active_arms", ARM_SPECS) for i in range(placebo_n)]
    result = {arm: [] for arm in ARM_SPECS}
    if not tasks:
        return result
    if workers == 1:
        _init_placebo_worker(context)
        values = [_run_placebo_draw(task) for task in tasks]
    else:
        import multiprocessing
        import sys
        import time
        values = []
        batch_size = max(1, workers * PLACEBO_BATCH_PER_WORKER)
        t0 = time.monotonic()
        for start in range(0, len(tasks), batch_size):
            chunk = tasks[start:start + batch_size]
            # Never fork a process containing an initialized native trading engine; recycle pools per batch to bound native memory without hitting CPython 3.12's max_tasks_per_child deadlock.
            with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn"),
                                     initializer=_init_placebo_worker, initargs=(context,)) as pool:
                values.extend(pool.map(_run_placebo_draw, chunk))
            print(f"[placebo] {len(values)}/{len(tasks)} draws done ({time.monotonic() - t0:.1f}s)",
                  file=sys.stderr, flush=True)
    for (arm, _), value in zip(tasks, values):
        result[arm].append(value)
    return result


def _diagnostics(panels_obj, z_base, s_ts, frames, splits, carry, bundles, primary) -> dict:
    phases = {"0": _summary(primary["B_S20"])}
    for phase in (1, 2):
        targets = [_anchor_targets(b["base_daily"], b["dates"], sorted(frames), phase) for b in bundles]
        phases[str(phase)] = _summary(_run_pair(frames, targets, splits, carry))
    phase_stats = {}
    for field in ("total_return", "sharpe", "max_drawdown", "total_commission",
                  "total_funding", "total_turnover", "total_fills"):
        values = [s["combined"][field] for s in phases.values()]
        phase_stats[field] = dict(mean=float(np.mean(values)), spread=float(max(values) - min(values)))
    regimes = squeeze.compute_btc_regimes(frames["BTCUSDT"])
    vol, atr = squeeze.precompute_causal_vol_atr(frames)
    tilted = [build_split_targets(panels_obj, z_base, s_ts, dates, regimes=regimes) for dates in splits]
    overlays = {}
    for name, adaptive in (("ALL4_live_paper", True), ("ALL4_minus_vol_adaptive", False)):
        summaries = {}
        for arm in ("B_S20", "H1", "H2"):
            risks = []
            for b in tilted:
                meta = b["h1_daily"] if arm == "H1" else b["base_daily"]
                risks.append(nt_engine.PortfolioRiskOverlay(
                    long_stop_pct=STOP_PCT, short_stop_pct=STOP_PCT, horizon=HORIZON,
                    vol_adaptive_stop=adaptive, drawdown_scale=True, rolling_exit=True,
                    daily_pct={d.date(): w for d, w in meta["pct"].items()},
                    daily_targets={d.date(): w for d, w in meta["weights"].items()},
                    daily_excluded={d.date(): w for d, w in meta["excluded"].items()},
                    vol30=vol if adaptive else {}, atr14=atr if adaptive else {}))
            summaries[arm] = _summary(_run_pair(frames, [b["targets"][arm] for b in tilted], splits, carry, risks))
        overlays[name] = summaries
    return dict(counts_toward_k=False, anchor_phases=dict(
        phases=phases, phase_mean_spread=phase_stats, H2=_summary(primary["H2"])), overlays=overlays)


def _nas_parity(frames, splits, bundles, carry) -> dict:
    cap = pd.Timestamp("2026-11-17")
    nas, _ = ltw._fetch_nas_crypto_frames(sorted(frames), start="2020-01-01", end="2026-11-18")
    missing = sorted(set(frames) - set(nas))
    if missing:
        return dict(enabled=True, counts_toward_k=False, status="invalid", missing_symbols=missing)
    cap = min(cap, _naive(max(f.index.max() for f in nas.values())) - dt.timedelta(days=1))
    dates = [[d for d in s if d <= cap] for s in splits]
    if any(len(s) < 2 for s in dates):
        return dict(enabled=True, counts_toward_k=False, status="invalid", reason="insufficient_capped_dates")
    books = {}
    for arm in ("B_S20", "H1", "H2"):
        targets = [b["targets"][arm].loc[:_utc(cap)] for b in bundles]
        books[arm] = {label: _summary(_run_pair(source, targets, dates, carry))
                      for label, source in (("local", frames), ("nas", nas))}
    return dict(enabled=True, counts_toward_k=False, status="ok", decision_cap=str(cap.date()),
                signal_source="frozen local panel; execution-price parity only", books=books)


def write_ledger_results(result) -> list[dict]:
    arms = result["arms"]
    # An invalid H1 consumes no K; the fixed K=18 H2 cannot follow it. Reject
    # both writes up front rather than leaving a knowingly incomplete pair.
    if any(arms[a]["verdict"] == "invalid" or arms[a]["placebo"]["n"] < MIN_PLACEBO_DRAWS for a in ARM_SPECS):
        raise ValueError("Sequential K=17/18 ledger writes require both valid arms and >=200 placebos each")
    rows = []
    for arm, (planned, change, idea) in ARM_SPECS.items():
        info = arms[arm]
        paired = info["paired"]

        def build(k_now, _previous):
            if k_now != planned:
                raise ValueError(f"Expected fq_crypto next_k={planned}, got {k_now}")
            return dict(stage="S1", change_type=change, idea_id=idea,
                        baseline_version="ls_invvol_protected_v1_s20", verdict=info["verdict"],
                        preregistered_K=planned, planned_arm_K=planned, actual_ledger_K=k_now,
                        delta=paired["mean_delta_raw"], z=paired["z_stat"], daily_z=paired["z_stat"],
                        z_week=paired["z_week"], z_nw3=paired["z_nw3"], n_days=paired["n_days"],
                        z_threshold=incremental_filter.z_threshold(planned),
                        val_delta=paired["val_delta_raw"], holdout_delta=paired["ho_delta_raw"],
                        placebo_pct=info["placebo"]["percentile"], placebo_n=info["placebo"]["n"],
                        requires_replan=info["requires_replan"],
                        combined_sharpe_base=result["baseline"]["combined"]["sharpe"],
                        combined_sharpe_cand=info["candidate"]["combined"]["sharpe"],
                        combined_maxdd_base=result["baseline"]["combined"]["max_drawdown"],
                        combined_maxdd_cand=info["candidate"]["combined"]["max_drawdown"],
                        prereg_path=str(PREREG.relative_to(REPO)), prereg_sha256=PREREG_SHA256,
                        engine=f"nautilus_trader {nt_engine.nt_version()}")

        rows.append(evolution_ledger.append_event(LEDGER, "fq_crypto", build))
    return rows


def run_study(*, placebo_n=200, workers=6, write_ledger=False, nas_parity=False) -> dict:
    verify_prereg()
    if placebo_n < 0 or workers < 1:
        raise ValueError("placebo_n must be nonnegative and workers must be positive")
    if write_ledger and placebo_n < MIN_PLACEBO_DRAWS:
        raise ValueError(f"Formal S1 ledger write requires placebo_n >= {MIN_PLACEBO_DRAWS}")
    panels_obj = panel.load_panels("crypto", tier="all")
    factors = load_frozen_factors()
    frames = frames_from_panels(panels_obj)
    carry = ltw._build_crypto_carry(panels_obj)
    masks = panel.make_splits(panels_obj.mask.index, h=HORIZON, windows=panels_obj.windows)
    val_dates = list(panels_obj.mask.index[masks["val"]])
    max_decision_naive = panels_obj.mask.index.max() - dt.timedelta(days=1)
    ho_dates = [d for d in panels_obj.mask.index[masks["holdout"]] if d <= max_decision_naive]
    splits = [val_dates, ho_dates]
    if any(len(s) < 2 for s in splits):
        raise ValueError("Both evaluation splits require at least two decision dates")
    windows = {label: [str(dates[0].date()), str(dates[-1].date()), len(dates)]
               for label, dates in zip(("val", "holdout"), splits)}
    snapshot = dict(start=str(panels_obj.mask.index.min().date()), end=str(panels_obj.mask.index.max().date()),
                    days=len(panels_obj.mask), symbols=panels_obj.mask.shape[1], windows=windows)
    if snapshot != FROZEN_SNAPSHOT:
        raise ValueError(f"Frozen snapshot differs from preregistration: {snapshot} != {FROZEN_SNAPSHOT}")
    z_base = ensemble.ensemble_scores(factors, panels_obj)
    s_ts = compute_ts_own_rank_scores(factors, panels_obj)
    bundles = [build_split_targets(panels_obj, z_base, s_ts, dates) for dates in splits]
    primary, errors = {}, {}
    for arm in ("B_S20", "H1", "H2"):
        try:
            primary[arm] = _run_pair(frames, [b["targets"][arm] for b in bundles], splits, carry)
            _returns(primary[arm])
        except Exception as exc:
            # A failed native run is evidence of invalidity, never a zero return.
            primary[arm] = None
            errors[arm] = f"{type(exc).__name__}: {exc}"
    base_targets = [b["targets"]["B_S20"] for b in bundles]
    placebos = {arm: [] for arm in ARM_SPECS}
    if primary["B_S20"] is not None:
        context = dict(panels=panels_obj, z_base=z_base, s_ts=s_ts, frames=frames, carry=carry,
                       splits=splits, columns=sorted(frames), bundles=bundles,
                       base_returns=_returns(primary["B_S20"]), active_arms=[arm for arm in ARM_SPECS
                       if primary[arm] is not None and not all(
                           b["targets"][arm].equals(b["targets"]["B_S20"]) for b in bundles)])
        try:
            placebos = placebo_distributions(context, placebo_n, workers)
        except Exception as exc:
            for arm in context["active_arms"]:
                primary[arm] = None
                errors[arm] = f"Placebo failed: {type(exc).__name__}: {exc}"
    arms = {arm: evaluate_arm(arm, primary[arm], primary["B_S20"],
                             [b["targets"][arm] for b in bundles], base_targets, placebos[arm])
            for arm in ARM_SPECS}
    diagnostics = dict(counts_toward_k=False, status="invalid", reason="primary_backtest_failed")
    if all(pair is not None for pair in primary.values()):
        try:
            diagnostics = _diagnostics(panels_obj, z_base, s_ts, frames, splits, carry, bundles, primary)
        except Exception as exc:
            diagnostics = dict(counts_toward_k=False, status="invalid", reason=f"{type(exc).__name__}: {exc}")
    parity = dict(enabled=False)
    if nas_parity:
        try:
            parity = _nas_parity(frames, splits, bundles, carry)
        except Exception as exc:
            parity = dict(enabled=True, counts_toward_k=False, status="invalid", reason=f"{type(exc).__name__}: {exc}")
    result = dict(prereg_sha256=PREREG_SHA256, factor_artifact_sha256=ARTIFACT_SHA256,
                  factor_ids=[f["id"] for f in factors], engine=f"nautilus_trader {nt_engine.nt_version()}",
                  data_source="local panel.load_panels(crypto, tier=all)",
                  data_snapshot=snapshot, windows=windows,
                  parameters=dict(window=364, min_history=182, horizon=HORIZON, stop_pct=STOP_PCT,
                                  seed_h1=SEED_H1, seed_h2=SEED_H2, placebo_n=placebo_n,
                                  execution="next_open", commission=COMMISSION, slippage=SLIPPAGE,
                                  initial_capital=INITIAL_CAPITAL, periods_per_year=365, rf=0.),
                  baseline=_summary(primary["B_S20"]) if primary["B_S20"] is not None else None,
                  arms=arms, backtest_errors=errors,
                  requires_replan=any(info["requires_replan"] for info in arms.values()),
                  diagnostics=diagnostics, nas_parity=parity)
    if write_ledger:
        result["ledger_rows"] = write_ledger_results(result)
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--placebo-n", type=int, default=200)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--write-ledger", action="store_true")
    parser.add_argument("--nas-parity", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    result = run_study(placebo_n=args.placebo_n, workers=args.workers,
                       write_ledger=args.write_ledger, nas_parity=args.nas_parity)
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
