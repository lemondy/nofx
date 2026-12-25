# Pre-Registration: `P2_CROWD` Crypto Crowding-Contrarian Factor — 3-Phase Robustness Validation (`fq_crypto K=62–64`)

- **Date**: 2026-12-24
- **Track & Planned Ledger `K`**: `fq_crypto` (current `K = 61` -> planned `K = 62, 63, 64`, `K_increment = 3`)
- **Stage**: S1 Offline Screening (`scripts/backtest/nt_engine.py`, NautilusTrader `1.222.0` + QuantStats `0.0.86`, real Binance funding carry)
- **Selection-Bias Disclosure**: `P2_CROWD` (`-log(account_ratio)` & `-log(top_account_ratio)` cross-sectional contrarian) was separated as a **non-K single-pillar diagnostic** inside `2026-12-22-crypto-deriv3-h123-prereg.md` (`SHA-256: 848a5cec...`, full `+55.84% / SR +0.868 / 2× +34.70% / ex3 +10.5%`). Because it is re-tested on the same historical window (`2023-11-01 .. 2026-05-28`), **even a `screen_pass` here is S1 phase-robustness clearance only** — live promotion strictly requires forward S2 shadow observation (or one-shot sealed holdout `2026-05-29+` when explicitly authorized).

---

## 1. Frozen Universe, Window, Costs & Live Baseline

- **Universe**: Core `100` Binance USDT-M perpetuals (`data/factor_mining/crypto/` + `ap_account_ratio` & `ap_top_account_ratio` from `alphapilot_data.py`).
- **Windows**:
  - Full: **`2023-11-01 .. 2026-05-28`** (`940` daily bars)
  - `val` (matching live baseline out-of-sample window): **`2025-05-04 .. 2026-05-28`** (`390` daily bars)
  - Sub-periods: `early` (`2023-11-01..2024-12-31`), `mid` (`2025-01-01..2025-05-03`), `val` (`2025-05-04..2026-05-28`).
- **Sealed Holdout**: **`2026-05-29+` strictly excluded** from all loaded series.
- **Execution & Costs**: `scripts/backtest/nt_engine.py`, `next_open`, real Binance funding (`CarryConfig`), `1×` (`commission=0.0005, slippage=0.0003`, `16 bps` RT) and `2×` (`commission=0.0010, slippage=0.0006`, `32 bps` RT), `leverage=1.0`, `initial_capital=100,000`.
- **Phase-Matched Online Live Baseline (`CRYPTO_LIVE_BASE`, non-K)**:
  - Frozen `f_0260be50` (`ls_invvol_protected_v1`, `h=3`, `±20%` stops, real funding) run across **all 3 rebalance phases (`phase ∈ {0, 1, 2}`)** to eliminate the phase-luck sensitivity observed on `2026-12-22`.

---

## 2. Exact Signal & Strategy Arms (Zero Tuning)

Strictly causal at daily bar close `t`:
```
z_ar     = cs_z(log(account_ratio))        # winsorized [-3, +3], min_names=5
z_tar    = cs_z(log(top_account_ratio))    # winsorized [-3, +3], min_names=5
P2_CROWD = cs_z(nanmean([-z_ar, -z_tar]))  # valid if >= 1 of 2 finite, min_names=5
```

### Primary Trials (`fq_crypto K = 62, 63, 64`, 3-Phase Averages)
1. **`P2_CROWD_H3_BARE` (`K=62`)**: `h=3`, **all 3 phases `p ∈ {0, 1, 2}`** (`dates[p::3]`), bare `top/bottom 20%` equal-weight `0.50/0.50`, no stops, real funding, `1×` + `2×`.
2. **`P2_CROWD_H7_BARE` (`K=63`)**: `h=7`, **3 spaced phases `p ∈ {0, 2, 4}`** (`dates[p::7]`), bare `top/bottom 20%` equal-weight `0.50/0.50`, no stops, real funding, `1×` + `2×`.
3. **`P2_CROWD_H3_PROT` (`K=64`)**: `h=3`, **all 3 phases `p ∈ {0, 1, 2}`**, exact live protection wrapper (`ls_invvol_protected_v1`: `1/σ_30`, `max_name=0.10`, `short_exclude_ret7_q90`, `min_listing_days=90`, `±20%` stops), real funding, `1×` + `2×`.

### Explicit Non-K Diagnostics
1. **Single-component ablations** (`h=3`, all 3 phases): `NEG_AR_ONLY` (`-z_ar`, retail account ratio only) and `NEG_TAR_ONLY` (`-z_tar`, top-20% account ratio only).
2. **Small-account live constraint check**: `P2_CROWD_H3_PROT_CAP6` (`max_positions_per_side=6`, all 3 phases).
3. **`20×` matched random-score placebos (`SEED = 20261224`)**: bare EW at `h=3` (phase 0) and `h=7` (phase 0).
4. **Concentration & Beta diagnostics**: exact per-coin PnL attribution (`ex_top_3`, `ex_top_5` excluding funding), `funding_paid`, and weekly-clustered OLS `alpha_ann (t)` vs `BTC_BH` & `EW_ALT_BH`.
5. **Sub-period stability**: `early`, `mid`, `val` returns for every phase.

---

## 3. Causality & Four-Risk Check

1. **Future Data**: Daily `account_ratio` and `top_account_ratio` strictly aligned at close `t`; fills at `open[t+1]`; holdout `2026-05-29+` sealed.
2. **Survivorship Bias**: Core `100` Binance USDT-M perps (known limitation; previously verified wide-pool 639 did not help `DERIV3` — noted as follow-up if `P2_CROWD` clears phase robustness).
3. **Label Overlap**: Weekly clustered paired `z_week` + **3-phase averages** across `h=3` and `h=7`.
4. **Multiple Testing**: Explicitly increments `fq_crypto K = 62, 63, 64` (+3), plus explicit disclosure of prior non-K discovery in `848a5cec...`.

---

## 4. Frozen Pass / Fail Decision Rules

For each primary trial (`K=62, 63, 64`), evaluated primarily on its **3 phases** (`1×` unless noted):
- **`screen_pass`** if ALL of:
  1. **Phase-robust positive return**: ALL `3/3` phases achieve `1× total_return > 0.0` AND `sharpe > 0.0`;
  2. **Cost resilience**: 3-phase mean `2×` cost `total_return > 0.0`;
  3. **Dispersion (no lottery coins)**: 3-phase mean `ex_top_3_ret_pct_approx > 0.0`;
  4. **Beats random**: `placebo_p <= 0.10` (`h=3` vs `h=3` placebo, `h=7` vs `h=7` placebo);
  5. **Incremental vs live baseline & `val` bear market**: 3-phase mean daily return beats 3-phase-mean `CRYPTO_LIVE_BASE` (`mean_diff_bps > 0`) AND 3-phase mean `val` (`2025-05-04..2026-05-28`) `total_return > 0.0`.
- **`partial`** if 3-phase mean `1× total_return > 0.0` AND at least `2/3` phases positive (or 3-phase mean OLS `t_alpha >= 1.5`), failing at least one strict gate.
- **`fail`** otherwise.

**Safety Boundary**: Read-only S1 research. Live trading configs (`data/data.db`) are **never** modified.
