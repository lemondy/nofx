# Pre-Registration: Long/Short Candidate Selection & Construction Upgrade S1 Study (2026-12-08)

> Frozen BEFORE executing any backtest, computing any return, Sharpe, MaxDD, turnover, or placebo statistic for H1, H2, or H3. Parameters and verdict rules below are immutable once hashed (`PREREG_SHA256`).

## 1. Motivation & Non-Duplication Audit

A full codebase and ledger audit (`data/evolution/ledger.jsonl`, `docs/research/`) identified three untested, concrete structural gaps in `factor_quant` long/short portfolio construction that do **not** repeat any previously closed direction (`fq_crypto K=1..25`, `fq_us K=1..21`, `fq_hk K=1..3`):

1. **S1 vs Live Construction Mismatch (`H1`)**: `qlib_worker.py` validates US (`h=5`) and HK (`h=20`) `LinearModel` candidates with stateful `TopkDropout` turnover buffering, whereas `pipeline_lifecycle.py` builds live `quant_targets_candidate.json` via stateless top/bottom 20% re-selection (zero turnover damping).
2. **Symmetric vs Asymmetric Protective Stops on Qlib US (`H2`)**: Prior US momentum ablation (`2026-11-21-fq-us-stop-exit-s1-report.md`) observed strong long/short stop asymmetry (long stops suffered rebound whipsaw while short stops prevented squeeze tail losses), whereas Qlib `LinearModel h=5` has not yet been tested under identical entries with asymmetric `0%` long / `20%` short stops vs symmetric `20% / 20%` stops.
3. **Crypto Short-Leg Exclusion Without Backfill (`H3`)**: `quant_targets.py` (`ls_invvol_protected_v1`) excludes `ret7 >= P90` and `listing < 90d` shorts without backfilling, leaving fewer short seats than long seats (e.g., 8 shorts vs 12 longs) and drifting net directional exposure. Backfilling excluded short seats from the next-lowest eligible ranks subject to a conviction floor (`pct <= 0.35`) has never been tested.

Explicitly **excluded** (already closed in ledger): negative funding filter (`fq_crypto K=8`), stop cooldown (`K=16`), vol-adaptive stop (`2026-11-20` / `2026-11-21` ablations), Blitz residual momentum (`fq_us K=12`), correlation decrowding (`K=13`), size-tier splits (`fq_crypto K=10..14`, `fq_us K=9..11`), and GBDT/DEnsemble fusion (`fq_us K=19`, `fq_hk K=1`).

---

## 2. Frozen Hypotheses, Tracks & Exact Parameter Grids

Total primary trials pre-registered: **4** (`fq_us`: 2, `fq_hk`: 1, `fq_crypto`: 1), disclosed in full to `data/evolution/ledger.jsonl`.

### H1 — Stateful `TopkDropout` Turnover Buffer vs Stateless Top/Bottom 20% (`fq_us K=22`, `fq_hk K=4`)
- **Idea IDs**:
  - `fq_us` (`K=22`, `change_type="B"`): `fq-us-qlib-topk-dropout-v1`
  - `fq_hk` (`K=4`, `change_type="B"`): `fq-hk-qlib-topk-dropout-v1`
- **Signal**: Frozen `Qlib LinearModel(ridge)` (`include_fundamentals=False`, `us h=5` transferred from S&P 500 `us_broad` to cleaned Binance `bStock`; `hk h=20` transferred from 244 HKEX stocks to 13 Binance `HK_EQUITY` perpetuals) via `qlib_kernel.run_qlib_market`.
- **Baseline (`B_stateless`)**: Stateless cross-sectional top/bottom `leg_n = max(1, min(10, floor(0.2 * N)))` with 30d inverse-volatility weighting (`0.50` long / `0.50` short; `max_name_weight = 0.10` for US, adaptive `min(0.25, 0.50 / leg_n)` for HK 13-name subset).
- **Candidate (`C_topk_dropout`)**: Stateful `TopkDropout` (`us`: `topk=10, n_drop=3`; `hk`: `topk=3, n_drop=1` on the 13-name tradable pool) with identical 30d inverse-volatility weighting (`0.50` long / `0.50` short, same `max_name_weight` rule). Single factor varied: stateful dropout buffer vs stateless re-selection.
- **Random Control**: `N = 20` matched random-replacement placebos per market (`SEED = 20261208`), performing the exact same number of replacements per rebalance date from remaining eligible names on the same side.
- **Data Split**: Strictly `panel.make_splits` `val` window (`train=756`, `val=252`, purge `h + 2`, `holdout` strictly **SEALED** and untouched).

### H2 — Asymmetric L/S Protective Stops on US Qlib `LinearModel h=5` (`fq_us K=23`)
- **Idea ID**: `fq-us-qlib-asym-stop-v1` (`change_type="C"`)
- **Entries**: Identical US Qlib `LinearModel h=5` `TopkDropout(10, 3)` invvol target weights (`same entries` control).
- **Baseline (`B_sym_stop`)**: Native NautilusTrader `PortfolioRiskOverlay(long_stop_pct=0.20, short_stop_pct=0.20, vol_adaptive_stop=False, rolling_exit=False, drawdown_scale=False)`.
- **Candidate (`C_asym_stop`)**: Native `PortfolioRiskOverlay(long_stop_pct=0.0, short_stop_pct=0.20, vol_adaptive_stop=False, rolling_exit=False, drawdown_scale=False)` — removes long whipsaw stop while keeping 20% short squeeze stop.
- **Diagnostic Comparator (non-primary)**: Unstopped `0% / 0%` (`no_stop`) on the exact same entries to isolate whether short-side 20% stop adds or subtracts tail protection.
- **Data Split**: Same `val` window (`holdout` **SEALED**).

### H3 — Crypto Short-Leg Exclusion Sequential Backfill with Conviction Floor (`fq_crypto K=26`)
- **Idea ID**: `fq-crypto-short-backfill-v1` (`change_type="B"`)
- **Signal**: Frozen `data/factor_mining/crypto/ensemble.json` + `zoo.json` `h=3` cross-sectional ensemble on core 100-coin top-60 dollar volume universe (`min_history=60`).
- **Baseline (`B_crypto_nobackfill`)**: Current `ls_invvol_protected_v1` — top/bottom 20% (`leg_n = floor(0.2 * N)`), short leg excludes `ret7 >= P90` and `listing < 90d` **without backfill**, `_capped_invvol` (`0.50/-0.50`, cap `0.10`), symmetric `20%/20%` stops (`vol_adaptive_stop=False, rolling_exit=False, drawdown_scale=False`), real historical funding carry via `nt_engine.CarryConfig`.
- **Candidate (`C_crypto_backfill`)**: Identical longs, identical exclusions, changing **only** short-leg backfill: when exclusions remove `m` shorts, backfill sequentially from next-lowest eligible ranks passing `ret7 < P90`, `listing >= 90d`, and conviction floor `pct <= 0.35`, restoring balanced short count and weighting with the same `_capped_invvol` (`0.50`, cap `0.10`).
- **Random Control**: `N = 20` matched random-backfill placebos (`SEED = 20261208`), backfilling the exact same number `m` of short seats uniformly at random from non-long, non-excluded eligible coins.
- **Data Splits**: Frozen `VAL = ("2025-06-07", "2026-06-01")` and `HOLDOUT = ("2026-06-07", "2026-12-03")` (matching `fq_crypto_arith_decoupled_s1_study.py`).

---

## 3. Execution Engine, Cost Assumptions & Bias Disclosures

- **Backtest Engine**: Exclusively `scripts/backtest/nt_engine.py` (`NautilusTrader 1.222.0` + `QuantStats 0.0.86`, `execution="next_open"`, `initial_capital=100_000.0`). Zero custom simulators or hand-rolled Sharpe/MaxDD formulas.
- **Costs**: `commission = 0.0005` (5 bps/side), `slippage = 0.0003` (3 bps/side), plus historical funding carry on `fq_crypto` (`nt_engine.CarryConfig`).
- **Known Biases**:
  - `us` (`bStock` + S&P 500) and `hk` (244 HKEX / 13 Binance perps) daily bars carry constituent survivorship bias;
  - `fq_crypto` `VAL` and `HOLDOUT` windows have already been examined in `K=1..25` (multiple testing cumulative `K=26` is explicitly disclosed in `ledger.jsonl`).
  - `fq_us` and `fq_hk` `holdout` windows remain **strictly sealed** and untouched in this study.

---

## 4. Pre-Registered Verdict Rules

Evaluated per hypothesis on the primary out-of-sample `VAL` window (plus `HOLDOUT` confirmation for `H3`):

1. **`screen_pass`**:
   - Paired daily excess return `Δ(candidate - baseline) > 0` with week-clustered `z_week >= 1.65`;
   - `net_sharpe(candidate) > net_sharpe(baseline)` and `max_drawdown(candidate) <= 0.25` (or improves over baseline if baseline > 0.25);
   - Where random controls apply (`H1`, `H3`), candidate beats `>= 90%` (`placebo_p <= 0.10`) of matched random controls;
   - For `H3` (`fq_crypto`), `HOLDOUT` paired daily delta `>= 0` as well.
2. **`partial`**:
   - Positive `Δ(candidate - baseline) > 0` AND (`net_sharpe(candidate) > net_sharpe(baseline)` or lower turnover/MaxDD), but fails `z_week >= 1.65`, random control threshold, or `HOLDOUT` confirmation.
3. **`fail`**:
   - `Δ <= 0` or `net_sharpe(candidate) <= net_sharpe(baseline)` (or for `H3`, collapses on `HOLDOUT`).

Regardless of outcome, all results (including failures) will be recorded verbatim in `docs/research/2026-12-08-ls-selection-upgrade-report.md`, `data/evolution/ledger.jsonl`, `web/src/constants/researchLog.ts`, and `docs/research/quant-research-log.html`. Formal live trading configs in `data/data.db` remain untouched.
