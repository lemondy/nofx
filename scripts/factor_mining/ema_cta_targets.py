"""Causal H2 EMA6/EMA60 Vol20 CTA Target Generator (S2 Paper Observation).

Generates ``quant_targets_ema_cta.json`` in exact ``quant_targets.json`` v1
schema from nightly crypto daily OHLCV bars, matching ``H2`` in:
  docs/research/2026-12-12-crypto-ema6-60-cta-s1-prereg.md
  (PREREG_SHA256 = e8fbb96f75749e989c9a5bdef04f14acaadfcc1a5aac44a7ed84868f0920f785)

Signals & Sizing (100% causal <= as_of):
  - 10 liquid Binance USD-M majors
  - Direction: sign(EMA6 - EMA60), requiring >= 60 valid daily close bars
  - Base leg allocation: 30d inverse-volatility weighting (total gross <= 1.0,
    single-name cap <= 0.20), refreshed on any coin sign flip or every 7 days
  - Causal 20% annualized portfolio volatility targeting:
    scale = clip(0.20 / (port_vol20 * sqrt(365)), 0.25, 1.0)
"""
from __future__ import annotations

import argparse
import datetime as dt
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from . import data_fetch, panel, quant_targets, store

MAJORS: tuple[str, ...] = (
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "BNBUSDT",
    "XRPUSDT",
    "DOGEUSDT",
    "ADAUSDT",
    "AVAXUSDT",
    "LINKUSDT",
    "LTCUSDT",
)

OUTPUT_FILENAME = "quant_targets_ema_cta.json"
PARITY_ANCHOR = "2021-01-01"

DEFAULT_RULE: dict[str, Any] = {
    "name": "ema6_60_vol20_cta_v1",
    "quantile": 1.0,
    "long_gross": 1.0,
    "short_gross": 1.0,
    "max_name_weight": 0.20,
    "vol_window": 30,
    "long_only": False,
    "vol_target_ann": 0.20,
    "scale_min": 0.25,
    "scale_max": 1.0,
    "rebalance_days": 7,
}


def compute_cta_vol20_state(
    close_1d: pd.DataFrame,
    *,
    vol_target_ann: float = 0.20,
    scale_min: float = 0.25,
    scale_max: float = 1.0,
    max_name_weight: float = 0.20,
    rebal_days: int = 7,
) -> dict[str, Any] | None:
    """Compute causal EMA6/EMA60 Vol20 CTA weight history through latest bar."""
    cols = [s for s in MAJORS if s in close_1d.columns]
    if not cols or close_1d.empty:
        return None

    c = close_1d[cols].astype(float).where(lambda x: np.isfinite(x) & x.gt(0)).sort_index()
    if c.empty:
        return None

    ret_1d = c.pct_change(fill_method=None)
    ema6 = c.ewm(span=6, adjust=False).mean()
    ema60 = c.ewm(span=60, adjust=False).mean()
    vol30 = ret_1d.rolling(30, min_periods=20).std(ddof=1)
    valid_cnt = c.notna().cumsum()

    ready = (
        c.notna()
        & valid_cnt.ge(60)
        & np.isfinite(ema6)
        & np.isfinite(ema60)
        & np.isfinite(vol30)
        & vol30.gt(0)
    )
    anchor_ts = pd.Timestamp(PARITY_ANCHOR)
    if c.index[0] <= anchor_ts <= c.index[-1]:
        eval_dates = [d for d in c.index if d >= anchor_ts]
    else:
        min_ready = max(1, min(len(cols), 6))
        ready_counts = ready.sum(axis=1)
        ready_dates = ready_counts.index[ready_counts >= min_ready]
        if ready_dates.empty:
            return None
        eval_dates = [d for d in c.index if d >= ready_dates[0]]

    if not eval_dates:
        return None

    daily_raw: dict[pd.Timestamp, dict[str, float]] = {}
    rebal_events: dict[pd.Timestamp, tuple[str, dict[str, float], dict[str, int]]] = {}
    prev_sigs: dict[str, float] | None = None
    last_w: dict[str, float] = {sym: 0.0 for sym in cols}
    last_sigs_int: dict[str, int] = {sym: 0 for sym in cols}
    last_rebal_dt: pd.Timestamp | None = None

    for idx, d in enumerate(eval_dates):
        cur_sigs: dict[str, float] = {}
        cur_vols: dict[str, float] = {}
        for sym in cols:
            if bool(ready.at[d, sym]):
                diff = float(ema6.at[d, sym] - ema60.at[d, sym])
                sv = 1.0 if diff > 0 else (-1.0 if diff < 0 else 0.0)
                cur_sigs[sym] = sv
                if sv != 0.0:
                    cur_vols[sym] = float(vol30.at[d, sym])
            else:
                cur_sigs[sym] = 0.0

        flipped = prev_sigs is not None and cur_sigs != prev_sigs
        scheduled = idx % int(rebal_days) == 0
        trigger = (prev_sigs is None) or flipped or scheduled
        if trigger:
            reason = "initial" if prev_sigs is None else ("signal_flip" if flipped else "scheduled_7d")
            if not cur_vols:
                w_row = {sym: 0.0 for sym in cols}
            else:
                w_abs = quant_targets._capped_invvol(
                    pd.Series(cur_vols, dtype=float),
                    1.0,
                    float(max_name_weight),
                ).to_dict()
                w_row = {
                    sym: round(cur_sigs[sym] * float(w_abs.get(sym, 0.0)), 6)
                    for sym in cols
                }
            last_w = w_row
            last_sigs_int = {sym: int(cur_sigs[sym]) for sym in cols}
            last_rebal_dt = d
            rebal_events[d] = (reason, w_row, dict(last_sigs_int))
        else:
            last_sigs_int = {sym: int(cur_sigs[sym]) for sym in cols}

        prev_sigs = cur_sigs
        daily_raw[d] = last_w

    w_df = pd.DataFrame.from_dict(daily_raw, orient="index").reindex(columns=cols, fill_value=0.0).sort_index()
    sub_ret = ret_1d.reindex(w_df.index).fillna(0.0)
    r_proxy = (w_df.shift(1).fillna(0.0) * sub_ret).sum(axis=1)
    port_vol20 = r_proxy.rolling(20, min_periods=15).std(ddof=1) * math.sqrt(365.0)
    scales = (float(vol_target_ann) / port_vol20.clip(lower=1e-6)).clip(
        lower=float(scale_min),
        upper=float(scale_max),
    ).fillna(1.0)

    # Apply the causal scale locked at the most recent rebalance event (exact parity with H2)
    latest_d = eval_dates[-1]
    assert last_rebal_dt is not None
    rebal_reason, raw_w, _ = rebal_events[last_rebal_dt]
    active_scale = float(scales.loc[last_rebal_dt])
    latest_pv20 = float(port_vol20.loc[last_rebal_dt]) if np.isfinite(port_vol20.loc[last_rebal_dt]) else None

    scaled_w = {
        sym: round(active_scale * float(w), 6)
        for sym, w in raw_w.items()
        if round(active_scale * float(w), 6) != 0.0
    }
    return {
        "as_of": latest_d.strftime("%Y-%m-%d"),
        "last_rebalance_as_of": last_rebal_dt.strftime("%Y-%m-%d"),
        "rebalance_reason": rebal_reason if last_rebal_dt == latest_d else "hold",
        "weights": scaled_w,
        "vol_scale": round(active_scale, 6),
        "port_vol20_ann": round(latest_pv20, 6) if latest_pv20 is not None else None,
        "signals": last_sigs_int,
        "universe_cols": cols,
    }


def build_targets(
    root: Path = data_fetch.ROOT,
    *,
    as_of_date: str | None = None,
    now: dt.datetime | None = None,
    panels_obj: panel.Panels | None = None,
) -> dict[str, Any]:
    """Build ``quant_targets_ema_cta.json`` in strict quant_targets.json v1 schema."""
    root = Path(root)
    now_utc = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    generated_at = now_utc.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    rule = dict(DEFAULT_RULE)

    if panels_obj is None:
        panels_obj = panel.load_panels("crypto", root=root, tier="all")

    close_1d = panels_obj.fields["close"]
    if as_of_date is not None:
        cutoff = pd.Timestamp(as_of_date).normalize()
        close_1d = close_1d.loc[close_1d.index <= cutoff]

    state = compute_cta_vol20_state(
        close_1d,
        vol_target_ann=float(rule["vol_target_ann"]),
        scale_min=float(rule["scale_min"]),
        scale_max=float(rule["scale_max"]),
        max_name_weight=float(rule["max_name_weight"]),
        rebal_days=int(rule["rebalance_days"]),
    )
    if state is None:
        latest_str = close_1d.index[-1].strftime("%Y-%m-%d") if not close_1d.empty else ""
        return {
            "version": 1,
            "market": "crypto",
            "status": "insufficient_history",
            "reason": "EMA60/VOL30 预热样本不足 60 个交易日",
            "source": "ema_cta_targets",
            "generated_at": generated_at,
            "as_of": latest_str,
            "run_id": f"ema6-60-vol20-{latest_str or 'empty'}",
            "horizon": 1,
            "rule": rule,
            "factor_ids": ["EMA6", "EMA60", "VOL30", "PORT_VOL20"],
            "universe_size": len(MAJORS),
            "weights": {},
            "excluded": {},
            "pct": {},
        }

    missing = [s for s in MAJORS if s not in state["universe_cols"]]
    excluded = {s: "missing_daily_data" for s in missing}
    as_of = state["as_of"]
    return {
        "version": 1,
        "market": "crypto",
        "status": "ok",
        "reason": None,
        "source": "ema_cta_targets",
        "generated_at": generated_at,
        "as_of": as_of,
        "run_id": f"ema6-60-vol20-{as_of}",
        "horizon": 1,
        "rule": rule,
        "factor_ids": ["EMA6", "EMA60", "VOL30", "PORT_VOL20"],
        "universe_size": len(state["universe_cols"]),
        "weights": state["weights"],
        "excluded": excluded,
        "pct": {},
        "diagnostics": {
            "last_rebalance_as_of": state["last_rebalance_as_of"],
            "rebalance_reason": state["rebalance_reason"],
            "vol_scale": state["vol_scale"],
            "port_vol20_ann": state["port_vol20_ann"],
            "gross_exposure": round(sum(abs(v) for v in state["weights"].values()), 6),
            "signals": state["signals"],
        },
    }


def write_targets(
    root: Path = data_fetch.ROOT,
    *,
    as_of_date: str | None = None,
    now: dt.datetime | None = None,
    out_path: Path | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Build and atomically write ``crypto/quant_targets_ema_cta.json``."""
    root = Path(root)
    target = out_path if out_path is not None else (root / "crypto" / OUTPUT_FILENAME)
    doc = build_targets(root, as_of_date=as_of_date, now=now)
    store.write_json(target, doc)
    return target, doc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export H2 EMA6/EMA60 Vol20 CTA crypto targets")
    parser.add_argument("--root", type=Path, default=data_fetch.ROOT)
    parser.add_argument("--as-of", default=None, help="Optional YYYY-MM-DD cutoff")
    parser.add_argument("--write", action="store_true", help="Write crypto/quant_targets_ema_cta.json")
    args = parser.parse_args(argv)

    if args.write:
        path, doc = write_targets(args.root, as_of_date=args.as_of)
        print(f"wrote {path} (status={doc['status']}, as_of={doc['as_of']}, weights={len(doc['weights'])}, gross={doc.get('diagnostics', {}).get('gross_exposure')})")
    else:
        import json

        doc = build_targets(args.root, as_of_date=args.as_of)
        print(json.dumps(doc, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
