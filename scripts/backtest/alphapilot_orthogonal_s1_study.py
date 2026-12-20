"""Pre-registered AlphaPilot Orthogonal Datasets S1 Study (US Events + Crypto OI/Spot).

Bound to:
  docs/research/2026-12-18-alphapilot-orthogonal-s1-prereg.md
  PREREG_SHA256 = b95f477a8151c1161c7831bbf97cea982f5eea49158de1d0e61cbe099a39da15

Hypotheses (4 primary trials: 2 on fq_us K=42,43 + 2 on fq_crypto K=47,48):
  AP-US1 (us_sue4):          +4 US earnings surprise / PEAD features on ON/ID + risk4 (180 -> 184f)
  AP-US2 (us_events7):       +7 US events features (SUE + Insider + Dividend) (180 -> 187f)
  AP-CR1 (crypto_oi7):       +7 Crypto OI & smart-money positioning features (164 -> 171f)
  AP-CR2 (crypto_oi_spot11): +11 Crypto OI + Spot-vs-Perp basis & flow features (164 -> 175f)

All backtests execute via scripts/backtest/nt_engine.py (NautilusTrader + QuantStats).
Holdout splits remain strictly sealed and untouched.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import tempfile
import time
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import (
    evolution_ledger,
    fq_crypto_yaml_s1_study as yaml_study,
    p0_qlib_rank_mvo_s1_study as p0,
    p1_orthogonal_features_s1_study as p1,
    us_macro_s1_study as m0,
)
from scripts.factor_mining import alphapilot_data, convex_mvo, panel, qlib_kernel, qlib_s1_study

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-18-alphapilot-orthogonal-s1-prereg.md"
PREREG_SHA256 = "b95f477a8151c1161c7831bbf97cea982f5eea49158de1d0e61cbe099a39da15"
RESULTS_JSON = REPO / "docs/research/2026-12-18-alphapilot-orthogonal-s1-results.json"
REPORT_MD = REPO / "docs/research/2026-12-18-alphapilot-orthogonal-s1-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

SEED = 20261218
PLACEBO_DRAWS = 20


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _strip_eq(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if k != "equity"}


def _run_qlib(
    market: str,
    root: Path,
    h: int,
    panels_obj: panel.Panels,
    active_cols: list[str],
    **kernel_kwargs: Any,
) -> tuple[pd.DataFrame, dict[str, Any], int]:
    with tempfile.TemporaryDirectory(prefix=f"nofx_ap_{market}_") as tmpdir:
        npz_path = Path(tmpdir) / f"{market}_scores.npz"
        q_out = qlib_kernel.run_qlib_market(
            market,
            root=root,
            horizon=h,
            include_fundamentals=False,
            score_model="LinearModel",
            seed=SEED,
            save_outputs=False,
            scores_out_npz=npz_path,
            **kernel_kwargs,
        )
        with np.load(npz_path, allow_pickle=False) as zf:
            lm_arr = zf["LinearModel"]
    scores_df = pd.DataFrame(lm_arr, index=panels_obj.mask.index, columns=panels_obj.mask.columns)[active_cols]
    lm_sum = next(m for m in q_out["summary"]["models"] if m["name"] == "LinearModel")
    feat_count = int(q_out["summary"]["feature_count"])
    return scores_df, lm_sum, feat_count


def run_us_section(root: Path, *, placebos: int = PLACEBO_DRAWS) -> dict[str, Any]:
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
        "baseline_ver": "qlib-us-linear-h5-onid-risk4-mvo",
    }
    h = 5
    splits = panel.make_splits(panels_obj.mask.index, h, panels_obj.windows)
    val_mask = splits["val"].to_numpy(dtype=bool)
    val_dates = panels_obj.mask.index[val_mask]
    val_start = int(np.flatnonzero(val_mask)[0])
    val_end = int(np.flatnonzero(val_mask)[-1])
    bt_end = min(len(panels_obj.mask.index) - 1, val_end + h + 1)
    bt_dates = panels_obj.mask.index[val_start : bt_end + 1]
    rebal_dates = val_dates[::h]

    close_sub = panels_obj.fields["close"][active_cols].astype(float)
    vol30_df, beta60_df, bm_vol_sr = convex_mvo.compute_causal_style_inputs(close_sub, panels_obj.benchmark_close)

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

    # Diagnostic survivorship check (non-K)
    surv_diag = alphapilot_data.us_index_membership_diagnostic(
        panels_obj.mask.columns,
        str(val_dates[0].date()),
        str(val_dates[-1].date()),
    )

    # Baseline: ON/ID + risk4 (180f)
    base_scores, base_qlib, base_fc = _run_qlib(
        "us", root, h, panels_obj, active_cols,
        include_overnight_intraday=True,
        include_macro=True,
        macro_subset="risk4",
        include_ap_events=False,
        preloaded_us_panels=preloaded,
    )
    base_mvo_targets, _ = p0._build_mvo_targets(
        market="us", panels_obj=panels_obj, scores_df=base_scores,
        eval_mask_df=eval_mask_df, vol30_df=vol30_df, beta60_df=beta60_df,
        bm_vol_sr=bm_vol_sr, rebal_dates=rebal_dates, min_names=setup["min_names"],
    )
    base_inv_targets = p0._build_equity_stateless_invvol(
        base_scores, eval_mask_df, vol30_df, rebal_dates, setup["min_names"],
    )
    base_nt = p0._run_nt(setup=setup, frames=frames, targets=base_mvo_targets, val_dates=val_dates)
    base_inv_nt = p0._run_nt(setup=setup, frames=frames, targets=base_inv_targets, val_dates=val_dates)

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

    us_specs = [
        ("ap_us1_sue4", "us_sue4", "qlib-us-ap-sue4-v1", "+4 US EPS Surprise / PEAD"),
        ("ap_us2_events7", "us_events7", "qlib-us-ap-events7-v1", "+7 US Events (SUE + Insider + Div)"),
    ]
    trials_out: dict[str, Any] = {}
    for key, subset, idea_id, label in us_specs:
        cand_scores, cand_qlib, cand_fc = _run_qlib(
            "us", root, h, panels_obj, active_cols,
            include_overnight_intraday=True,
            include_macro=True,
            macro_subset="risk4",
            include_ap_events=True,
            ap_events_subset=subset,
            preloaded_us_panels=preloaded,
        )
        cand_mvo_targets, _ = p0._build_mvo_targets(
            market="us", panels_obj=panels_obj, scores_df=cand_scores,
            eval_mask_df=eval_mask_df, vol30_df=vol30_df, beta60_df=beta60_df,
            bm_vol_sr=bm_vol_sr, rebal_dates=rebal_dates, min_names=setup["min_names"],
        )
        cand_inv_targets = p0._build_equity_stateless_invvol(
            cand_scores, eval_mask_df, vol30_df, rebal_dates, setup["min_names"],
        )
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
            "market": "us",
            "track": "fq_us",
            "subset": subset,
            "idea_id": idea_id,
            "label": label,
            "change_type": "A",
            "baseline_version": setup["baseline_ver"],
            "baseline_feature_count": base_fc,
            "candidate_feature_count": cand_fc,
            "added_features": cand_fc - base_fc,
            "baseline_qlib": base_qlib,
            "candidate_qlib": cand_qlib,
            "baseline_nt": _strip_eq(base_nt),
            "candidate_nt": _strip_eq(cand_nt),
            "baseline_invvol_nt": _strip_eq(base_inv_nt),
            "candidate_invvol_nt": _strip_eq(cand_inv_nt),
            "paired_vs_baseline": paired_mvo,
            "paired_invvol_vs_baseline": paired_inv,
            "placebo": {
                "draws": placebos,
                "median_sharpe": round(float(np.median(placebo_sharpes)), 4) if placebo_sharpes else None,
                "placebo_p": round(pp, 4) if pp is not None else None,
            },
            "verdict": verdict,
        }

    return {
        "val_window": [str(val_dates[0].date()), str(val_dates[-1].date())],
        "rebalances": int(len(rebal_dates)),
        "survivorship_diagnostic": surv_diag,
        "trials": trials_out,
    }


def run_crypto_section(root: Path, *, placebos: int = PLACEBO_DRAWS) -> dict[str, Any]:
    setup = p0._market_setup(root, "crypto")
    panels_obj: panel.Panels = setup["panels"]
    h = int(setup["horizon"])
    active_cols: list[str] = setup["active_cols"]

    splits = panel.make_splits(panels_obj.mask.index, h, panels_obj.windows)
    val_mask = splits["val"].to_numpy(dtype=bool)
    val_dates = panels_obj.mask.index[val_mask]
    rebal_dates = val_dates[::h]

    frames = yaml_study.frames_from_panels(panels_obj)
    build_invvol = lambda sc: p0._build_crypto_protected_invvol(panels_obj, sc, rebal_dates)

    base_scores, base_qlib, base_fc = _run_qlib(
        "crypto", root, h, panels_obj, active_cols,
        include_carry_plus=False,
        include_microstructure=False,
        include_ap_crypto=False,
    )
    base_targets = build_invvol(base_scores)
    base_nt = p0._run_nt(setup=setup, frames=frames, targets=base_targets, val_dates=val_dates)

    placebo_sharpes: list[float] = []
    for idx in range(placebos):
        rng = np.random.default_rng(SEED + 200 + idx)
        rnd_sc = p0._random_scores_df(base_scores, rng)
        p_tgt = build_invvol(rnd_sc)
        p_nt = p0._run_nt(setup=setup, frames=frames, targets=p_tgt, val_dates=val_dates)
        placebo_sharpes.append(float(p_nt["sharpe"]))

    cr_specs = [
        ("ap_cr1_oi7", "crypto_oi7", "qlib-crypto-ap-oi7-v1", "+7 Crypto OI & Smart-Money Positioning"),
        ("ap_cr2_oi_spot11", "crypto_oi_spot11", "qlib-crypto-ap-oi-spot11-v1", "+11 Crypto OI + Spot-Perp Basis & Flow"),
    ]
    trials_out: dict[str, Any] = {}
    for key, subset, idea_id, label in cr_specs:
        cand_scores, cand_qlib, cand_fc = _run_qlib(
            "crypto", root, h, panels_obj, active_cols,
            include_carry_plus=False,
            include_microstructure=False,
            include_ap_crypto=True,
            ap_crypto_subset=subset,
        )
        cand_targets = build_invvol(cand_scores)
        cand_nt = p0._run_nt(setup=setup, frames=frames, targets=cand_targets, val_dates=val_dates)
        paired = qlib_s1_study._weekly_paired_stats(cand_nt["equity"], base_nt["equity"])
        pp = (
            float(sum(1 for s in placebo_sharpes if s >= float(cand_nt["sharpe"])) + 1) / (len(placebo_sharpes) + 1)
            if placebo_sharpes else None
        )
        verdict = p1._classify_p1(
            market="crypto",
            base_qlib=base_qlib, cand_qlib=cand_qlib,
            base_nt=base_nt, cand_nt=cand_nt,
            paired=paired, placebo_p=pp,
        )
        trials_out[key] = {
            "market": "crypto",
            "track": "fq_crypto",
            "subset": subset,
            "idea_id": idea_id,
            "label": label,
            "change_type": "A",
            "baseline_version": setup["baseline_ver"],
            "baseline_feature_count": base_fc,
            "candidate_feature_count": cand_fc,
            "added_features": cand_fc - base_fc,
            "baseline_qlib": base_qlib,
            "candidate_qlib": cand_qlib,
            "baseline_nt": _strip_eq(base_nt),
            "candidate_nt": _strip_eq(cand_nt),
            "paired_vs_baseline": paired,
            "placebo": {
                "draws": placebos,
                "median_sharpe": round(float(np.median(placebo_sharpes)), 4) if placebo_sharpes else None,
                "placebo_p": round(pp, 4) if pp is not None else None,
            },
            "verdict": verdict,
        }

    return {
        "val_window": [str(val_dates[0].date()), str(val_dates[-1].date())],
        "rebalances": int(len(rebal_dates)),
        "trials": trials_out,
    }


def append_results_to_ledger(
    payload: dict[str, Any],
    prereg_sha: str,
    *,
    ledger_path: Path = LEDGER,
) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    all_trials: list[tuple[str, dict[str, Any]]] = []
    for sec in ("us", "crypto"):
        for k, tr in payload[sec]["trials"].items():
            all_trials.append((k, tr))

    for key, tr in all_trials:
        track = tr["track"]
        dedupe_key = f"{track}:{tr['idea_id']}:{prereg_sha[:12]}"
        bn = tr["baseline_nt"]
        cn = tr["candidate_nt"]
        paired = tr["paired_vs_baseline"]
        metrics_payload = {
            "base_rank_ic": round(float((tr["baseline_qlib"].get("val_neutral") or {}).get("rank_ic") or 0.0), 6),
            "cand_rank_ic": round(float((tr["candidate_qlib"].get("val_neutral") or {}).get("rank_ic") or 0.0), 6),
            "base_nt_sharpe": round(float(bn["sharpe"]), 4),
            "cand_nt_sharpe": round(float(cn["sharpe"]), 4),
            "base_nt_total_return": round(float(bn["total_return"]), 6),
            "cand_nt_total_return": round(float(cn["total_return"]), 6),
            "cand_nt_max_drawdown": round(float(cn["max_drawdown"]), 6),
            "paired_mean_diff_bps": paired.get("mean_diff_bps"),
            "paired_z_week": paired.get("z_week"),
            "placebo_p": (tr.get("placebo") or {}).get("placebo_p"),
        }

        def _build(
            _k: int,
            previous: list[dict[str, Any]],
            _ct=tr["change_type"],
            _id=tr["idea_id"],
            _bv=tr["baseline_version"],
            _v=tr["verdict"],
            _dk=dedupe_key,
            _ps=prereg_sha,
            _mp=metrics_payload,
        ) -> dict[str, Any]:
            if any(row.get("dedupe_key") == _dk for row in previous):
                raise RuntimeError(f"duplicate:{_dk}")
            return {
                "stage": "S1",
                "change_type": _ct,
                "idea_id": _id,
                "baseline_version": _bv,
                "verdict": _v,
                "dedupe_key": _dk,
                "prereg": str(PREREG.relative_to(REPO)),
                "prereg_sha256": _ps,
                "report": str(REPORT_MD.relative_to(REPO)),
                "metrics": _mp,
            }

        try:
            rec = evolution_ledger.append_event(ledger_path, track, _build)
            written.append(rec)
        except RuntimeError as exc:
            if not str(exc).startswith("duplicate:"):
                raise
    return written


def write_report(payload: dict[str, Any], path: Path) -> None:
    lines = [
        "# AlphaPilot Orthogonal Datasets S1 Validation Report (2026-12-18)",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-18-alphapilot-orthogonal-s1-prereg.md` (`SHA-256: {payload['prereg_sha256']}`)",
        f"- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader 1.222.0 + QuantStats, `SEED = {SEED}`, `PLACEBO_DRAWS = {payload['placebo_draws']}`, `holdout` strictly **SEALED**)",
        "",
        "## 1. US Equities (`fq_us`, Baseline = `ON/ID + risk4` 180f MVO)",
        f"- Validation Window: `{payload['us']['val_window'][0]}` -> `{payload['us']['val_window'][1]}` ({payload['us']['rebalances']} rebalances)",
        "",
        "| Trial | Subset | +Feats | Base -> Cand RankIC | Base -> Cand Ret (MVO) | Base -> Cand SR | Cand MaxDD | Paired bps/d (z_w) | Placebo p | Verdict |",
        "|---|---|---:|---|---|---|---|---|---:|---|",
    ]
    for key, tr in payload["us"]["trials"].items():
        b_ic = float((tr["baseline_qlib"].get("val_neutral") or {}).get("rank_ic") or 0.0)
        c_ic = float((tr["candidate_qlib"].get("val_neutral") or {}).get("rank_ic") or 0.0)
        bn, cn, p = tr["baseline_nt"], tr["candidate_nt"], tr["paired_vs_baseline"]
        pp = (tr.get("placebo") or {}).get("placebo_p")
        lines.append(
            f"| `{key}` | `{tr['subset']}` | +{tr['added_features']} | {b_ic:+.4f} -> {c_ic:+.4f} | "
            f"{bn['total_return']*100:+.2f}% -> {cn['total_return']*100:+.2f}% | "
            f"{bn['sharpe']:.3f} -> {cn['sharpe']:.3f} | {cn['max_drawdown']*100:.2f}% | "
            f"{p.get('mean_diff_bps'):+.2f} (z={p.get('z_week'):+.2f}) | {pp:.4f} | **{tr['verdict']}** |"
        )

    sd = payload["us"].get("survivorship_diagnostic") or {}
    if sd.get("available"):
        lines.extend([
            "",
            f"- **Survivorship Diagnostic (`index_members/us.parquet`)**: Panel has `{sd['panel_symbols']}` symbols; "
            f"`{sd['sp500_active_in_val']}` S&P 500 constituents were active during `val`, of which "
            f"`{sd['panel_in_sp500_active_val']}` are in our panel and `{sd['sp500_active_missing_from_panel']}` "
            f"are missing (sample: `{', '.join(sd.get('missing_sample') or [])}`).",
        ])

    lines.extend([
        "",
        "## 2. Crypto Perpetuals (`fq_crypto`, Baseline = `OHLCV + Funding/Prem` 164f Protected InvVol)",
        f"- Validation Window: `{payload['crypto']['val_window'][0]}` -> `{payload['crypto']['val_window'][1]}` ({payload['crypto']['rebalances']} rebalances)",
        "",
        "| Trial | Subset | +Feats | Base -> Cand RankIC | Base -> Cand Ret (NT) | Base -> Cand SR | Cand MaxDD | Paired bps/d (z_w) | Placebo p | Verdict |",
        "|---|---|---:|---|---|---|---|---|---:|---|",
    ])
    for key, tr in payload["crypto"]["trials"].items():
        b_ic = float((tr["baseline_qlib"].get("val_neutral") or {}).get("rank_ic") or 0.0)
        c_ic = float((tr["candidate_qlib"].get("val_neutral") or {}).get("rank_ic") or 0.0)
        bn, cn, p = tr["baseline_nt"], tr["candidate_nt"], tr["paired_vs_baseline"]
        pp = (tr.get("placebo") or {}).get("placebo_p")
        lines.append(
            f"| `{key}` | `{tr['subset']}` | +{tr['added_features']} | {b_ic:+.4f} -> {c_ic:+.4f} | "
            f"{bn['total_return']*100:+.2f}% -> {cn['total_return']*100:+.2f}% | "
            f"{bn['sharpe']:.3f} -> {cn['sharpe']:.3f} | {cn['max_drawdown']*100:.2f}% | "
            f"{p.get('mean_diff_bps'):+.2f} (z={p.get('z_week'):+.2f}) | {pp:.4f} | **{tr['verdict']}** |"
        )

    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(REPO / "data/factor_mining"))
    ap.add_argument("--placebos", type=int, default=PLACEBO_DRAWS)
    ap.add_argument("--append-ledger", action="store_true")
    args = ap.parse_args()

    t0 = time.monotonic()
    prereg_sha = guard_prereg()
    us_res = run_us_section(Path(args.root), placebos=args.placebos)
    cr_res = run_crypto_section(Path(args.root), placebos=args.placebos)
    payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "prereg_sha256": prereg_sha,
        "seed": SEED,
        "placebo_draws": args.placebos,
        "elapsed_sec": round(time.monotonic() - t0, 2),
        "us": us_res,
        "crypto": cr_res,
    }
    RESULTS_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report(payload, REPORT_MD)

    if args.append_ledger:
        written = append_results_to_ledger(payload, prereg_sha)
        print("Appended ledger events:", [(r.get("track"), r.get("idea_id"), r.get("K"), r.get("verdict")) for r in written])

    for sec in ("us", "crypto"):
        for k, tr in payload[sec]["trials"].items():
            bn, cn, p = tr["baseline_nt"], tr["candidate_nt"], tr["paired_vs_baseline"]
            print(
                f"[{sec}] {k}: ic={tr['baseline_qlib']['val_neutral']['rank_ic']:+.4f}->{tr['candidate_qlib']['val_neutral']['rank_ic']:+.4f} "
                f"ret={bn['total_return']*100:+.2f}%->{cn['total_return']*100:+.2f}% "
                f"sr={bn['sharpe']:.3f}->{cn['sharpe']:.3f} dd={cn['max_drawdown']*100:.2f}% "
                f"diff={p.get('mean_diff_bps'):+.2f}bps/d z={p.get('z_week'):+.2f} "
                f"placebo_p={tr['placebo']['placebo_p']:.4f} => {tr['verdict']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
