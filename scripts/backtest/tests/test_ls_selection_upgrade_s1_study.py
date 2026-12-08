"""Unit tests for scripts/backtest/ls_selection_upgrade_s1_study.py."""
from __future__ import annotations

from types import SimpleNamespace
import numpy as np
import pandas as pd
import pytest

from scripts.backtest import ls_selection_upgrade_s1_study as study


def test_prereg_sha256_matches_frozen_file():
    assert study.guard_prereg() == study.PREREG_SHA256


def test_stateful_topk_dropout_reduces_turnover_vs_stateless():
    dates = pd.date_range("2025-01-01", periods=60, freq="B")
    syms = [f"S{i:02d}" for i in range(20)]
    rng = np.random.default_rng(7)
    base_rank = np.linspace(-2.0, 2.0, len(syms))
    scores = pd.DataFrame(
        [base_rank + rng.normal(0, 0.35, len(syms)) for _ in range(len(dates))],
        index=dates,
        columns=syms,
    )
    mask = pd.DataFrame(True, index=dates, columns=syms)
    vol30 = pd.DataFrame(0.02, index=dates, columns=syms)
    rebal = dates[::5]

    w_stateless = study.build_stateless_invvol_targets(scores, mask, vol30, rebal, quantile=0.20, max_topk=4)
    w_stateful, _ = study.build_stateful_topk_dropout_invvol_targets(scores, mask, vol30, rebal, topk=4, n_drop=1)

    assert study._compute_turnover(w_stateful) < study._compute_turnover(w_stateless)
    for d in rebal:
        assert w_stateful.loc[d][w_stateful.loc[d] > 0].sum() == pytest.approx(0.5, abs=1e-4)
        assert w_stateful.loc[d][w_stateful.loc[d] < 0].sum() == pytest.approx(-0.5, abs=1e-4)


def test_crypto_short_backfill_restores_short_count_respecting_pct_floor():
    dates = pd.date_range("2025-01-01", periods=130, freq="D")
    syms = [f"C{i:02d}USDT" for i in range(20)]
    close = pd.DataFrame(100.0, index=dates, columns=syms)
    # Give every coin gentle drift so vol30 > 0
    for i, s in enumerate(syms):
        close[s] = 100.0 * np.cumprod(1.0 + np.where(np.arange(len(dates)) % 2 == 0, 0.01, -0.008))
    # Spike C00USDT & C01USDT over the last 7 days so they hit ret7 >= P90
    close.loc[dates[-7:], "C00USDT"] *= np.linspace(1.0, 1.8, 7)
    close.loc[dates[-7:], "C01USDT"] *= np.linspace(1.0, 1.7, 7)

    mask = pd.DataFrame(True, index=dates, columns=syms)
    panels_obj = SimpleNamespace(
        fields={"close": close, "open": close, "high": close, "low": close, "volume": pd.DataFrame(1e7, index=dates, columns=syms)},
        mask=mask,
    )
    # Rank C00 (lowest) .. C19 (highest)
    scores = pd.DataFrame(
        [np.linspace(-2.0, 2.0, len(syms)) for _ in range(len(dates))],
        index=dates,
        columns=syms,
    )
    rebal = [dates[-1]]

    w_base, d_base = study.build_crypto_backfill_targets(panels_obj, scores, rebal, backfill=False)
    w_cand, d_cand = study.build_crypto_backfill_targets(panels_obj, scores, rebal, backfill=True, pct_floor=0.35)

    assert d_base["excluded_short_seats_total"] == 2
    assert d_base["avg_short_seats"] == 2.0  # 4 initial - 2 excluded
    assert d_cand["backfilled_short_seats_total"] == 2
    assert d_cand["avg_short_seats"] == 4.0  # restored to 4 via C04, C05 (pct 0.25, 0.30 <= 0.35)
    row_cand = w_cand.iloc[0]
    assert row_cand["C00USDT"] == 0.0 and row_cand["C01USDT"] == 0.0
    assert row_cand["C04USDT"] < 0.0 and row_cand["C05USDT"] < 0.0
