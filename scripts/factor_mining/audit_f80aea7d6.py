"""Forensic outlier & crash-coin audit of crypto factor `f_80aea7d6` vs `f_448899ef`.

Investigates why `f_80aea7d6` (`Mean(Sqrt(Median(Power(Less($ret,0),2),20)),90)`, h=1, dir=-1)
reported stored `val_ls = 1.148` and NautilusTrader `1x +63.6% / 2x +58.4%`, while its
near-identical AST twin `f_448899ef` (`Mean` instead of `Median`) lost `-11.0% / -13.3%`.

Strictly uses `train` + `val` only (`holdout` 100% sealed). Zero edits to live configs.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import nt_engine
from scripts.factor_mining import expr, hard_gate_audit as h1, panel

REPO = Path(__file__).resolve().parents[2]
FM_ROOT = REPO / "data/factor_mining"
OUT_JSON = REPO / "docs/research/2026-12-20-f80aea7d6-forensic.json"
OUT_MD = REPO / "docs/research/2026-12-20-f80aea7d6-forensic.md"

F_MED = ("f_80aea7d6", "Mean(Sqrt(Median(Power(Less($ret,0),2),20)),90)", -1)
F_MEAN = ("f_448899ef", "Mean(Sqrt(Mean(Power(Less($ret,0),2),30)),90)", -1)


def _run_nt_ls(frames: dict[str, pd.DataFrame], tgt: pd.DataFrame, *, comm: float = 0.0005, slip: float = 0.0003) -> dict[str, Any]:
    active = [c for c in tgt.columns if c in frames and (tgt[c].abs() > 0).any()]
    if not active:
        return {"total_return": 0.0, "sharpe": 0.0, "max_drawdown": 0.0}
    bt = nt_engine.run_portfolio(
        {s: frames[s] for s in active},
        tgt[active],
        market="crypto",
        bar_interval="1d",
        initial_capital=100_000.0,
        execution="next_open",
        commission=comm,
        slippage=slip,
        leverage=1.0,
        carry=None,
        risk_overlay=None,
        fractional=True,
        periods_per_year=365,
    )
    m = bt["metrics"]
    return {
        "total_return": round(float(m.get("total_return", 0.0)), 6),
        "sharpe": round(float(m.get("sharpe", 0.0)), 4),
        "max_drawdown": round(float(m.get("max_drawdown", 0.0)), 6),
    }


def _forensic_factor(
    *,
    fid: str,
    fexpr: str,
    direction: int,
    panels_obj: panel.Panels,
    nt_frames: dict[str, pd.DataFrame],
    val_dates: pd.DatetimeIndex,
    raw_fwd_1d: pd.DataFrame,
) -> dict[str, Any]:
    score = expr.evaluate_expr(fexpr, panels_obj.fields) * float(direction)
    score = score.replace([np.inf, -np.inf], np.nan)
    tgt_full = h1._build_ls_targets(score, panels_obj.mask, val_dates, 1)

    # Diagnostic PnL attribution (frictionless open[t+1]->open[t+2] matching forward_target)
    t_naive = tgt_full.copy()
    t_naive.index = pd.DatetimeIndex(t_naive.index).tz_convert("UTC").tz_localize(None)
    w_val = t_naive.reindex(val_dates).fillna(0.0)
    r_val = raw_fwd_1d.reindex(val_dates).fillna(0.0)

    contrib = w_val * r_val
    long_c = contrib.where(w_val > 0, 0.0)
    short_c = contrib.where(w_val < 0, 0.0)
    per_sym = contrib.sum(axis=0).sort_values(ascending=False)
    per_sym_long = long_c.sum(axis=0)
    per_sym_short = short_c.sum(axis=0)

    # Monthly PnL attribution
    daily_sum = contrib.sum(axis=1)
    by_month = {str(p): round(float(v * 100.0), 2) for p, v in daily_sum.groupby(daily_sum.index.to_period("M")).sum().items()}
    pos_months = sum(1 for v in by_month.values() if v > 0)

    # Extreme single-day coin contributions
    flat_c = contrib.stack()
    top_events = flat_c.sort_values(ascending=False).head(8)
    bot_events = flat_c.sort_values(ascending=True).head(5)

    # Winsorized check on daily forward returns (pure diagnostic)
    r_clip30 = r_val.clip(-0.30, 0.30)
    r_clip50 = r_val.clip(-0.50, 0.50)

    # Leave-top-K symbols out in NautilusTrader!
    top_syms = list(per_sym.index)
    nt_all = _run_nt_ls(nt_frames, tgt_full)
    nt_all_2x = _run_nt_ls(nt_frames, tgt_full, comm=0.0010, slip=0.0006)

    # Also test Long-only and Short-only in NautilusTrader
    nt_long = _run_nt_ls(nt_frames, tgt_full.clip(lower=0.0))
    nt_short = _run_nt_ls(nt_frames, tgt_full.clip(upper=0.0))

    leave_out: dict[str, Any] = {}
    for k in (1, 3, 5, 10):
        drop = set(top_syms[:k])
        t_drop = tgt_full.copy()
        for s in drop:
            if s in t_drop.columns:
                t_drop[s] = 0.0
        leave_out[f"ex_top_{k}"] = {
            "dropped": sorted(drop),
            "nt_1x": _run_nt_ls(nt_frames, t_drop),
            "nt_2x": _run_nt_ls(nt_frames, t_drop, comm=0.0010, slip=0.0006),
        }

    # How many days did each symbol sit in short quintile with extreme blow-up/crash?
    top_win_rows = [
        {
            "symbol": str(sym),
            "sum_contrib_pct": round(float(val * 100.0), 2),
            "long_pct": round(float(per_sym_long[sym] * 100.0), 2),
            "short_pct": round(float(per_sym_short[sym] * 100.0), 2),
            "days_long": int((w_val[sym] > 0).sum()),
            "days_short": int((w_val[sym] < 0).sum()),
        }
        for sym, val in per_sym.head(10).items()
    ]
    top_loss_rows = [
        {
            "symbol": str(sym),
            "sum_contrib_pct": round(float(val * 100.0), 2),
            "long_pct": round(float(per_sym_long[sym] * 100.0), 2),
            "short_pct": round(float(per_sym_short[sym] * 100.0), 2),
            "days_long": int((w_val[sym] > 0).sum()),
            "days_short": int((w_val[sym] < 0).sum()),
        }
        for sym, val in per_sym.tail(5).items()
    ]

    return {
        "id": fid,
        "expr": fexpr,
        "val_days": int(len(val_dates)),
        "diag_sum_ls_pct": round(float(daily_sum.sum() * 100.0), 2),
        "diag_long_pct": round(float(long_c.to_numpy().sum() * 100.0), 2),
        "diag_short_pct": round(float(short_c.to_numpy().sum() * 100.0), 2),
        "diag_clip30_pct": round(float((w_val * r_clip30).to_numpy().sum() * 100.0), 2),
        "diag_clip50_pct": round(float((w_val * r_clip50).to_numpy().sum() * 100.0), 2),
        "pos_months": f"{pos_months}/{len(by_month)}",
        "monthly_contrib_pct": by_month,
        "nt_full_1x": nt_all,
        "nt_full_2x": nt_all_2x,
        "nt_long_only_05x": nt_long,
        "nt_short_only_05x": nt_short,
        "leave_top_out": leave_out,
        "top_10_symbols": top_win_rows,
        "worst_5_symbols": top_loss_rows,
        "top_single_day_events": [
            {"date": str(d.date()), "symbol": str(sym), "contrib_pct": round(float(v * 100.0), 3), "w": round(float(w_val.at[d, sym]), 4), "ret_1d_pct": round(float(r_val.at[d, sym] * 100.0), 2)}
            for (d, sym), v in top_events.items()
        ],
        "worst_single_day_events": [
            {"date": str(d.date()), "symbol": str(sym), "contrib_pct": round(float(v * 100.0), 3), "w": round(float(w_val.at[d, sym]), 4), "ret_1d_pct": round(float(r_val.at[d, sym] * 100.0), 2)}
            for (d, sym), v in bot_events.items()
        ],
    }


def main() -> int:
    panels_obj = panel.load_panels("crypto", FM_ROOT)
    sp = panel.make_splits(panels_obj.mask.index, 1, panels_obj.windows)
    _, raw_fwd = panel.forward_target(panels_obj, 1)
    assert raw_fwd.loc[sp["holdout"]].isna().all().all(), "holdout leak guard!"
    val_dates = panels_obj.mask.index[sp["val"]]
    first_hold = panels_obj.mask.index[sp["holdout"]][0]
    bt_dates = panels_obj.mask.index[(panels_obj.mask.index >= val_dates[0]) & (panels_obj.mask.index < first_hold)]
    nt_frames = h1._make_nt_frames(panels_obj, bt_dates)

    # Check stored zoo val_ls
    zoo = json.loads((FM_ROOT / "crypto/zoo.json").read_text(encoding="utf-8"))
    zmap = {f["id"]: f for f in zoo.get("factors", []) if f["id"] in ("f_80aea7d6", "f_448899ef")}

    med = _forensic_factor(
        fid=F_MED[0], fexpr=F_MED[1], direction=F_MED[2],
        panels_obj=panels_obj, nt_frames=nt_frames, val_dates=val_dates, raw_fwd_1d=raw_fwd,
    )
    mean = _forensic_factor(
        fid=F_MEAN[0], fexpr=F_MEAN[1], direction=F_MEAN[2],
        panels_obj=panels_obj, nt_frames=nt_frames, val_dates=val_dates, raw_fwd_1d=raw_fwd,
    )
    payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "val_window": [str(val_dates[0].date()), str(val_dates[-1].date())],
        "holdout_sealed_from": str(first_hold.date()),
        "zoo_stored": {k: {"val": v.get("val"), "train": v.get("train")} for k, v in zmap.items()},
        "f_80aea7d6": med,
        "f_448899ef": mean,
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [
        "# Forensic Outlier Audit: `f_80aea7d6` (`Median`) vs `f_448899ef` (`Mean`)",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Val Window**: `{payload['val_window'][0]} .. {payload['val_window'][1]}` (`holdout` sealed `>= {payload['holdout_sealed_from']}`)",
        f"- **Stored `zoo.json` `val_ls`**: `f_80aea7d6` = `{zmap['f_80aea7d6']['val']['ls_ret']}` vs `f_448899ef` = `{zmap['f_448899ef']['val']['ls_ret']}`",
        "",
        "## 1. Side-by-Side NautilusTrader Decomposition",
        "",
        "| Metric | `f_80aea7d6` (`Median`) | `f_448899ef` (`Mean`) |",
        "|---|---:|---:|",
        f"| NT `1×` (5bp/3bp) Ret / SR / DD | {med['nt_full_1x']['total_return']*100:+.2f}% / {med['nt_full_1x']['sharpe']:+.2f} / {med['nt_full_1x']['max_drawdown']*100:.1f}% | {mean['nt_full_1x']['total_return']*100:+.2f}% / {mean['nt_full_1x']['sharpe']:+.2f} / {mean['nt_full_1x']['max_drawdown']*100:.1f}% |",
        f"| NT `2×` (10bp/6bp) Ret / SR | {med['nt_full_2x']['total_return']*100:+.2f}% / {med['nt_full_2x']['sharpe']:+.2f} | {mean['nt_full_2x']['total_return']*100:+.2f}% / {mean['nt_full_2x']['sharpe']:+.2f} |",
        f"| NT Long-only (0.5x) Ret / SR | {med['nt_long_only_05x']['total_return']*100:+.2f}% / {med['nt_long_only_05x']['sharpe']:+.2f} | {mean['nt_long_only_05x']['total_return']*100:+.2f}% / {mean['nt_long_only_05x']['sharpe']:+.2f} |",
        f"| NT Short-only (0.5x) Ret / SR | {med['nt_short_only_05x']['total_return']*100:+.2f}% / {med['nt_short_only_05x']['sharpe']:+.2f} | {mean['nt_short_only_05x']['total_return']*100:+.2f}% / {mean['nt_short_only_05x']['sharpe']:+.2f} |",
        f"| Frictionless Long / Short / Total | {med['diag_long_pct']:+.1f}% / {med['diag_short_pct']:+.1f}% / {med['diag_sum_ls_pct']:+.1f}% | {mean['diag_long_pct']:+.1f}% / {mean['diag_short_pct']:+.1f}% / {mean['diag_sum_ls_pct']:+.1f}% |",
        f"| Clipped `±50%` / `±30%` daily ret | {med['diag_clip50_pct']:+.1f}% / {med['diag_clip30_pct']:+.1f}% | {mean['diag_clip50_pct']:+.1f}% / {mean['diag_clip30_pct']:+.1f}% |",
        f"| Positive Months | `{med['pos_months']}` | `{mean['pos_months']}` |",
        "",
        "## 2. Leave-Top-K Winners Out (`f_80aea7d6` in NautilusTrader)",
        "",
        "| Subset | Dropped | NT `1×` Ret / SR | NT `2×` Ret / SR |",
        "|---|---|---|---|",
    ]
    for k in ("ex_top_1", "ex_top_3", "ex_top_5", "ex_top_10"):
        d = med["leave_top_out"][k]
        lines.append(
            f"| `{k}` | `{', '.join(d['dropped'])}` | {d['nt_1x']['total_return']*100:+.2f}% / {d['nt_1x']['sharpe']:+.2f} | "
            f"{d['nt_2x']['total_return']*100:+.2f}% / {d['nt_2x']['sharpe']:+.2f} |"
        )
    lines.extend([
        "",
        "## 3. Top 10 Symbol Contributions (`f_80aea7d6`, frictionless diagnostic)",
        "",
        "| Symbol | Total | Long Leg | Short Leg | Days L / S |",
        "|---|---:|---:|---:|---|",
    ])
    for r in med["top_10_symbols"]:
        lines.append(f"| `{r['symbol']}` | {r['sum_contrib_pct']:+.2f}% | {r['long_pct']:+.2f}% | {r['short_pct']:+.2f}% | {r['days_long']} / {r['days_short']} |")
    lines.extend([
        "",
        "## 4. Top Single-Day Events (`f_80aea7d6`)",
        "",
        "| Date | Symbol | Weight | 1d Raw Ret | Portfolio Contrib |",
        "|---|---|---:|---:|---:|",
    ])
    for e in med["top_single_day_events"]:
        lines.append(f"| `{e['date']}` | `{e['symbol']}` | {e['w']:+.4f} | {e['ret_1d_pct']:+.1f}% | {e['contrib_pct']:+.2f}% |")
    lines.extend(["", "## 5. Monthly Contributions (`f_80aea7d6` vs `f_448899ef`)", "", "| Month | `f_80aea7d6` | `f_448899ef` |", "|---|---:|---:|"])
    for m_k in sorted(set(med["monthly_contrib_pct"]) | set(mean["monthly_contrib_pct"])):
        lines.append(f"| `{m_k}` | {med['monthly_contrib_pct'].get(m_k, 0):+.2f}% | {mean['monthly_contrib_pct'].get(m_k, 0):+.2f}% |")
    lines.append("")
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")

    print(f"MED  NT 1x={med['nt_full_1x']['total_return']*100:+.2f}% (SR {med['nt_full_1x']['sharpe']:+.2f}) | ex_top1={med['leave_top_out']['ex_top_1']['nt_1x']['total_return']*100:+.2f}% | ex_top3={med['leave_top_out']['ex_top_3']['nt_1x']['total_return']*100:+.2f}% | ex_top5={med['leave_top_out']['ex_top_5']['nt_1x']['total_return']*100:+.2f}% | pos_m={med['pos_months']}")
    print(f"MEAN NT 1x={mean['nt_full_1x']['total_return']*100:+.2f}% (SR {mean['nt_full_1x']['sharpe']:+.2f}) | pos_m={mean['pos_months']}")
    print("Top 5 symbols:", [(r['symbol'], r['sum_contrib_pct'], r['short_pct']) for r in med['top_10_symbols'][:5]])
    print("Top 3 day events:", med['top_single_day_events'][:3])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
