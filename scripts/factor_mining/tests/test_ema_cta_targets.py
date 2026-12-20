"""Tests for causal H2 EMA6/EMA60 Vol20 CTA target generator."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from scripts.backtest import crypto_ema6_60_cta_s1_study as s1
from scripts.factor_mining import ema_cta_targets as mod
from scripts.factor_mining import panel


def _make_panels(dates: pd.DatetimeIndex, prices_by_sym: dict[str, np.ndarray]) -> panel.Panels:
    cols = list(prices_by_sym.keys())
    close_df = pd.DataFrame(prices_by_sym, index=dates, columns=cols, dtype=float)
    vol_df = pd.DataFrame(1_000_000.0, index=dates, columns=cols, dtype=float)
    mask_df = pd.DataFrame(True, index=dates, columns=cols, dtype=bool)
    return panel.Panels(
        fields={
            "open": close_df.copy(),
            "high": close_df * 1.01,
            "low": close_df * 0.99,
            "close": close_df,
            "volume": vol_df,
            "vwap": close_df.copy(),
        },
        mask=mask_df,
    )


class EmaCtaTargetsTests(unittest.TestCase):
    def test_insufficient_history_returns_empty_weights(self) -> None:
        dates = pd.date_range("2026-01-01", periods=45, freq="1D")
        prices = {sym: np.linspace(100.0, 120.0, len(dates)) for sym in mod.MAJORS}
        p = _make_panels(dates, prices)
        doc = mod.build_targets(panels_obj=p)
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["market"], "crypto")
        self.assertEqual(doc["horizon"], 1)
        self.assertEqual(doc["status"], "insufficient_history")
        self.assertEqual(doc["weights"], {})

    def test_zero_lookahead_and_schema_bounds(self) -> None:
        dates = pd.date_range("2025-01-01", periods=150, freq="1D")
        rng = np.random.default_rng(123)
        prices = {}
        for idx, sym in enumerate(mod.MAJORS):
            drift = 0.003 if idx < 5 else -0.003
            prices[sym] = 100.0 * np.exp(np.cumsum(rng.normal(drift, 0.025, len(dates))))

        p_full = _make_panels(dates, prices)
        p_trunc = _make_panels(dates[:110], {s: arr[:110] for s, arr in prices.items()})

        doc_cutoff = mod.build_targets(
            panels_obj=p_full,
            as_of_date=dates[109].strftime("%Y-%m-%d"),
            now=dt.datetime(2026, 12, 12, tzinfo=dt.timezone.utc),
        )
        doc_trunc = mod.build_targets(
            panels_obj=p_trunc,
            now=dt.datetime(2026, 12, 12, tzinfo=dt.timezone.utc),
        )
        self.assertEqual(doc_cutoff["status"], "ok")
        self.assertEqual(doc_cutoff["as_of"], doc_trunc["as_of"])
        self.assertEqual(doc_cutoff["weights"], doc_trunc["weights"])
        self.assertEqual(doc_cutoff["diagnostics"], doc_trunc["diagnostics"])

        gross = sum(abs(v) for v in doc_cutoff["weights"].values())
        self.assertLessEqual(gross, 1.0 + 1e-6)
        self.assertGreaterEqual(gross, 0.25 - 1e-6)
        for v in doc_cutoff["weights"].values():
            self.assertLessEqual(abs(v), 0.20 + 1e-6)

    def test_parity_with_s1_study_build_ema_cta_targets(self) -> None:
        dates = pd.date_range("2024-01-01", periods=180, freq="1D")
        rng = np.random.default_rng(777)
        prices = {
            sym: 100.0 * np.exp(np.cumsum(rng.normal(0.002 if i % 2 == 0 else -0.002, 0.03, len(dates))))
            for i, sym in enumerate(mod.MAJORS)
        }
        p = _make_panels(dates, prices)
        doc = mod.build_targets(panels_obj=p)
        last_reb = doc["diagnostics"]["last_rebalance_as_of"]

        close_df = p.fields["close"]
        # Anchor matching production compute_cta_vol20_state start
        valid_cnt = close_df.notna().cumsum()
        vol30 = close_df.pct_change(fill_method=None).rolling(30, min_periods=20).std(ddof=1)
        ready_dates = close_df.index[(valid_cnt >= 60).sum(axis=1).ge(6) & vol30.notna().sum(axis=1).ge(6)]
        s1_df = s1.build_ema_cta_targets(close_df, list(close_df.loc[ready_dates[0]:].index), vol_target_ann=0.20)
        s1_row = s1_df.loc[pd.Timestamp(last_reb, tz="UTC")]
        expected = {k: float(v) for k, v in s1_row.items() if float(v) != 0.0}
        self.assertEqual(doc["weights"], expected)

    def test_midweek_sign_flip_triggers_immediate_rebalance(self) -> None:
        dates = pd.date_range("2025-01-01", periods=100, freq="1D")
        # Smooth trends so day 98 aligns off-7d-cadence and flips sym0 cleanly on final day
        prices = {}
        for idx, sym in enumerate(mod.MAJORS):
            arr = np.linspace(100.0, 140.0 if idx < 5 else 70.0, len(dates))
            if idx == 0:
                arr = np.linspace(100.0, 130.0, len(dates))
                arr[-1] = 40.0  # Sharp crash forces EMA6 < EMA60 flip on day 99
            prices[sym] = arr
        p = _make_panels(dates, prices)
        doc_prev = mod.build_targets(panels_obj=p, as_of_date=dates[-2].strftime("%Y-%m-%d"))
        doc_flip = mod.build_targets(panels_obj=p, as_of_date=dates[-1].strftime("%Y-%m-%d"))
        self.assertGreater(doc_prev["weights"][mod.MAJORS[0]], 0.0)
        self.assertLess(doc_flip["weights"][mod.MAJORS[0]], 0.0)
        self.assertEqual(doc_flip["diagnostics"]["last_rebalance_as_of"], dates[-1].strftime("%Y-%m-%d"))
        self.assertEqual(doc_flip["diagnostics"]["rebalance_reason"], "signal_flip")

    def test_write_targets_atomic_no_temp_leftovers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dates = pd.date_range("2025-01-01", periods=90, freq="1D")
            cdir = root / "crypto" / "daily"
            cdir.mkdir(parents=True)
            for idx, sym in enumerate(mod.MAJORS):
                drift = 1.003 if idx < 5 else 0.997
                rows = [
                    [
                        d.strftime("%Y-%m-%d"),
                        round(100.0 * (drift ** i), 4),
                        round(101.0 * (drift ** i), 4),
                        round(99.0 * (drift ** i), 4),
                        round(100.0 * (drift ** i), 4),
                        1000.0,
                        round(100.0 * (drift ** i), 4),
                    ]
                    for i, d in enumerate(dates)
                ]
                (cdir / f"{sym}.json").write_text(json.dumps(rows), encoding="utf-8")

            path, doc = mod.write_targets(root)
            self.assertTrue(path.exists())
            self.assertEqual(path.name, mod.OUTPUT_FILENAME)
            self.assertEqual(doc["status"], "ok")
            self.assertEqual(list(path.parent.glob(".*tmp*")), [])

    def test_nightly_invokes_ema_cta_targets_without_aborting(self) -> None:
        import os
        import subprocess

        with tempfile.TemporaryDirectory() as root:
            fake = Path(root) / "python"
            calls = Path(root) / "calls.log"
            fake.write_text(
                "#!/bin/sh\n"
                "echo \"$*\" >> \"$CALLS_LOG\"\n"
                "case \"$*\" in\n"
                "  *ema_cta_targets*) exit 9 ;;\n"
                "esac\n",
                encoding="utf-8",
            )
            fake.chmod(0o755)
            env = dict(
                os.environ,
                AR_PYTHON=str(fake),
                FACTOR_MINING_DIR=str(Path(root) / "fm"),
                CALLS_LOG=str(calls),
                FM_FETCH_RETRIES="0",
            )
            nightly = Path(mod.__file__).with_name("run_nightly.sh")
            run = subprocess.run(["sh", str(nightly)], env=env, text=True, capture_output=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
            cmds = calls.read_text(encoding="utf-8").splitlines()
            expected_cmd = f"-m scripts.factor_mining.ema_cta_targets --root {root}/fm --write"
            self.assertIn(expected_cmd, cmds)
            log_txt = (Path(root) / "fm/nightly.log").read_text(encoding="utf-8")
            self.assertIn("crypto ema6_60 vol20 targets exited non-zero", log_txt)

    def test_create_ema_cta_paper_isolated_db_and_idempotent(self) -> None:
        import sqlite3
        from scripts.factor_mining import create_ema_cta_paper as reg

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "test.db"
            fm_root = root / "fm"
            prom_dir = root / "prom"
            (fm_root / "crypto").mkdir(parents=True)
            targets_path = fm_root / "crypto" / "quant_targets_ema_cta.json"
            targets_path.write_text(json.dumps({"as_of": "2026-12-10", "run_id": "ema6-60-vol20-2026-12-10"}), encoding="utf-8")

            conn = sqlite3.connect(str(db_path))
            conn.executescript(
                """
                CREATE TABLE exchanges (
                  id TEXT PRIMARY KEY, exchange_type TEXT, account_name TEXT, user_id TEXT,
                  name TEXT, type TEXT, enabled INTEGER, api_key TEXT, secret_key TEXT,
                  passphrase TEXT, testnet INTEGER, hyperliquid_wallet_addr TEXT,
                  hyperliquid_unified_account INTEGER, aster_user TEXT, aster_signer TEXT,
                  aster_private_key TEXT, lighter_wallet_addr TEXT, lighter_private_key TEXT,
                  lighter_api_key_private_key TEXT, lighter_api_key_index INTEGER,
                  created_at TEXT, updated_at TEXT, paper_config TEXT
                );
                CREATE TABLE strategies (
                  id TEXT PRIMARY KEY, user_id TEXT, name TEXT, description TEXT,
                  is_active INTEGER, is_default INTEGER, is_public INTEGER,
                  config_visible INTEGER, config TEXT, created_at TEXT, updated_at TEXT
                );
                CREATE TABLE traders (
                  id TEXT PRIMARY KEY, user_id TEXT, name TEXT, ai_model_id TEXT,
                  exchange_id TEXT, strategy_id TEXT, initial_balance REAL,
                  scan_interval_minutes INTEGER, is_running INTEGER, is_cross_margin INTEGER,
                  show_in_competition INTEGER, created_at TEXT, updated_at TEXT,
                  btc_eth_leverage INTEGER, altcoin_leverage INTEGER, trading_symbols TEXT,
                  use_coin_pool INTEGER, use_oi_top INTEGER, custom_prompt TEXT,
                  override_base_prompt INTEGER, system_prompt_template TEXT, run_version INTEGER
                );
                """
            )
            base_cfg = json.dumps({"strategy_type": "factor_quant", "factor_quant_config": {"market": "crypto"}})
            conn.execute("INSERT INTO exchanges VALUES ('ex-src','paper','src','u1','Paper Futures','paper',1,'','','',0,'',1,'','','','','','',0,'t','t','{}')")
            conn.execute("INSERT INTO strategies VALUES ('st-src','u1',?,'',0,0,0,1,?,'t','t')", (reg.SOURCE_TRADER_NAME, base_cfg))
            conn.execute("INSERT INTO traders VALUES ('tr-src','u1',?,'m1','ex-src','st-src',10000,5,1,1,0,'t','t',10,5,'',0,0,'',0,'default',1)", (reg.SOURCE_TRADER_NAME,))
            conn.execute("INSERT INTO traders VALUES ('tr-ctrl','u1',?,'m1','ex-src','st-src',10000,5,1,1,0,'t','t',10,5,'',0,0,'',0,'default',1)", (reg.CONTROL_TRADER_NAME,))
            conn.commit()
            conn.close()

            dry = reg.apply_registration(db_path=db_path, fm_root=fm_root, promotion_dir=prom_dir, apply=False)
            self.assertEqual(dry["status"], "planned")
            self.assertFalse(dry["applied"])

            created = reg.apply_registration(db_path=db_path, fm_root=fm_root, promotion_dir=prom_dir, apply=True)
            self.assertEqual(created["status"], "created")
            self.assertTrue(created["applied"])
            self.assertTrue(Path(created["backup"]).exists())

            ro = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            row = ro.execute("SELECT t.is_running, e.exchange_type, s.config FROM traders t JOIN exchanges e ON t.exchange_id=e.id JOIN strategies s ON t.strategy_id=s.id WHERE t.id=?", (created["trader_id"],)).fetchone()
            ro.close()
            self.assertEqual(row[0], 0)
            self.assertEqual(row[1], "paper")
            fq_cfg = json.loads(row[2])["factor_quant_config"]
            self.assertEqual(fq_cfg["horizon"], 1)
            self.assertEqual(fq_cfg["max_stale_days"], 5)
            self.assertFalse(fq_cfg["regime_tilt"])
            self.assertFalse(fq_cfg["rolling_exit"])
            self.assertFalse(fq_cfg["drawdown_scale"])
            self.assertEqual(fq_cfg["targets_path"], str(targets_path))

            again = reg.apply_registration(db_path=db_path, fm_root=fm_root, promotion_dir=prom_dir, apply=True)
            self.assertEqual(again["status"], "already_exists")
            self.assertEqual(again["trader_id"], created["trader_id"])


if __name__ == "__main__":
    unittest.main()
