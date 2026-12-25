"""Causal BTC/ETH 4h Donchian 40/20 + Volatility-Targeted Target Generator.

Single-source-of-truth module shared by:
  - Offline S1 study: scripts/backtest/crypto_donchian_4h_vol_s1_study.py
  - Live S2 paper trader: quant_targets_donchian_4h.json (updated every 4h)

Rule (100% causal <= latest closed 4h bar):
  - Universe: BTCUSDT, ETHUSDT (Binance USD-M perpetuals), slot weight 0.50 each (long-only)
  - Donchian 40/20 on closed 4h bars:
      enter (1) when close[t] > max(high[t-40:t-1])
      exit  (0) when close[t] < min(low[t-20:t-1])
  - Per-asset 180-bar (30d) realized volatility scaling:
      ann_vol = std(ret_4h, 180, min_periods=120, ddof=1) * sqrt(2190)
      scale   = clip(vol_target_ann / ann_vol, 0.25, 1.0)
      weight  = round(0.50 * state * scale, 6)
  - Anti-churn lock: weights refresh only on any symbol flip, initial valid bar,
    or every 42 bars (7 days).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
from pathlib import Path
import sys
import time
from typing import Any

import numpy as np
import pandas as pd

from . import data_fetch, store

SYMBOLS: tuple[str, ...] = ("BTCUSDT", "ETHUSDT")
OUTPUT_FILENAME = "quant_targets_donchian_4h.json"
DEFAULT_VOL_TARGET = 0.25
BARS_PER_YEAR_4H = 365 * 6  # 2190


def compute_donchian_4h_vol_history(
    frames_4h: dict[str, pd.DataFrame],
    *,
    vol_target_ann: float = DEFAULT_VOL_TARGET,
    entry_n: int = 40,
    exit_n: int = 20,
    vol_bars: int = 180,
    min_vol_bars: int = 120,
    scale_min: float = 0.25,
    scale_max: float = 1.0,
    rebal_bars: int = 42,
    eval_start: str | pd.Timestamp | None = None,
    slot_weight: float = 0.50,
    unscaled: bool = False,
) -> tuple[pd.DataFrame, dict[str, Any] | None]:
    """Compute strictly causal 4h Donchian 40/20 + per-asset vol-scaled weights."""
    cols = [s for s in SYMBOLS if s in frames_4h and not frames_4h[s].empty]
    if not cols:
        return pd.DataFrame(), None

    norm: dict[str, pd.DataFrame] = {}
    all_idx: set[pd.Timestamp] = set()
    for sym in cols:
        df = frames_4h[sym][["open", "high", "low", "close"]].astype(float).copy()
        idx = pd.DatetimeIndex(pd.to_datetime(df.index))
        idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
        df.index = idx
        df = df[~df.index.duplicated(keep="last")].sort_index()
        norm[sym] = df
        all_idx.update(df.index)

    master_idx = pd.DatetimeIndex(sorted(all_idx))
    if master_idx.empty:
        return pd.DataFrame(), None

    t0: pd.Timestamp | None = None
    if eval_start is not None:
        t0 = pd.Timestamp(eval_start)
        t0 = t0.tz_localize("UTC") if t0.tz is None else t0.tz_convert("UTC")

    # Precompute causal indicators per symbol aligned to master_idx
    sig_df = pd.DataFrame(0, index=master_idx, columns=cols, dtype=int)
    vol_df = pd.DataFrame(np.nan, index=master_idx, columns=cols, dtype=float)
    ready_df = pd.DataFrame(False, index=master_idx, columns=cols, dtype=bool)

    for sym in cols:
        df = norm[sym]
        upper = df["high"].rolling(entry_n, min_periods=entry_n).max().shift(1)
        lower = df["low"].rolling(exit_n, min_periods=exit_n).min().shift(1)
        ann_vol = df["close"].pct_change(fill_method=None).rolling(
            vol_bars, min_periods=min_vol_bars
        ).std(ddof=1) * math.sqrt(BARS_PER_YEAR_4H)

        cl_arr = df["close"].to_numpy(dtype=float)
        up_arr = upper.to_numpy(dtype=float)
        lo_arr = lower.to_numpy(dtype=float)
        vl_arr = ann_vol.to_numpy(dtype=float)
        idx = df.index
        st_arr = np.zeros(len(df), dtype=int)
        rd_arr = np.zeros(len(df), dtype=bool)
        state = 0
        for i in range(len(df)):
            if t0 is not None and idx[i] < t0:
                st_arr[i] = 0
                rd_arr[i] = False
                continue
            has_chan = math.isfinite(cl_arr[i]) and math.isfinite(up_arr[i]) and math.isfinite(lo_arr[i])
            has_vol = unscaled or (math.isfinite(vl_arr[i]) and vl_arr[i] > 0.0)
            if not (has_chan and has_vol):
                st_arr[i] = 0
                rd_arr[i] = False
                continue
            rd_arr[i] = True
            if state == 0:
                if cl_arr[i] > up_arr[i]:
                    state = 1
            else:
                if cl_arr[i] < lo_arr[i]:
                    state = 0
            st_arr[i] = state

        sig_df[sym] = pd.Series(st_arr, index=idx).reindex(master_idx).ffill().fillna(0).astype(int)
        vol_df[sym] = ann_vol.reindex(master_idx)
        ready_df[sym] = pd.Series(rd_arr, index=idx).reindex(master_idx).fillna(False).astype(bool)

    eval_mask = (master_idx >= t0) if t0 is not None else np.ones(len(master_idx), dtype=bool)
    eval_idx = master_idx[eval_mask]
    any_ready = ready_df.loc[eval_idx].any(axis=1)
    if not any_ready.any():
        return pd.DataFrame(0.0, index=master_idx, columns=cols, dtype=float), None

    first_ready_pos = int(np.argmax(any_ready.to_numpy()))
    active_idx = eval_idx[first_ready_pos:]

    out = pd.DataFrame(0.0, index=master_idx, columns=cols, dtype=float)
    prev_sigs: dict[str, int] | None = None
    last_w: dict[str, float] = {sym: 0.0 for sym in cols}
    last_scales: dict[str, float] = {sym: 1.0 for sym in cols}
    last_vols: dict[str, float | None] = {sym: None for sym in cols}
    last_rebal_ts: pd.Timestamp | None = None
    last_rebal_reason = "initial"

    for k, ts in enumerate(active_idx):
        cur_sigs = {sym: int(sig_df.at[ts, sym]) for sym in cols}
        flipped = prev_sigs is not None and cur_sigs != prev_sigs
        scheduled = (k % int(rebal_bars)) == 0
        if (prev_sigs is None) or flipped or scheduled:
            reason = "initial" if prev_sigs is None else ("signal_flip" if flipped else "scheduled_7d")
            w_row: dict[str, float] = {}
            scales_row: dict[str, float] = {}
            vols_row: dict[str, float | None] = {}
            for sym in cols:
                av = float(vol_df.at[ts, sym]) if np.isfinite(vol_df.at[ts, sym]) else float("nan")
                vols_row[sym] = round(av, 6) if math.isfinite(av) else None
                if unscaled:
                    sc = 1.0
                elif math.isfinite(av) and av > 0.0:
                    sc = min(float(scale_max), max(float(scale_min), float(vol_target_ann) / av))
                else:
                    sc = float(scale_min)
                scales_row[sym] = round(sc, 6)
                w_row[sym] = round(float(slot_weight) * cur_sigs[sym] * sc, 6)
            last_w = w_row
            last_scales = scales_row
            last_vols = vols_row
            last_rebal_ts = ts
            last_rebal_reason = reason
        prev_sigs = cur_sigs
        for sym in cols:
            out.at[ts, sym] = last_w[sym]

    latest_ts = active_idx[-1]
    assert last_rebal_ts is not None
    final_weights = {sym: float(last_w[sym]) for sym in cols if abs(float(last_w[sym])) > 0.0}
    vol_pct = int(round(float(vol_target_ann) * 100))
    last_bar_utc = latest_ts.strftime("%Y-%m-%dT%H:00Z")
    latest_state = {
        "as_of": latest_ts.strftime("%Y-%m-%d"),
        "last_bar_utc": last_bar_utc,
        "last_rebalance_bar_utc": last_rebal_ts.strftime("%Y-%m-%dT%H:00Z"),
        "rebalance_reason": last_rebal_reason if last_rebal_ts == latest_ts else "hold",
        "run_id": f"donchian-4h-vol{vol_pct}-{last_bar_utc}",
        "weights": final_weights,
        "signals": {sym: int(sig_df.at[latest_ts, sym]) for sym in cols},
        "vol_scales": last_scales,
        "ann_vols": last_vols,
        "gross_exposure": round(sum(abs(v) for v in final_weights.values()), 6),
        "universe_cols": cols,
        "bars_used": {sym: int(len(norm[sym])) for sym in cols},
    }
    return out, latest_state


def _fetch_binance_4h_http(symbol: str, *, limit: int = 300, http: data_fetch.Http | None = None) -> pd.DataFrame:
    client = http or data_fetch.Http(spacing=0.2)
    url = f"{data_fetch.FAPI}/fapi/v1/klines?symbol={symbol}&interval=4h&limit={int(limit)}"
    rows = client.get(url)
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"Empty Binance 4h klines for {symbol}")
    now_ms = int(time.time() * 1000)
    closed = [r for r in rows if int(r[6]) < now_ms]
    if not closed:
        raise RuntimeError(f"No closed Binance 4h klines for {symbol}")
    idx = pd.to_datetime([int(r[0]) for r in closed], unit="ms", utc=True)
    df = pd.DataFrame(
        {
            "open": [float(r[1]) for r in closed],
            "high": [float(r[2]) for r in closed],
            "low": [float(r[3]) for r in closed],
            "close": [float(r[4]) for r in closed],
            "volume": [float(r[5]) for r in closed],
        },
        index=idx,
    )
    return df[~df.index.duplicated(keep="last")].sort_index()


def _fetch_nas_4h(symbol: str, *, limit: int = 300) -> pd.DataFrame:
    from scripts.backtest import nas_klines

    rows = nas_klines.fetch_crypto_bars(symbol, "4h", fmt="dict", limit=int(limit))
    if not rows:
        raise RuntimeError(f"Empty NAS MySQL 4h bars for {symbol}")
    idx = pd.to_datetime([int(r["open_time"]) for r in rows], unit="ms", utc=True)
    df = pd.DataFrame(
        {
            "open": [float(r["open"]) for r in rows],
            "high": [float(r["high"]) for r in rows],
            "low": [float(r["low"]) for r in rows],
            "close": [float(r["close"]) for r in rows],
            "volume": [float(r["volume"]) for r in rows],
        },
        index=idx,
    )
    return df[~df.index.duplicated(keep="last")].sort_index()


def fetch_latest_4h_frames(
    symbols: tuple[str, ...] = SYMBOLS,
    *,
    limit: int = 300,
    source: str = "hybrid",
) -> tuple[dict[str, pd.DataFrame], dict[str, str]]:
    """Fetch closed 4h bars from Binance HTTP, falling back to NAS MySQL in hybrid mode."""
    frames: dict[str, pd.DataFrame] = {}
    sources_used: dict[str, str] = {}
    http = data_fetch.Http(spacing=0.2) if source in ("hybrid", "http") else None
    for sym in symbols:
        if source == "nas-mysql":
            frames[sym] = _fetch_nas_4h(sym, limit=limit)
            sources_used[sym] = "nas-mysql"
            continue
        try:
            frames[sym] = _fetch_binance_4h_http(sym, limit=limit, http=http)
            sources_used[sym] = "binance-http"
        except Exception as exc:
            if source == "http":
                raise
            print(f"[donchian_4h_targets] WARN {sym} HTTP failed ({exc}), falling back to nas-mysql", file=sys.stderr)
            frames[sym] = _fetch_nas_4h(sym, limit=limit)
            sources_used[sym] = "nas-mysql-fallback"
    return frames, sources_used


def build_targets(
    *,
    vol_target_ann: float = DEFAULT_VOL_TARGET,
    frames_4h: dict[str, pd.DataFrame] | None = None,
    sources_used: dict[str, str] | None = None,
    source: str = "hybrid",
    limit: int = 300,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    """Build ``quant_targets_donchian_4h.json`` in exact quant_targets.json v1 schema."""
    now_utc = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    generated_at = now_utc.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    vol_pct = int(round(float(vol_target_ann) * 100))
    rule = {
        "name": f"donchian_4h_40_20_vol{vol_pct}_v1",
        "quantile": 1.0,
        "long_gross": 1.0,
        "short_gross": 0.0,
        "max_name_weight": 0.50,
        "vol_window": 180,
        "long_only": True,
        "entry_bars_4h": 40,
        "exit_bars_4h": 20,
        "vol_target_ann": float(vol_target_ann),
        "scale_min": 0.25,
        "scale_max": 1.0,
        "rebalance_bars_4h": 42,
    }

    if frames_4h is None:
        frames_4h, sources_used = fetch_latest_4h_frames(SYMBOLS, limit=limit, source=source)

    _, state = compute_donchian_4h_vol_history(
        frames_4h,
        vol_target_ann=float(vol_target_ann),
        entry_n=40,
        exit_n=20,
        vol_bars=180,
        min_vol_bars=120,
        scale_min=0.25,
        scale_max=1.0,
        rebal_bars=42,
        slot_weight=0.50,
    )
    if state is None:
        return {
            "version": 1,
            "market": "crypto",
            "status": "insufficient_history",
            "reason": "4h Donchian 40/20 或 VOL180 预热样本不足（需 >= 120 根已收盘 4h K 线）",
            "source": "donchian_4h_targets",
            "generated_at": generated_at,
            "as_of": "",
            "run_id": f"donchian-4h-vol{vol_pct}-empty",
            "horizon": 1,
            "rule": rule,
            "factor_ids": ["DONCHIAN_40_20_4H", "VOL180_4H"],
            "universe_size": len(SYMBOLS),
            "weights": {},
            "excluded": {},
            "pct": {},
        }

    return {
        "version": 1,
        "market": "crypto",
        "status": "ok",
        "reason": None,
        "source": "donchian_4h_targets",
        "generated_at": generated_at,
        "as_of": state["as_of"],
        "run_id": state["run_id"],
        "horizon": 1,
        "rule": rule,
        "factor_ids": ["DONCHIAN_40_20_4H", "VOL180_4H"],
        "universe_size": len(state["universe_cols"]),
        "weights": state["weights"],
        "excluded": {},
        "pct": {},
        "diagnostics": {
            "last_bar_utc": state["last_bar_utc"],
            "last_rebalance_bar_utc": state["last_rebalance_bar_utc"],
            "rebalance_reason": state["rebalance_reason"],
            "vol_scales": state["vol_scales"],
            "ann_vols": state["ann_vols"],
            "signals": state["signals"],
            "gross_exposure": state["gross_exposure"],
            "bars_used": state["bars_used"],
            "sources": sources_used or {},
        },
    }


def write_targets(
    root: Path = data_fetch.ROOT,
    *,
    vol_target_ann: float = DEFAULT_VOL_TARGET,
    source: str = "hybrid",
    limit: int = 300,
    now: dt.datetime | None = None,
    out_path: Path | None = None,
) -> tuple[Path, dict[str, Any]]:
    root = Path(root)
    target = out_path if out_path is not None else (root / "crypto" / OUTPUT_FILENAME)
    doc = build_targets(vol_target_ann=vol_target_ann, source=source, limit=limit, now=now)
    store.write_json(target, doc)
    return target, doc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export BTC/ETH 4h Donchian 40/20 + Vol-Scale targets")
    parser.add_argument("--root", type=Path, default=data_fetch.ROOT)
    parser.add_argument("--vol-target", type=float, default=DEFAULT_VOL_TARGET)
    parser.add_argument("--source", choices=("hybrid", "http", "nas-mysql"), default="hybrid")
    parser.add_argument("--limit", type=int, default=300)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)

    if args.write:
        path, doc = write_targets(args.root, vol_target_ann=args.vol_target, source=args.source, limit=args.limit)
        d = doc.get("diagnostics") or {}
        print(
            f"wrote {path} (status={doc['status']}, as_of={doc['as_of']}, run_id={doc['run_id']}, "
            f"weights={doc['weights']}, gross={d.get('gross_exposure')}, reason={d.get('rebalance_reason')})"
        )
    else:
        doc = build_targets(vol_target_ann=args.vol_target, source=args.source, limit=args.limit)
        print(json.dumps(doc, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
