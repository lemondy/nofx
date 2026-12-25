# Pre-Registration: `P2_CROWD` & `NEG_TAR_ONLY` Wide-Universe Survivorship Check (`fq_crypto K=65–67`)

- **Date**: 2026-12-24
- **Track & Planned Ledger `K`**: `fq_crypto` (current `K = 64` -> planned `K = 65, 66, 67`, `K_increment = 3`)
- **Stage**: S1 Offline Screening (`scripts/backtest/nt_engine.py`, NautilusTrader `1.222.0` + QuantStats `0.0.86`)
- **Motivation**: In `2026-12-24-crypto-p2-crowd-s1-prereg.md` (`SHA 308b3cf5...`), `P2_CROWD` (`3/3` phases positive, `+58%~+74%`) and non-K `NEG_TAR_ONLY` (`+94.85%`) cleared core-100 phase robustness. Before opening sealed holdout or building a wide-diversified S2 paper tracker, this study removes **core-100 survivorship bias** by evaluating across **all Binance USDT-M perps overlapping AlphaPilot `oi/1h/crypto` parquets (`~639` coins, incl. genuinely delisted perps)** across all `3` rebalance phases (`p ∈ {0, 1, 2}`).

---

## 1. Frozen Universe, Window, Costs & Benchmarks

- **Wide Universe**: All `binance_um` `1d` USDT-M perpetuals in NAS MySQL `crypto_klines` overlapping `oi/1h/crypto` parquets (`2023-11..2026-05`, excluding `_*` delivery futures and `*SETTLED` aliases; preserving genuinely delisted coins with last bar `< 2026-05-01`).
- **Evaluation Window**: **`2024-01-01 .. 2026-05-28`** (`h=3`, **all 3 phases `p ∈ {0, 1, 2}`**).
  - Sub-periods: `y2024` (`2024-01-01..2024-12-31`), `mid` (`2025-01-01..2025-05-03`), `val` (`2025-05-04..2026-05-28`).
- **Sealed Holdout**: **`2026-05-29+` strictly excluded**.
- **Execution & Costs**: `scripts/backtest/nt_engine.py`, `next_open`, `1×` (`commission=0.0005, slippage=0.0003`, `16 bps` RT) and `2×` (`commission=0.0010, slippage=0.0006`, `32 bps` RT), `leverage=1.0`, `initial_capital=100,000`.
- **Funding Disclosure**: Cached Binance funding covers only the core `100` coins (`~15.6%` of wide pool). To prevent un-cached funding from hiding real carry drag/windfall, the script reports **both** cached-funding runs (`1×`/`2×`) **and** strict zero-funding price-only diagnostic for `CORE_100` vs `WIDE` vs `TAIL`!
- **Benchmarks (non-K)**: `BTC_BH`, `EW_WIDE_BH`, `EW_TAIL_BH`, and `CORE_100_3PHASE` (exact same `2024-01-01..2026-05-28` window, 3 phases).

---

## 2. Exact Signals & Primary Trials (`fq_crypto K=65–67`, Zero Tuning)

Strictly causal at daily bar close `t` (`min_names=10`):
- `P2_CROWD = cs_z(nanmean([-cs_z(log(account_ratio)), -cs_z(log(top_account_ratio))]))` (valid if `>= 1` finite).
- `NEG_TAR_ONLY = -cs_z(log(top_account_ratio))` (winsorized `[-3, +3]`).

All arms use bare equal-weight `top/bottom 20%` (`0.50/0.50`, no stops, `h=3`, phases `p ∈ {0, 1, 2}`):
1. **`P2_CROWD_WIDE_H3` (`K=65`)**: full eligible wide pool (`min_universe=20`).
2. **`P2_CROWD_TAIL_H3` (`K=66`)**: tail-only (`not in core 100`, `min_universe=20`) — proves signal works outside surviving core 100!
3. **`NEG_TAR_WIDE_H3` (`K=67`)**: `NEG_TAR_ONLY` on full eligible wide pool (`min_universe=20`).

### Non-K Diagnostics
1. `NEG_AR_WIDE_H3`: `-cs_z(log(account_ratio))` on wide pool (3 phases).
2. `NEG_TAR_TAIL_H3`: `NEG_TAR_ONLY` on tail-only (3 phases).
3. `CORE_100_P2_3P`: `P2_CROWD` restricted to core `100` (`min_universe=10`, 3 phases, apples-to-apples benchmark).
4. `P2_CROWD_WIDE_NO_FUND`: zero-funding diagnostic on wide pool (`phase 0`).
5. `20×` matched random-score placebos (`SEED = 20261224`) on wide pool (`h=3`, phase `0`).
6. Concentration (`ex_top3`, `ex_top5`), `delisted_count`, `funding_coverage_pct`, and weekly-clustered OLS `alpha_ann (t)` vs `BTC_BH` & `EW_WIDE_BH` / `EW_TAIL_BH`.

---

## 3. Causality & Four-Risk Check

1. **Future Data**: Daily OI ratios joined at `close[t]`; fills at `open[t+1]`; holdout `2026-05-29+` sealed.
2. **Survivorship Bias**: Directly addressed by including **all** NAS MySQL `binance_um` perps overlapping AlphaPilot OI (`~639`, incl. delisted coins with last bar `< 2026-05-01`).
3. **Label Overlap**: Weekly clustered SE + all `3` rebalance phases.
4. **Multiple Testing**: Explicitly increments `fq_crypto K = 65, 66, 67` (+3).

---

## 4. Frozen Pass / Fail Decision Rules

For each primary trial (`K=65, 66, 67`), evaluated on its **3-phase mean** (`1×` unless noted):
- **`screen_pass`** if ALL of:
  1. `3/3` phases positive (`total_return > 0.0` AND `sharpe > 0.0`);
  2. `2×` cost mean `total_return > 0.0`;
  3. `ex_top3_ret_pct > 0.0`;
  4. `placebo_p <= 0.10` (vs wide-pool `h=3` placebo);
  5. OLS `alpha_ann > 0.0` AND `t_alpha >= 1.65` (vs `BTC_BH` + `EW_WIDE_BH`/`EW_TAIL_BH`);
  6. `val` (`2025-05-04..2026-05-28`) mean `total_return > 0.0`.
- **`partial`** if mean `1× total_return > 0.0` AND at least `2/3` phases positive (or `t_alpha >= 1.5`), failing at least one strict gate.
- **`fail`** otherwise.

**Safety Boundary**: Read-only S1 research. Live trading configs (`data/data.db`) are **never** modified.
