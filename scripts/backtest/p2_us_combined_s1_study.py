"""Pre-registered US combined S1 study: Overnight/Intraday (176f) + Convex MVO.

Bound to:
  docs/research/2026-12-09-p2-us-combined-s1-prereg.md
  PREREG_SHA256 = 9e1667f512f0549b0495eb8499b36d690b75a36d07712f75fae775c37246704e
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
    nt_engine,
    p0_qlib_rank_mvo_s1_study as p0,
    p1_orthogonal_features_s1_study as p1,
)
from scripts.factor_mining import convex_mvo, panel, qlib_s1_study

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-09-p2-us-combined-s1-prereg.md"
PREREG_SHA256 = "9e1667f512f0549b0495eb8499b36d690b75a36d07712f75fae775c37246704e"
RESULTS_JSON = REPO / "docs/research/2026-12-09-p2-us-combined-s1-results.json"
REPORT_MD = REPO / "docs/research/2026-12-09-p2-us-combined-s1-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

SEED = 20261209
PLACEBO_DRAWS = 20


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def run_study(root: Path, *, placebos: int = PLACEBO_DRAWS) -> dict[str, Any]:
    setup = p0._market_setup(root, "us")
    panels_obj: panel.Panels = setup["panels"]
    h = int(setup["horizon"])
    active_cols: list[str] = setup["active_cols"]
    eval_mask_df: pd.DataFrame = setup["eval_mask_df"]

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

    base_scores, base_qlib, base_fc = p1._run_qlib_variant("us", root, h, panels_obj, active_cols)
    onid_scores, onid_qlib, onid_fc = p1._run_qlib_variant(
        "us", root, h, panels_obj, active_cols, include_overnight_intraday=True,
    )

    base_targets = p0._build_equity_stateless_invvol(base_scores, eval_mask_df, vol30_df, rebal_dates, setup["min_names"])
    onid_inv_targets = p0._build_equity_stateless_invvol(onid_scores, eval_mask_df, vol30_df, rebal_dates, setup["min_names"])
    onid_mvo_targets, mvo_diag = p0._build_mvo_targets(
        market="us",
        panels_obj=panels_obj,
        scores_df=onid_scores,
        eval_mask_df=eval_mask_df,
        vol30_df=vol30_df,
        beta60_df=beta60_df,
        bm_vol_sr=bm_vol_sr,
        rebal_dates=rebal_dates,
        min_names=setup["min_names"],
    )

    base_nt = p0._run_nt(setup=setup, frames=frames, targets=base_targets, val_dates=val_dates)
    onid_inv_nt = p0._run_nt(setup=setup, frames=frames, targets=onid_inv_targets, val_dates=val_dates)
    onid_mvo_nt = p0._run_nt(setup=setup, frames=frames, targets=onid_mvo_targets, val_dates=val_dates)

    paired_vs_base = qlib_s1_study._weekly_paired_stats(onid_mvo_nt["equity"], base_nt["equity"])
    paired_vs_onid_inv = qlib_s1_study._weekly_paired_stats(onid_mvo_nt["equity"], onid_inv_nt["equity"])

    placebo_sharpes: list[float] = []
    for idx in range(placebos):
        rng = np.random.default_rng(SEED + 5100 + idx)
        rnd_sc = p0._random_scores_df(onid_scores, rng)
        p_tgt, _ = p0._build_mvo_targets(
            market="us",
            panels_obj=panels_obj,
            scores_df=rnd_sc,
            eval_mask_df=eval_mask_df,
            vol30_df=vol30_df,
            beta60_df=beta60_df,
            bm_vol_sr=bm_vol_sr,
            rebal_dates=rebal_dates,
            min_names=setup["min_names"],
        )
        p_nt = p0._run_nt(setup=setup, frames=frames, targets=p_tgt, val_dates=val_dates)
        placebo_sharpes.append(float(p_nt["sharpe"]))

    placebo_p = (
        float(sum(1 for s in placebo_sharpes if s >= float(onid_mvo_nt["sharpe"])) + 1) / (len(placebo_sharpes) + 1)
        if placebo_sharpes
        else None
    )

    b_ic = float((base_qlib.get("val_neutral") or {}).get("rank_ic") or 0.0)
    c_ic = float((onid_qlib.get("val_neutral") or {}).get("rank_ic") or 0.0)
    b_trad = float((base_qlib.get("val_tradable") or {}).get("rank_ic") or 0.0)
    c_trad = float((onid_qlib.get("val_tradable") or {}).get("rank_ic") or 0.0)

    delta = paired_vs_base.get("mean_diff_bps")
    zw = paired_vs_base.get("z_week")
    sr_ok = float(onid_mvo_nt["sharpe"]) > float(base_nt["sharpe"])
    dd_ok = abs(float(onid_mvo_nt["max_drawdown"])) <= 0.25
    ic_ok = c_ic > b_ic and c_trad > b_trad
    if delta is None or float(delta) <= 0.0 or not sr_ok:
        verdict = "fail"
    elif ic_ok and dd_ok and zw is not None and float(zw) >= 1.65 and (placebo_p is None or placebo_p <= 0.10):
        verdict = "screen_pass"
    elif ic_ok and float(delta) > 0.0 and sr_ok:
        verdict = "partial"
    else:
        verdict = "fail"

    return {
        "track": "fq_us",
        "idea_id": "fq-us-qlib-onid-mvo-v1",
        "change_type": "B",
        "baseline_version": setup["baseline_ver"],
        "horizon": h,
        "val_window": [str(val_dates[0].date()), str(val_dates[-1].date())],
        "rebalances": int(len(rebal_dates)),
        "feature_counts": {"baseline": base_fc, "candidate": onid_fc},
        "baseline_qlib": base_qlib,
        "candidate_qlib": onid_qlib,
        "baseline_nt": p1._strip_eq(base_nt),
        "diagnostic_onid_invvol_nt": p1._strip_eq(onid_inv_nt),
        "candidate_onid_mvo_nt": p1._strip_eq(onid_mvo_nt),
        "mvo_diag": mvo_diag,
        "paired_vs_baseline": paired_vs_base,
        "diagnostic_mvo_vs_onid_invvol": paired_vs_onid_inv,
        "placebo": {
            "draws": placebos,
            "median_sharpe": round(float(np.median(placebo_sharpes)), 4) if placebo_sharpes else None,
            "p90_sharpe": round(float(np.quantile(placebo_sharpes, 0.90)), 4) if placebo_sharpes else None,
            "placebo_p": round(placebo_p, 4) if placebo_p is not None else None,
        },
        "verdict": verdict,
    }


def append_to_ledger(res: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> dict[str, Any] | None:
    dedupe_key = f"fq_us:{res['idea_id']}:{prereg_sha[:12]}"

    def _build(_k: int, previous: list[dict[str, Any]]) -> dict[str, Any]:
        if any(row.get("dedupe_key") == dedupe_key for row in previous):
            raise RuntimeError(f"duplicate:{dedupe_key}")
        return {
            "stage": "S1",
            "change_type": res["change_type"],
            "idea_id": res["idea_id"],
            "baseline_version": res["baseline_version"],
            "verdict": res["verdict"],
            "dedupe_key": dedupe_key,
            "prereg": str(PREREG.relative_to(REPO)),
            "prereg_sha256": prereg_sha,
            "report": str(REPORT_MD.relative_to(REPO)),
            "summary": {
                "horizon": res["horizon"],
                "val_window": res["val_window"],
                "baseline_nt": res["baseline_nt"],
                "diagnostic_onid_invvol_nt": res["diagnostic_onid_invvol_nt"],
                "candidate_onid_mvo_nt": res["candidate_onid_mvo_nt"],
                "paired_vs_baseline": res["paired_vs_baseline"],
                "diagnostic_mvo_vs_onid_invvol": res["diagnostic_mvo_vs_onid_invvol"],
                "placebo": res["placebo"],
                "verdict": res["verdict"],
            },
        }

    try:
        return evolution_ledger.append_event(ledger_path, "fq_us", _build)
    except RuntimeError as exc:
        if str(exc).startswith("duplicate:"):
            return None
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run pre-registered US combined S1 study")
    parser.add_argument("--root", default=str(REPO / "data/factor_mining"))
    parser.add_argument("--placebos", type=int, default=PLACEBO_DRAWS)
    parser.add_argument("--record-ledger", action="store_true")
    args = parser.parse_args(argv)

    prereg_sha = guard_prereg()
    t0 = time.monotonic()
    res = run_study(Path(args.root), placebos=int(args.placebos))
    payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "prereg": str(PREREG.relative_to(REPO)),
        "prereg_sha256": prereg_sha,
        "nt_version": nt_engine.nt_version(),
        "elapsed_sec": round(time.monotonic() - t0, 2),
        "result": res,
    }
    RESULTS_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    bnt = res["baseline_nt"]
    inv_nt = res["diagnostic_onid_invvol_nt"]
    cnt = res["candidate_onid_mvo_nt"]
    pr = res["paired_vs_baseline"]
    lines = [
        "# US Qlib Overnight/Intraday + Convex MVO Combined S1 Report (2026-12-09)",
        "",
        f"- **Preregistration**: `{payload['prereg']}` (`sha256: {prereg_sha}`)",
        f"- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader + QuantStats, `holdout` strictly **SEALED**)",
        f"- **Elapsed**: `{payload['elapsed_sec']}s`",
        "",
        "| Variant | Features | val_neutral / val_tradable IC | Total Ret | Sharpe | MaxDD | Avg Turnover | Paired vs Prod (z_week) | Placebo p | Verdict |",
        "|---|---|---|---|---|---|---|---|---|---|",
        f"| `B_prod_us` (Alpha158 + InvVol) | 158 | {res['baseline_qlib']['val_neutral']['rank_ic']} / {res['baseline_qlib']['val_tradable']['rank_ic']} | {bnt['total_return']:+.2%} | {bnt['sharpe']:.3f} | {bnt['max_drawdown']:.2%} | {bnt['avg_turnover']:.3f} | baseline | - | - |",
        f"| `Diag_onid_invvol` (ON/ID + InvVol) | 176 | {res['candidate_qlib']['val_neutral']['rank_ic']} / {res['candidate_qlib']['val_tradable']['rank_ic']} | {inv_nt['total_return']:+.2%} | {inv_nt['sharpe']:.3f} | {inv_nt['max_drawdown']:.2%} | {inv_nt['avg_turnover']:.3f} | diag | - | - |",
        f"| `C_onid_mvo` (ON/ID + Convex MVO) | 176 | {res['candidate_qlib']['val_neutral']['rank_ic']} / {res['candidate_qlib']['val_tradable']['rank_ic']} | {cnt['total_return']:+.2%} | {cnt['sharpe']:.3f} | {cnt['max_drawdown']:.2%} | {cnt['avg_turnover']:.3f} | {pr['mean_diff_bps']:+.2f} ({pr['z_week']:+.2f}) | {res['placebo']['placebo_p']} | **{res['verdict']}** |",
    ]
    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if args.record_ledger:
        ev = append_to_ledger(res, prereg_sha)
        print("Appended ledger event:" if ev else "Duplicate skipped")
    print(REPORT_MD.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
