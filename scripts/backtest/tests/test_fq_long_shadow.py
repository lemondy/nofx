import sqlite3
import unittest
from datetime import datetime, timezone

from scripts.backtest import fq_long_shadow as shadow


class Market:
    def __init__(self):
        self.now = 1000
        self.entries = []
        self.exits = []
        self.fail_funding = True

    def entry(self, symbol, budget, minimum):
        self.entries.append((symbol, budget))
        if budget < minimum:
            return dict(status="blocked", reason="min", observed_at=self.now)
        return dict(status="filled", qty=1, notional=10, price=10, observed_at=self.now)

    def exit(self, symbol, qty):
        self.exits.append(symbol)
        value = 12 if symbol == "ALT" else 11
        return dict(status="filled", qty=qty, notional=value, price=value, observed_at=self.now)

    def funding(self, symbol, start, end, qty):
        if self.fail_funding:
            raise ValueError("missing funding")
        return .1


class ShadowTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        shadow.initialize(self.db)
        self.market = Market()
        self.target = dict(run_id="run", generated_at=datetime.fromtimestamp(1000, timezone.utc).isoformat(),
                           as_of="1970-01-01", horizon=3, market="crypto", status="ok")
        self.account = dict(equity=100, capital_fraction=1, available_notional=50,
                            min_order=6, last_as_of="", tilt=True, observed_at=995)
        self.seats = [dict(original="ORIG", alternate="ALT", replace=True, weight=.1)]
        self.clock = lambda: self.market.now

    def tick(self):
        shadow.tick(self.db, "trader", self.target, lambda: self.account,
                    lambda target, tilt, evidence: self.seats, self.market, self.clock)

    def test_restart_dedupe_and_funding_retry_without_repricing(self):
        self.tick()
        self.tick()
        self.assertEqual(len(self.market.entries), 2)
        self.market.now += 3*86400
        self.tick()
        self.market.fail_funding = False
        self.market.now += 300
        self.tick()
        self.assertEqual(len(self.market.exits), 2)
        row = shadow.report(self.db, "trader")["signals"][0]["seats"][0]
        self.assertAlmostEqual(row["policy_delta_usdt"], .9995)
        self.assertAlmostEqual(row["original_net_usdt"], .8895)

    def test_old_signal_never_backfilled(self):
        self.market.now += 3600
        self.tick()
        self.assertFalse(self.market.entries)
        self.assertEqual(shadow.report(self.db, "trader")["signals"][0]["status"], "missed_entry")

    def test_both_below_minimum_cash_and_no_exit(self):
        self.account["available_notional"] = 4
        self.tick()
        self.market.now += 3*86400
        self.tick()
        row = shadow.report(self.db, "trader")["signals"][0]["seats"][0]
        self.assertEqual(row["policy_delta_usdt"], 0)
        self.assertFalse(self.market.exits)

    def test_keep_uses_original_even_when_alternate_earns_more(self):
        self.seats[0]["replace"] = False
        self.tick()
        self.market.now += 3*86400
        self.market.fail_funding = False
        self.tick()
        stats = shadow.report(self.db, "trader")
        seat = stats["signals"][0]["seats"][0]
        self.assertGreater(seat["alternate_net_usdt"], seat["original_net_usdt"])
        self.assertEqual(stats["paired_increment_usdt"], 0)
        self.assertEqual(stats["complete_cohorts"], 1)

    def test_missed_exit_excluded_even_with_later_quotes(self):
        self.tick()
        self.market.now += 3*86400 + 121
        self.tick()
        stats = shadow.report(self.db, "trader")
        self.assertEqual(stats["complete_cohorts"], 0)
        self.assertEqual(stats["signals"][0]["status"], "incomplete")
        self.assertFalse(self.market.exits)

    def test_unrelated_trader_separate_report(self):
        self.tick()
        self.assertEqual(shadow.report(self.db, "other")["signals"], [])

    def test_missing_new_publication_does_not_block_existing_exits(self):
        self.tick()
        self.target = None
        self.market.now += 3*86400
        self.market.fail_funding = False
        self.tick()
        self.assertEqual(shadow.report(self.db, "trader")["complete_cohorts"], 1)

    def test_interim_signal_uses_one_third_even_when_full_seat_is_affordable(self):
        self.account["last_as_of"] = "1969-12-31"
        self.tick()
        signal = shadow.report(self.db, "trader")["signals"][0]
        self.assertEqual(signal["cycle"], "between_full_rebalances")
        self.assertAlmostEqual(signal["seats"][0]["budget_usdt"], 10/3)
        self.assertEqual(self.market.entries, [])

    def test_output_paths_cannot_overwrite_mining_inputs_or_account(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as folder:
            root = Path(folder) / "crypto"
            root.mkdir()
            live = Path(folder) / "data.db"
            live.touch()
            for state in (root / "quant_targets.sqlite", live):
                with self.assertRaises(ValueError):
                    shadow.validate_paths(state, live, root)
