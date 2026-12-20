"""Pre-registered Crypto Order-Flow & Trade-Intensity Microstructure Features S1 Study.

Bound to:
  docs/research/2026-12-17-crypto-microstructure-prereg.md
  PREREG_SHA256 = abfaa34a21675bd66633055fc0e9ed201fe80a0304f6e6bddf2346164b2f29b5

Hypotheses (3 primary trials on fq_crypto K=43, 44, 45):
  H1 (micro12):   Full 12-feature order-flow + trade-intensity microstructure set
  H2 (ofi7):      Order-flow imbalance pillar only (7 features)
  H3 (activity5): Trade intensity & average trade size pillar only (5 features)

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
)
from scripts.factor_mining import panel, qlib_kernel, qlib_s1_study

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-17-crypto-microstructure-prereg.md"
PREREG_SHA256 = "abfaa34a21675bd66633055fc0e9ed201fe80a0304f6e6bddf2346164b2f29b5"
RESULTS_JSON = REPO / "docs/research/2026-12-17-crypto-microstructure-results.json"
REPORT_MD = REPO / "docs/research/2026-12-17-crypto-microstructure-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

SEED = 20261217
PLACEBO_DRAWS = 20


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _run_qlib_crypto(
    root: Path,
    h: int,
    panels_obj: panel.Panels,
    active_cols: list[str],
    **kernel_kwargs: Any,
) -> tuple[pd.DataFrame, dict[str, Any], int]:
    with tempfile.TemporaryDirectory(prefix="nofx_cmicro_") as tmpdir:
        npz_path = Path(tmpdir) / "crypto_scores.npz"
        q_out = qlib_kernel.run_qlib_market(
            "crypto",
            root=root,
            horizon=h,
            include_fundamentals=False,
            include_carry_plus=False,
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


def _strip_eq(m: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in m.items() if k != "equity"}


def run_study(root: Path, *, placebos: int = PLACEBO_DRAWS) -> dict[str, Any]:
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

    base_scores, base_qlib, base_fc = _run_qlib_crypto(
        root, h, panels_obj, active_cols, include_microstructure=False,
    )
    base_targets = build_invvol(base_scores)
    base_nt = p0._run_nt(setup=setup, frames=frames, targets=base_targets, val_dates=val_dates)

    placebo_sharpes: list[float] = []
    for idx in range(placebos):
        rng = np.random.default_rng(SEED + 5100 + idx)
        rnd_sc = p0._random_scores_df(base_scores, rng)
        p_tgt = build_invvol(rnd_sc)
        p_nt = p0._run_nt(setup=setup, frames=frames, targets=p_tgt, val_dates=val_dates)
        placebo_sharpes.append(float(p_nt["sharpe"]))

    trials_spec = [
        ("h1_micro12", "qlib-crypto-micro12-v1", "micro12"),
        ("h2_ofi7", "qlib-crypto-ofi7-v1", "ofi7"),
        ("h3_activity5", "qlib-crypto-activity5-v1", "activity5"),
    ]

    trials_out: dict[str, Any] = {}
    for key, idea_id, subset in trials_spec:
        cand_scores, cand_qlib, cand_fc = _run_qlib_crypto(
            root, h, panels_obj, active_cols,
            include_microstructure=True,
            microstructure_subset=subset,
        )
        cand_targets = build_invvol(cand_scores)
        cand_nt = p0._run_nt(setup=setup, frames=frames, targets=cand_targets, val_dates=val_dates)
        paired = qlib_s1_study._weekly_paired_stats(cand_nt["equity"], base_nt["equity"])
        placebo_p = (
            float(sum(1 for s in placebo_sharpes if s >= float(cand_nt["sharpe"])) + 1) / (len(placebo_sharpes) + 1)
            if placebo_sharpes
            else None
        )
        verdict = p1._classify_p1(
            market="crypto",
            base_qlib=base_qlib,
            cand_qlib=cand_qlib,
            base_nt=base_nt,
            cand_nt=cand_nt,
            paired=paired,
            placebo_p=placebo_p,
        )
        trials_out[key] = {
            "market": "crypto",
            "track": "fq_crypto",
            "idea_id": idea_id,
            "subset": subset,
            "change_type": "A",
            "horizon": h,
            "baseline_version": setup["baseline_ver"],
            "val_window": [str(val_dates[0].date()), str(val_dates[-1].date())],
            "rebalances": int(len(rebal_dates)),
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
                "p90_sharpe": round(float(np.quantile(placebo_sharpes, 0.90)), 4) if placebo_sharpes else None,
                "placebo_p": round(placebo_p, 4) if placebo_p is not None else None,
            },
            "verdict": verdict,
        }
    return trials_out


def append_results_to_ledger(
    payload: dict[str, Any],
    prereg_sha: str,
    *,
    ledger_path: Path = LEDGER,
) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    for key in ("h1_micro12", "h2_ofi7", "h3_activity5"):
        tr = payload["trials"][key]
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
        "# Crypto Order-Flow & Trade-Intensity Microstructure S1 Report",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-17-crypto-microstructure-prereg.md` (`SHA-256: {payload['prereg_sha256']}`)",
        f"- **Engine**: NautilusTrader + QuantStats (`scripts/backtest/nt_engine.py`), `SEED = {SEED}`, `PLACEBO_DRAWS = {payload['placebo_draws']}`",
        "",
        "## Summary Table (OOS Validation Window)",
        "",
        "| Trial | Subset | +Feats | Base RankIC | Cand RankIC | Base Ret | Cand Ret | Base SR | Cand SR | Cand MaxDD | Paired bps/d (z_w) | Placebo p | Verdict |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---|",
    ]
    for key, tr in payload["trials"].items():
        b_ic = float((tr["baseline_qlib"].get("val_neutral") or {}).get("rank_ic") or 0.0)
        c_ic = float((tr["candidate_qlib"].get("val_neutral") or {}).get("rank_ic") or 0.0)
        bn = tr["baseline_nt"]
        cn = tr["candidate_nt"]
        p = tr["paired_vs_baseline"]
        pp = (tr.get("placebo") or {}).get("placebo_p")
        lines.append(
            f"| `{key}` | `{tr['subset']}` | +{tr['added_features']} | {b_ic:+.4f} | {c_ic:+.4f} | "
            f"{bn['total_return']*100:+.2f}% | {cn['total_return']*100:+.2f}% | "
            f"{bn['sharpe']:.3f} | {cn['sharpe']:.3f} | {cn['max_drawdown']*100:.2f}% | "
            f"{p.get('mean_diff_bps'):+.2f} (z={p.get('z_week'):+.2f}) | "
            f"{pp:.4f} | **{tr['verdict']}** |"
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
    trials = run_study(Path(args.root), placebos=args.placebos)
    payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "prereg_sha256": prereg_sha,
        "seed": SEED,
        "placebo_draws": args.placebos,
        "elapsed_sec": round(time.monotonic() - t0, 2),
        "trials": trials,
    }
    RESULTS_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report(payload, REPORT_MD)

    if args.append_ledger:
        written = append_results_to_ledger(payload, prereg_sha)
        print("Appended ledger events:", [(r.get("idea_id"), r.get("K"), r.get("verdict")) for r in written])

    for k, tr in trials.items():
        bn, cn, p = tr["baseline_nt"], tr["candidate_nt"], tr["paired_vs_baseline"]
        print(
            f"{k}: ic={tr['baseline_qlib']['val_neutral']['rank_ic']:+.4f}->{tr['candidate_qlib']['val_neutral']['rank_ic']:+.4f} "
            f"ret={bn['total_return']*100:+.2f}%->{cn['total_return']*100:+.2f}% "
            f"sr={bn['sharpe']:.3f}->{cn['sharpe']:.3f} dd={cn['max_drawdown']*100:.2f}% "
            f"diff={p.get('mean_diff_bps'):+.2f}bps/d z={p.get('z_week'):+.2f} "
            f"placebo_p={tr['placebo']['placebo_p']:.4f} => {tr['verdict']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
