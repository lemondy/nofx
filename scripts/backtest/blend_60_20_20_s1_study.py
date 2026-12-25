"""Pre-registered BLEND_60_20_20 (LONG100 + TSMOM_LC + DBMF_BH) S1 Validation (2019-2026H1).

Bound to:
  docs/research/2026-12-24-blend-60-20-20-prereg.md
  PREREG_SHA256 = 467d8839bd8fb9afb6faee7d81d1352b8562d60cd97c1931a51e2c680c06fc10

Primary trials (fq_us K=65, 66):
  - K=65 BLEND_60_20_20           (60% LONG100_UNGATED + 20% TSMOM_LC [9 assets] + 20% DBMF_BH)
  - K=66 BLEND_60_20_20_EX_CRYPTO (60% LONG100_UNGATED + 20% TSMOM_LC [7 ETFs]   + 20% DBMF_BH)

All sleeve backtests execute via scripts/backtest/nt_engine.py (NautilusTrader 1.222.0 + QuantStats).
Holdout (2026-06-18+) is strictly sealed. Live data/data.db is untouched.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gc
import hashlib
import json
from pathlib import Path
import time
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import (
    cross_asset_tsmom_s1_study as s2,
    dbmf_replication_s1_study as dbmf,
    evolution_ledger,
    fq_us_beta_trend_s1_study as bt1,
    fq_us_live_vs_qlib_s1_study as lvq,
)
from scripts.factor_mining import qlib_s1_study

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-24-blend-60-20-20-prereg.md"
PREREG_SHA256 = "467d8839bd8fb9afb6faee7d81d1352b8562d60cd97c1931a51e2c680c06fc10"
RESULTS_JSON = REPO / "docs/research/2026-12-24-blend-60-20-20-results.json"
REPORT_MD = REPO / "docs/research/2026-12-24-blend-60-20-20-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

INITIAL_CAPITAL = dbmf.INITIAL_CAPITAL
SUB_RANGES = list(dbmf.SUB_RANGES)
REBAL_DAYS = 20
BLEND_REBAL_COST = 0.0008  # 5bp comm + 3bp slip per unit of sleeve drift traded


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _blend_periodic(
    parts: list[tuple[pd.Series, float]],
    oos_dates: pd.DatetimeIndex,
    *,
    rebal_every: int = REBAL_DAYS,
    cost_rate: float = BLEND_REBAL_COST,
) -> tuple[pd.Series, dict[str, Any]]:
    aligned = [eq.reindex(oos_dates).dropna() for eq, _ in parts]
    common = aligned[0].index
    for s in aligned[1:]:
        common = common.intersection(s.index)
    target_w = np.array([w for _, w in parts], dtype=float)
    sleeve_rets = np.column_stack([
        eq.reindex(common).pct_change().fillna(0.0).to_numpy(dtype=float)
        for eq, _ in parts
    ])
    holdings = target_w * INITIAL_CAPITAL
    eq_vals = np.empty(len(common), dtype=float)
    total_rebal_turn = 0.0
    for i in range(len(common)):
        if i > 0:
            holdings = holdings * (1.0 + sleeve_rets[i])
        tot = float(holdings.sum())
        if i > 0 and (i % rebal_every == 0) and tot > 0.0:
            desired = tot * target_w
            traded = float(np.abs(desired - holdings).sum()) / 2.0
            cost = traded * cost_rate
            total_rebal_turn += traded / tot
            tot_after = max(tot - cost, 0.0)
            holdings = tot_after * target_w
            tot = tot_after
        eq_vals[i] = tot
    eq_out = pd.Series(eq_vals, index=common)
    em = lvq._equity_metrics(eq_out)
    em["sleeve_rebal_turnover"] = round(total_rebal_turn, 4)
    em["equity"] = eq_out
    return eq_out, em


def _classify(
    *,
    cand: dict[str, Any],
    live: dict[str, Any],
    long100: dict[str, Any],
    spy_bh: dict[str, Any],
    blend_dbmf_bh: dict[str, Any],
    paired_live: dict[str, Any],
    subperiods: dict[str, dict[str, Any]],
    arm_name: str,
) -> tuple[str, dict[str, Any]]:
    delta = paired_live.get("mean_diff_bps")
    zw = paired_live.get("z_week")
    pos_subs = sum(1 for k, _, _ in SUB_RANGES if float(subperiods[k][arm_name]["ret"] or 0.0) > 0.0)
    ret_2022 = float(subperiods["2022_only"][arm_name]["ret"] or 0.0)
    gates = {
        "sr_gt_live": float(cand["sharpe"]) > float(live["sharpe"]),
        "ret_gt_live": float(cand["total_return"]) > float(live["total_return"]),
        "cal_gt_live": float(cand["calmar"]) > float(live["calmar"]),
        "z_week_ok": delta is not None and float(delta) > 0.0 and zw is not None and float(zw) >= 1.65,
        "dd_vs_spy_minus_10pp": abs(float(cand["max_drawdown"])) <= abs(float(spy_bh["max_drawdown"])) - 0.10,
        "cal_gt_long100": float(cand["calmar"]) > float(long100["calmar"]),
        "y2022_positive": ret_2022 > 0.0,
        "sr_ge_dbmf_blend": float(cand["sharpe"]) >= float(blend_dbmf_bh["sharpe"]),
        "dd_lt_dbmf_blend": abs(float(cand["max_drawdown"])) < abs(float(blend_dbmf_bh["max_drawdown"])),
        "pos_subperiods": pos_subs,
        "subperiod_3_of_3": pos_subs == 3,
    }
    if all([
        gates["sr_gt_live"], gates["ret_gt_live"], gates["cal_gt_live"], gates["z_week_ok"],
        gates["dd_vs_spy_minus_10pp"], gates["cal_gt_long100"], gates["y2022_positive"],
        gates["sr_ge_dbmf_blend"], gates["dd_lt_dbmf_blend"], gates["subperiod_3_of_3"],
    ]):
        return "screen_pass", gates
    if gates["z_week_ok"] and gates["dd_vs_spy_minus_10pp"]:
        return "partial", gates
    return "fail", gates


def run_study(root: Path) -> dict[str, Any]:
    print("1/3 Loading cross-asset + DBMF bars & running ETF/TSMOM sleeves...", flush=True)
    aligned, calendar = s2._load_cross_asset_bars(dbmf.CROSS_DIR, s2.ALL_SYMS + ["DBMF"])
    oos_mask = (calendar >= pd.Timestamp(dbmf.DBMF_OOS_START)) & (calendar <= pd.Timestamp(dbmf.OOS_END))
    oos_dates = calendar[oos_mask]
    s0 = int(np.flatnonzero(oos_mask)[0])
    s1 = min(len(calendar) - 1, int(np.flatnonzero(oos_mask)[-1]) + 6)
    bt_dates = calendar[s0 : s1 + 1]
    rebal_dates = oos_dates[::REBAL_DAYS]

    frames_all: dict[str, pd.DataFrame] = {}
    for sym in s2.ALL_SYMS + ["DBMF"]:
        sub = aligned[sym].reindex(bt_dates).dropna().copy()
        sub.index = pd.DatetimeIndex(sub.index).tz_localize("UTC")
        frames_all[sym] = sub.astype(float)

    feats_9 = s2._build_features(aligned, s2.ALL_SYMS, calendar)
    feats_7 = s2._build_features(aligned, s2.TRADFI_SYMS, calendar)
    t_lc_9, _ = s2._make_tsmom_targets(feats_9, s2.ALL_SYMS, rebal_dates, mode="long_cash", gross_cap=1.0)
    t_lc_7, _ = s2._make_tsmom_targets(feats_7, s2.TRADFI_SYMS, rebal_dates, mode="long_cash", gross_cap=1.0)

    lc_9 = dbmf._run_etf_arm(frames_all=frames_all, targets=t_lc_9, oos_dates=oos_dates, leverage=1.0)
    lc_7 = dbmf._run_etf_arm(frames_all=frames_all, targets=t_lc_7, oos_dates=oos_dates, leverage=1.0)
    dbmf_bh = dbmf._run_etf_arm(frames_all=frames_all, targets=dbmf._bh_targets("DBMF", oos_dates[0]), oos_dates=oos_dates, leverage=1.0)
    spy_bh = dbmf._run_etf_arm(frames_all=frames_all, targets=dbmf._bh_targets("SPY", oos_dates[0]), oos_dates=oos_dates, leverage=1.0)

    print("2/3 Running US broad 541 LIVE_EXACT & LONG100_UNGATED (2019-08-05..2026-06-08)...", flush=True)
    panels_obj, _ = bt1._build_panels_from_2011(root)
    broad_cols = list(panels_obj.mask.columns)
    feats_us, present_us = bt1._prepare_mom_features(panels_obj, broad_cols)
    us_frames = lvq._make_nt_frames(panels_obj, present_us, bt_dates)

    t_live = bt1._build_gated_targets(feats_us, present_us, rebal_dates, long_gross=0.50, short_gross=0.50, trend_on_map=None)
    t_long = bt1._build_gated_targets(feats_us, present_us, rebal_dates, long_gross=1.00, short_gross=0.00, trend_on_map=None)

    live_raw = bt1._run_arm_wrapped(
        panels_obj=panels_obj, frames=us_frames, targets=t_live, oos_dates=oos_dates,
        long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=True,
    )
    long_raw = bt1._run_arm_wrapped(
        panels_obj=panels_obj, frames=us_frames, targets=t_long, oos_dates=oos_dates,
        long_stop_pct=0.20, short_stop_pct=0.00, drawdown_scale=False,
    )
    del panels_obj, feats_us, us_frames
    gc.collect()

    live_eq = s2._norm_equity(live_raw["equity"], oos_dates)
    long_eq = s2._norm_equity(long_raw["equity"], oos_dates)
    live_exact = {**lvq._equity_metrics(live_eq), "avg_turnover": live_raw.get("avg_turnover", 0.0), "avg_gross": 1.0, "avg_net": 0.0, "equity": live_eq}
    long_ung = {**lvq._equity_metrics(long_eq), "avg_turnover": long_raw.get("avg_turnover", 0.0), "avg_gross": 1.0, "avg_net": 1.0, "equity": long_eq}

    print("3/3 Building blends, weight neighborhood, monthly-rebal checks & verdicts...", flush=True)
    def _mk_blend(w_l: float, lc_arm: dict[str, Any], w_lc: float, w_d: float) -> dict[str, Any]:
        _, em = dbmf._blend_multi([(long_eq, w_l), (lc_arm["equity"], w_lc), (dbmf_bh["equity"], w_d)], oos_dates)
        em.update({
            "avg_turnover": round(w_l * float(long_ung["avg_turnover"]) + w_lc * float(lc_arm["avg_turnover"]), 6),
            "avg_gross": round(w_l * 1.0 + w_lc * float(lc_arm["avg_gross"]) + w_d * 1.0, 4),
            "avg_net": round(w_l * 1.0 + w_lc * float(lc_arm["avg_net"]) + w_d * 1.0, 4),
        })
        return em

    b_60_20_20 = _mk_blend(0.60, lc_9, 0.20, 0.20)
    b_60_20_20_ex = _mk_blend(0.60, lc_7, 0.20, 0.20)
    b_60_30_10 = _mk_blend(0.60, lc_9, 0.30, 0.10)
    b_60_10_30 = _mk_blend(0.60, lc_9, 0.10, 0.30)
    b_60_40_lc = _mk_blend(0.60, lc_9, 0.40, 0.00)
    b_60_40_dbmf = _mk_blend(0.60, lc_9, 0.00, 0.40)

    _, b_60_20_20_m20 = _blend_periodic([(long_eq, 0.60), (lc_9["equity"], 0.20), (dbmf_bh["equity"], 0.20)], oos_dates)
    b_60_20_20_m20.update({"avg_gross": b_60_20_20["avg_gross"], "avg_turnover": b_60_20_20["avg_turnover"]})
    _, b_60_20_20_ex_m20 = _blend_periodic([(long_eq, 0.60), (lc_7["equity"], 0.20), (dbmf_bh["equity"], 0.20)], oos_dates)
    b_60_20_20_ex_m20.update({"avg_gross": b_60_20_20_ex["avg_gross"], "avg_turnover": b_60_20_20_ex["avg_turnover"]})

    arms_map = {
        "LIVE_EXACT": live_exact,
        "LONG100_UNGATED": long_ung,
        "TSMOM_LONG_CASH_VOL15": lc_9,
        "TSMOM_LC_EX_CRYPTO_VOL15": lc_7,
        "DBMF_BH": dbmf_bh,
        "BLEND_60_40_LONG100_LC": b_60_40_lc,
        "BLEND_60_40_LONG100_DBMF_BH": b_60_40_dbmf,
        "BLEND_60_20_20": b_60_20_20,
        "BLEND_60_20_20_EX_CRYPTO": b_60_20_20_ex,
        "BLEND_60_30_10": b_60_30_10,
        "BLEND_60_10_30": b_60_10_30,
        "BLEND_60_20_20_M20": b_60_20_20_m20,
        "BLEND_60_20_20_EX_CRYPTO_M20": b_60_20_20_ex_m20,
        "SPY_BH": spy_bh,
    }

    subperiods = dbmf._subperiod_table(arms_map, live_eq)
    paired = {
        "b602020_vs_live": qlib_s1_study._weekly_paired_stats(b_60_20_20["equity"], live_eq),
        "b602020_vs_k53": qlib_s1_study._weekly_paired_stats(b_60_20_20["equity"], b_60_40_lc["equity"]),
        "b602020_vs_k63": qlib_s1_study._weekly_paired_stats(b_60_20_20["equity"], b_60_40_dbmf["equity"]),
        "b602020_ex_vs_live": qlib_s1_study._weekly_paired_stats(b_60_20_20_ex["equity"], live_eq),
        "b602020_ex_vs_k53": qlib_s1_study._weekly_paired_stats(b_60_20_20_ex["equity"], b_60_40_lc["equity"]),
        "b602020_ex_vs_k63": qlib_s1_study._weekly_paired_stats(b_60_20_20_ex["equity"], b_60_40_dbmf["equity"]),
    }

    v_full, g_full = _classify(
        cand=b_60_20_20, live=live_exact, long100=long_ung, spy_bh=spy_bh,
        blend_dbmf_bh=b_60_40_dbmf, paired_live=paired["b602020_vs_live"],
        subperiods=subperiods, arm_name="BLEND_60_20_20",
    )
    v_ex, g_ex = _classify(
        cand=b_60_20_20_ex, live=live_exact, long100=long_ung, spy_bh=spy_bh,
        blend_dbmf_bh=b_60_40_dbmf, paired_live=paired["b602020_ex_vs_live"],
        subperiods=subperiods, arm_name="BLEND_60_20_20_EX_CRYPTO",
    )

    return {
        "track": "fq_us",
        "window": [str(oos_dates[0].date()), str(oos_dates[-1].date())],
        "oos_days": int(len(oos_dates)),
        "arms": {k: dbmf._strip_eq(v) for k, v in arms_map.items()},
        "paired": paired,
        "subperiods": subperiods,
        "trials": {
            "blend_60_20_20": {
                "idea_id": "fq-us-blend-60-20-20-long100-tsmom-lc-dbmf-v1",
                "change_type": "B",
                "arm": "BLEND_60_20_20",
                "gates": g_full,
                "verdict": v_full,
            },
            "blend_60_20_20_ex_crypto": {
                "idea_id": "fq-us-blend-60-20-20-excrypto-v1",
                "change_type": "B",
                "arm": "BLEND_60_20_20_EX_CRYPTO",
                "gates": g_ex,
                "verdict": v_ex,
            },
        },
    }


def append_to_ledger(payload: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    live = payload["arms"]["LIVE_EXACT"]
    for tkey, pkey in (("blend_60_20_20", "b602020_vs_live"), ("blend_60_20_20_ex_crypto", "b602020_ex_vs_live")):
        tr = payload["trials"][tkey]
        arm = payload["arms"][tr["arm"]]
        paired = payload["paired"][pkey]
        dk = f"fq_us:{tr['idea_id']}:{prereg_sha[:12]}"
        metrics = {
            "live_total_return": round(float(live["total_return"]), 6),
            "cand_total_return": round(float(arm["total_return"]), 6),
            "live_sharpe": round(float(live["sharpe"]), 4),
            "cand_sharpe": round(float(arm["sharpe"]), 4),
            "cand_max_drawdown": round(float(arm["max_drawdown"]), 6),
            "cand_calmar": round(float(arm["calmar"]), 4),
            "y2022_return": round(float(payload["subperiods"]["2022_only"][tr["arm"]]["ret"]), 6),
            "blend_lc_sharpe": round(float(payload["arms"]["BLEND_60_40_LONG100_LC"]["sharpe"]), 4),
            "blend_dbmf_sharpe": round(float(payload["arms"]["BLEND_60_40_LONG100_DBMF_BH"]["sharpe"]), 4),
            "paired_mean_diff_bps": paired.get("mean_diff_bps"),
            "paired_z_week": paired.get("z_week"),
        }

        def _build(_k: int, previous: list[dict[str, Any]], _id=tr["idea_id"], _v=tr["verdict"], _dk=dk, _m=metrics) -> dict[str, Any]:
            if any(r.get("dedupe_key") == _dk for r in previous):
                raise RuntimeError(f"duplicate:{_dk}")
            return {
                "stage": "S1",
                "change_type": "B",
                "idea_id": _id,
                "baseline_version": "fq_us_live:mom_ls_invvol_v1:stop20_ddscale",
                "verdict": _v,
                "dedupe_key": _dk,
                "prereg": str(PREREG.relative_to(REPO)),
                "prereg_sha256": prereg_sha,
                "report": str(REPORT_MD.relative_to(REPO)),
                "metrics": _m,
            }

        try:
            written.append(evolution_ledger.append_event(ledger_path, "fq_us", _build))
        except RuntimeError as exc:
            if not str(exc).startswith("duplicate:"):
                raise
    return written


def write_report(payload: dict[str, Any], prereg_sha: str, path: Path) -> None:
    order = [
        "LIVE_EXACT", "LONG100_UNGATED", "TSMOM_LONG_CASH_VOL15", "TSMOM_LC_EX_CRYPTO_VOL15",
        "DBMF_BH", "BLEND_60_40_LONG100_LC", "BLEND_60_40_LONG100_DBMF_BH",
        "BLEND_60_20_20", "BLEND_60_20_20_EX_CRYPTO", "BLEND_60_30_10", "BLEND_60_10_30",
        "BLEND_60_20_20_M20", "BLEND_60_20_20_EX_CRYPTO_M20", "SPY_BH",
    ]
    arms = payload["arms"]
    paired = payload["paired"]
    tr = payload["trials"]
    lines = [
        "# `BLEND_60_20_20` Balanced Core (`LONG100` + `TSMOM_LC` + `DBMF_BH`) S1 Report",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-24-blend-60-20-20-prereg.md` (`SHA-256: {prereg_sha}`)",
        f"- **Window**: `{payload['window'][0]} .. {payload['window'][1]}` (`{payload['oos_days']}` trading days, `holdout 2026-06-18+` **SEALED**)",
        f"- **Disclosure**: `60/20/20` weights were observed as a non-K diagnostic in `0923878c...`; S2 forward shadow tracking / S3 holdout still required before any live change.",
        "",
        "## Verdicts (`fq_us K=65–66`)",
        f"- `BLEND_60_20_20` (`K=65`): **`{tr['blend_60_20_20']['verdict']}`** — `{tr['blend_60_20_20']['gates']}`",
        f"- `BLEND_60_20_20_EX_CRYPTO` (`K=66`): **`{tr['blend_60_20_20_ex_crypto']['verdict']}`** — `{tr['blend_60_20_20_ex_crypto']['gates']}`",
        "",
        "## 1. Full-Window Performance (`2019-08-05 .. 2026-06-08`)",
        "",
        "| Arm | Total Ret | CAGR | Ann Vol | Sharpe | MaxDD | Calmar | Avg Gross | Avg Turn |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in order:
        m = arms[name]
        lines.append(
            f"| `{name}` | {m['total_return']*100:+.2f}% | {m['cagr']*100:+.2f}% | {m['ann_vol']*100:.2f}% | "
            f"{m['sharpe']:.3f} | {m['max_drawdown']*100:.2f}% | {m['calmar']:.3f} | "
            f"{m.get('avg_gross', 0):.2f}x | {m.get('avg_turnover', 0):.3f} |"
        )
    lines.extend([
        "",
        "## 2. Paired Weekly-Clustered Comparisons (`z_week`)",
        "",
    ])
    for k, d in paired.items():
        lines.append(f"- `{k}`: `{d['mean_diff_bps']:+.2f} bps/d (z={d['z_week']:+.2f})`")
    lines.extend([
        "",
        "## 3. Sub-Periods (Return / Sharpe / MaxDD)",
        "",
        "| Arm | `2019-2021` | `2022_only` | `2023-2026H1` |",
        "|---|---|---|---|",
    ])
    for name in order:
        cells = []
        for sk, _, _ in SUB_RANGES:
            d = payload["subperiods"][sk][name]
            cells.append(f"{d['ret']*100:+.2f}% / {d['sharpe']:.2f} / {d['dd']*100:.1f}%")
        lines.append(f"| `{name}` | " + " | ".join(cells) + " |")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", type=Path, default=REPO / "data/factor_mining")
    parser.add_argument("--no-ledger", action="store_true")
    args = parser.parse_args()

    t0 = time.time()
    prereg_sha = guard_prereg()
    payload = run_study(args.data_root)
    payload["generated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    payload["elapsed_s"] = round(time.time() - t0, 1)
    payload["prereg_sha256"] = prereg_sha

    RESULTS_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report(payload, prereg_sha, REPORT_MD)

    if not args.no_ledger:
        rows = append_to_ledger(payload, prereg_sha)
        print(f"Appended {len(rows)} ledger rows: {[(r['K'], r['idea_id'], r['verdict']) for r in rows]}", flush=True)
    print(f"Done in {payload['elapsed_s']}s -> {REPORT_MD.relative_to(REPO)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
