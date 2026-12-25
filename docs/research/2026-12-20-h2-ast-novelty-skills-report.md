# H2: AlphaAgent AST Structural Novelty Pre-Filter Replay Report

- **Generated**: 2026-12-20T08:14:07.444712+00:00
- **Preregistration**: `docs/research/2026-12-20-h2-ast-novelty-skills-prereg.md` (`SHA-256: fcc995d77c4eb0d75777cdb1fe4723db2d7b9804ce378477e1a2f66dfc3ab21c`)
- **Frozen Threshold**: `NOVELTY_MAX_SIM = 0.75` (Jaccard over canonical AST subtrees, zero LLM cost, `holdout` sealed)

## Summary

| Market | Evaluated | Pre-Filter Skip Rate | Redundant Recall | Accepted Blocked | Distinct Accepted Loss | Spearman ρ (`AST` vs `corr_max`) | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| `crypto` | 2994 | 63.7% | 62.9% | 1/12 | 0.0% | -0.077 (p=2.70e-05, n=2994) | **partial** |
| `hk` | 894 | 82.1% | 82.6% | 0/3 | 0.0% | +0.053 (p=1.10e-01, n=894) | **partial** |

### CRYPTO Diagnostic Threshold Sweep (non-K)

| Threshold | Skip Rate | Redundant Recall | Accepted Blocked |
|---:|---:|---:|---:|
| `0.6` | 65.1% | 65.9% | 1/12 |
| `0.7` | 64.1% | 63.2% | 1/12 |
| `0.75` | 63.7% | 62.9% | 1/12 |
| `0.8` | 61.7% | 58.3% | 1/12 |
| `0.85` | 61.2% | 57.3% | 1/12 |
| `0.9` | 60.4% | 57.0% | 1/12 |

### CRYPTO Accepted Factors AST Check

| ID | h | Max Sim | Blocked@0.75 | Runtime `corr_max` |
|---|---:|---:|---|---:|
| `f_0260be50` | 3 | 0.000 | no | 0.000 |
| `f_775edd04` | 1 | 0.000 | no | 0.000 |
| `f_e111cbbb` | 3 | 0.000 | no | 0.540 |
| `f_448899ef` | 1 | 0.000 | no | 0.789 |
| `f_7103c094` | 1 | 0.000 | no | 0.566 |
| `f_4111c703` | 3 | 0.067 | no | 0.668 |
| `f_4095230f` | 1 | 0.000 | no | 0.717 |
| `f_80aea7d6` | 1 | 1.000 | YES | 0.591 |
| `f_10e0a6ba` | 1 | 0.062 | no | 0.625 |
| `f_311565c3` | 1 | 0.000 | no | 0.768 |
| `f_684587eb` | 3 | 0.000 | no | 0.386 |
| `f_045a35ca` | 1 | 0.000 | no | 0.675 |

### HK Diagnostic Threshold Sweep (non-K)

| Threshold | Skip Rate | Redundant Recall | Accepted Blocked |
|---:|---:|---:|---:|
| `0.6` | 82.2% | 82.8% | 0/3 |
| `0.7` | 82.2% | 82.8% | 0/3 |
| `0.75` | 82.1% | 82.6% | 0/3 |
| `0.8` | 82.1% | 82.6% | 0/3 |
| `0.85` | 82.1% | 82.6% | 0/3 |
| `0.9` | 82.1% | 82.6% | 0/3 |

### HK Accepted Factors AST Check

| ID | h | Max Sim | Blocked@0.75 | Runtime `corr_max` |
|---|---:|---:|---|---:|
| `f_9ec8692d` | 5 | 0.000 | no | 0.000 |
| `f_d7468cef` | 5 | 0.286 | no | 0.798 |
| `f_d5301836` | 5 | 0.286 | no | 0.786 |
