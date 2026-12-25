# Pre-Registration: H3 — Single-Turn Adversarial Critique (TradingAgents-Lite, D-Class Replay)

- **Date**: 2026-12-20
- **Track & Stage**: `crypto_llm` (current `K = 12` -> planned `K = 13` **only after** live API replay executes; `--dry-run` does NOT consume `K`!).
- **Change Type**: **D** (prompt rule text, `system_append`, zero extra LLM turns inside the live 5-minute loop!).
- **Inspiration**: `arXiv:2412.20138` (*TradingAgents*, simplified to a single-pass devil's advocate counter-thesis check inside the existing decision call to avoid 5–10× multi-agent latency/token blow-up).
- **Methodology**: Strictly follows `docs/architecture/INCREMENTAL_EVAL_DESIGN_2026-11-03.md` (`cmd/llmreplay` + `scripts/backtest/nt_engine.py` via `replay-score`).

---

## 1. Frozen Target Trader, Sample & Arms

- **Trader**: `C1 限价带宽入场（执行层）-对照` (`00a1dd1f_f6b845ba-f7b2-4b27-8501-fcf6af94f276_glm_d712a9cc-86b9-4c16-b984-329a4380dda1`) — active, recent `2026-11-14 .. 2026-12-19` window (avoids overlap with older `mac-nofx` pre-Nov regimes).
- **Variant File**: `scripts/backtest/variants/h3_devils_advocate_critique.json`
- **Arms**:
  - `baseline`: original prompt replayed once (`N = 300`, `seed = 7`)
  - `variant`: original prompt + `system_append` counter-thesis check (`N = 300`, `seed = 7`)
  - `noise`: original prompt replayed a second time (`M = 100`, measures pure LLM stochasticity!)

---

## 2. Frozen Decision Rules (Requires Paid LLM API Budget Approval)

- **`invalid`**: noise `|z| >= 2.0`, valid paired points `< 100`, parse error rate `> 10%`, or patch hit rate `< 80%`.
- **`fewer_trades`**: open-rate ratio outside `[0.50, 1.50]` (`INCREMENTAL_EVAL_DESIGN` ±50% rule — distinguishes genuine per-trade improvement from simply opening fewer trades!).
- **`screen_pass`**: pooled weekly-clustered `ΔavgR` `z >= 1.0`, dev & holdout halves both `Δ > 0`, valid open-rate ratio.
- **`fail`**: otherwise.

**Budget Boundary**: Only `--dry-run` is executed automatically. Live LLM API calls (`baseline` + `variant` + `noise` = `700` calls) require explicit user token-budget sign-off before execution.
