# Pre-Registration: `fq_us` Single-Position Stop-Loss & Exit Switch Study (S1, K=14..15)

- **Date**: 2026-11-21
- **Track**: `fq_us`
- **Change Type**: `C` (Exit / Stop-Loss Rule)
- **Planned Ledger K**:
  - `K = 14`: `H1` (`fq-us-nostop-v1`) — Disable single-position protective stop (`long_stop_pct = 0.0`, `short_stop_pct = 0.0`), relying on 20-trading-day scheduled rebalance and portfolio-level risk breakers.
  - `K = 15`: `H2` (`fq-us-widestop30-v1`) — Widen single-position protective stop from `±20%` to `±30%` (`long_stop_pct = 0.30`, `short_stop_pct = 0.30`).
  - Prior `fq_us` ledger contains `K = 1..13` (`next_k = 14`, verified via `evolution_ledger.next_k`).
- **Status**: **FROZEN** before running any backtest or inspecting any candidate return, Sharpe, drawdown, stop count, or placebo statistic on `D3`, `D2`, or `D1`.
- **Engine**: `scripts/backtest/nt_engine.py` (**NautilusTrader 1.222.0** + **QuantStats 0.0.86**) with `CarryConfig(market="us", us_short_borrow_annual=0.005, us_margin_finance_annual=0.05)` and native `PortfolioRiskOverlay` (`STOP_MARKET` protective stops).

---

## 1. Motivation & Mechanism Hypothesis

The live US Factor Quant paper traders (`mom_ls_invvol_v1` baseline and `B_volscale` S2 arm) currently enforce a fixed single-position protective stop of `±20%` (`long_stop_pct = 0.20`, `short_stop_pct = 0.20`, `vol_adaptive_stop = False`, `rolling_exit = False`, `drawdown_scale = False`) over a 20-trading-day (28-calendar-day) holding horizon.

Two competing economic mechanisms govern single-position stops in 12-1 cross-sectional equity momentum:

1. **Whipsaw / Volatility Stop-Out Cost (favoring `H1` no-stop or `H2` wider ±30% stop)**:
   - Momentum portfolios disproportionately hold high-beta / high-volatility winners and volatile turnaround shorts. Over a 20-trading-day holding period (`~1 month`), an idiosyncratic `20%` intraday excursion (e.g., around earnings or macro spikes) can trigger a `STOP_MARKET` exit at an adverse local extreme, locking in losses, paying extra round-trip commission, and leaving freed capital idle in cash until the next 20-day rebalance while the position mean-reverts or resumes its trend.
   - Prior historical US momentum studies (`fq_us_momentum_study`, `fq_us_volscale_study`, `fq_us_resmom_decrowd_study`) were all backtested **without** single-position stops (`0%` stop), so the `±20%` live default was inherited without formal S1 verification on US equities.
2. **Short-Squeeze / Single-Name Tail Protection (favoring `B_S20` or `H2` ±30% stop)**:
   - On the short leg (and during momentum crashes such as 2008–2009 GFC), unbounded losses on single-name squeezes can compound sharply over 20 trading days. A wider `±30%` stop (`H2`) may preserve catastrophic tail protection while avoiding routine `20%` volatility whipsaws; removing stops entirely (`H1`) maximizes whipsaw elimination at the cost of tail exposure.

---

## 2. Frozen Datasets, Execution Clock & Cost Model

All three datasets reuse the exact frozen snapshots and SHA-256 guards from `scripts/backtest/fq_us_volscale_study.py` (strictly read-only, zero network calls):

- **Primary S1 Dataset — `D3` (S&P 500 Broad, 498 stocks, `2012-11..2026-10`)**:
  - `data/factor_mining/us_broad/daily` (`EXPECTED_SHA256 = 2e621c842446cb82ddb1f6dd8744b333bacd8817f0e6ef4ff39543a8f9fc4814`)
  - Benchmark: `data/factor_mining/us_broad/benchmark/SPY.json`
  - Constituents: `data/factor_mining/us_broad/constituents_20261105.json`
  - Chronologically split into `Half 1` (`0 .. P//2 - 1`) and `Half 2` (`P//2 .. P - 1`) across the complete 20-trading-day rebalance periods (`P = 175`).
- **Secondary Deployability Dataset — `D2` (`bStock 90`, `2021-11..2026-10`, actual deployable universe)**:
  - `data/factor_mining/us_momentum/snapshot_20261105/daily` (`EXPECTED_SHA256 = 5bd711af9dbeef6d2131005aea89a5fc65897e3d47485145bd3868448d3e8042`)
  - `P = 62` complete 20-trading-day rebalance periods.
- **Crash Stress Dataset — `D1` (S&P 500 2006–2011 GFC Momentum Crash)**:
  - `data/factor_mining/us_stress/daily` (`EXPECTED_SHA256 = 46ec51b880a7a8cc724c71be3650f19e6d4e1880e3c05fc0710c4bfdef44a256`)
  - Evaluates crisis-period tail behavior (2008–2009 momentum crash).

### Unified NautilusTrader Execution & Cost Model
- **Engine**: `nt_engine.PortfolioEngineSession` (`NautilusTrader 1.222.0`, `AccountType.MARGIN`, `OmsType.NETTING`, `BookType.L1_MBP`, `bar_execution=True`, `reject_stop_orders=False`).
- **Execution Mode — `execution = "next_open"` (Explicitly Documented Technical Requirement)**:
  - Static inspection and synthetic verification of `scripts/backtest/nt_engine.py` confirmed that `PortfolioRiskOverlay` (`STOP_MARKET` arming via `_on_sync_stops`, `vol_adaptive_stop` Chandelier trailing ratchets, and `rolling_exit`) is only wired into the `execution = "next_open"` path (`execution = "close"` never invokes `_on_sync_stops` and produces `stop_loss_count == 0`).
  - Under `execution = "next_open"`, rebalance signals generated from day `d_p` close fill at day `d_p + 1` open (`open[d_p + 1]`), protective `STOP_MARKET` orders arm immediately at `d_p + 1` open (`+2ns`), and native OHLC bar execution triggers stops intraday from `d_p + 1` through `d_{p+1}`. This also matches live US `factor_quant` execution (post-close `quant_targets.json` generation -> next-session open execution + intraday protective stops) with zero same-bar lookahead.
  - Complete rebalance period `p` return is measured from closing equity on `d_p` (just prior to `d_p + 1` open rebalance) to closing equity on `d_{p+1}` (just prior to `d_{p+1} + 1` open rebalance): $R_p = E(d_{p+1}) / E(d_p) - 1$. Thus each interval `(d_p, d_{p+1}]` cleanly encapsulates 100% of the fills, commissions, carry, and intraday stops of decision `d_p`.
- **Costs & Carry**:
  - `initial_capital = 100_000.0`
  - `commission = 0.0010` (10 bp one-way per fill, midpoint of 13 bp long / 7 bp short)
  - `slippage = 0.0`
  - `carry = CarryConfig(market="us", us_short_borrow_annual=0.005, us_margin_finance_annual=0.05)`
  - Annualization: `periods_per_year = 252`, `rf = 0.0`.
- **Base Signal & Target Construction (`B_base`, `mom_ls_invvol_v1`)**:
  - Identical to `fq_us_momentum_study.py` & `fq_us_resmom_decrowd_study.py`: `close[t-21] / close[t-252] - 1`, eligibility (`>= 253` bars, `close >= $5`, 20d median dollar volume `>= $10M`, finite `vol30 > 0`, `>= 15` eligible names), top/bottom `floor(0.2 * N)` legs, `_capped_invvol(vol30, gross=0.5, cap=0.10)` per leg (`1.0` total gross), 20-trading-day rebalance schedule.

---

## 3. Baseline (`B_S20`) and Pre-Registered S1 Candidates (`H1` K=14, `H2` K=15)

All three arms use the exact same `B_base` (`mom_ls_invvol_v1`) target weights and rebalance schedule; **only** the single-position protective stop threshold in `PortfolioRiskOverlay` changes:

1. **Baseline `B_S20`**:
   - `PortfolioRiskOverlay(long_stop_pct=0.20, short_stop_pct=0.20, vol_adaptive_stop=False, rolling_exit=False, drawdown_scale=False)`
   - Matches the current live US paper strategy default.
2. **Candidate `H1` (`fq-us-nostop-v1`, `K = 14`)**:
   - `risk_overlay = None` (equivalently `long_stop_pct=0.0, short_stop_pct=0.0`, pure 20-trading-day rebalance exit).
3. **Candidate `H2` (`fq-us-widestop30-v1`, `K = 15`)**:
   - `PortfolioRiskOverlay(long_stop_pct=0.30, short_stop_pct=0.30, vol_adaptive_stop=False, rolling_exit=False, drawdown_scale=False)`.

---

## 4. Matched-Exit-Rate Random Stop Control (Placebo Design)

Because `H1` removes all single-position stops and `H2` reduces stop frequency relative to `B_S20`, a raw positive return delta could merely reflect higher average invested gross exposure or lower stop-induced turnover rather than real stop-loss whipsaw avoidance. We pre-register an exact **matched-exit-rate random stop placebo**, executed 100% natively through `nt_engine.PortfolioEngineSession`:

- Extract every actual `stop_loss` fill from `B_S20` (yielding exact per-period, per-leg stop counts `(m_{p,L}, m_{p,S})` and exit dates) and from `H2_S30` (yielding exact `(k_{p,L}, k_{p,S})` and exit dates).
- For each Monte Carlo draw `b` (using deterministic `numpy.random.default_rng(SEED + b)`):
  1. **`B_rand20^(b)`**: For each period `p` and leg (`long`/`short`), randomly sample `m_{p,leg}` distinct held stocks in that leg without replacement and force-exit them on `B_S20`'s exact stop exit dates (via `PortfolioRiskOverlay(rolling_exit=True, daily_excluded=..., daily_pct={all: 0.50}, daily_targets={"__DUMMY__": 0.0})`, which liquidates ONLY the selected symbols at next-day open and leaves freed cash uninvested until the next 20d rebalance, identical to a stop-loss exit; any rare Day-1 stop occurring on the entry open day itself maps to the earliest intermediate bar `d_p + 1` close -> `d_p + 2` open). Note that this native `rolling_exit` mechanism incurs a tiny `~0.05 bp` per stop-day overnight-mark weight-drift trade on surviving positions, which makes `R(B_rand20)` slightly lower and thus `Δ_placebo` slightly **higher** (strictly conservative against `H1` and `H2`).
  2. **`B_rand30^(b)`**: Paired/nested random stop schedule matching `H2_S30`'s exact per-period leg counts `(k_{p,L}, k_{p,S})` and exit dates (subsampling from `B_rand20^(b)`'s selected names whenever `k_{p,leg} <= m_{p,leg}` to maximize variance reduction; if `k_{p,leg} > m_{p,leg}` in a path-dependent period, supplementing from remaining held names in that leg).
  3. Compute paired period-return placebo deltas:
     $$\Delta_{\text{placebo}}^{(b)}(H1) = \overline{R(H1) - R(B_{\text{rand20}}^{(b)})}, \qquad \Delta_{\text{placebo}}^{(b)}(H2) = \overline{R(B_{\text{rand30}}^{(b)}) - R(B_{\text{rand20}}^{(b)})}$$
  4. Compare against observed deltas $\Delta_{\text{obs}}(H1) = \overline{R(H1) - R(B_{S20})}$ and $\Delta_{\text{obs}}(H2) = \overline{R(H2) - R(B_{S20})}$:
     $$\text{placebo\_pct}(C) = \frac{1}{N_{\text{placebo}}} \sum_{b=1}^{N_{\text{placebo}}} \mathbb{1}\!\left[\Delta_{\text{placebo}}^{(b)}(C) < \Delta_{\text{obs}}(C)\right]$$
- **Interpretation**: `placebo_pct >= 0.90` proves that removing (`H1`) or widening (`H2`) `B_S20`'s real `±20%` stops generates significantly MORE incremental return than removing the exact same number of random forced exits on the same days (i.e., real `±20%` stops suffer genuine adverse-selection / whipsaw damage beyond mere exposure/commission drag).
- **Pre-Registered Exact Sample Sizes & Seeds** (zero post-hoc adjustment):
  - **Primary `D3` Placebo**: `N_D3 = 40` paired draws (`SEED_D3 = 20261121`, resolution `2.5%`, exact 90th percentile = `36 / 40 = 0.9000`).
  - **Secondary `D2` Placebo**: `N_D2 = 100` paired draws (`SEED_D2 = 20261122`, resolution `1.0%`, exact 90th percentile = `90 / 100 = 0.9000`).

---

## 5. Primary S1 Gate & Decision Rule

Evaluated independently for `H1 (K=14)` and `H2 (K=15)`:

- **Primary Metric on `D3` (S&P 500 498, 175 rebalance periods)**:
  - Paired period return delta $\Delta_p = R_{\text{cand}, p} - R_{B_{S20}, p}$, sample mean $\bar{\Delta}$, standard error $\text{SE} = \text{sd}(\Delta)/\sqrt{P}$, $z = \bar{\Delta} / \text{SE}$, and chronological half means $\bar{\Delta}_{\text{Half1}}$, $\bar{\Delta}_{\text{Half2}}$.
  - S1 Bonferroni-like threshold from `incremental_filter.z_threshold(K)`:
    - `z_14 = 2.9137` (`H1`)
    - `z_15 = 2.9352` (`H2`)
- **Secondary Deployability Gate on `D2` (`bStock 90`, 62 periods)**:
  - Candidate must NOT catastrophically degrade on the actual deployable universe:
    - `D2 mean_delta_bps >= -20.0` (mean 20d period delta at least `-20 bps`), AND
    - `D2 MaxDD` not worse than `B_S20` by more than `10.0 pp` (`mdd_cand >= mdd_base - 0.10`, where `mdd <= 0`).
- **Strict Ledger Verdict Rule (in exact first-match order)**:
  1. If on `D3`: `z < 1.0` OR `Δ_half1 <= 0` OR `Δ_half2 <= 0` -> **`fail`**.
  2. Else if on `D3`: `placebo_pct < 0.90` (with `N_D3 = 40`) -> **`fewer_trades`** (gain is not distinguishable from exposure/turnover reduction of random exit removal).
  3. Else if `D2` deployability gate fails (`D2 mean_delta_bps < -20.0` OR `mdd_cand < mdd_base - 0.10`) -> **`fail`** (deployability veto).
  4. Else if on `D3`: `z >= z_K` -> **`strong`**.
  5. Else (`1.0 <= z < z_K`) -> **`screen_pass`**.

---

## 6. Non-K Descriptive Diagnostics (Reported Only, Zero Ledger K Consumed)

To map the full stop-loss and exit-switch response surface and verify interaction with the frozen S2 candidate (`B_volscale`), the study also reports three explicitly **non-K** diagnostic blocks across `D3`, `D2`, and `D1`:

1. **Stop-Loss Threshold Sweep on `B_base`**:
   - `S15 (15%)`, `B_S20 (20%, baseline)`, `S25 (25%)`, `H2_S30 (30%, K=15)`, `H1_S0 (0% no stop, K=14)`, `S_short30_only (long=0%, short=30%)`.
2. **Exit Switch Ablation on `B_base`** (exact Go parity with `horizon = 28`, causal `vol30`, causal `atr14`, and daily `pct` / `daily_targets` from `mom_ls_invvol_v1`):
   - `B_S20 + vol_adaptive_stop` (`long_stop_pct=0.20, short_stop_pct=0.20, vol_adaptive_stop=True, horizon=28`)
   - `B_S20 + rolling_exit` (`long_stop_pct=0.20, short_stop_pct=0.20, rolling_exit=True, horizon=28`)
   - `H1_S0 + rolling_exit` (`long_stop_pct=0.0, short_stop_pct=0.0, rolling_exit=True, horizon=28`)
3. **Cross-Check on Frozen S2 Candidate `B_volscale`**:
   - `B_volscale + S20`, `B_volscale + S30`, `B_volscale + S0 (no stop)`, `B_volscale + S_short30_only`.
4. **Stop-Loss Event Anatomy**:
   - Long vs. short stop counts, stop rate per period, and average post-stop return from stop-fill price to the end of the 20-day holding period (measuring whether stopped positions actually rebounded or continued losing).

---

## 7. Known Biases & Governance Commitments

- **Survivorship bias**: `D3` (current S&P 500 constituents) and `D2` (`bStock 90`) reflect current survivorship; however, all primary tests are paired (`cand - B_S20`) on the exact same universe and rebalance schedule, canceling first-order level survivorship. Note that survivorship can slightly overstate post-stop rebounds on delisted/distressed names, which is why `D1` (2006–2011 GFC stress) and asymmetric `short_only` diagnostics are explicitly inspected.
- **Already-inspected data**: `D1`, `D2`, `D3` were previously inspected in `fq_us` studies `K = 1..13`. S1 passage only qualifies a change for S2 prospective online pairing and does NOT authorize direct live configuration changes without explicit user approval.
- **Ledger disclosure**: Both `K = 14` (`H1`) and `K = 15` (`H2`) will be appended to `data/evolution/ledger.jsonl` via `scripts/backtest/evolution_ledger.append_event` regardless of pass or fail.
