"""Read-only long-seat observation from a single published crypto snapshot."""
import copy
import datetime as dt
import hashlib
import json
import math
from pathlib import Path

import pandas as pd

from scripts.backtest.fq_crypto_squeeze_cooldown_study import (
    _apply_go_regime_tilt, compute_btc_regimes,
)
from scripts.backtest.fq_side_confirmation import match_seats


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _closes(daily, symbol, as_of, *, full=False):
    if not symbol or Path(symbol).name != symbol or symbol in (".", ".."):
        raise ValueError(f"Invalid symbol {symbol!r}")
    try:
        rows = json.loads((daily / f"{symbol}.json").read_bytes())
    except FileNotFoundError:
        return {}
    closes = {}
    for row in rows:
        if not isinstance(row, list) or len(row) < 6 or not isinstance(row[0], str):
            continue
        if row[0] > as_of:
            continue
        try:
            op, hi, lo, cl, volume = map(float, row[1:6])
        except (ValueError, TypeError):
            continue
        if (all(map(math.isfinite, (op, hi, lo, cl, volume))) and min(op, hi, lo, cl) > 0
                and volume >= 0 and hi >= max(op, lo, cl) - 1e-8 and lo <= min(op, hi, cl) + 1e-8):
            closes[row[0]] = cl
    # BTC's EMA uses the entire available history. Other names only need the
    # latest 90 valid bars for listing age, 7-day return and 30-day volatility.
    dates = sorted(closes)
    return {d: closes[d] for d in (dates if full else dates[-90:])}


def _factor_evidence(live, target):
    factors = {}
    for h in ("1", "3"):
        horizon = (live.get("horizons") or {}).get(h) or {}
        ids = horizon.get("factor_ids") or (target.get("factor_ids") if h == "3" else [])
        directions = {}
        for key in ids or []:
            meta = (live.get("factors") or {}).get(key, {})
            meta = (meta.get("by_horizon") or {}).get(h, meta)
            direction = (horizon.get("factor_directions") or {}).get(key)
            if direction is None and str(meta.get("horizon")) == h:
                direction = meta.get("direction")
            if _finite(direction) and direction in (-1, 1):
                directions[key] = direction
        count = horizon.get("factor_count")
        status = "unknown"
        if ids:
            complete = len(directions) == len(ids) and (count is None or count == len(ids))
            status = "verified" if complete else "partial"
        factors[h] = dict(status=status, ids=list(ids or []), directions=directions,
                          published_count=count, forward=horizon.get("forward"),
                          forward_failed_excluded=horizon.get("forward_failed_excluded"))
    return factors


def _funding_evidence(root, symbols, as_of):
    """Coverage of local factor input at observation, independent of settlement P&L."""
    by_symbol = {}
    for symbol in symbols:
        record = {"status": "unknown"}
        try:
            rows = json.loads((root / "alt_daily" / "funding" / f"{symbol}.json").read_bytes())
            if isinstance(rows, list):
                # Only report rates available for this signal date or earlier.
                observed = {r[0]: r[1] for r in rows if isinstance(r, list) and len(r) >= 2
                            and isinstance(r[0], str) and r[0] <= as_of and _finite(r[1])}
                latest = max(observed, default=None)
                record = dict(status="covered" if latest == as_of else "missing",
                              latest_date=latest, value=observed.get(as_of))
        except (OSError, ValueError):
            pass
        by_symbol[symbol] = record
    covered = sum(item["status"] == "covered" for item in by_symbol.values())
    known = sum(item["status"] != "unknown" for item in by_symbol.values())
    status = "complete" if covered == len(symbols) else "partial" if known else "unknown"
    return dict(status=status, as_of=as_of, source="alt_daily/funding", covered=covered,
                same_run_provenance="unknown", universe_size=len(symbols), symbols=by_symbol)


def select_long_seats(root: Path, target: dict, *, tilt=True, evidence: dict | None = None) -> list[dict]:
    """Match the weakest three target longs using that publication's H1 scores.

    An unavailable individual match is a no-change observation with a reason.
    Inconsistent publications raise ValueError so the caller can retry later.
    """
    raw_live = (root / "live_scores.json").read_bytes()
    live = json.loads(raw_live)
    if target.get("status") != "ok" or target.get("horizon") != 3:
        raise ValueError("Expected an OK H3 target")
    if target.get("market") != "crypto" or live.get("market") != "crypto":
        raise ValueError("Expected crypto snapshots")
    for field in ("run_id", "as_of"):
        if not target.get(field) or target[field] != live.get(field):
            raise ValueError(f"Target and scores must have matching {field}")
    as_of = target["as_of"]
    day = dt.date.fromisoformat(as_of)
    date = pd.Timestamp(day)
    h1 = (live.get("horizons") or {}).get("1") or {}
    h1 = h1.get("scores")
    if not isinstance(h1, dict) or not h1:
        raise ValueError("No H1 scores in publication")
    fast = {sym: item["z"] for sym, item in h1.items()
            if isinstance(item, dict) and _finite(item.get("z"))}
    pct = target.get("pct") or {}
    weights = target.get("weights") or {}
    if (not pct or any(not _finite(p) or not 0 <= p <= 1 for p in pct.values())
            or not weights or any(s not in pct or not _finite(w) for s, w in weights.items())):
        raise ValueError("Invalid target weights or H3 percentiles")
    daily = root / "daily"
    prices = {}
    regime = "unknown"
    benchmark_evidence = None
    if tilt:
        btc = _closes(daily, "BTCUSDT", as_of, full=True)
        if as_of not in btc:
            raise ValueError(f"Missing BTC close on {as_of} for tilt")
        benchmark = pd.Series(btc, name="close", dtype=float)
        benchmark.index = pd.to_datetime(benchmark.index)
        regime = compute_btc_regimes(benchmark.to_frame())[date.date()]
        if evidence is not None:
            benchmark_evidence = dict(symbol="BTCUSDT", as_of=as_of, close=float(benchmark.iloc[-1]),
                                      bars=len(benchmark),
                                      ema20=float(benchmark.ewm(span=20, adjust=False).mean().iloc[-1]),
                                      ema50=float(benchmark.ewm(span=50, adjust=False).mean().iloc[-1]))
        if "BTCUSDT" in pct:
            prices["BTCUSDT"] = dict(list(btc.items())[-90:])
    for symbol in pct:
        if symbol not in prices:
            prices[symbol] = _closes(daily, symbol, as_of)
    if tilt:
        missing = sorted(s for s, bars in prices.items() if as_of not in bars)
        if missing:
            raise ValueError(f"Missing {as_of} closes for regime weights: {', '.join(missing)}")
    close = pd.DataFrame(prices, dtype=float)
    close.index = pd.to_datetime(close.index)
    start = pd.Timestamp(day - dt.timedelta(days=90))
    if len(close):
        start = min(start, close.index.min())
    close = close.reindex(pd.date_range(start, date, freq="D"))
    if tilt:
        weights = _apply_go_regime_tilt(target, regime=regime, close_slice=close, date=date)
    vol = close.tail(31).pct_change(fill_method=None).tail(30).std(skipna=False)
    valid_vol = vol[vol.gt(0)].dropna().to_dict()
    matches = {original: (alternate, bool(replace)) for original, alternate, replace in
               match_seats(1, weights, pct, fast, valid_vol, set())}
    seats = sorted((s for s, w in weights.items() if w > 0), key=lambda s: (-pct[s], s))[-3:]
    observations = []
    for original in seats:
        alternate, replace = matches.get(original, (None, False))
        if alternate is not None:
            reason = "replace" if replace else "keep"
        elif original not in fast:
            reason = "missing_h1"
        elif original not in valid_vol:
            reason = "missing_volatility"
        else:
            reason = "no_alternate"
        observations.append(dict(original=original, alternate=alternate, weight=weights[original],
                                 replace=replace, original_h1=fast.get(original),
                                 alternate_h1=fast.get(alternate), reason=reason))
    if evidence is not None:
        metadata = {k: live[k] for k in ("version", "generated_at", "run_id", "as_of", "market",
                                          "universe_size", "evaluator_sha256") if k in live}
        metadata["sha256"] = hashlib.sha256(raw_live).hexdigest()
        evidence.update(run_id=target["run_id"], as_of=as_of, tilt=bool(tilt),
                        regime=regime if tilt else "disabled", benchmark=benchmark_evidence,
                        target=copy.deepcopy(target), live=metadata,
                        h3_pct=dict(pct), h1_scores=dict(fast), effective_weights=dict(weights),
                        vol30={s: valid_vol.get(s) for s in pct}, factors=_factor_evidence(live, target),
                        funding=_funding_evidence(root, pct, as_of))
    return observations
