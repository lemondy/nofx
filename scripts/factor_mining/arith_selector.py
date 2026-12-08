"""Causal train-only arithmetic net-Sharpe, Sortino, and short-tail convexity selector.

Does not alter frozen `evaluate.py`. Evaluates candidates strictly on the `train`
mask (accepting both `accepted` and `candidate` zoo entries that passed train RankIC,
treating them uniformly without reading `val` status/metrics during scoring) and
deduplicates selected factors by train monthly net-return correlation.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from . import ensemble, evaluate
from .expr import evaluate_expr
from .sensitivity_20261028 import holding_funding


DEFAULT_POOL_LIMIT = 200
DEFAULT_MAX_FACTORS = 8
DEFAULT_MIN_NET_SHARPE = 0.50
DEFAULT_MIN_SORTINO = 0.60
DEFAULT_MIN_CVAR5 = -0.12
DEFAULT_MAX_CORR = 0.50
DEFAULT_CRYPTO_FUNDING_8H = 0.0001


def _train_pool(factors: list[dict[str, Any]], h: int, pool_limit: int | None) -> tuple[list[dict[str, Any]], int]:
    """Filter to train-IC-passing pool (`accepted` + `candidate`) sorted solely by train stats."""
    pool = []
    rejected_count = 0
    for f in factors:
        if int(f.get("horizon") or 0) != int(h):
            continue
        if f.get("status") not in ("accepted", "candidate"):
            rejected_count += 1
            continue
        pool.append(f)
    pool.sort(
        key=lambda f: (
            -float((f.get("train") or {}).get("ls_sharpe") or -1e9),
            -float((f.get("train") or {}).get("t") or -1e9),
            str(f.get("id") or ""),
        )
    )
    if pool_limit is not None and pool_limit > 0:
        pool = pool[:pool_limit]
    return pool, rejected_count


def _funded_train_net(
    values: pd.DataFrame,
    raw: pd.DataFrame,
    mask: pd.DataFrame,
    funding: pd.DataFrame | None,
    h: int,
    cfg: dict[str, Any],
) -> tuple[pd.Series, float]:
    """Evaluate non-overlapping holding-period funded arithmetic net returns on already-sliced train rows."""
    local_seg = pd.Series(True, index=values.index)
    eligible_vals = values.where(mask)
    span = eligible_vals.max(axis=1) - eligible_vals.min(axis=1)
    scale = eligible_vals.abs().max(axis=1).clip(lower=1.0)
    values = values.where(span > 10 * np.finfo(float).eps * scale, axis=0)

    base_net, turnover = evaluate.long_short(values, raw, mask, local_seg, h, cfg)
    if base_net.empty or funding is None:
        mean_turn = float(turnover.mean()) if len(turnover) else 0.0
        return base_net, mean_turn

    rates = funding.reindex(index=values.index, columns=values.columns)
    rates = rates.where(np.isfinite(rates), DEFAULT_CRYPTO_FUNDING_8H)
    accrued = holding_funding(rates, h).fillna(0.0).to_numpy()
    positions = np.flatnonzero(local_seg.to_numpy(dtype=bool))[::h]
    v = values.to_numpy()
    r = raw.to_numpy()
    u = mask.to_numpy()
    adj = []
    dates = []
    for i in positions:
        elig = u[i] & np.isfinite(v[i]) & np.isfinite(r[i])
        count = int(elig.sum())
        if count < max(15, cfg["min_names"]):
            continue
        order = np.argsort(np.where(elig, v[i], np.inf), kind="stable")
        sizes = np.full(5, count // 5)
        sizes[: count % 5] += 1
        short = order[: sizes[0]]
        long = order[count - sizes[-1] :]
        long_f = float(accrued[i, long].mean())
        short_f = float(accrued[i, short].mean())
        dates.append(values.index[i])
        adj.append(-long_f + short_f)
    if not adj or not base_net.index.equals(pd.DatetimeIndex(dates)):
        mean_turn = float(turnover.mean()) if len(turnover) else 0.0
        return base_net, mean_turn
    mean_turn = float(turnover.mean()) if len(turnover) else 0.0
    return base_net + np.asarray(adj, dtype=float), mean_turn


def train_arith_metrics(net: pd.Series, h: int, ppy: int) -> dict[str, Any]:
    """Compute strictly train-segment arithmetic Sharpe, Sortino, and CVaR5 tail loss."""
    arr = net.to_numpy(dtype=float)
    arr = arr[np.isfinite(arr)]
    n = len(arr)
    if n < 10:
        return {"n": int(n), "net_sharpe": -999.0, "sortino": -999.0, "cvar5": -1.0, "ann_ret": -1.0}
    ann = float(ppy) / float(h)
    mean = float(np.mean(arr))
    sd = float(np.std(arr, ddof=1))
    net_sharpe = (mean / sd * math.sqrt(ann)) if sd > 1e-15 else (-999.0 if mean <= 0 else 999.0)
    down = np.minimum(arr, 0.0)
    down_sd = float(np.sqrt(np.mean(down * down)))
    sortino = (mean / down_sd * math.sqrt(ann)) if down_sd > 1e-15 else (net_sharpe if mean > 0 else -999.0)
    tail_k = max(1, int(math.floor(n * 0.05)))
    cvar5 = float(np.mean(np.sort(arr)[:tail_k]))
    return {
        "n": int(n),
        "ann_ret": round(mean * ann, 6),
        "net_sharpe": round(net_sharpe, 4),
        "sortino": round(sortino, 4),
        "cvar5": round(cvar5, 6),
        "worst_period": round(float(np.min(arr)), 6),
    }


def _monthly_net_map(net: pd.Series) -> dict[str, float]:
    if net.empty:
        return {}
    monthly = net.resample("MS").mean().dropna()
    return {d.strftime("%Y-%m"): float(v) for d, v in monthly.items() if math.isfinite(float(v))}


def select_arith_factors(
    factors: list[dict[str, Any]],
    panels: Any,
    raw: pd.DataFrame,
    train_mask: pd.Series,
    *,
    h: int,
    cfg: dict[str, Any],
    values_cache: dict[str, pd.DataFrame] | None = None,
    pool_limit: int | None = DEFAULT_POOL_LIMIT,
    max_factors: int = DEFAULT_MAX_FACTORS,
    min_net_sharpe: float = DEFAULT_MIN_NET_SHARPE,
    min_sortino: float = DEFAULT_MIN_SORTINO,
    min_cvar5: float = DEFAULT_MIN_CVAR5,
    max_corr: float = DEFAULT_MAX_CORR,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Select orthogonal positive-net-Sharpe factors using train rows ONLY."""
    train = np.asarray(train_mask, dtype=bool)
    pool, rejected_ic = _train_pool(factors, h, pool_limit)
    if not train.any() or not pool:
        return [], {
            "pool_size": len(pool),
            "rejected_train_ic_pool": rejected_ic,
            "filtered_out": {},
            "dedup_dropped": [],
            "metrics": {},
        }

    # Slice strictly <= train_end BEFORE evaluating rolling expressions so warmup bars
    # before train_start stay available while val/holdout rows are completely excluded.
    train_dates = panels.mask.index[train]
    train_end = train_dates.max()
    tr_eval_fields = {k: v.loc[:train_end] for k, v in panels.fields.items()}
    tr_mask = panels.mask.loc[train]
    tr_raw = raw.loc[train]
    tr_funding = panels.fields["funding"].loc[train] if "funding" in panels.fields else None
    ppy = int(cfg.get("periods_per_year", 365))

    scored = []
    filtered_out: dict[str, str] = {}
    metrics_by_id: dict[str, dict[str, Any]] = {}

    for f in pool:
        fid = str(f["id"])
        direction = int(f.get("direction") or 1)
        if values_cache is not None and fid in values_cache:
            raw_vals = values_cache[fid].loc[train]
        else:
            raw_vals = evaluate_expr(f["expr"], tr_eval_fields).loc[train_dates]
        vals = raw_vals * direction
        net, mean_turn = _funded_train_net(vals, tr_raw, tr_mask, tr_funding, h, cfg)
        m = train_arith_metrics(net, h, ppy)
        m["turnover"] = round(mean_turn, 4)
        metrics_by_id[fid] = m

        reasons = []
        if m["net_sharpe"] < min_net_sharpe:
            reasons.append(f"net_sharpe={m['net_sharpe']}<{min_net_sharpe}")
        if m["sortino"] < min_sortino:
            reasons.append(f"sortino={m['sortino']}<{min_sortino}")
        if m["cvar5"] < min_cvar5:
            reasons.append(f"cvar5={m['cvar5']}<{min_cvar5}")
        if reasons:
            filtered_out[fid] = ";".join(reasons)
            continue

        scored.append((f, m, _monthly_net_map(net)))

    scored.sort(key=lambda item: (-item[1]["sortino"], -item[1]["net_sharpe"], str(item[0]["id"])))

    # Reuse ensemble._pair_monthly_corr on train monthly net returns
    selected: list[dict[str, Any]] = []
    kept_maps: list[dict[str, float]] = []
    dedup_dropped: list[str] = []
    for f, m, mmap in scored:
        if len(selected) >= max_factors:
            break
        dup = False
        for pmap in kept_maps:
            c = ensemble._pair_monthly_corr(mmap, pmap, min_overlap=8)
            if c is not None and math.isfinite(c) and abs(c) >= max_corr:
                dup = True
                break
        if dup:
            dedup_dropped.append(str(f["id"]))
            continue
        selected.append(f)
        kept_maps.append(mmap)

    return selected, {
        "pool_size": len(pool),
        "rejected_train_ic_pool": rejected_ic,
        "passing_before_dedup": len(scored),
        "filtered_out": filtered_out,
        "dedup_dropped": dedup_dropped,
        "selected_ids": [str(f["id"]) for f in selected],
        "metrics": {str(f["id"]): metrics_by_id[str(f["id"])] for f in selected},
    }
