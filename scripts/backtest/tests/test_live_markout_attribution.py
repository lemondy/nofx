"""Unit tests for live_markout_attribution (Markout, slippage, fee grading)."""
from __future__ import annotations

import datetime as dt
from pathlib import Path
import sqlite3
import tempfile
import unittest

from scripts.backtest import live_markout_attribution as lma


class TestLiveMarkoutAttribution(unittest.TestCase):
    def test_fee_grading_unknown_stays_none_on_live_exchange(self):
        self.assertEqual(lma.classify_fee_evidence(0.12, "binance"), (0.12, lma.FEE_EXCHANGE_REPORTED))
        self.assertEqual(lma.classify_fee_evidence(0.0, "binance"), (None, lma.FEE_MISSING))
        self.assertEqual(lma.classify_fee_evidence(None, "binance"), (None, lma.FEE_MISSING))
        self.assertEqual(lma.classify_fee_evidence(0.0, "paper"), (0.0, lma.FEE_EXPLICIT_ZERO))

    def test_signed_slippage_and_causal_markout(self):
        # BUY paid 100.5 vs ref 100.0 -> +50 bps adverse slippage
        self.assertAlmostEqual(lma.signed_slippage_bps("BUY", 100.0, 100.5), 50.0, places=4)
        # SELL received 99.5 vs ref 100.0 -> +50 bps adverse slippage
        self.assertAlmostEqual(lma.signed_slippage_bps("SELL", 100.0, 99.5), 50.0, places=4)

        t0 = 1_700_000_000_000
        ts = [t0 - 1000, t0 + 3_600_000, t0 + 4 * 3_600_000]
        px = [99.0, 102.0, 98.0]
        # BUY @ 100 -> +1h px=102 (+200 bps favorable), +4h px=98 (-200 bps adverse)
        self.assertAlmostEqual(
            lma.causal_markout_bps(side="BUY", fill_price=100.0, fill_ts_ms=t0, horizon_ms=3_600_000, series_ts_ms=ts, series_px=px),
            200.0, places=4,
        )
        self.assertAlmostEqual(
            lma.causal_markout_bps(side="SELL", fill_price=100.0, fill_ts_ms=t0, horizon_ms=4 * 3_600_000, series_ts_ms=ts, series_px=px),
            200.0, places=4,
        )
        # Horizon beyond available series -> None (never fabricated)
        self.assertIsNone(
            lma.causal_markout_bps(side="BUY", fill_price=100.0, fill_ts_ms=t0, horizon_ms=24 * 3_600_000, series_ts_ms=ts, series_px=px)
        )

    def test_end_to_end_readonly_sqlite_attribution(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "test.db"
            conn = sqlite3.connect(db)
            conn.execute("""
                CREATE TABLE trader_orders (
                    id INTEGER PRIMARY KEY, trader_id TEXT, exchange_type TEXT, symbol TEXT,
                    side TEXT, type TEXT, price REAL, avg_fill_price REAL, filled_quantity REAL,
                    commission REAL, commission_asset TEXT, order_action TEXT,
                    status TEXT, created_at INTEGER, updated_at INTEGER, filled_at INTEGER
                )
            """)
            now_ms = int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000) - 2 * lma.DAY_MS
            conn.execute(
                "INSERT INTO trader_orders VALUES (1,'t1','binance','BTCUSDT','BUY','MARKET',100.0,100.2,1.0,0.05,'USDT','open_long','FILLED',?,?,?)",
                (now_ms - 500, now_ms, now_ms),
            )
            conn.execute(
                "INSERT INTO trader_orders VALUES (2,'t1','binance','BTCUSDT','SELL','MARKET',105.0,104.9,1.0,0.0,'USDT','close_long','FILLED',?,?,?)",
                (now_ms + lma.DAY_MS - 200, now_ms + lma.DAY_MS, now_ms + lma.DAY_MS),
            )
            conn.commit()
            conn.close()

            def _bars(_sym: str):
                return [now_ms + lma.DAY_MS, now_ms + 2 * lma.DAY_MS], [105.0, 102.0]

            rep = lma.attribute_trader_orders(
                db, trader_prefix="t1", days=10, horizons_ms=(lma.DAY_MS,), bar_loader=_bars,
            )
            self.assertEqual(rep["total_fills"], 2)
            self.assertEqual(rep["fee_evidence"]["counts"][lma.FEE_EXCHANGE_REPORTED], 1)
            self.assertEqual(rep["fee_evidence"]["counts"][lma.FEE_MISSING], 1)
            # Effective fee bps must stay None when any live fee is missing
            self.assertIsNone(rep["fee_evidence"]["effective_fee_bps"])
            self.assertEqual(rep["markout_bps"]["+1d"]["n"], 2)
            self.assertGreater(rep["markout_bps"]["+1d"]["mean"], 0.0)


if __name__ == "__main__":
    unittest.main()
