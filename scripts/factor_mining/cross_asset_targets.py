"""Causal Cross-Asset TSMOM Target Generators, Forward Shadow Ledgers & Beats-Live Summary.

Tracks the 9 orthogonal macro + crypto assets from Scheme 2:
  - TradFi ETFs (7): SPY, EFA, IEF, TLT, GLD, DBC, UUP
  - Crypto (2, 252 trading-day warmup): BTC (BTC-USD), ETH (ETH-USD)

Outputs (all under ``data/factor_mining/cross_asset/``):
  1. ``quant_targets_tsmom_lc.json`` + ``paper_nav_tsmom_lc.json/jsonl``
     Exact ``TSMOM_LONG_CASH_VOL15`` (fq_us K=51): unlevered, long/cash SMA210, 0.35 cap, 1.00x gross.
  2. ``quant_targets_tsmom_bi.json`` + ``paper_nav_tsmom_bi.json/jsonl``
     Exact ``TSMOM_BI_VOL15`` (fq_us K=50): bi-directional 12m sign, 0.50 cap, 2.00x gross.
  3. ``paper_nav_blend_60_40_lc.json/jsonl`` (fq_us K=53):
     60% actual UI ``因子量化-美股-LONG100动量（模拟）`` equity + 40% ``TSMOM_LC`` shadow equity.
  4. ``paper_nav_blend_60_40_bi.json/jsonl`` (fq_us K=52):
     60% actual UI ``因子量化-美股-LONG100动量（模拟）`` equity + 40% ``TSMOM_BI`` shadow equity.
  5. ``data/promotion/beats_live_status.json``:
     Structured S1 + S2 comparison showing clearly which paper/shadow strategies outperform
     the online live baseline (``因子量化-美股（实盘）`` / ``因子量化-加密（实盘）``).

All signals are strictly causal <= as_of; fills execute at next_open with 5bp fee + 3bp slippage.
Live trading configs in data/data.db are strictly READ-ONLY and never modified.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from typing import Any
import urllib.request

import numpy as np
import pandas as pd

from scripts.promotion import cashflow

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CROSS_DIR = REPO_ROOT / "data/factor_mining/cross_asset"
DEFAULT_DB = REPO_ROOT / "data/data.db"
DEFAULT_PROMOTION_DIR = REPO_ROOT / "data/promotion"
DEFAULT_LEDGER_PATH = REPO_ROOT / "data/evolution/ledger.jsonl"

TARGETS_LC_FILENAME = "quant_targets_tsmom_lc.json"
TARGETS_BI_FILENAME = "quant_targets_tsmom_bi.json"
TARGETS_FILENAME = TARGETS_LC_FILENAME  # backwards compat

LEDGER_STATE_LC = "paper_nav_tsmom_lc.json"
LEDGER_HIST_LC = "paper_nav_tsmom_lc.jsonl"
LEDGER_STATE_FILENAME = LEDGER_STATE_LC  # backwards compat
LEDGER_HISTORY_FILENAME = LEDGER_HIST_LC  # backwards compat

LEDGER_STATE_BI = "paper_nav_tsmom_bi.json"
LEDGER_HIST_BI = "paper_nav_tsmom_bi.jsonl"

BLEND_STATE_LC = "paper_nav_blend_60_40_lc.json"
BLEND_HIST_LC = "paper_nav_blend_60_40_lc.jsonl"
BLEND_STATE_BI = "paper_nav_blend_60_40_bi.json"
BLEND_HIST_BI = "paper_nav_blend_60_40_bi.jsonl"
DBMF_STATE = "paper_nav_dbmf_bh.json"
DBMF_HIST = "paper_nav_dbmf_bh.jsonl"
BLEND_STATE_602020 = "paper_nav_blend_60_20_20.json"
BLEND_HIST_602020 = "paper_nav_blend_60_20_20.jsonl"
BEATS_LIVE_FILENAME = "beats_live_status.json"

US_LIVE_NAME = "因子量化-美股（实盘）"
US_LONG100_PAPER_NAME = "因子量化-美股-LONG100动量（模拟）"
US_QLIB_PAPER_NAME = "因子量化-美股-Qlib多因子（模拟）"
US_VOLSCALE_PAPER_NAME = "因子量化-美股-波动率缩放（模拟）"
US_CTRL_PAPER_NAME = "因子量化-美股（程序化模拟）"
CROSS_UI_PAPER_NAME = "因子量化-跨资产-TSMOM_LC（模拟）"
CRYPTO_LIVE_NAME = "因子量化-加密（实盘）"
CRYPTO_EMA_PAPER_NAME = "因子量化-加密-EMA6_60-Vol20（模拟）"

ASSET_MAP: dict[str, str] = {
    "SPY": "SPY",
    "EFA": "EFA",
    "IEF": "IEF",
    "TLT": "TLT",
    "GLD": "GLD",
    "DBC": "DBC",
    "UUP": "UUP",
    "BTC": "BTC-USD",
    "ETH": "ETH-USD",
}
SYMBOLS: list[str] = list(ASSET_MAP.keys())

MOM_WARMUP = 252
SMA_WINDOW = 210
VOL_WINDOW = 60
VOL_FLOOR = 0.02
TARGET_VOL = 0.15
WEIGHT_CAP = 0.35
GROSS_CAP = 1.00
BI_WEIGHT_CAP = 0.50
BI_GROSS_CAP = 2.00
REBAL_TRADING_DAYS = 20
HORIZON_CAL_DAYS = 28

INITIAL_CASH = 10_000.0
FEE_BPS = 5.0
SLIPPAGE_BPS = 3.0
COST_RATE = (FEE_BPS + SLIPPAGE_BPS) / 10_000.0

RULE_META: dict[str, Any] = {
    "name": "tsmom_long_cash_vol15_v1",
    "long_gross": 1.0,
    "short_gross": 0.0,
    "max_name_weight": WEIGHT_CAP,
    "sma_window": SMA_WINDOW,
    "vol_window": VOL_WINDOW,
    "vol_floor": VOL_FLOOR,
    "vol_target_ann": TARGET_VOL,
    "warmup_days": MOM_WARMUP,
    "rebalance_trading_days": REBAL_TRADING_DAYS,
    "long_only": True,
    "leverage": 1.0,
}

RULE_META_BI: dict[str, Any] = {
    "name": "tsmom_bi_vol15_v1",
    "long_gross": 2.0,
    "short_gross": 2.0,
    "max_name_weight": BI_WEIGHT_CAP,
    "mom_window": MOM_WARMUP,
    "vol_window": VOL_WINDOW,
    "vol_floor": VOL_FLOOR,
    "vol_target_ann": TARGET_VOL,
    "warmup_days": MOM_WARMUP,
    "rebalance_trading_days": REBAL_TRADING_DAYS,
    "long_only": False,
    "leverage": 2.0,
}


def _utc_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with open(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        tmp_path.replace(path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _atomic_write_json_list(path: Path, payload: list[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(payload).encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with open(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        tmp_path.replace(path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _fetch_yahoo_daily(yahoo_ticker: str, *, range_str: str = "2y", timeout: int = 20) -> list[list[Any]]:
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_ticker}"
        f"?range={range_str}&interval=1d&includeAdjustedClose=true"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    res = (payload.get("chart") or {}).get("result") or []
    if not res:
        raise ValueError(f"Empty Yahoo response for {yahoo_ticker}")
    item = res[0]
    ts_list = item.get("timestamp") or []
    quote = ((item.get("indicators") or {}).get("quote") or [{}])[0]
    adj_wrap = (item.get("indicators") or {}).get("adjclose") or [{}]
    adj_list = adj_wrap[0].get("adjclose") if adj_wrap else None
    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []
    vols = quote.get("volume") or []

    rows: list[list[Any]] = []
    for i, ts in enumerate(ts_list):
        if i >= len(closes) or closes[i] is None or opens[i] is None or highs[i] is None or lows[i] is None:
            continue
        c_raw = float(closes[i])
        if c_raw <= 0:
            continue
        adj_factor = 1.0
        if adj_list is not None and i < len(adj_list) and adj_list[i] is not None:
            adj_factor = float(adj_list[i]) / c_raw
        d_str = dt.datetime.fromtimestamp(int(ts), tz=dt.timezone.utc).strftime("%Y-%m-%d")
        rows.append([
            d_str,
            round(float(opens[i]) * adj_factor, 6),
            round(float(highs[i]) * adj_factor, 6),
            round(float(lows[i]) * adj_factor, 6),
            round(c_raw * adj_factor, 6),
            float(vols[i] or 0.0) if i < len(vols) else 0.0,
        ])
    return rows


def refresh_bars(cross_dir: Path, *, range_str: str = "2y") -> dict[str, str]:
    cross_dir.mkdir(parents=True, exist_ok=True)
    status: dict[str, str] = {}
    today_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    for sym, ticker in list(ASSET_MAP.items()) + [("DBMF", "DBMF")]:
        path = cross_dir / f"{sym}.json"
        existing: dict[str, list[Any]] = {}
        if path.is_file():
            for row in json.loads(path.read_text(encoding="utf-8")):
                if row and isinstance(row[0], str):
                    existing[row[0]] = row
        try:
            fresh = _fetch_yahoo_daily(ticker, range_str=range_str)
            for row in fresh:
                if row[0] < today_utc:
                    existing[row[0]] = row
            merged = [existing[k] for k in sorted(existing.keys())]
            _atomic_write_json_list(path, merged)
            status[sym] = f"ok:{len(merged)}:{merged[-1][0] if merged else 'empty'}"
        except Exception as exc:
            status[sym] = f"cached:{exc}"
    return status


def load_aligned_closes_and_opens(cross_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DatetimeIndex]:
    raw: dict[str, pd.DataFrame] = {}
    for sym in SYMBOLS:
        p = cross_dir / f"{sym}.json"
        if not p.is_file():
            raise FileNotFoundError(f"Missing cross-asset file: {p}")
        rows = json.loads(p.read_text(encoding="utf-8"))
        df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume"])
        df["date"] = pd.to_datetime(df["date"])
        df = df.set_index("date").sort_index()
        df = df[~df.index.duplicated(keep="last")]
        raw[sym] = df

    cal = pd.DatetimeIndex(raw["SPY"].index)
    cal.name = "date"
    closes = pd.DataFrame({s: pd.to_numeric(raw[s]["close"].reindex(cal), errors="coerce") for s in SYMBOLS}, index=cal)
    opens = pd.DataFrame({s: pd.to_numeric(raw[s]["open"].reindex(cal), errors="coerce") for s in SYMBOLS}, index=cal)
    return closes, opens, cal


def _compute_tsmom_weights(closes: pd.DataFrame, *, mode: str, as_of: pd.Timestamp | None = None) -> dict[str, Any]:
    if as_of is not None:
        closes = closes.loc[:as_of]
    if closes.empty:
        return {"status": "no_data", "weights": {}, "as_of": None, "details": {}}

    rets = closes.pct_change(fill_method=None)
    vol60 = (rets.rolling(VOL_WINDOW, min_periods=VOL_WINDOW).std(ddof=1) * np.sqrt(252.0)).clip(lower=VOL_FLOOR)
    sma210 = closes.rolling(SMA_WINDOW, min_periods=SMA_WINDOW).mean()
    mom252 = closes / closes.shift(MOM_WARMUP) - 1.0

    last_dt = closes.index[-1]
    c_row, v_row, s_row, m_row = closes.loc[last_dt], vol60.loc[last_dt], sma210.loc[last_dt], mom252.loc[last_dt]

    active = [
        sym for sym in SYMBOLS
        if pd.notna(c_row[sym]) and float(c_row[sym]) > 0
        and pd.notna(v_row[sym]) and np.isfinite(float(v_row[sym]))
        and pd.notna(s_row[sym]) and np.isfinite(float(s_row[sym]))
        and pd.notna(m_row[sym]) and np.isfinite(float(m_row[sym]))
    ]
    n_elig = len(active)
    if n_elig == 0:
        return {"status": "insufficient_history", "weights": {}, "as_of": str(last_dt.date()), "details": {}}

    budget = TARGET_VOL / float(n_elig)
    weights: dict[str, float] = {}
    details: dict[str, dict[str, Any]] = {}
    for sym in active:
        close_v, sma_v, vol_v, mom_v = float(c_row[sym]), float(s_row[sym]), float(v_row[sym]), float(m_row[sym])
        trend_on = close_v > sma_v
        if mode == "long_cash":
            raw_w = min(budget / vol_v, WEIGHT_CAP) if trend_on else 0.0
        elif mode == "bi":
            sign_v = 1.0 if mom_v > 0 else (-1.0 if mom_v < 0 else 0.0)
            raw_w = float(np.clip(sign_v * budget / vol_v, -BI_WEIGHT_CAP, BI_WEIGHT_CAP))
        else:
            raise ValueError(f"Unknown mode: {mode}")
        if abs(raw_w) > 1e-12:
            weights[sym] = raw_w
        details[sym] = {
            "close": round(close_v, 4),
            "sma210": round(sma_v, 4),
            "vol60_ann": round(vol_v, 4),
            "mom252": round(mom_v, 4),
            "trend_on": bool(trend_on),
        }

    cap = GROSS_CAP if mode == "long_cash" else BI_GROSS_CAP
    gross = sum(abs(v) for v in weights.values())
    if gross > cap and gross > 0:
        scale = cap / gross
        weights = {k: v * scale for k, v in weights.items()}
        gross = sum(abs(v) for v in weights.values())

    weights = {k: round(float(v), 6) for k, v in sorted(weights.items()) if abs(v) > 1e-6}
    gross_out = float(sum(abs(v) for v in weights.values()))
    return {
        "status": "ok",
        "as_of": str(last_dt.date()),
        "eligible_count": n_elig,
        "gross_exposure": round(gross_out, 6),
        "cash_weight": round(float(max(0.0, 1.0 - gross_out)), 6),
        "net_exposure": round(float(sum(weights.values())), 6),
        "weights": weights,
        "details": details,
    }


def compute_tsmom_lc_weights(closes: pd.DataFrame, as_of: pd.Timestamp | None = None) -> dict[str, Any]:
    """Compute exact TSMOM_LONG_CASH_VOL15 target weights strictly <= as_of."""
    return _compute_tsmom_weights(closes, mode="long_cash", as_of=as_of)


def compute_tsmom_bi_weights(closes: pd.DataFrame, as_of: pd.Timestamp | None = None) -> dict[str, Any]:
    """Compute exact TSMOM_BI_VOL15 target weights strictly <= as_of."""
    return _compute_tsmom_weights(closes, mode="bi", as_of=as_of)


def build_targets_payload(res: dict[str, Any], *, mode: str = "long_cash") -> dict[str, Any]:
    as_of = str(res.get("as_of") or "")
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    rule = dict(RULE_META if mode == "long_cash" else RULE_META_BI)
    tag = "lc" if mode == "long_cash" else "bi"
    note = (
        "Yahoo 日线计价，无杠杆/不做空；同时支持 Go paper-only cross_asset 模拟经纪与 Python 影子账本。"
        if mode == "long_cash"
        else "双向 12m TSMOM 影子模拟目标（上限 2.0x，允许做空，仅由 paper_nav_tsmom_bi.json/jsonl 追踪前向净值）。"
    )
    return {
        "version": 1,
        "market": "cross_asset",
        "status": res["status"],
        "reason": None if res["status"] == "ok" else res["status"],
        "generated_at": _utc_iso(),
        "as_of": as_of,
        "run_id": f"cross-asset-tsmom-{tag}-{as_of}-{stamp}",
        "horizon": HORIZON_CAL_DAYS,
        "rule": rule,
        "eligible_count": int(res.get("eligible_count", 0)),
        "gross_exposure": float(res.get("gross_exposure", 0.0)),
        "net_exposure": float(res.get("net_exposure", 0.0)),
        "cash_weight": float(res.get("cash_weight", 1.0)),
        "weights": res.get("weights", {}),
        "diagnostics": res.get("details", {}),
        "venue_note": note,
    }


def _step_shadow_ledger(
    cross_dir: Path,
    closes: pd.DataFrame,
    opens: pd.DataFrame,
    latest_targets: dict[str, Any],
    *,
    mode: str,
    state_filename: str,
    hist_filename: str,
    strategy_id: str,
) -> dict[str, Any]:
    """Advance strictly causal forward shadow ledger (supports long-only or signed bi-directional)."""
    state_path = cross_dir / state_filename
    hist_path = cross_dir / hist_filename
    as_of_str = str(latest_targets["as_of"])
    as_of_ts = pd.Timestamp(as_of_str)
    rule_name = RULE_META["name"] if mode == "long_cash" else RULE_META_BI["name"]

    if state_path.is_file():
        state = json.loads(state_path.read_text(encoding="utf-8"))
    else:
        state = {
            "strategy_id": strategy_id,
            "rule": rule_name,
            "initial_cash": INITIAL_CASH,
            "fee_bps": FEE_BPS,
            "slippage_bps": SLIPPAGE_BPS,
            "started_at": as_of_str,
            "last_marked_as_of": None,
            "last_rebal_idx": None,
            "last_rebal_as_of": None,
            "pending_weights": latest_targets["weights"],
            "pending_signal_as_of": as_of_str,
            "cash": INITIAL_CASH,
            "positions": {},  # sym -> signed shares (positive = long, negative = short)
            "equity": INITIAL_CASH,
            "peak_equity": INITIAL_CASH,
            "max_drawdown": 0.0,
            "total_fees_and_slip": 0.0,
            "rebalance_count": 0,
            "trades": [],
        }

    cal = closes.index
    if as_of_ts not in cal:
        return state

    last_marked = state.get("last_marked_as_of")
    start_dates = cal[cal > pd.Timestamp(last_marked)] if last_marked else cal[cal >= as_of_ts]
    new_records: list[dict[str, Any]] = []

    for d in start_dates:
        d_str = str(d.date())
        d_pos = int(cal.get_loc(d))
        rebalanced_today = False
        trade_cost_today = 0.0

        if state.get("pending_weights") is not None and state.get("pending_signal_as_of") != d_str:
            target_w: dict[str, float] = {
                k: float(v)
                for k, v in state["pending_weights"].items()
                if (float(v) > 0 if mode == "long_cash" else abs(float(v)) > 0)
            }
            cash = float(state["cash"])
            positions: dict[str, float] = {k: float(v) for k, v in state["positions"].items() if abs(float(v)) > 1e-12}
            open_eq = cash
            for sym, qty in positions.items():
                px = float(opens.at[d, sym]) if sym in opens.columns and pd.notna(opens.at[d, sym]) else float(closes.at[d, sym])
                open_eq += qty * px

            all_syms = sorted(set(positions.keys()) | set(target_w.keys()))
            new_pos: dict[str, float] = {}
            new_cash = cash
            trades_today: list[dict[str, Any]] = []
            for sym in all_syms:
                px = float(opens.at[d, sym]) if sym in opens.columns and pd.notna(opens.at[d, sym]) else float(closes.at[d, sym])
                if not np.isfinite(px) or px <= 0:
                    if abs(positions.get(sym, 0.0)) > 1e-12:
                        new_pos[sym] = positions[sym]
                    continue
                old_qty = positions.get(sym, 0.0)
                tgt_notional = open_eq * target_w.get(sym, 0.0)
                tgt_qty = tgt_notional / px
                delta = tgt_qty - old_qty
                if abs(delta * px) < 1.0:
                    if abs(old_qty) > 1e-12:
                        new_pos[sym] = old_qty
                    continue
                notional = abs(delta) * px
                cost = notional * COST_RATE
                trade_cost_today += cost
                new_cash -= delta * px + cost
                if abs(tgt_qty) > 1e-9:
                    new_pos[sym] = round(tgt_qty, 8)
                trades_today.append({
                    "date": d_str,
                    "symbol": sym,
                    "side": "BUY" if delta > 0 else "SELL",
                    "qty": round(abs(delta), 6),
                    "price": round(px, 4),
                    "cost_usd": round(cost, 4),
                })

            state["cash"] = round(new_cash, 6)
            state["positions"] = new_pos
            state["total_fees_and_slip"] = round(float(state["total_fees_and_slip"]) + trade_cost_today, 6)
            state["last_rebal_idx"] = d_pos
            state["last_rebal_as_of"] = str(state["pending_signal_as_of"])
            state["rebalance_count"] = int(state["rebalance_count"]) + 1
            state["pending_weights"] = None
            state["pending_signal_as_of"] = None
            state["trades"] = (list(state.get("trades") or []) + trades_today)[-200:]
            rebalanced_today = True

        net_pos_val = 0.0
        gross_pos_val = 0.0
        for sym, qty in state["positions"].items():
            px = float(closes.at[d, sym])
            if np.isfinite(px) and px > 0:
                net_pos_val += float(qty) * px
                gross_pos_val += abs(float(qty)) * px
        eq = float(state["cash"]) + net_pos_val
        peak = max(float(state["peak_equity"]), eq)
        dd = (eq / peak - 1.0) if peak > 0 else 0.0
        max_dd = min(float(state["max_drawdown"]), dd)

        state["equity"] = round(eq, 4)
        state["peak_equity"] = round(peak, 4)
        state["max_drawdown"] = round(max_dd, 6)
        state["last_marked_as_of"] = d_str

        last_idx = state.get("last_rebal_idx")
        if last_idx is not None and (d_pos - int(last_idx)) >= REBAL_TRADING_DAYS and state.get("pending_weights") is None:
            sig = _compute_tsmom_weights(closes, mode=mode, as_of=d)
            if sig["status"] == "ok":
                state["pending_weights"] = sig["weights"]
                state["pending_signal_as_of"] = d_str

        new_records.append({
            "date": d_str,
            "equity": state["equity"],
            "cash": round(float(state["cash"]), 4),
            "gross_exposure": round(gross_pos_val / eq, 4) if eq > 0 else 0.0,
            "net_exposure": round(net_pos_val / eq, 4) if eq > 0 else 0.0,
            "drawdown": round(dd, 6),
            "rebalanced": rebalanced_today,
            "trade_cost_usd": round(trade_cost_today, 4),
            "n_positions": len(state["positions"]),
        })

    _atomic_write_json(state_path, state)
    if new_records:
        with open(hist_path, "a", encoding="utf-8") as fh:
            for rec in new_records:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return state


def step_paper_ledger(
    cross_dir: Path,
    closes: pd.DataFrame,
    opens: pd.DataFrame,
    latest_targets: dict[str, Any],
) -> dict[str, Any]:
    return _step_shadow_ledger(
        cross_dir, closes, opens, latest_targets,
        mode="long_cash",
        state_filename=LEDGER_STATE_LC,
        hist_filename=LEDGER_HIST_LC,
        strategy_id="cross-asset-tsmom-lc-vol15-paper",
    )


def _read_db_trader_snapshots(db_path: Path) -> dict[str, dict[str, Any]]:
    """Read-only snapshot of live and paper factor_quant traders from data/data.db."""
    if not db_path.is_file():
        return {}
    out: dict[str, dict[str, Any]] = {}
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute(
            """
            SELECT t.id, t.name, t.is_running, t.initial_balance, e.exchange_type, s.config
            FROM traders t
            JOIN exchanges e ON t.exchange_id = e.id
            JOIN strategies s ON t.strategy_id = s.id
            WHERE s.config LIKE '%factor_quant%'
            """
        ).fetchall()
        for r in rows:
            tid = str(r["id"])
            init_bal = float(r["initial_balance"] or 0.0)
            eq_row = con.execute(
                "SELECT total_equity, timestamp, position_count FROM trader_equity_snapshots "
                "WHERE trader_id = ? ORDER BY timestamp DESC LIMIT 1",
                (tid,),
            ).fetchone()
            first_row = con.execute(
                "SELECT total_equity, timestamp FROM trader_equity_snapshots "
                "WHERE trader_id = ? ORDER BY timestamp ASC LIMIT 1",
                (tid,),
            ).fetchone()
            equity = float(eq_row["total_equity"]) if eq_row else None
            ts = str(eq_row["timestamp"]) if eq_row else None
            pos_cnt = int(eq_row["position_count"] or 0) if eq_row else 0
            # Fallback to stock_paper_accounts cash + cost basis if no equity snapshot yet
            if equity is None:
                acct = con.execute(
                    "SELECT cash, initial_cash FROM stock_paper_accounts WHERE trader_id = ?", (tid,)
                ).fetchone()
                if acct:
                    init_bal = float(acct["initial_cash"] or init_bal)
                    pv = con.execute(
                        "SELECT COALESCE(SUM(quantity * avg_price), 0) AS mv, COUNT(*) AS cnt "
                        "FROM stock_paper_positions WHERE trader_id = ? AND UPPER(status) = 'OPEN'",
                        (tid,),
                    ).fetchone()
                    equity = float(acct["cash"] or 0.0) + float(pv["mv"] or 0.0)
                    pos_cnt = int(pv["cnt"] or 0)
            ret = None
            flow_warnings: list[str] = []
            recorded_transfers: list[dict[str, Any]] = []
            inferred_transfers: list[dict[str, Any]] = []
            if equity is not None and str(r["exchange_type"]).lower() != "paper" and first_row is not None:
                twr, finfo = cashflow.flow_adjusted_window_return(con, tid)
                if twr is not None:
                    ret = twr
                    recorded_transfers = finfo.get("recorded_transfers", [])
                    inferred_transfers = finfo.get("inferred_transfers", [])
                    flow_warnings = finfo.get("warnings", [])
            if ret is None and equity is not None and init_bal > 0:
                ret = (equity / init_bal) - 1.0
            out[str(r["name"])] = {
                "trader_id": tid,
                "name": str(r["name"]),
                "is_running": bool(r["is_running"]),
                "exchange_type": str(r["exchange_type"]),
                "initial_balance": round(init_bal, 2),
                "equity": round(equity, 4) if equity is not None else None,
                "return_pct": round(ret, 6) if ret is not None else None,
                "position_count": pos_cnt,
                "snapshot_at": ts,
                "first_snapshot_at": str(first_row["timestamp"]) if first_row else None,
                "cashflow_adjusted": bool(recorded_transfers or inferred_transfers),
                "recorded_transfers": recorded_transfers,
                "inferred_transfers": inferred_transfers,
                "flow_warnings": flow_warnings,
            }
            # Attach sparse helper to look up equity at/after a given start date
            out[str(r["name"])]["_db_path"] = str(db_path)
    except sqlite3.Error as exc:
        print(f"warning: failed reading trader snapshots from {db_path}: {exc}")
        return {}
    finally:
        con.close()
    return out


def _step_blend_tracker(
    cross_dir: Path,
    *,
    state_filename: str,
    hist_filename: str,
    strategy_id: str,
    as_of: str,
    long100_ret: float | None,
    tsmom_state: dict[str, Any],
) -> dict[str, Any]:
    """Track synthetic forward 60/40 blend using real LONG100 UI paper return + TSMOM shadow return."""
    state_path = cross_dir / state_filename
    hist_path = cross_dir / hist_filename
    tsmom_ret = (float(tsmom_state["equity"]) / float(tsmom_state["initial_cash"]) - 1.0) if tsmom_state.get("initial_cash") else 0.0
    if state_path.is_file():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        # Anchor LONG100 starting return once when blend begins so both legs start at 1.00
        if state.get("long100_anchor_ret") is None and long100_ret is not None:
            state["long100_anchor_ret"] = float(long100_ret)
    else:
        state = {
            "strategy_id": strategy_id,
            "weights": {"LONG100_paper": 0.60, "TSMOM_shadow": 0.40},
            "initial_equity": INITIAL_CASH,
            "started_at": as_of,
            "last_as_of": None,
            "long100_anchor_ret": float(long100_ret) if long100_ret is not None else None,
            "tsmom_anchor_ret": tsmom_ret,
            "equity": INITIAL_CASH,
            "return_pct": 0.0,
            "peak_equity": INITIAL_CASH,
            "max_drawdown": 0.0,
        }

    if long100_ret is None or state.get("long100_anchor_ret") is None:
        long_leg_ret = 0.0
        long_leg_live = False
    else:
        long_leg_ret = (1.0 + float(long100_ret)) / (1.0 + float(state["long100_anchor_ret"])) - 1.0
        long_leg_live = True

    ts_leg_ret = (1.0 + tsmom_ret) / (1.0 + float(state.get("tsmom_anchor_ret") or 0.0)) - 1.0
    blend_ret = 0.60 * long_leg_ret + 0.40 * ts_leg_ret
    eq = float(state["initial_equity"]) * (1.0 + blend_ret)
    peak = max(float(state["peak_equity"]), eq)
    dd = (eq / peak - 1.0) if peak > 0 else 0.0
    max_dd = min(float(state["max_drawdown"]), dd)

    state.update({
        "last_as_of": as_of,
        "long100_leg_live": long_leg_live,
        "long100_leg_return_pct": round(long_leg_ret, 6),
        "tsmom_leg_return_pct": round(ts_leg_ret, 6),
        "return_pct": round(blend_ret, 6),
        "equity": round(eq, 4),
        "peak_equity": round(peak, 4),
        "max_drawdown": round(max_dd, 6),
        "updated_at": _utc_iso(),
    })
    _atomic_write_json(state_path, state)

    # Append at most one record per date
    last_logged = None
    if hist_path.is_file():
        lines = hist_path.read_text(encoding="utf-8").strip().splitlines()
        if lines:
            try:
                last_logged = json.loads(lines[-1]).get("date")
            except json.JSONDecodeError:
                last_logged = None
    if last_logged != as_of:
        with open(hist_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "date": as_of,
                "equity": state["equity"],
                "return_pct": state["return_pct"],
                "long100_leg_return_pct": state["long100_leg_return_pct"],
                "tsmom_leg_return_pct": state["tsmom_leg_return_pct"],
                "drawdown": round(dd, 6),
            }, ensure_ascii=False) + "\n")
    return state


def _step_dbmf_bh_shadow(cross_dir: Path, cal: pd.DatetimeIndex, as_of_str: str) -> dict[str, Any] | None:
    """Track strictly causal DBMF ETF buy-and-hold shadow NAV (next_open entry + 8bp cost)."""
    dbmf_path = cross_dir / "DBMF.json"
    if not dbmf_path.is_file():
        return None
    rows = json.loads(dbmf_path.read_text(encoding="utf-8"))
    if not rows:
        return None
    df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume"])
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()
    df = df[~df.index.duplicated(keep="last")]
    closes = pd.to_numeric(df["close"], errors="coerce").reindex(cal).ffill()
    opens = pd.to_numeric(df["open"], errors="coerce").reindex(cal).ffill()

    state_path = cross_dir / DBMF_STATE
    hist_path = cross_dir / DBMF_HIST
    as_of_ts = pd.Timestamp(as_of_str)
    if as_of_ts not in cal:
        return None

    if state_path.is_file():
        state = json.loads(state_path.read_text(encoding="utf-8"))
    else:
        state = {
            "strategy_id": "dbmf-bh-shadow",
            "symbol": "DBMF",
            "initial_cash": INITIAL_CASH,
            "fee_bps": FEE_BPS,
            "slippage_bps": SLIPPAGE_BPS,
            "started_at": as_of_str,
            "last_marked_as_of": None,
            "entered": False,
            "entry_date": None,
            "entry_price": None,
            "shares": 0.0,
            "cash": INITIAL_CASH,
            "equity": INITIAL_CASH,
            "peak_equity": INITIAL_CASH,
            "max_drawdown": 0.0,
        }

    last_marked = state.get("last_marked_as_of")
    start_dates = cal[cal > pd.Timestamp(last_marked)] if last_marked else cal[cal >= as_of_ts]
    new_records: list[dict[str, Any]] = []
    for d in start_dates:
        d_str = str(d.date())
        if not state.get("entered") and d_str > str(state["started_at"]):
            px_open = float(opens.at[d]) if pd.notna(opens.at[d]) else float(closes.at[d])
            if np.isfinite(px_open) and px_open > 0:
                shares = float(state["cash"]) / (px_open * (1.0 + COST_RATE))
                cost = shares * px_open * COST_RATE
                state["shares"] = round(shares, 8)
                state["cash"] = round(max(0.0, float(state["cash"]) - shares * px_open - cost), 6)
                state["entry_date"] = d_str
                state["entry_price"] = round(px_open, 4)
                state["entered"] = True
        px_close = float(closes.at[d]) if pd.notna(closes.at[d]) else 0.0
        eq = float(state["cash"]) + float(state["shares"]) * (px_close if np.isfinite(px_close) else 0.0)
        peak = max(float(state["peak_equity"]), eq)
        dd = (eq / peak - 1.0) if peak > 0 else 0.0
        state["equity"] = round(eq, 4)
        state["peak_equity"] = round(peak, 4)
        state["max_drawdown"] = round(min(float(state["max_drawdown"]), dd), 6)
        state["last_marked_as_of"] = d_str
        new_records.append({"date": d_str, "equity": state["equity"], "drawdown": round(dd, 6)})

    _atomic_write_json(state_path, state)
    if new_records:
        with open(hist_path, "a", encoding="utf-8") as fh:
            for rec in new_records:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return state


def _step_blend_3leg_tracker(
    cross_dir: Path,
    *,
    as_of: str,
    long100_ret: float | None,
    tsmom_state: dict[str, Any],
    dbmf_state: dict[str, Any],
) -> dict[str, Any]:
    """Track synthetic forward 60/20/20 blend (LONG100 UI paper + TSMOM_LC + DBMF_BH shadows)."""
    state_path = cross_dir / BLEND_STATE_602020
    hist_path = cross_dir / BLEND_HIST_602020
    tsmom_ret = (float(tsmom_state["equity"]) / float(tsmom_state["initial_cash"]) - 1.0) if tsmom_state.get("initial_cash") else 0.0
    dbmf_ret = (float(dbmf_state["equity"]) / float(dbmf_state["initial_cash"]) - 1.0) if dbmf_state.get("initial_cash") else 0.0
    if state_path.is_file():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if state.get("long100_anchor_ret") is None and long100_ret is not None:
            state["long100_anchor_ret"] = float(long100_ret)
    else:
        state = {
            "strategy_id": "blend-60-20-20-long100-tsmom-lc-dbmf-paper",
            "weights": {"LONG100_paper": 0.60, "TSMOM_LC_shadow": 0.20, "DBMF_BH_shadow": 0.20},
            "initial_equity": INITIAL_CASH,
            "started_at": as_of,
            "last_as_of": None,
            "long100_anchor_ret": float(long100_ret) if long100_ret is not None else None,
            "tsmom_anchor_ret": tsmom_ret,
            "dbmf_anchor_ret": dbmf_ret,
            "equity": INITIAL_CASH,
            "return_pct": 0.0,
            "peak_equity": INITIAL_CASH,
            "max_drawdown": 0.0,
        }

    if long100_ret is None or state.get("long100_anchor_ret") is None:
        long_leg_ret = 0.0
        long_leg_live = False
    else:
        long_leg_ret = (1.0 + float(long100_ret)) / (1.0 + float(state["long100_anchor_ret"])) - 1.0
        long_leg_live = True

    ts_leg_ret = (1.0 + tsmom_ret) / (1.0 + float(state.get("tsmom_anchor_ret") or 0.0)) - 1.0
    dbmf_leg_ret = (1.0 + dbmf_ret) / (1.0 + float(state.get("dbmf_anchor_ret") or 0.0)) - 1.0
    blend_ret = 0.60 * long_leg_ret + 0.20 * ts_leg_ret + 0.20 * dbmf_leg_ret
    eq = float(state["initial_equity"]) * (1.0 + blend_ret)
    peak = max(float(state["peak_equity"]), eq)
    dd = (eq / peak - 1.0) if peak > 0 else 0.0
    state.update({
        "last_as_of": as_of,
        "long100_leg_live": long_leg_live,
        "long100_leg_return_pct": round(long_leg_ret, 6),
        "tsmom_leg_return_pct": round(ts_leg_ret, 6),
        "dbmf_leg_return_pct": round(dbmf_leg_ret, 6),
        "return_pct": round(blend_ret, 6),
        "equity": round(eq, 4),
        "peak_equity": round(peak, 4),
        "max_drawdown": round(min(float(state["max_drawdown"]), dd), 6),
        "updated_at": _utc_iso(),
    })
    _atomic_write_json(state_path, state)
    last_logged = None
    if hist_path.is_file():
        lines = hist_path.read_text(encoding="utf-8").strip().splitlines()
        if lines:
            try:
                last_logged = json.loads(lines[-1]).get("date")
            except json.JSONDecodeError:
                last_logged = None
    if last_logged != as_of:
        with open(hist_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "date": as_of,
                "equity": state["equity"],
                "return_pct": state["return_pct"],
                "long100_leg_return_pct": state["long100_leg_return_pct"],
                "tsmom_leg_return_pct": state["tsmom_leg_return_pct"],
                "dbmf_leg_return_pct": state["dbmf_leg_return_pct"],
                "drawdown": round(dd, 6),
            }, ensure_ascii=False) + "\n")
    return state


def _load_latest_ledger_entries(ledger_path: Path) -> dict[str, dict[str, Any]]:
    if not ledger_path.is_file():
        return {}
    by_id: dict[str, dict[str, Any]] = {}
    for line in ledger_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        idea_id = row.get("idea_id")
        if idea_id:
            by_id[str(idea_id)] = row
    return by_id


def _live_return_since(live_snap: dict[str, Any] | None, since_date_or_ts: str | None) -> float | None:
    """Compute flow-adjusted live trader TWR strictly over the same forward window >= since_date_or_ts."""
    if not live_snap or not since_date_or_ts or live_snap.get("equity") is None:
        return None
    db_p = live_snap.get("_db_path")
    if not db_p or not Path(db_p).is_file():
        return None
    cutoff = str(since_date_or_ts)[:10]
    con = sqlite3.connect(f"file:{db_p}?mode=ro", uri=True)
    try:
        start_dt = dt.datetime.fromisoformat(f"{cutoff}T00:00:00+00:00")
        twr, _ = cashflow.flow_adjusted_window_return(con, live_snap["trader_id"], start=start_dt)
        if twr is not None:
            return float(twr)
        row = con.execute(
            "SELECT total_equity FROM trader_equity_snapshots "
            "WHERE trader_id = ? AND substr(timestamp, 1, 10) >= ? "
            "ORDER BY timestamp ASC LIMIT 1",
            (live_snap["trader_id"], cutoff),
        ).fetchone()
    finally:
        con.close()
    if not row or not row[0] or float(row[0]) <= 0:
        return None
    return (float(live_snap["equity"]) / float(row[0])) - 1.0


def build_beats_live_status(
    *,
    db_path: Path,
    cross_dir: Path,
    ledger_path: Path,
    lc_state: dict[str, Any],
    bi_state: dict[str, Any],
    blend_lc_state: dict[str, Any],
    blend_bi_state: dict[str, Any],
    blend_602020_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Produce unified read-only summary highlighting which simulated strategies beat live."""
    traders = _read_db_trader_snapshots(db_path)
    ledger = _load_latest_ledger_entries(ledger_path)

    us_live = traders.get(US_LIVE_NAME)
    us_live_ret = us_live.get("return_pct") if us_live else None

    def _s1_block(idea_id: str) -> dict[str, Any]:
        row = ledger.get(idea_id)
        if not row:
            return {"k": None, "verdict": None, "cand_ret": None, "live_ret": None, "cand_sharpe": None, "cand_dd": None, "z_week": None}
        m = row.get("metrics") or {}
        return {
            "k": row.get("K"),
            "verdict": row.get("verdict"),
            "cand_ret": m.get("cand_total_return", m.get("broad_cand_ret")),
            "live_ret": m.get("live_total_return", m.get("broad_live_ret")),
            "cand_sharpe": m.get("cand_sharpe", m.get("broad_cand_sharpe")),
            "cand_dd": m.get("cand_max_drawdown", m.get("broad_cand_max_drawdown")),
            "z_week": m.get("paired_z_week"),
        }

    def _entry(
        *,
        id_: str,
        name: str,
        market: str,
        idea_id: str | None,
        s1_label: str,
        s1_beats_live: bool | None,
        s1_tier: str,
        paper_ret: float | None,
        paper_eq: float | None,
        paper_since: str | None = None,
        venue: str,
        trader_name: str | None = None,
        note: str = "",
        s1_override: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        s1 = s1_override if s1_override is not None else (_s1_block(idea_id) if idea_id else {})
        matched_live = (
            _live_return_since(us_live, paper_since)
            if (paper_ret is not None and market != "crypto" and paper_since)
            else None
        )
        delta_s2 = (paper_ret - matched_live) if (paper_ret is not None and matched_live is not None) else None
        beats_s2 = (delta_s2 > 0) if (delta_s2 is not None and abs(delta_s2) > 1e-6) else None
        return {
            "id": id_,
            "name": name,
            "market": market,
            "trader_name": trader_name,
            "venue": venue,
            "s1_k": s1.get("k"),
            "s1_verdict": s1.get("verdict") or s1_tier,
            "s1_beats_live": s1_beats_live,
            "s1_summary": s1_label,
            "s1_return_pct": s1.get("cand_ret"),
            "s1_sharpe": s1.get("cand_sharpe"),
            "s1_max_dd": s1.get("cand_dd"),
            "s1_z_week": s1.get("z_week"),
            "paper_equity": round(paper_eq, 2) if paper_eq is not None else None,
            "paper_return_pct": round(paper_ret, 6) if paper_ret is not None else None,
            "live_return_pct": round(matched_live, 6) if matched_live is not None else None,
            "s2_delta_vs_live_pct": round(delta_s2, 6) if delta_s2 is not None else None,
            "s2_beats_live": beats_s2,
            "s2_since": str(paper_since)[:10] if paper_since else None,
            "note": note,
        }

    long100_t = traders.get(US_LONG100_PAPER_NAME)
    cross_ui_t = traders.get(CROSS_UI_PAPER_NAME)
    qlib_t = traders.get(US_QLIB_PAPER_NAME)
    volscale_t = traders.get(US_VOLSCALE_PAPER_NAME)
    lc_ret = float(lc_state["equity"]) / float(lc_state["initial_cash"]) - 1.0 if lc_state.get("initial_cash") else 0.0
    bi_ret = float(bi_state["equity"]) / float(bi_state["initial_cash"]) - 1.0 if bi_state.get("initial_cash") else 0.0

    items = [
        _entry(
            id_="blend-60-20-20-long100-lc-dbmf",
            name="BLEND 60/20/20 (LONG100 + TSMOM_LC + DBMF)",
            market="cross_asset",
            idea_id="fq-us-blend-60-20-20-long100-tsmom-lc-dbmf-v1",
            s1_label="6.8y +174.71% / SR 1.159 / DD -19.55%（2022 +0.73%，vs 实盘 z=+3.24，月再平衡 +174.37%）",
            s1_beats_live=True,
            s1_tier="screen_pass",
            paper_ret=blend_602020_state.get("return_pct") if blend_602020_state else None,
            paper_eq=blend_602020_state.get("equity") if blend_602020_state else None,
            paper_since=blend_602020_state.get("started_at") if blend_602020_state else None,
            venue="shadow_running" if blend_602020_state else "s1_only",
            note="影子组合追踪：60% LONG100 UI 实际模拟盘 + 20% TSMOM_LC 影子 + 20% DBMF_BH 影子",
        ),
        _entry(
            id_="blend-60-20-20-excrypto",
            name="BLEND 60/20/20 去加密 (纯 TradFi)",
            market="cross_asset",
            idea_id="fq-us-blend-60-20-20-excrypto-v1",
            s1_label="6.8y +170.47% / SR 1.147 / DD -19.26%（2022 +0.94%，vs 实盘 z=+3.21，零加密）",
            s1_beats_live=True,
            s1_tier="screen_pass",
            paper_ret=None,
            paper_eq=None,
            venue="s1_only",
            note="零加密 7 ETF 消融验证，与全资产 60/20/20 高度一致",
        ),
        _entry(
            id_="blend-60-40-long100-lc",
            name="BLEND 60/40 (LONG100 + TSMOM_LC)",
            market="cross_asset",
            idea_id="fq-us-blend-60-40-long100-tsmom-lc-v1",
            s1_label="13.4y +446.08% / SR 1.141 / DD -19.80%（无杠杆零做空，vs 实盘 z=+4.63）",
            s1_beats_live=True,
            s1_tier="screen_pass",
            paper_ret=blend_lc_state.get("return_pct"),
            paper_eq=blend_lc_state.get("equity"),
            paper_since=blend_lc_state.get("started_at"),
            venue="shadow_running",
            note="影子组合追踪：60% LONG100 UI 实际模拟盘 + 40% TSMOM_LC 影子净值",
        ),
        _entry(
            id_="blend-60-40-long100-lc-excrypto",
            name="BLEND 60/40 去加密 (7 ETF)",
            market="cross_asset",
            idea_id="fq-us-blend-60-40-long100-tsmom-lc-excrypto-v1",
            s1_label="13.4y +405.40% / SR 1.096 / DD -19.42%（零加密无杠杆，vs 实盘 z=+4.46）",
            s1_beats_live=True,
            s1_tier="screen_pass",
            paper_ret=None,
            paper_eq=None,
            venue="s1_only",
            note="纯传统 7 ETF 消融验证，暂未单开影子账本",
        ),
        _entry(
            id_="blend-60-40-long100-bi",
            name="BLEND 60/40 (LONG100 + TSMOM_BI)",
            market="cross_asset",
            idea_id="fq-us-blend-60-40-long100-tsmom-v1",
            s1_label="13.4y +410.14% / SR 1.072 / DD -20.80%（双向 2x 腿，vs 实盘 z=+4.45）",
            s1_beats_live=True,
            s1_tier="screen_pass",
            paper_ret=blend_bi_state.get("return_pct"),
            paper_eq=blend_bi_state.get("equity"),
            paper_since=blend_bi_state.get("started_at"),
            venue="shadow_running",
            note="影子组合追踪：60% LONG100 UI 实际模拟盘 + 40% TSMOM_BI 影子净值",
        ),
        _entry(
            id_="tsmom-long-cash-vol15",
            name="TSMOM_LONG_CASH_VOL15 (9资产)",
            market="cross_asset",
            idea_id="fq-us-cross-asset-tsmom-long-cash-vol15-v1",
            s1_label="13.4y +141.30% / SR 1.284 / DD -6.99%（无杠杆不做空，vs 实盘 z=+4.33，安慰剂 p=0.191）",
            s1_beats_live=True,
            s1_tier="partial",
            paper_ret=(cross_ui_t.get("return_pct") if cross_ui_t and cross_ui_t.get("is_running") else lc_ret),
            paper_eq=(cross_ui_t.get("equity") if cross_ui_t and cross_ui_t.get("is_running") else lc_state.get("equity")),
            paper_since=(cross_ui_t.get("first_snapshot_at") if cross_ui_t and cross_ui_t.get("is_running") else lc_state.get("started_at")),
            venue=("ui_running" if cross_ui_t and cross_ui_t.get("is_running") else ("ui_stopped_shadow_running" if cross_ui_t else "shadow_running")),
            trader_name=CROSS_UI_PAPER_NAME if cross_ui_t else None,
            note="已挂接 Yahoo 影子账本；若 UI 模拟盘已启动则优先显示 UI 实账",
        ),
        _entry(
            id_="us-long100-ungated",
            name="美股 LONG100 纯多头动量",
            market="us",
            idea_id="fq-us-mom-long100-trend210-vs-live-v1",
            s1_label="13.4y 宽池 +777.80% / SR 1.005 / DD -30.89%（选股 p=0.0476；实盘口径 bStock 池有幸存者偏差）",
            s1_beats_live=True,
            s1_tier="partial",
            paper_ret=long100_t.get("return_pct") if long100_t else None,
            paper_eq=long100_t.get("equity") if long100_t else None,
            paper_since=long100_t.get("first_snapshot_at") if long100_t else None,
            venue="ui_running" if (long100_t and long100_t.get("is_running")) else "ui_stopped",
            trader_name=US_LONG100_PAPER_NAME if long100_t else None,
            note="UI 模拟盘跑 Binance bStock 池（~90 只），非标普 500 宽池 541",
            s1_override={"k": 48, "verdict": "partial", "cand_ret": 7.7780, "live_ret": -0.0916, "cand_sharpe": 1.005, "cand_dd": -0.3089, "z_week": 2.69},
        ),
        _entry(
            id_="tsmom-bi-vol15",
            name="TSMOM_BI_VOL15 (9资产双向)",
            market="cross_asset",
            idea_id="fq-us-cross-asset-tsmom-bi-vol15-v1",
            s1_label="13.4y +102.30% / SR 0.745 / DD -13.93%（2022 +5.71%，安慰剂 p=0.238）",
            s1_beats_live=True,
            s1_tier="partial",
            paper_ret=bi_ret,
            paper_eq=bi_state.get("equity"),
            paper_since=bi_state.get("started_at"),
            venue="shadow_running",
            note="夜间 Python 影子账本（2.0x 双向，允许做空）",
        ),
        _entry(
            id_="us-fip-vol15",
            name="方案 3：FIP / 连续波动缩放",
            market="us",
            idea_id="fq-us-long100-cont-vol15-v1",
            s1_label="13.4y +502.41% / SR 0.989 / DD -24.02%（优于实盘但逊于纯 LONG100 与 K=53）",
            s1_beats_live=True,
            s1_tier="partial",
            paper_ret=None,
            paper_eq=None,
            venue="s1_only",
            note="结论：无需叠加，已被无杠杆 60/40 (K=53) 严格支配",
        ),
        _entry(
            id_="us-qlib-base180",
            name="美股 Qlib 多因子 (base_180)",
            market="us",
            idea_id="qlib-us-base180-paper-vs-live-mom28-v1",
            s1_label="8.5y +8.05% / SR 0.145 / DD -51.59%（远弱于实盘 +84.47% / SR 0.668）",
            s1_beats_live=False,
            s1_tier="fail",
            paper_ret=qlib_t.get("return_pct") if qlib_t else None,
            paper_eq=qlib_t.get("equity") if qlib_t else None,
            paper_since=qlib_t.get("first_snapshot_at") if qlib_t else None,
            venue="ui_running" if (qlib_t and qlib_t.get("is_running")) else "ui_stopped",
            trader_name=US_QLIB_PAPER_NAME if qlib_t else None,
            note="保留模拟观察，S1 明显弱于实盘基线",
        ),
    ]

    if volscale_t:
        items.append(_entry(
            id_="us-volscale",
            name="美股 动量波动率缩放",
            market="us",
            idea_id=None,
            s1_label="实盘对照变体（见 fq_pairs 报告）",
            s1_beats_live=None,
            s1_tier="observing",
            paper_ret=volscale_t.get("return_pct"),
            paper_eq=volscale_t.get("equity"),
            paper_since=volscale_t.get("first_snapshot_at"),
            venue="ui_running" if volscale_t.get("is_running") else "ui_stopped",
            trader_name=US_VOLSCALE_PAPER_NAME,
            note="S2 模拟盘配对观察中",
        ))

    return {
        "generated_at": _utc_iso(),
        "live_baseline": {
            "us_name": US_LIVE_NAME,
            "us_equity": us_live.get("equity") if us_live else None,
            "us_return_pct": us_live.get("return_pct") if us_live else None,
            "us_is_running": us_live.get("is_running") if us_live else False,
            "us_cashflow_adjusted": us_live.get("cashflow_adjusted", False) if us_live else False,
            "us_flow_warnings": us_live.get("flow_warnings", []) if us_live else [],
            "us_rule": "mom_ls_invvol_v1 (50/50, ±20% stops, drawdown_scale=true)",
            "crypto_name": CRYPTO_LIVE_NAME,
            "crypto_equity": (traders.get(CRYPTO_LIVE_NAME) or {}).get("equity"),
            "crypto_return_pct": (traders.get(CRYPTO_LIVE_NAME) or {}).get("return_pct"),
            "crypto_cashflow_adjusted": (traders.get(CRYPTO_LIVE_NAME) or {}).get("cashflow_adjusted", False),
            "crypto_flow_warnings": (traders.get(CRYPTO_LIVE_NAME) or {}).get("flow_warnings", []),
        },
        "s1_beats_live_count": sum(1 for x in items if x["s1_beats_live"] is True),
        "s2_beats_live_count": sum(1 for x in items if x["s2_beats_live"] is True),
        "items": items,
    }


def run(
    cross_dir: Path,
    *,
    write: bool = False,
    fetch: bool = False,
    range_str: str = "2y",
    db_path: Path | None = None,
    promotion_dir: Path | None = None,
    ledger_path: Path | None = None,
) -> dict[str, Any]:
    fetch_status: dict[str, str] = {}
    if fetch:
        fetch_status = refresh_bars(cross_dir, range_str=range_str)
    closes, opens, cal = load_aligned_closes_and_opens(cross_dir)
    res_lc = compute_tsmom_lc_weights(closes)
    res_bi = compute_tsmom_bi_weights(closes)
    payload_lc = build_targets_payload(res_lc, mode="long_cash")
    payload_bi = build_targets_payload(res_bi, mode="bi")
    out: dict[str, Any] = {
        "targets": payload_lc,
        "targets_bi": payload_bi,
        "fetch_status": fetch_status,
    }
    if write:
        lc_path = cross_dir / TARGETS_LC_FILENAME
        bi_path = cross_dir / TARGETS_BI_FILENAME
        _atomic_write_json(lc_path, payload_lc)
        _atomic_write_json(bi_path, payload_bi)
        out["targets_path"] = str(lc_path)
        out["targets_bi_path"] = str(bi_path)

        eff_db = db_path if db_path is not None else Path(os.environ.get("QORA_DB") or os.environ.get("NOFX_DB") or str(DEFAULT_DB))
        eff_prom = promotion_dir if promotion_dir is not None else Path(os.environ.get("PROMOTION_DIR") or str(DEFAULT_PROMOTION_DIR))
        eff_ledger = ledger_path if ledger_path is not None else DEFAULT_LEDGER_PATH

        if res_lc["status"] == "ok":
            st_lc = _step_shadow_ledger(
                cross_dir, closes, opens, res_lc,
                mode="long_cash", state_filename=LEDGER_STATE_LC, hist_filename=LEDGER_HIST_LC,
                strategy_id="cross-asset-tsmom-lc-vol15-paper",
            )
            st_bi = _step_shadow_ledger(
                cross_dir, closes, opens, res_bi,
                mode="bi", state_filename=LEDGER_STATE_BI, hist_filename=LEDGER_HIST_BI,
                strategy_id="cross-asset-tsmom-bi-vol15-paper",
            )
            traders = _read_db_trader_snapshots(eff_db)
            long100_ret = (traders.get(US_LONG100_PAPER_NAME) or {}).get("return_pct")
            b_lc = _step_blend_tracker(
                cross_dir, state_filename=BLEND_STATE_LC, hist_filename=BLEND_HIST_LC,
                strategy_id="blend-60-40-long100-tsmom-lc-paper", as_of=str(res_lc["as_of"]),
                long100_ret=long100_ret, tsmom_state=st_lc,
            )
            b_bi = _step_blend_tracker(
                cross_dir, state_filename=BLEND_STATE_BI, hist_filename=BLEND_HIST_BI,
                strategy_id="blend-60-40-long100-tsmom-bi-paper", as_of=str(res_bi["as_of"]),
                long100_ret=long100_ret, tsmom_state=st_bi,
            )
            st_dbmf = _step_dbmf_bh_shadow(cross_dir, cal, str(res_lc["as_of"]))
            b_602020 = (
                _step_blend_3leg_tracker(
                    cross_dir, as_of=str(res_lc["as_of"]),
                    long100_ret=long100_ret, tsmom_state=st_lc, dbmf_state=st_dbmf,
                )
                if st_dbmf is not None
                else None
            )
            out["paper_state"] = {
                "started_at": st_lc["started_at"],
                "last_marked_as_of": st_lc["last_marked_as_of"],
                "equity": st_lc["equity"],
                "cash": st_lc["cash"],
                "max_drawdown": st_lc["max_drawdown"],
                "rebalance_count": st_lc["rebalance_count"],
                "pending_signal_as_of": st_lc["pending_signal_as_of"],
            }
            out["paper_state_bi"] = {
                "equity": st_bi["equity"],
                "rebalance_count": st_bi["rebalance_count"],
                "pending_signal_as_of": st_bi["pending_signal_as_of"],
            }
            out["blend_states"] = {"lc_60_40": b_lc, "bi_60_40": b_bi}
            if st_dbmf is not None and b_602020 is not None:
                out["paper_state_dbmf"] = {"equity": st_dbmf["equity"], "entered": st_dbmf["entered"]}
                out["blend_states"]["blend_60_20_20"] = b_602020

            if eff_prom.parent.exists() or eff_prom.exists():
                beats = build_beats_live_status(
                    db_path=eff_db,
                    cross_dir=cross_dir,
                    ledger_path=eff_ledger,
                    lc_state=st_lc,
                    bi_state=st_bi,
                    blend_lc_state=b_lc,
                    blend_bi_state=b_bi,
                    blend_602020_state=b_602020,
                )
                beats_path = eff_prom / BEATS_LIVE_FILENAME
                _atomic_write_json(beats_path, beats)
                out["beats_live_path"] = str(beats_path)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Cross-asset TSMOM targets, shadow ledgers & beats-live status")
    ap.add_argument("--dir", type=Path, default=DEFAULT_CROSS_DIR)
    ap.add_argument("--fetch", action="store_true", help="Refresh Yahoo daily bars before computing")
    ap.add_argument("--range", dest="range_str", default="2y")
    ap.add_argument("--write", action="store_true", help="Write targets, step shadow ledgers, and emit beats_live_status.json")
    ap.add_argument("--db", type=Path, default=None)
    ap.add_argument("--promotion-dir", type=Path, default=None)
    args = ap.parse_args(argv)
    out = run(
        args.dir,
        write=bool(args.write),
        fetch=bool(args.fetch),
        range_str=args.range_str,
        db_path=args.db,
        promotion_dir=args.promotion_dir,
    )
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
