"""Tests for closed-loop nightly pipeline_lifecycle orchestrator."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import sqlite3

import pytest

from scripts.backtest import evolution_ledger
from scripts.factor_mining import pipeline_lifecycle as pl

UTC = timezone.utc


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _sample_qlib_summary(
    market: str,
    *,
    rank_ic: float = 0.045,
    icir: float = 0.35,
    ann_ret: float = 0.22,
    as_of: str = "2026-12-05",
    use_mean_alias: bool = False,
) -> dict:
    ic_key = "rank_ic_mean" if use_mean_alias else "rank_ic"
    return {
        "market": market,
        "horizon": 3 if market == "crypto" else 5,
        "generated_at": "2026-12-06T03:00:00Z",
        "models": [
            {
                "name": "ensemble",
                "val_raw": {ic_key: rank_ic * 0.8, "icir": icir * 0.8, "ls_ret": ann_ret * 0.8},
                "val_neutral": {ic_key: rank_ic, "icir": icir, "ls_ret": ann_ret, "ls_sharpe": 1.4},
            }
        ],
        "top_features": [{"name": "IMAX10", "importance": 100.0}, {"name": "ROC20", "importance": 80.0}],
        "topk_dropout": {
            "topk": 5,
            "n_drop": 2,
            "latest_as_of": as_of,
            "ann_ret": ann_ret,
            "ls_sharpe": 1.4,
        },
    }


def _sample_qlib_scores(market: str, symbols: list[str], as_of: str = "2026-12-05") -> dict:
    n = len(symbols)
    scores = {}
    for idx, sym in enumerate(symbols):
        z = round(2.0 - 4.0 * idx / max(1, n - 1), 4)
        pct = round(1.0 - idx / max(1, n), 4)
        scores[sym] = {"z": z, "pct": pct}
    return {
        "market": market,
        "horizon": 3 if market == "crypto" else 5,
        "as_of": as_of,
        "run_id": f"qlib-{market}-{as_of}",
        "scores": scores,
    }


def _make_db(db_path: Path, trader_id: str = "fq-cand-1", targets_path: str = "") -> None:
    with closing(sqlite3.connect(db_path)) as conn:
        conn.executescript(
            """
            CREATE TABLE strategies (
                id TEXT PRIMARY KEY,
                user_id TEXT,
                name TEXT,
                config TEXT
            );
            CREATE TABLE traders (
                id TEXT PRIMARY KEY,
                user_id TEXT,
                name TEXT,
                strategy_id TEXT,
                is_running INTEGER
            );
            CREATE TABLE trader_equity_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trader_id TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                total_equity REAL NOT NULL
            );
            CREATE TABLE decision_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trader_id TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                cot_trace TEXT DEFAULT '',
                success INTEGER DEFAULT 0
            );
            CREATE TABLE factor_quant_state (
                trader_id TEXT PRIMARY KEY,
                halt_kind TEXT DEFAULT '',
                halt_day TEXT DEFAULT '',
                halt_reason TEXT DEFAULT '',
                halted_at INTEGER DEFAULT 0
            );
            """
        )
        cfg = {
            "strategy_type": "factor_quant",
            "factor_quant_config": {
                "market": "crypto",
                "targets_path": targets_path,
                "allow_live": False,
            },
        }
        conn.execute(
            "INSERT INTO strategies (id, user_id, name, config) VALUES (?, ?, ?, ?)",
            ("strat-cand-1", "u1", "FQ Candidate", json.dumps(cfg)),
        )
        conn.execute(
            "INSERT INTO traders (id, user_id, name, strategy_id, is_running) VALUES (?, ?, ?, ?, ?)",
            (trader_id, "u1", "FQ Cand Trader", "strat-cand-1", 1),
        )
        start = datetime(2026, 11, 1, tzinfo=UTC)
        for i in range(10):
            ts = (start + timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S+00:00")
            conn.execute(
                "INSERT INTO trader_equity_snapshots (trader_id, timestamp, total_equity) VALUES (?, ?, ?)",
                (trader_id, ts, 1000.0 + i * 5.0),
            )
        conn.commit()


def test_constants_exported_and_s1_gate_accepts_positive_and_never_touches_live(tmp_path: Path):
    assert pl.MIN_VAL_RANK_IC == 0.0
    assert pl.MIN_ANN_RET == 0.0

    fm_root = tmp_path / "factor_mining"
    prom_dir = tmp_path / "promotion"
    db_path = tmp_path / "data.db"
    ledger_path = tmp_path / "ledger.jsonl"

    live_targets_sentinel = {"version": 1, "market": "crypto", "status": "ok", "weights": {"BTCUSDT": 0.5}}
    _write_json(fm_root / "crypto/quant_targets.json", live_targets_sentinel)

    crypto_syms = [f"COIN{i}USDT" for i in range(25)]
    _write_json(fm_root / "crypto/qlib_summary.json", _sample_qlib_summary("crypto", use_mean_alias=True))
    _write_json(fm_root / "crypto/qlib_scores.json", _sample_qlib_scores("crypto", crypto_syms))

    # US market with perp_map check: SHORT0 has no perp, LONG0 not listed
    us_syms = ["AAPL", "MSFT", "NVDA", "AMD", "META", "GOOGL", "AMZN", "TSLA", "NFLX", "INTC"]
    _write_json(fm_root / "us/qlib_summary.json", _sample_qlib_summary("us", rank_ic=0.03, icir=0.25, ann_ret=0.12))
    _write_json(fm_root / "us/qlib_scores.json", _sample_qlib_scores("us", us_syms))
    perp_map_path = tmp_path / "usstock_symbols.json"
    _write_json(
        perp_map_path,
        {
            "version": 2,
            "symbols": [
                {"underlying": s, "perp_symbol": None if s == "INTC" else f"{s}USDT"}
                for s in us_syms
                if s != "AAPL"
            ],
        },
    )

    # HK fails S1 because ann_ret <= 0
    _write_json(fm_root / "hk/qlib_summary.json", _sample_qlib_summary("hk", rank_ic=0.02, icir=0.1, ann_ret=-0.05))
    _write_json(fm_root / "hk/qlib_scores.json", _sample_qlib_scores("hk", ["0700.HK", "1024.HK", "1810.HK", "9992.HK", "0100.HK"]))

    cand_path = fm_root / "crypto/quant_targets_candidate.json"
    _make_db(db_path, trader_id="fq-cand-1", targets_path=str(cand_path))

    _write_json(
        prom_dir / "report.json",
        {
            "generated_at": "2026-12-06T03:00:00Z",
            "pairs": [
                {"id": "llm-ready-1", "title": "LLM Ready", "verdict": "ready"},
                {"id": "llm-promoted", "title": "Already Live", "verdict": "ready", "promoted_at": "2026-12-01T00:00:00Z"},
            ],
        },
    )

    res = pl.run_lifecycle(
        root=fm_root,
        promotion_dir=prom_dir,
        db_path=db_path,
        perp_map_path=perp_map_path,
        ledger_path=ledger_path,
        now=datetime(2026, 12, 6, 3, 15, tzinfo=UTC),
        record_s1_ledger=True,
    )

    # Live quant_targets.json was NEVER mutated
    assert json.loads((fm_root / "crypto/quant_targets.json").read_text()) == live_targets_sentinel

    # Crypto candidate targets written in v1 schema
    cand = json.loads(cand_path.read_text())
    assert cand["version"] == 1
    assert cand["market"] == "crypto"
    assert cand["status"] == "ok"
    assert cand["source"] == "pipeline_lifecycle"
    assert cand["as_of"] == "2026-12-05"
    assert cand["factor_ids"] == ["IMAX10", "ROC20"]
    assert all(math.isfinite(w) and abs(w) <= 0.1 + 1e-9 for w in cand["weights"].values())
    assert sum(w for w in cand["weights"].values() if w > 0) <= 0.5 + 1e-6
    assert sum(-w for w in cand["weights"].values() if w < 0) <= 0.5 + 1e-6

    # US candidate targets respect BUSDT formatting & perp_map exclusions
    us_cand = json.loads((fm_root / "us/quant_targets_candidate.json").read_text())
    assert us_cand["status"] == "ok"
    assert us_cand["excluded"].get("AAPLBUSDT") == "not_listed"
    assert us_cand["excluded"].get("INTCBUSDT") == "no_perp"
    assert all(k.endswith("BUSDT") for k in us_cand["weights"])

    # HK rejected S1 -> no candidate file written
    assert not (fm_root / "hk/quant_targets_candidate.json").exists()

    # lifecycle_status.json assertions
    ls = json.loads((fm_root / "lifecycle_status.json").read_text())
    assert ls["markets"]["crypto"]["s1_passed"] is True
    assert ls["markets"]["crypto"]["stage"] == "paper_validation"
    assert ls["markets"]["us"]["s1_passed"] is True
    assert ls["markets"]["us"]["stage"] == "paper_candidate"
    assert ls["markets"]["hk"]["s1_passed"] is False
    assert ls["markets"]["hk"]["stage"] == "s1_rejected"
    assert ls["ready_count"] == 1
    assert [p["id"] for p in ls["ready_for_approval"]] == ["llm-ready-1"]

    # fq_pairs.json tracked candidate without duplicating
    fq_pairs = json.loads((prom_dir / "fq_pairs.json").read_text())
    assert len(fq_pairs["pairs"]) == 1
    assert fq_pairs["pairs"][0]["candidate_trader_id"] == "fq-cand-1"
    assert fq_pairs["pairs"][0]["last_candidate_as_of"] == "2026-12-05"

    # fq_report.json generated safely
    fq_rep = res["fq_report"]
    assert len(fq_rep["pairs"]) == 1
    assert fq_rep["pairs"][0]["verdict"] == "pending"

    # Ledger has 2 S1 entries (crypto + us)
    rows = evolution_ledger.read_rows(ledger_path)
    assert len(rows) == 2
    assert {r["track"] for r in rows} == {"fq_crypto", "fq_us"}

    # Second identical run is idempotent: no duplicate ledger rows or fq_pairs entries
    pl.run_lifecycle(
        root=fm_root,
        promotion_dir=prom_dir,
        db_path=db_path,
        perp_map_path=perp_map_path,
        ledger_path=ledger_path,
        now=datetime(2026, 12, 6, 3, 20, tzinfo=UTC),
        record_s1_ledger=True,
    )
    assert len(evolution_ledger.read_rows(ledger_path)) == 2
    assert len(json.loads((prom_dir / "fq_pairs.json").read_text())["pairs"]) == 1


def test_baseline_gate_rejects_inferior_icir_and_handles_missing_trader_safely(tmp_path: Path):
    fm_root = tmp_path / "factor_mining"
    prom_dir = tmp_path / "promotion"
    db_path = tmp_path / "missing.db"

    _write_json(
        fm_root / "lifecycle_status.json",
        {
            "markets": {
                "crypto": {
                    "stage": "live_approved",
                    "as_of": "2026-12-01",
                    "metrics": {"rank_ic": 0.04, "icir": 0.50, "ann_ret": 0.15},
                    "deployed_baseline": {"rank_ic": 0.04, "icir": 0.50, "as_of": "2026-12-01"},
                }
            }
        },
    )
    _write_json(fm_root / "crypto/qlib_summary.json", _sample_qlib_summary("crypto", rank_ic=0.03, icir=0.30, ann_ret=0.10))
    _write_json(fm_root / "crypto/qlib_scores.json", _sample_qlib_scores("crypto", ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"]))

    _write_json(
        prom_dir / "fq_pairs.json",
        {
            "pairs": [
                {
                    "id": "broken-pair",
                    "title": "Missing DB Pair",
                    "control_trader_id": "ctrl-x",
                    "candidate_trader_id": "cand-x",
                    "start_as_of": "2026-11-10",
                }
            ]
        },
    )

    res = pl.run_lifecycle(
        root=fm_root,
        promotion_dir=prom_dir,
        db_path=db_path,
        now=datetime(2026, 12, 6, 4, 0, tzinfo=UTC),
    )
    assert res["lifecycle_status"]["markets"]["crypto"]["s1_passed"] is False
    assert "baseline" in res["lifecycle_status"]["markets"]["crypto"]["reason"]
    assert not (fm_root / "crypto/quant_targets_candidate.json").exists()
    # Missing DB does not crash S2 scoring
    assert res["fq_report"]["pairs"][0]["id"] == "broken-pair"
    assert res["fq_report"]["pairs"][0]["verdict"] == "insufficient"


def test_invvol_fresh_refresh_and_cli_main(tmp_path: Path):
    fm_root = tmp_path / "factor_mining"
    prom_dir = tmp_path / "promotion"
    db_path = tmp_path / "data.db"
    ledger_path = tmp_path / "cli_ledger.jsonl"

    _write_json(
        fm_root / "lifecycle_status.json",
        {
            "markets": {
                "crypto": {
                    "stage": "paper_candidate",
                    "as_of": "2026-12-04",
                    "metrics": {"rank_ic": 0.03, "icir": 0.40, "ann_ret": 0.12},
                    "deployed_baseline": {"rank_ic": 0.03, "icir": 0.40, "as_of": "2026-12-01"},
                }
            }
        },
    )
    syms = [f"SYM{i:02d}USDT" for i in range(30)]
    _write_json(fm_root / "crypto/qlib_summary.json", _sample_qlib_summary("crypto", rank_ic=0.04, icir=0.40, ann_ret=0.14, as_of="2026-12-05"))
    _write_json(fm_root / "crypto/qlib_scores.json", _sample_qlib_scores("crypto", syms, as_of="2026-12-05"))

    # Provide 100 daily closes ending at as_of with different volatilities so invvol assigns unequal weights
    base = datetime(2026, 12, 5, tzinfo=UTC) - timedelta(days=99)
    for idx, sym in enumerate(syms):
        vol_step = 0.005 * (idx + 1)
        rows = []
        price = 100.0
        for d in range(100):
            day_str = (base + timedelta(days=d)).strftime("%Y-%m-%d")
            price = price * (1.0 + (vol_step if d % 2 == 0 else -vol_step * 0.9))
            rows.append([day_str, price, price * 1.01, price * 0.99, price, 1000.0])
        _write_json(fm_root / f"crypto/daily/{sym}.json", rows)

    _make_db(db_path, trader_id="fq-cand-cli", targets_path=str(fm_root / "crypto/quant_targets_candidate.json"))
    rc = pl.main([
        "--root", str(fm_root),
        "--promotion-dir", str(prom_dir),
        "--db", str(db_path),
        "--ledger", str(ledger_path),
        "--record-s1-ledger",
    ])
    assert rc == 0
    cand = json.loads((fm_root / "crypto/quant_targets_candidate.json").read_text())
    assert cand["status"] == "ok"
    long_weights = [w for w in cand["weights"].values() if w > 0]
    assert len(long_weights) == 6
    assert len(set(long_weights)) > 1
    assert len(evolution_ledger.read_rows(ledger_path)) == 1


def test_pairs_lock_held_during_fq_report_write(tmp_path: Path, monkeypatch):
    fm_root = tmp_path / "factor_mining"
    prom_dir = tmp_path / "promotion"
    db_path = tmp_path / "data.db"
    _make_db(db_path, trader_id="fq-cand-lock", targets_path=str(fm_root / "crypto/quant_targets_candidate.json"))
    _write_json(fm_root / "crypto/qlib_summary.json", _sample_qlib_summary("crypto"))
    _write_json(fm_root / "crypto/qlib_scores.json", _sample_qlib_scores("crypto", ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"]))

    events: list[str] = []
    real_lock = pl._pairs_lock
    real_atomic = pl.atomic_write_json

    from contextlib import contextmanager

    @contextmanager
    def tracked_lock(directory: Path):
        events.append("lock_enter")
        with real_lock(directory):
            yield
        events.append("lock_exit")

    def tracked_write(path: Path, payload):
        if path.name == "fq_report.json":
            events.append("write_fq_report")
        return real_atomic(path, payload)

    monkeypatch.setattr(pl, "_pairs_lock", tracked_lock)
    monkeypatch.setattr(pl, "atomic_write_json", tracked_write)

    pl.run_lifecycle(root=fm_root, promotion_dir=prom_dir, db_path=db_path)
    assert events == ["lock_enter", "write_fq_report", "lock_exit"]


def test_extract_s1_metrics_honors_score_model_linear_over_negative_ensemble(tmp_path: Path):
    fm_root = tmp_path / "factor_mining"
    prom_dir = tmp_path / "promotion"
    db_path = tmp_path / "data.db"
    _make_db(db_path, trader_id="fq-us-linear-cand", targets_path=str(fm_root / "us/quant_targets_candidate.json"))

    _write_json(fm_root / "us/qlib_summary.json", {
        "market": "us",
        "horizon": 5,
        "score_model": "LinearModel",
        "include_fundamentals": False,
        "generated_at": "2026-12-07T03:00:00Z",
        "models": [
            {
                "name": "LinearModel",
                "val_raw": {"rank_ic": 0.0229, "icir": 0.3235, "ls_ret": 0.3098},
                "val_neutral": {"rank_ic": 0.0197, "icir": 0.2664, "ls_ret": 0.1432, "ls_sharpe": 1.6001},
            },
            {
                "name": "ensemble",
                "val_raw": {"rank_ic": -0.0064, "icir": -0.0736, "ls_ret": -0.2491},
                "val_neutral": {"rank_ic": -0.0129, "icir": -0.1463, "ls_ret": -0.0091, "ls_sharpe": -0.0843},
            },
        ],
        "topk_dropout": {"topk": 10, "n_drop": 3, "latest_as_of": "2026-12-05"},
    })
    _write_json(fm_root / "us/qlib_scores.json", _sample_qlib_scores("us", ["AAPL", "MSFT", "NVDA", "META", "AMZN", "GOOGL", "AVGO", "ORCL", "CRM", "AMD"], as_of="2026-12-05"))

    res = pl.run_lifecycle(root=fm_root, promotion_dir=prom_dir, db_path=db_path)
    us_status = res["lifecycle_status"]["markets"]["us"]
    assert us_status["s1_passed"] is True
    assert us_status["metrics"]["rank_ic"] == pytest.approx(0.0197)
    assert us_status["metrics"]["ann_ret"] == pytest.approx(0.1432)
    assert (fm_root / "us/quant_targets_candidate.json").is_file()


def test_same_as_of_minor_icir_dip_retains_active_paper_candidate(tmp_path: Path):
    fm_root = tmp_path / "factor_mining"
    prom_dir = tmp_path / "promotion"
    db_path = tmp_path / "missing.db"

    _write_json(
        fm_root / "us/quant_targets_candidate.json",
        {"status": "ok", "as_of": "2026-12-04", "run_id": "run-orig", "weights": {"AAPL": 0.5, "MSFT": 0.5}},
    )
    _write_json(
        fm_root / "lifecycle_status.json",
        {
            "markets": {
                "us": {
                    "stage": "paper_candidate",
                    "s1_passed": True,
                    "as_of": "2026-12-04",
                    "run_id": "run-orig",
                    "candidate_targets_path": str(fm_root / "us/quant_targets_candidate.json"),
                    "metrics": {"rank_ic": 0.0197, "rank_ic_mean": 0.0197, "icir": 0.2664, "ann_ret": 0.1503, "ls_sharpe": 1.65},
                }
            }
        },
    )
    _write_json(
        fm_root / "us/qlib_summary.json",
        {
            "market": "us",
            "horizon": 5,
            "score_model": "LinearModel",
            "include_fundamentals": False,
            "models": [
                {
                    "name": "LinearModel",
                    "val_neutral": {"rank_ic": 0.01966, "icir": 0.2663, "ls_ret": 0.1503, "ls_sharpe": 1.6557},
                }
            ],
            "topk_dropout": {"topk": 10, "n_drop": 3, "latest_as_of": "2026-12-04"},
        },
    )
    _write_json(
        fm_root / "us/qlib_scores.json",
        _sample_qlib_scores("us", ["NVDA", "META", "AMZN", "GOOGL", "AVGO"], as_of="2026-12-04"),
    )

    res = pl.run_lifecycle(
        root=fm_root,
        promotion_dir=prom_dir,
        db_path=db_path,
        now=datetime(2026, 12, 8, 3, 30, tzinfo=UTC),
    )
    us_status = res["lifecycle_status"]["markets"]["us"]
    assert us_status["stage"] == "paper_candidate"
    assert us_status["s1_passed"] is True
    assert us_status["run_id"] == "run-orig"
    assert us_status["metrics"]["icir"] == pytest.approx(0.2664)
    assert "retained_active_candidate" in us_status["reason"]
    kept = json.loads((fm_root / "us/quant_targets_candidate.json").read_text())
    assert kept["run_id"] == "run-orig"
    assert set(kept["weights"]) == {"AAPL", "MSFT"}


def test_load_hk_perp_map_prefers_non_numeric_alias_and_handles_missing(tmp_path: Path):
    hk_map = pl._load_hk_perp_map()
    assert hk_map["0700.HK"] == "TENCENTUSDT"
    assert hk_map["1810.HK"] == "XIAOMIUSDT"
    assert hk_map["0992.HK"] == "HK0992USDT"
    assert hk_map["1888.HK"] == "HK1888USDT"
    assert hk_map["0625.HK"] == "HK0625USDT"

    # Tie-breaker fallback: both HK\d+ or neither HK\d+ uses sorted order
    custom_path = tmp_path / "hk_universe.json"
    _write_json(
        custom_path,
        {
            "binance_map": {
                "HK700": "0700.HK",
                "HK0700": "0700.HK",
                "XIAOMICORP": "1810.HK",
                "XIAOMI": "1810.HK",
            }
        },
    )
    custom_map = pl._load_hk_perp_map(custom_path)
    assert custom_map["0700.HK"] == "HK0700USDT"
    assert custom_map["1810.HK"] == "XIAOMIUSDT"

    # Missing or malformed file returns {}
    assert pl._load_hk_perp_map(tmp_path / "does_not_exist.json") == {}
    bad_path = tmp_path / "bad_hk_universe.json"
    bad_path.write_text("{not-json", encoding="utf-8")
    assert pl._load_hk_perp_map(bad_path) == {}


def test_hk_candidate_targets_maps_binance_perps_uses_yahoo_daily_invvol_and_excludes_unlisted(tmp_path: Path):
    fm_root = tmp_path / "factor_mining"
    prom_dir = tmp_path / "promotion"
    db_path = tmp_path / "missing.db"

    # 35 symbols -> leg_n = floor(35 * 0.2) = 7 per leg.
    # Top 7 longs: 6 mapped + 1 unlisted (9999.HK); Bottom 7 shorts: 6 mapped + 1 unlisted (8888.HK).
    long_mapped = ["0700.HK", "1888.HK", "1211.HK", "3308.HK", "0100.HK", "1024.HK"]
    short_mapped = ["3986.HK", "3690.HK", "2513.HK", "9992.HK", "0625.HK", "0992.HK"]
    middle_syms = ["1810.HK"] + [f"U{i:02d}.HK" for i in range(20)]
    hk_syms = long_mapped + ["9999.HK"] + middle_syms + short_mapped + ["8888.HK"]
    assert len(hk_syms) == 35

    _write_json(
        fm_root / "hk/qlib_summary.json",
        _sample_qlib_summary("hk", rank_ic=0.04, icir=0.35, ann_ret=0.18, as_of="2026-12-05"),
    )
    _write_json(
        fm_root / "hk/qlib_scores.json",
        _sample_qlib_scores("hk", hk_syms, as_of="2026-12-05"),
    )

    # Provide Yahoo-named daily JSON files with distinct volatilities so invvol produces unequal weights
    base = datetime(2026, 10, 1, tzinfo=UTC)
    vol_steps = {
        "0700.HK": 0.005,
        "1888.HK": 0.025,
        "1211.HK": 0.012,
        "3308.HK": 0.015,
        "0100.HK": 0.018,
        "1024.HK": 0.020,
        "0992.HK": 0.006,
        "0625.HK": 0.030,
        "3986.HK": 0.012,
        "3690.HK": 0.015,
        "2513.HK": 0.018,
        "9992.HK": 0.022,
    }
    for sym, step in vol_steps.items():
        rows = []
        price = 100.0
        for d in range(40):
            day_str = (base + timedelta(days=d)).strftime("%Y-%m-%d")
            price = price * (1.0 + (step if d % 2 == 0 else -step * 0.9))
            rows.append([day_str, price, price * 1.01, price * 0.99, price, 1000.0])
        _write_json(fm_root / f"hk/daily/{sym}.json", rows)

    res = pl.run_lifecycle(
        root=fm_root,
        promotion_dir=prom_dir,
        db_path=db_path,
        now=datetime(2026, 12, 6, 3, 15, tzinfo=UTC),
    )

    assert res["lifecycle_status"]["markets"]["hk"]["s1_passed"] is True
    hk_cand = json.loads((fm_root / "hk/quant_targets_candidate.json").read_text())
    assert hk_cand["status"] == "ok"

    # Unlisted HK symbols excluded before invvol weight calculation
    assert hk_cand["excluded"] == {"9999.HK": "not_listed", "8888.HK": "not_listed"}

    # Weights use executable Binance HK perp symbols and unequal invvol weights from Yahoo daily files
    expected_weight_syms = {
        "TENCENTUSDT", "HK1888USDT", "BYDUSDT", "ZHONGJIUSDT", "MINIMAXUSDT", "KUAISHOUUSDT",
        "GIGADEVUSDT", "MEITUANUSDT", "ZHIPUUSDT", "POPMARTUSDT", "HK0625USDT", "HK0992USDT",
    }
    assert set(hk_cand["weights"]) == expected_weight_syms
    assert hk_cand["weights"]["TENCENTUSDT"] > hk_cand["weights"]["HK1888USDT"] > 0
    assert hk_cand["weights"]["HK0992USDT"] < hk_cand["weights"]["HK0625USDT"] < 0
    assert len({round(w, 6) for w in hk_cand["weights"].values() if w > 0}) > 1

    # pct uses Binance perp symbols for mapped entries
    assert "TENCENTUSDT" in hk_cand["pct"]
    assert "HK1888USDT" in hk_cand["pct"]
    assert "HK0992USDT" in hk_cand["pct"]
    assert "HK0625USDT" in hk_cand["pct"]
    assert "XIAOMIUSDT" in hk_cand["pct"]
    assert "0700.HK" not in hk_cand["pct"]


def _write_daily_series(
    path: Path,
    *,
    end_date: datetime,
    n_days: int,
    vol_step: float = 0.01,
    tail7_mult: float = 1.0,
) -> None:
    """Write n_days of synthetic OHLCV rows ending at end_date."""
    start = end_date - timedelta(days=n_days - 1)
    rows = []
    price = 100.0
    for d in range(n_days):
        day_str = (start + timedelta(days=d)).strftime("%Y-%m-%d")
        if tail7_mult != 1.0 and d == n_days - 1:
            # Apply 7-day jump on the final bar relative to 7 days earlier.
            ref_close = rows[-7][4] if len(rows) >= 7 else price
            price = ref_close * tail7_mult
        else:
            price = price * (1.0 + (vol_step if d % 2 == 0 else -vol_step))
        rows.append([day_str, price, price * 1.01, price * 0.99, price, 1000.0])
    _write_json(path, rows)


def test_hk_13_stock_small_universe_adaptive_cap_reaches_full_gross(tmp_path: Path):
    fm_root = tmp_path / "factor_mining"
    as_of = "2026-12-05"
    end_dt = datetime(2026, 12, 5, tzinfo=UTC)
    hk_perp_map = pl._load_hk_perp_map()
    hk_syms = sorted(hk_perp_map.keys())
    assert len(hk_syms) == 13  # leg_n = floor(13 * 0.2) = 2

    qlib_scores = _sample_qlib_scores("hk", hk_syms, as_of=as_of)
    qlib_summary = _sample_qlib_summary("hk", as_of=as_of)
    for idx, sym in enumerate(hk_syms):
        _write_daily_series(
            fm_root / f"hk/daily/{sym}.json",
            end_date=end_dt,
            n_days=40,
            vol_step=0.01 + 0.002 * idx,
        )

    res = pl.build_candidate_targets(
        "hk",
        fm_root,
        qlib_scores,
        qlib_summary,
        None,
        perp_map=hk_perp_map,
        now=end_dt,
    )
    assert res["status"] == "ok"
    assert res["rule"]["max_name_weight"] == pytest.approx(0.25)
    long_gross = sum(w for w in res["weights"].values() if w > 0)
    short_gross = sum(-w for w in res["weights"].values() if w < 0)
    assert long_gross == pytest.approx(0.50, abs=1e-6)
    assert short_gross == pytest.approx(0.50, abs=1e-6)
    assert long_gross + short_gross == pytest.approx(1.00, abs=1e-6)
    assert len(res["weights"]) == 4

    # Normal universe (25 symbols -> leg_n = 5) keeps default 0.10 cap unchanged
    normal_syms = [f"COIN{i:02d}USDT" for i in range(25)]
    normal_res = pl.build_candidate_targets(
        "crypto",
        fm_root,
        _sample_qlib_scores("crypto", normal_syms, as_of=as_of),
        _sample_qlib_summary("crypto", as_of=as_of),
        None,
        now=end_dt,
    )
    assert normal_res["status"] == "ok"
    assert normal_res["rule"]["max_name_weight"] == pytest.approx(pl.DEFAULT_MAX_NAME_WEIGHT)


def test_crypto_short_side_safety_excludes_ret7_top_decile_and_listing_lt_90d(tmp_path: Path):
    fm_root = tmp_path / "factor_mining"
    as_of = "2026-12-05"
    end_dt = datetime(2026, 12, 5, tzinfo=UTC)
    syms = [f"COIN{i:02d}USDT" for i in range(25)]  # leg_n = 5: longs 00..04, shorts 20..24
    qlib_scores = _sample_qlib_scores("crypto", syms, as_of=as_of)
    qlib_summary = _sample_qlib_summary("crypto", as_of=as_of)

    for idx, sym in enumerate(syms):
        n_days = 100
        tail7_mult = 1.0
        if sym == "COIN24USDT":
            # Short in top decile of 7d return
            tail7_mult = 1.50
        elif sym == "COIN23USDT":
            # Short with fewer than 90 observed daily bars
            n_days = 60
        elif sym == "COIN22USDT":
            # Short violating both ret7 top decile and <90d listing age
            n_days = 50
            tail7_mult = 1.60
        elif sym == "COIN00USDT":
            # Long with high ret7 and short listing history must NOT be excluded by short-side guard
            n_days = 50
            tail7_mult = 1.55
        _write_daily_series(
            fm_root / f"crypto/daily/{sym}.json",
            end_date=end_dt,
            n_days=n_days,
            vol_step=0.01 + 0.0005 * (idx % 5),
            tail7_mult=tail7_mult,
        )

    res = pl.build_candidate_targets(
        "crypto",
        fm_root,
        qlib_scores,
        qlib_summary,
        None,
        now=end_dt,
    )
    assert res["status"] == "ok"
    assert res["excluded"]["COIN24USDT"] == "short_ret7_top_decile"
    assert res["excluded"]["COIN23USDT"] == "short_listing_lt_90d"
    assert res["excluded"]["COIN22USDT"] == "short_ret7_top_decile,short_listing_lt_90d"
    assert "COIN24USDT" not in res["weights"]
    assert "COIN23USDT" not in res["weights"]
    assert "COIN22USDT" not in res["weights"]
    assert res["weights"]["COIN20USDT"] < 0
    assert res["weights"]["COIN21USDT"] < 0
    assert res["weights"]["COIN00USDT"] > 0


def test_fail_closed_when_exclusions_empty_one_leg(tmp_path: Path):
    fm_root = tmp_path / "factor_mining"
    as_of = "2026-12-05"
    end_dt = datetime(2026, 12, 5, tzinfo=UTC)

    # Case 1: Crypto where all shorts have < 90 daily bars
    crypto_syms = [f"COIN{i:02d}USDT" for i in range(25)]  # shorts: 20..24
    for idx, sym in enumerate(crypto_syms):
        _write_daily_series(
            fm_root / f"crypto/daily/{sym}.json",
            end_date=end_dt,
            n_days=45 if idx >= 20 else 100,
            vol_step=0.015,
        )
    crypto_res = pl.build_candidate_targets(
        "crypto",
        fm_root,
        _sample_qlib_scores("crypto", crypto_syms, as_of=as_of),
        _sample_qlib_summary("crypto", as_of=as_of),
        None,
        now=end_dt,
    )
    assert crypto_res["status"] == "insufficient_universe"
    assert crypto_res["reason"] == "empty_long_or_short_leg_after_exclusions"
    assert crypto_res["weights"] == {}
    assert len(crypto_res["excluded"]) == 5

    # Case 2: US where all longs are unlisted in perp_map
    us_syms = [f"STK{i:02d}" for i in range(10)]  # longs: STK00, STK01; shorts: STK08, STK09
    perp_map = {sym: f"{sym}USDT" for sym in us_syms if sym not in ("STK00", "STK01")}
    us_res = pl.build_candidate_targets(
        "us",
        fm_root,
        _sample_qlib_scores("us", us_syms, as_of=as_of),
        _sample_qlib_summary("us", as_of=as_of),
        None,
        perp_map=perp_map,
        now=end_dt,
    )
    assert us_res["status"] == "insufficient_universe"
    assert us_res["reason"] == "empty_long_or_short_leg_after_exclusions"
    assert us_res["weights"] == {}
    assert us_res["excluded"] == {"STK00BUSDT": "not_listed", "STK01BUSDT": "not_listed"}


def test_partial_missing_vol_fills_leg_median_instead_of_equal_weight(tmp_path: Path):
    fm_root = tmp_path / "factor_mining"
    as_of = "2026-12-05"
    end_dt = datetime(2026, 12, 5, tzinfo=UTC)
    us_syms = [f"STK{i:02d}" for i in range(30)]  # leg_n = 6: longs STK00..STK05, shorts STK24..STK29
    qlib_scores = _sample_qlib_scores("us", us_syms, as_of=as_of)
    qlib_summary = _sample_qlib_summary("us", as_of=as_of)

    # Provide distinct volatilities for 5 of 6 longs; leave STK05 missing daily file.
    # Median of [0.018, 0.020, 0.022, 0.026, 0.032] is 0.022 (STK02).
    long_vol_steps = {
        "STK00": 0.018,
        "STK01": 0.020,
        "STK02": 0.022,
        "STK03": 0.026,
        "STK04": 0.032,
    }
    for sym, step in long_vol_steps.items():
        _write_daily_series(fm_root / f"us/daily/{sym}.json", end_date=end_dt, n_days=40, vol_step=step)
    # Leave all shorts without daily files to verify zero-valid-vol leg still falls back to equal weight.

    res = pl.build_candidate_targets(
        "us",
        fm_root,
        qlib_scores,
        qlib_summary,
        None,
        now=end_dt,
    )
    assert res["status"] == "ok"
    w = res["weights"]
    long_vals = [w[f"STK{i:02d}BUSDT"] for i in range(6)]
    assert len(set(long_vals)) > 1
    assert w["STK00BUSDT"] > w["STK01BUSDT"] > w["STK02BUSDT"] > w["STK03BUSDT"] > w["STK04BUSDT"] > 0
    assert w["STK05BUSDT"] == pytest.approx(w["STK02BUSDT"], abs=1e-6)
    assert sum(long_vals) == pytest.approx(0.50, abs=1e-5)

    # Zero-valid-vol short leg falls back to equal weight
    short_vals = [w[f"STK{i:02d}BUSDT"] for i in range(24, 30)]
    assert len(set(short_vals)) == 1
    assert sum(-x for x in short_vals) == pytest.approx(0.50, abs=1e-5)


def test_rolling_s1_ledger_default_off_and_env_opt_in(tmp_path: Path, monkeypatch):
    fm_root = tmp_path / "factor_mining"
    prom_dir = tmp_path / "promotion"
    db_path = tmp_path / "missing.db"
    ledger_path = tmp_path / "ledger.jsonl"

    _write_json(fm_root / "crypto/qlib_summary.json", _sample_qlib_summary("crypto", as_of="2026-12-10"))
    _write_json(fm_root / "crypto/qlib_scores.json", _sample_qlib_scores("crypto", [f"C{i}USDT" for i in range(12)], as_of="2026-12-10"))

    monkeypatch.delenv("FM_RECORD_S1_LEDGER", raising=False)
    pl.run_lifecycle(
        root=fm_root,
        promotion_dir=prom_dir,
        db_path=db_path,
        ledger_path=ledger_path,
        now=datetime(2026, 12, 11, 3, 0, tzinfo=UTC),
    )
    assert not ledger_path.exists()

    # Explicit False overrides env flag
    monkeypatch.setenv("FM_RECORD_S1_LEDGER", "1")
    pl.run_lifecycle(
        root=fm_root,
        promotion_dir=prom_dir,
        db_path=db_path,
        ledger_path=ledger_path,
        now=datetime(2026, 12, 11, 3, 5, tzinfo=UTC),
        record_s1_ledger=False,
    )
    assert not ledger_path.exists()

    # Env opt-in appends when record_s1_ledger is omitted
    pl.run_lifecycle(
        root=fm_root,
        promotion_dir=prom_dir,
        db_path=db_path,
        ledger_path=ledger_path,
        now=datetime(2026, 12, 11, 3, 10, tzinfo=UTC),
    )
    rows = evolution_ledger.read_rows(ledger_path)
    assert len(rows) == 1
    assert rows[0]["track"] == "fq_crypto"


def test_quant_breaker_killed_gates_lifecycle_and_surfaces_dsr_warning(tmp_path: Path, monkeypatch):
    fm_root = tmp_path / "factor_mining"
    prom_dir = tmp_path / "promotion"
    db_path = tmp_path / "missing.db"

    _write_json(fm_root / "us/qlib_summary.json", _sample_qlib_summary("us", as_of="2026-12-12"))
    _write_json(fm_root / "us/qlib_scores.json", _sample_qlib_scores("us", ["AAPL", "MSFT", "NVDA", "AMD", "META", "AMZN"], as_of="2026-12-12"))
    _write_json(fm_root / "crypto/qlib_summary.json", _sample_qlib_summary("crypto", as_of="2026-12-12"))
    _write_json(fm_root / "crypto/qlib_scores.json", _sample_qlib_scores("crypto", [f"C{i}USDT" for i in range(12)], as_of="2026-12-12"))
    _write_json(
        fm_root / "quant_breaker_audit.json",
        {
            "markets": {
                "us": {"verdict": "BREAKER_KILLED", "killed_by": ["weak_val_neutral_ic", "non_positive_ls_sharpe"]},
                "crypto": {"verdict": "SURVIVED", "killed_by": []},
            }
        },
    )
    _write_json(
        fm_root / "dsr_audit.json",
        {
            "us_zoo": {"horizons": {"5": {"ensemble": {"gate_status": "OVERFIT_WARNING"}}}},
            "crypto_zoo": {"horizons": {"3": {"ensemble": {"gate_status": "PASS"}}}},
        },
    )
    _write_json(
        prom_dir / "fq_pairs.json",
        {
            "pairs": [
                {"id": "fq-us-ready", "title": "US Ready", "market": "us"},
                {"id": "fq-crypto-ready", "title": "Crypto Ready", "market": "crypto"},
            ]
        },
    )

    def fake_score(fq_pairs_doc, _db, now=None):
        return {
            "pairs": [
                {"id": "fq-us-ready", "title": "US Ready", "market": "us", "verdict": "ready"},
                {"id": "fq-crypto-ready", "title": "Crypto Ready", "market": "crypto", "verdict": "ready"},
            ]
        }

    monkeypatch.setattr(pl.fq_us_s2_report, "score_fq_pairs", fake_score)
    res = pl.run_lifecycle(root=fm_root, promotion_dir=prom_dir, db_path=db_path)
    ls = res["lifecycle_status"]

    us_st = ls["markets"]["us"]
    assert us_st["breaker_killed"] is True
    assert us_st["s1_passed"] is False
    assert us_st["stage"] == "breaker_killed"
    assert us_st["breaker_killed_by"] == ["weak_val_neutral_ic", "non_positive_ls_sharpe"]
    assert us_st["dsr_overfit_warning"] is True
    assert not (fm_root / "us/quant_targets_candidate.json").exists()

    cr_st = ls["markets"]["crypto"]
    assert cr_st["breaker_killed"] is False
    assert cr_st["s1_passed"] is True
    assert cr_st["dsr_overfit_warning"] is False
    assert ls["markets"]["hk"]["dsr_overfit_warning"] is None

    assert [p["id"] for p in ls["ready_for_approval"]] == ["fq-crypto-ready"]


def test_pipeline_lifecycle_lazy_imports_convex_mvo():
    import subprocess
    import sys

    code = (
        "import sys\n"
        "sys.modules['scripts.factor_mining.convex_mvo'] = None\n"
        "import scripts.factor_mining.pipeline_lifecycle as pl\n"
        "assert hasattr(pl, 'run_lifecycle')\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr





