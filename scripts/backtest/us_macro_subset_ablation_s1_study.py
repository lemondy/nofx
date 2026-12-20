"""Pre-registered US Daily High-SNR Macro Subset Ablation S1 Study (A1/A2/A3).

Bound to:
  docs/research/2026-12-15-us-macro-subset-ablation-prereg.md
  PREREG_SHA256 = 7833f94039fe6a32b96bb3664d8267002ca4c4f8f0a416ce99445796d4a2ad2a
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
    us_macro_s1_study as m0,
)
from scripts.factor_mining import convex_mvo, panel, qlib_kernel, qlib_s1_study

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-15-us-macro-subset-ablation-prereg.md"
PREREG_SHA256 = "7833f94039fe6a32b96bb3664d8267002ca4c4f8f0a416ce99445796d4a2ad2a"
RESULTS_JSON = REPO / "docs/research/2026-12-15-us-macro-subset-ablation-results.json"
REPORT_MD = REPO / "docs/research/2026-12-15-us-macro-subset-ablation-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

SEED = 20261215
PLACEBO_DRAWS = 20

TRIALS = (
    ("a1", "rates4", "qlib-us-macro-rates-v1", "A1 (rates4: 10Y/2Y Beta + Shock5/20)"),
    ("a2", "risk4", "qlib-us-macro-risk-v1", "A2 (risk4: VIX Beta/Shock5 + Credit/DXY Beta)"),
    ("a3", "core6", "qlib-us-macro-core6-v1", "A3 (core6: 10Y/Shock5 + VIX/Credit/DXY/Oil)"),
)


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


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
        "baseline_ver": "qlib-us-linear-h5-onid-mvo",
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

    # Baseline: 176f
    base_scores, base_qlib, base_fc = p1._run_qlib_variant(
        "us", root, h, panels_obj, active_cols,
        include_overnight_intraday=True, include_macro=False,
        preloaded_us_panels=preloaded,
    )
    base_mvo_targets, _ = p0._build_mvo_targets(
        market="us", panels_obj=panels_obj, scores_df=base_scores,
        eval_mask_df=eval_mask_df, vol30_df=vol30_df, beta60_df=beta60_df,
        bm_vol_sr=bm_vol_sr, rebal_dates=rebal_dates, min_names=setup["min_names"],
    )
    base_inv_targets = p0._build_equity_stateless_invvol(base_scores, eval_mask_df, vol30_df, rebal_dates, setup["min_names"])
    base_nt = p0._run_nt(setup=setup, frames=frames, targets=base_mvo_targets, val_dates=val_dates)
    base_inv_nt = p0._run_nt(setup=setup, frames=frames, targets=base_inv_targets, val_dates=val_dates)

    # Shared matched random-score MVO placebo null distribution (N=20)
    placebo_sharpes: list[float] = []
    for idx in range(placebos):
        rng = np.random.default_rng(SEED + 100 + idx)
        rnd_sc = p0._random_scores_df(base_scores, rng)
        p_tgt, _ = p0._build_mvo_targets(
            market="us", panels_obj=panels_obj, scores_df=rnd_sc,
            eval_mask_df=eval_mask_df, vol30_df=vol30_df, beta60_df=beta60_df,
            bm_vol_sr=bm_vol_sr, rebal_dates=rebal_dates, min_names=setup["min_names"],
        )
        p_nt = p0._run_nt(setup=setup, frames=frames, targets=p_tgt, val_dates=val_dates)
        placebo_sharpes.append(float(p_nt["sharpe"]))

    def _strip_eq(d: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in d.items() if k != "equity"}

    trials_out: dict[str, Any] = {}
    for key, subset, idea_id, label in TRIALS:
        cand_scores, cand_qlib, cand_fc = p1._run_qlib_variant(
            "us", root, h, panels_obj, active_cols,
            include_overnight_intraday=True, include_macro=True,
            macro_subset=subset,
            preloaded_us_panels=preloaded,
        )
        cand_mvo_targets, _ = p0._build_mvo_targets(
            market="us", panels_obj=panels_obj, scores_df=cand_scores,
            eval_mask_df=eval_mask_df, vol30_df=vol30_df, beta60_df=beta60_df,
            bm_vol_sr=bm_vol_sr, rebal_dates=rebal_dates, min_names=setup["min_names"],
        )
        cand_inv_targets = p0._build_equity_stateless_invvol(cand_scores, eval_mask_df, vol30_df, rebal_dates, setup["min_names"])
        cand_nt = p0._run_nt(setup=setup, frames=frames, targets=cand_mvo_targets, val_dates=val_dates)
        cand_inv_nt = p0._run_nt(setup=setup, frames=frames, targets=cand_inv_targets, val_dates=val_dates)

        paired_mvo = qlib_s1_study._weekly_paired_stats(cand_nt["equity"], base_nt["equity"])
        paired_inv = qlib_s1_study._weekly_paired_stats(cand_inv_nt["equity"], base_inv_nt["equity"])
        pp = (
            float(sum(1 for s in placebo_sharpes if s >= float(cand_nt["sharpe"])) + 1) / (len(placebo_sharpes) + 1)
            if placebo_sharpes else None
        )
        verdict = m0._classify_h1(
            base_qlib=base_qlib, cand_qlib=cand_qlib,
            base_nt=base_nt, cand_nt=cand_nt,
            paired=paired_mvo, placebo_p=pp,
        )
        trials_out[key] = {
            "subset": subset,
            "idea_id": idea_id,
            "label": label,
            "change_type": "A",
            "feature_count": cand_fc,
            "qlib": cand_qlib,
            "mvo_nt": _strip_eq(cand_nt),
            "invvol_nt": _strip_eq(cand_inv_nt),
            "paired_mvo_vs_base": paired_mvo,
            "paired_invvol_vs_base": paired_inv,
            "placebo_p": pp,
            "verdict": verdict,
        }

    return {
        "track": "fq_us",
        "baseline_version": setup["baseline_ver"],
        "horizon": h,
        "val_window": [str(val_dates[0].date()), str(val_dates[-1].date())],
        "rebalances": int(len(rebal_dates)),
        "placebo_sharpe_mean": float(np.mean(placebo_sharpes)) if placebo_sharpes else None,
        "baseline": {
            "feature_count": base_fc,
            "qlib": base_qlib,
            "mvo_nt": _strip_eq(base_nt),
            "invvol_nt": _strip_eq(base_inv_nt),
        },
        "trials": trials_out,
    }


def _fmt_pair(p: dict[str, Any]) -> str:
    if p.get("mean_diff_bps") is None:
        return "-"
    z_s = f"{p['z_week']:+.2f}" if p.get("z_week") is not None else "n/a"
    return f"{p['mean_diff_bps']:+.2f} bps/d (z={z_s})"


def _render_report(payload: dict[str, Any]) -> str:
    b = payload["baseline"]
    b_ic = (b["qlib"].get("val_neutral") or {}).get("rank_ic", 0.0)
    b_tr = (b["qlib"].get("val_tradable") or {}).get("rank_ic", 0.0)

    def _row(label: str, fc: int, ic_s: str, nt: dict[str, Any], pair_s: str, pp: float | None, v: str) -> str:
        pp_s = f"{pp:.4f}" if pp is not None else "-"
        return (
            f"| {label} | {fc} | {ic_s} | {nt['total_return']*100:+.2f}% | {nt['sharpe']:.3f} | "
            f"{nt['max_drawdown']*100:.2f}% | {nt['avg_turnover']:.3f} | {pair_s} | {pp_s} | **{v}** |"
        )

    lines = [
        "# US Daily High-SNR Macro Subset Ablation S1 Report (2026-12-15)",
        "",
        f"- **Preregistration**: `docs/research/2026-12-15-us-macro-subset-ablation-prereg.md` (`sha256: {payload['prereg_sha256']}`)",
        "- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader + QuantStats, `next_open`, 5 bps commission + 3 bps slippage, `holdout` strictly **SEALED**)",
        f"- **Val Window**: `{payload['val_window'][0]}` to `{payload['val_window'][1]}` (`{payload['rebalances']}` rebalances, `h={payload['horizon']}`)",
        f"- **Elapsed**: `{payload['elapsed_sec']:.2f}s`",
        "",
        "| Variant | Features | val_neutral / val_tradable IC | Total Ret | Sharpe | MaxDD | Avg Turnover | Paired vs Base | Placebo p | Verdict |",
        "|---|---|---|---|---|---|---|---|---|---|",
        _row("`Base` (ON/ID + MVO)", b["feature_count"], f"{b_ic:.5f} / {b_tr:.5f}", b["mvo_nt"], "baseline", None, "-"),
    ]
    for key, _, _, _ in TRIALS:
        t = payload["trials"][key]
        t_ic = (t["qlib"].get("val_neutral") or {}).get("rank_ic", 0.0)
        t_tr = (t["qlib"].get("val_tradable") or {}).get("rank_ic", 0.0)
        lines.append(_row(
            f"`{t['label']}`", t["feature_count"], f"{t_ic:.5f} / {t_tr:.5f}",
            t["mvo_nt"], _fmt_pair(t["paired_mvo_vs_base"]), t["placebo_p"], t["verdict"],
        ))
    lines.extend([
        "",
        "## Diagnostic: InvVol Portfolio (No MVO)",
        "",
        f"- `Base InvVol`: Ret `{b['invvol_nt']['total_return']*100:+.2f}%`, Sharpe `{b['invvol_nt']['sharpe']:.3f}`, MaxDD `{b['invvol_nt']['max_drawdown']*100:.2f}%`",
    ])
    for key, _, _, _ in TRIALS:
        t = payload["trials"][key]
        iv = t["invvol_nt"]
        lines.append(
            f"- `{t['label']} InvVol`: Ret `{iv['total_return']*100:+.2f}%`, Sharpe `{iv['sharpe']:.3f}`, "
            f"MaxDD `{iv['max_drawdown']*100:.2f}%`, Paired `{_fmt_pair(t['paired_invvol_vs_base'])}`"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run US Macro Subset Ablation S1 study")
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
        for key, _, _, _ in TRIALS:
            item = payload["trials"][key]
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
                        "val_neutral_ic": (_item["qlib"].get("val_neutral") or {}).get("rank_ic"),
                        "val_tradable_ic": (_item["qlib"].get("val_tradable") or {}).get("rank_ic"),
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
        "base_sharpe": payload["baseline"]["mvo_nt"]["sharpe"],
        "trials": {
            k: {
                "verdict": payload["trials"][k]["verdict"],
                "val_neutral_ic": (payload["trials"][k]["qlib"].get("val_neutral") or {}).get("rank_ic"),
                "sharpe": payload["trials"][k]["mvo_nt"]["sharpe"],
                "paired_bps_d": payload["trials"][k]["paired_mvo_vs_base"].get("mean_diff_bps"),
                "z_week": payload["trials"][k]["paired_mvo_vs_base"].get("z_week"),
            }
            for k, _, _, _ in TRIALS
        },
        "elapsed_sec": round(elapsed, 2),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
