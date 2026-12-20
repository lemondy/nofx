"""Unit tests for 5-attack Quant Breaker, data SHA-256, and SealedEvalGateway."""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

import numpy as np

from scripts.backtest import quant_breaker as qb


class TestQuantBreaker(unittest.TestCase):
    def test_survives_healthy_strategy_across_all_5_attacks(self):
        rng = np.random.default_rng(42)
        daily_ret = rng.normal(0.0018, 0.008, 252)
        daily_to = np.full(252, 0.12)
        rep = qb.run_quant_breaker(
            daily_returns=daily_ret,
            daily_turnover=daily_to,
            symbol_pnl={"AAA": 120.0, "BBB": 110.0, "CCC": 95.0, "DDD": 80.0, "EEE": 60.0},
            neighbor_sharpes={"w-15%": 2.1, "w+15%": 2.3, "h-1": 1.9, "h+1": 2.0},
            delayed_sharpe=1.8,
        )
        self.assertEqual(rep["verdict"], "SURVIVED")
        self.assertEqual(rep["killed_by"], [])
        self.assertEqual(len(rep["evaluated_attacks"]), 5)
        self.assertGreater(rep["attacks"]["cost_sweep"]["breakeven_extra_bps"], 3.0)

    def test_kills_concentrated_loso_and_high_turnover_cost_fragility(self):
        rng = np.random.default_rng(7)
        daily_ret = rng.normal(0.0002, 0.009, 252)
        daily_to = np.full(252, 1.2)  # huge turnover -> extra +3 bps kills edge
        rep = qb.run_quant_breaker(
            daily_returns=daily_ret,
            daily_turnover=daily_to,
            symbol_pnl={"NVDA": 500.0, "AAA": -200.0, "BBB": -150.0, "CCC": -100.0},
            neighbor_sharpes={"n1": -0.5, "n2": -0.2, "n3": 0.1},
            delayed_sharpe=-0.3,
        )
        self.assertEqual(rep["verdict"], "BREAKER_KILLED")
        for expected_kill in ("loso", "param_cliff", "cost_sweep", "delay_degradation"):
            self.assertIn(expected_kill, rep["killed_by"])

    def test_sealed_eval_gateway_single_shot_and_redaction(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            prereg = root / "prereg.md"
            prereg.write_text("# Frozen Prereg\n", encoding="utf-8")
            sha = qb.compute_file_sha256(prereg)

            data_dir = root / "data"
            data_dir.mkdir()
            (data_dir / "a.json").write_text("[1,2,3]", encoding="utf-8")
            dsha = qb.compute_data_sha256([data_dir], root=root)
            self.assertEqual(len(dsha), 64)

            gw = qb.SealedEvalGateway(root / "sealed_ledger.jsonl")
            out = gw.evaluate_once(
                eval_id="us-holdout-v1",
                prereg_path=prereg,
                expected_prereg_sha256=sha,
                data_paths=[data_dir],
                data_root=root,
                evaluator=lambda: {
                    "sharpe": 1.65,
                    "equity": [1.0, 1.02, 1.05],  # must be redacted
                    "fills": [{"px": 100}],       # must be redacted
                    "trades": 42,                 # scalar allowed
                },
            )
            self.assertEqual(out["status"], "COMPLETED")
            self.assertEqual(out["data_sha256"], dsha)
            self.assertEqual(out["summary"]["sharpe"], 1.65)
            self.assertEqual(out["summary"]["trades"], 42)
            self.assertNotIn("equity", out["summary"])
            self.assertNotIn("fills", out["summary"])

            # Second attempt with same (eval_id, prereg_sha256) MUST fail
            with self.assertRaises(RuntimeError):
                gw.evaluate_once(
                    eval_id="us-holdout-v1",
                    prereg_path=prereg,
                    expected_prereg_sha256=sha,
                    evaluator=lambda: {"sharpe": 2.0},
                )

            # Tampered prereg MUST fail SHA check
            prereg.write_text("# Tampered\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                gw.evaluate_once(
                    eval_id="us-holdout-v2",
                    prereg_path=prereg,
                    expected_prereg_sha256=sha,
                    evaluator=lambda: {"sharpe": 2.0},
                )

    def test_default_root_env_fallback_and_nightly_audit_mode(self):
        from unittest.mock import patch

        with patch.dict("os.environ", {"QORA_DATA_DIR": "/qora/data", "NOFX_DATA_DIR": "/nofx/data"}, clear=False):
            self.assertEqual(qb._default_factor_mining_root(), "/qora/data/factor_mining")
        with patch.dict("os.environ", {"QORA_DATA_DIR": "", "NOFX_DATA_DIR": "/nofx/data"}, clear=False):
            self.assertEqual(qb._default_factor_mining_root(), "/nofx/data/factor_mining")
        with patch.dict("os.environ", {"QORA_DATA_DIR": "", "NOFX_DATA_DIR": ""}, clear=False):
            self.assertEqual(qb._default_factor_mining_root(), "/Users/zhangyun/workspace/nofx/data/factor_mining")

        doc = qb.audit_nightly_markets.__doc__ or ""
        self.assertIn("NOT execute the full 5-attack", doc)
        with tempfile.TemporaryDirectory() as td:
            rep = qb.audit_nightly_markets(td)
            self.assertEqual(rep["audit_mode"], "nightly_summary_thresholds")
            self.assertEqual(rep["markets"], {})


if __name__ == "__main__":
    unittest.main()
