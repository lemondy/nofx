"""Tests for scripts.promotion.cashflow (synthetic SQLite DBs only)."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.promotion import cashflow

UTC = timezone.utc
T0 = datetime(2026, 12, 20, 0, 0, tzinfo=UTC)

SCHEMA = """
CREATE TABLE exchanges (
    id TEXT PRIMARY KEY,
    exchange_type TEXT NOT NULL
);
CREATE TABLE traders (
    id TEXT PRIMARY KEY,
    exchange_id TEXT NOT NULL
);
CREATE TABLE trader_equity_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trader_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    total_equity REAL NOT NULL,
    balance REAL NOT NULL,
    unrealized_pnl REAL NOT NULL DEFAULT 0
);
CREATE TABLE account_income (
    exchange_id TEXT NOT NULL,
    income_type TEXT NOT NULL,
    amount REAL NOT NULL,
    asset TEXT DEFAULT 'USDT',
    tran_id TEXT DEFAULT '',
    time_ms INTEGER NOT NULL
);
CREATE TABLE trader_positions (
    trader_id TEXT NOT NULL,
    exit_time INTEGER,
    realized_pnl REAL DEFAULT 0,
    fee REAL DEFAULT 0
);
"""


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S+00:00")


class CashflowTests(unittest.TestCase):
    def _make_db(self, tmpdir: str, exchange_type: str = "binance") -> Path:
        path = Path(tmpdir) / "test.db"
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript(SCHEMA)
            conn.execute("INSERT INTO exchanges VALUES ('ex1', ?)", (exchange_type,))
            conn.execute("INSERT INTO traders VALUES ('t1', 'ex1')")
            conn.commit()
        return path

    def test_recorded_and_inferred_deposits_removed_from_twr(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            db = self._make_db(d, "binance")
            with closing(sqlite3.connect(db)) as conn:
                snaps = [
                    (T0, 500.0, 500.0, 0.0),
                    (T0 + timedelta(days=1), 505.0, 500.0, 5.0),        # +1%
                    (T0 + timedelta(days=2), 705.0, 700.0, 5.0),        # +200 recorded transfer
                    (T0 + timedelta(days=3), 712.05, 700.0, 12.05),     # +1% on ~705
                    (T0 + timedelta(days=4), 1137.05, 1125.0, 12.05),   # +425 UNSYNCED jump
                    (T0 + timedelta(days=5), 1148.42, 1125.0, 23.42),   # +1% on ~1137.05
                ]
                for dt, eq, bal, upnl in snaps:
                    conn.execute(
                        "INSERT INTO trader_equity_snapshots (trader_id, timestamp, total_equity, balance, unrealized_pnl)"
                        " VALUES ('t1', ?, ?, ?, ?)",
                        (_ts(dt), eq, bal, upnl),
                    )
                conn.execute(
                    "INSERT INTO account_income (exchange_id, income_type, amount, time_ms) VALUES ('ex1', 'TRANSFER', 200.0, ?)",
                    (int((T0 + timedelta(days=2) - timedelta(minutes=2)).timestamp() * 1000),),
                )
                conn.commit()
                twr, info = cashflow.flow_adjusted_window_return(conn, "t1")
                self.assertEqual(len(info["recorded_transfers"]), 1)
                self.assertEqual(len(info["inferred_transfers"]), 1)
                self.assertAlmostEqual(info["inferred_transfers"][0]["amount"], 425.0, places=4)
                self.assertTrue(any("未同步" in w for w in info["warnings"]))
                # Pure market return: 1.01 * 1.01 * 1.01 - 1 = 0.030301
                self.assertAlmostEqual(twr, 0.030301, places=3)

    def test_realized_pnl_and_unrealized_move_not_misclassified(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            db = self._make_db(d, "binance")
            with closing(sqlite3.connect(db)) as conn:
                snaps = [
                    (T0, 500.0, 500.0, 0.0),
                    (T0 + timedelta(hours=1), 600.0, 500.0, 100.0),  # pure unrealized gain
                    (T0 + timedelta(hours=2), 600.0, 600.0, 0.0),    # close profit (dBal=+100, dEq=0)
                    (T0 + timedelta(hours=3), 700.0, 700.0, 0.0),    # close profit matching trader_positions
                ]
                for dt, eq, bal, upnl in snaps:
                    conn.execute(
                        "INSERT INTO trader_equity_snapshots (trader_id, timestamp, total_equity, balance, unrealized_pnl)"
                        " VALUES ('t1', ?, ?, ?, ?)",
                        (_ts(dt), eq, bal, upnl),
                    )
                conn.execute(
                    "INSERT INTO trader_positions (trader_id, exit_time, realized_pnl, fee) VALUES ('t1', ?, 100.5, 0.5)",
                    (int((T0 + timedelta(hours=2, minutes=30)).timestamp() * 1000),),
                )
                conn.commit()
                twr, info = cashflow.flow_adjusted_window_return(conn, "t1")
                self.assertEqual(info["inferred_transfers"], [])
                self.assertAlmostEqual(twr, 0.40, places=6)

    def test_paper_account_skips_flow_adjustment(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            db = self._make_db(d, "paper")
            with closing(sqlite3.connect(db)) as conn:
                conn.execute(
                    "INSERT INTO trader_equity_snapshots (trader_id, timestamp, total_equity, balance, unrealized_pnl)"
                    " VALUES ('t1', ?, 500.0, 500.0, 0.0), ('t1', ?, 700.0, 700.0, 0.0)",
                    (_ts(T0), _ts(T0 + timedelta(days=1))),
                )
                conn.commit()
                twr, info = cashflow.flow_adjusted_window_return(conn, "t1")
                self.assertFalse(info["is_live"])
                self.assertAlmostEqual(twr, 0.40, places=6)

    def test_flow_adjusted_returns_and_drawdown(self) -> None:
        flows = [{"timestamp": _ts(T0 + timedelta(hours=12)), "amount": 200.0}]
        baseline = (T0, 500.0)
        points = [
            (T0 + timedelta(days=1), 710.0),  # (710-200)/500 - 1 = +2%
            (T0 + timedelta(days=2), 674.5),  # 674.5/710 - 1 = -5%
        ]
        rets = cashflow.flow_adjusted_returns(baseline, points, flows)
        self.assertAlmostEqual(rets[0], 0.02, places=6)
        self.assertAlmostEqual(rets[1], -0.05, places=6)
        self.assertAlmostEqual(cashflow.flow_adjusted_cum_return(rets), 1.02 * 0.95 - 1.0, places=6)
        self.assertAlmostEqual(cashflow.flow_adjusted_max_drawdown(rets), 0.05, places=6)


if __name__ == "__main__":
    unittest.main()
