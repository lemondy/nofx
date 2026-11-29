import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from scripts.backtest.fq_shadow_account import read_account


NOW = 1795963800  # 2026-11-29 UTC
FQ = {"market": "crypto", "allow_live": True, "leverage": 3, "min_order_usdt": 3}


class ShadowAccountTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test ?#.db"
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE traders(id, user_id, name, strategy_id, exchange_id, is_running);
            CREATE TABLE strategies(id, config);
            CREATE TABLE exchanges(id, user_id, exchange_type, enabled, testnet);
            CREATE TABLE factor_quant_state(trader_id, last_as_of, halt_kind, peak_equity,
                                            day_start_equity, day_start_date);
            CREATE TABLE trader_equity_snapshots(id INTEGER PRIMARY KEY, trader_id, timestamp,
                                                total_equity, margin_used_pct);
            CREATE TABLE trader_fills(trader_id, exchange_id, created_at, is_maker,
                                      commission_asset, commission, quote_quantity);
            INSERT INTO traders VALUES ('live','owner','因子量化-加密（实盘）','s','e',1);
            INSERT INTO strategies VALUES ('s','{}');
            INSERT INTO exchanges VALUES ('e','owner','binance',1,0);
            INSERT INTO factor_quant_state VALUES ('live','2026-11-26','',520,465,'2026-11-29');
        """)
        self.db.execute("INSERT INTO trader_equity_snapshots VALUES (1,'live',datetime(?,'unixepoch'),460,25)", (NOW-300,))
        self.set_config(**FQ)

    def set_config(self, **config):
        doc = {"strategy_type": "factor_quant", "factor_quant_config": config}
        self.db.execute("UPDATE strategies SET config=?", (json.dumps(doc),))

    def read(self):
        return read_account(self.path, "live", NOW)

    def test_scales_budget_and_estimates_free_notional_separately(self):
        account = self.read()
        self.assertEqual(account["capital_fraction"], 0.7)
        self.assertEqual(account["available_notional"], 1035)
        self.assertEqual(account["available_source"], "equity_margin_snapshot_estimate")
        self.assertEqual(account["leverage"], 3)
        self.assertEqual(account["equity"], 460)
        self.assertEqual(account["min_order"], 6)
        self.assertTrue(account["tilt"])
        self.assertEqual(account["last_as_of"], "2026-11-26")
        self.assertEqual(account["observed_at"], NOW-300)
        self.assertEqual(account["taker_fee_rate"], 0.0005)
        self.assertEqual(account["fee_source"], "default_5bps")
        self.set_config(**FQ, capital_fraction=0.5, drawdown_scale=False, regime_tilt=False)
        self.assertEqual(self.read()["capital_fraction"], 0.5)
        self.assertFalse(self.read()["tilt"])
        self.db.execute("UPDATE trader_equity_snapshots SET margin_used_pct=NULL")
        self.assertIsNone(self.read()["available_notional"])

    def test_refuses_wrong_account_venue_halt_and_stale_equity(self):
        with self.assertRaises(ValueError):
            read_account(self.path, "unknown", NOW)
        for table, column, value in (
                ("exchanges", "testnet", 1), ("traders", "is_running", 0),
                ("exchanges", "exchange_type", "paper"),
                ("factor_quant_state", "halt_kind", "drawdown"),
                ("factor_quant_state", "day_start_equity", 510),
                ("trader_equity_snapshots", "timestamp", "2000-01-01"),
                ("trader_equity_snapshots", "timestamp", "2100-01-01")):
            with self.subTest(field=column, value=value):
                prior = self.db.execute(f"SELECT {column} FROM {table}").fetchone()[0]
                update = f"UPDATE {table} SET {column}=?"
                self.db.execute(update, (value,))
                with self.assertRaises(ValueError):
                    self.read()
                self.db.execute(update, (prior,))
        self.set_config(market="us", allow_live=True)
        with self.assertRaises(ValueError):
            self.read()
        self.set_config(market="crypto", allow_live=False)
        with self.assertRaises(ValueError):
            self.read()

    def test_taker_fee_uses_only_own_eligible_recent_fills_weighted_by_notional(self):
        for trader, venue, age, maker, asset, commission, quote in [
            ("live","e",86400,0,"USDT",0.10,100),
            ("live","e",2,0,"USDT",0.10,300),
            ("live","e",31*86400,0,"USDT",40,100),
            ("live","e",-600,0,"USDT",40,100),
            ("live","e",10,1,"USDT",40,100),
            ("live","e",10,0,"BNB",40,100),
            ("other","e",10,0,"USDT",40,100),
            ("live","other",10,0,"USDT",40,100),
            ("live","e",10,0,"USDT",40,0),
        ]:
            self.db.execute("INSERT INTO trader_fills VALUES (?,?,?,?,?,?,?)",
                            (trader, venue, (NOW-age)*1000, maker, asset, commission, quote))
        self.assertAlmostEqual(self.read()["taker_fee_rate"], 0.2/400)
        self.assertEqual(self.read()["fee_source"], "trader_usdt_taker_fills_30d")

    def test_live_risk_constraints_and_omitted_defaults_match_go_config(self):
        for change in ({"long_stop_pct": 0}, {"long_stop_pct": 1},
                       {"short_stop_pct": 0}, {"short_stop_pct": 0.51},
                       {"max_drawdown_pct": 0}, {"daily_loss_pct": 0},
                       {"drawdown_warn_pct": 0.26}, {"drawdown_warn_pct": -0.1},
                       {"leverage": 6}, {"leverage": 1.5}, {"capital_fraction": 1.01}):
            with self.subTest(change=change):
                self.set_config(**(FQ | change))
                with self.assertRaises(ValueError):
                    self.read()
        self.set_config(**(FQ | dict(long_stop_pct=None, short_stop_pct=None,
                                     max_drawdown_pct=None, daily_loss_pct=None,
                                     drawdown_warn_pct=0, min_order_usdt=None)))
        self.assertEqual(self.read()["min_order"], 10.0)
