from __future__ import annotations

import json
from pathlib import Path
import numpy as np
import pandas as pd

from scripts.factor_mining import cross_asset_targets as cat


def _write_synth_cross_dir(tmp_path: Path, n_days: int = 310) -> Path:
    dates = pd.bdate_range("2025-01-02", periods=n_days)
    rng = np.random.default_rng(42)
    for idx, sym in enumerate(cat.SYMBOLS):
        drift = 0.0012 if idx < 5 else -0.0008
        rets = drift + rng.normal(0.0, 0.008 + 0.003 * (idx % 3), size=n_days)
        close = 100.0 * np.cumprod(1.0 + rets)
        rows = [
            [str(d.date()), float(c * 0.999), float(c * 1.005), float(c * 0.995), float(c), 1e6]
            for d, c in zip(dates, close)
        ]
        (tmp_path / f"{sym}.json").write_text(json.dumps(rows), encoding="utf-8")
    return tmp_path


def test_compute_weights_unlevered_and_capped(tmp_path: Path) -> None:
    d = _write_synth_cross_dir(tmp_path)
    closes, _, _ = cat.load_aligned_closes_and_opens(d)
    res = cat.compute_tsmom_lc_weights(closes)
    assert res["status"] == "ok"
    assert res["eligible_count"] == len(cat.SYMBOLS)
    assert all(0.0 < w <= cat.WEIGHT_CAP + 1e-6 for w in res["weights"].values())
    assert sum(res["weights"].values()) <= cat.GROSS_CAP + 1e-6
    assert abs(res["gross_exposure"] + res["cash_weight"] - 1.0) < 1e-5


def test_paper_ledger_executes_next_open_and_tracks_cost(tmp_path: Path) -> None:
    d = _write_synth_cross_dir(tmp_path, n_days=300)
    out1 = cat.run(d, write=True, fetch=False)
    st1 = out1["paper_state"]
    assert st1["rebalance_count"] == 0
    assert st1["equity"] == cat.INITIAL_CASH
    assert st1["pending_signal_as_of"] is not None

    for sym in cat.SYMBOLS:
        p = d / f"{sym}.json"
        rows = json.loads(p.read_text(encoding="utf-8"))
        last_d = pd.Timestamp(rows[-1][0])
        next_ds = pd.bdate_range(last_d + pd.offsets.BDay(1), periods=2)
        last_c = float(rows[-1][4])
        for nd in next_ds:
            last_c *= 1.005
            rows.append([str(nd.date()), last_c * 0.998, last_c * 1.005, last_c * 0.995, last_c, 1e6])
        p.write_text(json.dumps(rows), encoding="utf-8")

    out2 = cat.run(d, write=True, fetch=False)
    st2 = out2["paper_state"]
    assert st2["rebalance_count"] == 1
    assert st2["pending_signal_as_of"] is None
    assert out2["paper_state_bi"]["rebalance_count"] == 1
    assert (d / cat.TARGETS_BI_FILENAME).is_file()
    assert (d / cat.BLEND_STATE_LC).is_file()
    assert (d / cat.BLEND_STATE_BI).is_file()
    hist_lines = (d / cat.LEDGER_HISTORY_FILENAME).read_text(encoding="utf-8").strip().splitlines()
    assert len(hist_lines) == 3
    assert json.loads(hist_lines[1])["rebalanced"] is True
    assert json.loads(hist_lines[1])["trade_cost_usd"] > 0


def test_beats_live_status_emitted(tmp_path: Path) -> None:
    d = _write_synth_cross_dir(tmp_path, n_days=300)
    prom_dir = tmp_path / "promotion"
    prom_dir.mkdir()
    out = cat.run(d, write=True, fetch=False, db_path=tmp_path / "missing.db", promotion_dir=prom_dir)
    beats_path = Path(out["beats_live_path"])
    assert beats_path.is_file()
    doc = json.loads(beats_path.read_text(encoding="utf-8"))
    assert doc["s1_beats_live_count"] >= 5
    ids = {item["id"] for item in doc["items"]}
    assert {"blend-60-20-20-long100-lc-dbmf", "blend-60-40-long100-lc", "blend-60-40-long100-bi", "tsmom-long-cash-vol15", "us-long100-ungated"}.issubset(ids)


def test_dbmf_and_blend_60_20_20_shadow_tracker(tmp_path: Path) -> None:
    d = _write_synth_cross_dir(tmp_path, n_days=300)
    spy_rows = json.loads((d / "SPY.json").read_text(encoding="utf-8"))
    (d / "DBMF.json").write_text(json.dumps(spy_rows), encoding="utf-8")
    prom_dir = tmp_path / "promotion"
    prom_dir.mkdir()
    out1 = cat.run(d, write=True, fetch=False, db_path=tmp_path / "missing.db", promotion_dir=prom_dir)
    assert (d / cat.DBMF_STATE).is_file()
    assert (d / cat.BLEND_STATE_602020).is_file()
    assert out1["paper_state_dbmf"]["entered"] is False

    for sym in list(cat.SYMBOLS) + ["DBMF"]:
        p = d / f"{sym}.json"
        rows = json.loads(p.read_text(encoding="utf-8"))
        nd = str((pd.Timestamp(rows[-1][0]) + pd.offsets.BDay(1)).date())
        last_c = float(rows[-1][4]) * 1.01
        rows.append([nd, last_c * 0.995, last_c * 1.005, last_c * 0.99, last_c, 1e6])
        p.write_text(json.dumps(rows), encoding="utf-8")

    out2 = cat.run(d, write=True, fetch=False, db_path=tmp_path / "missing.db", promotion_dir=prom_dir)
    assert out2["paper_state_dbmf"]["entered"] is True
    b = out2["blend_states"]["blend_60_20_20"]
    assert abs(b["weights"]["LONG100_paper"] + b["weights"]["TSMOM_LC_shadow"] + b["weights"]["DBMF_BH_shadow"] - 1.0) < 1e-9
    doc = json.loads((prom_dir / cat.BEATS_LIVE_FILENAME).read_text(encoding="utf-8"))
    hit = next(x for x in doc["items"] if x["id"] == "blend-60-20-20-long100-lc-dbmf")
    assert hit["venue"] == "shadow_running" and hit["paper_equity"] is not None

