"""Pre-registered US Macro & Cross-Asset Features (H1) + Regime Stress Scaler (H2) S1 Study.

Bound to:
  docs/research/2026-12-14-us-macro-features-prereg.md
  PREREG_SHA256 = cb639eb4876a768303d5fac842ccd3e0c27f92fe69d6c423d97403da4afe855a
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import time
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import (
    evolution_ledger,
    p0_qlib_rank_mvo_s1_study as p0,
    p1_orthogonal_features_s1_study as p1,
)
from scripts.factor_mining import convex_mvo, panel, qlib_kernel, qlib_s1_study

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-14-us-macro-features-prereg.md"
PREREG_SHA256 = "cb639eb4876a768303d5fac842ccd3e0c27f92fe69d6c423d97403da4afe855a"
RESULTS_JSON = REPO / "docs/research/2026-12-14-us-macro-features-results.json"
REPORT_MD = REPO / "docs/research/2026-12-14-us-macro-features-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

SEED = 20261214
PLACEBO_DRAWS = 20


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _scale_targets(targets: pd.DataFrame, scale_map: dict[pd.Timestamp, float]) -> pd.DataFrame:
    s = pd.Series([float(scale_map.get(d, 1.0)) for d in targets.index], index=targets.index, dtype=float)
    return targets.mul(s, axis=0)


def _classify_h1(
    *,
    base_qlib: dict[str, Any],
    cand_qlib: dict[str, Any],
    base_nt: dict[str, Any],
    cand_nt: dict[str, Any],
    paired: dict[str, Any],
    placebo_p: float | None,
) -> str:
    b_ic = float((base_qlib.get("val_neutral") or {}).get("rank_ic") or 0.0)
    c_ic = float((cand_qlib.get("val_neutral") or {}).get("rank_ic") or 0.0)
    c_trad = float((cand_qlib.get("val_tradable") or {}).get("rank_ic") or 0.0)
    delta = paired.get("mean_diff_bps")
    zw = paired.get("z_week")
    sr_ok = float(cand_nt["sharpe"]) > float(base_nt["sharpe"])
    dd_ok = abs(float(cand_nt["max_drawdown"])) <= 0.25
    ic_ok = c_ic > b_ic and c_ic > 0.0 and c_trad > 0.0
    if delta is None or float(delta) <= 0.0:
        return "fail"
    if ic_ok and sr_ok and dd_ok and zw is not None and float(zw) >= 1.65 and (placebo_p is None or placebo_p <= 0.10):
        return "screen_pass"
    if (ic_ok and float(delta) > 0.0) or (float(delta) > 0.0 and sr_ok):
        return "partial"
    return "fail"


def _classify_h2(
    *,
    base_nt: dict[str, Any],
    cand_nt: dict[str, Any],
    paired: dict[str, Any],
    placebo_p: float | None,
) -> str:
    delta = paired.get("mean_diff_bps")
    zw = paired.get("z_week")
    sr_ok = float(cand_nt["sharpe"]) > float(base_nt["sharpe"])
    dd_better = abs(float(cand_nt["max_drawdown"])) < abs(float(base_nt["max_drawdown"]))
    delta_pass = delta is not None and float(delta) > 0.0 and zw is not None and float(zw) >= 1.65
    if sr_ok and (dd_better or delta_pass) and (placebo_p is None or placebo_p <= 0.10):
        return "screen_pass"
    if sr_ok and (dd_better or (delta is not None and float(delta) > 0.0)):
        return "partial"
    return "fail"


def run_study(root: Path, *, placebos: int = PLACEBO_DRAWS) -> dict[str, Any]:
    preloaded = qlib_kernel._build_us_broad_transfer_panels(root)
    panels_obj: panel.Panels = preloaded[0]
    tradable_mask = preloaded[1]
    eval_mask_df = pd.DataFrame(tradable_mask, index=panels_obj.mask.index, columns=panels_obj.mask.columns)
    active_cols = [c for c in eval_mask_df.columns if bool(eval_mask_df[c].any())]
    eval_mask_df = eval_mask_df[active_cols]
    setup = {
        "market": "us",
        "horizon": 5,
        "periods_per_year": 252,
        "panels": panels_obj,
        "eval_mask_df": eval_mask_df,
        "active_cols": active_cols,
        "risk_overlay": p0.nt_engine.PortfolioRiskOverlay(
            long_stop_pct=0.0, short_stop_pct=0.20,
            vol_adaptive_stop=False, rolling_exit=False, drawdown_scale=False,
        ),
        "carry": None,
        "min_names": 4,
        "baseline_ver": "qlib-us-linear-h5-stateless-invvol-asym0_20",
    }
    h = int(setup["horizon"])

    splits = panel.make_splits(panels_obj.mask.index, h, panels_obj.windows)
    val_mask = splits["val"].to_numpy(dtype=bool)
    val_dates = panels_obj.mask.index[val_mask]
    val_start = int(np.flatnonzero(val_mask)[0])
    val_end = int(np.flatnonzero(val_mask)[-1])
    bt_end = min(len(panels_obj.mask.index) - 1, val_end + h + 1)
    bt_dates = panels_obj.mask.index[val_start : bt_end + 1]
    rebal_dates = val_dates[::h]

    close_sub = panels_obj.fields["close"][active_cols].astype(float)
    vol30_df, beta60_df, bm_vol_sr = convex_mvo.compute_causal_style_inputs(
        close_sub, panels_obj.benchmark_close, vol_window=30, beta_window=60, min_beta_periods=30,
    )

    frames: dict[str, pd.DataFrame] = {}
    for sym in active_cols:
        sub = pd.DataFrame(
            {
                "open": panels_obj.fields["open"][sym].reindex(bt_dates),
                "high": panels_obj.fields["high"][sym].reindex(bt_dates),
                "low": panels_obj.fields["low"][sym].reindex(bt_dates),
                "close": panels_obj.fields["close"][sym].reindex(bt_dates),
                "volume": panels_obj.fields["volume"][sym].reindex(bt_dates),
            },
            index=bt_dates,
        ).dropna()
        if len(sub) >= 10:
            sub.index = pd.DatetimeIndex(sub.index).tz_localize("UTC")
            frames[sym] = sub.astype(float)

    # Baseline: Alpha158 + Overnight/Intraday (176f)
    base_scores, base_qlib, base_fc = p1._run_qlib_variant(
        "us", root, h, panels_obj, active_cols,
        include_overnight_intraday=True, include_macro=False,
        preloaded_us_panels=preloaded,
    )
    # H1: Alpha158 + Overnight/Intraday + 20 US Macro & Cross-Asset Features (196f)
    h1_scores, h1_qlib, h1_fc = p1._run_qlib_variant(
        "us", root, h, panels_obj, active_cols,
        include_overnight_intraday=True, include_macro=True,
        preloaded_us_panels=preloaded,
    )

    base_mvo_targets, _ = p0._build_mvo_targets(
        market="us", panels_obj=panels_obj, scores_df=base_scores,
        eval_mask_df=eval_mask_df, vol30_df=vol30_df, beta60_df=beta60_df,
        bm_vol_sr=bm_vol_sr, rebal_dates=rebal_dates, min_names=setup["min_names"],
    )
    h1_mvo_targets, _ = p0._build_mvo_targets(
        market="us", panels_obj=panels_obj, scores_df=h1_scores,
        eval_mask_df=eval_mask_df, vol30_df=vol30_df, beta60_df=beta60_df,
        bm_vol_sr=bm_vol_sr, rebal_dates=rebal_dates, min_names=setup["min_names"],
    )
    base_inv_targets = p0._build_equity_stateless_invvol(base_scores, eval_mask_df, vol30_df, rebal_dates, setup["min_names"])
    h1_inv_targets = p0._build_equity_stateless_invvol(h1_scores, eval_mask_df, vol30_df, rebal_dates, setup["min_names"])

    # H2: Causal Macro Stress Regime Scaler on Baseline MVO targets
    stress_scale_sr = qlib_kernel.compute_us_macro_stress_scale(panels_obj.mask.index, root=root)
    rebal_scales = {d: float(stress_scale_sr.loc[d]) for d in rebal_dates if d in stress_scale_sr.index}
    h2_mvo_targets = _scale_targets(base_mvo_targets, rebal_scales)

    base_nt = p0._run_nt(setup=setup, frames=frames, targets=base_mvo_targets, val_dates=val_dates)
    h1_nt = p0._run_nt(setup=setup, frames=frames, targets=h1_mvo_targets, val_dates=val_dates)
    base_inv_nt = p0._run_nt(setup=setup, frames=frames, targets=base_inv_targets, val_dates=val_dates)
    h1_inv_nt = p0._run_nt(setup=setup, frames=frames, targets=h1_inv_targets, val_dates=val_dates)
    h2_nt = p0._run_nt(setup=setup, frames=frames, targets=h2_mvo_targets, val_dates=val_dates)

    paired_h1 = qlib_s1_study._weekly_paired_stats(h1_nt["equity"], base_nt["equity"])
    paired_h1_inv = qlib_s1_study._weekly_paired_stats(h1_inv_nt["equity"], base_inv_nt["equity"])
    paired_h2 = qlib_s1_study._weekly_paired_stats(h2_nt["equity"], base_nt["equity"])

    # H1 placebos: random cross-sectional scores through exact same MVO
    h1_placebo_sharpes: list[float] = []
    for idx in range(placebos):
        rng = np.random.default_rng(SEED + 100 + idx)
        rnd_sc = p0._random_scores_df(h1_scores, rng)
        p_tgt, _ = p0._build_mvo_targets(
            market="us", panels_obj=panels_obj, scores_df=rnd_sc,
            eval_mask_df=eval_mask_df, vol30_df=vol30_df, beta60_df=beta60_df,
            bm_vol_sr=bm_vol_sr, rebal_dates=rebal_dates, min_names=setup["min_names"],
        )
        p_nt = p0._run_nt(setup=setup, frames=frames, targets=p_tgt, val_dates=val_dates)
        h1_placebo_sharpes.append(float(p_nt["sharpe"]))
    h1_placebo_p = (
        float(sum(1 for s in h1_placebo_sharpes if s >= float(h1_nt["sharpe"])) + 1) / (len(h1_placebo_sharpes) + 1)
        if h1_placebo_sharpes else None
    )

    # H2 placebos: permute the exact same scale(t) values across rebalance dates
    h2_placebo_sharpes: list[float] = []
    scale_vals = [rebal_scales.get(d, 1.0) for d in rebal_dates]
    for idx in range(placebos):
        rng = np.random.default_rng(SEED + 200 + idx)
        perm_vals = rng.permutation(scale_vals)
        perm_map = {d: float(v) for d, v in zip(rebal_dates, perm_vals)}
        p_tgt = _scale_targets(base_mvo_targets, perm_map)
        p_nt = p0._run_nt(setup=setup, frames=frames, targets=p_tgt, val_dates=val_dates)
        h2_placebo_sharpes.append(float(p_nt["sharpe"]))
    h2_placebo_p = (
        float(sum(1 for s in h2_placebo_sharpes if s >= float(h2_nt["sharpe"])) + 1) / (len(h2_placebo_sharpes) + 1)
        if h2_placebo_sharpes else None
    )

    verdict_h1 = _classify_h1(
        base_qlib=base_qlib, cand_qlib=h1_qlib, base_nt=base_nt, cand_nt=h1_nt,
        paired=paired_h1, placebo_p=h1_placebo_p,
    )
    verdict_h2 = _classify_h2(
        base_nt=base_nt, cand_nt=h2_nt, paired=paired_h2, placebo_p=h2_placebo_p,
    )

    def _strip_eq(d: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in d.items() if k != "equity"}

    return {
        "track": "fq_us",
        "baseline_version": setup["baseline_ver"],
        "horizon": h,
        "val_window": [str(val_dates[0].date()), str(val_dates[-1].date())],
        "rebalances": int(len(rebal_dates)),
        "feature_counts": {"baseline": base_fc, "h1_macro": h1_fc},
        "baseline": {
            "qlib": base_qlib,
            "mvo_nt": _strip_eq(base_nt),
            "invvol_nt": _strip_eq(base_inv_nt),
        },
        "h1": {
            "idea_id": "qlib-us-macro-features-v1",
            "change_type": "A",
            "qlib": h1_qlib,
            "mvo_nt": _strip_eq(h1_nt),
            "invvol_nt": _strip_eq(h1_inv_nt),
            "paired_mvo_vs_base": paired_h1,
            "paired_invvol_vs_base": paired_h1_inv,
            "placebo_p": h1_placebo_p,
            "placebo_sharpe_mean": float(np.mean(h1_placebo_sharpes)) if h1_placebo_sharpes else None,
            "verdict": verdict_h1,
        },
        "h2": {
            "idea_id": "qlib-us-macro-regime-scale-v1",
            "change_type": "B",
            "scale_stats": {
                "mean": float(np.mean(scale_vals)),
                "min": float(np.min(scale_vals)),
                "max": float(np.max(scale_vals)),
                "pct_scaled_below_1": float(np.mean([v < 0.999 for v in scale_vals])),
            },
            "mvo_nt": _strip_eq(h2_nt),
            "paired_mvo_vs_base": paired_h2,
            "placebo_p": h2_placebo_p,
            "placebo_sharpe_mean": float(np.mean(h2_placebo_sharpes)) if h2_placebo_sharpes else None,
            "verdict": verdict_h2,
        },
    }


def _render_report(payload: dict[str, Any]) -> str:
    b = payload["baseline"]
    h1 = payload["h1"]
    h2 = payload["h2"]
    b_ic = (b["qlib"].get("val_neutral") or {}).get("rank_ic", 0.0)
    b_tr = (b["qlib"].get("val_tradable") or {}).get("rank_ic", 0.0)
    h1_ic = (h1["qlib"].get("val_neutral") or {}).get("rank_ic", 0.0)
    h1_tr = (h1["qlib"].get("val_tradable") or {}).get("rank_ic", 0.0)

    def _row(label: str, fc: str, ic_s: str, nt: dict[str, Any], pair_s: str, pp: float | None, v: str) -> str:
        pp_s = f"{pp:.4f}" if pp is not None else "-"
        return (
            f"| {label} | {fc} | {ic_s} | {nt['total_return']*100:+.2f}% | {nt['sharpe']:.3f} | "
            f"{nt['max_drawdown']*100:.2f}% | {nt['avg_turnover']:.3f} | {pair_s} | {pp_s} | **{v}** |"
        )

    p1 = h1["paired_mvo_vs_base"]
    p2 = h2["paired_mvo_vs_base"]
    def _fmt_pair(p: dict[str, Any]) -> str:
        if p.get("mean_diff_bps") is None:
            return "-"
        z_s = f"{p['z_week']:+.2f}" if p.get("z_week") is not None else "n/a"
        return f"{p['mean_diff_bps']:+.2f} bps/d (z={z_s})"
    p1_s = _fmt_pair(p1)
    p2_s = _fmt_pair(p2)

    lines = [
        "# US Macro & Cross-Asset Features (H1) + Regime Scaler (H2) S1 Report (2026-12-14)",
        "",
        f"- **Preregistration**: `docs/research/2026-12-14-us-macro-features-prereg.md` (`sha256: {payload['prereg_sha256']}`)",
        "- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader + QuantStats, `next_open`, 5 bps commission + 3 bps slippage, `holdout` strictly **SEALED**)",
        f"- **Val Window**: `{payload['val_window'][0]}` to `{payload['val_window'][1]}` (`{payload['rebalances']}` rebalances, `h={payload['horizon']}`)",
        f"- **Elapsed**: `{payload['elapsed_sec']:.2f}s`",
        "",
        "| Variant | Features | val_neutral / val_tradable IC | Total Ret | Sharpe | MaxDD | Avg Turnover | Paired vs Base | Placebo p | Verdict |",
        "|---|---|---|---|---|---|---|---|---|---|",
        _row("`Base` (ON/ID + MVO)", str(payload["feature_counts"]["baseline"]), f"{b_ic:.5f} / {b_tr:.5f}", b["mvo_nt"], "baseline", None, "-"),
        _row("`H1` (+20 Macro + MVO)", str(payload["feature_counts"]["h1_macro"]), f"{h1_ic:.5f} / {h1_tr:.5f}", h1["mvo_nt"], p1_s, h1["placebo_p"], h1["verdict"]),
        _row("`H2` (Base + Stress Scaler)", str(payload["feature_counts"]["baseline"]), f"{b_ic:.5f} / {b_tr:.5f}", h2["mvo_nt"], p2_s, h2["placebo_p"], h2["verdict"]),
        "",
        "## Diagnostic: InvVol Portfolio (No MVO)",
        "",
        f"- `Base InvVol`: Ret `{b['invvol_nt']['total_return']*100:+.2f}%`, Sharpe `{b['invvol_nt']['sharpe']:.3f}`, MaxDD `{b['invvol_nt']['max_drawdown']*100:.2f}%`",
        f"- `H1 InvVol`: Ret `{h1['invvol_nt']['total_return']*100:+.2f}%`, Sharpe `{h1['invvol_nt']['sharpe']:.3f}`, MaxDD `{h1['invvol_nt']['max_drawdown']*100:.2f}%`",
        f"- `H2 Scaler Stats`: mean=`{h2['scale_stats']['mean']:.3f}`, min=`{h2['scale_stats']['min']:.3f}`, max=`{h2['scale_stats']['max']:.3f}`, pct_scaled=`{h2['scale_stats']['pct_scaled_below_1']*100:.1f}%`",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run US Macro H1 + H2 S1 study")
    parser.add_argument("--root", default=str(REPO / "data/factor_mining"))
    parser.add_argument("--placebos", type=int, default=PLACEBO_DRAWS)
    parser.add_argument("--write-ledger", action="store_true")
    args = parser.parse_args(argv)

    sha = guard_prereg()
    t0 = time.monotonic()
    res = run_study(Path(args.root), placebos=args.placebos)
    elapsed = time.monotonic() - t0
    payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "prereg_sha256": sha,
        "elapsed_sec": elapsed,
        **res,
    }
    RESULTS_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    REPORT_MD.write_text(_render_report(payload), encoding="utf-8")

    if args.write_ledger:
        for key in ("h1", "h2"):
            item = payload[key]
            def _build(k: int, _prev: list, _item=item) -> dict[str, Any]:
                return {
                    "schema_version": 1,
                    "timestamp": payload["generated_at"],
                    "track": "fq_us",
                    "K": k,
                    "idea_id": _item["idea_id"],
                    "stage": "S1",
                    "change_type": _item["change_type"],
                    "baseline_version": payload["baseline_version"],
                    "verdict": _item["verdict"],
                    "prereg_sha256": sha,
                    "metrics": {
                        "sharpe": _item["mvo_nt"]["sharpe"],
                        "total_return": _item["mvo_nt"]["total_return"],
                        "max_drawdown": _item["mvo_nt"]["max_drawdown"],
                        "paired_bps_d": _item["paired_mvo_vs_base"].get("mean_diff_bps"),
                        "z_week": _item["paired_mvo_vs_base"].get("z_week"),
                        "placebo_p": _item["placebo_p"],
                    },
                }
            evolution_ledger.append_event(LEDGER, "fq_us", _build)
    print(json.dumps({
        "h1_verdict": payload["h1"]["verdict"],
        "h1_sharpe": payload["h1"]["mvo_nt"]["sharpe"],
        "base_sharpe": payload["baseline"]["mvo_nt"]["sharpe"],
        "h2_verdict": payload["h2"]["verdict"],
        "h2_sharpe": payload["h2"]["mvo_nt"]["sharpe"],
        "elapsed_sec": round(elapsed, 2),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
