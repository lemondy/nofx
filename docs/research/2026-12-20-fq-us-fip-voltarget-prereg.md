# Pre-Registration: Scheme 3 — Momentum Quality (FIP) + Continuous Portfolio Volatility Targeting (S1, 2013–2026H1)

- **Date**: 2026-12-20
- **Track & Planned K**: `fq_us` (planned `K = 55, 56, 57`, `K_increment = 3`, after Scheme 2b `K = 53, 54`)
- **Stage**: S1 Multi-Cycle Offline Screening (`scripts/backtest/nt_engine.py`, NautilusTrader 1.222.0 + QuantStats 0.0.86)
- **Inspiration**:
  - **Frog-in-the-Pan (FIP)** momentum quality — Da, Gurun & Warachka (2014), *Review of Financial Studies* (`ID = sign(PRET) * (%neg - %pos)` over the exact same `12-1m` window: smooth winners beat lottery/gap jumpers).
  - **Continuous Volatility Targeting** — Moreira & Muir (2017) & Carver (`pysystemtrade`): smooth causal gross scaling `clip(0.15 / realized_vol20, 0.25, 1.00)` replacing harsh binary `SMA210` whipsaws or tiered `drawdown_scale` lockouts.

---

## 1. Frozen Universe, Window, Costs & Baselines

- **Universe**: Low-survivorship `us_broad` (`541` S&P 500 stocks).
- **Primary Window**: `2013-01-02 .. 2026-06-08` (`3,378` NYSE trading days, `169` 20td rebalances).
- **Secondary Sub-Window**: `2018-01-02 .. 2026-06-08` (matches Scheme 1 primary decision window).
- **Holdout**: `2026-06-18+` strictly sealed and excluded.
- **Execution & Costs**: `scripts/backtest/nt_engine.py`, `next_open`, `commission = 0.0005`, `slippage = 0.0003`, `cash_rate = 0.0`, `long_stop_pct = 0.20` (for long-only arms), `±0.20` (for `LIVE_EXACT` / `LIVE_VOL10`).
- **Mandatory Live Baseline (`AGENTS.md`, 2026-12-19)**: `LIVE_EXACT` (`mom_ls_invvol_v1`, `0.50/0.50`, `±20%` stops, `drawdown_scale=True`).
- **Incremental Control Baseline**: `LONG100_UNGATED` (Scheme 1 top US equity arm, `1.00x` gross, `+20%` stop, `dd=False`).

---

## 2. Exact Strategy Arms (Zero Parameter Sweeps)

For each eligible stock on rebalance date `d` (matching `mom_s1.build_features` eligibility: valid `12-1m` return `[d-252 .. d-21]` and finite positive `vol30`):
- **Information Discreteness (`ID`)**: Computed strictly over daily returns `r` inside `[d-252 .. d-21]` (231 daily returns, matching the `12-1m` formation period):
  `ID = sign(mom_12_1) * (frac(r < 0) - frac(r > 0))` (lower `ID` = smoother, higher-quality trend).
- **Causal Continuous Vol Scale (`scale_vol15`)**: At rebalance date `d`, compute trailing 20-day annualized portfolio volatility of the **ungated reference sleeve** (`vol20 = std(r_ref[d-19..d]) * sqrt(252)`), using causal daily returns of the prior held target weights (on the first rebalance when no prior history exists, `scale = 1.0`). Apply `scale = clip(target_vol / vol20, 0.25, 1.00)` (strictly unlevered, zero shorting!).

### Primary Trials (`fq_us K = 55, 56, 57`)
1. **`LONG100_FIP_TOP50` (`K=55`)** — Matched-Count Momentum Quality Filter:
   - Take the top `30%` of eligible stocks by `mom_12_1` (`n_pool = max(n_q, ceil(0.30 * N_elig))`).
   - Within that pool, select the `n_q` stocks (`top 20%` total count = **exact same stock count** as `LONG100_UNGATED`!) with the **lowest `ID`** (smoothest path).
   - Weight via `quant_targets._capped_invvol(vol30, long_gross=1.00, cap=0.20)`, `long_stop=0.20`, `dd=False`.
2. **`LONG100_VOL15` (`K=56`)** — Continuous 15% Volatility Targeting on `LONG100`:
   - Exact `LONG100_UNGATED` stock selection and base weights, scaled at each rebalance by `scale_vol15 = clip(0.15 / vol20_ref, 0.25, 1.00)`.
   - `long_stop=0.20`, `dd=False`.
3. **`LONG100_FIP_VOL15` (`K=57`)** — Combined Momentum Quality + Continuous Vol-Target:
   - `LONG100_FIP_TOP50` base weights scaled at each rebalance by `scale_vol15 = clip(0.15 / vol20_ref_fip, 0.25, 1.00)`.
   - `long_stop=0.20`, `dd=False`.

### Explicit Non-K Diagnostics & Placebos (`N = 20`, `SEED = 20261221`)
1. `LIVE_VOL10`: Exact `LIVE_EXACT` signals (`0.50/0.50`, `±20%` stops, `dd=False`) scaled by continuous `clip(0.10 / vol20_live, 0.25, 1.00)` (tests whether continuous vol scaling fixes `LIVE_EXACT` without removing shorts!).
2. `LONG100_UNGATED`, `LIVE_EXACT`, `SPY_BH`.
3. **`random_fip_20` (20 draws)**: Randomly pick `n_q` stocks out of the exact same top-`30%` momentum pool (proves whether FIP beats random sub-selection among winners!).
4. **`random_volscale_20` (20 draws)**: Circularly shift the `scale_vol15` sequence across rebalances (proves whether vol-timing beats random cash drag!).

---

## 3. Causality & Four-Risk Check

1. **Future Data**: `ID` uses strictly `[d-252 .. d-21]`; `vol20` uses strictly daily returns through `d-1` (actually `close[d-20] .. close[d]`, lagged 1 day if `open[d+1]` fills — strictly `<= close[d]`).
2. **Survivorship Bias**: Low-survivorship `us_broad` (`541` S&P 500 stocks).
3. **Label Overlap**: Weekly clustered `z_week` over `~700` independent weeks.
4. **Multiple Testing**: Exactly 3 primary trials (`K = 55, 56, 57`), zero parameter tuning.

---

## 4. Frozen Pass / Fail Decision Rules

Relative to **both** `LIVE_EXACT` (online live baseline) AND `LONG100_UNGATED` (Scheme 1 equity baseline):
- **`screen_pass`** if ALL of:
  1. Beats `LIVE_EXACT`: `total_return`, `sharpe`, `calmar` all higher AND paired `z_week >= 1.65`;
  2. **Incremental upgrade over `LONG100_UNGATED`**: `sharpe >= LONG100_UNGATED.sharpe + 0.03` **OR** `calmar >= LONG100_UNGATED.calmar + 0.03`;
  3. Beats matched placebo (`placebo_p <= 0.10`: `random_fip_20` for `K=55`, `random_volscale_20` for `K=56`, minimum/both for `K=57` — specifically **both** `<= 0.10` or primary FIP/vol combo check);
  4. Positive return in `3/3` sub-periods (`2013–2017`, `2018–2021`, `2022–2026H1`).
- **`partial`** if beats `LIVE_EXACT` (`z_week >= 1.65`) AND improves `sharpe`, `calmar`, or `abs(max_drawdown)` vs `LONG100_UNGATED`, missing `+0.03` or `placebo_p <= 0.10`.
- **`fail`** otherwise.

**Safety Boundary**: Read-only S1 research. Live trading configs untouched.
