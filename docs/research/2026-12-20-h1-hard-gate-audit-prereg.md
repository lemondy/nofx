# Pre-Registration: H1 — QBX + Hard-to-Fool Absolute Gate Audit on Accepted Factors (S1, `holdout` Sealed)

- **Date**: 2026-12-20
- **Track & Planned K**: `fq_crypto` (`K = 50`, audit of `12` accepted crypto factors) and `fq_hk` (`K = 12`, audit of `3` accepted HK factors) — read-only diagnostic audit, **does not modify `evaluate.py` or live configs**.
- **Inspiration**:
  - `arXiv:2612.10760` (*Beyond the Final IC / QBX*, Dec 2026): unseen-stock rank IC check & comparison against zero-search simple pre-specified baselines.
  - `arXiv:2611.06607` (*Hard to Fool*, Nov 2026): absolute conjunction gates (`2×` transaction-cost survival, per-period stability, hash-chained append-only ledger).

---

## 1. Frozen Scope, Splits & Engine

- **Factors Audited**: ALL `status == "accepted"` factors currently in:
  - `data/factor_mining/crypto/zoo.json` (`12` factors, horizons `1` or `3`)
  - `data/factor_mining/hk/zoo.json` (`3` factors, horizon `5`)
- **Zero-Search Pre-Specified Baselines** (no tuning, evaluated on exact same `val` window):
  - `crypto` (`h=1` and `h=3`): `SIMPLE_VOL20 = -Std($ret, 20)` and `SIMPLE_REV20 = -Mean($ret, 20)`
  - `hk` (`h=5`): `SIMPLE_VOL20 = -Std($ret, 20)` and `SIMPLE_MOM20 = Mean($ret, 20)`
- **Splits**: Strictly `make_splits(panels.mask.index, h, panels.windows)` `train` and `val` segments only. **`holdout` is 100% sealed (`holdout_spent.jsonl` untouched).**
- **Portfolio Execution (`Gate 2`)**: `scripts/backtest/nt_engine.run_portfolio`, `execution="next_open"`, top/bottom `20%` equal-weight L/S (rebalanced every `h` bars, `gross = 1.0x`), `1×` cost (`commission=0.0005, slippage=0.0003`) vs **`2×` cost (`commission=0.0010, slippage=0.0006`)**.

---

## 2. Frozen Conjunction Gates (Hard Gate = ALL 4 Required)

1. **`G1_unseen_symbol`**: Deterministic alphabetical alternating `50/50` split (`Group A`, `Group B`). Both halves must have `val Rank IC > 0`, AND `min(IC_A, IC_B) / max(IC_A, IC_B) >= 0.25`.
2. **`G2_cost_2x`**: Inside `val`, NautilusTrader `2×` cost (`10bp` fee + `6bp` slippage per fill) L/S portfolio must achieve `total_return > 0` AND `sharpe > 0`.
3. **`G3_period_stability`**: `val` first half and second half Rank IC both `> 0`, AND `>= 75%` of calendar years across `train + val` (with `>= 30` IC observations) have positive Rank IC.
4. **`G4_beats_simple`**: Must beat at least one zero-search simple baseline (`SIMPLE_VOL20` or `SIMPLE_REV20`/`SIMPLE_MOM20`) of the **same horizon** on `val` `2×`-cost Sharpe OR `min(IC_A, IC_B)`.

### Verdict Per Factor
- **`hard_pass`**: passes `G1 ∧ G2 ∧ G3 ∧ G4`.
- **`fragile`**: passes `G1..G3` or fails only `G4`, or passes `G2` at `1×` but flips negative at `2×`.
- **`hard_fail`**: fails `G1` (unseen-symbol collapse) or `G2` (`2×` cost negative) or `G3` (unstable across periods).

---

## 3. Infrastructure Deliverable (Backwards-Compatible)

- Add `record_hash` / `prev_hash` chaining and `verify_chain(path)` to `scripts/backtest/evolution_ledger.py` **strictly on newly appended rows**, leaving all existing bytes of `data/evolution/ledger.jsonl` untouched.

**Safety Boundary**: Read-only audit + backwards-compatible ledger helper. Zero edits to `evaluate.py`, `run_nightly.sh`, or `data/data.db`.
