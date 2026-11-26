"""Frozen crypto_llm H3 S1 credibility gate (K=12, change type B).

Only closed 1h bars strictly before entry are visible. Existing realized
trades and the shared incremental_filter supply R, placebo and verdicts;
this script neither simulates orders nor changes trading configuration.
Run with ``python -m scripts.backtest.crypto_llm_credibility_gate_study``.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from contextlib import closing
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import sys
from typing import Any

import numpy as np

from scripts.backtest import evolution_ledger, incremental_filter, nas_klines
from scripts.promotion import report


REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-11-26-crypto-llm-credibility-gate-s1-prereg.md"
PREREG_SHA256 = "351e7be7ecc978c5e760b1636c96c0d5f36423bc084ae876641dc09f9782c0ab"
DEFAULT_DB = REPO / "data/data.db"
LEDGER = REPO / "data/evolution/ledger.jsonl"
PLANNED_K = 12
SEED = 20261126
PLACEBO_N = 2000
REQ_CLOSED_BARS = 195
ROLL_K = 24
ALPHA = 0.5
HIST_WINDOW = 168
QUANTILE = 0.20
EPS = 1e-8
UNTIL = dt.datetime(2026, 11, 18, 23, 0, 1, tzinfo=dt.timezone.utc)
BAR_START = "2026-08-15"
BAR_END = "2026-11-19"
BASELINE_VERSION = "dc114ff6c3e86811960ff87788cc3cc28fc466ac"
IDEA_ID = "crypto-llm-yaml-credibility-gate-v1"
TRADER_NAMES = [
    "mac-nofx",
    "因子 ensemble 参考字段-对照",
    "因子 ensemble 参考字段-候选",
    "提前减仓 0.8R（1/3）-候选",
    "提前减仓 0.8R（1/3）-对照",
    "C1 限价带宽入场（执行层）-候选",
    "C1 限价带宽入场（执行层）-对照",
]


def verify_prereg() -> bytes:
    raw = PREREG.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: {digest} != {PREREG_SHA256}")
    return raw


def _arrays(closes, volumes) -> tuple[np.ndarray, np.ndarray]:
    closes, volumes = np.asarray(closes, dtype=float), np.asarray(volumes, dtype=float)
    if closes.ndim != 1 or volumes.ndim != 1 or closes.shape != volumes.shape:
        raise ValueError("closes and volumes must be one-dimensional and equal length")
    if not np.all(np.isfinite(closes) & (closes > 0)):
        raise ValueError("all close prices must be finite and > 0")
    if not np.all(np.isfinite(volumes) & (volumes >= 0)):
        raise ValueError("all volumes must be finite and >= 0")
    return closes, volumes


def _changes(closes: np.ndarray, volumes: np.ndarray, eps: float):
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        rets = np.log(closes[1:] / closes[:-1])
        dv = (volumes[1:] - volumes[:-1]) / (volumes[:-1] + eps)
    if not np.all(np.isfinite(rets)) or not np.all(np.isfinite(dv)):
        raise ValueError("non-finite return or relative volume change")
    return rets, dv


def _surprise(rets, dv, t, roll_k, eps) -> dict[str, float]:
    seg = rets[t - roll_k:t + 1]  # Frozen 25-point inclusive window.
    mu, sd = float(np.mean(seg)), float(np.std(seg, ddof=0))
    z = float((rets[t] - mu) / (sd + eps))
    a = abs(z) + abs(float(dv[t]))
    return {"return_now": float(rets[t]), "dv_now": float(dv[t]), "z_now": z,
            "a_now": a, "suspicion_now": 1.0 / (1.0 + math.exp(-min(a, 50.0)))}


def compute_credibility_series(
    closes: np.ndarray | list[float], volumes: np.ndarray | list[float], *,
    roll_k: int = ROLL_K, alpha: float = ALPHA, eps: float = EPS,
) -> np.ndarray:
    """Eq.2/5/6/7/12–16: 195 bars produce exactly 170 credibility values.

    Invalid inputs raise ValueError; the gate translates these into explicit
    missing coverage. EWMA is reset at the start of each trailing bar window.
    """
    if not isinstance(roll_k, int) or roll_k < 1:
        raise ValueError("roll_k must be a positive integer")
    if not math.isfinite(alpha) or not 0 <= alpha <= 1:
        raise ValueError("alpha must be finite and in [0, 1]")
    if not math.isfinite(eps) or eps <= 0:
        raise ValueError("eps must be finite and > 0")
    closes, volumes = _arrays(closes, volumes)
    rets, dv = _changes(closes, volumes, eps)
    trajectory, s_hat = [], None
    for t in range(roll_k, len(rets)):
        s_sus = _surprise(rets, dv, t, roll_k, eps)["suspicion_now"]
        s_hat = s_sus if s_hat is None else alpha * s_sus + (1.0 - alpha) * s_hat
        trajectory.append(1.0 - s_hat)
    return np.asarray(trajectory, dtype=float)


def evaluate_credibility_gate(
    bars_sorted: list[dict], entry_time_ms: int, *, req_bars: int = REQ_CLOSED_BARS,
    roll_k: int = ROLL_K, alpha: float = ALPHA, hist_window: int = HIST_WINDOW,
    quantile: float = QUANTILE,
) -> dict[str, Any]:
    """Eq.18: R_now <= historical P20, excluding the current R from history."""
    if not isinstance(req_bars, int) or req_bars < 1:
        raise ValueError("req_bars must be a positive integer")
    if not isinstance(hist_window, int) or hist_window < 1:
        raise ValueError("hist_window must be a positive integer")
    if not math.isfinite(quantile) or not 0 <= quantile <= 1:
        raise ValueError("quantile must be in [0, 1]")
    close_times = [int(bar["close_time"]) for bar in bars_sorted]
    idx = bisect_right(close_times, entry_time_ms - 1)
    if idx < req_bars:
        return {"covered": False, "drop": None, "reason": "insufficient_bars"}
    win = bars_sorted[idx - req_bars:idx]
    try:
        closes, volumes = _arrays([bar["close"] for bar in win], [bar["volume"] for bar in win])
        r_series = compute_credibility_series(closes, volumes, roll_k=roll_k, alpha=alpha)
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        return {"covered": False, "drop": None, "reason": "invalid_bars", "detail": str(error)}
    if len(r_series) < hist_window + 2:
        return {"covered": False, "drop": None, "reason": "insufficient_series"}
    r_now = float(r_series[-1])
    hist = r_series[-(hist_window + 1):-1]  # R_1 .. R_168; exclude R_0 and R_169.
    thr = float(np.quantile(hist, quantile))
    rets, dv = _changes(closes, volumes, EPS)
    return {"covered": True, "drop": bool(r_now <= thr), "r_now": r_now,
            "threshold": thr, **_surprise(rets, dv, len(rets) - 1, roll_k, EPS),
            "s_hat_now": 1.0 - r_now, "history_n": len(hist), "series_n": len(r_series),
            "last_close_time": close_times[idx - 1], "quantile": quantile}


def build_gate_mask(trades: list[dict], bars_by_symbol: dict[str, list[dict]], *,
                    quantile: float = QUANTILE) -> tuple[dict[str, bool], dict[str, dict]]:
    mask, diagnostics = {}, {}
    for row in trades:
        key = str(row["trade_id"])
        if key in diagnostics:
            raise ValueError(f"Duplicate trade_id: {key}")
        entry_ms = int(report.as_utc(row["entry_time"]).timestamp() * 1000)
        ev = evaluate_credibility_gate(bars_by_symbol.get(row["symbol"], []), entry_ms, quantile=quantile)
        diagnostics[key] = ev
        if ev["covered"]:
            mask[key] = bool(ev["drop"])
    return mask, diagnostics


def open_readonly(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def _trader_ids(conn: sqlite3.Connection) -> dict[str, str]:
    names = {}
    for name in TRADER_NAMES:
        rows = conn.execute("SELECT id FROM traders WHERE name = ?", (name,)).fetchall()
        if len(rows) != 1 or not rows[0]["id"]:
            raise ValueError(f"Canonical trader name must resolve to exactly one ID: {name}")
        names[name] = rows[0]["id"]
    return names


def load_bars(symbols: list[str]) -> dict[str, list[dict]]:
    """Read the pre-registered NAS horizon; entry-specific causality is applied later."""
    if not symbols:
        return {}
    cfg = nas_klines.load_config(timeout=30.0)
    with nas_klines.ReadOnlyMysqlClient(cfg) as client:
        return {symbol: sorted(nas_klines.fetch_crypto_bars(
            symbol, interval="1h", start=BAR_START, end=BAR_END, fmt="dict", client=client),
            key=lambda bar: int(bar["close_time"])) for symbol in sorted(set(symbols))}


def _sha256(value) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def overlap_diagnostics(conn: sqlite3.Connection, trades: list[dict], mask: dict[str, bool]) -> dict:
    """Descriptive proximity only: same trader/symbol/direction, prior <=1h.

    Shadow blocks represent would-be entries, not executed trade identities.
    Therefore these counts indicate temporal co-occurrence, not exact linkage
    or evidence of orthogonality. Assessments use the latest prior row.
    """
    lookback_ms = 3_600_000
    output = {"method": "same trader/symbol/direction in [entry-1h, entry]; latest assessment",
              "lookback_ms": lookback_ms, "descriptive_only": True}
    dropped_n = sum(mask.values())
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table, time_col, value_col in (("gate_shadow_blocks", "created_at", "blocked_codes"),
                                        ("entry_assessments", "ts", "entry_quality")):
        if table not in tables:
            output[table] = {"status": "missing_table"}
            continue
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        required = {"trader_id", "symbol", "direction", time_col, value_col}
        if not required <= columns:
            output[table] = {"status": "missing_columns", "columns": sorted(required - columns)}
            continue
        groups = defaultdict(list)
        invalid = 0
        tids = sorted({row["trader_id"] for row in trades})
        if tids:
            records = conn.execute(f"SELECT trader_id, symbol, direction, {time_col}, {value_col} "
                                   f"FROM {table} WHERE trader_id IN ({','.join('?' for _ in tids)})", tids)
            for raw in records:
                row = dict(raw)
                try:
                    timestamp = int(report.as_utc(row[time_col]).timestamp() * 1000)
                except (ValueError, TypeError, AttributeError, OverflowError):
                    invalid += 1
                    continue
                key = (row["trader_id"], row["symbol"], str(row["direction"]).lower())
                groups[key].append((timestamp, str(row[value_col])))
        matched, matched_dropped = 0, 0
        long_volatile, high_volatility, quality = Counter(), Counter(), defaultdict(Counter)
        for trade in trades:
            key = (trade["trader_id"], trade["symbol"], str(trade["side"]).lower())
            entered = int(report.as_utc(trade["entry_time"]).timestamp() * 1000)
            prior = [(ts, value) for ts, value in groups[key] if entered - lookback_ms <= ts <= entered]
            if not prior:
                continue
            dropped = mask.get(str(trade["trade_id"]), False)
            matched += 1
            matched_dropped += dropped
            bucket = "h3_dropped" if dropped else "h3_kept_or_uncovered"
            if table == "gate_shadow_blocks":
                codes = {code.strip().upper() for _, value in prior for code in value.split(",")}
                long_volatile[bucket] += any("LONG_VOLATILE" in code for code in codes)
                high_volatility[bucket] += any("VOLAT" in code for code in codes)
            else:
                _, value = max(prior)  # Deterministic if multiple records share a timestamp.
                quality[value][bucket] += 1
        output[table] = {"status": "ok", "h3_dropped_n": dropped_n, "matched_n": matched,
                         "matched_h3_dropped_n": matched_dropped, "invalid_timestamp_n": invalid}
        if table == "gate_shadow_blocks":
            output[table].update(long_volatile=dict(long_volatile), high_volatility=dict(high_volatility))
        else:
            output[table]["entry_quality_counts"] = {k: dict(v) for k, v in sorted(quality.items())}
    return output


def _subset_stats(trades, mask, placebo_n) -> dict:
    ids = {str(row["trade_id"]) for row in trades}
    return incremental_filter.filter_statistics(trades, {k: v for k, v in mask.items() if k in ids},
                                                seed=SEED, placebo_n=placebo_n)


def write_study_ledger(result: dict) -> dict:
    """Append one primary arm only, with the K guard inside the ledger lock."""
    if result["placebo_n"] < PLACEBO_N:
        raise ValueError("Ledger writes require placebo_n >= 2000")
    if result["n"] < 100 or result["mask_coverage_error"] > 0.05:
        raise ValueError("Ledger writes require n >= 100 and mask_coverage_error <= 0.05")

    compact = {k: v for k, v in result.items() if k != "trade_evaluations"}
    if isinstance(compact.get("bar_source"), dict) and isinstance(compact["bar_source"].get("counts"), dict):
        compact["bar_source"] = {
            **{k: v for k, v in compact["bar_source"].items() if k != "counts"},
            "symbol_count": len(compact["bar_source"]["counts"]),
        }

    def build(k_now, _previous):
        if k_now != PLANNED_K:
            raise ValueError(f"Frozen K mismatch: expected {PLANNED_K}, got {k_now}")
        verdict = incremental_filter.decide_verdict(compact, k=k_now)
        return {**compact, "verdict": verdict, "actual_ledger_K": k_now}

    return evolution_ledger.append_event(LEDGER, "crypto_llm", build)


def run_study(*, db_path: Path = DEFAULT_DB, placebo_n: int = PLACEBO_N,
              write_ledger: bool = False) -> dict[str, Any]:
    verify_prereg()  # Must precede DB/NAS access and every performance calculation.
    if placebo_n < 2:
        raise ValueError("placebo_n must be >= 2")
    if write_ledger and placebo_n < PLACEBO_N:
        raise ValueError("Ledger writes require placebo_n >= 2000")
    with closing(open_readonly(db_path)) as conn:
        conn.execute("BEGIN")
        names = _trader_ids(conn)
        trades, counts = incremental_filter.read_closed_trades(conn, traders=list(names.values()), until=UNTIL)
        trades = sorted(trades, key=lambda row: (row["entry_time"], str(row["trade_id"])))
        trades_hash = _sha256(trades)
        bars_by_symbol = load_bars(sorted({row["symbol"] for row in trades}))
        mask, evaluations = build_gate_mask(trades, bars_by_symbol)
        stats = incremental_filter.filter_statistics(trades, mask, seed=SEED, placebo_n=placebo_n)
        verdict = incremental_filter.decide_verdict(stats, k=PLANNED_K)
        cohorts = {"mac-nofx": [r for r in trades if r["trader_id"] == names["mac-nofx"]],
                   "pooled_6_paper": [r for r in trades if r["trader_id"] != names["mac-nofx"]]}
        diagnostics = {"descriptive_only": True,
                       "cohorts": {name: _subset_stats(rows, mask, placebo_n) for name, rows in cohorts.items()},
                       "directions": {side: _subset_stats([r for r in trades if r["side"].lower() == side], mask, placebo_n)
                                      for side in ("long", "short")}, "quantiles": {},
                       "overlap": overlap_diagnostics(conn, trades, mask)}
        for label, quantile in (("P15", 0.15), ("P25", 0.25)):
            diagnostic_mask, _ = build_gate_mask(trades, bars_by_symbol, quantile=quantile)
            diagnostics["quantiles"][label] = {"quantile": quantile, **incremental_filter.filter_statistics(
                trades, diagnostic_mask, seed=SEED, placebo_n=placebo_n)}

    result = {**stats, "track": "crypto_llm", "stage": "S1", "change_type": "B", "idea_id": IDEA_ID,
              "baseline_version": BASELINE_VERSION, "hypothesis": "Strictly causal price/volume credibility P20 entry veto",
              "verdict": verdict, "K": None if verdict == "invalid" else PLANNED_K,
              "preregistered_K": PLANNED_K, "z_K": incremental_filter.z_threshold(PLANNED_K),
              "seed": SEED, "placebo_n": placebo_n, "prereg_sha256": PREREG_SHA256,
              "prereg_path": str(PREREG.relative_to(REPO)), "trades_sha256": trades_hash, "mask_sha256": _sha256(mask),
              "trader_ids_by_name": names, "until_exclusive": UNTIL.isoformat(), "export_counts": counts,
              "bar_source": {"market": "binance_um", "interval": "1h", "start": BAR_START, "end": BAR_END,
                             "counts": {symbol: len(rows) for symbol, rows in bars_by_symbol.items()}},
              "rule": {"req_bars": REQ_CLOSED_BARS, "roll_k": ROLL_K, "alpha": ALPHA,
                       "hist_window": HIST_WINDOW, "quantile": QUANTILE, "eps": EPS},
              "coverage_reasons": dict(Counter(ev["reason"] for ev in evaluations.values() if not ev["covered"])),
              "trade_evaluations": evaluations, "diagnostics": diagnostics,
              "queue_note": incremental_filter.QUEUE_NOTE, "ledger_written": False}
    if write_ledger:
        result["ledger_written"] = True
        appended = write_study_ledger(result)
        for key in ("K", "actual_ledger_K", "counts_toward_k", "recorded_at", "verdict"):
            if key in appended:
                result[key] = appended[key]
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--placebo-n", type=int, default=PLACEBO_N)
    parser.add_argument("--write-ledger", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        result = run_study(db_path=args.db, placebo_n=args.placebo_n, write_ledger=args.write_ledger)
        text = json.dumps(evolution_ledger.json_safe(result), ensure_ascii=False, indent=2, allow_nan=False)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(text + "\n", encoding="utf-8")
        print(text)
        return 2 if result["mask_coverage_error"] > 0.05 else 0
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
