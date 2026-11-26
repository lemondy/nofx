"""H3 contract tests: synthetic bars/trades only, no live DB or NAS access."""

from contextlib import closing, redirect_stderr, redirect_stdout
import datetime as dt
import hashlib
import io
import json
import math
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from scripts.backtest import crypto_llm_credibility_gate_study as study
from scripts.backtest import evolution_ledger as ledger
from scripts.backtest import incremental_filter as filters


START = dt.datetime(2026, 10, 1, tzinfo=dt.timezone.utc)
HOUR = 3_600_000
BASE_MS = int(START.timestamp() * 1000)
ENTRY_MS = BASE_MS + 195 * HOUR


def bars(spike=False):
    rows = [{"close_time": BASE_MS + i * HOUR, "close": 100.0,
             "volume": 100.0 if i % 40 != 5 else 500.0} for i in range(195)]
    if spike:
        rows[-1].update(close=200.0, volume=100_000.0)
    return rows


def scalar_reference(closes, volumes):
    """Independent scalar Eq.2/5/6/7/12–16 reference, including diagnostics."""
    rets = [math.log(b / a) for a, b in zip(closes, closes[1:])]
    dv = [(b - a) / (a + 1e-8) for a, b in zip(volumes, volumes[1:])]
    trajectory, details, smoothed = [], [], None
    for t in range(24, len(rets)):
        segment = rets[t - 24:t + 1]
        mu = math.fsum(segment) / 25
        sd = math.sqrt(math.fsum((r - mu) ** 2 for r in segment) / 25)
        z = (rets[t] - mu) / (sd + 1e-8)
        anomaly = abs(z) + abs(dv[t])
        suspicion = 1 / (1 + math.exp(-min(anomaly, 50)))
        smoothed = suspicion if smoothed is None else (suspicion + smoothed) / 2
        trajectory.append(1 - smoothed)
        details.append(dict(return_now=rets[t], dv_now=dv[t], z_now=z,
                            a_now=anomaly, suspicion_now=suspicion,
                            s_hat_now=smoothed))
    return trajectory, details


def trades(n=120):
    return [{"trade_id": i + 1, "trader_id": f"dynamic-{i % 7}",
             "symbol": "BADUSDT" if i % 4 == 0 else "GOODUSDT",
             "side": "LONG" if i % 2 else "SHORT",
             "entry_time": (START + dt.timedelta(days=9, hours=i)).isoformat(),
             "exit_time": (START + dt.timedelta(days=9, hours=i + 1)).isoformat(),
             "r": -1.0 if i % 4 == 0 else 1.0,
             "net_pnl_usdt": -10.0 if i % 4 == 0 else 10.0}
            for i in range(n)]


def synthetic_db(path):
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE traders (id TEXT, name TEXT);
            CREATE TABLE trader_positions (
                id INTEGER PRIMARY KEY, trader_id TEXT, symbol TEXT, side TEXT,
                status TEXT, entry_time INTEGER, exit_time INTEGER,
                realized_pnl REAL, fee REAL, initial_stop_loss REAL,
                entry_price REAL, quantity REAL);
        """)
        conn.executemany("INSERT INTO traders VALUES (?, ?)",
                         [(f"dynamic-{i}", name) for i, name in enumerate(study.TRADER_NAMES)])
        for row in trades():
            entered = int(dt.datetime.fromisoformat(row["entry_time"]).timestamp() * 1000)
            conn.execute("INSERT INTO trader_positions VALUES (?, ?, ?, ?, 'CLOSED', ?, ?, ?, 1, 90, 100, 1)",
                         (row["trade_id"], row["trader_id"], row["symbol"], row["side"],
                          entered, entered + HOUR, row["net_pnl_usdt"] + 1))
        # Entry cutoff is exclusive; unrecognized traders must never leak in.
        for trade_id, tid, entered in ((1001, "dynamic-0", int(study.UNTIL.timestamp() * 1000)),
                                       (1002, "outsider", ENTRY_MS)):
            conn.execute("INSERT INTO trader_positions VALUES (?, ?, 'BADUSDT', 'LONG', 'CLOSED', ?, ?, -9, 1, 90, 100, 1)",
                         (trade_id, tid, entered, entered + HOUR))


class FormulaTests(unittest.TestCase):
    def test_frozen_prereg_and_tamper_rejected(self):
        self.assertEqual(hashlib.sha256(study.verify_prereg()).hexdigest(), study.PREREG_SHA256)
        with tempfile.TemporaryDirectory() as tmp:
            tampered = Path(tmp) / "prereg.md"
            tampered.write_bytes(study.PREREG.read_bytes() + b"tampered")
            with patch.object(study, "PREREG", tampered):
                with self.assertRaisesRegex(ValueError, "SHA-256"):
                    study.verify_prereg()

    def test_constant_prices_and_volumes_analytic_tie(self):
        rows = [{"close_time": i, "close": 100.0, "volume": 0.0} for i in range(195)]
        series = study.compute_credibility_series([100.0] * 195, [0.0] * 195)
        np.testing.assert_array_equal(series, np.full(170, 0.5))
        ev = study.evaluate_credibility_gate(rows, 195)
        self.assertTrue(ev["covered"])
        self.assertTrue(ev["drop"])  # Eq.18 uses <=, including exact ties.
        for key in ("return_now", "dv_now", "z_now", "a_now"):
            self.assertEqual(ev[key], 0.0)
        for key in ("r_now", "threshold", "suspicion_now", "s_hat_now"):
            self.assertEqual(ev[key], 0.5)
        self.assertEqual(ev["history_n"], 168)
        self.assertEqual(ev["series_n"], 170)

    def test_step_sequence_matches_independent_scalar_formulas(self):
        rows = bars(spike=True)
        # Earliest return generates a distinct R_0, exposing off-by-one slicing.
        rows[25]["close"] = 105.0
        closes, volumes = [r["close"] for r in rows], [r["volume"] for r in rows]
        expected, details = scalar_reference(closes, volumes)
        actual = study.compute_credibility_series(closes, volumes)
        self.assertEqual(len(actual), 170)
        np.testing.assert_allclose(actual, expected, rtol=0, atol=2e-15)
        ev = study.evaluate_credibility_gate(rows, ENTRY_MS)
        for key, value in details[-1].items():
            self.assertAlmostEqual(ev[key], value, places=13)
        self.assertAlmostEqual(ev["r_now"], expected[169], places=14)
        self.assertEqual(ev["threshold"], float(np.quantile(actual[1:169], 0.20)))
        self.assertTrue(ev["drop"])

    def test_single_final_jump_has_analytic_z_and_one_ewma_update(self):
        rows = [{"close_time": i, "close": 100.0, "volume": 100.0} for i in range(195)]
        rows[-1].update(close=200.0, volume=1000.0)
        jump = math.log(2)
        mean = jump / 25
        sd = jump * math.sqrt(24) / 25
        z = (jump - mean) / (sd + 1e-8)
        dv = 900 / (100 + 1e-8)
        suspicion = 1 / (1 + math.exp(-(z + dv)))
        ev = study.evaluate_credibility_gate(rows, 195)
        self.assertAlmostEqual(ev["return_now"], jump, places=14)
        self.assertAlmostEqual(ev["dv_now"], dv, places=14)
        self.assertAlmostEqual(ev["z_now"], z, places=14)
        self.assertAlmostEqual(ev["a_now"], z + dv, places=14)
        self.assertAlmostEqual(ev["suspicion_now"], suspicion, places=14)
        self.assertAlmostEqual(ev["s_hat_now"], 0.5 * suspicion + 0.25, places=14)
        self.assertAlmostEqual(ev["r_now"], 0.75 - 0.5 * suspicion, places=14)
        self.assertEqual(ev["threshold"], 0.5)
        self.assertTrue(ev["drop"])

    def test_threshold_excludes_current_and_first_trajectory_value(self):
        fake = np.arange(170, dtype=float)[::-1]
        fake[0], fake[-1] = 1e6, -1e6
        with patch.object(study, "compute_credibility_series", return_value=fake):
            ev = study.evaluate_credibility_gate(bars(), ENTRY_MS)
        self.assertEqual(ev["threshold"], float(np.quantile(fake[1:169], 0.20)))
        self.assertEqual(ev["r_now"], -1e6)

    def test_strict_close_boundary_and_future_mutations_are_bit_identical(self):
        original = bars()
        boundary = {"close_time": ENTRY_MS, "close": 1e250, "volume": 1e250}
        future = {"close_time": ENTRY_MS + HOUR, "close": 1e-250, "volume": 0.0}
        expected = study.evaluate_credibility_gate(original, ENTRY_MS)
        rows = original + [boundary, future]
        self.assertEqual(study.evaluate_credibility_gate(rows, ENTRY_MS), expected)
        rows[-2].update(close=1e-250, volume=0.0)
        rows[-1].update(close=1e250, volume=1e250)
        self.assertEqual(study.evaluate_credibility_gate(rows, ENTRY_MS), expected)
        self.assertEqual(json.dumps(study.evaluate_credibility_gate(rows, ENTRY_MS), sort_keys=True),
                         json.dumps(expected, sort_keys=True))
        # At exact boundary the 195th bar is excluded, so only 194 are covered.
        ev = study.evaluate_credibility_gate(original, original[-1]["close_time"])
        self.assertFalse(ev["covered"])
        self.assertEqual(ev["reason"], "insufficient_bars")
        self.assertTrue(study.evaluate_credibility_gate(original, original[-1]["close_time"] + 1)["covered"])

    def test_only_last_195_closed_bars_are_used(self):
        rows = [{"close_time": BASE_MS - HOUR, "close": 0, "volume": float("nan")}] + bars()
        self.assertEqual(study.evaluate_credibility_gate(rows, ENTRY_MS),
                         study.evaluate_credibility_gate(bars(), ENTRY_MS))

    def test_missing_and_invalid_bar_values_are_uncovered(self):
        self.assertFalse(study.evaluate_credibility_gate(bars()[:194], ENTRY_MS)["covered"])
        for key, values in (("close", [0.0, -1, float("nan"), float("inf"), None]),
                            ("volume", [-1, float("nan"), float("inf"), None])):
            for value in values:
                with self.subTest(key=key, value=value):
                    rows = bars()
                    rows[100][key] = value
                    ev = study.evaluate_credibility_gate(rows, ENTRY_MS)
                    self.assertFalse(ev["covered"])
                    self.assertIsNone(ev["drop"])
        self.assertFalse(study.evaluate_credibility_gate(bars(), ENTRY_MS, hist_window=169)["covered"])

    def test_invalid_arrays_raise_clear_errors(self):
        for closes, volumes in (([100], [1, 2]), ([0] * 195, [1] * 195),
                                ([100] * 195, [-1] * 195)):
            with self.subTest(closes=closes[:2], volumes=volumes[:2]):
                with self.assertRaises(ValueError):
                    study.compute_credibility_series(closes, volumes)
        self.assertEqual(len(study.compute_credibility_series([100] * 25, [1] * 25)), 0)


class StudyTests(unittest.TestCase):
    def test_mask_missing_and_full_statistics_use_shared_framework(self):
        rows = trades()
        rows[-1]["symbol"] = "MISSINGUSDT"
        mask, diagnostics = study.build_gate_mask(rows, {"BADUSDT": bars(True), "GOODUSDT": bars()})
        self.assertNotIn("120", mask)
        self.assertTrue(mask["1"])
        self.assertFalse(mask["2"])
        self.assertEqual(diagnostics["120"]["reason"], "insufficient_bars")
        stats = filters.filter_statistics(rows, mask, seed=study.SEED, placebo_n=100)
        self.assertEqual(stats["mask_missing"], 1)
        self.assertEqual(stats["dropped_n"], 30)
        self.assertGreater(stats["delta"], 0)
        self.assertEqual(filters.decide_verdict(stats, k=12), "strong")
        self.assertTrue({"delta", "se", "z", "placebo_pct", "dev_delta", "holdout_delta",
                         "dropped_avg_r_ci95", "dropped_n_weeks", "total_r_change"} <= stats.keys())

    def test_run_study_uses_readonly_dynamic_cohort_cutoff_and_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic.db"
            synthetic_db(path)
            before = path.read_bytes()
            with patch.object(study, "load_bars", return_value={"BADUSDT": bars(True), "GOODUSDT": bars()}) as loader:
                result = study.run_study(db_path=path, placebo_n=20)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(result["n"], 120)
            self.assertEqual(set(loader.call_args.args[0]), {"BADUSDT", "GOODUSDT"})
            self.assertEqual(result["preregistered_K"], 12)
            self.assertEqual(result["verdict"], "strong")
            self.assertEqual(result["mask_coverage_error"], 0)
            for key in ("trades_sha256", "mask_sha256", "prereg_sha256"):
                self.assertEqual(len(result[key]), 64)
            self.assertEqual(set(result["diagnostics"]["cohorts"]), {"mac-nofx", "pooled_6_paper"})
            self.assertEqual(set(result["diagnostics"]["directions"]), {"long", "short"})
            self.assertEqual(set(result["diagnostics"]["quantiles"]), {"P15", "P25"})
            self.assertEqual(result["diagnostics"]["overlap"]["gate_shadow_blocks"]["status"], "missing_table")
            with closing(study.open_readonly(path)) as conn:
                with self.assertRaises(sqlite3.OperationalError):
                    conn.execute("DELETE FROM traders")
                exported, _ = filters.read_closed_trades(conn, traders=[f"dynamic-{i}" for i in range(7)], until=study.UNTIL)
            payload = json.dumps(sorted(exported, key=lambda r: (r["entry_time"], str(r["trade_id"]))),
                                 ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
            self.assertEqual(result["trades_sha256"], hashlib.sha256(payload).hexdigest())

    def test_prereg_verified_before_any_external_access(self):
        with patch.object(study, "verify_prereg", side_effect=ValueError("SHA-256 mismatch")), \
             patch.object(study, "open_readonly", side_effect=AssertionError("DB forbidden")), \
             patch.object(study, "load_bars", side_effect=AssertionError("NAS forbidden")):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                study.run_study()

    def test_missing_or_ambiguous_cohort_never_falls_back_to_all_trades(self):
        for duplicate in (False, True):
            with self.subTest(duplicate=duplicate), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "synthetic.db"
                synthetic_db(path)
                with sqlite3.connect(path) as conn:
                    if duplicate:
                        conn.execute("INSERT INTO traders VALUES ('duplicate', ?)", (study.TRADER_NAMES[0],))
                    else:
                        conn.execute("DELETE FROM traders WHERE name = ?", (study.TRADER_NAMES[0],))
                with patch.object(study, "load_bars", side_effect=AssertionError("NAS forbidden")):
                    with self.assertRaisesRegex(ValueError, "exactly one"):
                        study.run_study(db_path=path, placebo_n=2)

    def test_nas_loader_uses_frozen_dates_sorts_and_never_fetches_when_empty(self):
        with patch.object(study.nas_klines, "load_config", return_value="fake"), \
             patch.object(study.nas_klines, "ReadOnlyMysqlClient") as client_type, \
             patch.object(study.nas_klines, "fetch_crypto_bars", return_value=list(reversed(bars()))) as fetch:
            loaded = study.load_bars(["BTCUSDT", "BTCUSDT"])
            self.assertEqual(loaded, {"BTCUSDT": bars()})
            fetch.assert_called_once_with("BTCUSDT", interval="1h", start="2026-08-15",
                                          end="2026-11-19", fmt="dict", client=client_type.return_value.__enter__.return_value)
        with patch.object(study.nas_klines, "load_config", side_effect=AssertionError("no connection")):
            self.assertEqual(study.load_bars([]), {})

    def test_optional_overlap_is_causal_descriptive_and_handles_missing_columns(self):
        rows = trades(2)
        entered = dt.datetime.fromisoformat(rows[0]["entry_time"])
        iso = lambda hours: (entered + dt.timedelta(hours=hours)).isoformat()
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.row_factory = sqlite3.Row
            conn.executescript("""
                CREATE TABLE gate_shadow_blocks
                    (trader_id TEXT, symbol TEXT, direction TEXT, created_at TEXT, blocked_codes TEXT);
                CREATE TABLE entry_assessments
                    (trader_id TEXT, symbol TEXT, direction TEXT, ts TEXT, entry_quality INTEGER);
            """)
            common = (rows[0]["trader_id"], rows[0]["symbol"], "short")
            conn.executemany("INSERT INTO gate_shadow_blocks VALUES (?, ?, ?, ?, ?)",
                             [(*common, iso(-0.5), "SHORT_VOLATILE"),
                              (*common, iso(0.1), "LONG_VOLATILE"),  # Future event excluded.
                              (*common, iso(-2), "LONG_VOLATILE"),  # Beyond lookback.
                              (*common, "invalid-time", "LONG_VOLATILE")])
            conn.executemany("INSERT INTO entry_assessments VALUES (?, ?, ?, ?, ?)",
                             [(*common, iso(-0.8), 1), (*common, iso(-0.1), 2),
                              (*common, iso(0.1), 3)])
            mask = {"1": True, "2": False}
            result = study.overlap_diagnostics(conn, rows, mask)
            shadow = result["gate_shadow_blocks"]
            self.assertEqual(shadow["matched_h3_dropped_n"], 1)
            self.assertEqual(shadow["high_volatility"]["h3_dropped"], 1)
            self.assertEqual(shadow["long_volatile"].get("h3_dropped", 0), 0)
            self.assertEqual(shadow["invalid_timestamp_n"], 1)
            self.assertEqual(result["entry_assessments"]["entry_quality_counts"], {"2": {"h3_dropped": 1}})
            self.assertTrue(result["descriptive_only"])
            conn.execute("DROP TABLE entry_assessments")
            conn.execute("CREATE TABLE entry_assessments (trader_id TEXT)")
            self.assertEqual(study.overlap_diagnostics(conn, rows, mask)["entry_assessments"]["status"], "missing_columns")

    def test_cli_serializes_report_and_keeps_primary_p20_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, out = Path(tmp) / "synthetic.db", Path(tmp) / "report.json"
            synthetic_db(path)
            with patch.object(study, "load_bars", return_value={"BADUSDT": bars(True), "GOODUSDT": bars()}), \
                 redirect_stdout(io.StringIO()) as stdout:
                code = study.main(["--db", str(path), "--placebo-n", "2", "--out", str(out)])
            self.assertEqual(code, 0)
            actual = json.loads(out.read_text())
            self.assertEqual(actual, json.loads(stdout.getvalue()))
            self.assertFalse(actual["ledger_written"])
            self.assertEqual(actual["rule"]["quantile"], 0.20)
            self.assertEqual(actual["verdict"], filters.decide_verdict(actual, k=12))
            self.assertTrue(actual["diagnostics"]["descriptive_only"])
            self.assertEqual(actual["diagnostics"]["quantiles"]["P15"]["quantile"], 0.15)
            self.assertEqual(actual["diagnostics"]["quantiles"]["P25"]["quantile"], 0.25)

    def test_cli_coverage_errors_exit_two_without_fake_mask_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic.db"
            synthetic_db(path)
            with patch.object(study, "load_bars", return_value={}), redirect_stdout(io.StringIO()) as stdout:
                code = study.main(["--db", str(path), "--placebo-n", "2"])
            result = json.loads(stdout.getvalue())
            self.assertEqual(code, 2)
            self.assertEqual(result["mask_missing"], 120)
            self.assertEqual(result["mask_coverage_error"], 1)
            self.assertEqual(result["verdict"], "invalid")
            self.assertIsNone(result["delta"])
            self.assertIsNone(result["K"])

    def test_cli_missing_db_is_not_created_and_reports_readonly_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "missing.db"
            with redirect_stderr(io.StringIO()) as stderr, \
                 patch.object(study, "load_bars", side_effect=AssertionError("no NAS")):
                code = study.main(["--db", str(path), "--placebo-n", "2"])
            self.assertEqual(code, 2)
            self.assertFalse(path.exists())
            self.assertIn("错误", stderr.getvalue())


class LedgerTests(unittest.TestCase):
    def result(self):
        rows = trades()
        mask, _ = study.build_gate_mask(rows, {"BADUSDT": bars(True), "GOODUSDT": bars()})
        stats = filters.filter_statistics(rows, mask, seed=study.SEED, placebo_n=2000)
        return {**stats, "track": "crypto_llm", "stage": "S1", "change_type": "B",
                "idea_id": study.IDEA_ID, "baseline_version": study.BASELINE_VERSION,
                "verdict": filters.decide_verdict(stats, k=12), "preregistered_K": 12,
                "placebo_n": 2000, "trades_sha256": study._sha256(rows),
                "mask_sha256": study._sha256(mask), "prereg_sha256": study.PREREG_SHA256}

    def seed_ledger(self, path, n=11):
        lines = [{"track": "crypto_llm", "stage": "S1", "verdict": "fail", "K": i}
                 for i in range(1, n + 1)]
        path.write_text("".join(json.dumps(row) + "\n" for row in lines))

    def test_real_temporary_ledger_append_is_k12_and_preserves_prior_bytes(self):
        result = self.result()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            self.seed_ledger(path)
            before = path.read_bytes()
            with patch.object(study, "LEDGER", path):
                appended = study.write_study_ledger(result)
            self.assertTrue(path.read_bytes().startswith(before))
            self.assertEqual(len(ledger.read_rows(path)), 12)
            self.assertEqual(appended["K"], 12)
            self.assertEqual(appended["actual_ledger_K"], 12)
            self.assertEqual(appended["preregistered_K"], 12)
            self.assertEqual(appended["idea_id"], "crypto-llm-yaml-credibility-gate-v1")
            self.assertTrue(appended["counts_toward_k"])
            self.assertEqual(appended["verdict"], filters.decide_verdict(appended, k=12))

    def test_full_study_appends_one_primary_arm_with_complete_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path, ledger_path = Path(tmp) / "synthetic.db", Path(tmp) / "ledger.jsonl"
            synthetic_db(db_path)
            self.seed_ledger(ledger_path)
            with patch.object(study, "LEDGER", ledger_path), \
                 patch.object(study, "load_bars", return_value={"BADUSDT": bars(True), "GOODUSDT": bars()}):
                result = study.run_study(db_path=db_path, write_ledger=True)
            self.assertTrue(result["ledger_written"])
            self.assertEqual(result["K"], 12)
            self.assertEqual(len(ledger.read_rows(ledger_path)), 12)
            stored = ledger.read_rows(ledger_path)[-1]
            for key in ("trades_sha256", "mask_sha256", "prereg_sha256", "seed", "placebo_n",
                        "n", "delta", "z", "placebo_pct", "preregistered_K", "verdict", "diagnostics"):
                self.assertEqual(stored[key], result[key])

    def test_k_mismatch_rejects_append_inside_lock_and_preserves_file(self):
        result = self.result()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            self.seed_ledger(path, n=10)
            before = path.read_bytes()
            with patch.object(study, "LEDGER", path):
                with self.assertRaisesRegex(ValueError, "Frozen K mismatch"):
                    study.write_study_ledger(result)
            self.assertEqual(path.read_bytes(), before)

    def test_ledger_minimum_placebo_sample_and_coverage_guards(self):
        result = self.result()
        for overrides in ({"placebo_n": 1999}, {"n": 99}, {"mask_coverage_error": 0.051}):
            with self.subTest(overrides=overrides), \
                 patch.object(study.evolution_ledger, "append_event", side_effect=AssertionError("no append")):
                with self.assertRaises(ValueError):
                    study.write_study_ledger({**result, **overrides})
        with patch.object(study, "open_readonly", side_effect=AssertionError("no DB")):
            with self.assertRaisesRegex(ValueError, "2000"):
                study.run_study(placebo_n=1999, write_ledger=True)

    def test_invalid_zero_drop_verdict_honestly_does_not_consume_k(self):
        rows = trades()
        stats = filters.filter_statistics(rows, {str(r["trade_id"]): False for r in rows}, placebo_n=2000)
        result = {**self.result(), **stats}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            self.seed_ledger(path)
            with patch.object(study, "LEDGER", path):
                appended = study.write_study_ledger(result)
            self.assertEqual(appended["verdict"], "invalid")
            self.assertIsNone(appended["K"])
            self.assertFalse(appended["counts_toward_k"])
            self.assertEqual(ledger.next_k(ledger.read_rows(path), "crypto_llm"), 12)


if __name__ == "__main__":
    unittest.main()
