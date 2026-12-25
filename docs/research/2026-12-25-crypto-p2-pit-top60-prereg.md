# Pre-Registration: `P2_CROWD` / `NEG_TAR_ONLY` — Large-Cap Effect vs Survivorship Bias (PIT Top-60 Test, `fq_crypto K=68–70`)

- **Date**: 2026-12-25
- **Track & Planned Ledger `K`**: `fq_crypto` (current `K = 67` -> planned `K = 68, 69, 70`, `K_increment = 3`)
- **Stage**: S1 Offline Screening (`scripts/backtest/nt_engine.py`, NautilusTrader `1.222.0` + QuantStats `0.0.86`)
- **Core Question (Binary Attribution)**: Resolve the exact contradiction observed on `2026-12-24`:
  - `cp.mask=60` (surviving core-100 top-60 liquidity filter): `+74.25% / val +10.69% (3/3 pos)`
  - `CORE_100` unfiltered (`94` coins): `+22.22% / val -11.84% (2/3 pos)`
  - `WIDE_639` unfiltered (`639` coins, incl. `11` delisted): `-1.02% / val -14.14% (1/3 pos)`
  - `TAIL_539` (`539` non-core coins): `-2.66% / val -12.79% (1/3 pos)`
  Is the `+74.25%` edge a **genuine Point-in-Time large-cap effect**, or **survivorship / core-100 selection bias**?

---

## 1. Frozen Universe, Window, Costs & Exact PIT Rule

- **Wide Universe**: All `binance_um` `1d` USDT-M perpetuals in NAS MySQL `crypto_klines` overlapping AlphaPilot `oi/1h/crypto` parquets (`2023-11..2026-05`, excluding `_*` delivery and `*SETTLED`; preserving genuinely delisted coins with last bar `< 2026-05-01`).
- **Evaluation Window**: **`2024-01-01 .. 2026-05-28`** (`h=3`, **all 3 rebalance phases `p ∈ {0, 1, 2}`**; `val` = `2025-05-04 .. 2026-05-28`).
- **Sealed Holdout**: **`2026-05-29+` strictly excluded**.
- **Strict Point-in-Time (PIT) Liquidity Ranking at `close[t]`** (zero future data, includes delisted coins when they were liquid!):
  - Compute trailing 30-day mean `quote_volume` (`qvol30`, `min_periods=15`) strictly through `close[t]`.
  - Eligible rank pool: `close[t] > 0` AND `qvol30` finite AND at least one finite OI ratio (`account_ratio` or `top_account_ratio`).
  - `PIT_TOP{N}` = top `N` coins by `qvol30` descending at close `t` (`N = 60` primary; `30`, `100`, and `rank 61–200` as monotonicity diagnostics).
  - Cross-sectional z-scores (`_cs_zscore`, `[-3, +3]`, `min_names=5`) are computed **strictly inside that eligible `PIT_TOP{N}` pool** (zero leakage from future survivors or illiquid tail coins!).
- **Funding Parity**: Cached Binance funding covers `100` core coins (higher `%` inside `PIT_TOP60` than in `WIDE_639`). Report **exact `PIT_TOP60` funding coverage %** AND run **BOTH** cached-funding (`1×`, `2×`) **AND** strict zero-funding (`no_fund`) across ALL `3` phases for `PIT_TOP60` and `STATIC_CORE60`!
- **Execution & Costs**: `scripts/backtest/nt_engine.py`, `next_open`, `1×` (`5bp/3bp`, `16 bps` RT) and `2×` (`10bp/6bp`, `32 bps` RT), `leverage=1.0`, `initial_capital=100,000`.

---

## 2. Primary Trials (`fq_crypto K=68–70`, Zero Tuning)

All primary arms run across **all 3 phases (`p ∈ {0, 1, 2}`)**, `h=3`, `2024-01-01 .. 2026-05-28`:
1. **`P2_CROWD_PIT60_H3` (`K=68`)**: `P2_CROWD` inside causal `PIT_TOP60`, bare EW `top/bottom 20%` (`0.50/0.50`), no stops, cached funding (`1×` + `2×`).
2. **`NEG_TAR_PIT60_H3` (`K=69`)**: `NEG_TAR_ONLY` (`-cs_z(log(top_account_ratio))`) inside causal `PIT_TOP60`, bare EW `top/bottom 20%`, no stops, cached funding (`1×` + `2×`).
3. **`P2_CROWD_PIT60_PROT` (`K=70`)**: `P2_CROWD` inside causal `PIT_TOP60` with `±20%` stops + `1/σ_30` inverse-vol sizing (`max_name=0.10`, `0.50/0.50`, `horizon=3`, `min_periods=20` for `σ_30`), cached funding (`1×` + `2×`).

### Explicit Non-K Diagnostics (Direct Attribution)
1. **`STATIC_CORE60`** (`P2_CROWD` and `NEG_TAR_ONLY` using static surviving `cp.mask=60`, exact same `2024-01..2026-05` window, 3 phases, funded + `no_fund`) — measures exact **`SURVIVORSHIP_GAP = STATIC_CORE60 - PIT_TOP60`**!
2. **`PIT_TOP60_NO_FUND`** (`P2_CROWD` & `NEG_TAR_ONLY`, 3 phases, strict zero-funding parity).
3. **`PIT_SIZE_LADDER`** (`P2_CROWD` and `NEG_TAR_ONLY`, 3 phases, `no_fund` & funded): **`PIT_TOP30`**, **`PIT_TOP60`**, **`PIT_TOP100`**, **`PIT_RANK61_200`** (clean monotonicity test across liquidity tiers!).
4. **`NEG_AR_PIT60`** (`-cs_z(log(account_ratio))` on `PIT_TOP60`, 3 phases).
5. **Composition & Delisted Attribution**: average daily overlap % between `PIT_TOP60` and `core_100`, total distinct non-core coins entering `PIT_TOP60`, total distinct delisted coins entering `PIT_TOP60`, and PnL split (`core_100` coins vs `non_core` coins, excl. funding)!
6. **`20×` matched random-score placebos (`SEED=20261225`)** inside `PIT_TOP60` (`h=3`, phase `0`, funded).
7. **`ex_top3` / `ex_top5`** concentration and weekly-clustered OLS `alpha_ann (t)` vs `BTC_BH` & `EW_PIT60_BH`.

---

## 3. Binary Attribution Rule & Pass/Fail Gates

### Verdict per Primary Trial (`K=68, 69, 70`, evaluated on 3-phase mean, `1×` funded unless noted)
- **`screen_pass`** (supports **genuine large-cap effect**!) if ALL of:
  1. `3/3` phases positive (`total_return > 0.0` AND `sharpe > 0.0`);
  2. `2×` cost mean `total_return > 0.0`;
  3. `ex_top3_ret_pct > 0.0`;
  4. `placebo_p <= 0.10`;
  5. OLS `alpha_ann > 0.0` AND `t_alpha >= 1.65`;
  6. `val` (`2025-05-04..2026-05-28`) mean `total_return > 0.0`.
- **`partial`** if mean `1× total_return > 0.0` AND `>= 2/3` phases positive (or `t_alpha >= 1.5`), failing at least one strict gate.
- **`fail`** otherwise (supports **survivorship / selection bias**!).

### Pre-Committed Attribution Classification (Report Headline)
- **`GENUINE_LARGE_CAP`**: `PIT_TOP60` `no_fund` retains `>= 60%` of `STATIC_CORE60` `no_fund` mean return AND `PIT_TOP60` `val > 0` AND `PIT_TOP60 > PIT_RANK61_200`.
- **`MIXED_PARTIAL`**: `PIT_TOP60` beats `PIT_RANK61_200` and stays positive (`1×`), but drops `> 40%` vs `STATIC_CORE60` (both liquidity effect and survivorship bias coexist).
- **`SURVIVORSHIP_MIRAGE`**: `PIT_TOP60` `no_fund` drops `< 40%` of `STATIC_CORE60` `no_fund` (or `<= 0%`) or `val <= 0` across most phases.

**Safety Boundary**: Read-only S1 research. Live trading configs (`data/data.db`) are **never** modified.
