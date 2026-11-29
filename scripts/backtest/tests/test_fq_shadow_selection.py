import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest

from scripts.backtest.fq_shadow_selection import select_long_seats


class LongShadowSelectionTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "daily").mkdir()
        self.date = dt.date(2026, 9, 1)
        self.target = dict(status="ok", market="crypto", run_id="run1", as_of=str(self.date),
                           horizon=3, weights={"A": .12, "B": .10, "C": .08, "X": -.3},
                           pct={"A": 1, "B": .95, "C": .9, "D": .8, "E": .7, "F": .6, "X": .2},
                           excluded={})
        fast = dict(A=1, B=2, C=3, D=1, E=3, F=2, X=-1)
        self.live = dict(run_id="run1", as_of=str(self.date), market="crypto",
                         horizons={"1": {"scores": {s: {"z": v} for s, v in fast.items()}}})
        self.write_live()
        for name in self.target["pct"]:
            rows = []
            for i in range(100):
                day = self.date + dt.timedelta(days=i - 98)
                price = 100.0 + i % 4
                rows.append([str(day), price, price, price, price, 100, price])
            (self.root / "daily" / f"{name}.json").write_text(json.dumps(rows))

    def write_live(self):
        (self.root / "live_scores.json").write_text(json.dumps(self.live))

    def select(self):
        return select_long_seats(self.root, self.target, tilt=False)

    def test_strict_confirmation_and_single_use(self):
        seats = self.select()
        self.assertEqual([(s["original"], s["alternate"], s["replace"]) for s in seats],
                         [("A", "D", False), ("B", "E", True), ("C", "F", False)])
        self.assertEqual(seats[1]["weight"], .10)
        self.assertEqual((seats[1]["original_h1"], seats[1]["alternate_h1"]), (2, 3))

    def test_matching_publication_required(self):
        for field in ("run_id", "as_of"):
            with self.subTest(field=field):
                target = dict(self.target, **{field: "different"})
                with self.assertRaises(ValueError):
                    select_long_seats(self.root, target, tilt=False)

    def test_records_inputs_for_the_observed_run(self):
        self.live["horizons"]["1"].update(factor_ids=["f"], factor_directions={"f": -1})
        self.live["horizons"]["3"] = {"factor_ids": ["f"]}
        self.live["factors"] = {"f": {"horizon": 1, "direction": -1,
                                      "by_horizon": {"3": {"horizon": 3, "direction": 1}}}}
        self.write_live()
        funding = self.root / "alt_daily" / "funding"
        funding.mkdir(parents=True)
        future = str(self.date + dt.timedelta(days=1))
        (funding / "B.json").write_text(json.dumps([[str(self.date), .0002], [future, .5]]))
        evidence = {}
        self.assertEqual(self.select(), select_long_seats(self.root, self.target, tilt=False, evidence=evidence))
        self.assertEqual(evidence["h1_scores"]["B"], 2)
        self.assertEqual(set(evidence["vol30"]), set(self.target["pct"]))
        self.assertEqual(evidence["effective_weights"], self.target["weights"])
        self.assertEqual(evidence["regime"], "disabled")
        self.assertEqual(evidence["factors"]["1"]["directions"], {"f": -1})
        self.assertEqual(evidence["factors"]["3"]["directions"], {"f": 1})
        self.assertEqual(evidence["funding"]["covered"], 1)
        self.assertEqual(evidence["funding"]["symbols"]["B"]["value"], .0002)
        self.target["pct"]["B"] = 0
        self.assertEqual(evidence["h3_pct"]["B"], .95)
        self.assertEqual(evidence["target"]["pct"]["B"], .95)
        json.dumps(evidence, allow_nan=False)

    def test_unverified_factor_lineage_and_missing_funding_are_explicit(self):
        evidence = {}
        select_long_seats(self.root, self.target, tilt=False, evidence=evidence)
        self.assertEqual(evidence["factors"]["1"]["status"], "unknown")
        self.assertEqual(evidence["funding"]["status"], "unknown")

    def test_missing_incumbent_score_and_unmatched_seat(self):
        for sym in ["B", "E", "F"]:
            del self.live["horizons"]["1"]["scores"][sym]
        self.write_live()
        seats = self.select()
        self.assertEqual([s["alternate"] for s in seats], ["D", None, None])
        self.assertEqual([s["replace"] for s in seats], [False, False, False])
        self.assertEqual(seats[1]["reason"], "missing_h1")
        self.assertEqual(seats[2]["reason"], "no_alternate")

    def test_future_bars_cannot_fill_missing_volatility(self):
        path = self.root / "daily" / "A.json"
        rows = json.loads(path.read_text())
        rows.pop(-2)
        path.write_text(json.dumps(rows))
        seat = self.select()[0]
        self.assertEqual(seat["reason"], "missing_volatility")
        self.assertIsNone(seat["alternate"])

    def test_bear_regime_matches_after_expanding_short_names(self):
        symbols = [f"S{i:02}" for i in range(45)]
        self.target["pct"] = {s: (i + 1) / 45 for i, s in enumerate(symbols)}
        self.target["weights"] = {s: .05 for s in symbols[-9:]}
        self.target["weights"].update({s: -.05 for s in symbols[:9]})
        self.live["horizons"]["1"]["scores"] = {s: {"z": -i} for i, s in enumerate(symbols)}
        self.write_live()
        for i, s in enumerate(symbols + ["BTCUSDT"]):
            drift = -.25 if s == "BTCUSDT" else i * .01
            rows = []
            for j in range(101):
                price = 100 + j * drift + j % 4
                day = self.date + dt.timedelta(days=j - 99)
                rows.append([str(day), price, price, price, price, 100, price])
            (self.root / "daily" / f"{s}.json").write_text(json.dumps(rows))
        observed = select_long_seats(self.root, self.target)
        self.assertEqual([s["original"] for s in observed], ["S37", "S36", "S35"])
        self.assertTrue(all(s["replace"] for s in observed))
        self.assertEqual(len({s["alternate"] for s in observed}), 3)
        self.assertEqual([s["original"] for s in self.select()], ["S38", "S37", "S36"])

