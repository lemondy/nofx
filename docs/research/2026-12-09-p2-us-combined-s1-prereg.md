# Pre-Registration: US Qlib Overnight/Intraday + Convex MVO Combined S1 Verification (2026-12-09)

> Frozen BEFORE executing the combined backtest. Parameters and verdict rules below are immutable once hashed (`PREREG_SHA256`).

## 1. Motivation & Context

- **P0 (`fq_us K=27`, `fq-us-convex-mvo-v1`)**: Adding Beta-neutral L1-turnover Convex MVO (`cvxpy/SLSQP`, `lambda_risk=1.0`, `gamma_turn=0.25`, `beta_limit=0.05`) on unchanged `Alpha158 LinearModel` scores lifted US NautilusTrader `val` return from `+7.90%` (`SR 0.5284`, turnover `0.7756`) to `+25.53%` (`SR 0.9918`, turnover `0.1015`, `-87%` churn), graded `partial` (`z_week = +0.98`, `placebo_p = 0.1905`).
- **P1 (`fq_us K=28`, `qlib-us-overnight-intraday-v1`)**: Adding `18` causal Overnight vs Intraday features (`Alpha158 -> 176f`) improved `val_neutral RankIC` (`0.01819 -> 0.02042`), `val_tradable RankIC` (`0.03667 -> 0.04516`), and lifted US NautilusTrader `val` return from `+7.90%` (`SR 0.5284`) to `+41.82%` (`SR 1.1632`, `+12.48 bps/d`, `z_week = +1.52`, `placebo_p = 0.0476 <= 0.05`), graded `partial` (marginally shy of `z_week >= 1.65`).

Both orthogonal improvements target different layers (`Alpha signal` vs `Portfolio construction`). This pre-registered trial tests their **exact fixed-parameter combination (`176f Overnight/Intraday + Convex MVO`)** with zero parameter re-tuning against the current production US Qlib baseline (`158f Alpha158 + Stateless InvVol`).

---

## 2. Frozen Specification (`fq_us K=29`)

- **Idea ID**: `fq-us-qlib-onid-mvo-v1` (`track="fq_us"`, `change_type="B"`)
- **Baseline (`B_prod_us`)**: `LinearModel(ridge, h=5, broad_to_tradable, 158f Alpha158)` + stateless Top/Bottom 20% `invvol` + H2 asymmetric stops (`0% long / 20% short`).
- **Candidate (`C_onid_mvo`)**: `LinearModel(ridge, h=5, broad_to_tradable, 176f Alpha158 + Overnight/Intraday)` + `convex_mvo.solve_convex_ls_weights` (`LAMBDA_RISK=1.0`, `GAMMA_TURN=0.25`, `BETA_LIMIT=0.05`, `MIN_WEIGHT_PRUNE=0.002`) + identical H2 asymmetric stops (`0% / 20%`).
- **Non-Primary Diagnostic**: Also report `C_onid_invvol` (`176f + Stateless InvVol`) alongside `C_onid_mvo` so we observe whether `MVO` adds or dilutes alpha on top of the `176f` signal before selecting what ships to `paper_validation`.
- **Random Control**: `N = 20` matched random-score placebos (`SEED = 20261209`) passed through the exact same `Convex MVO` optimizer and H2 stops.
- **Split & Engine**: Strictly `panel.make_splits` `val` window (`2025-06-06` to `2026-05-28`, `holdout` strictly **SEALED**); `nt_engine.py` (`NautilusTrader 1.222.0 + QuantStats 0.0.86`, `next_open`, `5 bps` commission + `3 bps` slippage).

---

## 3. Pre-Registered Verdict Rules (`fq_us K=29`)

1. **`screen_pass`**:
   - `val_neutral RankIC > baseline` AND `val_tradable RankIC > baseline`;
   - Paired daily excess return `Δ(C_onid_mvo - B_prod_us) > 0` with `z_week >= 1.65`;
   - `net_sharpe(C_onid_mvo) > net_sharpe(B_prod_us)` and `abs(max_drawdown) <= 0.25`;
   - `placebo_p <= 0.10`.
2. **`partial`**:
   - Positive `Δ > 0` and `net_sharpe(C_onid_mvo) > net_sharpe(B_prod_us)` (with positive RankIC gain), failing `z_week >= 1.65` or `placebo_p <= 0.10`.
3. **`fail`**:
   - Otherwise.

Results will be appended to `data/evolution/ledger.jsonl` and documented in `docs/research/2026-12-09-p2-us-combined-s1-report.md`, `web/src/constants/researchLog.ts`, and `docs/research/quant-research-log.html`. Formal live trading configs remain untouched.
