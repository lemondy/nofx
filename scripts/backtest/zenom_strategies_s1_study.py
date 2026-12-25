"""Pre-registered @ZenomTrader / @swiftcapeas / PhotonTest S1 Study (fq_crypto K=71, fq_us K=67-68).

Bound to:
  docs/research/2026-12-25-zenom-strategies-s1-prereg.md
  PREREG_SHA256 = e3bd1f06ce262a547ac4edab541dad9c7be40554537a65098256b13c85745326

Primary trials:
  - H1 (fq_crypto K=71): BTC_DONCHIAN_4H_L40_20   (BTCUSDT 4h, long-only 40/20, real funding)
  - H2 (fq_us K=67):     US_IBS_BUY_ONLY_SPY_QQQ  (SPY/QQQ 1d, EW 50/50, IBS <0.20 / >0.80)
  - H3 (fq_us K=68):     US_MACD_MR_SPY_QQQ       (SPY/QQQ 1d, EW 50/50, MACD<0 cross up)

All simulations and metrics run 100% via scripts/backtest/nt_engine.py (NautilusTrader 1.222.0 + QuantStats).
Holdouts strictly sealed: crypto 2026-05-29+, US 2026-06-18+. Live data/data.db is untouched.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import time
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import evolution_ledger, nas_klines, nt_engine

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-25-zenom-strategies-s1-prereg.md"
PREREG_SHA256 = "e3bd1f06ce262a547ac4edab541dad9c7be40554537a65098256b13c85745326"
RESULTS_JSON = REPO / "docs/research/2026-12-25-zenom-strategies-s1-results.json"
REPORT_MD = REPO / "docs/research/2026-12-25-zenom-strategies-s1-report.md"
BLEND_RESULTS = REPO / "docs/research/2026-12-24-blend-60-20-20-results.json"
FUNDING_DIR = REPO / "data/factor_mining/crypto/alt_daily/funding"
LEDGER = REPO / "data/evolution/ledger.jsonl"

INITIAL_CAPITAL = 100_000.0
COMM_1X, SLIP_1X = 0.0005, 0.0003
COMM_2X, SLIP_2X = 0.0010, 0.0006
SEED = 20261225
PLACEBO_DRAWS = 20

CRYPTO_FETCH_START, CRYPTO_EVAL_START, CRYPTO_EVAL_END = "2020-01-01", "2020-01-15", "2026-05-28"
CRYPTO_HOLDOUT = "2026-05-29"
CRYPTO_SUBS = [
    ("sub_2020_22", "2020-01-15", "2022-12-31"),
    ("sub_2023_26", "2023-01-01", "2026-05-28"),
    ("val", "2025-05-04", "2026-05-28"),
]

US_FETCH_START, US_EVAL_START, US_EVAL_END = "2018-01-02", "2018-01-15", "2026-06-17"
US_HOLDOUT = "2026-06-18"
US_SUBS = [
    ("sub_2018_22", "2018-01-15", "2022-12-31"),
    ("sub_2023_26", "2023-01-01", "2026-06-17"),
    ("val", "2025-06-18", "2026-06-17"),
    ("live_overlap", "2019-08-05", "2026-06-08"),
    ("feb_2018", "2018-01-26", "2018-03-31"),
]


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _fetch_crypto_df(symbol: str, interval: str, *, start: str = CRYPTO_FETCH_START, end: str = CRYPTO_EVAL_END) -> pd.DataFrame:
    rows = nas_klines.fetch_crypto_bars(symbol, interval, start=start, end=end, fmt="dict")
    if not rows:
        raise RuntimeError(f"Empty crypto bars from NAS MySQL for {symbol} {interval}")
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
    df = df[~df.index.duplicated(keep="last")].sort_index()
    assert df.index.max() < pd.Timestamp(CRYPTO_HOLDOUT, tz="UTC"), f"Holdout leaked for {symbol} {interval}: {df.index.max()}"
    return df


def _load_funding_map(symbol: str, holdout: str = CRYPTO_HOLDOUT) -> dict[dt.date, float]:
    path = FUNDING_DIR / f"{symbol}.json"
    if not path.exists():
        raise FileNotFoundError(f"Missing funding cache: {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    out: dict[dt.date, float] = {}
    for row in raw:
        d_str, val = str(row[0])[:10], float(row[1])
        if d_str < holdout and math.isfinite(val):
            out[dt.date.fromisoformat(d_str)] = val
    return out


def _fetch_us_df(symbol: str, *, start: str = US_FETCH_START, end: str = US_EVAL_END) -> pd.DataFrame:
    rows = nas_klines.fetch_us_daily(symbol, start=start, end=end, fmt="dict")
    if not rows:
        raise RuntimeError(f"Empty US daily bars from NAS MySQL for {symbol}")
    idx = pd.to_datetime([str(r["date"])[:10] for r in rows], utc=True)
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
    df = df[~df.index.duplicated(keep="last")].sort_index()
    assert df.index.max() < pd.Timestamp(US_HOLDOUT, tz="UTC"), f"Holdout leaked for {symbol}: {df.index.max()}"
    return df


def _to_daily_eq(eq: pd.Series, eval_start: str, eval_end: str) -> pd.Series:
    idx = pd.DatetimeIndex(pd.to_datetime(eq.index))
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    else:
        idx = idx.tz_convert("UTC")
    s = pd.Series(eq.to_numpy(dtype=float), index=idx).sort_index()
    s = s.resample("1D").last().ffill().dropna()
    t0 = pd.Timestamp(eval_start, tz="UTC")
    t1 = pd.Timestamp(eval_end, tz="UTC")
    return s.loc[(s.index >= t0) & (s.index <= t1)]


def _to_us_daily_eq(eq: pd.Series, eval_start: str, eval_end: str) -> pd.Series:
    idx = pd.DatetimeIndex(pd.to_datetime(eq.index))
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    else:
        idx = idx.tz_convert("UTC")
    s = pd.Series(eq.to_numpy(dtype=float), index=idx.normalize()).sort_index()
    s = s[~s.index.duplicated(keep="last")].dropna()
    t0 = pd.Timestamp(eval_start, tz="UTC")
    t1 = pd.Timestamp(eval_end, tz="UTC")
    return s.loc[(s.index >= t0) & (s.index <= t1)]


def _metrics_pack(eq: pd.Series, ppy: int) -> dict[str, float]:
    m = nt_engine.compute_metrics(eq, periods_per_year=ppy, initial_capital=float(eq.iloc[0]))
    return {
        "total_return": round(float(m["total_return"]), 6),
        "cagr": round(float(m["cagr"]), 6),
        "sharpe": round(float(m["sharpe"]), 4),
        "calmar": round(float(m["calmar"]), 4),
        "max_drawdown": round(float(m["max_drawdown"]), 6),
        "volatility": round(float(m["volatility"]), 6),
        "periods": int(m["periods"]),
    }


def _sub_metrics(eq: pd.Series, subs: list[tuple[str, str, str]], ppy: int) -> dict[str, dict[str, float] | None]:
    out: dict[str, dict[str, float] | None] = {}
    for label, ss, se in subs:
        sub = eq.loc[(eq.index >= pd.Timestamp(ss, tz="UTC")) & (eq.index <= pd.Timestamp(se, tz="UTC"))]
        out[label] = _metrics_pack(sub, ppy) if len(sub) >= 5 else None
    return out


def _transition_targets(targets: pd.DataFrame) -> pd.DataFrame:
    """Keep only rows where target weights actually change (eliminates micro-drift rebalances)."""
    if targets.empty:
        return targets
    mask = targets.diff().fillna(targets).abs().sum(axis=1) > 1e-12
    return targets.loc[mask]


def _extract_trade_stats(fills: list[dict[str, Any]], initial_capital: float = INITIAL_CAPITAL) -> dict[str, Any]:
    """Pair fills into closed open-to-flat (or flip) round-trip trades per symbol."""
    state: dict[str, dict[str, float]] = {}
    trades: list[dict[str, Any]] = []
    for f in sorted(fills, key=lambda x: str(x["ts"])):
        sym = str(f["symbol"])
        signed = float(f["qty"]) if f["side"] == "BUY" else -float(f["qty"])
        px = float(f["price"])
        comm = float(f["commission"])
        st = state.setdefault(
            sym,
            {"qty": 0.0, "avg_px": 0.0, "entry_comm": 0.0, "peak_notional": 0.0, "realized_net": 0.0},
        )
        cur = st["qty"]
        if abs(cur) <= 1e-12:
            st["qty"] = signed
            st["avg_px"] = px
            st["entry_comm"] = comm
            st["peak_notional"] = abs(signed) * px
            st["realized_net"] = 0.0
            continue
        if cur * signed > 0:
            new_qty = cur + signed
            st["avg_px"] = (abs(cur) * st["avg_px"] + abs(signed) * px) / abs(new_qty)
            st["qty"] = new_qty
            st["entry_comm"] += comm
            st["peak_notional"] += abs(signed) * px
            continue
        # Reducing / closing / flipping
        close_qty = min(abs(cur), abs(signed))
        frac = close_qty / abs(cur)
        sign_cur = 1.0 if cur > 0 else -1.0
        exit_comm_part = comm * (close_qty / abs(signed))
        entry_comm_part = st["entry_comm"] * frac
        gross = sign_cur * (px - st["avg_px"]) * close_qty
        st["realized_net"] += gross - entry_comm_part - exit_comm_part
        rem = cur + signed
        if abs(rem) <= 1e-9:
            trades.append({
                "symbol": sym,
                "net_pnl": st["realized_net"],
                "ret": st["realized_net"] / max(st["peak_notional"], 1e-9),
                "ts": f["ts"],
            })
            st["qty"] = 0.0
            st["avg_px"] = 0.0
            st["entry_comm"] = 0.0
            st["peak_notional"] = 0.0
            st["realized_net"] = 0.0
        elif cur * rem > 0:
            st["qty"] = rem
            st["entry_comm"] -= entry_comm_part
        else:
            trades.append({
                "symbol": sym,
                "net_pnl": st["realized_net"],
                "ret": st["realized_net"] / max(st["peak_notional"], 1e-9),
                "ts": f["ts"],
            })
            open_qty = abs(rem)
            st["qty"] = rem
            st["avg_px"] = px
            st["entry_comm"] = comm - exit_comm_part
            st["peak_notional"] = open_qty * px
            st["realized_net"] = 0.0

    if not trades:
        return {
            "n_trades": 0,
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "avg_trade_ret": 0.0,
            "worst_trade_ret": 0.0,
            "ex_top3_trades_ret_pct": 0.0,
        }
    pnls = [t["net_pnl"] for t in trades]
    rets = [t["ret"] for t in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    pf = (sum(wins) / abs(sum(losses))) if losses else (99.0 if wins else 0.0)
    top3 = sum(sorted(pnls, reverse=True)[:3])
    return {
        "n_trades": len(trades),
        "win_rate": round(sum(1 for p in pnls if p > 0) / len(pnls), 4),
        "profit_factor": round(float(pf), 3),
        "avg_trade_ret": round(float(np.mean(rets)), 6),
        "worst_trade_ret": round(float(np.min(rets)), 6),
        "ex_top3_trades_ret_pct": round((sum(pnls) - top3) / initial_capital * 100.0, 2),
    }


def _time_in_market(targets: pd.DataFrame, eval_start: str) -> float:
    sub = targets.loc[targets.index >= pd.Timestamp(eval_start, tz="UTC")]
    if sub.empty:
        return 0.0
    return round(float((sub.abs() > 0).to_numpy().mean()), 4)


def _donchian_targets(
    sym: str,
    df: pd.DataFrame,
    entry_n: int,
    exit_n: int,
    *,
    eval_start: str,
    long_short: bool = False,
    weight: float = 1.0,
) -> pd.DataFrame:
    t0 = pd.Timestamp(eval_start, tz="UTC")
    upper = df["high"].rolling(entry_n, min_periods=entry_n).max().shift(1).to_numpy()
    lower = df["low"].rolling(exit_n, min_periods=exit_n).min().shift(1).to_numpy()
    short_lo = df["low"].rolling(entry_n, min_periods=entry_n).min().shift(1).to_numpy()
    short_hi = df["high"].rolling(exit_n, min_periods=exit_n).max().shift(1).to_numpy()
    close = df["close"].to_numpy()
    idx = df.index
    w = np.zeros(len(df), dtype=float)
    state = 0
    for i in range(len(df)):
        if idx[i] < t0 or not math.isfinite(upper[i]) or not math.isfinite(lower[i]):
            w[i] = 0.0
            continue
        c = close[i]
        if state == 0:
            if c > upper[i]:
                state = 1
            elif long_short and math.isfinite(short_lo[i]) and c < short_lo[i]:
                state = -1
        elif state == 1:
            if c < lower[i]:
                state = -1 if (long_short and math.isfinite(short_lo[i]) and c < short_lo[i]) else 0
        elif state == -1:
            if math.isfinite(short_hi[i]) and c > short_hi[i]:
                state = 1 if c > upper[i] else 0
        w[i] = state * weight
    return pd.DataFrame({sym: w}, index=idx)


def _ibs_targets(
    frames: dict[str, pd.DataFrame],
    *,
    eval_start: str,
    buy_thr: float = 0.20,
    sell_thr: float = 0.80,
    exit_prev_high: bool = False,
    long_short: bool = False,
    weight: float = 0.50,
) -> pd.DataFrame:
    t0 = pd.Timestamp(eval_start, tz="UTC")
    all_idx = sorted(set().union(*(df.index for df in frames.values())))
    out = pd.DataFrame(0.0, index=pd.DatetimeIndex(all_idx), columns=sorted(frames), dtype=float)
    for sym, df in frames.items():
        hi = df["high"].to_numpy()
        lo = df["low"].to_numpy()
        cl = df["close"].to_numpy()
        prev_hi = df["high"].shift(1).to_numpy()
        idx = df.index
        state = 0
        for i in range(len(df)):
            if idx[i] < t0:
                out.at[idx[i], sym] = 0.0
                continue
            rng = hi[i] - lo[i]
            if not (math.isfinite(rng) and rng > 0.0 and math.isfinite(cl[i])):
                out.at[idx[i], sym] = state * weight
                continue
            ibs = (cl[i] - lo[i]) / rng
            if state == 0:
                if ibs < buy_thr:
                    state = 1
                elif long_short and ibs > sell_thr:
                    state = -1
            elif state == 1:
                hit_exit = (math.isfinite(prev_hi[i]) and cl[i] > prev_hi[i]) if exit_prev_high else (ibs > sell_thr)
                if hit_exit:
                    state = -1 if (long_short and ibs > sell_thr) else 0
            elif state == -1:
                if ibs < buy_thr:
                    state = 1
            out.at[idx[i], sym] = state * weight
    return out


def _macd_mr_targets(frames: dict[str, pd.DataFrame], *, eval_start: str, weight: float = 0.50) -> pd.DataFrame:
    t0 = pd.Timestamp(eval_start, tz="UTC")
    all_idx = sorted(set().union(*(df.index for df in frames.values())))
    out = pd.DataFrame(0.0, index=pd.DatetimeIndex(all_idx), columns=sorted(frames), dtype=float)
    for sym, df in frames.items():
        cl = df["close"]
        ema12 = cl.ewm(span=12, adjust=False).mean()
        ema26 = cl.ewm(span=26, adjust=False).mean()
        macd = (ema12 - ema26).to_numpy()
        sig = (ema12 - ema26).ewm(span=9, adjust=False).mean().to_numpy()
        idx = df.index
        state = 0
        for i in range(len(df)):
            if idx[i] < t0 or i < 34:
                out.at[idx[i], sym] = 0.0
                continue
            if state == 0:
                if macd[i] < 0.0 and macd[i] > sig[i] and macd[i - 1] <= sig[i - 1]:
                    state = 1
            else:
                if macd[i] > 0.0 or macd[i] < sig[i]:
                    state = 0
            out.at[idx[i], sym] = state * weight
    return out


def _monday_turnaround_targets(
    frames: dict[str, pd.DataFrame],
    *,
    eval_start: str,
    next_day_exit: bool = False,
    weight: float = 0.25,
) -> pd.DataFrame:
    t0 = pd.Timestamp(eval_start, tz="UTC")
    all_idx = sorted(set().union(*(df.index for df in frames.values())))
    out = pd.DataFrame(0.0, index=pd.DatetimeIndex(all_idx), columns=sorted(frames), dtype=float)
    for sym, df in frames.items():
        cl = df["close"].to_numpy()
        hi = df["high"].to_numpy()
        idx = df.index
        state = 0
        for i in range(len(df)):
            if idx[i] < t0 or i < 1:
                out.at[idx[i], sym] = 0.0
                continue
            if state == 0:
                if idx[i].weekday() == 0 and cl[i] < cl[i - 1]:
                    state = 1
            else:
                if next_day_exit:
                    state = 0
                elif cl[i] > hi[i - 1]:
                    state = 0
            out.at[idx[i], sym] = state * weight
    return out


def _random_duration_matched_targets(targets: pd.DataFrame, eval_start: str, rng: np.random.Generator) -> pd.DataFrame:
    """Permute non-overlapping active trade runs per symbol, preserving exact count & exposure."""
    t0 = pd.Timestamp(eval_start, tz="UTC")
    out = pd.DataFrame(0.0, index=targets.index, columns=targets.columns, dtype=float)
    active_mask = targets.index >= t0
    active_idx = targets.index[active_mask]
    n_bars = len(active_idx)
    if n_bars < 2:
        return out

    for col in targets.columns:
        vals = targets.loc[active_mask, col].to_numpy(dtype=float)
        runs: list[tuple[int, float]] = []
        i = 0
        while i < n_bars:
            if abs(vals[i]) > 0.0:
                wv = vals[i]
                j = i + 1
                while j < n_bars and abs(vals[j] - wv) <= 1e-12:
                    j += 1
                runs.append((j - i, wv))
                i = j
            else:
                i += 1
        if not runs:
            continue
        rng.shuffle(runs)
        m = len(runs)
        total_active = sum(d for d, _ in runs)
        total_gap = n_bars - total_active
        new_vals = np.zeros(n_bars, dtype=float)
        if total_gap >= m - 1:
            # Stars-and-bars with >= 1 cash bar between consecutive runs
            free = total_gap - (m - 1)
            splits = np.sort(rng.choice(free + m, size=m, replace=False))
            gaps = np.empty(m + 1, dtype=int)
            prev = -1
            for k in range(m):
                gaps[k] = int(splits[k] - prev - 1)
                prev = int(splits[k])
            gaps[m] = int(free + m - 1 - prev)
            pos = int(gaps[0])
            for k, (dur, wv) in enumerate(runs):
                new_vals[pos : pos + dur] = wv
                pos += dur + (1 if k < m - 1 else 0) + int(gaps[k + 1])
        else:
            gaps_raw = np.zeros(m + 1, dtype=int)
            if total_gap > 0:
                for g in rng.integers(0, m + 1, size=total_gap):
                    gaps_raw[int(g)] += 1
            pos = int(gaps_raw[0])
            for k, (dur, wv) in enumerate(runs):
                new_vals[pos : pos + dur] = wv
                pos += dur + int(gaps_raw[k + 1])
        out.loc[active_mask, col] = new_vals
    return out


def _placebo_p(placebo_srs: list[float], real_sr: float) -> float:
    return round((1 + sum(1 for x in placebo_srs if x >= real_sr)) / (1 + len(placebo_srs)), 4)


def _classify(
    m1: dict[str, Any],
    m2: dict[str, Any],
    subs: dict[str, Any],
    early_key: str,
    dd_limit: float,
    placebo_p: float,
) -> tuple[str, dict[str, bool]]:
    early_ok = (subs.get(early_key) or {}).get("total_return", -1.0) > 0.0
    late_ok = (subs.get("sub_2023_26") or {}).get("total_return", -1.0) > 0.0
    val_ok = (subs.get("val") or {}).get("total_return", -1.0) > 0.0
    gates = {
        "ret_pos": m1["total_return"] > 0.0,
        "sr_ge_070": m1["sharpe"] >= 0.70,
        "cost_2x_pos": m2["total_return"] > 0.0,
        "early_pos": early_ok,
        "late_pos": late_ok,
        "val_pos": val_ok,
        "dd_ok": m1["max_drawdown"] >= dd_limit,
        "placebo_ok": placebo_p <= 0.10,
    }
    if all(gates.values()):
        return "screen_pass", gates
    if m1["total_return"] > 0.0 and m1["sharpe"] >= 0.40:
        return "partial", gates
    return "fail", gates


def _pack_result(
    res: dict[str, Any],
    targets: pd.DataFrame,
    *,
    is_crypto: bool,
    eval_start: str,
    eval_end: str,
    subs_spec: list[tuple[str, str, str]],
    assert_solvent: bool = True,
) -> tuple[dict[str, Any], pd.Series]:
    eq = _to_daily_eq(res["equity"], eval_start, eval_end) if is_crypto else _to_us_daily_eq(res["equity"], eval_start, eval_end)
    ppy = 365 if is_crypto else 252
    em = _metrics_pack(eq, ppy)
    em["subs"] = _sub_metrics(eq, subs_spec, ppy)
    em["trades"] = _extract_trade_stats(res.get("fills") or [], INITIAL_CAPITAL)
    em["time_in_market_pct"] = round(_time_in_market(targets, eval_start) * 100.0, 2)
    em["commission_usd"] = round(float(res.get("commission", 0.0)), 2)
    em["turnover_usd"] = round(float(res.get("turnover", 0.0)), 2)
    em["bankrupt"] = bool(res.get("bankrupt", False))
    em["fill_count"] = int(res.get("fill_count", 0))
    carry = res.get("carry") or {}
    if carry:
        em["funding_paid"] = round(float(carry.get("total_carry_paid", 0.0)), 2)
        em["funding_covered"] = int(carry.get("covered", 0))
        em["funding_obs"] = int(carry.get("observations", 0))
    if assert_solvent:
        assert not em["bankrupt"], "Unexpected bankrupt=True in unlevered run"
    assert math.isfinite(em["sharpe"]) and math.isfinite(em["total_return"]), f"Non-finite metrics: {em}"
    return em, eq


def _btc_ema6_60_vol20_diag(df_1d: pd.DataFrame, carry: nt_engine.CarryConfig) -> tuple[dict[str, Any], pd.Series]:
    cl = df_1d["close"]
    ema6 = cl.ewm(span=6, adjust=False).mean()
    ema60 = cl.ewm(span=60, adjust=False).mean()
    raw_sig = np.sign(ema6 - ema60)
    vol30 = cl.pct_change(fill_method=None).rolling(30, min_periods=20).std(ddof=1) * math.sqrt(365.0)
    scale = (0.20 / vol30.clip(lower=0.05)).clip(lower=0.25, upper=1.0).fillna(1.0)
    w = (raw_sig * scale).where(df_1d.index >= pd.Timestamp(CRYPTO_EVAL_START, tz="UTC"), 0.0).fillna(0.0)
    tgt = pd.DataFrame({"BTCUSDT": w}, index=df_1d.index)
    res = nt_engine.run_portfolio(
        {"BTCUSDT": df_1d}, tgt, market="crypto", bar_interval="1d",
        initial_capital=INITIAL_CAPITAL, execution="next_open",
        commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=carry, periods_per_year=365,
    )
    return _pack_result(res, tgt, is_crypto=True, eval_start=CRYPTO_EVAL_START, eval_end=CRYPTO_EVAL_END, subs_spec=CRYPTO_SUBS)


def run_study() -> dict[str, Any]:
    print("1/4 Loading NAS MySQL data (holdouts strictly sealed: crypto 2026-05-29+, US 2026-06-18+)...", flush=True)
    btc_4h = _fetch_crypto_df("BTCUSDT", "4h")
    eth_4h = _fetch_crypto_df("ETHUSDT", "4h")
    sol_4h = _fetch_crypto_df("SOLUSDT", "4h")
    btc_1d = _fetch_crypto_df("BTCUSDT", "1d")
    btc_fr = _load_funding_map("BTCUSDT")
    eth_fr = _load_funding_map("ETHUSDT")
    sol_fr = _load_funding_map("SOLUSDT")

    spy = _fetch_us_df("SPY")
    qqq = _fetch_us_df("QQQ")
    iwm = _fetch_us_df("IWM")
    gld = _fetch_us_df("GLD")
    print(
        f"  BTC 4h={len(btc_4h)} ({btc_4h.index[0].date()}..{btc_4h.index[-1].date()}), "
        f"ETH 4h={len(eth_4h)}, SOL 4h={len(sol_4h)} | "
        f"SPY={len(spy)} ({spy.index[0].date()}..{spy.index[-1].date()}), QQQ={len(qqq)}, IWM={len(iwm)}, GLD={len(gld)}",
        flush=True,
    )

    print("2/4 Running Crypto H1 (BTCUSDT 4h Donchian + plateau + ETH/SOL + 20x placebos)...", flush=True)
    carry_btc = nt_engine.CarryConfig(market="crypto", funding_rates={"BTCUSDT": btc_fr}, funding_multiplier=3.0)
    carry_eth = nt_engine.CarryConfig(market="crypto", funding_rates={"ETHUSDT": eth_fr}, funding_multiplier=3.0)
    carry_sol = nt_engine.CarryConfig(market="crypto", funding_rates={"SOLUSDT": sol_fr}, funding_multiplier=3.0)

    t_h1 = _donchian_targets("BTCUSDT", btc_4h, 40, 20, eval_start=CRYPTO_EVAL_START, long_short=False, weight=1.0)
    t_bh_btc = pd.DataFrame({"BTCUSDT": (btc_4h.index >= pd.Timestamp(CRYPTO_EVAL_START, tz="UTC")).astype(float)}, index=btc_4h.index)
    t_don_20_10 = _donchian_targets("BTCUSDT", btc_4h, 20, 10, eval_start=CRYPTO_EVAL_START)
    t_don_55_20 = _donchian_targets("BTCUSDT", btc_4h, 55, 20, eval_start=CRYPTO_EVAL_START)
    t_don_100_50 = _donchian_targets("BTCUSDT", btc_4h, 100, 50, eval_start=CRYPTO_EVAL_START)
    t_don_ls_40_20 = _donchian_targets("BTCUSDT", btc_4h, 40, 20, eval_start=CRYPTO_EVAL_START, long_short=True)

    t_s = time.time()
    btc_diag: dict[str, Any] = {}
    pl_h1_srs: list[float] = []
    with nt_engine.PortfolioEngineSession(
        {"BTCUSDT": btc_4h}, market="crypto", bar_interval="4h",
        initial_capital=INITIAL_CAPITAL, execution="next_open",
        commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=carry_btc, periods_per_year=365,
    ) as sess1:
        h1_1x, h1_eq = _pack_result(sess1.run(_transition_targets(t_h1)), t_h1, is_crypto=True, eval_start=CRYPTO_EVAL_START, eval_end=CRYPTO_EVAL_END, subs_spec=CRYPTO_SUBS)
        print(f"  [H1 BTC_DONCHIAN_4H_40_20 1x] {time.time()-t_s:.1f}s | ret={h1_1x['total_return']*100:+.2f}% SR={h1_1x['sharpe']:+.3f} DD={h1_1x['max_drawdown']*100:.2f}% trades={h1_1x['trades']['n_trades']} PF={h1_1x['trades']['profit_factor']} fund={h1_1x.get('funding_paid',0):+.0f} cov={h1_1x.get('funding_covered',0)}/{h1_1x.get('funding_obs',0)}", flush=True)
        for lbl, tgt in [
            ("DON_20_10", t_don_20_10),
            ("DON_55_20", t_don_55_20),
            ("DON_100_50", t_don_100_50),
            ("DON_LS_40_20", t_don_ls_40_20),
        ]:
            m_d, _ = _pack_result(sess1.run(_transition_targets(tgt)), tgt, is_crypto=True, eval_start=CRYPTO_EVAL_START, eval_end=CRYPTO_EVAL_END, subs_spec=CRYPTO_SUBS, assert_solvent=False)
            btc_diag[lbl] = m_d
        for i in range(PLACEBO_DRAWS):
            tp = _random_duration_matched_targets(t_h1, CRYPTO_EVAL_START, np.random.default_rng(SEED + 100 + i))
            rr = sess1.run(_transition_targets(tp), compute_full_metrics=False)
            eq_p = _to_daily_eq(rr["equity"], CRYPTO_EVAL_START, CRYPTO_EVAL_END)
            pl_h1_srs.append(_metrics_pack(eq_p, 365)["sharpe"])

    # Spot Buy-and-Hold BTC benchmark (no perpetual funding bleed; perp 1x BH hit -$34.6k on 2022-11-21 from cumulative 2021 funding).
    rr_bh_spot = nt_engine.run_portfolio(
        {"BTCUSDT": btc_4h}, _transition_targets(t_bh_btc), market="crypto", bar_interval="4h",
        initial_capital=INITIAL_CAPITAL, execution="next_open",
        commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=None, periods_per_year=365,
    )
    btc_bh, _ = _pack_result(rr_bh_spot, t_bh_btc, is_crypto=True, eval_start=CRYPTO_EVAL_START, eval_end=CRYPTO_EVAL_END, subs_spec=CRYPTO_SUBS)
    btc_diag["BTC_BH"] = btc_bh

    with nt_engine.PortfolioEngineSession(
        {"BTCUSDT": btc_4h}, market="crypto", bar_interval="4h",
        initial_capital=INITIAL_CAPITAL, execution="next_open",
        commission=COMM_2X, slippage=SLIP_2X, leverage=1.0, carry=carry_btc, periods_per_year=365,
    ) as sess2:
        h1_2x, _ = _pack_result(sess2.run(_transition_targets(t_h1)), t_h1, is_crypto=True, eval_start=CRYPTO_EVAL_START, eval_end=CRYPTO_EVAL_END, subs_spec=CRYPTO_SUBS)

    btc_diag["BTC_EMA6_60_VOL20_1D"], _ = _btc_ema6_60_vol20_diag(btc_1d, carry_btc)

    # Transfer checks: ETHUSDT 4h & SOLUSDT 4h
    for sym, df_c, cr in [("ETHUSDT", eth_4h, carry_eth), ("SOLUSDT", sol_4h, carry_sol)]:
        es = max(CRYPTO_EVAL_START, str((df_c.index[0] + pd.Timedelta(days=8)).date()))
        tc = _donchian_targets(sym, df_c, 40, 20, eval_start=es)
        rr = nt_engine.run_portfolio(
            {sym: df_c}, _transition_targets(tc), market="crypto", bar_interval="4h",
            initial_capital=INITIAL_CAPITAL, execution="next_open",
            commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=cr, periods_per_year=365,
        )
        mc, _ = _pack_result(rr, tc, is_crypto=True, eval_start=es, eval_end=CRYPTO_EVAL_END, subs_spec=CRYPTO_SUBS, assert_solvent=False)
        btc_diag[f"{sym}_DON_40_20"] = mc

    p_h1 = _placebo_p(pl_h1_srs, h1_1x["sharpe"])
    print(f"  [H1 2x] ret={h1_2x['total_return']*100:+.2f}% SR={h1_2x['sharpe']:+.3f} | placebo med={np.median(pl_h1_srs):+.3f} p={p_h1}", flush=True)

    print("3/4 Running US H2 (IBS) & H3 (MACD MR) + close-fill parity + Monday Turnaround + 20x placebos...", flush=True)
    us_pair = {"SPY": spy, "QQQ": qqq}
    t_h2 = _ibs_targets(us_pair, eval_start=US_EVAL_START, buy_thr=0.20, sell_thr=0.80, weight=0.50)
    t_h3 = _macd_mr_targets(us_pair, eval_start=US_EVAL_START, weight=0.50)
    t_ibs_10 = _ibs_targets(us_pair, eval_start=US_EVAL_START, buy_thr=0.10, sell_thr=0.80, weight=0.50)
    t_ibs_prevh = _ibs_targets(us_pair, eval_start=US_EVAL_START, buy_thr=0.25, exit_prev_high=True, weight=0.50)
    t_ibs_ls = _ibs_targets(us_pair, eval_start=US_EVAL_START, buy_thr=0.20, sell_thr=0.80, long_short=True, weight=0.50)
    t_spy_bh = pd.DataFrame({"SPY": (spy.index >= pd.Timestamp(US_EVAL_START, tz="UTC")).astype(float)}, index=spy.index)
    t_qqq_bh = pd.DataFrame({"QQQ": (qqq.index >= pd.Timestamp(US_EVAL_START, tz="UTC")).astype(float)}, index=qqq.index)

    pl_h2_srs, pl_h3_srs = [], []
    us_diag: dict[str, Any] = {}
    with nt_engine.PortfolioEngineSession(
        us_pair, market="us", bar_interval="1d",
        initial_capital=INITIAL_CAPITAL, execution="next_open",
        commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=None, periods_per_year=252,
    ) as us1:
        h2_1x, h2_eq = _pack_result(us1.run(_transition_targets(t_h2)), t_h2, is_crypto=False, eval_start=US_EVAL_START, eval_end=US_EVAL_END, subs_spec=US_SUBS)
        h3_1x, h3_eq = _pack_result(us1.run(_transition_targets(t_h3)), t_h3, is_crypto=False, eval_start=US_EVAL_START, eval_end=US_EVAL_END, subs_spec=US_SUBS)
        us_diag["SPY_BH"], spy_eq = _pack_result(us1.run(_transition_targets(t_spy_bh)), t_spy_bh, is_crypto=False, eval_start=US_EVAL_START, eval_end=US_EVAL_END, subs_spec=US_SUBS)
        us_diag["QQQ_BH"], qqq_eq = _pack_result(us1.run(_transition_targets(t_qqq_bh)), t_qqq_bh, is_crypto=False, eval_start=US_EVAL_START, eval_end=US_EVAL_END, subs_spec=US_SUBS)
        for lbl, tgt in [
            ("IBS_10_80", t_ibs_10),
            ("IBS_25_PREV_HIGH", t_ibs_prevh),
            ("IBS_LONG_SHORT", t_ibs_ls),
        ]:
            us_diag[lbl], _ = _pack_result(us1.run(_transition_targets(tgt)), tgt, is_crypto=False, eval_start=US_EVAL_START, eval_end=US_EVAL_END, subs_spec=US_SUBS)
        for i in range(PLACEBO_DRAWS):
            tp2 = _random_duration_matched_targets(t_h2, US_EVAL_START, np.random.default_rng(SEED + 200 + i))
            eq2 = _to_us_daily_eq(us1.run(_transition_targets(tp2), compute_full_metrics=False)["equity"], US_EVAL_START, US_EVAL_END)
            pl_h2_srs.append(_metrics_pack(eq2, 252)["sharpe"])
            tp3 = _random_duration_matched_targets(t_h3, US_EVAL_START, np.random.default_rng(SEED + 300 + i))
            eq3 = _to_us_daily_eq(us1.run(_transition_targets(tp3), compute_full_metrics=False)["equity"], US_EVAL_START, US_EVAL_END)
            pl_h3_srs.append(_metrics_pack(eq3, 252)["sharpe"])

    with nt_engine.PortfolioEngineSession(
        us_pair, market="us", bar_interval="1d",
        initial_capital=INITIAL_CAPITAL, execution="next_open",
        commission=COMM_2X, slippage=SLIP_2X, leverage=1.0, carry=None, periods_per_year=252,
    ) as us2:
        h2_2x, _ = _pack_result(us2.run(_transition_targets(t_h2)), t_h2, is_crypto=False, eval_start=US_EVAL_START, eval_end=US_EVAL_END, subs_spec=US_SUBS)
        h3_2x, _ = _pack_result(us2.run(_transition_targets(t_h3)), t_h3, is_crypto=False, eval_start=US_EVAL_START, eval_end=US_EVAL_END, subs_spec=US_SUBS)

    with nt_engine.PortfolioEngineSession(
        us_pair, market="us", bar_interval="1d",
        initial_capital=INITIAL_CAPITAL, execution="close",
        commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=None, periods_per_year=252,
    ) as usc:
        us_diag["H2_IBS_CLOSE_FILL"], _ = _pack_result(usc.run(_transition_targets(t_h2)), t_h2, is_crypto=False, eval_start=US_EVAL_START, eval_end=US_EVAL_END, subs_spec=US_SUBS)
        us_diag["H3_MACD_CLOSE_FILL"], _ = _pack_result(usc.run(_transition_targets(t_h3)), t_h3, is_crypto=False, eval_start=US_EVAL_START, eval_end=US_EVAL_END, subs_spec=US_SUBS)

    # Bonus non-K: Monday Turnaround across SPY, QQQ, IWM, GLD
    mt_frames = {"SPY": spy, "QQQ": qqq, "IWM": iwm, "GLD": gld}
    t_mt_ph = _monday_turnaround_targets(mt_frames, eval_start=US_EVAL_START, next_day_exit=False, weight=0.25)
    t_mt_nd = _monday_turnaround_targets(mt_frames, eval_start=US_EVAL_START, next_day_exit=True, weight=0.25)
    with nt_engine.PortfolioEngineSession(
        mt_frames, market="us", bar_interval="1d",
        initial_capital=INITIAL_CAPITAL, execution="next_open",
        commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=None, periods_per_year=252,
    ) as mto:
        us_diag["MT_PREV_HIGH_NEXT_OPEN"], _ = _pack_result(mto.run(_transition_targets(t_mt_ph)), t_mt_ph, is_crypto=False, eval_start=US_EVAL_START, eval_end=US_EVAL_END, subs_spec=US_SUBS)
        us_diag["MT_NEXT_DAY_NEXT_OPEN"], _ = _pack_result(mto.run(_transition_targets(t_mt_nd)), t_mt_nd, is_crypto=False, eval_start=US_EVAL_START, eval_end=US_EVAL_END, subs_spec=US_SUBS)
    with nt_engine.PortfolioEngineSession(
        mt_frames, market="us", bar_interval="1d",
        initial_capital=INITIAL_CAPITAL, execution="close",
        commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=None, periods_per_year=252,
    ) as mtc:
        us_diag["MT_PREV_HIGH_CLOSE"], _ = _pack_result(mtc.run(_transition_targets(t_mt_ph)), t_mt_ph, is_crypto=False, eval_start=US_EVAL_START, eval_end=US_EVAL_END, subs_spec=US_SUBS)
        us_diag["MT_NEXT_DAY_CLOSE"], _ = _pack_result(mtc.run(_transition_targets(t_mt_nd)), t_mt_nd, is_crypto=False, eval_start=US_EVAL_START, eval_end=US_EVAL_END, subs_spec=US_SUBS)

    p_h2 = _placebo_p(pl_h2_srs, h2_1x["sharpe"])
    p_h3 = _placebo_p(pl_h3_srs, h3_1x["sharpe"])
    print(f"  [H2 US_IBS 1x]  ret={h2_1x['total_return']*100:+.2f}% SR={h2_1x['sharpe']:+.3f} DD={h2_1x['max_drawdown']*100:.2f}% 2x={h2_2x['total_return']*100:+.2f}% close={us_diag['H2_IBS_CLOSE_FILL']['total_return']*100:+.2f}% p={p_h2}", flush=True)
    print(f"  [H3 US_MACD 1x] ret={h3_1x['total_return']*100:+.2f}% SR={h3_1x['sharpe']:+.3f} DD={h3_1x['max_drawdown']*100:.2f}% 2x={h3_2x['total_return']*100:+.2f}% close={us_diag['H3_MACD_CLOSE_FILL']['total_return']*100:+.2f}% p={p_h3}", flush=True)

    print("4/4 Computing live-overlap comparisons, SPY synergy & verdicts...", flush=True)
    synergy: dict[str, Any] = {}
    r_spy = spy_eq.pct_change().dropna()
    r_qqq = qqq_eq.pct_change().dropna()
    for lbl, eq in [("H2_IBS", h2_eq), ("H3_MACD", h3_eq)]:
        r = eq.pct_change().dropna()
        idx = r.index.intersection(r_spy.index).intersection(r_qqq.index)
        b_eq = INITIAL_CAPITAL * (1.0 + 0.50 * r.loc[idx] + 0.50 * r_spy.loc[idx]).cumprod()
        synergy[lbl] = {
            "corr_spy": round(float(r.loc[idx].corr(r_spy.loc[idx])), 3),
            "corr_qqq": round(float(r.loc[idx].corr(r_qqq.loc[idx])), 3),
            "blend50_spy": _metrics_pack(b_eq, 252),
        }

    live_ref = {}
    if BLEND_RESULTS.exists():
        bd = json.loads(BLEND_RESULTS.read_text(encoding="utf-8")).get("arms", {})
        for k in ("LIVE_EXACT", "BLEND_60_20_20", "SPY_BH"):
            if k in bd:
                live_ref[k] = {x: bd[k][x] for x in ("total_return", "cagr", "sharpe", "max_drawdown") if x in bd[k]}

    v_h1, g_h1 = _classify(h1_1x, h1_2x, h1_1x["subs"], "sub_2020_22", -0.35, p_h1)
    v_h2, g_h2 = _classify(h2_1x, h2_2x, h2_1x["subs"], "sub_2018_22", -0.25, p_h2)
    v_h3, g_h3 = _classify(h3_1x, h3_2x, h3_1x["subs"], "sub_2018_22", -0.25, p_h3)

    return {
        "windows": {
            "crypto": [CRYPTO_EVAL_START, CRYPTO_EVAL_END],
            "crypto_holdout_sealed": CRYPTO_HOLDOUT,
            "us": [US_EVAL_START, US_EVAL_END],
            "us_holdout_sealed": US_HOLDOUT,
        },
        "H1_BTC_DONCHIAN_4H_L40_20": {"net_1x": h1_1x, "net_2x": h1_2x, "placebo_med_sr": round(float(np.median(pl_h1_srs)), 4), "placebo_p": p_h1},
        "H2_US_IBS_BUY_ONLY_SPY_QQQ": {"net_1x": h2_1x, "net_2x": h2_2x, "placebo_med_sr": round(float(np.median(pl_h2_srs)), 4), "placebo_p": p_h2},
        "H3_US_MACD_MR_SPY_QQQ": {"net_1x": h3_1x, "net_2x": h3_2x, "placebo_med_sr": round(float(np.median(pl_h3_srs)), 4), "placebo_p": p_h3},
        "crypto_diagnostics": btc_diag,
        "us_diagnostics": us_diag,
        "synergy_us": synergy,
        "live_overlap_ref_2019_08_to_2026_06": live_ref,
        "trials": {
            "h1": {"track": "fq_crypto", "idea_id": "zenom-btc-donchian-4h-l40-20-v1", "verdict": v_h1, "gates": g_h1, "placebo_p": p_h1, "baseline_version": "btc-bh-4h-v1"},
            "h2": {"track": "fq_us", "idea_id": "zenom-us-ibs-buy-only-spy-qqq-v1", "verdict": v_h2, "gates": g_h2, "placebo_p": p_h2, "baseline_version": "mom_ls_invvol_v1"},
            "h3": {"track": "fq_us", "idea_id": "zenom-us-macd-mr-spy-qqq-v1", "verdict": v_h3, "gates": g_h3, "placebo_p": p_h3, "baseline_version": "mom_ls_invvol_v1"},
        },
    }


def append_to_ledger(payload: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    specs = [
        ("h1", payload["H1_BTC_DONCHIAN_4H_L40_20"]),
        ("h2", payload["H2_US_IBS_BUY_ONLY_SPY_QQQ"]),
        ("h3", payload["H3_US_MACD_MR_SPY_QQQ"]),
    ]
    for tkey, block in specs:
        tr = payload["trials"][tkey]
        m1, m2 = block["net_1x"], block["net_2x"]
        dk = f"{tr['track']}:{tr['idea_id']}:{prereg_sha[:12]}"
        metrics = {
            "total_return": m1["total_return"],
            "cagr": m1["cagr"],
            "sharpe": m1["sharpe"],
            "max_drawdown": m1["max_drawdown"],
            "cost2x_total_return": m2["total_return"],
            "val_return": (m1["subs"].get("val") or {}).get("total_return"),
            "profit_factor": m1["trades"]["profit_factor"],
            "n_trades": m1["trades"]["n_trades"],
            "placebo_p": tr["placebo_p"],
        }

        def _build(_k: int, previous: list[dict[str, Any]], _tr=tr, _dk=dk, _m=metrics) -> dict[str, Any]:
            if any(r.get("dedupe_key") == _dk for r in previous):
                raise RuntimeError(f"duplicate:{_dk}")
            return {
                "stage": "S1",
                "change_type": "E",
                "idea_id": _tr["idea_id"],
                "baseline_version": _tr["baseline_version"],
                "verdict": _tr["verdict"],
                "dedupe_key": _dk,
                "prereg": str(PREREG.relative_to(REPO)),
                "prereg_sha256": prereg_sha,
                "report": str(REPORT_MD.relative_to(REPO)),
                "metrics": _m,
            }

        try:
            written.append(evolution_ledger.append_event(ledger_path, tr["track"], _build))
        except RuntimeError as exc:
            if not str(exc).startswith("duplicate:"):
                raise
    return written


def _fmt_sub(sub: dict[str, Any] | None) -> str:
    if not sub:
        return "n/a"
    return f"{sub['total_return']*100:+.1f}% ({sub['sharpe']:+.2f})"


def write_report(payload: dict[str, Any], prereg_sha: str, path: Path) -> None:
    tr = payload["trials"]
    h1, h2, h3 = payload["H1_BTC_DONCHIAN_4H_L40_20"], payload["H2_US_IBS_BUY_ONLY_SPY_QQQ"], payload["H3_US_MACD_MR_SPY_QQQ"]
    cd, ud = payload["crypto_diagnostics"], payload["us_diagnostics"]
    lines = [
        "# `@ZenomTrader` / `@swiftcapeas` / `PhotonTest` Public Strategies — S1 Report",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-25-zenom-strategies-s1-prereg.md` (`SHA-256: {prereg_sha}`)",
        f"- **Windows**: Crypto `{payload['windows']['crypto'][0]}..{payload['windows']['crypto'][1]}` (`holdout {payload['windows']['crypto_holdout_sealed']}+` sealed) | US `{payload['windows']['us'][0]}..{payload['windows']['us'][1]}` (`holdout {payload['windows']['us_holdout_sealed']}+` sealed)",
        "- **Engine**: `scripts/backtest/nt_engine.py` (`NautilusTrader 1.222.0 + QuantStats 0.0.86`, `next_open` primary, real Binance funding × `3.0` on crypto)",
        "",
        "## Primary Trial Verdicts",
        f"- **H1 (`fq_crypto K=71`) `BTC_DONCHIAN_4H_L40_20`**: **`{tr['h1']['verdict']}`** — placebo `p={tr['h1']['placebo_p']}` (median SR `{h1['placebo_med_sr']:+.3f}`), gates `{tr['h1']['gates']}`",
        f"- **H2 (`fq_us K=67`) `US_IBS_BUY_ONLY_SPY_QQQ`**: **`{tr['h2']['verdict']}`** — placebo `p={tr['h2']['placebo_p']}` (median SR `{h2['placebo_med_sr']:+.3f}`), gates `{tr['h2']['gates']}`",
        f"- **H3 (`fq_us K=68`) `US_MACD_MR_SPY_QQQ`**: **`{tr['h3']['verdict']}`** — placebo `p={tr['h3']['placebo_p']}` (median SR `{h3['placebo_med_sr']:+.3f}`), gates `{tr['h3']['gates']}`",
        "",
        "## 1. Crypto (`BTCUSDT 4h`, `2020-01-15..2026-05-28`, Real Funding)",
        "",
        "| Arm | 1× Ret / CAGR / SR / DD | 2× Ret | `2020–22` / `2023–26` / `val` | Trades / WR / PF / Avg | Time / Funding |",
        "|---|---|---:|---|---|---|",
    ]
    def _c_row(lbl: str, m: dict[str, Any], ret2: str = "-") -> str:
        t = m["trades"]
        s = m["subs"]
        return (
            f"| `{lbl}` | {m['total_return']*100:+.2f}% / {m['cagr']*100:+.2f}% / {m['sharpe']:+.3f} / {m['max_drawdown']*100:.2f}% | "
            f"{ret2} | {_fmt_sub(s.get('sub_2020_22'))} / {_fmt_sub(s.get('sub_2023_26'))} / {_fmt_sub(s.get('val'))} | "
            f"{t['n_trades']} / {t['win_rate']*100:.1f}% / {t['profit_factor']:.2f} / {t['avg_trade_ret']*100:+.2f}% | "
            f"{m['time_in_market_pct']:.1f}% / {m.get('funding_paid',0):+.0f} |"
        )
    lines.append(_c_row("H1 BTC_DONCHIAN_4H_40_20", h1["net_1x"], f"{h1['net_2x']['total_return']*100:+.2f}%"))
    for k in ("BTC_BH", "BTC_EMA6_60_VOL20_1D", "DON_20_10", "DON_55_20", "DON_100_50", "DON_LS_40_20", "ETHUSDT_DON_40_20", "SOLUSDT_DON_40_20"):
        if k in cd:
            lines.append(_c_row(f"diag {k}", cd[k]))

    lines.extend([
        "",
        "## 2. US ETFs (`SPY/QQQ` Primary & `SPY/QQQ/IWM/GLD` Monday Turnaround, `2018-01-15..2026-06-17`)",
        "",
        "| Arm | 1× Ret / CAGR / SR / DD | 2× Ret | `2018–22` / `2023–26` / `val` | Trades / WR / PF / Avg / Worst | Time / `ex3_tr` |",
        "|---|---|---:|---|---|---|",
    ])
    def _u_row(lbl: str, m: dict[str, Any], ret2: str = "-") -> str:
        t = m["trades"]
        s = m["subs"]
        return (
            f"| `{lbl}` | {m['total_return']*100:+.2f}% / {m['cagr']*100:+.2f}% / {m['sharpe']:+.3f} / {m['max_drawdown']*100:.2f}% | "
            f"{ret2} | {_fmt_sub(s.get('sub_2018_22'))} / {_fmt_sub(s.get('sub_2023_26'))} / {_fmt_sub(s.get('val'))} | "
            f"{t['n_trades']} / {t['win_rate']*100:.1f}% / {t['profit_factor']:.2f} / {t['avg_trade_ret']*100:+.2f}% / {t['worst_trade_ret']*100:+.2f}% | "
            f"{m['time_in_market_pct']:.1f}% / {t['ex_top3_trades_ret_pct']:+.1f}% |"
        )
    lines.append(_u_row("H2 US_IBS_BUY_ONLY_SPY_QQQ", h2["net_1x"], f"{h2['net_2x']['total_return']*100:+.2f}%"))
    lines.append(_u_row("H3 US_MACD_MR_SPY_QQQ", h3["net_1x"], f"{h3['net_2x']['total_return']*100:+.2f}%"))
    for k in (
        "H2_IBS_CLOSE_FILL",
        "H3_MACD_CLOSE_FILL",
        "IBS_10_80",
        "IBS_25_PREV_HIGH",
        "IBS_LONG_SHORT",
        "MT_PREV_HIGH_NEXT_OPEN",
        "MT_NEXT_DAY_NEXT_OPEN",
        "MT_PREV_HIGH_CLOSE",
        "MT_NEXT_DAY_CLOSE",
        "SPY_BH",
        "QQQ_BH",
    ):
        if k in ud:
            lines.append(_u_row(f"diag {k}", ud[k]))

    lines.extend([
        "",
        "## 3. Live-Overlap Comparison (`2019-08-05..2026-06-08`) & `SPY` Synergy",
        f"- **H2 `live_overlap`**: `{h2['net_1x']['subs'].get('live_overlap')}` | **`feb_2018`**: `{h2['net_1x']['subs'].get('feb_2018')}`",
        f"- **H3 `live_overlap`**: `{h3['net_1x']['subs'].get('live_overlap')}`",
        f"- **Reference (`docs/research/2026-12-24-blend-60-20-20-results.json`)**: ```json\n{json.dumps(payload['live_overlap_ref_2019_08_to_2026_06'], indent=2)}\n```",
        f"- **Synergy vs `SPY_BH`/`QQQ_BH`**: ```json\n{json.dumps(payload['synergy_us'], indent=2)}\n```",
        "",
    ])
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-ledger", action="store_true")
    parser.add_argument("--append-from-results", action="store_true")
    args = parser.parse_args()

    prereg_sha = guard_prereg()
    if args.append_from_results:
        payload = json.loads(RESULTS_JSON.read_text(encoding="utf-8"))
        assert payload["prereg_sha256"] == prereg_sha
        rows = append_to_ledger(payload, prereg_sha)
        print(f"Appended {len(rows)} ledger rows: {[(r['track'], r['K'], r['idea_id'], r['verdict']) for r in rows]}", flush=True)
        return 0

    t0 = time.time()
    payload = run_study()
    payload["generated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    payload["elapsed_s"] = round(time.time() - t0, 1)
    payload["prereg_sha256"] = prereg_sha

    RESULTS_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report(payload, prereg_sha, REPORT_MD)

    if not args.no_ledger:
        rows = append_to_ledger(payload, prereg_sha)
        print(f"Appended {len(rows)} ledger rows: {[(r['track'], r['K'], r['idea_id'], r['verdict']) for r in rows]}", flush=True)
    print(f"Done in {payload['elapsed_s']}s -> {REPORT_MD.relative_to(REPO)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
