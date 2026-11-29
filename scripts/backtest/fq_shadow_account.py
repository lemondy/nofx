"""Read the live factor trader's sizing inputs for the offline shadow observer."""
from contextlib import closing
import datetime as dt
import json
import math
from pathlib import Path
import sqlite3


TRADER_NAME = "因子量化-加密（实盘）"
MAX_ACCOUNT_AGE = 15 * 60  # Three factorQuantTickInterval cycles.


def _number(value, label):
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError(f"Invalid account value: {label}")
    return value


def _switch(config, key):
    value = config.get(key)
    if value is None:
        return True
    if type(value) is not bool:
        raise ValueError(f"Invalid factor_quant setting: {key}")
    return value


def _setting(config, key, default):
    value = config.get(key)
    return default if value is None else _number(value, key)


def read_account(db_path: Path, trader_id: str, now: float) -> dict:
    """Return snapshot-based collateral capacity separately from seat sizing.

    The equity snapshot's balance column is wallet equity excluding unrealized
    PnL. Its margin_used_pct estimates position margin using configured leverage
    and does not include the exchange's reservations for resting orders.
    """
    _number(now, "now")
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        row = db.execute("""
            SELECT t.exchange_id, json_extract(s.config,'$.factor_quant_config') AS fq,
                   r.last_as_of, r.halt_kind, r.peak_equity, r.day_start_equity, r.day_start_date,
                   q.timestamp, q.total_equity, q.margin_used_pct
            FROM traders t JOIN strategies s ON s.id=t.strategy_id
            JOIN exchanges e ON e.id=t.exchange_id AND e.user_id=t.user_id
            JOIN factor_quant_state r ON r.trader_id=t.id
            JOIN trader_equity_snapshots q ON q.trader_id=t.id
            WHERE t.id=? AND t.name=? AND t.is_running=1
              AND e.exchange_type='binance' AND e.enabled=1 AND e.testnet=0
              AND json_extract(s.config,'$.strategy_type')='factor_quant'
            ORDER BY q.timestamp DESC, q.id DESC LIMIT 1
        """, (trader_id, TRADER_NAME)).fetchone()
        if row is None:
            raise ValueError("No running live Binance factor trader with matching risk state and equity")
        end_ms = int(now * 1000)
        fills = db.execute("""
            SELECT COUNT(*), SUM(commission), SUM(quote_quantity) FROM trader_fills
            WHERE trader_id=? AND exchange_id=? AND is_maker=0 AND commission_asset='USDT'
              AND quote_quantity>0 AND created_at BETWEEN ? AND ?
        """, (trader_id, row["exchange_id"], end_ms - 30 * 86400000, end_ms)).fetchone()

    cfg = json.loads(row["fq"] or "{}")
    if (not isinstance(cfg, dict) or cfg.get("market") != "crypto"
            or cfg.get("allow_live") is not True or _setting(cfg, "horizon", 0) not in (0, 3)):
        raise ValueError("The trader must use the live crypto H3 factor_quant strategy")
    if row["halt_kind"] != "":
        raise ValueError(f"Trader risk halt: {row['halt_kind']}")

    observed = dt.datetime.fromisoformat(row["timestamp"])
    if observed.tzinfo is None:  # Older equity snapshots also store UTC.
        observed = observed.replace(tzinfo=dt.timezone.utc)
    observed_at = observed.timestamp()
    if not 0 <= now - observed_at <= MAX_ACCOUNT_AGE:
        raise ValueError("Equity snapshot stale or future-dated")
    equity = _number(row["total_equity"], "equity")
    peak = _number(row["peak_equity"], "peak equity")
    if equity <= 0 or peak <= 0:
        raise ValueError("Risk baseline or current equity unavailable")
    dd = max(0.0, (peak - equity) / peak)
    max_dd = _setting(cfg, "max_drawdown_pct", 0.25)
    max_day_loss = _setting(cfg, "daily_loss_pct", 0.07)
    warn = _setting(cfg, "drawdown_warn_pct", 0.15)
    if not 0 <= warn < max_dd:
        raise ValueError("Invalid live account drawdown warning threshold")
    long_stop = _setting(cfg, "long_stop_pct", 0.2)
    short_stop = _setting(cfg, "short_stop_pct", 0.2)
    if not 0 < long_stop < 1 or not 0 < short_stop <= 0.5:
        raise ValueError("Invalid or disabled live factor_quant protective stops")
    if not 0 < max_dd < 1 or not 0 < max_day_loss < 1 or dd >= max_dd:
        raise ValueError("Invalid or exceeded live account drawdown limit")
    today = dt.datetime.fromtimestamp(now, dt.timezone.utc).date().isoformat()
    if row["day_start_date"] == today:
        day_start = _number(row["day_start_equity"], "day_start_equity")
        if day_start <= 0 or (day_start - equity) / day_start >= max_day_loss:
            raise ValueError("Invalid or exceeded live account daily loss limit")

    fraction = _setting(cfg, "capital_fraction", 0) or 1.0
    leverage = _setting(cfg, "leverage", 0) or 3
    minimum = _setting(cfg, "min_order_usdt", 0) or 10
    if not 0 < fraction <= 1 or leverage not in range(1, 6) or minimum < 0:
        raise ValueError("Invalid live factor_quant sizing")
    if _switch(cfg, "drawdown_scale"):  # Mirrors fqDrawdownScale.
        if dd >= 0.20:
            fraction *= 0.25
        elif dd >= 0.15:
            fraction *= 0.40
        elif dd >= 0.10:
            fraction *= 0.70

    margin_pct = row["margin_used_pct"]
    available = None
    if margin_pct is not None and _number(margin_pct, "margin_used_pct") >= 0:
        available = equity * max(0.0, 1 - margin_pct / 100) * leverage
    fee_rate = (_number(fills[1], "total commission") / _number(fills[2], "traded quote")
                if fills[0] else 0.0005)
    return dict(equity=equity, available_notional=available,
                available_source="equity_margin_snapshot_estimate" if available is not None else "unavailable",
                capital_fraction=fraction, min_order=max(6.0, minimum), observed_at=observed_at,
                tilt=_switch(cfg, "regime_tilt"), leverage=leverage, last_as_of=row["last_as_of"],
                taker_fee_rate=fee_rate, fee_sample_count=fills[0],
                fee_source="trader_usdt_taker_fills_30d" if fills[0] else "default_5bps")
