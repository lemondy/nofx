"""Unit tests for P0 Convex MVO optimizer, P1 causal features, and US MVO lifecycle."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.factor_mining import convex_mvo, pipeline_lifecycle as pl, qlib_kernel
from scripts.factor_mining.tests.synth import planted
from scripts.factor_mining.tests.test_pipeline_lifecycle import (
    _make_db,
    _sample_qlib_scores,
    _sample_qlib_summary,
    _write_json,
)


def test_convex_mvo_beta_neutral_short_mask_and_turnover_damping():
    syms = [f"S{i}" for i in range(16)]
    scores = np.linspace(-2.5, 2.5, 16)
    vols = np.linspace(0.015, 0.04, 16)
    # Orthogonal betas across both legs so |net_beta| <= 0.05 is feasible
    betas = np.array([0.7, 1.5, 0.8, 1.4, 0.9, 1.3, 1.0, 1.2] * 2, dtype=float)
    can_short = np.ones(16, dtype=bool)
    can_short[0] = False  # S0 excluded from shorting (e.g. ret7 >= P90)

    w = convex_mvo.solve_convex_ls_weights(
        syms, scores, vols, betas, 0.02, can_short=can_short, beta_limit=0.05,
    )
    assert abs(sum(v for v in w.values() if v > 0) - 0.5) < 1e-4
    assert abs(sum(v for v in w.values() if v < 0) + 0.5) < 1e-4
    assert w.get("S0", 0.0) >= 0.0
    net_beta = sum(w.get(s, 0.0) * betas[i] for i, s in enumerate(syms))
    assert abs(net_beta) <= 0.055

    # When beta is collinear with scores (infeasible at 0.05), solver gracefully relaxes
    w_relax = convex_mvo.solve_convex_ls_weights(
        syms, scores, vols, np.linspace(0.5, 1.8, 16), 0.02, beta_limit=0.05,
    )
    assert abs(sum(v for v in w_relax.values() if v > 0) - 0.5) < 1e-4
    assert abs(sum(v for v in w_relax.values() if v < 0) + 0.5) < 1e-4

    # Warm-started turnover damping reduces L1 rebalance delta vs cold start
    prev_w = {s: -0.05 if i in (2, 3, 4, 5, 6, 7, 8, 9, 10, 11)[:5] else (0.05 if i >= 11 else 0.0) for i, s in enumerate(syms)}
    w_warm = convex_mvo.solve_convex_ls_weights(
        syms, scores, vols, betas, 0.02, prev_weights=prev_w, can_short=can_short, gamma_turn=0.5, beta_limit=0.05,
    )
    turn_warm = sum(abs(w_warm.get(s, 0.0) - prev_w.get(s, 0.0)) for s in syms)
    turn_cold = sum(abs(w.get(s, 0.0) - prev_w.get(s, 0.0)) for s in syms)
    assert turn_warm <= turn_cold + 1e-6


def test_p1_overnight_intraday_and_adr_leadlag_strictly_causal(tmp_path: Path):
    p = planted(rows=100, columns=12, market="hk")
    feats = qlib_kernel.compute_overnight_intraday_features(p.fields)
    assert len(feats) == 18
    for name in ("ON1", "ID1", "ON_SUM5", "ID_SUM5", "ONI_SPREAD20", "ON_VOL_SHARE60"):
        assert name in feats
        assert feats[name].shape == p.fields["close"].shape

    # Future shock on final 5 bars must never alter rows before the shock
    perturbed = {k: v.copy() for k, v in p.fields.items()}
    for k in ("open", "high", "low", "close"):
        perturbed[k].iloc[-5:] = perturbed[k].iloc[-5:] * 2.5
    feats_p = qlib_kernel.compute_overnight_intraday_features(perturbed)
    for name in feats:
        pd.testing.assert_frame_equal(feats[name].iloc[:-5], feats_p[name].iloc[:-5])

    # Build synthetic US ADR + Tech bars on exact same dates as HK calendar
    us_dir = tmp_path / "us" / "daily"
    us_dir.mkdir(parents=True)
    for i, sym in enumerate(("BABA", "PDD", "NVDA", "TSM")):
        rows = []
        px = 100.0 + i * 10.0
        for j, d in enumerate(p.fields["close"].index):
            px *= 1.0 + 0.005 * ((j + i) % 3 - 1)
            rows.append([d.strftime("%Y-%m-%d"), px * 0.99, px * 1.01, px * 0.98, px, 1e6, px])
        (us_dir / f"{sym}.json").write_text(json.dumps(rows), encoding="utf-8")

    adr_base = qlib_kernel.compute_hk_adr_leadlag_features(p.fields, tmp_path, p.benchmark_close)
    assert set(adr_base) == {
        "ADR_BETA60", "TECH_BETA60", "ADR_CORR60",
        "ADR_LEAD1", "ADR_LEAD5", "TECH_LEAD1", "TECH_LEAD5", "ADR_REL_HK5",
    }
    # Perturbing US close ON date d_k must NEVER alter HK feature ON date d_k (only d > d_k)!
    last_d = p.fields["close"].index[-1].strftime("%Y-%m-%d")
    for sym in ("BABA", "PDD", "NVDA", "TSM"):
        rows = json.loads((us_dir / f"{sym}.json").read_text())
        assert rows[-1][0] == last_d
        rows[-1][4] *= 5.0
        (us_dir / f"{sym}.json").write_text(json.dumps(rows), encoding="utf-8")
    adr_shocked = qlib_kernel.compute_hk_adr_leadlag_features(p.fields, tmp_path, p.benchmark_close)
    for name in adr_base:
        pd.testing.assert_frame_equal(adr_base[name], adr_shocked[name])

    assert qlib_kernel.DEFAULT_OVERNIGHT_INTRADAY == {"crypto": False, "us": False, "hk": False}


def test_us_convex_mvo_lifecycle_idempotent_and_safe(tmp_path: Path):
    fm_root = tmp_path / "factor_mining"
    prom_dir = tmp_path / "promotion"
    db_path = tmp_path / "data.db"
    _make_db(db_path, trader_id="fq-us-cand", targets_path=str(fm_root / "us/quant_targets_candidate.json"))

    us_syms = ["AAPL", "MSFT", "NVDA", "AMD", "META", "GOOGL", "AMZN", "TSLA", "NFLX", "INTC", "AVGO", "CRM"]
    base_dt = datetime(2026, 8, 1, tzinfo=timezone.utc)
    rng = np.random.default_rng(99)
    for sym in us_syms + ["SPY"]:
        rows = []
        px = 100.0
        for d_i in range(95):
            px *= float(np.exp(rng.normal(0.0005, 0.015)))
            ds = (base_dt + timedelta(days=d_i)).strftime("%Y-%m-%d")
            rows.append([ds, px * 0.995, px * 1.01, px * 0.99, px, 1e6, px])
        _write_json(fm_root / "us" / "daily" / f"{sym}.json", rows)

    as_of = (base_dt + timedelta(days=94)).strftime("%Y-%m-%d")
    _write_json(fm_root / "us/qlib_summary.json", _sample_qlib_summary("us", rank_ic=0.03, icir=0.28, ann_ret=0.15, as_of=as_of))
    _write_json(fm_root / "us/qlib_scores.json", _sample_qlib_scores("us", us_syms, as_of=as_of))
    live_sentinel = {"version": 1, "market": "us", "status": "ok", "weights": {"SPYBUSDT": 0.5}}
    _write_json(fm_root / "us/quant_targets.json", live_sentinel)

    perp_map_path = tmp_path / "usstock_symbols.json"
    _write_json(
        perp_map_path,
        {
            "version": 2,
            "symbols": [
                {"underlying": s, "perp_symbol": None if s in ("INTC", "MSFT") else f"{s}USDT"}
                for s in us_syms
                if s != "AAPL"
            ],
        },
    )

    now_ts = datetime(2026, 11, 5, 3, 15, tzinfo=timezone.utc)
    # Default (use_convex_mvo OFF) must stay on invvol rather than routing to Convex MVO.
    pl.run_lifecycle(root=fm_root, promotion_dir=prom_dir, db_path=db_path, perp_map_path=perp_map_path, now=now_ts)
    default_cand = json.loads((fm_root / "us/quant_targets_candidate.json").read_text())
    assert default_cand["status"] == "ok"
    assert default_cand["rule"]["name"] == "qlib_ls_invvol_v1_us"

    # Explicit opt-in enables Convex MVO deterministically.
    pl.run_lifecycle(
        root=fm_root,
        promotion_dir=prom_dir,
        db_path=db_path,
        perp_map_path=perp_map_path,
        now=now_ts,
        use_convex_mvo=True,
    )
    cand1 = json.loads((fm_root / "us/quant_targets_candidate.json").read_text())
    assert cand1["status"] == "ok"
    assert cand1["rule"]["name"] == "qlib_ls_convex_mvo_v1_us"
    assert cand1["excluded"].get("AAPLBUSDT") == "not_listed"
    assert cand1["excluded"].get("INTCBUSDT") == "no_perp"
    assert "MSFTBUSDT" not in cand1["excluded"]  # high-score no_perp stays eligible for longs
    assert cand1["weights"].get("INTCBUSDT", 0.0) >= 0.0
    assert abs(sum(w for w in cand1["weights"].values() if w > 0) - 0.5) < 1e-4
    assert abs(sum(w for w in cand1["weights"].values() if w < 0) + 0.5) < 1e-4
    assert json.loads((fm_root / "us/quant_targets.json").read_text()) == live_sentinel

    # Re-running on identical as_of must produce bit-for-bit identical weights
    pl.run_lifecycle(
        root=fm_root,
        promotion_dir=prom_dir,
        db_path=db_path,
        perp_map_path=perp_map_path,
        now=now_ts,
        use_convex_mvo=True,
    )
    cand2 = json.loads((fm_root / "us/quant_targets_candidate.json").read_text())
    assert cand1["weights"] == cand2["weights"]
