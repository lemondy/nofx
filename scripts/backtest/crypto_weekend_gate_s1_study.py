"""Pre-registered Crypto B_cs_ls Weekend De-Risking / Flat Gate S1 Study.

Bound to:
  docs/research/2026-12-12-crypto-weekend-gate-s1-prereg.md
  PREREG_SHA256 = d13ab35dedd9b7b7a9e59cf83c8ac20e152bb13adb1728a485f8280d7bb8f279

Hypotheses (fq_crypto, Change Type C):
  H1 (fq-crypto-weekend-flat-v1): Flatten portfolio to 0.0 on Sat..Sun UTC
      (triggered Fri 23:59 close -> Sat 00:00 open; restored Sun close -> Mon open).
  H2 (fq-crypto-weekend-half-v1): Scale portfolio to 0.50x on Sat..Sun UTC.

Controls:
  - Baseline B_cs_ls (un-gated h=3 ls_invvol_protected_v1)
  - Diagnostic B_static_5_7 (permanent 5/7 = 0.7143x scale on VAL)
  - 20 matched 2-day/week de-risking placebos on VAL:
      0..5: all 6 non-weekend consecutive 2-day shifts
      6..19: 14 seeded per-ISO-week random 2-day selections
"""
from __future__ import annotations

import argparse
from collections.abc import Callable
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
from scripts.factor_mining import ensemble, panel, qlib_s1_study

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-12-crypto-weekend-gate-s1-prereg.md"
PREREG_SHA256 = "d13ab35dedd9b7b7a9e59cf83c8ac20e152bb13adb1728a485f8280d7bb8f279"
RESULTS_JSON = REPO / "docs/research/2026-12-12-crypto-weekend-gate-results.json"
REPORT_MD = REPO / "docs/research/2026-12-12-crypto-weekend-gate-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

PRE_VAL_RANGE = ("2022-05-31", "2025-05-24")
VAL_RANGE = ("2025-05-30", "2026-05-24")
HO_RANGE = ("2026-05-30", "2026-12-09")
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


def apply_calendar_gate(
    dates: list[pd.Timestamp],
    t_base: pd.DataFrame,
    *,
    is_held_day_blocked: Callable[[pd.Timestamp], bool],
    weekend_scale: float,
) -> pd.DataFrame:
    """Apply strictly causal calendar exposure scaling aligned to next_open execution.

    A target row dated ``d`` (submitted after day ``d`` close) executes at ``d + 1d``
    morning ``00:00 UTC`` open, so exposure held on calendar day ``held_day = d + 1d``
    is gated by evaluating ``is_held_day_blocked(held_day)`` at bar close ``d``.
    """
    if t_base.empty:
        return t_base.copy()
    cols = list(t_base.columns)
    base_norm = t_base.copy()
    idx_utc = pd.DatetimeIndex(
        [pd.Timestamp(t, tz="UTC") if pd.Timestamp(t).tzinfo is None else pd.Timestamp(t).tz_convert("UTC") for t in base_norm.index]
    )
    base_norm.index = idx_utc

    rows: dict[pd.Timestamp, dict[str, float]] = {}
    latest_w: dict[str, float] | None = None
    prev_blocked = False
    prev_emitted_zero = False

    for d in dates:
        d_utc = pd.Timestamp(d, tz="UTC") if pd.Timestamp(d).tzinfo is None else pd.Timestamp(d).tz_convert("UTC")
        has_rebal = d_utc in base_norm.index
        if has_rebal:
            row_s = base_norm.loc[d_utc]
            latest_w = {c: float(row_s[c]) for c in cols}
        if latest_w is None:
            continue

        held_day = d_utc + pd.Timedelta(days=1)
        blocked = bool(is_held_day_blocked(held_day))
        if blocked:
            if weekend_scale == 0.0:
                if not prev_emitted_zero:
                    rows[d_utc] = {c: 0.0 for c in cols}
                    prev_emitted_zero = True
            else:
                if (not prev_blocked) or has_rebal:
                    rows[d_utc] = {c: round(float(weekend_scale) * v, 6) for c, v in latest_w.items()}
                prev_emitted_zero = False
        else:
            if prev_blocked or has_rebal:
                rows[d_utc] = {c: round(v, 6) for c, v in latest_w.items()}
            prev_emitted_zero = False
        prev_blocked = blocked

    return pd.DataFrame.from_dict(rows, orient="index").reindex(columns=cols, fill_value=0.0).sort_index()


def _make_placebo_blockers(dates: list[pd.Timestamp], n_draws: int, seed: int) -> list[tuple[str, Callable[[pd.Timestamp], bool]]]:
    """Build 20 matched 2-day/week blockers: 6 deterministic non-weekend shifts + 14 random."""
    blockers: list[tuple[str, Callable[[pd.Timestamp], bool]]] = []
    # Draws 0..5: all 6 non-weekend consecutive 2-day pairs on held weekday
    for w1 in (6, 0, 1, 2, 3, 4):
        pair = {w1, (w1 + 1) % 7}
        assert pair != {5, 6}
        blockers.append((f"shift_{w1}_{(w1 + 1) % 7}", lambda hd, p=pair: int(hd.weekday()) in p))

    # Pre-sample per-ISO-week random 2-day subsets for remaining draws
    rng = np.random.default_rng(seed)
    held_days = [
        (pd.Timestamp(d, tz="UTC") if pd.Timestamp(d).tzinfo is None else pd.Timestamp(d).tz_convert("UTC")) + pd.Timedelta(days=1)
        for d in dates
    ]
    iso_weeks = sorted({(hd.isocalendar().year, hd.isocalendar().week) for hd in held_days})
    for i in range(max(0, n_draws - len(blockers))):
        week_pairs: dict[tuple[int, int], set[int]] = {}
        for yw in iso_weeks:
            chosen = rng.choice(7, size=2, replace=False)
            week_pairs[yw] = {int(chosen[0]), int(chosen[1])}
        blockers.append((
            f"rand_2d_{i:02d}",
            lambda hd, wp=week_pairs: int(hd.weekday()) in wp.get((hd.isocalendar().year, hd.isocalendar().week), set()),
        ))
    return blockers[:n_draws]


def _run_session_clip(
    sess: nt_engine.PortfolioEngineSession,
    targets: pd.DataFrame,
    start_iso: str,
    end_iso: str,
    overlay: nt_engine.PortfolioRiskOverlay,
) -> tuple[pd.Series, dict[str, Any]]:
    bt = sess.run(targets, risk_overlay=overlay)
    eq, m = multi._clip_daily_equity(bt["equity"], start_iso, end_iso)
    meta = {
        "fills": int(bt["fill_count"]),
        "commission": round(float(bt["commission"]), 2),
        "funding_paid": round(float(bt["carry"].get("funding_paid", 0.0)), 2),
        "turnover": round(float(ls_up._compute_turnover(targets)), 4),
    }
    return eq, multi._pack_metrics(m, meta)


def _classify_weekend_verdict(
    *,
    paired_preval: dict[str, Any],
    paired_val: dict[str, Any],
    paired_ho: dict[str, Any],
    cand_preval: dict[str, Any],
    base_preval: dict[str, Any],
    cand_val: dict[str, Any],
    base_val: dict[str, Any],
    cand_ho: dict[str, Any],
    base_ho: dict[str, Any],
    placebo_p: float,
) -> str:
    sr_beats_val = float(cand_val["sharpe"]) > float(base_val["sharpe"])
    sr_beats_pre = float(cand_preval["sharpe"]) > float(base_preval["sharpe"])
    sr_beats_ho = float(cand_ho["sharpe"]) > float(base_ho["sharpe"])
    wins = int(sr_beats_val) + int(sr_beats_pre) + int(sr_beats_ho)

    d_val = paired_val.get("mean_diff_bps")
    z_val = paired_val.get("z_week")
    d_pre = paired_preval.get("mean_diff_bps")
    d_ho = paired_ho.get("mean_diff_bps")

    if (
        d_val is not None
        and float(d_val) > 0.0
        and z_val is not None
        and float(z_val) >= 1.65
        and sr_beats_val
        and placebo_p <= 0.10
        and sr_beats_pre
        and d_pre is not None
        and float(d_pre) >= 0.0
        and d_ho is not None
        and float(d_ho) >= 0.0
    ):
        return "screen_pass"

    if (wins >= 2) or (sr_beats_val and placebo_p <= 0.25):
        return "partial"

    return "fail"


def run_study(root: Path, *, placebos: int = PLACEBO_DRAWS) -> dict[str, Any]:
    panels_obj = panel.load_panels("crypto", root=root, tier="all")
    factors, hashes = ls_up._load_crypto_h3_factors(root)
    scores_df = ensemble.ensemble_scores(factors, panels_obj)
    carry_cfg = ltw._build_crypto_carry(panels_obj)
    frames_1d = yaml_study.frames_from_panels(panels_obj)

    all_idx = panels_obj.mask.index
    splits = {
        "pre_val": (PRE_VAL_RANGE, [d for d in all_idx if PRE_VAL_RANGE[0] <= d.strftime("%Y-%m-%d") <= PRE_VAL_RANGE[1]]),
        "val": (VAL_RANGE, [d for d in all_idx if VAL_RANGE[0] <= d.strftime("%Y-%m-%d") <= VAL_RANGE[1]]),
        "holdout": (HO_RANGE, [d for d in all_idx if HO_RANGE[0] <= d.strftime("%Y-%m-%d") <= HO_RANGE[1]]),
    }

    overlay_20 = nt_engine.PortfolioRiskOverlay(
        long_stop_pct=0.20,
        short_stop_pct=0.20,
        vol_adaptive_stop=False,
        rolling_exit=False,
        drawdown_scale=False,
    )

    is_weekend = lambda hd: int(hd.weekday()) in (5, 6)
    sessions: dict[str, nt_engine.PortfolioEngineSession] = {}
    base_targets: dict[str, pd.DataFrame] = {}
    h1_targets: dict[str, pd.DataFrame] = {}
    h2_targets: dict[str, pd.DataFrame] = {}

    results_by_split: dict[str, dict[str, Any]] = {}
    eq_by_split: dict[str, dict[str, pd.Series]] = {}

    try:
        for sname, ((s_iso, e_iso), dates) in splits.items():
            t_b, _ = ls_up.build_crypto_backfill_targets(panels_obj, scores_df, dates[::3], backfill=False)
            active_cols = sorted(t_b.columns[t_b.ne(0).any()].tolist())
            t_b = t_b[active_cols]
            t_h1 = apply_calendar_gate(dates, t_b, is_held_day_blocked=is_weekend, weekend_scale=0.0)
            t_h2 = apply_calendar_gate(dates, t_b, is_held_day_blocked=is_weekend, weekend_scale=0.50)

            base_targets[sname] = t_b
            h1_targets[sname] = t_h1
            h2_targets[sname] = t_h2

            s_buf = (dates[0] - dt.timedelta(days=2)).strftime("%Y-%m-%d")
            e_buf = (dates[-1] + dt.timedelta(days=5)).strftime("%Y-%m-%d")
            trimmed = {
                sym: frames_1d[sym].loc[s_buf:e_buf]
                for sym in active_cols
                if sym in frames_1d and not frames_1d[sym].loc[s_buf:e_buf].empty
            }
            sess = nt_engine.PortfolioEngineSession(
                trimmed,
                market="crypto",
                bar_interval="1d",
                initial_capital=INITIAL_CAPITAL,
                execution="next_open",
                commission=COMMISSION,
                slippage=SLIPPAGE,
                carry=carry_cfg,
                periods_per_year=365,
            )
            sessions[sname] = sess

            eq_b, m_b = _run_session_clip(sess, t_b, s_iso, e_iso, overlay_20)
            eq_h1, m_h1 = _run_session_clip(sess, t_h1, s_iso, e_iso, overlay_20)
            eq_h2, m_h2 = _run_session_clip(sess, t_h2, s_iso, e_iso, overlay_20)

            eq_split_map = {"base": eq_b, "h1": eq_h1, "h2": eq_h2}
            m_split_map: dict[str, Any] = {
                "base": m_b,
                "h1": m_h1,
                "h2": m_h2,
                "base_weekday_vs_weekend": multi._weekday_weekend_diag(eq_b),
            }
            if sname == "val":
                t_stat = t_b * (5.0 / 7.0)
                eq_st, m_st = _run_session_clip(sess, t_stat, s_iso, e_iso, overlay_20)
                eq_split_map["static_5_7"] = eq_st
                m_split_map["static_5_7"] = m_st
                m_split_map["static_5_7_paired"] = qlib_s1_study._weekly_paired_stats(eq_st, eq_b)

            eq_by_split[sname] = eq_split_map
            results_by_split[sname] = m_split_map

        # Paired statistics across splits
        paired = {
            arm: {
                sname: qlib_s1_study._weekly_paired_stats(eq_by_split[sname][arm], eq_by_split[sname]["base"])
                for sname in ("pre_val", "val", "holdout")
            }
            for arm in ("h1", "h2")
        }

        # Matched 20x 2-day/week placebos on VAL
        val_dates = splits["val"][1]
        blockers = _make_placebo_blockers(val_dates, placebos, SEED)
        p_srs = {"h1": [], "h2": []}
        shift_details: list[dict[str, Any]] = []
        sess_val = sessions["val"]
        t_base_val = base_targets["val"]
        for bname, blocker in blockers:
            tp1 = apply_calendar_gate(val_dates, t_base_val, is_held_day_blocked=blocker, weekend_scale=0.0)
            tp2 = apply_calendar_gate(val_dates, t_base_val, is_held_day_blocked=blocker, weekend_scale=0.50)
            _, mp1 = _run_session_clip(sess_val, tp1, VAL_RANGE[0], VAL_RANGE[1], overlay_20)
            _, mp2 = _run_session_clip(sess_val, tp2, VAL_RANGE[0], VAL_RANGE[1], overlay_20)
            p_srs["h1"].append(float(mp1["sharpe"]))
            p_srs["h2"].append(float(mp2["sharpe"]))
            if bname.startswith("shift_"):
                shift_details.append({
                    "window": bname,
                    "flat_ret": mp1["total_return"],
                    "flat_sr": mp1["sharpe"],
                    "half_ret": mp2["total_return"],
                    "half_sr": mp2["sharpe"],
                })
    finally:
        for sess in sessions.values():
            sess.close()

    def _p_val(sr: float, pool: list[float]) -> float:
        return round(float(sum(1 for x in pool if x >= sr) + 1) / (len(pool) + 1), 4)

    def _pack_arm(arm: str, idea_id: str) -> dict[str, Any]:
        pool = p_srs[arm]
        pp = _p_val(float(results_by_split["val"][arm]["sharpe"]), pool)
        verdict = _classify_weekend_verdict(
            paired_preval=paired[arm]["pre_val"],
            paired_val=paired[arm]["val"],
            paired_ho=paired[arm]["holdout"],
            cand_preval=results_by_split["pre_val"][arm],
            base_preval=results_by_split["pre_val"]["base"],
            cand_val=results_by_split["val"][arm],
            base_val=results_by_split["val"]["base"],
            cand_ho=results_by_split["holdout"][arm],
            base_ho=results_by_split["holdout"]["base"],
            placebo_p=pp,
        )
        return {
            "idea_id": idea_id,
            "track": "fq_crypto",
            "change_type": "C",
            "baseline_version": "ls_invvol_protected_v1_h3_ensemble",
            "pre_val": results_by_split["pre_val"][arm],
            "val": results_by_split["val"][arm],
            "holdout": results_by_split["holdout"][arm],
            "paired_pre_val": paired[arm]["pre_val"],
            "paired_val": paired[arm]["val"],
            "paired_ho": paired[arm]["holdout"],
            "placebo": {
                "draws": len(pool),
                "median_sharpe": round(float(np.median(pool)), 4) if pool else None,
                "p90_sharpe": round(float(np.quantile(pool, 0.90)), 4) if pool else None,
                "placebo_p": pp,
            },
            "verdict": verdict,
        }

    return {
        "track": "fq_crypto",
        "splits": {k: list(v[0]) for k, v in splits.items()},
        "artifact_sha256": hashes,
        "factors_used": [f["id"] for f in factors],
        "baseline": {
            "pre_val": results_by_split["pre_val"]["base"],
            "val": results_by_split["val"]["base"],
            "holdout": results_by_split["holdout"]["base"],
            "val_static_5_7": results_by_split["val"]["static_5_7"],
            "val_static_5_7_paired": results_by_split["val"]["static_5_7_paired"],
            "weekday_vs_weekend_diag": {
                s: results_by_split[s]["base_weekday_vs_weekend"]
                for s in ("pre_val", "val", "holdout")
            },
        },
        "shift_2day_windows_val": shift_details,
        "h1_weekend_flat": _pack_arm("h1", "fq-crypto-weekend-flat-v1"),
        "h2_weekend_half": _pack_arm("h2", "fq-crypto-weekend-half-v1"),
    }


def append_to_ledger(res: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    appended: list[dict[str, Any]] = []
    for key in ("h1_weekend_flat", "h2_weekend_half"):
        item = res[key]
        dedupe_key = f"fq_crypto:{item['idea_id']}:{prereg_sha[:12]}"

        def _build(_k: int, prev: list[dict[str, Any]], it: dict[str, Any] = item, dk: str = dedupe_key) -> dict[str, Any]:
            if any(row.get("dedupe_key") == dk for row in prev):
                raise ValueError(f"Duplicate ledger entry for {dk}")
            return {
                "stage": "S1",
                "change_type": "C",
                "idea_id": it["idea_id"],
                "baseline_version": it["baseline_version"],
                "verdict": it["verdict"],
                "dedupe_key": dk,
                "prereg": str(PREREG.relative_to(REPO)),
                "prereg_sha256": prereg_sha,
                "report": str(REPORT_MD.relative_to(REPO)),
                "summary": {
                    "baseline": {s: res["baseline"][s] for s in ("pre_val", "val", "holdout")},
                    "pre_val": it["pre_val"],
                    "val": it["val"],
                    "holdout": it["holdout"],
                    "paired_pre_val": it["paired_pre_val"],
                    "paired_val": it["paired_val"],
                    "paired_ho": it["paired_ho"],
                    "placebo": it["placebo"],
                    "verdict": it["verdict"],
                },
            }

        appended.append(evolution_ledger.append_event(ledger_path, "fq_crypto", _build))
    return appended


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Crypto Weekend Gate S1 study")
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

    b_pre, b_val, b_ho = res["baseline"]["pre_val"], res["baseline"]["val"], res["baseline"]["holdout"]
    st = res["baseline"]["val_static_5_7"]
    lines = [
        "# Crypto Weekend De-Risking / Flat Gate S1 Study Report (2026-12-12)",
        "",
        f"- **Preregistration**: `{payload['prereg']}` (`sha256: {prereg_sha}`)",
        f"- **Engine**: `scripts/backtest/nt_engine.py` (`NautilusTrader {payload['nt_version']}` + QuantStats, `1d`, `next_open`, 5bp+3bp+Carry)",
        f"- **Factors (`h=3`)**: `{res['factors_used']}` | **Elapsed**: `{elapsed}s`",
        "",
        "## Primary Trials (`fq_crypto`, Change Type `C`)",
        "",
        "| Portfolio | PRE_VAL 2022–2025 (Ret / SR / DD) | VAL 2025–2026 (Ret / SR / DD) | HOLDOUT 2026 (Ret / SR / DD) | Paired PRE / VAL / HO bps/d (z) | Placebo p (20x 2d/wk) | Verdict |",
        "|---|---|---|---|---|---|---|",
        f"| `B_cs_ls` (Baseline) | {b_pre['total_return']:+.2%} / {b_pre['sharpe']:.3f} / {b_pre['max_drawdown']:.2%} | {b_val['total_return']:+.2%} / {b_val['sharpe']:.3f} / {b_val['max_drawdown']:.2%} | {b_ho['total_return']:+.2%} / {b_ho['sharpe']:.3f} / {b_ho['max_drawdown']:.2%} | baseline | - | - |",
        f"| `B_static_5_7` (VAL Diag) | - | {st['total_return']:+.2%} / {st['sharpe']:.3f} / {st['max_drawdown']:.2%} | - | VAL {res['baseline']['val_static_5_7_paired']['mean_diff_bps']:+.2f} ({res['baseline']['val_static_5_7_paired']['z_week']:+.2f}) | diag | diag |",
    ]

    def _fp(p: dict[str, Any]) -> str:
        d, z = p.get("mean_diff_bps"), p.get("z_week")
        return f"{d:+.2f} ({z:+.2f})" if (d is not None and z is not None) else "n/a"

    for label, key in (("H1 Weekend Flat 0%", "h1_weekend_flat"), ("H2 Weekend Half 50%", "h2_weekend_half")):
        it = res[key]
        pv, vl, ho = it["pre_val"], it["val"], it["holdout"]
        lines.append(
            f"| `{label}` | {pv['total_return']:+.2%} / {pv['sharpe']:.3f} / {pv['max_drawdown']:.2%} | "
            f"{vl['total_return']:+.2%} / {vl['sharpe']:.3f} / {vl['max_drawdown']:.2%} | "
            f"{ho['total_return']:+.2%} / {ho['sharpe']:.3f} / {ho['max_drawdown']:.2%} | "
            f"{_fp(it['paired_pre_val'])} / {_fp(it['paired_val'])} / {_fp(it['paired_ho'])} | "
            f"{it['placebo']['placebo_p']} (med SR {it['placebo']['median_sharpe']}) | **{it['verdict']}** |"
        )

    lines.extend([
        "",
        "## Weekday vs Weekend Attribution (`B_cs_ls`) & 6 Shifted 2-Day Windows",
        "",
        f"- **PRE_VAL Attribution**: `{res['baseline']['weekday_vs_weekend_diag']['pre_val']}`",
        f"- **VAL Attribution**: `{res['baseline']['weekday_vs_weekend_diag']['val']}`",
        f"- **HOLDOUT Attribution**: `{res['baseline']['weekday_vs_weekend_diag']['holdout']}`",
        f"- **All 6 Shifted 2-Day Windows (`VAL`)**: `{res['shift_2day_windows_val']}`",
    ])
    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")

    if args.record_ledger:
        written = append_to_ledger(res, prereg_sha)
        print(f"Appended {len(written)} events to {LEDGER}: K={[w['K'] for w in written]}")
    print(REPORT_MD.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
