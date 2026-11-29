import unittest

from scripts.backtest.fq_shadow_market import Market


NOW = 1700034000.0
BASE = (int(NOW) // 28800 - 1) * 28800


class FakeMarket(Market):
    def __init__(self):
        super().__init__(clock=lambda: NOW)
        self.filters = [
            {"filterType": "LOT_SIZE", "stepSize": "0.2", "minQty": "0.2", "maxQty": "100"},
            {"filterType": "MARKET_LOT_SIZE", "stepSize": "0.3", "minQty": "0.3", "maxQty": "9"},
            {"filterType": "MIN_NOTIONAL", "notional": "5"},
        ]
        self.book = {"E": int(NOW * 1000), "asks": [["10", "1"], ["12", "3"]],
                     "bids": [["4", "4"]]}
        self.rates = []

    def _get(self, endpoint, **params):
        if endpoint == "exchangeInfo":
            return {"symbols": [{"symbol": "ABCUSDT", "status": "TRADING", "quoteAsset": "USDT",
                                 "contractType": "PERPETUAL", "filters": self.filters}]}
        if endpoint == "depth":
            return self.book
        if endpoint == "premiumIndex":
            return {"symbol": "ABCUSDT", "markPrice": "10", "time": int(NOW * 1000)}
        if endpoint == "fundingRate":
            return [r for r in self.rates if params["startTime"] <= r["fundingTime"] <= params["endTime"]]
        raise AssertionError(endpoint)


class MarketTests(unittest.TestCase):
    def setUp(self):
        self.m = FakeMarket()

    def test_multilevel_vwap_and_intersection_of_steps(self):
        fill = self.m.entry("ABCUSDT", 23, 6)
        self.assertEqual(fill["status"], "filled")
        self.assertEqual(fill["qty"], 1.8)
        self.assertAlmostEqual(fill["notional"], 19.6)
        self.assertAlmostEqual(fill["price"], 19.6 / 1.8)
        self.assertEqual(fill["observed_at"], NOW)

    def test_short_depth_and_minimum_and_exact_exit(self):
        self.assertEqual(self.m.entry("ABCUSDT", 200, 6)["status"], "blocked")
        self.assertEqual(self.m.entry("ABCUSDT", 5.99, 6)["status"], "blocked")
        self.assertEqual(self.m.exit("ABCUSDT", .6)["notional"], 2.4)
        self.assertEqual(self.m.exit("ABCUSDT", .7)["status"], "blocked")

    def test_exchange_minimum_uses_mark(self):
        self.m.filters[-1]["notional"] = "18.5"
        self.assertEqual(self.m.entry("ABCUSDT", 23, 6)["status"], "blocked")

    def test_stale_quote_is_not_a_market_rejection(self):
        self.m.book["E"] -= 100000
        with self.assertRaises(RuntimeError):
            self.m.entry("ABCUSDT", 20, 6)

    def test_funding_uses_marks_and_excludes_start_instant(self):
        self.m.rates = [
            {"symbol": "ABCUSDT", "fundingTime": ts * 1000, "markPrice": mark, "fundingRate": rate}
            for ts, mark, rate in [(BASE, "10", ".001"), (BASE+14400, "20", "-.002"),
                                   (BASE+28800, "30", ".003")]]
        self.assertAlmostEqual(self.m.funding("ABCUSDT", BASE, BASE+28800, 2), .10)
        self.assertEqual(self.m.funding("ABCUSDT", BASE+60, BASE+3600, 2), 0)

    def test_missing_hourly_settlement_is_unresolved(self):
        # Historical returned events establish that the symbol is settling hourly.
        self.m.rates = [{"symbol": "ABCUSDT", "fundingTime": (BASE+t)*1000,
                         "markPrice": "12", "fundingRate": ".001"}
                        for t in (0, 3600, 7200)]
        with self.assertRaises(RuntimeError):
            self.m.funding("ABCUSDT", BASE+7201, BASE+11000, 1)

    def test_visible_depth_cannot_prove_next_marketable_lot(self):
        self.m.book["asks"] = [["10", "1.0"]]
        self.assertEqual(self.m.entry("ABCUSDT", 13, 1)["status"], "blocked")

    def test_unknown_funding_does_not_become_zero(self):
        with self.assertRaises(RuntimeError):
            self.m.funding("ABCUSDT", BASE, BASE+28800, 2)
