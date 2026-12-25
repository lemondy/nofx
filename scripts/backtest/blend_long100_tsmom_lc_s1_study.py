"""Pre-registered Unlevered 60/40 All-Weather Core: LONG100 + TSMOM_LONG_CASH_VOL15 (S1, 2013–2026H1).

Bound to:
  docs/research/2026-12-20-blend-long100-tsmom-lc-prereg.md
  PREREG_SHA256 = 686e850a0d126a88b4372cf245ac831615cb5e5fa58853fbd37bafa4d0c4df5d

Strict separation from frozen Scheme 2 (PREREG_SHA256: 5a16c873...).
All portfolio backtests execute via scripts/backtest/nt_engine.py (NautilusTrader 1.222.0 + QuantStats).
Holdout (2026-06-18+) is strictly sealed.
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
    evolution_ledger,
    fq_us_beta_trend_s1_study as bt1,
    fq_us_live_vs_qlib_s1_study as lvq,
    us_sue4_walkforward_s1_study as wf,
)
from scripts.factor_mining import qlib_s1_study

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-20-blend-long100-tsmom-lc-prereg.md"
PREREG_SHA256 = "686e850a0d126a88b4372cf245ac831615cb5e5fa58853fbd37bafa4d0c4df5d"
RESULTS_JSON = REPO / "docs/research/2026-12-20-blend-long100-tsmom-lc-results.json"
REPORT_MD = REPO / "docs/research/2026-12-20-blend-long100-tsmom-lc-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

SUB_RANGES = list(s2.SUB_RANGES)


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _classify(
    *,
    cand: dict[str, Any],
    live: dict[str, Any],
    long100: dict[str, Any],
    spy_bh: dict[str, Any],
    paired: dict[str, Any],
    subperiods: dict[str, dict[str, Any]],
    arm_name: str,
) -> tuple[str, dict[str, Any]]:
    sr_gt_105 = float(cand["sharpe"]) > 1.05
    sr_gt_live = float(cand["sharpe"]) > float(live["sharpe"])
    ret_gt_live = float(cand["total_return"]) > float(live["total_return"])
    cal_gt_live = float(cand["calmar"]) > float(live["calmar"])
    delta = paired.get("mean_diff_bps")
    zw = paired.get("z_week")
    z_ok = delta is not None and float(delta) > 0.0 and zw is not None and float(zw) >= 1.65
    dd_vs_spy_10pp = abs(float(cand["max_drawdown"])) <= abs(float(spy_bh["max_drawdown"])) - 0.10
    dd_lt_long = abs(float(cand["max_drawdown"])) < abs(float(long100["max_drawdown"]))
    cal_gt_long = float(cand["calmar"]) > float(long100["calmar"])
    pos_subs = sum(1 for k, _, _ in SUB_RANGES if float(subperiods[k][arm_name]["ret"] or 0.0) > 0.0)
    sub_3_of_3 = pos_subs == 3
    gates = {
        "sr_gt_105": sr_gt_105,
        "sr_gt_live": sr_gt_live,
        "ret_gt_live": ret_gt_live,
        "cal_gt_live": cal_gt_live,
        "z_week_ok": z_ok,
        "dd_vs_spy_minus_10pp": dd_vs_spy_10pp,
        "dd_lt_long100": dd_lt_long,
        "cal_gt_long100": cal_gt_long,
        "pos_subperiods": pos_subs,
        "subperiod_3_of_3": sub_3_of_3,
    }
    if sr_gt_105 and sr_gt_live and ret_gt_live and cal_gt_live and z_ok and dd_vs_spy_10pp and cal_gt_long and sub_3_of_3:
        return "screen_pass", gates
    if z_ok and dd_vs_spy_10pp and dd_lt_long:
        return "partial", gates
    return "fail", gates


def run_study(root: Path) -> dict[str, Any]:
    print("1/3 Loading cross-asset bars & running TSMOM_LC (9-asset, 7-ETF) + TSMOM_BI...", flush=True)
    aligned, calendar = s2._load_cross_asset_bars(s2.CROSS_DIR, s2.ALL_SYMS)
    oos_mask = (calendar >= pd.Timestamp(s2.EXTENDED_START)) & (calendar <= pd.Timestamp(s2.OOS_END))
    oos_dates = calendar[oos_mask]
    s0 = int(np.flatnonzero(oos_mask)[0])
    s1 = min(len(calendar) - 1, int(np.flatnonzero(oos_mask)[-1]) + 6)
    bt_dates = calendar[s0 : s1 + 1]
    rebal_dates = oos_dates[::s2.REBAL_DAYS]

    frames_all: dict[str, pd.DataFrame] = {}
    for sym in s2.ALL_SYMS:
        sub = aligned[sym].reindex(bt_dates).dropna().copy()
        sub.index = pd.DatetimeIndex(sub.index).tz_localize("UTC")
        frames_all[sym] = sub.astype(float)

    feats_9 = s2._build_features(aligned, s2.ALL_SYMS, calendar)
    feats_7 = s2._build_features(aligned, s2.TRADFI_SYMS, calendar)

    t_lc_9, _ = s2._make_tsmom_targets(feats_9, s2.ALL_SYMS, rebal_dates, mode="long_cash", gross_cap=1.0)
    t_lc_7, _ = s2._make_tsmom_targets(feats_7, s2.TRADFI_SYMS, rebal_dates, mode="long_cash", gross_cap=1.0)
    t_bi_9, _ = s2._make_tsmom_targets(feats_9, s2.ALL_SYMS, rebal_dates, mode="bi", gross_cap=2.0)

    lc_9 = s2._run_cross_arm(frames_all=frames_all, targets=t_lc_9, oos_dates=oos_dates, leverage=1.0)
    lc_7 = s2._run_cross_arm(frames_all=frames_all, targets=t_lc_7, oos_dates=oos_dates, leverage=1.0)
    bi_9 = s2._run_cross_arm(frames_all=frames_all, targets=t_bi_9, oos_dates=oos_dates, leverage=2.0)

    spy_bh_eq = s2.INITIAL_CAPITAL * (aligned["SPY"]["close"].reindex(oos_dates) / aligned["SPY"]["close"].reindex(oos_dates).iloc[0])
    spy_bh = lvq._equity_metrics(spy_bh_eq)
    spy_bh.update({"avg_turnover": 0.0, "avg_gross": 1.0, "avg_net": 1.0, "equity": spy_bh_eq})

    print("2/3 Running US broad 13.4y LIVE_EXACT & LONG100_UNGATED...", flush=True)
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

    print("3/3 Computing blends, sub-windows (2018-26H1, 2022) & verdicts...", flush=True)
    _, b_60_40_lc = s2._blend_equity(long_eq, 0.60, lc_9["equity"], 0.40, oos_dates)
    b_60_40_lc.update({
        "avg_turnover": round(0.60 * float(long_ung["avg_turnover"]) + 0.40 * float(lc_9["avg_turnover"]), 6),
        "avg_gross": round(0.60 * 1.0 + 0.40 * float(lc_9["avg_gross"]), 4),
        "avg_net": round(0.60 * 1.0 + 0.40 * float(lc_9["avg_net"]), 4),
    })
    _, b_60_40_lc7 = s2._blend_equity(long_eq, 0.60, lc_7["equity"], 0.40, oos_dates)
    b_60_40_lc7.update({
        "avg_turnover": round(0.60 * float(long_ung["avg_turnover"]) + 0.40 * float(lc_7["avg_turnover"]), 6),
        "avg_gross": round(0.60 * 1.0 + 0.40 * float(lc_7["avg_gross"]), 4),
        "avg_net": round(0.60 * 1.0 + 0.40 * float(lc_7["avg_net"]), 4),
    })
    _, b_70_30_lc = s2._blend_equity(long_eq, 0.70, lc_9["equity"], 0.30, oos_dates)
    b_70_30_lc.update({
        "avg_turnover": round(0.70 * float(long_ung["avg_turnover"]) + 0.30 * float(lc_9["avg_turnover"]), 6),
        "avg_gross": round(0.70 * 1.0 + 0.30 * float(lc_9["avg_gross"]), 4),
        "avg_net": round(0.70 * 1.0 + 0.30 * float(lc_9["avg_net"]), 4),
    })
    _, b_60_40_live_lc = s2._blend_equity(live_eq, 0.60, lc_9["equity"], 0.40, oos_dates)
    b_60_40_live_lc.update({
        "avg_turnover": round(0.60 * float(live_exact["avg_turnover"]) + 0.40 * float(lc_9["avg_turnover"]), 6),
        "avg_gross": round(0.60 * 1.0 + 0.40 * float(lc_9["avg_gross"]), 4),
        "avg_net": round(0.60 * 0.0 + 0.40 * float(lc_9["avg_net"]), 4),
    })
    _, b_60_40_bi = s2._blend_equity(long_eq, 0.60, bi_9["equity"], 0.40, oos_dates)
    b_60_40_bi.update({
        "avg_turnover": round(0.60 * float(long_ung["avg_turnover"]) + 0.40 * float(bi_9["avg_turnover"]), 6),
        "avg_gross": round(0.60 * 1.0 + 0.40 * float(bi_9["avg_gross"]), 4),
        "avg_net": round(0.60 * 1.0 + 0.40 * float(bi_9["avg_net"]), 4),
    })

    arms_map = {
        "LIVE_EXACT": live_exact,
        "LONG100_UNGATED": long_ung,
        "TSMOM_LONG_CASH_VOL15": lc_9,
        "TSMOM_LC_EX_CRYPTO_VOL15": lc_7,
        "TSMOM_BI_VOL15": bi_9,
        "BLEND_60_40_LONG100_LC": b_60_40_lc,
        "BLEND_60_40_LONG100_LC_EX_CRYPTO": b_60_40_lc7,
        "BLEND_70_30_LONG100_LC": b_70_30_lc,
        "BLEND_60_40_LIVE_LC": b_60_40_live_lc,
        "BLEND_60_40_LONG100_TSMOM_BI": b_60_40_bi,
        "SPY_BH": spy_bh,
    }

    subperiods = s2._subperiod_table(arms_map, live_eq)
    subperiods["2018-2026H1"] = {
        name: {
            "ret": wf._subperiod_metrics(a["equity"], live_eq, "2018-01-02", "2026-06-08").get("cand_ret"),
            "sharpe": wf._subperiod_metrics(a["equity"], live_eq, "2018-01-02", "2026-06-08").get("cand_sharpe"),
            "dd": wf._subperiod_metrics(a["equity"], live_eq, "2018-01-02", "2026-06-08").get("cand_dd"),
        }
        for name, a in arms_map.items()
    }

    paired = {
        "blend_lc_vs_live": qlib_s1_study._weekly_paired_stats(b_60_40_lc["equity"], live_eq),
        "blend_lc_vs_long100": qlib_s1_study._weekly_paired_stats(b_60_40_lc["equity"], long_eq),
        "blend_lc_vs_bi_blend": qlib_s1_study._weekly_paired_stats(b_60_40_lc["equity"], b_60_40_bi["equity"]),
        "blend_lc7_vs_live": qlib_s1_study._weekly_paired_stats(b_60_40_lc7["equity"], live_eq),
        "blend_lc7_vs_long100": qlib_s1_study._weekly_paired_stats(b_60_40_lc7["equity"], long_eq),
        "blend_70_30_vs_live": qlib_s1_study._weekly_paired_stats(b_70_30_lc["equity"], live_eq),
        "blend_live_lc_vs_live": qlib_s1_study._weekly_paired_stats(b_60_40_live_lc["equity"], live_eq),
    }

    v_lc, g_lc = _classify(
        cand=b_60_40_lc, live=live_exact, long100=long_ung, spy_bh=spy_bh,
        paired=paired["blend_lc_vs_live"], subperiods=subperiods, arm_name="BLEND_60_40_LONG100_LC",
    )
    v_lc7, g_lc7 = _classify(
        cand=b_60_40_lc7, live=live_exact, long100=long_ung, spy_bh=spy_bh,
        paired=paired["blend_lc7_vs_live"], subperiods=subperiods, arm_name="BLEND_60_40_LONG100_LC_EX_CRYPTO",
    )

    return {
        "track": "fq_us",
        "window": [str(oos_dates[0].date()), str(oos_dates[-1].date())],
        "oos_days": int(len(oos_dates)),
        "arms": {k: s2._strip_eq(v) for k, v in arms_map.items()},
        "paired": paired,
        "subperiods": subperiods,
        "trials": {
            "blend_60_40_long100_lc": {
                "idea_id": "fq-us-blend-60-40-long100-tsmom-lc-v1",
                "gates": g_lc,
                "verdict": v_lc,
            },
            "blend_60_40_long100_lc_ex_crypto": {
                "idea_id": "fq-us-blend-60-40-long100-tsmom-lc-excrypto-v1",
                "gates": g_lc7,
                "verdict": v_lc7,
            },
        },
    }


def append_to_ledger(payload: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    live = payload["arms"]["LIVE_EXACT"]
    for tkey, akey, pkey in (
        ("blend_60_40_long100_lc", "BLEND_60_40_LONG100_LC", "blend_lc_vs_live"),
        ("blend_60_40_long100_lc_ex_crypto", "BLEND_60_40_LONG100_LC_EX_CRYPTO", "blend_lc7_vs_live"),
    ):
        tr = payload["trials"][tkey]
        arm = payload["arms"][akey]
        paired = payload["paired"][pkey]
        dk = f"fq_us:{tr['idea_id']}:{prereg_sha[:12]}"
        metrics = {
            "live_total_return": round(float(live["total_return"]), 6),
            "cand_total_return": round(float(arm["total_return"]), 6),
            "live_sharpe": round(float(live["sharpe"]), 4),
            "cand_sharpe": round(float(arm["sharpe"]), 4),
            "cand_max_drawdown": round(float(arm["max_drawdown"]), 6),
            "cand_calmar": round(float(arm["calmar"]), 4),
            "spy_bh_max_drawdown": round(float(payload["arms"]["SPY_BH"]["max_drawdown"]), 6),
            "long100_calmar": round(float(payload["arms"]["LONG100_UNGATED"]["calmar"]), 4),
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
        "TSMOM_BI_VOL15", "BLEND_60_40_LONG100_LC", "BLEND_60_40_LONG100_LC_EX_CRYPTO",
        "BLEND_70_30_LONG100_LC", "BLEND_60_40_LIVE_LC", "BLEND_60_40_LONG100_TSMOM_BI", "SPY_BH",
    ]
    t1 = payload["trials"]["blend_60_40_long100_lc"]
    t2 = payload["trials"]["blend_60_40_long100_lc_ex_crypto"]
    arms = payload["arms"]
    paired = payload["paired"]
    lines = [
        "# Unlevered 60/40 All-Weather Core: `LONG100 + TSMOM_LONG_CASH_VOL15` (S1 Report)",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-20-blend-long100-tsmom-lc-prereg.md` (`SHA-256: {prereg_sha}`)",
        f"- **Window**: `{payload['window'][0]} .. {payload['window'][1]}` (`{payload['oos_days']}` trading days, `holdout 2026-06-18+` **SEALED**)",
        f"- **Note**: Separate preregistration from frozen Scheme 2 (`5a16c873...`). `TSMOM_LONG_CASH_VOL15` was observed in Scheme 2 (`K=51`), so live confirmation still requires sealed holdout / forward S2 paper.",
        "",
        "## Verdicts",
        f"- `BLEND_60_40_LONG100_LC` (`K=53`): **`{t1['verdict']}`** — `{t1['gates']}`",
        f"- `BLEND_60_40_LONG100_LC_EX_CRYPTO` (`K=54`): **`{t2['verdict']}`** — `{t2['gates']}`",
        "",
        "## 1. Full 13.4-Year Performance",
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
        "## 2. Paired Comparisons (`z_week`)",
        f"- `BLEND_60_40_LONG100_LC` vs `LIVE_EXACT`: `{paired['blend_lc_vs_live']['mean_diff_bps']:+.2f} bps/d (z={paired['blend_lc_vs_live']['z_week']:+.2f})`",
        f"- `BLEND_60_40_LONG100_LC` vs `BLEND_60_40_LONG100_TSMOM_BI` (Scheme 2 `K=52`): `{paired['blend_lc_vs_bi_blend']['mean_diff_bps']:+.2f} bps/d (z={paired['blend_lc_vs_bi_blend']['z_week']:+.2f})`",
        f"- `BLEND_60_40_LONG100_LC_EX_CRYPTO` vs `LIVE_EXACT`: `{paired['blend_lc7_vs_live']['mean_diff_bps']:+.2f} bps/d (z={paired['blend_lc7_vs_live']['z_week']:+.2f})`",
        f"- `BLEND_70_30_LONG100_LC` vs `LIVE_EXACT`: `{paired['blend_70_30_vs_live']['mean_diff_bps']:+.2f} bps/d (z={paired['blend_70_30_vs_live']['z_week']:+.2f})`",
        "",
        "## 3. Sub-Periods & 2022 Isolation (Return / Sharpe / MaxDD)",
        "",
        "| Arm | `2013-2017` | `2018-2021` | `2022-2026H1` | `2018-2026H1` | `2022 only` |",
        "|---|---|---|---|---|---|",
    ])
    for name in order:
        cells = []
        for sk in ("2013-2017", "2018-2021", "2022-2026H1", "2018-2026H1", "2022_only"):
            d = payload["subperiods"][sk][name]
            cells.append(f"{d['ret']*100:+.2f}% / {d['sharpe']:.2f} / {d['dd']*100:.1f}%")
        lines.append(f"| `{name}` | " + " | ".join(cells) + " |")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(REPO / "data/factor_mining"))
    ap.add_argument("--append-ledger", action="store_true")
    args = ap.parse_args()
    t0 = time.monotonic()
    sha = guard_prereg()
    res = run_study(Path(args.root))
    res["generated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    res["prereg_sha256"] = sha
    res["elapsed_sec"] = round(time.monotonic() - t0, 2)
    RESULTS_JSON.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report(res, sha, REPORT_MD)
    if args.append_ledger:
        written = append_to_ledger(res, sha)
        print("Appended ledger:", [(r.get("track"), r.get("idea_id"), r.get("K"), r.get("verdict")) for r in written])
    for k in ("LIVE_EXACT", "LONG100_UNGATED", "TSMOM_LONG_CASH_VOL15", "BLEND_60_40_LONG100_LC", "BLEND_60_40_LONG100_LC_EX_CRYPTO", "BLEND_70_30_LONG100_LC", "BLEND_60_40_LONG100_TSMOM_BI", "SPY_BH"):
        m = res["arms"][k]
        print(f"{k:33s}: ret={m['total_return']*100:+7.2f}% cagr={m['cagr']*100:+6.2f}% sr={m['sharpe']:+.3f} dd={m['max_drawdown']*100:6.2f}% cal={m['calmar']:.3f}")
    print(f"VERDICTS: LC={res['trials']['blend_60_40_long100_lc']['verdict']} | LC_EX={res['trials']['blend_60_40_long100_lc_ex_crypto']['verdict']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
