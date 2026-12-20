# AlphaPilot Orthogonal Datasets S1 Validation Report (2026-12-18)

- **Generated**: 2026-12-18T01:17:23.142666+00:00
- **Preregistration**: `docs/research/2026-12-18-alphapilot-orthogonal-s1-prereg.md` (`SHA-256: b95f477a8151c1161c7831bbf97cea982f5eea49158de1d0e61cbe099a39da15`)
- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader 1.222.0 + QuantStats, `SEED = 20261218`, `PLACEBO_DRAWS = 20`, `holdout` strictly **SEALED**)

## 1. US Equities (`fq_us`, Baseline = `ON/ID + risk4` 180f MVO)
- Validation Window: `2025-06-17` -> `2026-06-08` (49 rebalances)

| Trial | Subset | +Feats | Base -> Cand RankIC | Base -> Cand Ret (MVO) | Base -> Cand SR | Cand MaxDD | Paired bps/d (z_w) | Placebo p | Verdict |
|---|---|---:|---|---|---|---|---|---:|---|
| `ap_us1_sue4` | `us_sue4` | +4 | +0.0186 -> +0.0217 | +79.70% -> +92.89% | 2.220 -> 2.484 | -14.37% | +2.82 (z=+1.01) | 0.0476 | **partial** |
| `ap_us2_events7` | `us_events7` | +7 | +0.0186 -> +0.0120 | +79.70% -> +85.93% | 2.220 -> 2.293 | -16.34% | +1.44 (z=+0.57) | 0.0476 | **partial** |

- **Survivorship Diagnostic (`index_members/us.parquet`)**: Panel has `541` symbols; `526` S&P 500 constituents were active during `val`, of which `490` are in our panel and `36` are missing (sample: `ANSS-202507, AVB, BLDR, CAG, CPB, CTRA, CTVA, CZR, DAY, EA, EMN, ENPH, EPAM, FDXF, HES`).

## 2. Crypto Perpetuals (`fq_crypto`, Baseline = `OHLCV + Funding/Prem` 164f Protected InvVol)
- Validation Window: `2025-06-20` -> `2026-06-14` (120 rebalances)

| Trial | Subset | +Feats | Base -> Cand RankIC | Base -> Cand Ret (NT) | Base -> Cand SR | Cand MaxDD | Paired bps/d (z_w) | Placebo p | Verdict |
|---|---|---:|---|---|---|---|---|---:|---|
| `ap_cr1_oi7` | `crypto_oi7` | +7 | +0.0224 -> +0.0182 | -20.20% -> -27.38% | -1.397 -> -2.079 | -32.46% | -2.64 (z=-0.96) | 0.5238 | **fail** |
| `ap_cr2_oi_spot11` | `crypto_oi_spot11` | +11 | +0.0224 -> +0.0210 | -20.20% -> -25.21% | -1.397 -> -1.829 | -31.09% | -1.80 (z=-0.59) | 0.4286 | **fail** |
