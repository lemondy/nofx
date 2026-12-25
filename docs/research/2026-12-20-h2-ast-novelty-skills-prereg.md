# Pre-Registration: H2 — AlphaAgent AST Structural Novelty Pre-Filter & Train-Only `alpha-skills` (S1 Offline Replay)

- **Date**: 2026-12-20
- **Track & Planned K**: `fq_crypto` (`K = 51`, zero-token AST pre-filter replay on `24,879` real `zoo.json` factors) and `fq_hk` (`K = 13`, replay on `894` real `zoo.json` factors).
- **Inspiration**:
  - `arXiv:2502.16789` (*AlphaAgent*, KDD 2025): AST structural similarity regularization to eliminate near-duplicate factor rewrites before spending evaluation compute.
  - `arXiv:2612.10760` (*Beyond the Final IC / QBX*, Dec 2026): process efficiency benchmarking (CPU / evaluation calls saved per distinct signal).
  - `arXiv:2612.23219` (*CoCo-Alpha*, Dec 2026) & `arXiv:2602.07085` (*QuantaAlpha*): lightweight, GPU-free train-only `alpha-skills` distillation built strictly on `feedback.py`'s information firewall (`val`/`holdout` never enter!).

---

## 1. Frozen AST Canonicalization & Similarity Rules

Using `scripts/factor_mining/expr.py`'s AST allowlist parser:
1. Normalize operator families:
   - `{Mean, EMA, WMA, Median}` -> `SMOOTH`
   - `{Std, Var, Mad}` -> `DISPERSION`
   - `{Max, Min}` -> `EXTREME`
   - `{CSRank, CSZ, CSDemean}` -> `CSNORM`
2. Bucket window literals: `<= 5 -> W_S`, `<= 15 -> W_M`, `<= 40 -> W_L`, `> 40 -> W_XL`; bucket `Quantile` `q` to `round(q, 1)`.
3. Preserve field names (`$close`, `$ret`, `$high`, ...), binary ops (`+ - * /`), and comparisons.
4. Extract multiset/set of normalized subtree signatures (sizes `>= 2` nodes, or full tree signature if smaller) and compute **Jaccard similarity** `J(A, B) = |S(A) ∩ S(B)| / |S(A) ∪ S(B)|`.
5. **Single Frozen Threshold**: `NOVELTY_MAX_SIM = 0.75` (reject a candidate as a structural rewrite before evaluation if `max J >= 0.75` against any previously kept factor of the same horizon). Zero threshold sweeps in verdict. (A non-K diagnostic table reports `0.60, 0.70, 0.75, 0.80, 0.85, 0.90` for understanding.)

---

## 2. Frozen Evaluation Metrics & Datasets

- **Datasets**:
  - `data/factor_mining/crypto/zoo.json` (`24,879` factors; evaluates both the `12` accepted + `782` redundant + `200` rejected + a chronological stream of first `2,000` candidates!)
  - `data/factor_mining/hk/zoo.json` (`894` factors; evaluates ALL `894` factors!)
- **Note**: Purely syntactic / `train`-only replay (`holdout` 100% sealed, zero LLM API calls!).

### Decision Rules (`screen_pass` / `partial` / `fail`)
1. **Compute Savings**: `skip_rate = blocked / total_evaluated >= 0.20` (`>= 20%` wasted evaluations eliminated pre-flight).
2. **Low False-Rejection of Truly Distinct Survivors**: On `crypto`, `accepted` factors that are genuinely uncorrelated (`|cross_corr| < 0.50` in `train`) must **not** lose `> 33%` of distinct signal families; AND on the `redundant` label set, `recall(AST >= 0.75 on redundant)` must be **`>= 0.25`** (catches real runtime-redundant clones before numpy evaluation!).
3. **Spearman Correlation** between `max AST Jaccard` and stored `corr_max` (from `zoo.json` where available) must be **`> 0.20`**.
- **`screen_pass`** if all 3 hold; **`partial`** if compute savings & Spearman hold (or `redundant` recall holds) while one strict threshold misses; **`fail`** otherwise.

---

## 3. Infrastructure Deliverable (`alpha_skills.py`)

- Build `scripts/factor_mining/alpha_skills.py`: distills strictly `train-only` `llm_memory.jsonl` entries (never reads `val`/`holdout`!) into structured JSON skill hints (top consistent families, high-failure operators, diversity gaps) with full unit tests — **kept opt-in (`FM_AST_NOVELTY=1`, `FM_LLM_MEMORY=1`)**, zero unapproved changes to `run_nightly.sh`.
