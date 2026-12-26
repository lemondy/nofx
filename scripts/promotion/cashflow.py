"""Read-only external cashflow detection and time-weighted return (TWR) helpers.

Protects live-vs-paper reports (fq_us_s2_report.py and beats_live_status.json)
from misreading deposits/withdrawals as trading profit/loss:

1. Recorded TRANSFER rows in ``account_income`` (for non-paper exchanges).
2. Un-synced wallet balance step jumps in ``trader_equity_snapshots`` where:
   - consecutive snapshots show |Δbalance| >= max($20, 5% * |prev_balance|)
   - unrealized PnL does NOT explain the jump: |Δequity - Δbalance| <= 0.25 * |Δbalance|
   - no recorded TRANSFER already covers the same time window & amount
   - closed-position realized PnL (minus fee) in (t0, t1] does NOT explain Δbalance
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
import sqlite3
from typing import Any

UTC = timezone.utc

MIN_JUMP_USD = 20.0
MIN_JUMP_RATIO = 0.05
RESIDUAL_EQUITY_TOL = 0.25
RECORDED_MATCH_WINDOW_SEC = 7200.0
RECORDED_MATCH_REL_TOL = 0.20
RECORDED_MATCH_ABS_TOL = 2.0


def _parse_ts(value: Any) -> datetime:
    if isinstance(value, datetime):
        moment = value
    else:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    try:
        return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")}
    except sqlite3.Error:
        return set()


def _trader_exchange_info(conn: sqlite3.Connection, trader_id: str) -> tuple[str | None, str | None]:
    trader_cols = _table_columns(conn, "traders")
    ex_cols = _table_columns(conn, "exchanges")
    if "exchange_id" not in trader_cols or "id" not in trader_cols:
        return None, None
    try:
        row = conn.execute(
            "SELECT exchange_id FROM traders WHERE id = ?",
            (trader_id,),
        ).fetchone()
    except sqlite3.Error:
        return None, None
    if not row or not row[0]:
        return None, None
    exchange_id = str(row[0])
    ex_type = None
    if "exchange_type" in ex_cols and "id" in ex_cols:
        try:
            er = conn.execute(
                "SELECT exchange_type FROM exchanges WHERE id = ?",
                (exchange_id,),
            ).fetchone()
            if er and er[0] is not None:
                ex_type = str(er[0]).lower()
        except sqlite3.Error:
            ex_type = None
    return exchange_id, ex_type


def _is_already_recorded(
    moment: datetime,
    amount: float,
    recorded: list[dict[str, Any]],
) -> bool:
    for item in recorded:
        rec_ts = item["_dt"]
        if abs((moment - rec_ts).total_seconds()) > RECORDED_MATCH_WINDOW_SEC:
            continue
        tol = max(RECORDED_MATCH_ABS_TOL, RECORDED_MATCH_REL_TOL * max(abs(amount), abs(item["amount"])))
        if abs(amount - item["amount"]) <= tol:
            return True
    return False


def _closed_pnl_between(
    conn: sqlite3.Connection,
    trader_id: str,
    t0: datetime,
    t1: datetime,
    pos_cols: set[str],
) -> float | None:
    if not {"trader_id", "exit_time", "realized_pnl"}.issubset(pos_cols):
        return None
    has_fee = "fee" in pos_cols
    start_ms = int(t0.timestamp() * 1000)
    end_ms = int(t1.timestamp() * 1000)
    # exit_time in production SQLite is stored as Unix ms integer (or ISO text in rare tests).
    expr = "COALESCE(realized_pnl, 0) - COALESCE(fee, 0)" if has_fee else "COALESCE(realized_pnl, 0)"
    try:
        rows = conn.execute(
            f"SELECT exit_time, {expr} FROM trader_positions "
            "WHERE trader_id = ? AND exit_time IS NOT NULL",
            (trader_id,),
        ).fetchall()
    except sqlite3.Error:
        return None
    total = 0.0
    for ex_t, net in rows:
        if ex_t is None:
            continue
        if isinstance(ex_t, (int, float)):
            ex_ms = int(ex_t)
        else:
            try:
                ex_ms = int(_parse_ts(ex_t).timestamp() * 1000)
            except ValueError:
                continue
        if start_ms < ex_ms <= end_ms:
            total += float(net or 0.0)
    return total


def detect_external_flows(
    conn: sqlite3.Connection,
    trader_id: str,
    start: datetime | None = None,
    end: datetime | None = None,
) -> dict[str, Any]:
    """Return recorded and inferred external cashflows for a live trader.

    Paper accounts return empty flows immediately. Missing optional tables in
    minimal synthetic test DBs degrade cleanly to empty lists.
    """
    empty: dict[str, Any] = {
        "exchange_id": None,
        "exchange_type": None,
        "is_live": False,
        "recorded_transfers": [],
        "inferred_transfers": [],
        "all_flows": [],
        "warnings": [],
    }
    exchange_id, ex_type = _trader_exchange_info(conn, trader_id)
    if exchange_id is None:
        return empty
    empty["exchange_id"] = exchange_id
    empty["exchange_type"] = ex_type
    if ex_type == "paper":
        return empty
    empty["is_live"] = True

    start_utc = _parse_ts(start) if start is not None else None
    end_utc = _parse_ts(end) if end is not None else None

    recorded: list[dict[str, Any]] = []
    income_cols = _table_columns(conn, "account_income")
    if {"exchange_id", "income_type", "amount", "time_ms"}.issubset(income_cols):
        sql = (
            "SELECT time_ms, amount, asset, tran_id FROM account_income "
            "WHERE exchange_id = ? AND UPPER(income_type) = 'TRANSFER'"
        )
        params: list[Any] = [exchange_id]
        if start_utc is not None:
            sql += " AND time_ms >= ?"
            params.append(int((start_utc - timedelta(seconds=RECORDED_MATCH_WINDOW_SEC)).timestamp() * 1000))
        if end_utc is not None:
            sql += " AND time_ms <= ?"
            params.append(int((end_utc + timedelta(seconds=RECORDED_MATCH_WINDOW_SEC)).timestamp() * 1000))
        sql += " ORDER BY time_ms ASC"
        try:
            for time_ms, amount, asset, tran_id in conn.execute(sql, params):
                amt = float(amount or 0.0)
                if not math.isfinite(amt) or amt == 0.0:
                    continue
                dt = datetime.fromtimestamp(float(time_ms) / 1000.0, tz=UTC)
                recorded.append({
                    "_dt": dt,
                    "timestamp": _iso(dt),
                    "amount": amt,
                    "asset": str(asset or ""),
                    "tran_id": str(tran_id or ""),
                    "source": "account_income",
                })
        except sqlite3.Error:
            pass

    inferred: list[dict[str, Any]] = []
    warnings: list[str] = []
    snap_cols = _table_columns(conn, "trader_equity_snapshots")
    pos_cols = _table_columns(conn, "trader_positions")
    if {"trader_id", "timestamp", "total_equity", "balance"}.issubset(snap_cols):
        sql = (
            "SELECT timestamp, total_equity, balance FROM trader_equity_snapshots "
            "WHERE trader_id = ? AND total_equity IS NOT NULL AND balance IS NOT NULL"
        )
        params = [trader_id]
        if start_utc is not None:
            sql += " AND substr(timestamp, 1, 10) >= ?"
            params.append((start_utc - timedelta(days=1)).strftime("%Y-%m-%d"))
        if end_utc is not None:
            sql += " AND substr(timestamp, 1, 10) <= ?"
            params.append((end_utc + timedelta(days=1)).strftime("%Y-%m-%d"))
        sql += " ORDER BY timestamp ASC"
        prev: tuple[datetime, float, float] | None = None
        try:
            for ts_raw, eq_raw, bal_raw in conn.execute(sql, params):
                dt = _parse_ts(ts_raw)
                eq = float(eq_raw)
                bal = float(bal_raw)
                if not (math.isfinite(eq) and math.isfinite(bal)):
                    continue
                if prev is not None:
                    prev_dt, prev_eq, prev_bal = prev
                    dbal = bal - prev_bal
                    deq = eq - prev_eq
                    threshold = max(MIN_JUMP_USD, MIN_JUMP_RATIO * max(abs(prev_bal), 1.0))
                    if (
                        abs(dbal) >= threshold
                        and abs(deq - dbal) <= RESIDUAL_EQUITY_TOL * abs(dbal)
                        and (start_utc is None or dt > start_utc)
                        and (end_utc is None or dt <= end_utc)
                        and not _is_already_recorded(dt, dbal, recorded)
                    ):
                        realized = _closed_pnl_between(conn, trader_id, prev_dt, dt, pos_cols)
                        if realized is not None and abs(dbal - realized) <= max(2.0, 0.30 * abs(dbal)):
                            prev = (dt, eq, bal)
                            continue
                        # Double-check realized wasn't just absent; keep exact wallet step rounded to 2dp only in text.
                        inferred.append({
                            "_dt": dt,
                            "timestamp": _iso(dt),
                            "prev_timestamp": _iso(prev_dt),
                            "amount": dbal,
                            "prev_balance": prev_bal,
                            "balance": bal,
                            "delta_equity": deq,
                            "source": "inferred_balance_jump",
                        })
                        warnings.append(
                            f"检测到未同步至 account_income 的余额跳变：{dt.strftime('%Y-%m-%d %H:%M UTC')} "
                            f"{dbal:+.2f}（{prev_bal:.2f} -> {bal:.2f}），TWR 已自动剔除该疑似出入金"
                        )
                prev = (dt, eq, bal)
        except sqlite3.Error:
            pass

    # Filter recorded flows to (start, end] for return math while retaining full list for matching.
    rec_in_window = [
        f for f in recorded
        if (start_utc is None or f["_dt"] > start_utc) and (end_utc is None or f["_dt"] <= end_utc)
    ]
    all_flows = sorted(rec_in_window + inferred, key=lambda x: x["_dt"])

    def _strip(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{k: v for k, v in item.items() if k != "_dt"} for item in items]

    return {
        "exchange_id": exchange_id,
        "exchange_type": ex_type,
        "is_live": True,
        "recorded_transfers": _strip(rec_in_window),
        "inferred_transfers": _strip(inferred),
        "all_flows": _strip(all_flows),
        "warnings": warnings,
    }


def _flow_sum_between(flows: list[dict[str, Any]], t0: datetime, t1: datetime) -> float:
    total = 0.0
    for f in flows:
        ft = _parse_ts(f["timestamp"])
        if t0 < ft <= t1:
            total += float(f["amount"])
    return total


def flow_adjusted_returns(
    baseline: tuple[datetime, float] | None,
    points: list[tuple[datetime, float]],
    flows: list[dict[str, Any]] | None = None,
) -> list[float]:
    """Period returns (E_t - F_t) / E_{t-1} - 1 removing external flows in (t-1, t]."""
    series = ([baseline] if baseline else []) + list(points)
    flow_list = flows or []
    out: list[float] = []
    for (t0, e0), (t1, e1) in zip(series, series[1:]):
        if not (math.isfinite(e0) and math.isfinite(e1) and e0 > 0):
            continue
        f_amt = _flow_sum_between(flow_list, t0, t1) if flow_list else 0.0
        # When a flow occurs inside (t0, t1], subtract it from ending equity so
        # deposits/withdrawals do not distort the period return.
        r = (e1 - f_amt) / e0 - 1.0
        if math.isfinite(r):
            out.append(r)
    return out


def flow_adjusted_cum_return(returns: list[float]) -> float | None:
    if not returns:
        return None
    twr = 1.0
    for r in returns:
        if math.isfinite(r):
            twr *= 1.0 + r
    return twr - 1.0


def flow_adjusted_max_drawdown(returns: list[float]) -> float:
    twr = 1.0
    peak = 1.0
    mdd = 0.0
    for r in returns:
        if not math.isfinite(r):
            continue
        twr *= 1.0 + r
        if twr > peak:
            peak = twr
        if peak > 0:
            mdd = max(mdd, (peak - twr) / peak)
    return mdd


def flow_adjusted_window_return(
    conn: sqlite3.Connection,
    trader_id: str,
    start: datetime | None = None,
    end: datetime | None = None,
) -> tuple[float | None, dict[str, Any]]:
    """Compute flow-adjusted TWR across consecutive snapshots in [start, end].

    Uses snapshot-to-snapshot intervals so large mid-period deposits (e.g. +$425
    on a $707 account) only adjust the exact interval where they landed.
    """
    snap_cols = _table_columns(conn, "trader_equity_snapshots")
    if not {"trader_id", "timestamp", "total_equity"}.issubset(snap_cols):
        return None, {"recorded_transfers": [], "inferred_transfers": [], "warnings": []}

    sql = (
        "SELECT timestamp, total_equity FROM trader_equity_snapshots "
        "WHERE trader_id = ? AND total_equity IS NOT NULL AND total_equity > 0"
    )
    params: list[Any] = [trader_id]
    if start is not None:
        sql += " AND substr(timestamp, 1, 10) >= ?"
        params.append(_parse_ts(start).strftime("%Y-%m-%d"))
    if end is not None:
        sql += " AND substr(timestamp, 1, 10) <= ?"
        params.append(_parse_ts(end).strftime("%Y-%m-%d"))
    sql += " ORDER BY timestamp ASC"
    snaps = [(_parse_ts(ts), float(eq)) for ts, eq in conn.execute(sql, params)]
    if start is not None:
        s_dt = _parse_ts(start)
        snaps = [(t, e) for t, e in snaps if t >= s_dt]
    if end is not None:
        e_dt = _parse_ts(end)
        snaps = [(t, e) for t, e in snaps if t <= e_dt]
    if len(snaps) < 2:
        return None, {"recorded_transfers": [], "inferred_transfers": [], "warnings": []}

    flow_info = detect_external_flows(conn, trader_id, snaps[0][0], snaps[-1][0])
    # Compute step-by-step TWR across exact flow boundaries (using each snapshot boundary).
    # For efficiency, only split at snapshots bracketing a flow event; otherwise collapse runs.
    flows = flow_info["all_flows"]
    if not flows:
        return (snaps[-1][1] / snaps[0][1]) - 1.0, flow_info

    # Build sparse checkpoints: start, snapshots directly bracketing any flow, end.
    keep_idx = {0, len(snaps) - 1}
    for f in flows:
        ft = _parse_ts(f["timestamp"])
        # Find first snapshot index with snaps[i][0] >= ft
        for i in range(1, len(snaps)):
            if snaps[i][0] >= ft:
                keep_idx.add(i - 1)
                keep_idx.add(i)
                break
    checkpoints = [snaps[i] for i in sorted(keep_idx)]
    rets = flow_adjusted_returns(checkpoints[0], checkpoints[1:], flows)
    return flow_adjusted_cum_return(rets), flow_info
