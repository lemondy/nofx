"""Pre-registered Tiered Entry-Margin ROE Take-Profit (100% / 200% @ 3x) vs Online Live Baselines.

Bound to:
  docs/research/2026-12-20-fq-live-tiered-tp-prereg.md
  PREREG_SHA256 = 7b1a009767750df6113b919fea9c3f5a86f9bf8ea0530e8c1452d3432f5faccc

Compares identical entries & stops with 4 exit variants on BOTH online live strategies:
  1. US Live `mom_ls_invvol_v1` (us_broad ~541 syms, 2013-01-02..2026-06-08, holdout 2026-06-18+ sealed)
  2. Crypto Live `ls_invvol_protected_v1` (frozen h=3 `f_0260be50`, real funding,
     val 2025-05-04..2026-05-28 + train-era diag 2022-09-01..2025-05-03, holdout 2026-05-29+ sealed)

All simulations run through scripts/backtest/nt_engine.py (NautilusTrader 1.222.0 + QuantStats 0.0.86).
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
    cross_asset_tsmom_s1_study as s2,
    evolution_ledger,
    fq_us_beta_trend_s1_study as bt1,
    fq_us_live_vs_qlib_s1_study as lvq,
    nt_engine,
    us_sue4_walkforward_s1_study as wf,
)
from scripts.factor_mining import panel, quant_targets
from scripts.factor_mining.ensemble import ensemble_scores

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-20-fq-live-tiered-tp-prereg.md"
PREREG_SHA256 = "7b1a009767750df6113b919fea9c3f5a86f9bf8ea0530e8c1452d3432f5faccc"
RESULTS_JSON = REPO / "docs/research/2026-12-20-fq-live-tiered-tp-results.json"
REPORT_MD = REPO / "docs/research/2026-12-20-fq-live-tiered-tp-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

INITIAL_CAPITAL = 100_000.0
COMMISSION = 0.0005
SLIPPAGE = 0.0003
LEVERAGE = 3.0

US_START = "2013-01-02"
US_END = "2026-06-08"
US_REBAL_DAYS = 20

CRYPTO_VAL_START = "2025-05-04"
CRYPTO_VAL_END = "2026-05-28"
CRYPTO_DIAG_START = "2022-09-01"
CRYPTO_DIAG_END = "2025-05-03"
CRYPTO_HOLDOUT_SEAL = "2026-05-29"

TP_ARMS = [
    ("BASE_NO_TP", 0.0, 0.0, "both"),
    ("TP_BOTH_100_200", 1.0, 2.0, "both"),
    ("TP_SHORT_100_200", 1.0, 2.0, "short"),
    ("TP_BOTH_200", 0.0, 2.0, "both"),
]


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _strip_eq(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if k != "equity"}


def _equity_metrics(eq: pd.Series, ppy: int) -> dict[str, Any]:
    m = nt_engine.compute_metrics(eq, periods_per_year=ppy, initial_capital=INITIAL_CAPITAL)
    return {
        "total_return": round(float(m.get("total_return", 0.0)), 6),
        "cagr": round(float(m.get("cagr", 0.0)), 6),
        "sharpe": round(float(m.get("sharpe", 0.0)), 4),
        "calmar": round(float(m.get("calmar", 0.0)), 4),
        "max_drawdown": round(float(m.get("max_drawdown", 0.0)), 6),
        "volatility": round(float(m.get("volatility", 0.0)), 6),
    }


def _paired_diff(cand_eq: pd.Series, base_eq: pd.Series) -> dict[str, Any]:
    idx = cand_eq.index.intersection(base_eq.index)
    r_c = cand_eq.reindex(idx).pct_change().dropna()
    r_b = base_eq.reindex(idx).pct_change().dropna()
    diff = (r_c - r_b).dropna()
    if diff.empty:
        return {"mean_diff_bps": 0.0, "se_bps": None, "z_week": None, "n_days": 0, "n_weeks": 0}
    iso = diff.index.isocalendar()
    grp = diff.groupby([iso.year.to_numpy(), iso.week.to_numpy()]).sum()
    n_w = len(grp)
    mean_d = float(diff.mean())
    if n_w < 2:
        return {"mean_diff_bps": round(mean_d * 1e4, 4), "se_bps": None, "z_week": None, "n_days": len(diff), "n_weeks": n_w}
    w_mean = float(grp.mean())
    w_se = float(grp.std(ddof=1) / np.sqrt(n_w))
    z_w = (w_mean / w_se) if w_se > 0 else 0.0
    return {
        "mean_diff_bps": round(mean_d * 1e4, 4),
        "se_bps": round((w_se * (n_w / len(diff))) * 1e4, 4),
        "z_week": round(float(z_w), 3),
        "n_days": int(len(diff)),
        "n_weeks": int(n_w),
    }


def _subperiod_table(arms: dict[str, dict[str, Any]], ranges: list[tuple[str, str, str]], ppy: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for label, start, end in ranges:
        row: dict[str, Any] = {}
        for name, arm in arms.items():
            eq = arm["equity"]
            sub = eq[(eq.index >= pd.Timestamp(start)) & (eq.index <= pd.Timestamp(end))]
            if len(sub) < 5:
                row[name] = {"ret": None, "sharpe": None, "max_dd": None}
                continue
            m = nt_engine.compute_metrics(sub, periods_per_year=ppy, initial_capital=float(sub.iloc[0]))
            row[name] = {
                "ret": round(float(m.get("total_return", 0.0)), 6),
                "sharpe": round(float(m.get("sharpe", 0.0)), 3),
                "max_dd": round(float(m.get("max_drawdown", 0.0)), 6),
            }
        out[label] = row
    return out


def _post_trigger_drift(
    events: list[dict[str, Any]],
    frames: dict[str, pd.DataFrame],
    rebal_dates: pd.DatetimeIndex,
) -> dict[str, Any]:
    """Measure what actually happened after TP trigger if held to the next scheduled rebalance open."""
    rebal_sorted = sorted(pd.Timestamp(d).tz_localize(None).normalize() for d in rebal_dates)
    rebal_exec_days: list[pd.Timestamp] = []
    # Build sorted trading dates map per symbol for O(log n) lookup.
    sym_opens: dict[str, pd.Series] = {}
    for sym, df in frames.items():
        idx = pd.DatetimeIndex(df.index)
        if idx.tz is not None:
            idx = idx.tz_convert("UTC").tz_localize(None)
        sym_opens[sym] = pd.Series(df["open"].to_numpy(dtype=float), index=idx.normalize()).sort_index()
        sym_opens[sym] = sym_opens[sym][~sym_opens[sym].index.duplicated(keep="last")]

    buckets: dict[str, list[dict[str, float]]] = {}
    for ev in events:
        sym = ev["symbol"]
        side = ev["side"]
        stage = int(ev["stage"])
        entry_px = float(ev["entry_px"])
        trig_open = float(ev["exec_open_px"])
        exec_day = pd.Timestamp(ev["exec_day"]).tz_localize(None).normalize()
        if entry_px <= 0 or trig_open <= 0 or sym not in sym_opens:
            continue
        # Find next scheduled rebalance signal strictly after trigger execution day, then its next open.
        next_sig = next((d for d in rebal_sorted if d >= exec_day), None)
        s = sym_opens[sym]
        if next_sig is None:
            end_px = float(s.iloc[-1])
        else:
            after = s.index[s.index > next_sig]
            end_px = float(s.loc[after[0]]) if len(after) > 0 else float(s.iloc[-1])
        sign = 1.0 if side == "long" else -1.0
        # Return from trigger open to rebalance open (positive => continued winning!)
        drift_from_trig = sign * (end_px / trig_open - 1.0)
        # Total return vs entry if held un-trimmed to rebalance open
        ret_vs_entry = sign * (end_px / entry_px - 1.0)
        # Return at trigger vs entry
        trig_vs_entry = sign * (trig_open / entry_px - 1.0)
        key = f"{side}_stage{stage}"
        buckets.setdefault(key, []).append({
            "drift_from_trig": float(drift_from_trig),
            "ret_vs_entry": float(ret_vs_entry),
            "trig_vs_entry": float(trig_vs_entry),
            "continued": 1.0 if drift_from_trig > 0 else 0.0,
            "round_tripped_to_loss": 1.0 if ret_vs_entry <= 0 else 0.0,
            "gave_back_half": 1.0 if ret_vs_entry <= trig_vs_entry * 0.5 else 0.0,
        })

    summary: dict[str, Any] = {}
    for key, rows in sorted(buckets.items()):
        arr_d = np.array([r["drift_from_trig"] for r in rows])
        arr_e = np.array([r["ret_vs_entry"] for r in rows])
        summary[key] = {
            "count": len(rows),
            "pct_continued_higher": round(float(np.mean([r["continued"] for r in rows])), 4),
            "pct_gave_back_half": round(float(np.mean([r["gave_back_half"] for r in rows])), 4),
            "pct_round_tripped_loss": round(float(np.mean([r["round_tripped_to_loss"] for r in rows])), 4),
            "mean_drift_from_trig": round(float(np.mean(arr_d)), 4),
            "median_drift_from_trig": round(float(np.median(arr_d)), 4),
            "mean_final_vs_entry": round(float(np.mean(arr_e)), 4),
        }
    return summary


def _classify(
    cand: dict[str, Any],
    base: dict[str, Any],
    paired: dict[str, Any],
    sub_pos: int | None = None,
    sub_total: int | None = None,
) -> tuple[str, dict[str, Any]]:
    d_ret = float(cand["total_return"]) - float(base["total_return"])
    d_sr = float(cand["sharpe"]) - float(base["sharpe"])
    # max_drawdown is negative (e.g. -0.224); higher = less negative = better
    d_dd_improve = float(cand["max_drawdown"]) - float(base["max_drawdown"])
    z_w = paired.get("z_week")
    z_val = float(z_w) if z_w is not None else 0.0
    sub_ok = True if sub_total is None else ((sub_pos or 0) >= 2)
    checks = {
        "d_total_return": round(d_ret, 6),
        "d_sharpe": round(d_sr, 4),
        "d_max_dd_improve_pp": round(d_dd_improve * 100.0, 3),
        "z_week": z_w,
        "sub_pos": sub_pos,
        "sub_total": sub_total,
    }
    if (d_ret > 0.0 or (d_sr >= 0.03 and d_dd_improve >= 0.0)) and z_val >= 1.0 and sub_ok:
        return "screen_pass", checks
    if d_ret < 0.0 and d_sr < 0.0:
        return "fail", checks
    if z_val <= -1.0:
        return "fail", checks
    if d_dd_improve >= 0.01 and d_sr >= -0.05:
        return "partial", checks
    if d_ret > 0.0 or d_sr > 0.0:
        return "partial", checks
    return "fail", checks


def _build_us_live_targets(feats, present, rebal_dates) -> pd.DataFrame:
    l_cap = 0.20 * 0.50
    s_cap = 0.20 * 0.50
    rows: dict[pd.Timestamp, dict[str, float]] = {}
    for d in rebal_dates:
        elig = feats["eligible"].loc[d]
        names = [s for s in present if bool(elig.get(s, False))]
        if len(names) < 10:
            continue
        sig = feats["signal"].loc[d, names].dropna().sort_values(ascending=False)
        vol = feats["volatility"].loc[d, names].dropna()
        n = len(sig)
        k = max(1, int(np.floor(n * 0.20)))
        long_names = [s for s in sig.index[:k] if s in vol.index and vol[s] > 0]
        short_names = [s for s in sig.index[-k:] if s in vol.index and vol[s] > 0]
        row: dict[str, float] = {}
        if long_names:
            inv = 1.0 / vol.loc[long_names]
            w = (inv / inv.sum()) * 0.50
            w = bt1.lvq._cap_weights(w, l_cap) if hasattr(bt1.lvq, "_cap_weights") else _cap_leg(w, 0.50, l_cap)
            for s, v in w.items():
                row[s] = float(v)
        if short_names:
            inv = 1.0 / vol.loc[short_names]
            w = (inv / inv.sum()) * 0.50
            w = bt1.lvq._cap_weights(w, s_cap) if hasattr(bt1.lvq, "_cap_weights") else _cap_leg(w, 0.50, s_cap)
            for s, v in w.items():
                row[s] = -float(v)
        rows[pd.Timestamp(d, tz="UTC")] = row
    df = pd.DataFrame.from_dict(rows, orient="index").fillna(0.0).sort_index()
    return df


def _cap_leg(w: pd.Series, gross: float, cap: float) -> pd.Series:
    if cap <= 0 or w.empty:
        return w
    cur = w.copy().astype(float)
    for _ in range(10):
        over = cur > cap
        if not over.any():
            break
        cur[over] = cap
        rem = gross - float(cur[over].sum())
        under = ~over
        if not under.any() or rem <= 0:
            break
        cur[under] = cur[under] / float(cur[under].sum()) * rem
    return cur


def _cap_crypto_targets(targets: pd.DataFrame, max_per_side: int = 6, max_name_w: float = 0.10) -> pd.DataFrame:
    out = pd.DataFrame(0.0, index=targets.index, columns=targets.columns)
    for d in targets.index:
        row = targets.loc[d]
        pos = row[row > 0].sort_values(ascending=False)
        neg = row[row < 0].sort_values(ascending=True)
        if len(pos) > max_per_side:
            pos = pos.iloc[:max_per_side]
        if len(neg) > max_per_side:
            neg = neg.iloc[:max_per_side]
        if not pos.empty:
            w = _cap_leg(pos / pos.sum() * 0.50, 0.50, max_name_w)
            for s, v in w.items():
                out.at[d, s] = float(v)
        if not neg.empty:
            w = _cap_leg((-neg) / (-neg).sum() * 0.50, 0.50, max_name_w)
            for s, v in w.items():
                out.at[d, s] = -float(v)
    return out


def _run_suite(
    session: nt_engine.PortfolioEngineSession,
    targets: pd.DataFrame,
    oos_dates: pd.DatetimeIndex,
    frames: dict[str, pd.DataFrame],
    rebal_dates: pd.DatetimeIndex,
    *,
    horizon: int,
    drawdown_scale: bool,
    ppy: int,
    sub_ranges: list[tuple[str, str, str]] | None = None,
) -> dict[str, Any]:
    tz_targets = targets.copy()
    tz_targets.index = (
        pd.DatetimeIndex(tz_targets.index).tz_localize("UTC")
        if pd.DatetimeIndex(tz_targets.index).tz is None
        else pd.DatetimeIndex(tz_targets.index)
    )
    arms: dict[str, dict[str, Any]] = {}
    tp_drifts: dict[str, Any] = {}
    for name, half_roe, full_roe, sides in TP_ARMS:
        ov = nt_engine.PortfolioRiskOverlay(
            long_stop_pct=0.20,
            short_stop_pct=0.20,
            vol_adaptive_stop=False,
            rolling_exit=False,
            drawdown_scale=drawdown_scale,
            horizon=horizon,
            tp_half_roe=half_roe,
            tp_full_roe=full_roe,
            tp_leverage=LEVERAGE,
            tp_sides=sides,
        )
        res = session.run(tz_targets, risk_overlay=ov, compute_full_metrics=False)
        eq = s2._norm_equity(res["equity"], oos_dates)
        em = _equity_metrics(eq, ppy)
        rs = res["risk_stats"]
        events = rs.get("tp_events") or []
        long_h = sum(1 for e in events if e["side"] == "long" and e["stage"] == 1)
        short_h = sum(1 for e in events if e["side"] == "short" and e["stage"] == 1)
        long_f = sum(1 for e in events if e["side"] == "long" and e["stage"] == 2)
        short_f = sum(1 for e in events if e["side"] == "short" and e["stage"] == 2)
        em.update({
            "fills": int(res["fill_count"]),
            "commission": round(float(res["commission"]), 2),
            "stop_loss_count": int(rs["stop_loss_count"]),
            "dd_trim_count": int(rs["dd_trim_count"]),
            "tp_half_count": int(rs["tp_half_count"]),
            "tp_full_count": int(rs["tp_full_count"]),
            "tp_half_long": long_h,
            "tp_half_short": short_h,
            "tp_full_long": long_f,
            "tp_full_short": short_f,
            "carry_paid": round(float((res.get("carry") or {}).get("total_carry_paid", 0.0)), 2),
            "equity": eq,
        })
        arms[name] = em
        if name == "TP_BOTH_100_200" and events:
            tp_drifts[name] = _post_trigger_drift(events, frames, rebal_dates)
        print(
            f"  [{name:17s}] ret={em['total_return']*100:+7.2f}% SR={em['sharpe']:+.3f} "
            f"DD={em['max_drawdown']*100:+.2f}% SL={em['stop_loss_count']} "
            f"TP½={em['tp_half_count']}({long_h}L/{short_h}S) TP1={em['tp_full_count']}({long_f}L/{short_f}S)",
            flush=True,
        )

    base = arms["BASE_NO_TP"]
    subs = _subperiod_table(arms, sub_ranges, ppy) if sub_ranges else {}
    paired: dict[str, Any] = {}
    verdicts: dict[str, Any] = {}
    for name, _, _, _ in TP_ARMS[1:]:
        p = _paired_diff(arms[name]["equity"], base["equity"])
        paired[name] = p
        sub_pos = None
        sub_total = None
        if sub_ranges:
            sub_total = len(sub_ranges)
            sub_pos = sum(
                1 for k, _, _ in sub_ranges
                if subs[k][name]["ret"] is not None and subs[k]["BASE_NO_TP"]["ret"] is not None
                and subs[k][name]["ret"] >= subs[k]["BASE_NO_TP"]["ret"]
            )
        v, checks = _classify(arms[name], base, p, sub_pos=sub_pos, sub_total=sub_total)
        verdicts[name] = {"verdict": v, "checks": checks}

    return {
        "arms": {k: _strip_eq(v) for k, v in arms.items()},
        "paired_vs_base": paired,
        "verdicts": verdicts,
        "subperiods": subs,
        "post_trigger_drift": tp_drifts,
    }


def _run_us(root: Path) -> dict[str, Any]:
    print("=== US LIVE `mom_ls_invvol_v1` (us_broad 541, 2013-01-02..2026-06-08, holdout sealed) ===", flush=True)
    panels_obj, _ = bt1._build_panels_from_2011(root)
    cal = panels_obj.mask.index
    oos_mask = (cal >= pd.Timestamp(US_START)) & (cal <= pd.Timestamp(US_END))
    oos_dates = cal[oos_mask]
    s0 = int(np.flatnonzero(oos_mask)[0])
    s1 = min(len(cal) - 1, int(np.flatnonzero(oos_mask)[-1]) + 6)
    bt_dates = cal[s0 : s1 + 1]
    rebal_dates = oos_dates[::US_REBAL_DAYS]

    feats, present = bt1._prepare_mom_features(panels_obj, list(panels_obj.mask.columns))
    t_live = bt1._build_gated_targets(feats, present, rebal_dates, long_gross=0.50, short_gross=0.50, trend_on_map=None)
    active = [c for c in t_live.columns if c in present and (t_live[c].abs() > 0).any()]
    frames = lvq._make_nt_frames(panels_obj, active, bt_dates)

    # Note: leverage=1.0 on Nautilus margin engine controls notional (targets sum to 1.0 gross);
    # tp_leverage=3.0 computes the exact live 3x entry-margin ROE threshold (33.3% / 66.7% move).
    with nt_engine.PortfolioEngineSession(
        frames,
        market="us",
        bar_interval="1d",
        initial_capital=INITIAL_CAPITAL,
        execution="next_open",
        commission=COMMISSION,
        slippage=SLIPPAGE,
        leverage=1.0,
        periods_per_year=252,
    ) as sess:
        res = _run_suite(
            sess, t_live[active], oos_dates, frames, rebal_dates,
            horizon=20, drawdown_scale=True, ppy=252, sub_ranges=s2.SUB_RANGES,
        )
    res["universe_size"] = len(panels_obj.mask.columns)
    res["active_symbols"] = len(active)
    res["days"] = len(oos_dates)
    res["window"] = [US_START, US_END]
    return res


def _run_crypto_window(
    panels_obj,
    scores: pd.DataFrame,
    factors: list[dict[str, Any]],
    start: str,
    end: str,
    label: str,
    *,
    cap6: bool = False,
) -> dict[str, Any]:
    dates = panels_obj.mask.index[
        (panels_obj.mask.index >= pd.Timestamp(start))
        & (panels_obj.mask.index <= pd.Timestamp(end))
    ]
    print(f"=== CRYPTO `{label}` ({dates[0].date()}..{dates[-1].date()}, cap6={cap6}) ===", flush=True)
    targets_raw, _, _ = quant_targets._historical_targets(panels_obj, scores, factors, dates)
    targets_use = _cap_crypto_targets(targets_raw, max_per_side=6) if cap6 else targets_raw
    # Extract distinct scheduled rebalance dates (every 3 days as in _historical_targets).
    rebal_dates = dates[::3]
    # Keep ALL daily bars in `frames`, while passing targets strictly on rebalance dates
    # so intermediate days t+1 / t+2 are simulated without resetting tp_stage!
    frames, rates, active_all = quant_targets._frames_rates(panels_obj, targets_use)
    tgt_rebal = active_all.loc[rebal_dates]
    oos_dates = pd.DatetimeIndex(dates)
    carry = nt_engine.CarryConfig(market="crypto", funding_rates=rates)
    with nt_engine.PortfolioEngineSession(
        frames,
        market="crypto",
        bar_interval="1d",
        initial_capital=INITIAL_CAPITAL,
        execution="next_open",
        commission=COMMISSION,
        slippage=SLIPPAGE,
        leverage=1.0,
        carry=carry,
        periods_per_year=365,
    ) as sess:
        res = _run_suite(
            sess, tgt_rebal, oos_dates, frames, rebal_dates,
            horizon=3, drawdown_scale=False, ppy=365, sub_ranges=None,
        )
    res["days"] = len(oos_dates)
    res["window"] = [str(dates[0].date()), str(dates[-1].date())]
    res["active_symbols"] = len(frames)
    return res


def _write_report(payload: dict[str, Any]) -> None:
    lines = [
        "# 实盘基线分级止盈回测报告（`100% / 200% ROE @ 3x`）",
        "",
        f"- **日期**：{dt.date.today().isoformat()}",
        f"- **预注册**：[2026-12-20-fq-live-tiered-tp-prereg.md](file:///Users/zhangyun/workspace/nofx/docs/research/2026-12-20-fq-live-tiered-tp-prereg.md)（SHA-256: `{payload['prereg_sha256']}`）",
        f"- **引擎**：`NautilusTrader {payload['nt_version']}` + `QuantStats`（`next_open`，`commission=0.0005`，`slippage=0.0003`，严格因果 `close[t] -> open[t+1]`，`reduce_only=True`）",
        "- **数据封存**：美股 `2026-06-18+` 与加密 `2026-05-29+` `holdout` 严格排除；未修改 `data/data.db` 实盘配置。",
        "",
        "## 1. 美股实盘基线 `mom_ls_invvol_v1`（`us_broad 541`, `2013-01-02..2026-06-08`）",
        "",
        "| 出场变体 | 累计收益 | CAGR | Sharpe | Calmar | MaxDD | 止损次数 | TP½ (L/S) | TP全平 (L/S) | vs 基线 (bps/d, z_w) | 判定 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    us = payload["us_live"]
    for name, _, _, _ in TP_ARMS:
        a = us["arms"][name]
        pv = "baseline" if name == "BASE_NO_TP" else f"{us['paired_vs_base'][name]['mean_diff_bps']:+.2f} (z={us['paired_vs_base'][name]['z_week']:+.2f})"
        vd = "基线" if name == "BASE_NO_TP" else us["verdicts"][name]["verdict"]
        lines.append(
            f"| `{name}` | {a['total_return']*100:+.2f}% | {a['cagr']*100:+.2f}% | {a['sharpe']:+.3f} | {a['calmar']:+.3f} | "
            f"{a['max_drawdown']*100:+.2f}% | {a['stop_loss_count']} | {a['tp_half_count']} ({a['tp_half_long']}/{a['tp_half_short']}) | "
            f"{a['tp_full_count']} ({a['tp_full_long']}/{a['tp_full_short']}) | {pv} | `{vd}` |"
        )
    if us.get("subperiods"):
        lines += ["", "### 美股分时期收益 / Sharpe", "", "| 时期 | `BASE_NO_TP` | `TP_BOTH_100_200` | `TP_SHORT_100_200` | `TP_BOTH_200` |", "|---|---:|---:|---:|---:|"]
        for k, _, _ in s2.SUB_RANGES:
            row = us["subperiods"][k]
            cells = [f"{row[n]['ret']*100:+.2f}% / {row[n]['sharpe']:+.2f}" for n, _, _, _ in TP_ARMS]
            lines.append(f"| `{k}` | " + " | ".join(cells) + " |")
    if us.get("post_trigger_drift", {}).get("TP_BOTH_100_200"):
        lines += ["", "### 美股触发 `+100% / +200% ROE` 后若不卖拿至下一调仓日", "", "| 分组 | 次数 | 继续朝盈利走 | 回吐超一半 | 回吐至 ≤0% | 触发后均漂移 | 最终均相对开仓 |", "|---|---:|---:|---:|---:|---:|---:|"]
        for k, d in us["post_trigger_drift"]["TP_BOTH_100_200"].items():
            lines.append(
                f"| `{k}` | {d['count']} | {d['pct_continued_higher']*100:.1f}% | {d['pct_gave_back_half']*100:.1f}% | "
                f"{d['pct_round_tripped_loss']*100:.1f}% | {d['mean_drift_from_trig']*100:+.2f}% | {d['mean_final_vs_entry']*100:+.2f}% |"
            )

    for section_key, title in [
        ("crypto_val", "2. 加密实盘基线 `ls_invvol_protected_v1` 主 `val`（`2025-05-04..2026-05-28`, 真实资金费）"),
        ("crypto_val_cap6", "3. 加密实盘小资金约束诊断 `CAP6`（`max_positions_per_side=6`, `2025-05-04..2026-05-28`）"),
        ("crypto_train_diag", "4. 加密历史诊断（`2022-09-01..2025-05-03`，⚠️ 属 `f_0260be50` 训练期内，仅看出场机制）"),
    ]:
        cr = payload[section_key]
        lines += [
            "", f"## {title}", "",
            "| 出场变体 | 累计收益 | Sharpe | MaxDD | 资金费 | 止损 | TP½ (L/S) | TP全平 (L/S) | vs 基线 (bps/d, z_w) | 判定 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
        for name, _, _, _ in TP_ARMS:
            a = cr["arms"][name]
            pv = "baseline" if name == "BASE_NO_TP" else f"{cr['paired_vs_base'][name]['mean_diff_bps']:+.2f} (z={cr['paired_vs_base'][name]['z_week']:+.2f})"
            vd = "基线" if name == "BASE_NO_TP" else cr["verdicts"][name]["verdict"]
            lines.append(
                f"| `{name}` | {a['total_return']*100:+.2f}% | {a['sharpe']:+.3f} | {a['max_drawdown']*100:+.2f}% | "
                f"${a['carry_paid']:,.0f} | {a['stop_loss_count']} | {a['tp_half_count']} ({a['tp_half_long']}/{a['tp_half_short']}) | "
                f"{a['tp_full_count']} ({a['tp_full_long']}/{a['tp_full_short']}) | {pv} | `{vd}` |"
            )
        if cr.get("post_trigger_drift", {}).get("TP_BOTH_100_200"):
            lines += ["", "| 触发分组 | 次数 | 继续朝盈利走 | 回吐超一半 | 回吐至 ≤0% | 触发后均漂移 | 最终均相对开仓 |", "|---|---:|---:|---:|---:|---:|---:|"]
            for k, d in cr["post_trigger_drift"]["TP_BOTH_100_200"].items():
                lines.append(
                    f"| `{k}` | {d['count']} | {d['pct_continued_higher']*100:.1f}% | {d['pct_gave_back_half']*100:.1f}% | "
                    f"{d['pct_round_tripped_loss']*100:.1f}% | {d['mean_drift_from_trig']*100:+.2f}% | {d['mean_final_vs_entry']*100:+.2f}% |"
                )

    lines += ["", f"- 账本写入：`fq_us` `K={payload['ledger_keys']['fq_us']}`；`fq_crypto` `K={payload['ledger_keys']['fq_crypto']}`。", ""]
    REPORT_MD.write_text("\n".join(lines), encoding="utf-8")


def _append_ledger(payload: dict[str, Any]) -> dict[str, list[int]]:
    recorded: dict[str, list[int]] = {"fq_us": [], "fq_crypto": []}
    for track, section, base_ver in [
        ("fq_us", payload["us_live"], "mom_ls_invvol_v1_live_exact"),
        ("fq_crypto", payload["crypto_val"], "ls_invvol_protected_v1_live"),
    ]:
        for name, _, _, _ in TP_ARMS[1:]:
            a = section["arms"][name]
            b = section["arms"]["BASE_NO_TP"]
            p = section["paired_vs_base"][name]
            v = section["verdicts"][name]
            def build(k, _prev, _name=name, _a=a, _b=b, _p=p, _v=v, _bv=base_ver):
                return {
                    "stage": "S1",
                    "change_type": "C",
                    "idea_id": f"{track}-tiered-tp-{_name.lower()}-v1",
                    "baseline_version": _bv,
                    "prereg": str(PREREG.relative_to(REPO)),
                    "prereg_sha256": PREREG_SHA256,
                    "engine": "nautilus_trader",
                    "nt_version": payload["nt_version"],
                    "verdict": _v["verdict"],
                    "delta": _p["mean_diff_bps"],
                    "z": _p["z_week"],
                    "total_return": _a["total_return"],
                    "base_total_return": _b["total_return"],
                    "sharpe": _a["sharpe"],
                    "base_sharpe": _b["sharpe"],
                    "max_drawdown": _a["max_drawdown"],
                    "base_max_drawdown": _b["max_drawdown"],
                    "tp_half_count": _a["tp_half_count"],
                    "tp_full_count": _a["tp_full_count"],
                    "checks": _v["checks"],
                    "scored_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                }
            ev = evolution_ledger.append_event(str(LEDGER), track, build)
            recorded[track].append(int(ev["K"]))
    return recorded


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", default=str(REPO / "data/factor_mining"))
    ap.add_argument("--no-ledger", action="store_true")
    args = ap.parse_args()

    t0 = time.monotonic()
    sha = guard_prereg()
    root = Path(args.data_root)

    us_res = _run_us(root)

    # Crypto (strictly seal 2026-05-29+)
    factors, _ = quant_targets._load_frozen(root)
    c_panels = panel.load_panels("crypto", root)
    keep_mask = c_panels.mask.index < pd.Timestamp(CRYPTO_HOLDOUT_SEAL)
    c_panels = panel.Panels(
        fields={k: v.loc[keep_mask] for k, v in c_panels.fields.items()},
        mask=c_panels.mask.loc[keep_mask],
        benchmark_close=c_panels.benchmark_close.loc[keep_mask] if c_panels.benchmark_close is not None else None,
        benchmark_open=c_panels.benchmark_open.loc[keep_mask] if c_panels.benchmark_open is not None else None,
        meta=dict(c_panels.meta),
        windows=dict(c_panels.windows),
    )
    scores = ensemble_scores(factors, c_panels)
    c_val = _run_crypto_window(c_panels, scores, factors, CRYPTO_VAL_START, CRYPTO_VAL_END, "VAL_OOS")
    c_val_cap6 = _run_crypto_window(c_panels, scores, factors, CRYPTO_VAL_START, CRYPTO_VAL_END, "VAL_CAP6", cap6=True)
    c_diag = _run_crypto_window(c_panels, scores, factors, CRYPTO_DIAG_START, CRYPTO_DIAG_END, "TRAIN_DIAG")

    payload: dict[str, Any] = {
        "date": dt.date.today().isoformat(),
        "prereg_sha256": sha,
        "nt_version": nt_engine.nt_version(),
        "runtime_sec": round(time.monotonic() - t0, 1),
        "us_live": us_res,
        "crypto_val": c_val,
        "crypto_val_cap6": c_val_cap6,
        "crypto_train_diag": c_diag,
        "ledger_keys": {"fq_us": [], "fq_crypto": []},
    }
    if not args.no_ledger:
        payload["ledger_keys"] = _append_ledger(payload)

    RESULTS_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_report(payload)
    print(f"Done in {payload['runtime_sec']}s -> {REPORT_MD}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
