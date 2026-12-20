# Pre-Registration: Crypto `B_cs_ls` Weekend De-Risking / Flat Gate S1 Study (2026-12-12)

> Frozen BEFORE computing any return, Sharpe, MaxDD, `PRE_VAL` weekend breakdown, or placebo statistic for H1 or H2. Once hashed (`PREREG_SHA256`), parameters and verdict criteria are immutable.

## 1. Motivation & Leakage Disclosure

In diagnostic `D1` of the prior study (`docs/research/2026-12-12-crypto-multi-engine-weekend-report.md`), the crypto cross-sectional long/short baseline (`B_cs_ls`, `ls_invvol_protected_v1`, `h=3`) exhibited concentrated weekend underperformance:
- `VAL` (`2025-05-30..2026-05-24`): Weekday `-9.78 bps/d` (`SR -1.400`) vs Weekend `-16.05 bps/d` (`SR -1.838`);
- `HOLDOUT` (`2026-05-30..2026-11-17`): Weekday `+12.25 bps/d` (`+14.97%`, `SR +1.546`) vs Weekend `-22.16 bps/d` (`-10.49%`, `SR -2.412`).

**Anti-Leakage & Anti-"Trading-Less" Design**:
1. Because `D1` already inspected `2025-05-30..2026-11-17`, we explicitly test across **three disjoint periods**:
   - **`PRE_VAL` (`2022-05-31 .. 2025-05-24`, ~3y / 1,090 days)**: True **out-of-discovery** multi-year window never checked in `D1`;
   - **`VAL` (`2025-05-30 .. 2026-05-24`, 360 days)**: Standard primary `fq_crypto` S1 validation window;
   - **`HOLDOUT` (`2026-05-30 .. 2026-12-09`, ~6.3m)**: Confirmation window (extended with uninspected Nov 18–Dec 09 bars; explicitly marked as partly overlapping `D1`).
2. Per `INCREMENTAL_EVAL_DESIGN_2026-11-03.md`, reducing exposure by `2/7` (~28.6%) mechanically shrinks losses on a negative-drift baseline ("fewer trades / lower leverage"). Therefore, we include **20 matched 2-day/week exposure-reduction placebos** on `VAL` (containing ALL **6** shifted non-weekend 2-consecutive-day windows plus **14** random 2-days/week schedules), each paying identical weekly close/reopen turnover and holding the identical `2/7` cash fraction.
3. All backtests execute strictly on **active** `data/factor_mining/crypto/ensemble.json` + `zoo.json` `h=3` factors (`ls_invvol_protected_v1`) via `scripts/backtest/nt_engine.py` (`NautilusTrader 1.222.0` + `QuantStats 0.0.86`, `1d`, `execution="next_open"`, `5bp` commission, `3bp` slippage, `CarryConfig`, `20%/20%` stops).

---

## 2. Exact Execution Semantics & Frozen Hypotheses

Total primary trials pre-registered: **2** (`fq_crypto`, `change_type="C"`), appended sequentially to `data/evolution/ledger.jsonl`.

### Causal `next_open` Calendar Alignment
Verified in `scripts/backtest/nt_engine.py`:
- Target weights dated Friday (`d.weekday() == 4`, emitted after `Fri 23:59:58 UTC` close) execute at **Saturday `00:00 UTC` open** and hold Saturday (`00:00..23:59 UTC`).
- Target weights dated Saturday (`d.weekday() == 5`) execute at **Sunday `00:00 UTC` open** and hold Sunday (`00:00..23:59 UTC`).
- Target weights dated Sunday (`d.weekday() == 6`) execute at **Monday `00:00 UTC` open** and restore weekday exposure.

### Baseline (`B_cs_ls`)
- Rebalance every 3 calendar days (`dates[::3]`) using `build_crypto_backfill_targets(..., backfill=False)` (`top/bottom 20%`, short exclusions `ret7 >= P90` & `listing < 90d`, `0.50/-0.50` capped `0.10`, `30d` inv-vol).
- Diagnostic comparator `B_static_5_7`: identical weights scaled permanently by `5/7 = 0.714286` (same average gross as H1 without calendar selectivity).

### H1 (`fq-crypto-weekend-flat-v1`, Priority 1) — Strict Weekend 0% Flat Gate (`weekend_scale = 0.0`)
- Maintain causal `latest_signal_weights` updated on every `::3` rebalance day `d`.
- On **Mon–Thu (`weekday in {0,1,2,3}`)**: rebalance strictly on `::3` days using `1.0 * latest_signal_weights`.
- On **Fri close (`weekday == 4`)**: submit `{sym: 0.0}` (flattens at `Sat 00:00 UTC` open).
- On **Sat close (`weekday == 5`)**: remain `{sym: 0.0}` (even if `Sat` falls on `::3`).
- On **Sun close (`weekday == 6`)**: submit `1.0 * latest_signal_weights(<= Sun)` (re-enters at `Mon 00:00 UTC` open).

### H2 (`fq-crypto-weekend-half-v1`, Priority 2) — Weekend 50% De-Risking Gate (`weekend_scale = 0.50`)
- Identical causal calendar gate with `weekend_scale = 0.50`:
  - `Fri close` submits `0.50 * latest_signal_weights`;
  - `Sat close` updates to `0.50 * latest_signal_weights` ONLY if `Sat` is a `::3` day (otherwise keeps Friday's `0.50x` target without extra churn);
  - `Sun close` restores `1.0 * latest_signal_weights(<= Sun)`.

---

## 3. Matched Placebos (`N = 20`) & Pre-Registered Verdict Rules

- **Matched Placebos (`N = 20`) on `VAL`**:
  - Draws `0..5`: all **6** deterministic non-weekend 2-consecutive-day windows `{(Sun,Mon), (Mon,Tue), (Tue,Wed), (Wed,Thu), (Thu,Fri), (Fri,Sat)}` using exact same gating & scaling mechanics as `H1`/`H2`.
  - Draws `6..19`: **14** seeded (`SEED = 20261212`) per-ISO-week random 2-day selections scaled identically (`0.0` for H1, `0.5` for H2).
- **Pre-Registered Verdicts**:
  1. **`screen_pass`**:
     - `VAL`: `paired_val.mean_diff_bps > 0` with `paired_val.z_week >= 1.65`, AND `cand_val.sharpe > base_val.sharpe`;
     - **Placebo specificity**: `placebo_p <= 0.10` on `VAL` (beating `>= 18/20` matched `2/7` de-risking schedules);
     - **Cross-period robustness**: `cand_preval.sharpe > base_preval.sharpe` AND `paired_preval.mean_diff_bps >= 0`, AND `paired_ho.mean_diff_bps >= 0`.
  2. **`partial`**:
     - Improves net Sharpe over `B_cs_ls` on at least 2 of 3 splits (`PRE_VAL`, `VAL`, `HOLDOUT`) OR beats `B_cs_ls` on `VAL` with `placebo_p <= 0.25`, while missing `z_week >= 1.65`, `placebo_p <= 0.10`, or `PRE_VAL` improvement.
  3. **`fail`**:
     - Degrades `VAL` Sharpe OR `placebo_p > 0.50` (indistinguishable from trading less `2/7` of the week) OR fails in `PRE_VAL` without compensatory placebo specificity.
