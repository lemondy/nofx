"""Pre-registered Standalone Bi-Directional EMA6/EMA60 CTA S1 Study.

Bound to:
  docs/research/2026-12-12-crypto-ema6-60-cta-s1-prereg.md
  PREREG_SHA256 = e8fbb96f75749e989c9a5bdef04f14acaadfcc1a5aac44a7ed84868f0920f785

Hypotheses (fq_crypto, Change Type E):
  H1 (fq-crypto-ema6-60-cta-v1): Canonical 1.0x gross bi-directional EMA6/EMA60 CTA
      across 10 liquid crypto majors (vol30 inv-vol weighted, cap 0.20, 7d/flip cadence).
  H2 (fq-crypto-ema6-60-vol20-v1): Causal 20% annualized vol-targeted version
      (scale in [0.25, 1.0]) of the exact same EMA6/EMA60 CTA signals.

All portfolio backtests execute via scripts/backtest/nt_engine.py (1d, next_open, 5bp+3bp+Carry).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import time
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import (
    crypto_multi_engine_weekend_s1_study as multi,
    evolution_ledger,
    fq_crypto_yaml_s1_study as yaml_study,
    ls_selection_upgrade_s1_study as ls_up,
    ltw_crypto_study as ltw,
    nt_engine,
)
from scripts.factor_mining import ensemble, panel, qlib_s1_study, quant_targets

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-12-crypto-ema6-60-cta-s1-prereg.md"
PREREG_SHA256 = "e8fbb96f75749e989c9a5bdef04f14acaadfcc1a5aac44a7ed84868f0920f785"
RESULTS_JSON = REPO / "docs/research/2026-12-12-crypto-ema6-60-cta-results.json"
REPORT_MD = REPO / "docs/research/2026-12-12-crypto-ema6-60-cta-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

MAJORS = multi.MAJORS
PRE_VAL_RANGE = ("2021-01-01", "2025-05-24")
VAL_RANGE = ("2025-05-30", "2026-05-24")
HO_RANGE = ("2026-05-30", "2026-12-09")
FULL_RANGE = ("2021-01-01", "2026-12-09")
INITIAL_CAPITAL = 100_000.0
COMMISSION = 0.0005
SLIPPAGE = 0.0003
PLACEBO_DRAWS = 20
SEED = 20261212


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def build_ema_cta_targets(
    close_1d: pd.DataFrame,
    dates: list[pd.Timestamp],
    *,
    vol_target_ann: float | None = None,
    rng: np.random.Generator | None = None,
) -> pd.DataFrame:
    """Build causal bi-directional EMA6/EMA60 CTA target weights across 10 majors."""
    cols = [s for s in MAJORS if s in close_1d.columns]
    c = close_1d[cols].astype(float)
    ret_1d = c.pct_change(fill_method=None)
    ema6 = c.ewm(span=6, adjust=False).mean()
    ema60 = c.ewm(span=60, adjust=False).mean()
    vol30 = ret_1d.rolling(30, min_periods=20).std(ddof=1)
    sig_df = np.sign(ema6 - ema60)

    if rng is not None:
        sig_sub = sig_df.reindex(dates).copy()
        n_d = len(sig_sub)
        for col in cols:
            shift = int(rng.integers(30, max(31, n_d - 30))) if n_d > 65 else int(rng.integers(1, max(2, n_d)))
            sig_sub[col] = np.roll(sig_sub[col].to_numpy(dtype=float), shift)
        sig_df = sig_sub

    # Pass 1: build daily unscaled target weights on dates (used causally for H2 vol20 proxy)
    daily_raw: dict[pd.Timestamp, dict[str, float]] = {}
    rebal_raw: dict[pd.Timestamp, dict[str, float]] = {}
    prev_sigs: dict[str, float] | None = None
    last_w: dict[str, float] = {sym: 0.0 for sym in cols}

    for idx, d in enumerate(dates):
        dn = pd.Timestamp(d).tz_localize(None) if pd.Timestamp(d).tzinfo is not None else pd.Timestamp(d)
        if dn not in sig_df.index or dn not in vol30.index:
            continue
        s_row = sig_df.loc[dn]
        v_row = vol30.loc[dn]
        cur_sigs = {
            sym: float(s_row[sym]) if (np.isfinite(s_row[sym]) and np.isfinite(v_row[sym]) and float(v_row[sym]) > 0) else 0.0
            for sym in cols
        }
        trigger = (prev_sigs is None) or (idx % 7 == 0) or (cur_sigs != prev_sigs)
        prev_sigs = cur_sigs
        if trigger:
            active = {sym: float(v_row[sym]) for sym, sv in cur_sigs.items() if sv != 0.0}
            if not active:
                w_row = {sym: 0.0 for sym in cols}
            else:
                w_abs = quant_targets._capped_invvol(pd.Series(active, dtype=float), 1.0, 0.20).to_dict()
                w_row = {sym: round(cur_sigs[sym] * float(w_abs.get(sym, 0.0)), 6) for sym in cols}
            last_w = w_row
            rebal_raw[dn] = w_row
        daily_raw[dn] = last_w

    if vol_target_ann is not None:
        w_df = pd.DataFrame.from_dict(daily_raw, orient="index").reindex(columns=cols, fill_value=0.0).sort_index()
        sub_ret = ret_1d.reindex(w_df.index).fillna(0.0)
        # Day t return uses strictly t-1 unscaled weights; rolling std at day d uses <= d
        r_proxy = (w_df.shift(1).fillna(0.0) * sub_ret).sum(axis=1)
        port_vol20 = r_proxy.rolling(20, min_periods=15).std(ddof=1) * math.sqrt(365.0)
        scales = (vol_target_ann / port_vol20.clip(lower=1e-6)).clip(lower=0.25, upper=1.0).fillna(1.0)
    else:
        scales = pd.Series(1.0, index=list(rebal_raw.keys()), dtype=float)

    rows: dict[pd.Timestamp, dict[str, float]] = {}
    for dn, w_row in rebal_raw.items():
        sc = float(scales.get(dn, 1.0)) if vol_target_ann is not None else 1.0
        rows[pd.Timestamp(dn, tz="UTC")] = {sym: round(sc * float(w_row[sym]), 6) for sym in cols}
    return pd.DataFrame.from_dict(rows, orient="index").reindex(columns=cols, fill_value=0.0).sort_index()


def build_ew_bh_targets(dates: list[pd.Timestamp], cols: tuple[str, ...] = MAJORS) -> pd.DataFrame:
    per = round(1.0 / len(cols), 6)
    rows = {
        pd.Timestamp(pd.Timestamp(d).tz_localize(None), tz="UTC"): {s: per for s in cols}
        for d in dates[::7]
    }
    return pd.DataFrame.from_dict(rows, orient="index").reindex(columns=list(cols), fill_value=0.0).sort_index()


def _run_sess_clip(
    sess: nt_engine.PortfolioEngineSession,
    targets: pd.DataFrame,
    start_iso: str,
    end_iso: str,
    overlay: nt_engine.PortfolioRiskOverlay,
) -> tuple[pd.Series, dict[str, Any]]:
    bt = sess.run(targets, risk_overlay=overlay)
    eq, m = multi._clip_daily_equity(bt["equity"], start_iso, end_iso)
    extra = {
        "fills": int(bt["fill_count"]),
        "commission": round(float(bt["commission"]), 2),
        "funding_paid": round(float(bt["carry"].get("funding_paid", 0.0)), 2),
        "turnover": round(float(ls_up._compute_turnover(targets)), 4),
    }
    return eq, multi._pack_metrics(m, extra)


def _yearly_breakdown(full_eq: pd.Series) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    years = sorted({int(ts.year) for ts in full_eq.index})
    for yr in years:
        sub = full_eq.loc[full_eq.index.year == yr]
        if len(sub) < 10:
            continue
        prior = full_eq.loc[full_eq.index.year < yr]
        cap0 = float(prior.iloc[-1]) if len(prior) else INITIAL_CAPITAL
        m = nt_engine.compute_metrics(sub, periods_per_year=365, initial_capital=cap0)
        out[str(yr)] = multi._pack_metrics(m, {"n_days": int(len(sub))})
    return out


def _classify_cta_verdict(
    *,
    h_pre: dict[str, Any],
    h_val: dict[str, Any],
    h_ho: dict[str, Any],
    b_pre: dict[str, Any],
    b_val: dict[str, Any],
    blend_pre: dict[str, Any],
    blend_val: dict[str, Any],
    p_pre: float,
    p_val: float,
) -> str:
    sr_pos_pre = float(h_pre["total_return"]) > 0.0 and float(h_pre["sharpe"]) >= 0.50
    sr_pos_val = float(h_val["total_return"]) > 0.0 and float(h_val["sharpe"]) >= 0.50
    sr_pos_ho = float(h_ho["total_return"]) > 0.0 and float(h_ho["sharpe"]) >= 0.50
    dd_ok = abs(float(h_val["max_drawdown"])) <= 0.35 and abs(float(h_ho["max_drawdown"])) <= 0.35
    placebo_ok = (p_pre <= 0.10 and p_val <= 0.10) or (p_pre <= 0.05)
    beats_base = float(h_pre["sharpe"]) > float(b_pre["sharpe"]) and float(h_val["sharpe"]) > float(b_val["sharpe"])
    blend_beats = (
        float(blend_pre["sharpe"]) > float(b_pre["sharpe"])
        and float(blend_val["sharpe"]) > float(b_val["sharpe"])
    )
    if sr_pos_pre and sr_pos_val and sr_pos_ho and dd_ok and placebo_ok and beats_base and blend_beats:
        return "screen_pass"
    if float(h_pre["total_return"]) <= 0.0 or float(h_pre["sharpe"]) < 0.20 or p_pre > 0.25 or float(h_val["sharpe"]) <= float(b_val["sharpe"]):
        return "fail"
    return "partial"


def run_study(root: Path, *, placebos: int = PLACEBO_DRAWS) -> dict[str, Any]:
    panels_obj = panel.load_panels("crypto", root=root, tier="all")
    factors, hashes = ls_up._load_crypto_h3_factors(root)
    scores_df = ensemble.ensemble_scores(factors, panels_obj)
    carry_cfg = ltw._build_crypto_carry(panels_obj)
    frames_1d = yaml_study.frames_from_panels(panels_obj)
    close_1d = panels_obj.fields["close"]

    all_idx = panels_obj.mask.index
    splits = {
        "pre_val": (PRE_VAL_RANGE, [d for d in all_idx if PRE_VAL_RANGE[0] <= d.strftime("%Y-%m-%d") <= PRE_VAL_RANGE[1]]),
        "val": (VAL_RANGE, [d for d in all_idx if VAL_RANGE[0] <= d.strftime("%Y-%m-%d") <= VAL_RANGE[1]]),
        "holdout": (HO_RANGE, [d for d in all_idx if HO_RANGE[0] <= d.strftime("%Y-%m-%d") <= HO_RANGE[1]]),
    }
    full_dates = [d for d in all_idx if FULL_RANGE[0] <= d.strftime("%Y-%m-%d") <= FULL_RANGE[1]]

    overlay_20 = nt_engine.PortfolioRiskOverlay(
        long_stop_pct=0.20,
        short_stop_pct=0.20,
        vol_adaptive_stop=False,
        rolling_exit=False,
        drawdown_scale=False,
    )

    sessions_cta: dict[str, nt_engine.PortfolioEngineSession] = {}
    sessions_base: dict[str, nt_engine.PortfolioEngineSession] = {}
    res_splits: dict[str, dict[str, Any]] = {}
    eq_splits: dict[str, dict[str, pd.Series]] = {}

    try:
        for sname, ((s_iso, e_iso), dates) in splits.items():
            s_buf = (dates[0] - dt.timedelta(days=2)).strftime("%Y-%m-%d")
            e_buf = (dates[-1] + dt.timedelta(days=5)).strftime("%Y-%m-%d")

            # Majors session (fast 10-asset venue reused for H1, H2, EW10, and 20x placebos)
            trim_cta = {s: frames_1d[s].loc[s_buf:e_buf] for s in MAJORS if s in frames_1d}
            sess_c = nt_engine.PortfolioEngineSession(
                trim_cta,
                market="crypto",
                bar_interval="1d",
                initial_capital=INITIAL_CAPITAL,
                execution="next_open",
                commission=COMMISSION,
                slippage=SLIPPAGE,
                carry=carry_cfg,
                periods_per_year=365,
            )
            sessions_cta[sname] = sess_c

            t_h1 = build_ema_cta_targets(close_1d, dates, vol_target_ann=None)
            t_h2 = build_ema_cta_targets(close_1d, dates, vol_target_ann=0.20)
            t_ew = build_ew_bh_targets(dates)

            eq_h1, m_h1 = _run_sess_clip(sess_c, t_h1, s_iso, e_iso, overlay_20)
            eq_h2, m_h2 = _run_sess_clip(sess_c, t_h2, s_iso, e_iso, overlay_20)
            eq_ew, m_ew = _run_sess_clip(sess_c, t_ew, s_iso, e_iso, overlay_20)

            # Active B_cs_ls baseline on this split
            t_base, _ = ls_up.build_crypto_backfill_targets(panels_obj, scores_df, dates[::3], backfill=False)
            active_cols = sorted(t_base.columns[t_base.ne(0).any()].tolist())
            t_base = t_base[active_cols]
            trim_b = {s: frames_1d[s].loc[s_buf:e_buf] for s in active_cols if s in frames_1d and not frames_1d[s].loc[s_buf:e_buf].empty}
            sess_b = nt_engine.PortfolioEngineSession(
                trim_b,
                market="crypto",
                bar_interval="1d",
                initial_capital=INITIAL_CAPITAL,
                execution="next_open",
                commission=COMMISSION,
                slippage=SLIPPAGE,
                carry=carry_cfg,
                periods_per_year=365,
            )
            sessions_base[sname] = sess_b
            eq_b, m_b = _run_sess_clip(sess_b, t_base, s_iso, e_iso, overlay_20)

            _, m_blend_h1 = multi._blend_daily_equities([(0.50, eq_b), (0.50, eq_h1)])
            _, m_blend_h2 = multi._blend_daily_equities([(0.50, eq_b), (0.50, eq_h2)])

            eq_splits[sname] = {"h1": eq_h1, "h2": eq_h2, "ew10": eq_ew, "base": eq_b}
            res_splits[sname] = {
                "h1": m_h1,
                "h2": m_h2,
                "ew10": m_ew,
                "base": m_b,
                "blend_50_h1": multi._pack_metrics(m_blend_h1),
                "blend_50_h2": multi._pack_metrics(m_blend_h2),
            }

        # Contiguous full-sample 2021..2026 run for annual calendar table (zero resetting bias)
        f_buf_s = (full_dates[0] - dt.timedelta(days=2)).strftime("%Y-%m-%d")
        f_buf_e = (full_dates[-1] + dt.timedelta(days=5)).strftime("%Y-%m-%d")
        trim_full = {s: frames_1d[s].loc[f_buf_s:f_buf_e] for s in MAJORS if s in frames_1d}
        with nt_engine.PortfolioEngineSession(
            trim_full,
            market="crypto",
            bar_interval="1d",
            initial_capital=INITIAL_CAPITAL,
            execution="next_open",
            commission=COMMISSION,
            slippage=SLIPPAGE,
            carry=carry_cfg,
            periods_per_year=365,
        ) as sess_full:
            eq_full_h1, m_full_h1 = _run_sess_clip(sess_full, build_ema_cta_targets(close_1d, full_dates, vol_target_ann=None), FULL_RANGE[0], FULL_RANGE[1], overlay_20)
            eq_full_h2, m_full_h2 = _run_sess_clip(sess_full, build_ema_cta_targets(close_1d, full_dates, vol_target_ann=0.20), FULL_RANGE[0], FULL_RANGE[1], overlay_20)
            eq_full_ew, m_full_ew = _run_sess_clip(sess_full, build_ew_bh_targets(full_dates), FULL_RANGE[0], FULL_RANGE[1], overlay_20)

        # Standalone Circular-Shift Placebos (N = 20) on BOTH PRE_VAL and VAL
        placebo_srs: dict[str, dict[str, list[float]]] = {
            "h1": {"pre_val": [], "val": []},
            "h2": {"pre_val": [], "val": []},
        }
        for sname in ("pre_val", "val"):
            (s_iso, e_iso), dates = splits[sname]
            sess_c = sessions_cta[sname]
            for idx in range(placebos):
                rng = np.random.default_rng(SEED + (500 if sname == "pre_val" else 900) + idx)
                tp1 = build_ema_cta_targets(close_1d, dates, vol_target_ann=None, rng=rng)
                rng2 = np.random.default_rng(SEED + (500 if sname == "pre_val" else 900) + idx)
                tp2 = build_ema_cta_targets(close_1d, dates, vol_target_ann=0.20, rng=rng2)
                _, mp1 = _run_sess_clip(sess_c, tp1, s_iso, e_iso, overlay_20)
                _, mp2 = _run_sess_clip(sess_c, tp2, s_iso, e_iso, overlay_20)
                placebo_srs["h1"][sname].append(float(mp1["sharpe"]))
                placebo_srs["h2"][sname].append(float(mp2["sharpe"]))
    finally:
        for s in list(sessions_cta.values()) + list(sessions_base.values()):
            s.close()

    def _p(sr: float, pool: list[float]) -> float:
        return round(float(sum(1 for x in pool if x >= sr) + 1) / (len(pool) + 1), 4)

    def _pack_arm(arm: str, idea_id: str, blend_key: str) -> dict[str, Any]:
        p_pre = _p(float(res_splits["pre_val"][arm]["sharpe"]), placebo_srs[arm]["pre_val"])
        p_val = _p(float(res_splits["val"][arm]["sharpe"]), placebo_srs[arm]["val"])
        paired_vs_base = {
            s: qlib_s1_study._weekly_paired_stats(eq_splits[s][arm], eq_splits[s]["base"])
            for s in ("pre_val", "val", "holdout")
        }
        paired_vs_ew = {
            s: qlib_s1_study._weekly_paired_stats(eq_splits[s][arm], eq_splits[s]["ew10"])
            for s in ("pre_val", "val", "holdout")
        }
        verdict = _classify_cta_verdict(
            h_pre=res_splits["pre_val"][arm],
            h_val=res_splits["val"][arm],
            h_ho=res_splits["holdout"][arm],
            b_pre=res_splits["pre_val"]["base"],
            b_val=res_splits["val"]["base"],
            blend_pre=res_splits["pre_val"][blend_key],
            blend_val=res_splits["val"][blend_key],
            p_pre=p_pre,
            p_val=p_val,
        )
        return {
            "idea_id": idea_id,
            "track": "fq_crypto",
            "change_type": "E",
            "baseline_version": "ls_invvol_protected_v1_h3_ensemble",
            "pre_val": res_splits["pre_val"][arm],
            "val": res_splits["val"][arm],
            "holdout": res_splits["holdout"][arm],
            "blend_50_with_base": {s: res_splits[s][blend_key] for s in ("pre_val", "val", "holdout")},
            "paired_vs_base": paired_vs_base,
            "paired_vs_ew10": paired_vs_ew,
            "placebo": {
                "pre_val": {
                    "draws": placebos,
                    "median_sharpe": round(float(np.median(placebo_srs[arm]["pre_val"])), 4),
                    "p90_sharpe": round(float(np.quantile(placebo_srs[arm]["pre_val"], 0.90)), 4),
                    "placebo_p": p_pre,
                },
                "val": {
                    "draws": placebos,
                    "median_sharpe": round(float(np.median(placebo_srs[arm]["val"])), 4),
                    "p90_sharpe": round(float(np.quantile(placebo_srs[arm]["val"], 0.90)), 4),
                    "placebo_p": p_val,
                },
            },
            "verdict": verdict,
        }

    return {
        "track": "fq_crypto",
        "splits": {k: list(v[0]) for k, v in splits.items()},
        "full_range": list(FULL_RANGE),
        "artifact_sha256": hashes,
        "comparators": {
            "b_cs_ls": {s: res_splits[s]["base"] for s in ("pre_val", "val", "holdout")},
            "ew10_bh": {s: res_splits[s]["ew10"] for s in ("pre_val", "val", "holdout")},
        },
        "full_2021_2026": {
            "h1_cta": m_full_h1,
            "h1_yearly": _yearly_breakdown(eq_full_h1),
            "h2_vol20": m_full_h2,
            "h2_yearly": _yearly_breakdown(eq_full_h2),
            "ew10_bh": m_full_ew,
            "ew10_yearly": _yearly_breakdown(eq_full_ew),
        },
        "h1_ema6_60_cta": _pack_arm("h1", "fq-crypto-ema6-60-cta-v1", "blend_50_h1"),
        "h2_ema6_60_vol20": _pack_arm("h2", "fq-crypto-ema6-60-vol20-v1", "blend_50_h2"),
    }


def append_to_ledger(res: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    appended: list[dict[str, Any]] = []
    for key in ("h1_ema6_60_cta", "h2_ema6_60_vol20"):
        it = res[key]
        dk = f"fq_crypto:{it['idea_id']}:{prereg_sha[:12]}"

        def _build(_k: int, prev: list[dict[str, Any]], item: dict[str, Any] = it, dedupe_key: str = dk) -> dict[str, Any]:
            if any(row.get("dedupe_key") == dedupe_key for row in prev):
                raise ValueError(f"Duplicate ledger entry for {dedupe_key}")
            return {
                "stage": "S1",
                "change_type": "E",
                "idea_id": item["idea_id"],
                "baseline_version": item["baseline_version"],
                "verdict": item["verdict"],
                "dedupe_key": dedupe_key,
                "prereg": str(PREREG.relative_to(REPO)),
                "prereg_sha256": prereg_sha,
                "report": str(REPORT_MD.relative_to(REPO)),
                "summary": {
                    "comparators": res["comparators"],
                    "pre_val": item["pre_val"],
                    "val": item["val"],
                    "holdout": item["holdout"],
                    "blend_50_with_base": item["blend_50_with_base"],
                    "paired_vs_base": item["paired_vs_base"],
                    "placebo": item["placebo"],
                    "verdict": item["verdict"],
                },
            }

        appended.append(evolution_ledger.append_event(ledger_path, "fq_crypto", _build))
    return appended


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Standalone Crypto EMA6/60 CTA S1 study")
    parser.add_argument("--root", default=str(REPO / "data/factor_mining"))
    parser.add_argument("--placebos", type=int, default=PLACEBO_DRAWS)
    parser.add_argument("--record-ledger", action="store_true")
    args = parser.parse_args(argv)

    prereg_sha = guard_prereg()
    t0 = time.monotonic()
    res = run_study(Path(args.root), placebos=int(args.placebos))
    elapsed = round(time.monotonic() - t0, 2)
    payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "prereg": str(PREREG.relative_to(REPO)),
        "prereg_sha256": prereg_sha,
        "nt_version": nt_engine.nt_version(),
        "elapsed_sec": elapsed,
        "result": res,
    }
    RESULTS_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    b = res["comparators"]["b_cs_ls"]
    ew = res["comparators"]["ew10_bh"]
    lines = [
        "# Standalone Crypto Bi-Directional EMA6/EMA60 CTA S1 Report (2026-12-12)",
        "",
        f"- **Preregistration**: `{payload['prereg']}` (`sha256: {prereg_sha}`)",
        f"- **Engine**: `scripts/backtest/nt_engine.py` (`NautilusTrader {payload['nt_version']}` + QuantStats, `1d`, `next_open`, 5bp+3bp+Carry)",
        f"- **Elapsed**: `{elapsed}s`",
        "",
        "## Primary Splits (`PRE_VAL 2021-01..2025-05`, `VAL 2025-05..2026-05`, `HOLDOUT 2026-05..2026-12`)",
        "",
        "| Strategy | PRE_VAL 4.4y (Ret / SR / DD) | VAL 1y (Ret / SR / DD) | HOLDOUT 6m (Ret / SR / DD) | Placebo p (`PRE` / `VAL`) | 50/50 Blend (`PRE` / `VAL` SR) | Verdict |",
        "|---|---|---|---|---|---|---|",
        f"| `B_cs_ls` (Live Baseline) | {b['pre_val']['total_return']:+.2%} / {b['pre_val']['sharpe']:.3f} / {b['pre_val']['max_drawdown']:.2%} | {b['val']['total_return']:+.2%} / {b['val']['sharpe']:.3f} / {b['val']['max_drawdown']:.2%} | {b['holdout']['total_return']:+.2%} / {b['holdout']['sharpe']:.3f} / {b['holdout']['max_drawdown']:.2%} | - | - | baseline |",
        f"| `EW10_BH` (Majors B&H) | {ew['pre_val']['total_return']:+.2%} / {ew['pre_val']['sharpe']:.3f} / {ew['pre_val']['max_drawdown']:.2%} | {ew['val']['total_return']:+.2%} / {ew['val']['sharpe']:.3f} / {ew['val']['max_drawdown']:.2%} | {ew['holdout']['total_return']:+.2%} / {ew['holdout']['sharpe']:.3f} / {ew['holdout']['max_drawdown']:.2%} | - | - | comparator |",
    ]
    for label, key in (("H1 EMA6/60 CTA (1.0x)", "h1_ema6_60_cta"), ("H2 EMA6/60 Vol20", "h2_ema6_60_vol20")):
        it = res[key]
        pv, vl, ho = it["pre_val"], it["val"], it["holdout"]
        bl = it["blend_50_with_base"]
        lines.append(
            f"| `{label}` | {pv['total_return']:+.2%} / {pv['sharpe']:.3f} / {pv['max_drawdown']:.2%} | "
            f"{vl['total_return']:+.2%} / {vl['sharpe']:.3f} / {vl['max_drawdown']:.2%} | "
            f"{ho['total_return']:+.2%} / {ho['sharpe']:.3f} / {ho['max_drawdown']:.2%} | "
            f"{it['placebo']['pre_val']['placebo_p']} / {it['placebo']['val']['placebo_p']} | "
            f"{bl['pre_val']['sharpe']:.3f} / {bl['val']['sharpe']:.3f} | **{it['verdict']}** |"
        )

    lines.extend([
        "",
        "## Continuous 2021–2026 Yearly Stability Breakdown",
        "",
        f"- **Full 2021–2026 H1 CTA**: `{res['full_2021_2026']['h1_cta']}`",
        f"- **H1 Yearly**: `{res['full_2021_2026']['h1_yearly']}`",
        f"- **Full 2021–2026 H2 Vol20**: `{res['full_2021_2026']['h2_vol20']}`",
        f"- **H2 Yearly**: `{res['full_2021_2026']['h2_yearly']}`",
        f"- **EW10 Yearly**: `{res['full_2021_2026']['ew10_yearly']}`",
    ])
    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")

    if args.record_ledger:
        written = append_to_ledger(res, prereg_sha)
        print(f"Appended {len(written)} events to {LEDGER}: K={[w['K'] for w in written]}")
    print(REPORT_MD.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
