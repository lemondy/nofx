"""Pre-registered P1 S1 study: Orthogonal Non-OHLCV & Microstructure Feature Upgrades.

Bound to:
  docs/research/2026-12-09-p1-orthogonal-features-prereg.md
  PREREG_SHA256 = 659102fe3ecc45f3dd335beba8578954e61c271ad841cbd054cc1b859d3b75bd

Hypotheses (4 primary trials across fq_us, fq_hk, fq_crypto):
  P1-H1 (fq_us K=28):     Overnight vs Intraday Return Decomposition (+18 features)
  P1-H2 (fq_hk K=8):      HK Overnight vs Intraday Return Decomposition (+18 features)
  P1-H3 (fq_hk K=9):      HK Cross-Market US-ADR & US-Tech Lead-Lag (+8 features, us_date < hk_date)
  P1-H4 (fq_crypto K=31): Crypto Carry, Basis Reversion & Crowding Interactions (+10 features)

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
    ls_selection_upgrade_s1_study as ls_up,
    nt_engine,
    p0_qlib_rank_mvo_s1_study as p0,
)
from scripts.factor_mining import convex_mvo, panel, qlib_kernel, qlib_s1_study

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-09-p1-orthogonal-features-prereg.md"
PREREG_SHA256 = "659102fe3ecc45f3dd335beba8578954e61c271ad841cbd054cc1b859d3b75bd"
RESULTS_JSON = REPO / "docs/research/2026-12-09-p1-orthogonal-features-results.json"
REPORT_MD = REPO / "docs/research/2026-12-09-p1-orthogonal-features-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

SEED = 20261209
PLACEBO_DRAWS = 20


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _run_qlib_variant(
    market: str,
    root: Path,
    h: int,
    panels_obj: panel.Panels,
    active_cols: list[str],
    **kernel_kwargs: Any,
) -> tuple[pd.DataFrame, dict[str, Any], int]:
    with tempfile.TemporaryDirectory(prefix=f"nofx_p1_{market}_") as tmpdir:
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


def _classify_p1(
    *,
    market: str,
    base_qlib: dict[str, Any],
    cand_qlib: dict[str, Any],
    base_nt: dict[str, Any],
    cand_nt: dict[str, Any],
    paired: dict[str, Any],
    placebo_p: float | None,
) -> str:
    b_ic = float((base_qlib.get("val_neutral") or {}).get("rank_ic") or 0.0)
    c_ic = float((cand_qlib.get("val_neutral") or {}).get("rank_ic") or 0.0)
    if c_ic <= 0.0:
        return "fail"
    if market == "us":
        c_trad_ic = float((cand_qlib.get("val_tradable") or {}).get("rank_ic") or 0.0)
        if c_trad_ic <= 0.0:
            return "fail"

    delta = paired.get("mean_diff_bps")
    cand_sr = float(cand_nt["sharpe"])
    base_sr = float(base_nt["sharpe"])
    cand_dd = abs(float(cand_nt["max_drawdown"]))
    base_dd = abs(float(base_nt["max_drawdown"]))
    z_week = paired.get("z_week")

    if delta is None or float(delta) <= 0.0:
        return "fail"

    ic_beats = c_ic > b_ic
    sr_beats = cand_sr > base_sr
    if not sr_beats and not ic_beats:
        return "fail"

    dd_ok = cand_dd <= 0.25 or cand_dd <= base_dd
    z_ok = z_week is not None and float(z_week) >= 1.65
    placebo_ok = True if placebo_p is None else (placebo_p <= 0.10)
    if ic_beats and sr_beats and dd_ok and z_ok and placebo_ok:
        return "screen_pass"
    if (ic_beats and float(delta) > 0.0) or (sr_beats and float(delta) > 0.0):
        return "partial"
    return "fail"


def _strip_eq(m: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in m.items() if k != "equity"}


def run_all_p1(root: Path, *, placebos: int = PLACEBO_DRAWS) -> dict[str, Any]:
    trials_spec = [
        ("us", "p1_h1_us_on_id", "qlib-us-overnight-intraday-v1", {"include_overnight_intraday": True}),
        ("hk", "p1_h2_hk_on_id", "qlib-hk-overnight-intraday-v1", {"include_overnight_intraday": True}),
        ("hk", "p1_h3_hk_adr", "qlib-hk-adr-leadlag-v1", {"include_adr_leadlag": True}),
        ("crypto", "p1_h4_crypto_carry", "qlib-crypto-carry-basis-v1", {"include_carry_plus": True}),
    ]

    market_ctx: dict[str, dict[str, Any]] = {}
    for market in ("us", "hk", "crypto"):
        setup = p0._market_setup(root, market)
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
        vol30_df, _, _ = convex_mvo.compute_causal_style_inputs(close_sub, panels_obj.benchmark_close)
        if market == "crypto":
            frames = yaml_study.frames_from_panels(panels_obj)
            build_invvol = lambda sc, _po=panels_obj, _rd=rebal_dates: p0._build_crypto_protected_invvol(_po, sc, _rd)
        else:
            frames = {}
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
            build_invvol = lambda sc, _em=eval_mask_df, _v=vol30_df, _rd=rebal_dates, _mn=setup["min_names"]: p0._build_equity_stateless_invvol(
                sc, _em, _v, _rd, _mn,
            )

        base_scores, base_qlib, base_fc = _run_qlib_variant(market, root, h, panels_obj, active_cols)
        base_targets = build_invvol(base_scores)
        base_nt = p0._run_nt(setup=setup, frames=frames, targets=base_targets, val_dates=val_dates)

        placebo_sharpes: list[float] = []
        offset = {"us": 4100, "hk": 4200, "crypto": 4300}[market]
        for idx in range(placebos):
            rng = np.random.default_rng(SEED + offset + idx)
            rnd_sc = p0._random_scores_df(base_scores, rng)
            p_tgt = build_invvol(rnd_sc)
            p_nt = p0._run_nt(setup=setup, frames=frames, targets=p_tgt, val_dates=val_dates)
            placebo_sharpes.append(float(p_nt["sharpe"]))

        market_ctx[market] = {
            "setup": setup,
            "panels": panels_obj,
            "h": h,
            "active_cols": active_cols,
            "val_dates": val_dates,
            "rebal_dates": rebal_dates,
            "frames": frames,
            "build_invvol": build_invvol,
            "base_qlib": base_qlib,
            "base_feature_count": base_fc,
            "base_nt": base_nt,
            "placebo_sharpes": placebo_sharpes,
        }

    trials_out: dict[str, Any] = {}
    for market, key, idea_id, kwargs in trials_spec:
        ctx = market_ctx[market]
        cand_scores, cand_qlib, cand_fc = _run_qlib_variant(
            market, root, ctx["h"], ctx["panels"], ctx["active_cols"], **kwargs,
        )
        cand_targets = ctx["build_invvol"](cand_scores)
        cand_nt = p0._run_nt(setup=ctx["setup"], frames=ctx["frames"], targets=cand_targets, val_dates=ctx["val_dates"])
        paired = qlib_s1_study._weekly_paired_stats(cand_nt["equity"], ctx["base_nt"]["equity"])
        pool = ctx["placebo_sharpes"]
        placebo_p = (float(sum(1 for s in pool if s >= float(cand_nt["sharpe"])) + 1) / (len(pool) + 1)) if pool else None
        verdict = _classify_p1(
            market=market,
            base_qlib=ctx["base_qlib"],
            cand_qlib=cand_qlib,
            base_nt=ctx["base_nt"],
            cand_nt=cand_nt,
            paired=paired,
            placebo_p=placebo_p,
        )
        trials_out[key] = {
            "market": market,
            "track": f"fq_{market}",
            "idea_id": idea_id,
            "change_type": "A",
            "horizon": ctx["h"],
            "baseline_version": ctx["setup"]["baseline_ver"],
            "val_window": [str(ctx["val_dates"][0].date()), str(ctx["val_dates"][-1].date())],
            "rebalances": int(len(ctx["rebal_dates"])),
            "baseline_feature_count": ctx["base_feature_count"],
            "candidate_feature_count": cand_fc,
            "baseline_qlib": ctx["base_qlib"],
            "candidate_qlib": cand_qlib,
            "baseline_nt": _strip_eq(ctx["base_nt"]),
            "candidate_nt": _strip_eq(cand_nt),
            "paired_vs_baseline": paired,
            "placebo": {
                "draws": placebos,
                "median_sharpe": round(float(np.median(pool)), 4) if pool else None,
                "p90_sharpe": round(float(np.quantile(pool, 0.90)), 4) if pool else None,
                "placebo_p": round(placebo_p, 4) if placebo_p is not None else None,
            },
            "verdict": verdict,
        }
    return trials_out


def append_results_to_ledger(payload: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    for key in ("p1_h1_us_on_id", "p1_h2_hk_on_id", "p1_h3_hk_adr", "p1_h4_crypto_carry"):
        sub = payload["trials"][key]
        track = sub["track"]
        dedupe_key = f"{track}:{sub['idea_id']}:{prereg_sha[:12]}"
        summary_payload = {
            "horizon": sub["horizon"],
            "val_window": sub["val_window"],
            "baseline_feature_count": sub["baseline_feature_count"],
            "candidate_feature_count": sub["candidate_feature_count"],
            "baseline_val_neutral": (sub["baseline_qlib"] or {}).get("val_neutral"),
            "candidate_val_neutral": (sub["candidate_qlib"] or {}).get("val_neutral"),
            "baseline_val_tradable": (sub["baseline_qlib"] or {}).get("val_tradable"),
            "candidate_val_tradable": (sub["candidate_qlib"] or {}).get("val_tradable"),
            "baseline_nt": sub["baseline_nt"],
            "candidate_nt": sub["candidate_nt"],
            "paired_vs_baseline": sub["paired_vs_baseline"],
            "placebo": sub["placebo"],
            "verdict": sub["verdict"],
        }

        def _build(
            _k: int,
            previous: list[dict[str, Any]],
            _ct=sub["change_type"],
            _id=sub["idea_id"],
            _bv=sub["baseline_version"],
            _v=sub["verdict"],
            _dk=dedupe_key,
            _ps=prereg_sha,
            _sp=summary_payload,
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
                "summary": _sp,
            }

        try:
            ev = evolution_ledger.append_event(ledger_path, track, _build)
            written.append(ev)
        except RuntimeError as exc:
            if not str(exc).startswith("duplicate:"):
                raise
    return written


def write_markdown_report(payload: dict[str, Any], *, path: Path = REPORT_MD) -> None:
    lines = [
        "# P1 S1 Study Report: Orthogonal Non-OHLCV & Microstructure Features (2026-12-09)",
        "",
        f"- **Preregistration**: `{payload['prereg']}` (`sha256: {payload['prereg_sha256']}`)",
        f"- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader + QuantStats, `next_open`, 5 bps commission + 3 bps slippage, `holdout` strictly **SEALED**)",
        f"- **Elapsed**: `{payload['elapsed_sec']}s`",
        "",
        "| Market | Trial (Features) | Base -> Cand val_neutral IC (val_tradable IC) | Base NT (Ret / SR / DD) | Cand NT (Ret / SR / DD) | Paired bps/d (z_week) | Placebo p | Verdict |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for key in ("p1_h1_us_on_id", "p1_h2_hk_on_id", "p1_h3_hk_adr", "p1_h4_crypto_carry"):
        sub = payload["trials"][key]
        bic = ((sub["baseline_qlib"] or {}).get("val_neutral") or {}).get("rank_ic")
        cic = ((sub["candidate_qlib"] or {}).get("val_neutral") or {}).get("rank_ic")
        btic = ((sub["baseline_qlib"] or {}).get("val_tradable") or {}).get("rank_ic")
        ctic = ((sub["candidate_qlib"] or {}).get("val_tradable") or {}).get("rank_ic")
        bnt, cnt = sub["baseline_nt"], sub["candidate_nt"]
        pr = sub["paired_vs_baseline"]
        d_bps, zw = pr.get("mean_diff_bps"), pr.get("z_week")
        pr_str = f"{d_bps:+.2f} ({zw:+.2f})" if d_bps is not None and zw is not None else "n/a"
        lines.append(
            f"| `{sub['market']}` (h={sub['horizon']}) | `{sub['idea_id']}` ({sub['baseline_feature_count']}->{sub['candidate_feature_count']}) | "
            f"{bic} -> {cic} ({btic} -> {ctic}) | "
            f"{bnt['total_return']:+.2%} / {bnt['sharpe']:.3f} / {bnt['max_drawdown']:.2%} | "
            f"{cnt['total_return']:+.2%} / {cnt['sharpe']:.3f} / {cnt['max_drawdown']:.2%} | "
            f"{pr_str} | {sub['placebo'].get('placebo_p')} | **{sub['verdict']}** |"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run pre-registered P1 S1 study")
    parser.add_argument("--root", default=str(REPO / "data/factor_mining"))
    parser.add_argument("--placebos", type=int, default=PLACEBO_DRAWS)
    parser.add_argument("--record-ledger", action="store_true")
    args = parser.parse_args(argv)

    prereg_sha = guard_prereg()
    t0 = time.monotonic()
    trials_out = run_all_p1(Path(args.root), placebos=int(args.placebos))
    payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "prereg": str(PREREG.relative_to(REPO)),
        "prereg_sha256": prereg_sha,
        "nt_version": nt_engine.nt_version(),
        "placebos": int(args.placebos),
        "elapsed_sec": round(time.monotonic() - t0, 2),
        "trials": trials_out,
    }
    RESULTS_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_markdown_report(payload)
    if args.record_ledger:
        written = append_results_to_ledger(payload, prereg_sha)
        print(f"Appended {len(written)} P1 S1 events to {LEDGER}")
    print(REPORT_MD.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
