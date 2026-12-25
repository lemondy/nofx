"""Pre-registered P2_CROWD Crypto Crowding-Contrarian 3-Phase Robustness Validation (fq_crypto K=62-64).

Bound to:
  docs/research/2026-12-24-crypto-p2-crowd-s1-prereg.md
  PREREG_SHA256 = 308b3cf5e96a0d5c169cd742bdf1df75b493b953fe29ea9737cfb7cfb2834438

Strictly seals crypto holdout (2026-05-29+).
All portfolio simulations execute via scripts/backtest/nt_engine.py
(NautilusTrader 1.222.0 + QuantStats 0.0.86, real Binance funding carry).
Live data/data.db is untouched.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import datetime as dt
import hashlib
import json
from pathlib import Path
import time
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import (
    crypto_deriv3_h123_s1_study as d3,
    evolution_ledger,
    nt_engine,
)
from scripts.factor_mining import quant_targets
from scripts.factor_mining.ensemble import ensemble_scores

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-24-crypto-p2-crowd-s1-prereg.md"
PREREG_SHA256 = "308b3cf5e96a0d5c169cd742bdf1df75b493b953fe29ea9737cfb7cfb2834438"
RESULTS_JSON = REPO / "docs/research/2026-12-24-crypto-p2-crowd-s1-results.json"
REPORT_MD = REPO / "docs/research/2026-12-24-crypto-p2-crowd-s1-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

INITIAL_CAPITAL = d3.INITIAL_CAPITAL
COMM_1X, SLIP_1X = d3.COMM_1X, d3.SLIP_1X
COMM_2X, SLIP_2X = d3.COMM_2X, d3.SLIP_2X
FULL_START, FULL_END = d3.H1_START, d3.H1_END
VAL_START, VAL_END = d3.H1_VAL_START, d3.H1_VAL_END
SUB_WINDOWS = [
    ("early", "2023-11-01", "2024-12-31"),
    ("mid", "2025-01-01", "2025-05-03"),
    ("val", VAL_START, VAL_END),
]
H3_PHASES = (0, 1, 2)
H7_PHASES = (0, 2, 4)
SEED = 20261224
PLACEBO_DRAWS = 20


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _per_coin_ex_top_n(fills: list[dict[str, Any]], frames: dict[str, pd.DataFrame], end_ts: pd.Timestamp) -> dict[str, Any]:
    end_naive = pd.Timestamp(end_ts).tz_localize(None) if pd.Timestamp(end_ts).tz is not None else pd.Timestamp(end_ts)
    cash: dict[str, float] = defaultdict(float)
    pos: dict[str, float] = defaultdict(float)
    comm: dict[str, float] = defaultdict(float)
    for f in fills:
        sym = f["symbol"]
        q = float(f["qty"])
        px = float(f["price"])
        c = float(f["commission"])
        if f["side"] == "BUY":
            cash[sym] -= q * px
            pos[sym] += q
        else:
            cash[sym] += q * px
            pos[sym] -= q
        comm[sym] += c
    pnl: dict[str, float] = {}
    for sym in set(cash) | set(pos):
        end_px = 0.0
        df = frames.get(sym)
        if df is not None and not df.empty:
            idx = pd.DatetimeIndex(df.index)
            if idx.tz is not None:
                idx = idx.tz_convert("UTC").tz_localize(None)
            valid = idx[idx <= end_naive]
            end_px = float(df["close"].iloc[len(valid) - 1]) if len(valid) > 0 else float(df["close"].iloc[-1])
        pnl[sym] = cash[sym] + pos[sym] * end_px - comm[sym]
    ranked = sorted(pnl.items(), key=lambda kv: kv[1], reverse=True)
    tot = sum(pnl.values())
    ex3 = tot - sum(v for _, v in ranked[:3])
    ex5 = tot - sum(v for _, v in ranked[:5])
    return {
        "total_pnl_no_funding": round(tot, 2),
        "ex_top3_ret_pct": round(ex3 / INITIAL_CAPITAL * 100.0, 2),
        "ex_top5_ret_pct": round(ex5 / INITIAL_CAPITAL * 100.0, 2),
        "top_3": [[s, round(v, 2)] for s, v in ranked[:3]],
        "bottom_3": [[s, round(v, 2)] for s, v in ranked[-3:]],
    }


def _subperiod_rets(eq: pd.Series) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for label, ss, se in SUB_WINDOWS:
        sub = eq.loc[(eq.index >= pd.Timestamp(ss)) & (eq.index <= pd.Timestamp(se))]
        if len(sub) < 5:
            out[label] = None
        else:
            out[label] = round(float(sub.iloc[-1] / sub.iloc[0] - 1.0), 6)
    return out


def _avg_phase_metrics(phase_rows: list[dict[str, Any]]) -> dict[str, Any]:
    keys = ("total_return", "cagr", "sharpe", "calmar", "max_drawdown", "volatility", "funding_paid", "fills")
    out = {k: round(float(np.mean([r[k] for r in phase_rows])), 6 if k in ("total_return", "cagr", "max_drawdown", "volatility") else 4) for k in keys}
    out["pos_phases"] = sum(1 for r in phase_rows if r["total_return"] > 0.0 and r["sharpe"] > 0.0)
    out["n_phases"] = len(phase_rows)
    out["ex_top3_ret_pct"] = round(float(np.mean([r["attr"]["ex_top3_ret_pct"] for r in phase_rows])), 2)
    out["ex_top5_ret_pct"] = round(float(np.mean([r["attr"]["ex_top5_ret_pct"] for r in phase_rows])), 2)
    out["cost2x_total_return"] = round(float(np.mean([r["cost2x"]["total_return"] for r in phase_rows])), 6) if "cost2x" in phase_rows[0] else None
    out["cost2x_sharpe"] = round(float(np.mean([r["cost2x"]["sharpe"] for r in phase_rows])), 4) if "cost2x" in phase_rows[0] else None
    out["alpha_ann"] = round(float(np.mean([r["beta"]["alpha_ann"] for r in phase_rows if r["beta"]["alpha_ann"] is not None])), 4)
    out["t_alpha"] = round(float(np.mean([r["beta"]["t_alpha"] for r in phase_rows if r["beta"]["t_alpha"] is not None])), 3)
    out["beta_ew_alt"] = round(float(np.mean([r["beta"]["beta_ew_alt"] for r in phase_rows if r["beta"]["beta_ew_alt"] is not None])), 3)
    out["sub_early"] = round(float(np.mean([r["subs"]["early"] for r in phase_rows if r["subs"]["early"] is not None])), 6)
    out["sub_mid"] = round(float(np.mean([r["subs"]["mid"] for r in phase_rows if r["subs"]["mid"] is not None])), 6)
    out["sub_val"] = round(float(np.mean([r["subs"]["val"] for r in phase_rows if r["subs"]["val"] is not None])), 6)
    return out


def _build_p2_components(ar: pd.DataFrame, tar: pd.DataFrame, *, min_names: int = 5) -> dict[str, pd.DataFrame]:
    neg_ar = -d3._cs_zscore(d3._safe_log(ar), min_names=min_names)
    neg_tar = -d3._cs_zscore(d3._safe_log(tar), min_names=min_names)
    stk = np.stack([neg_ar.to_numpy(dtype=np.float64), neg_tar.to_numpy(dtype=np.float64)], axis=2)
    with np.errstate(invalid="ignore"):
        cnt = np.sum(np.isfinite(stk), axis=2)
        mean = np.nanmean(stk, axis=2)
    mean[cnt < 1] = np.nan
    p2 = d3._cs_zscore(pd.DataFrame(mean, index=ar.index, columns=ar.columns), min_names=min_names)
    return {"P2_CROWD": p2, "NEG_AR_ONLY": neg_ar, "NEG_TAR_ONLY": neg_tar}


def _classify(
    summary: dict[str, Any],
    paired_vs_live: dict[str, Any],
    placebo_p: float,
) -> tuple[str, dict[str, Any]]:
    d_bps = float(paired_vs_live.get("mean_diff_bps") or 0.0)
    gates = {
        "all_3_phases_pos_sr": summary["pos_phases"] == summary["n_phases"],
        "cost_2x_pos": (summary["cost2x_total_return"] or -1.0) > 0.0,
        "ex_top3_pos": summary["ex_top3_ret_pct"] > 0.0,
        "placebo_ok": float(placebo_p) <= 0.10,
        "beats_live_mean_bps": d_bps > 0.0,
        "val_mean_pos": summary["sub_val"] > 0.0,
    }
    if all(gates.values()):
        return "screen_pass", gates
    if summary["total_return"] > 0.0 and (summary["pos_phases"] >= 2 or summary["t_alpha"] >= 1.5):
        return "partial", gates
    return "fail", gates


def run_study(root: Path) -> dict[str, Any]:
    print("1/4 Loading core 100 crypto panel + ap_account_ratio / ap_top_account_ratio (holdout sealed)...", flush=True)
    cp, ap_fields, _ = d3._load_core_crypto(root)
    comps = _build_p2_components(ap_fields["ap_account_ratio"], ap_fields["ap_top_account_ratio"])
    dates = cp.mask.index[(cp.mask.index >= pd.Timestamp(FULL_START)) & (cp.mask.index <= pd.Timestamp(FULL_END))]
    val_dates = cp.mask.index[(cp.mask.index >= pd.Timestamp(VAL_START)) & (cp.mask.index <= pd.Timestamp(VAL_END))]

    alt_syms = [s for s in cp.mask.columns if s != "BTCUSDT"]
    btc_bh = d3._compute_bh_equity(cp.fields["close"], ["BTCUSDT"], dates)
    ew_alt_bh = d3._compute_bh_equity(cp.fields["close"], alt_syms, dates)
    btc_val = d3._compute_bh_equity(cp.fields["close"], ["BTCUSDT"], val_dates)
    ew_val = d3._compute_bh_equity(cp.fields["close"], alt_syms, val_dates)

    factors, _ = quant_targets._load_frozen(root)
    live_scores = ensemble_scores(factors, cp)
    t_live_all, _, _ = quant_targets._historical_targets(cp, live_scores, factors, dates)
    t_p2_prot_all, _, _ = quant_targets._historical_targets(cp, comps["P2_CROWD"], factors, dates)

    def _run_one(tgt_r: pd.DataFrame, win_dates: pd.DatetimeIndex, *, comm: float, slip: float, stops: float, horizon: int) -> dict[str, Any]:
        frames, rates, t_sub = d3._build_frames_rates_sub(cp, tgt_r, win_dates)
        ov = nt_engine.PortfolioRiskOverlay(long_stop_pct=stops, short_stop_pct=stops, horizon=horizon) if stops > 0 else None
        carry = nt_engine.CarryConfig(market="crypto", funding_rates=rates)
        res = nt_engine.run_portfolio(
            frames, t_sub, market="crypto", bar_interval="1d", initial_capital=INITIAL_CAPITAL,
            execution="next_open", commission=comm, slippage=slip, leverage=1.0, carry=carry, risk_overlay=ov, periods_per_year=365,
        )
        eq = d3._norm_eq(res["equity"], win_dates)
        em = d3._metrics(eq, 365)
        em["fills"] = int(res["fill_count"])
        em["funding_paid"] = round(float((res.get("carry") or {}).get("total_carry_paid", 0.0)), 2)
        em["attr"] = _per_coin_ex_top_n(res["fills"], frames, win_dates[-1])
        em["subs"] = _subperiod_rets(eq)
        em["beta"] = d3._beta_regression(eq, btc_bh, ew_alt_bh, ppy=365)
        em["equity"] = eq
        return em

    def _run_3phase(label: str, targets_by_phase: dict[int, pd.DataFrame], *, stops: float, horizon: int, do_2x: bool) -> tuple[list[dict[str, Any]], dict[str, Any], pd.Series]:
        rows: list[dict[str, Any]] = []
        eqs: list[pd.Series] = []
        for p, tr in targets_by_phase.items():
            r1 = _run_one(tr, dates, comm=COMM_1X, slip=SLIP_1X, stops=stops, horizon=horizon)
            r1["phase"] = p
            if do_2x:
                r2 = _run_one(tr, dates, comm=COMM_2X, slip=SLIP_2X, stops=stops, horizon=horizon)
                r1["cost2x"] = {k: r2[k] for k in ("total_return", "sharpe", "max_drawdown")}
            tv = tr.loc[(tr.index >= val_dates[0]) & (tr.index <= val_dates[-1])]
            rv = _run_one(tv, val_dates, comm=COMM_1X, slip=SLIP_1X, stops=stops, horizon=horizon)
            r1["val_isolated"] = {"total_return": rv["total_return"], "sharpe": rv["sharpe"], "max_drawdown": rv["max_drawdown"]}
            eqs.append(r1["equity"])
            rows.append(r1)
            print(
                f"  [{label:22s} p={p}] ret={r1['total_return']*100:+6.2f}% SR={r1['sharpe']:+.3f} DD={r1['max_drawdown']*100:+.2f}% "
                f"| val={r1['subs']['val']*100:+6.2f}% (iso {rv['total_return']*100:+6.2f}%) "
                f"| ex3={r1['attr']['ex_top3_ret_pct']:+.1f}%"
                + (f" | 2x={r1['cost2x']['total_return']*100:+6.2f}%" if do_2x else ""),
                flush=True,
            )
        # Equal-weighted phase-average daily return curve for fair paired comparison
        rets_df = pd.concat([e.pct_change().fillna(0.0) for e in eqs], axis=1)
        avg_eq = INITIAL_CAPITAL * (1.0 + rets_df.mean(axis=1)).cumprod()
        summ = _avg_phase_metrics(rows)
        summ["val_isolated_mean_ret"] = round(float(np.mean([r["val_isolated"]["total_return"] for r in rows])), 6)
        summ["val_isolated_mean_sr"] = round(float(np.mean([r["val_isolated"]["sharpe"] for r in rows])), 4)
        return rows, summ, avg_eq

    print("2/4 Running 3-phase CRYPTO_LIVE_BASE + primary P2_CROWD arms...", flush=True)
    live_rows, live_summ, live_avg_eq = _run_3phase(
        "CRYPTO_LIVE_BASE", {p: t_live_all.loc[dates[p::3]] for p in H3_PHASES},
        stops=0.20, horizon=3, do_2x=False,
    )
    h3_bare_rows, h3_bare_summ, h3_bare_eq = _run_3phase(
        "P2_CROWD_H3_BARE", {p: d3._build_ew_ls_targets(comps["P2_CROWD"], cp.mask, dates[p::3]) for p in H3_PHASES},
        stops=0.0, horizon=3, do_2x=True,
    )
    h7_bare_rows, h7_bare_summ, h7_bare_eq = _run_3phase(
        "P2_CROWD_H7_BARE", {p: d3._build_ew_ls_targets(comps["P2_CROWD"], cp.mask, dates[p::7]) for p in H7_PHASES},
        stops=0.0, horizon=7, do_2x=True,
    )
    h3_prot_rows, h3_prot_summ, h3_prot_eq = _run_3phase(
        "P2_CROWD_H3_PROT", {p: t_p2_prot_all.loc[dates[p::3]] for p in H3_PHASES},
        stops=0.20, horizon=3, do_2x=True,
    )

    print("3/4 Running non-K single-component ablations & CAP6...", flush=True)
    ar_rows, ar_summ, _ = _run_3phase(
        "NEG_AR_ONLY", {p: d3._build_ew_ls_targets(comps["NEG_AR_ONLY"], cp.mask, dates[p::3]) for p in H3_PHASES},
        stops=0.0, horizon=3, do_2x=True,
    )
    tar_rows, tar_summ, _ = _run_3phase(
        "NEG_TAR_ONLY", {p: d3._build_ew_ls_targets(comps["NEG_TAR_ONLY"], cp.mask, dates[p::3]) for p in H3_PHASES},
        stops=0.0, horizon=3, do_2x=True,
    )
    cap6_rows, cap6_summ, _ = _run_3phase(
        "P2_CROWD_H3_PROT_CAP6", {p: d3._cap_targets_per_side(t_p2_prot_all.loc[dates[p::3]], max_per_side=6) for p in H3_PHASES},
        stops=0.20, horizon=3, do_2x=True,
    )

    print(f"4/4 Running {PLACEBO_DRAWS}x random-score placebos at h=3 & h=7 (SEED={SEED})...", flush=True)
    frames_all, rates_all, _ = d3._build_frames_rates_sub(cp, pd.DataFrame(1.0, index=dates[:1], columns=cp.mask.columns), dates)
    carry_all = nt_engine.CarryConfig(market="crypto", funding_rates=rates_all)
    pl_h3_srs: list[float] = []
    pl_h7_srs: list[float] = []
    with nt_engine.PortfolioEngineSession(
        frames_all, market="crypto", bar_interval="1d", initial_capital=INITIAL_CAPITAL,
        execution="next_open", commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=carry_all, periods_per_year=365,
    ) as sess:
        for idx in range(PLACEBO_DRAWS):
            tp3 = d3._build_ew_ls_targets(comps["P2_CROWD"], cp.mask, dates[0::3], random_rng=np.random.default_rng(SEED + 100 + idx))
            cols3 = [c for c in tp3.columns if c in frames_all]
            pl_h3_srs.append(d3._metrics(d3._norm_eq(sess.run(tp3[cols3], compute_full_metrics=False)["equity"], dates), 365)["sharpe"])

            tp7 = d3._build_ew_ls_targets(comps["P2_CROWD"], cp.mask, dates[0::7], random_rng=np.random.default_rng(SEED + 200 + idx))
            cols7 = [c for c in tp7.columns if c in frames_all]
            pl_h7_srs.append(d3._metrics(d3._norm_eq(sess.run(tp7[cols7], compute_full_metrics=False)["equity"], dates), 365)["sharpe"])

    p_h3_bare = d3._placebo_p(pl_h3_srs, h3_bare_summ["sharpe"])
    p_h3_prot = d3._placebo_p(pl_h3_srs, h3_prot_summ["sharpe"])
    p_h7_bare = d3._placebo_p(pl_h7_srs, h7_bare_summ["sharpe"])

    paired = {
        "h3_bare_vs_live": d3._paired_weekly_diff(h3_bare_eq, live_avg_eq),
        "h7_bare_vs_live": d3._paired_weekly_diff(h7_bare_eq, live_avg_eq),
        "h3_prot_vs_live": d3._paired_weekly_diff(h3_prot_eq, live_avg_eq),
    }

    v_h3b, g_h3b = _classify(h3_bare_summ, paired["h3_bare_vs_live"], p_h3_bare)
    v_h7b, g_h7b = _classify(h7_bare_summ, paired["h7_bare_vs_live"], p_h7_bare)
    v_h3p, g_h3p = _classify(h3_prot_summ, paired["h3_prot_vs_live"], p_h3_prot)

    strip_rows = lambda rs: [{k: v for k, v in r.items() if k != "equity"} for r in rs]
    return {
        "track": "fq_crypto",
        "window_full": [FULL_START, FULL_END],
        "window_val": [VAL_START, VAL_END],
        "benchmarks": {
            "full": {"BTC_BH": round(float(btc_bh.iloc[-1] / INITIAL_CAPITAL - 1), 4), "EW_ALT_BH": round(float(ew_alt_bh.iloc[-1] / INITIAL_CAPITAL - 1), 4)},
            "val": {"BTC_BH": round(float(btc_val.iloc[-1] / INITIAL_CAPITAL - 1), 4), "EW_ALT_BH": round(float(ew_val.iloc[-1] / INITIAL_CAPITAL - 1), 4)},
        },
        "arms": {
            "CRYPTO_LIVE_BASE": {"summary": live_summ, "phases": strip_rows(live_rows)},
            "P2_CROWD_H3_BARE": {"summary": h3_bare_summ, "phases": strip_rows(h3_bare_rows)},
            "P2_CROWD_H7_BARE": {"summary": h7_bare_summ, "phases": strip_rows(h7_bare_rows)},
            "P2_CROWD_H3_PROT": {"summary": h3_prot_summ, "phases": strip_rows(h3_prot_rows)},
            "NEG_AR_ONLY": {"summary": ar_summ, "phases": strip_rows(ar_rows)},
            "NEG_TAR_ONLY": {"summary": tar_summ, "phases": strip_rows(tar_rows)},
            "P2_CROWD_H3_PROT_CAP6": {"summary": cap6_summ, "phases": strip_rows(cap6_rows)},
        },
        "placebos": {
            "h3_draws": PLACEBO_DRAWS,
            "h3_median_sr": round(float(np.median(pl_h3_srs)), 4),
            "h7_median_sr": round(float(np.median(pl_h7_srs)), 4),
            "p_h3_bare": p_h3_bare,
            "p_h3_prot": p_h3_prot,
            "p_h7_bare": p_h7_bare,
        },
        "paired_vs_live_3phase": paired,
        "trials": {
            "p2_crowd_h3_bare": {"idea_id": "fq-crypto-p2-crowd-h3-bare-3phase-v1", "arm": "P2_CROWD_H3_BARE", "gates": g_h3b, "verdict": v_h3b, "placebo_p": p_h3_bare},
            "p2_crowd_h7_bare": {"idea_id": "fq-crypto-p2-crowd-h7-bare-3phase-v1", "arm": "P2_CROWD_H7_BARE", "gates": g_h7b, "verdict": v_h7b, "placebo_p": p_h7_bare},
            "p2_crowd_h3_prot": {"idea_id": "fq-crypto-p2-crowd-h3-prot-3phase-v1", "arm": "P2_CROWD_H3_PROT", "gates": g_h3p, "verdict": v_h3p, "placebo_p": p_h3_prot},
        },
    }


def append_to_ledger(payload: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    live_s = payload["arms"]["CRYPTO_LIVE_BASE"]["summary"]
    for tkey, pkey in (
        ("p2_crowd_h3_bare", "h3_bare_vs_live"),
        ("p2_crowd_h7_bare", "h7_bare_vs_live"),
        ("p2_crowd_h3_prot", "h3_prot_vs_live"),
    ):
        tr = payload["trials"][tkey]
        s = payload["arms"][tr["arm"]]["summary"]
        pv = payload["paired_vs_live_3phase"][pkey]
        dk = f"fq_crypto:{tr['idea_id']}:{prereg_sha[:12]}"
        metrics = {
            "live_3p_total_return": live_s["total_return"],
            "cand_3p_total_return": s["total_return"],
            "live_3p_sharpe": live_s["sharpe"],
            "cand_3p_sharpe": s["sharpe"],
            "cand_3p_max_drawdown": s["max_drawdown"],
            "cost2x_total_return": s["cost2x_total_return"],
            "ex_top3_ret_pct": s["ex_top3_ret_pct"],
            "val_mean_return": s["sub_val"],
            "pos_phases": s["pos_phases"],
            "placebo_p": tr["placebo_p"],
            "paired_mean_diff_bps": pv.get("mean_diff_bps"),
            "paired_z_week": pv.get("z_week"),
        }

        def _build(_k: int, previous: list[dict[str, Any]], _id=tr["idea_id"], _v=tr["verdict"], _dk=dk, _m=metrics) -> dict[str, Any]:
            if any(r.get("dedupe_key") == _dk for r in previous):
                raise RuntimeError(f"duplicate:{_dk}")
            return {
                "stage": "S1",
                "change_type": "A",
                "idea_id": _id,
                "baseline_version": "fq_crypto_live:ls_invvol_protected_v1:f_0260be50:3phase",
                "verdict": _v,
                "dedupe_key": _dk,
                "prereg": str(PREREG.relative_to(REPO)),
                "prereg_sha256": prereg_sha,
                "report": str(REPORT_MD.relative_to(REPO)),
                "metrics": _m,
            }

        try:
            written.append(evolution_ledger.append_event(ledger_path, "fq_crypto", _build))
        except RuntimeError as exc:
            if not str(exc).startswith("duplicate:"):
                raise
    return written


def write_report(payload: dict[str, Any], prereg_sha: str, path: Path) -> None:
    order = [
        "CRYPTO_LIVE_BASE", "P2_CROWD_H3_BARE", "P2_CROWD_H7_BARE", "P2_CROWD_H3_PROT",
        "NEG_AR_ONLY", "NEG_TAR_ONLY", "P2_CROWD_H3_PROT_CAP6",
    ]
    bm = payload["benchmarks"]
    pl = payload["placebos"]
    tr = payload["trials"]
    pv = payload["paired_vs_live_3phase"]
    lines = [
        "# `P2_CROWD` Crypto Crowding-Contrarian — 3-Phase Robustness Report (`fq_crypto K=62–64`)",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-24-crypto-p2-crowd-s1-prereg.md` (`SHA-256: {prereg_sha}`)",
        f"- **Window**: Full `{payload['window_full'][0]} .. {payload['window_full'][1]}` | `val` `{payload['window_val'][0]} .. {payload['window_val'][1]}` | **`holdout 2026-05-29+` SEALED**",
        f"- **Benchmarks**: Full `BTC {bm['full']['BTC_BH']*100:+.2f}%` / `EW_ALT {bm['full']['EW_ALT_BH']*100:+.2f}%` | `val` `BTC {bm['val']['BTC_BH']*100:+.2f}%` / `EW_ALT {bm['val']['EW_ALT_BH']*100:+.2f}%`",
        f"- **Selection-Bias Note**: Separated as non-K diagnostic in `848a5cec...`; confirmation requires forward S2 shadow or one-shot sealed holdout.",
        "",
        "## Verdicts (`fq_crypto K=62–64`)",
        f"- `P2_CROWD_H3_BARE` (`K=62`): **`{tr['p2_crowd_h3_bare']['verdict']}`** — `{tr['p2_crowd_h3_bare']['gates']}`",
        f"- `P2_CROWD_H7_BARE` (`K=63`): **`{tr['p2_crowd_h7_bare']['verdict']}`** — `{tr['p2_crowd_h7_bare']['gates']}`",
        f"- `P2_CROWD_H3_PROT` (`K=64`): **`{tr['p2_crowd_h3_prot']['verdict']}`** — `{tr['p2_crowd_h3_prot']['gates']}`",
        "",
        "## 1. 3-Phase Mean Summary (`1×` & `2×` Cost, Real Funding)",
        "",
        "| Arm | Phases+ | 1× Mean Ret / SR / DD | 2× Mean Ret | `ex_top3` / `ex_top5` | `val` (iso) | `α_ann (t)` / `β_EW` |",
        "|---|---:|---|---:|---|---|---|",
    ]
    for name in order:
        s = payload["arms"][name]["summary"]
        c2 = f"{s['cost2x_total_return']*100:+.2f}%" if s["cost2x_total_return"] is not None else "-"
        lines.append(
            f"| `{name}` | {s['pos_phases']}/{s['n_phases']} | {s['total_return']*100:+.2f}% / {s['sharpe']:+.3f} / {s['max_drawdown']*100:.2f}% | "
            f"{c2} | {s['ex_top3_ret_pct']:+.1f}% / {s['ex_top5_ret_pct']:+.1f}% | "
            f"{s['sub_val']*100:+.2f}% ({s['val_isolated_mean_ret']*100:+.2f}%) | "
            f"{s['alpha_ann']*100:+.1f}% ({s['t_alpha']:+.2f}) / {s['beta_ew_alt']:+.2f} |"
        )
    lines.extend([
        "",
        "## 2. Per-Phase Breakdown & Sub-Periods",
        "",
        "| Arm | Phase | Full Ret / SR / DD | 2× Ret | `early` | `mid` | `val` | `ex_top3` |",
        "|---|---:|---|---:|---:|---:|---:|---:|",
    ])
    for name in order:
        for r in payload["arms"][name]["phases"]:
            c2 = f"{r['cost2x']['total_return']*100:+.2f}%" if "cost2x" in r else "-"
            lines.append(
                f"| `{name}` | p={r['phase']} | {r['total_return']*100:+.2f}% / {r['sharpe']:+.3f} / {r['max_drawdown']*100:.2f}% | "
                f"{c2} | {r['subs']['early']*100:+.1f}% | {r['subs']['mid']*100:+.1f}% | {r['subs']['val']*100:+.1f}% | "
                f"{r['attr']['ex_top3_ret_pct']:+.1f}% |"
            )
    lines.extend([
        "",
        "## 3. Placebos (`N=20`) & Paired vs 3-Phase Live Baseline",
        f"- Placebos: `h=3` median SR `{pl['h3_median_sr']:+.3f}` (`p_h3_bare={pl['p_h3_bare']}`, `p_h3_prot={pl['p_h3_prot']}`); `h=7` median SR `{pl['h7_median_sr']:+.3f}` (`p_h7_bare={pl['p_h7_bare']}`)",
        f"- `P2_CROWD_H3_BARE` vs `CRYPTO_LIVE_BASE`: `{pv['h3_bare_vs_live']['mean_diff_bps']:+.2f} bps/d (z={pv['h3_bare_vs_live']['z_week']:+.2f})`",
        f"- `P2_CROWD_H7_BARE` vs `CRYPTO_LIVE_BASE`: `{pv['h7_bare_vs_live']['mean_diff_bps']:+.2f} bps/d (z={pv['h7_bare_vs_live']['z_week']:+.2f})`",
        f"- `P2_CROWD_H3_PROT` vs `CRYPTO_LIVE_BASE`: `{pv['h3_prot_vs_live']['mean_diff_bps']:+.2f} bps/d (z={pv['h3_prot_vs_live']['z_week']:+.2f})`",
        "",
    ])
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
