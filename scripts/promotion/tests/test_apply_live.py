"""Tests for scripts/promotion/apply_live.py (unittest discovery)."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from scripts.promotion import apply_live, create_pair

UTC = timezone.utc


def _init_db(db_path: Path, strategy_config: dict, *, is_default: int = 0) -> None:
    with closing(sqlite3.connect(db_path)) as conn:
        conn.executescript(
            """
            CREATE TABLE strategies (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                name TEXT NOT NULL,
                is_default INTEGER NOT NULL DEFAULT 0,
                config TEXT NOT NULL,
                updated_at TEXT
            );
            CREATE TABLE traders (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                name TEXT NOT NULL,
                strategy_id TEXT NOT NULL
            );
            CREATE TABLE strategy_config_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                strategy_id TEXT NOT NULL,
                config_hash TEXT NOT NULL,
                risk_hash TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '[]',
                config TEXT NOT NULL,
                changed_at INTEGER NOT NULL,
                created_at INTEGER NOT NULL
            );
            """
        )
        conn.execute(
            "INSERT INTO strategies (id, user_id, name, is_default, config, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("strat-live", "u1", "Live", is_default, json.dumps(strategy_config), "2026-12-01 00:00:00+00:00"),
        )
        conn.execute(
            "INSERT INTO traders (id, user_id, name, strategy_id) VALUES (?, ?, ?, ?)",
            ("trader-live", "u1", "Live Trader", "strat-live"),
        )
        conn.commit()


class ApplyLiveTests(unittest.TestCase):
    def test_llm_pair_approve_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "data.db"
            prom_dir = root / "promotion"
            prom_dir.mkdir(parents=True)
            init_cfg = {
                "indicators": {"enable_factor_ensemble": False},
                "risk_control": {"max_positions": 3},
            }
            _init_db(db_path, init_cfg)

            (prom_dir / "pairs.json").write_text(
                json.dumps(
                    {
                        "pairs": [
                            {
                                "id": "factor-ensemble",
                                "title": "Factor Ensemble",
                                "feature": "indicators.enable_factor_ensemble",
                                "feature_value": True,
                                "candidate_trader_id": "cand-1",
                                "control_trader_id": "ctrl-1",
                                "live_trader_id": "trader-live",
                                "started_at": "2026-11-01T00:00:00Z",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (prom_dir / "report.json").write_text(
                json.dumps({"pairs": [{"id": "factor-ensemble", "verdict": "promote"}]}),
                encoding="utf-8",
            )

            t_promote = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
            res = apply_live.approve_live(db_path, prom_dir, "factor-ensemble", now=t_promote)
            self.assertEqual(res["promoted_at"], "2026-12-06T10:00:00Z")
            self.assertEqual(res["holdback_until"], "2027-01-03T10:00:00Z")
            self.assertTrue(Path(res["backup_path"]).is_file())

            with closing(sqlite3.connect(db_path)) as conn:
                cfg = json.loads(conn.execute("SELECT config FROM strategies WHERE id='strat-live'").fetchone()[0])
                self.assertTrue(cfg["indicators"]["enable_factor_ensemble"])
                versions = conn.execute("SELECT source, risk_hash FROM strategy_config_versions ORDER BY id").fetchall()
                self.assertEqual([v[0] for v in versions], ["baseline", "promote"])
                self.assertTrue(all(v[1] for v in versions))

            # Re-approve rejected
            with self.assertRaises(ValueError):
                apply_live.approve_live(db_path, prom_dir, "factor-ensemble", now=t_promote)

            # Rollback restores exact backup config and records rollback version
            t_rb = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
            rb = apply_live.rollback_live(db_path, prom_dir, "factor-ensemble", reason="drawdown spike", now=t_rb)
            self.assertEqual(rb["rolled_back_at"], "2026-12-10T12:00:00Z")
            with closing(sqlite3.connect(db_path)) as conn:
                cfg_after = json.loads(conn.execute("SELECT config FROM strategies WHERE id='strat-live'").fetchone()[0])
                self.assertFalse(cfg_after["indicators"]["enable_factor_ensemble"])
                versions = conn.execute("SELECT source FROM strategy_config_versions ORDER BY id").fetchall()
                self.assertEqual([v[0] for v in versions], ["baseline", "promote", "rollback"])

            rep = json.loads((prom_dir / "report.json").read_text())
            self.assertEqual(rep["pairs"][0]["rolled_back_at"], "2026-12-10T12:00:00Z")
            self.assertEqual(rep["pairs"][0]["rollback_reason"], "drawdown spike")

    def test_fq_pair_approve_swaps_quant_targets_and_rollback_restores(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "data.db"
            prom_dir = root / "promotion"
            fm_dir = root / "factor_mining"
            prom_dir.mkdir(parents=True)
            (fm_dir / "us").mkdir(parents=True)

            live_targets = fm_dir / "us/quant_targets.json"
            cand_targets = fm_dir / "us/quant_targets_candidate.json"
            old_payload = {"version": 1, "market": "us", "status": "ok", "weights": {"AAPLBUSDT": 0.25}}
            new_payload = {"version": 1, "market": "us", "status": "ok", "weights": {"NVDABUSDT": 0.5}}
            live_targets.write_text(json.dumps(old_payload), encoding="utf-8")
            cand_targets.write_text(json.dumps(new_payload), encoding="utf-8")

            _init_db(
                db_path,
                {
                    "strategy_type": "factor_quant",
                    "factor_quant_config": {"market": "us", "targets_path": str(live_targets)},
                },
            )
            (prom_dir / "fq_pairs.json").write_text(
                json.dumps(
                    {
                        "pairs": [
                            {
                                "id": "fq-us-cand",
                                "live_trader_id": "trader-live",
                                "candidate_targets": str(cand_targets),
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (prom_dir / "fq_report.json").write_text(
                json.dumps({"pairs": [{"id": "fq-us-cand", "verdict": "pass"}]}),
                encoding="utf-8",
            )

            rc = apply_live.main(
                [
                    "approve",
                    "fq-us-cand",
                    "--db",
                    str(db_path),
                    "--promotion-dir",
                    str(prom_dir),
                    "--factor-mining-dir",
                    str(fm_dir),
                ]
            )
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(live_targets.read_text()), new_payload)

            rc_rb = apply_live.main(
                [
                    "rollback",
                    "fq-us-cand",
                    "--db",
                    str(db_path),
                    "--promotion-dir",
                    str(prom_dir),
                    "--factor-mining-dir",
                    str(fm_dir),
                    "--reason",
                    "test rollback",
                ]
            )
            self.assertEqual(rc_rb, 0)
            self.assertEqual(json.loads(live_targets.read_text()), old_payload)

    def test_fq_no_prior_targets_unlink_and_compensation_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "data.db"
            prom_dir = root / "promotion"
            fm_dir = root / "factor_mining"
            prom_dir.mkdir(parents=True)
            (fm_dir / "us").mkdir(parents=True)

            live_targets = fm_dir / "us/quant_targets.json"
            cand_targets = fm_dir / "us/quant_targets_candidate.json"
            new_payload = {"version": 1, "market": "us", "status": "ok", "weights": {"NVDABUSDT": 0.5}}
            cand_targets.write_text(json.dumps(new_payload), encoding="utf-8")

            _init_db(
                db_path,
                {
                    "strategy_type": "factor_quant",
                    "factor_quant_config": {"market": "us"},
                },
            )
            (prom_dir / "fq_pairs.json").write_text(
                json.dumps(
                    {
                        "pairs": [
                            {
                                "id": "fq-no-prior",
                                "live_trader_id": "trader-live",
                                "candidate_targets": "data/factor_mining/us/quant_targets_candidate.json",
                            },
                            {
                                "id": "fq-traversal",
                                "live_trader_id": "trader-live",
                                "candidate_targets": "../outside.json",
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (prom_dir / "fq_report.json").write_text(
                json.dumps({"pairs": [{"id": "fq-no-prior", "verdict": "pass"}, {"id": "fq-traversal", "verdict": "pass"}]}),
                encoding="utf-8",
            )

            # Traversal rejected before backup
            with self.assertRaises(ValueError):
                apply_live.approve_live(db_path, prom_dir, "fq-traversal", factor_mining_dir=fm_dir)
            self.assertFalse((prom_dir / "backups").exists())

            # Simulated pairs.json write failure reverts newly created live_targets
            real_atomic = create_pair.atomic_write

            def fail_on_fq_pairs(path: Path, payload: bytes) -> None:
                if path.name == "fq_pairs.json":
                    raise OSError("disk full")
                real_atomic(path, payload)

            with patch.object(create_pair, "atomic_write", side_effect=fail_on_fq_pairs):
                with self.assertRaises(OSError):
                    apply_live.approve_live(db_path, prom_dir, "fq-no-prior", factor_mining_dir=fm_dir)
            self.assertFalse(live_targets.exists())

            # Normal approve with no prior quant_targets.json -> previous_targets_existed=False -> rollback unlinks it
            res = apply_live.approve_live(db_path, prom_dir, "fq-no-prior", factor_mining_dir=fm_dir)
            self.assertFalse(res["pair"]["previous_targets_existed"])
            self.assertTrue(live_targets.is_file())

            apply_live.rollback_live(db_path, prom_dir, "fq-no-prior", factor_mining_dir=fm_dir, reason="clean unlink")
            self.assertFalse(live_targets.exists())

    def test_rejects_default_strategy_before_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "data.db"
            prom_dir = root / "promotion"
            prom_dir.mkdir(parents=True)
            _init_db(db_path, {"indicators": {"enable_factor_ensemble": False}}, is_default=1)
            (prom_dir / "pairs.json").write_text(
                json.dumps({"pairs": [{"id": "p-def", "feature": "indicators.enable_factor_ensemble", "feature_value": True, "live_trader_id": "trader-live"}]}),
                encoding="utf-8",
            )
            (prom_dir / "report.json").write_text(json.dumps({"pairs": [{"id": "p-def", "verdict": "ready"}]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                apply_live.approve_live(db_path, prom_dir, "p-def")
            self.assertFalse((prom_dir / "backups").exists())

    def test_rejects_ineligible_verdicts_and_missing_live_trader(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "data.db"
            prom_dir = root / "promotion"
            prom_dir.mkdir(parents=True)
            _init_db(db_path, {"indicators": {}})

            (prom_dir / "pairs.json").write_text(
                json.dumps(
                    {
                        "pairs": [
                            {
                                "id": "p-hold",
                                "feature": "indicators.x",
                                "feature_value": True,
                                "live_trader_id": "trader-live",
                            },
                            {
                                "id": "p-nolive",
                                "feature": "indicators.x",
                                "feature_value": True,
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (prom_dir / "report.json").write_text(
                json.dumps({"pairs": [{"id": "p-hold", "verdict": "hold"}, {"id": "p-nolive", "verdict": "ready"}]}),
                encoding="utf-8",
            )

            with self.assertRaises(ValueError):
                apply_live.approve_live(db_path, prom_dir, "p-hold")
            with self.assertRaises(ValueError):
                apply_live.approve_live(db_path, prom_dir, "p-nolive")
            with self.assertRaises(ValueError):
                apply_live.rollback_live(db_path, prom_dir, "p-hold")


if __name__ == "__main__":
    unittest.main()
