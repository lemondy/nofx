"""Read-only Post-Trade Markout, Slippage & Fee-Evidence Attribution Engine.

Inspired by AlephTX's `scripts/live_attribution.py`, adapted to NOFX's SQLite
(`trader_orders` / `trader_positions`) and local daily/intraday bar caches:

  1. Decision/Reference -> Fill Slippage (signed bps: positive = adverse cost).
  2. Strict causal `ASOF` multi-horizon directional Markout (`+1d`, `+5d`, or
     intraday `+1h`, `+4h`, `+24h` when hourly bars are supplied):
       - BUY:  (future_px - fill_px) / fill_px * 10000
       - SELL: (fill_px - future_px) / fill_px * 10000
     Missing or overly stale future quotes stay `None` (never fabricated).
  3. Fee-source grading (`exchange_reported`, `explicit_zero`, `missing`):
     live exchange fills reporting 0/NULL commission are flagged as `missing`
     rather than silently counted as zero-cost trades.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left
import datetime as dt
import json
import math
from pathlib import Path
import sqlite3
from typing import Any, Callable, Mapping, Sequence

import numpy as np

REPO = Path(__file__).resolve().parents[2]
DEFAULT_DB = REPO / "data/data.db"
DEFAULT_FM_ROOT = REPO / "data/factor_mining"

FEE_EXCHANGE_REPORTED = "exchange_reported"
FEE_EXPLICIT_ZERO = "explicit_zero"
FEE_MISSING = "missing"

DAY_MS = 86_400_000
DEFAULT_DAILY_HORIZONS_MS: tuple[int, ...] = (1 * DAY_MS, 5 * DAY_MS)
DEFAULT_INTRADAY_HORIZONS_MS: tuple[int, ...] = (3_600_000, 4 * 3_600_000, 24 * 3_600_000)


def open_readonly_sqlite(db_path: str | Path) -> sqlite3.Connection:
    p = Path(db_path).resolve()
    conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def classify_fee_evidence(commission: float | None, exchange_type: str) -> tuple[float | None, str]:
    """Grade fee reliability; unknown live fees return (None, 'missing')."""
    if commission is None or not math.isfinite(float(commission)):
        return None, FEE_MISSING
    val = float(commission)
    if val > 0.0:
        return val, FEE_EXCHANGE_REPORTED
    ex = (exchange_type or "").strip().lower()
    if ex == "paper":
        return 0.0, FEE_EXPLICIT_ZERO
    return None, FEE_MISSING


def signed_slippage_bps(side: str, ref_price: float, fill_price: float) -> float | None:
    """Positive bps = adverse slippage (paid more on BUY / received less on SELL)."""
    if not (math.isfinite(ref_price) and math.isfinite(fill_price) and ref_price > 0 and fill_price > 0):
        return None
    s = (side or "").strip().upper()
    if s == "BUY":
        return (fill_price - ref_price) / ref_price * 10000.0
    if s == "SELL":
        return (ref_price - fill_price) / ref_price * 10000.0
    return None


def causal_markout_bps(
    *,
    side: str,
    fill_price: float,
    fill_ts_ms: int,
    horizon_ms: int,
    series_ts_ms: Sequence[int],
    series_px: Sequence[float],
    max_lag_ms: int | None = None,
) -> float | None:
    """Strictly causal directional markout at first bar ts >= fill_ts + horizon."""
    if not (math.isfinite(fill_price) and fill_price > 0 and fill_ts_ms > 0 and horizon_ms > 0):
        return None
    if not series_ts_ms or len(series_ts_ms) != len(series_px):
        return None
    target_ts = fill_ts_ms + horizon_ms
    idx = bisect_left(series_ts_ms, target_ts)
    if idx >= len(series_ts_ms):
        return None
    lag = series_ts_ms[idx] - target_ts
    cap = max_lag_ms if max_lag_ms is not None else max(3 * DAY_MS, horizon_ms)
    if lag > cap:
        return None
    fut_px = float(series_px[idx])
    if not (math.isfinite(fut_px) and fut_px > 0):
        return None
    s = (side or "").strip().upper()
    if s == "BUY":
        return (fut_px - fill_price) / fill_price * 10000.0
    if s == "SELL":
        return (fill_price - fut_px) / fill_price * 10000.0
    return None


def load_intraday_1h_bar_series(
    symbol: str,
    *,
    since_ms: int | None = None,
    fm_root: str | Path = DEFAULT_FM_ROOT,
) -> tuple[list[int], list[float]]:
    """Try NAS read-only MySQL 1h crypto klines first, falling back to daily cache."""
    sym_u = symbol.strip().upper()
    try:
        from scripts.backtest import nas_klines
        rows = nas_klines.fetch_crypto_bars(
            sym_u, interval="1h", start=since_ms, fmt="klines", closed_only=True,
        )
        ts_list: list[int] = []
        px_list: list[float] = []
        for row in rows or ():
            if len(row) >= 5:
                open_ms = int(row[0])
                px = float(row[4])
                if math.isfinite(px) and px > 0:
                    # 1h bar closes at open_ms + 3600s - 1ms
                    ts_list.append(open_ms + 3_600_000 - 1)
                    px_list.append(px)
        if ts_list:
            return ts_list, px_list
    except Exception:
        pass
    return load_daily_bar_series(sym_u, fm_root=fm_root)


def load_daily_bar_series(symbol: str, fm_root: str | Path = DEFAULT_FM_ROOT) -> tuple[list[int], list[float]]:
    """Load ascending (close_ts_ms, close_price) from factor_mining daily JSON caches."""
    root = Path(fm_root)
    sym_u = symbol.strip().upper()
    candidates: list[Path] = [
        root / "crypto" / "daily" / f"{sym_u}.json",
        root / "us" / "daily" / f"{sym_u}.json",
        root / "hk" / "daily" / f"{sym_u}.json",
    ]
    if sym_u.endswith("USDT"):
        base_sym = sym_u[:-4]
        candidates.append(root / "us" / "daily" / f"{base_sym}.json")
    for p in candidates:
        if not p.is_file():
            continue
        try:
            rows = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        ts_list: list[int] = []
        px_list: list[float] = []
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, list) or len(row) < 5 or not isinstance(row[0], str):
                continue
            try:
                d = dt.datetime.strptime(row[0], "%Y-%m-%d").replace(tzinfo=dt.timezone.utc)
                # Daily bar close at 23:59:59 UTC
                ts_ms = int(d.timestamp() * 1000) + DAY_MS - 1000
                px = float(row[4])
            except (TypeError, ValueError):
                continue
            if math.isfinite(px) and px > 0:
                ts_list.append(ts_ms)
                px_list.append(px)
        if ts_list:
            return ts_list, px_list
    return [], []


def _horizon_label(h_ms: int) -> str:
    if h_ms % DAY_MS == 0:
        return f"+{h_ms // DAY_MS}d"
    if h_ms % 3_600_000 == 0:
        return f"+{h_ms // 3_600_000}h"
    if h_ms % 60_000 == 0:
        return f"+{h_ms // 60_000}m"
    return f"+{h_ms}ms"


def _summary_stats(vals: Sequence[float]) -> dict[str, Any]:
    arr = [float(v) for v in vals if math.isfinite(v)]
    if not arr:
        return {"n": 0, "mean": None, "median": None, "p25": None, "p75": None, "pos_pct": None}
    np_a = np.asarray(arr, dtype=np.float64)
    return {
        "n": len(arr),
        "mean": round(float(np.mean(np_a)), 2),
        "median": round(float(np.median(np_a)), 2),
        "p25": round(float(np.percentile(np_a, 25)), 2),
        "p75": round(float(np.percentile(np_a, 75)), 2),
        "pos_pct": round(float(np.mean(np_a > 0.0)) * 100.0, 1),
    }


def attribute_trader_orders(
    db_path: str | Path = DEFAULT_DB,
    *,
    trader_prefix: str = "",
    days: int = 30,
    horizons_ms: Sequence[int] = DEFAULT_DAILY_HORIZONS_MS,
    bar_loader: Callable[[str], tuple[list[int], list[float]]] | None = None,
    fm_root: str | Path = DEFAULT_FM_ROOT,
) -> dict[str, Any]:
    """Run read-only slippage, fee-evidence, and directional markout attribution."""
    loader = bar_loader or (lambda sym: load_daily_bar_series(sym, fm_root=fm_root))
    since_ms = int((dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=max(1, days))).timestamp() * 1000)

    conn = open_readonly_sqlite(db_path)
    try:
        sql = """
            SELECT trader_id, exchange_type, symbol, side, type, price, avg_fill_price,
                   filled_quantity, commission, commission_asset, order_action,
                   created_at, filled_at
            FROM trader_orders
            WHERE status = 'FILLED' AND filled_quantity > 0 AND avg_fill_price > 0
              AND COALESCE(filled_at, updated_at, created_at, 0) >= ?
        """
        params: list[Any] = [since_ms]
        if trader_prefix:
            sql += " AND trader_id LIKE ?"
            params.append(f"{trader_prefix}%")
        sql += " ORDER BY COALESCE(filled_at, created_at) ASC"
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    bar_cache: dict[str, tuple[list[int], list[float]]] = {}
    slippages: list[float] = []
    latencies_ms: list[float] = []
    markouts: dict[str, list[float]] = {_horizon_label(h): [] for h in horizons_ms}
    fee_counts = {FEE_EXCHANGE_REPORTED: 0, FEE_EXPLICIT_ZERO: 0, FEE_MISSING: 0}
    known_fee_total = 0.0
    notional_total = 0.0
    per_symbol: dict[str, dict[str, Any]] = {}

    for r in rows:
        sym = str(r["symbol"])
        side = str(r["side"])
        fill_px = float(r["avg_fill_price"])
        qty = float(r["filled_quantity"])
        notional = fill_px * qty
        notional_total += notional

        fee_val, fee_src = classify_fee_evidence(r["commission"], str(r["exchange_type"] or ""))
        fee_counts[fee_src] += 1
        if fee_val is not None:
            known_fee_total += fee_val

        ref_px = float(r["price"] or 0.0)
        slip = signed_slippage_bps(side, ref_px, fill_px)
        if slip is not None:
            slippages.append(slip)

        c_at = int(r["created_at"] or 0)
        f_at = int(r["filled_at"] or 0)
        if c_at > 0 and f_at >= c_at:
            latencies_ms.append(float(f_at - c_at))

        fill_ts = f_at if f_at > 0 else c_at
        if sym not in bar_cache:
            bar_cache[sym] = loader(sym)
        ts_arr, px_arr = bar_cache[sym]

        sym_bucket = per_symbol.setdefault(sym, {"fills": 0, "notional_usd": 0.0, "markouts": {_horizon_label(h): [] for h in horizons_ms}})
        sym_bucket["fills"] += 1
        sym_bucket["notional_usd"] += notional

        for h in horizons_ms:
            lbl = _horizon_label(h)
            mo = causal_markout_bps(
                side=side, fill_price=fill_px, fill_ts_ms=fill_ts,
                horizon_ms=h, series_ts_ms=ts_arr, series_px=px_arr,
            )
            if mo is not None:
                markouts[lbl].append(mo)
                sym_bucket["markouts"][lbl].append(mo)

    total_fills = len(rows)
    fee_cov = (
        round((fee_counts[FEE_EXCHANGE_REPORTED] + fee_counts[FEE_EXPLICIT_ZERO]) / total_fills * 100.0, 1)
        if total_fills > 0 else None
    )
    top_symbols = sorted(
        (
            {
                "symbol": sym,
                "fills": b["fills"],
                "notional_usd": round(b["notional_usd"], 2),
                "markout_mean_bps": {k: _summary_stats(v)["mean"] for k, v in b["markouts"].items()},
            }
            for sym, b in per_symbol.items()
        ),
        key=lambda x: -x["notional_usd"],
    )[:15]

    return {
        "db_path": str(db_path),
        "trader_prefix": trader_prefix or "ALL",
        "lookback_days": days,
        "total_fills": total_fills,
        "total_notional_usd": round(notional_total, 2),
        "fee_evidence": {
            "counts": fee_counts,
            "coverage_pct": fee_cov,
            "known_fee_usd": round(known_fee_total, 4),
            "effective_fee_bps": round((known_fee_total / notional_total) * 10000.0, 2)
            if (notional_total > 0 and fee_counts[FEE_MISSING] == 0) else None,
        },
        "decision_to_fill_slippage_bps": _summary_stats(slippages),
        "fill_latency_ms": _summary_stats(latencies_ms),
        "markout_bps": {lbl: _summary_stats(vals) for lbl, vals in markouts.items()},
        "top_symbols": top_symbols,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only live fill Markout & fee-evidence attribution")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--fm-root", default=str(DEFAULT_FM_ROOT))
    parser.add_argument("--trader-prefix", default="")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--intraday", action="store_true", help="Use NAS MySQL 1h klines for +1h/+4h/+24h Markout (falls back to daily)")
    parser.add_argument("--out-json", default="", help="Optional path to atomically write JSON report")
    args = parser.parse_args(argv)
    since_ms = int((dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=max(1, args.days) + 2)).timestamp() * 1000)
    if args.intraday:
        horizons = DEFAULT_INTRADAY_HORIZONS_MS + (5 * DAY_MS,)
        loader = lambda sym: load_intraday_1h_bar_series(sym, since_ms=since_ms, fm_root=args.fm_root)
    else:
        horizons = DEFAULT_DAILY_HORIZONS_MS
        loader = lambda sym: load_daily_bar_series(sym, fm_root=args.fm_root)
    out = attribute_trader_orders(
        args.db,
        trader_prefix=args.trader_prefix,
        days=args.days,
        horizons_ms=horizons,
        bar_loader=loader,
        fm_root=args.fm_root,
    )
    text = json.dumps(out, ensure_ascii=False, indent=2) + "\n"
    if args.out_json:
        dest = Path(args.out_json)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(dest)
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
