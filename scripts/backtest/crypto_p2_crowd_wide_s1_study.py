"""Pre-registered P2_CROWD & NEG_TAR_ONLY Wide-Universe Survivorship Check (fq_crypto K=65-67).

Bound to:
  docs/research/2026-12-24-crypto-p2-crowd-wide-s1-prereg.md
  PREREG_SHA256 = 0221b1ecaff994a6afb18256dfdf50ab57a227bb3a76e6f5d9582ef1af101733

Evaluates across ALL Binance USDT-M perps overlapping AlphaPilot oi/1h/crypto (~639 coins,
incl. genuinely delisted perps) over 2024-01-01..2026-05-28 across all 3 rebalance phases.
Strictly seals crypto holdout (2026-05-29+). Live data/data.db is untouched.
"""
from __future__ import annotations

import argparse
import dataclasses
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
    crypto_p2_crowd_s1_study as p2,
    evolution_ledger,
    nas_klines as nk,
    nt_engine,
)
from scripts.factor_mining import alphapilot_data as ad, panel

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-24-crypto-p2-crowd-wide-s1-prereg.md"
PREREG_SHA256 = "0221b1ecaff994a6afb18256dfdf50ab57a227bb3a76e6f5d9582ef1af101733"
RESULTS_JSON = REPO / "docs/research/2026-12-24-crypto-p2-crowd-wide-s1-results.json"
REPORT_MD = REPO / "docs/research/2026-12-24-crypto-p2-crowd-wide-s1-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

INITIAL_CAPITAL = d3.INITIAL_CAPITAL
COMM_1X, SLIP_1X = d3.COMM_1X, d3.SLIP_1X
COMM_2X, SLIP_2X = d3.COMM_2X, d3.SLIP_2X
EVAL_START, EVAL_END = d3.H3_START, d3.H3_END
SUB_WINDOWS = [
    ("y2024", "2024-01-01", "2024-12-31"),
    ("mid", "2025-01-01", "2025-05-03"),
    ("val", d3.H1_VAL_START, d3.H1_VAL_END),
]
PHASES = (0, 1, 2)
SEED = 20261224
PLACEBO_DRAWS = 20


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _subperiod_rets(eq: pd.Series) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for label, ss, se in SUB_WINDOWS:
        sub = eq.loc[(eq.index >= pd.Timestamp(ss)) & (eq.index <= pd.Timestamp(se))]
        out[label] = round(float(sub.iloc[-1] / sub.iloc[0] - 1.0), 6) if len(sub) >= 5 else None
    return out


def _avg_summary(phase_rows: list[dict[str, Any]]) -> dict[str, Any]:
    keys = ("total_return", "cagr", "sharpe", "calmar", "max_drawdown", "volatility", "funding_paid", "fills")
    out = {k: round(float(np.mean([r[k] for r in phase_rows])), 6 if k in ("total_return", "cagr", "max_drawdown", "volatility") else 4) for k in keys}
    out["pos_phases"] = sum(1 for r in phase_rows if r["total_return"] > 0.0 and r["sharpe"] > 0.0)
    out["n_phases"] = len(phase_rows)
    out["ex_top3_ret_pct"] = round(float(np.mean([r["attr"]["ex_top3_ret_pct"] for r in phase_rows])), 2)
    out["ex_top5_ret_pct"] = round(float(np.mean([r["attr"]["ex_top5_ret_pct"] for r in phase_rows])), 2)
    out["cost2x_total_return"] = round(float(np.mean([r["cost2x"]["total_return"] for r in phase_rows])), 6) if "cost2x" in phase_rows[0] else None
    out["alpha_ann"] = round(float(np.mean([r["beta"]["alpha_ann"] for r in phase_rows if r["beta"]["alpha_ann"] is not None])), 4)
    out["t_alpha"] = round(float(np.mean([r["beta"]["t_alpha"] for r in phase_rows if r["beta"]["t_alpha"] is not None])), 3)
    out["beta_ew"] = round(float(np.mean([r["beta"]["beta_ew_alt"] for r in phase_rows if r["beta"]["beta_ew_alt"] is not None])), 3)
    out["sub_y2024"] = round(float(np.mean([r["subs"]["y2024"] for r in phase_rows if r["subs"]["y2024"] is not None])), 6)
    out["sub_mid"] = round(float(np.mean([r["subs"]["mid"] for r in phase_rows if r["subs"]["mid"] is not None])), 6)
    out["sub_val"] = round(float(np.mean([r["subs"]["val"] for r in phase_rows if r["subs"]["val"] is not None])), 6)
    return out


def _classify(summary: dict[str, Any], placebo_p: float) -> tuple[str, dict[str, Any]]:
    gates = {
        "all_3_phases_pos_sr": summary["pos_phases"] == summary["n_phases"],
        "cost_2x_pos": (summary["cost2x_total_return"] or -1.0) > 0.0,
        "ex_top3_pos": summary["ex_top3_ret_pct"] > 0.0,
        "placebo_ok": float(placebo_p) <= 0.10,
        "alpha_sig": summary["alpha_ann"] > 0.0 and summary["t_alpha"] >= 1.65,
        "val_mean_pos": summary["sub_val"] > 0.0,
    }
    if all(gates.values()):
        return "screen_pass", gates
    if summary["total_return"] > 0.0 and (summary["pos_phases"] >= 2 or summary["t_alpha"] >= 1.5):
        return "partial", gates
    return "fail", gates


def run_study(root: Path) -> dict[str, Any]:
    print("1/4 Querying NAS MySQL wide perps + AlphaPilot OI parquets (holdout sealed)...", flush=True)
    cfg = dataclasses.replace(nk.load_config(), timeout=60.0)
    core_syms = {p.stem for p in (root / "crypto" / "daily").glob("*.json")}
    start_ms = int(pd.Timestamp(d3.H3_WARMUP, tz="UTC").timestamp() * 1000)
    end_ms = int(pd.Timestamp(EVAL_END + " 23:59:59", tz="UTC").timestamp() * 1000)

    with nk.ReadOnlyMysqlClient(cfg) as cli:
        _, srows = cli.query(
            "SELECT symbol, MAX(open_time) FROM crypto_klines "
            "WHERE market='binance_um' AND `interval`='1d' GROUP BY symbol"
        )
    all_perp = []
    delisted_syms = []
    cutoff_delist = int(pd.Timestamp("2026-05-01", tz="UTC").timestamp() * 1000)
    for sym, mx in srows:
        s = str(sym)
        if not s.endswith("USDT") or "_" in s or "SETTLED" in s:
            continue
        all_perp.append(s)
        if int(mx) < cutoff_delist:
            delisted_syms.append(s)
    coin_map = {s: ad._crypto_symbol_to_ap_coin(s)[0] for s in all_perp}
    all_coins = set(coin_map.values())

    parts = []
    for pf in sorted(d3.OI_PARQUET_DIR.glob("*.parquet")):
        ym = pf.stem
        if ym < "2023-11" or ym > "2026-05":
            continue
        df = pd.read_parquet(pf, columns=["datetime", "coin", "account_ratio", "top_account_ratio"])
        df = df[df["coin"].isin(all_coins)].copy()
        if df.empty:
            continue
        df["date"] = pd.to_datetime(df["datetime"], utc=True).dt.tz_localize(None).dt.normalize()
        df = df[df["date"] < pd.Timestamp(d3.SEALED_HOLDOUT)]
        df = df.sort_values("datetime").groupby(["coin", "date"], sort=False).last().reset_index()
        parts.append(df[["date", "coin", "account_ratio", "top_account_ratio"]])
    oi_big = pd.concat(parts, ignore_index=True).drop_duplicates(subset=["date", "coin"], keep="last")
    oi_coins = set(oi_big["coin"].unique())
    overlap_syms = sorted(s for s in all_perp if coin_map[s] in oi_coins)
    overlap_delisted = [s for s in overlap_syms if s in set(delisted_syms)]
    print(f"  NAS 1d perps={len(all_perp)} (delisted={len(delisted_syms)}), overlap={len(overlap_syms)} (delisted_in_overlap={len(overlap_delisted)})", flush=True)

    frames_1d: dict[str, pd.DataFrame] = {}
    qvol_cols, close_cols = {}, {}
    with nk.ReadOnlyMysqlClient(cfg) as cli:
        for i in range(0, len(overlap_syms), 40):
            chunk = overlap_syms[i : i + 40]
            in_sql = ",".join(f"'{s}'" for s in chunk)
            cols, rows = cli.query(
                f"SELECT symbol, open_time, open, high, low, close, volume, quote_volume "
                f"FROM crypto_klines WHERE market='binance_um' AND `interval`='1d' "
                f"AND symbol IN ({in_sql}) AND open_time >= {start_ms} AND open_time <= {end_ms} ORDER BY symbol, open_time"
            )
            if not rows:
                continue
            df = pd.DataFrame(rows, columns=cols)
            for c in ("open", "high", "low", "close", "volume", "quote_volume"):
                df[c] = pd.to_numeric(df[c], errors="coerce")
            df["date"] = pd.to_datetime(df["open_time"].astype("int64"), unit="ms", utc=True).dt.tz_localize(None).dt.normalize()
            for sym, grp in df.groupby("symbol", sort=False):
                grp = grp.drop_duplicates(subset=["date"], keep="last").set_index("date").sort_index()
                if len(grp) < 20:
                    continue
                frames_1d[sym] = grp[["open", "high", "low", "close", "volume"]]
                qvol_cols[sym] = grp["quote_volume"]
                close_cols[sym] = grp["close"]

    active_syms = sorted(frames_1d.keys())
    all_dates = pd.DatetimeIndex(sorted(set().union(*(f.index for f in frames_1d.values()))))
    eval_dates = all_dates[(all_dates >= pd.Timestamp(EVAL_START)) & (all_dates <= pd.Timestamp(EVAL_END))]

    qvol_df = pd.DataFrame({s: qvol_cols[s].reindex(all_dates) for s in active_syms}, index=all_dates)
    close_df = pd.DataFrame({s: close_cols[s].reindex(all_dates) for s in active_syms}, index=all_dates)
    ar_piv = oi_big.pivot(index="date", columns="coin", values="account_ratio")
    tar_piv = oi_big.pivot(index="date", columns="coin", values="top_account_ratio")
    ar_df = pd.DataFrame({s: ar_piv[coin_map[s]].reindex(all_dates) for s in active_syms if coin_map[s] in ar_piv.columns}, index=all_dates).reindex(columns=active_syms)
    tar_df = pd.DataFrame({s: tar_piv[coin_map[s]].reindex(all_dates) for s in active_syms if coin_map[s] in tar_piv.columns}, index=all_dates).reindex(columns=active_syms)

    comps = p2._build_p2_components(ar_df, tar_df, min_names=10)
    base_mask = close_df.notna() & close_df.gt(0.0) & qvol_df.rolling(30, min_periods=15).mean().notna()
    tail_mask = base_mask & pd.DataFrame({s: s not in core_syms for s in active_syms}, index=[all_dates[0]]).reindex(all_dates, method="ffill")
    core_mask = base_mask & pd.DataFrame({s: s in core_syms for s in active_syms}, index=[all_dates[0]]).reindex(all_dates, method="ffill")

    btc_bh = d3._compute_bh_equity(close_df, ["BTCUSDT"], eval_dates)
    ew_wide_bh = d3._compute_bh_equity(close_df, [s for s in active_syms if s != "BTCUSDT"], eval_dates)
    ew_tail_bh = d3._compute_bh_equity(close_df, [s for s in active_syms if s not in core_syms], eval_dates)
    print(f"  Active={len(active_syms)} | BTC={float(btc_bh.iloc[-1]/INITIAL_CAPITAL-1)*100:+.2f}% EW_WIDE={float(ew_wide_bh.iloc[-1]/INITIAL_CAPITAL-1)*100:+.2f}% EW_TAIL={float(ew_tail_bh.iloc[-1]/INITIAL_CAPITAL-1)*100:+.2f}%", flush=True)

    cp_f = panel.load_panels("crypto", root)
    funding_rates: dict[str, dict[Any, float]] = {}
    if "funding" in cp_f.fields:
        for s in active_syms:
            if s in cp_f.fields["funding"].columns:
                sr = cp_f.fields["funding"][s].loc[cp_f.mask.index < pd.Timestamp(d3.SEALED_HOLDOUT)].dropna()
                funding_rates[s] = {d.date(): float(v) for d, v in sr.items() if np.isfinite(v)}
    fund_cov_pct = round(len(funding_rates) / max(len(active_syms), 1) * 100.0, 1)
    print(f"  Funding coverage: {len(funding_rates)}/{len(active_syms)} ({fund_cov_pct}%)", flush=True)

    eval_frames = {s: frames_1d[s].loc[(frames_1d[s].index >= eval_dates[0]) & (frames_1d[s].index <= eval_dates[-1])] for s in active_syms}
    eval_frames = {s: f for s, f in eval_frames.items() if len(f) > 10}

    def _run_one(tgt: pd.DataFrame, *, comm: float, slip: float, use_funding: bool, ew_ref: pd.Series) -> dict[str, Any]:
        cols = [c for c in tgt.columns if c in eval_frames and (tgt[c].abs() > 0).any()]
        sub_f = {c: eval_frames[c] for c in cols}
        carry = (
            nt_engine.CarryConfig(market="crypto", funding_rates={c: funding_rates[c] for c in cols if c in funding_rates})
            if use_funding else None
        )
        res = nt_engine.run_portfolio(
            sub_f, tgt[cols], market="crypto", bar_interval="1d", initial_capital=INITIAL_CAPITAL,
            execution="next_open", commission=comm, slippage=slip, leverage=1.0, carry=carry, periods_per_year=365,
        )
        eq = d3._norm_eq(res["equity"], eval_dates)
        em = d3._metrics(eq, 365)
        em["fills"] = int(res["fill_count"])
        em["funding_paid"] = round(float((res.get("carry") or {}).get("total_carry_paid", 0.0)), 2)
        em["attr"] = p2._per_coin_ex_top_n(res["fills"], sub_f, eval_dates[-1])
        em["subs"] = _subperiod_rets(eq)
        em["beta"] = d3._beta_regression(eq, btc_bh, ew_ref, ppy=365)
        em["equity"] = eq
        return em

    def _run_3phase(label: str, scores_df: pd.DataFrame, mask_df: pd.DataFrame, min_u: int, ew_ref: pd.Series) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for p in PHASES:
            rb = eval_dates[p::3]
            tgt = d3._build_ew_ls_targets(scores_df, mask_df, rb, min_universe=min_u)
            r1 = _run_one(tgt, comm=COMM_1X, slip=SLIP_1X, use_funding=True, ew_ref=ew_ref)
            r2 = _run_one(tgt, comm=COMM_2X, slip=SLIP_2X, use_funding=True, ew_ref=ew_ref)
            r1["phase"] = p
            r1["cost2x"] = {k: r2[k] for k in ("total_return", "sharpe", "max_drawdown")}
            rows.append(r1)
            print(
                f"  [{label:18s} p={p}] ret={r1['total_return']*100:+6.2f}% SR={r1['sharpe']:+.3f} DD={r1['max_drawdown']*100:+.2f}% "
                f"| 2x={r2['total_return']*100:+6.2f}% | val={r1['subs']['val']*100:+6.2f}% | ex3={r1['attr']['ex_top3_ret_pct']:+.1f}% | fund={r1['funding_paid']:+.0f}",
                flush=True,
            )
        return rows, _avg_summary(rows)

    print("2/4 Running 3-phase wide/tail/core arms (cached funding, 1x & 2x)...", flush=True)
    arms_spec = [
        ("P2_CROWD_WIDE_H3", comps["P2_CROWD"], base_mask, 20, ew_wide_bh),
        ("P2_CROWD_TAIL_H3", comps["P2_CROWD"], tail_mask, 20, ew_tail_bh),
        ("NEG_TAR_WIDE_H3", comps["NEG_TAR_ONLY"], base_mask, 20, ew_wide_bh),
        ("NEG_AR_WIDE_H3", comps["NEG_AR_ONLY"], base_mask, 20, ew_wide_bh),
        ("NEG_TAR_TAIL_H3", comps["NEG_TAR_ONLY"], tail_mask, 20, ew_tail_bh),
        ("CORE_100_P2_3P", comps["P2_CROWD"], core_mask, 10, ew_wide_bh),
    ]
    arms_out: dict[str, Any] = {}
    strip_rows = lambda rs: [{k: v for k, v in r.items() if k != "equity"} for r in rs]
    for name, sc, mk, mu, ref in arms_spec:
        rs, sm = _run_3phase(name, sc, mk, mu, ref)
        arms_out[name] = {"summary": sm, "phases": strip_rows(rs)}

    print("3/4 Running strict zero-funding price-only parity diagnostics (phase 0)...", flush=True)
    rb0 = eval_dates[0::3]
    no_fund: dict[str, Any] = {}
    for label, sc, mk, mu, ref in (
        ("WIDE_P2_NO_FUND", comps["P2_CROWD"], base_mask, 20, ew_wide_bh),
        ("TAIL_P2_NO_FUND", comps["P2_CROWD"], tail_mask, 20, ew_tail_bh),
        ("WIDE_TAR_NO_FUND", comps["NEG_TAR_ONLY"], base_mask, 20, ew_wide_bh),
        ("CORE_P2_NO_FUND", comps["P2_CROWD"], core_mask, 10, ew_wide_bh),
    ):
        t0 = d3._build_ew_ls_targets(sc, mk, rb0, min_universe=mu)
        rn = _run_one(t0, comm=COMM_1X, slip=SLIP_1X, use_funding=False, ew_ref=ref)
        no_fund[label] = {
            "total_return": rn["total_return"], "sharpe": rn["sharpe"], "max_drawdown": rn["max_drawdown"],
            "val_return": rn["subs"]["val"], "ex_top3_ret_pct": rn["attr"]["ex_top3_ret_pct"],
            "ex_top5_ret_pct": rn["attr"]["ex_top5_ret_pct"], "alpha_ann": rn["beta"]["alpha_ann"], "t_alpha": rn["beta"]["t_alpha"],
        }
        print(f"  [{label:18s}] ret={rn['total_return']*100:+6.2f}% SR={rn['sharpe']:+.3f} val={rn['subs']['val']*100:+6.2f}% ex3={rn['attr']['ex_top3_ret_pct']:+.1f}%", flush=True)

    print(f"4/4 Running {PLACEBO_DRAWS}x wide-pool random-score placebos (phase 0, no funding, SEED={SEED})...", flush=True)
    pl_srs: list[float] = []
    # Match wide-pool placebo to zero-funding for unbiased comparison (funding coverage only 15.6%)
    with nt_engine.PortfolioEngineSession(
        eval_frames, market="crypto", bar_interval="1d", initial_capital=INITIAL_CAPITAL,
        execution="next_open", commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=None, periods_per_year=365,
    ) as sess:
        for idx in range(PLACEBO_DRAWS):
            tp = d3._build_ew_ls_targets(comps["P2_CROWD"], base_mask, rb0, min_universe=20, random_rng=np.random.default_rng(SEED + idx))
            cols = [c for c in tp.columns if c in eval_frames]
            rr = sess.run(tp[cols], compute_full_metrics=False)
            pl_srs.append(d3._metrics(d3._norm_eq(rr["equity"], eval_dates), 365)["sharpe"])

    p_wide = d3._placebo_p(pl_srs, arms_out["P2_CROWD_WIDE_H3"]["summary"]["sharpe"])
    p_tail = d3._placebo_p(pl_srs, arms_out["P2_CROWD_TAIL_H3"]["summary"]["sharpe"])
    p_tar = d3._placebo_p(pl_srs, arms_out["NEG_TAR_WIDE_H3"]["summary"]["sharpe"])

    v_wide, g_wide = _classify(arms_out["P2_CROWD_WIDE_H3"]["summary"], p_wide)
    v_tail, g_tail = _classify(arms_out["P2_CROWD_TAIL_H3"]["summary"], p_tail)
    v_tar, g_tar = _classify(arms_out["NEG_TAR_WIDE_H3"]["summary"], p_tar)

    return {
        "track": "fq_crypto",
        "window": [EVAL_START, EVAL_END],
        "nas_perps_total": len(all_perp),
        "nas_delisted_count": len(delisted_syms),
        "overlap_symbols": len(active_syms),
        "overlap_delisted_count": len(overlap_delisted),
        "funding_coverage_pct": fund_cov_pct,
        "benchmarks": {
            "BTC_BH": round(float(btc_bh.iloc[-1] / INITIAL_CAPITAL - 1), 4),
            "EW_WIDE_BH": round(float(ew_wide_bh.iloc[-1] / INITIAL_CAPITAL - 1), 4),
            "EW_TAIL_BH": round(float(ew_tail_bh.iloc[-1] / INITIAL_CAPITAL - 1), 4),
        },
        "arms": arms_out,
        "no_fund_diag": no_fund,
        "placebos": {
            "draws": PLACEBO_DRAWS,
            "median_sr": round(float(np.median(pl_srs)), 4),
            "max_sr": round(float(np.max(pl_srs)), 4),
            "p_wide": p_wide,
            "p_tail": p_tail,
            "p_neg_tar_wide": p_tar,
        },
        "trials": {
            "p2_crowd_wide_h3": {"idea_id": "fq-crypto-p2-crowd-wide-h3-3phase-v1", "arm": "P2_CROWD_WIDE_H3", "gates": g_wide, "verdict": v_wide, "placebo_p": p_wide},
            "p2_crowd_tail_h3": {"idea_id": "fq-crypto-p2-crowd-tail-h3-3phase-v1", "arm": "P2_CROWD_TAIL_H3", "gates": g_tail, "verdict": v_tail, "placebo_p": p_tail},
            "neg_tar_wide_h3": {"idea_id": "fq-crypto-neg-tar-wide-h3-3phase-v1", "arm": "NEG_TAR_WIDE_H3", "gates": g_tar, "verdict": v_tar, "placebo_p": p_tar},
        },
    }


def append_to_ledger(payload: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    core_s = payload["arms"]["CORE_100_P2_3P"]["summary"]
    for tkey in ("p2_crowd_wide_h3", "p2_crowd_tail_h3", "neg_tar_wide_h3"):
        tr = payload["trials"][tkey]
        s = payload["arms"][tr["arm"]]["summary"]
        dk = f"fq_crypto:{tr['idea_id']}:{prereg_sha[:12]}"
        metrics = {
            "core100_3p_total_return": core_s["total_return"],
            "cand_3p_total_return": s["total_return"],
            "cand_3p_sharpe": s["sharpe"],
            "cand_3p_max_drawdown": s["max_drawdown"],
            "cost2x_total_return": s["cost2x_total_return"],
            "ex_top3_ret_pct": s["ex_top3_ret_pct"],
            "val_mean_return": s["sub_val"],
            "alpha_ann": s["alpha_ann"],
            "t_alpha": s["t_alpha"],
            "pos_phases": s["pos_phases"],
            "placebo_p": tr["placebo_p"],
            "overlap_symbols": payload["overlap_symbols"],
            "overlap_delisted_count": payload["overlap_delisted_count"],
            "funding_coverage_pct": payload["funding_coverage_pct"],
        }

        def _build(_k: int, previous: list[dict[str, Any]], _id=tr["idea_id"], _v=tr["verdict"], _dk=dk, _m=metrics) -> dict[str, Any]:
            if any(r.get("dedupe_key") == _dk for r in previous):
                raise RuntimeError(f"duplicate:{_dk}")
            return {
                "stage": "S1",
                "change_type": "A",
                "idea_id": _id,
                "baseline_version": "p2_crowd_core100_2024_2026_3phase",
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
    order = ["P2_CROWD_WIDE_H3", "P2_CROWD_TAIL_H3", "NEG_TAR_WIDE_H3", "NEG_AR_WIDE_H3", "NEG_TAR_TAIL_H3", "CORE_100_P2_3P"]
    bm = payload["benchmarks"]
    pl = payload["placebos"]
    tr = payload["trials"]
    lines = [
        "# `P2_CROWD` & `NEG_TAR_ONLY` Wide-Universe Survivorship Check (`fq_crypto K=65–67`)",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-24-crypto-p2-crowd-wide-s1-prereg.md` (`SHA-256: {prereg_sha}`)",
        f"- **Window**: `{payload['window'][0]} .. {payload['window'][1]}` | **`holdout 2026-05-29+` SEALED**",
        f"- **Universe**: `{payload['overlap_symbols']}` overlap perps (`{payload['overlap_delisted_count']}` delisted in overlap; NAS total `{payload['nas_perps_total']}`, delisted `{payload['nas_delisted_count']}`); **funding cov `{payload['funding_coverage_pct']}%`**",
        f"- **Benchmarks**: `BTC {bm['BTC_BH']*100:+.2f}%` | `EW_WIDE {bm['EW_WIDE_BH']*100:+.2f}%` | `EW_TAIL {bm['EW_TAIL_BH']*100:+.2f}%`",
        "",
        "## Verdicts (`fq_crypto K=65–67`)",
        f"- `P2_CROWD_WIDE_H3` (`K=65`): **`{tr['p2_crowd_wide_h3']['verdict']}`** — `{tr['p2_crowd_wide_h3']['gates']}`",
        f"- `P2_CROWD_TAIL_H3` (`K=66`): **`{tr['p2_crowd_tail_h3']['verdict']}`** — `{tr['p2_crowd_tail_h3']['gates']}`",
        f"- `NEG_TAR_WIDE_H3` (`K=67`): **`{tr['neg_tar_wide_h3']['verdict']}`** — `{tr['neg_tar_wide_h3']['gates']}`",
        "",
        "## 1. 3-Phase Mean Summary (Cached Funding, `1×` & `2×`)",
        "",
        "| Arm | Phases+ | 1× Mean Ret / SR / DD | 2× Ret | `ex3` / `ex5` | `val` | `α_ann (t)` / `β_EW` | `fund_paid` |",
        "|---|---:|---|---:|---|---|---|---:|",
    ]
    for name in order:
        s = payload["arms"][name]["summary"]
        lines.append(
            f"| `{name}` | {s['pos_phases']}/{s['n_phases']} | {s['total_return']*100:+.2f}% / {s['sharpe']:+.3f} / {s['max_drawdown']*100:.2f}% | "
            f"{s['cost2x_total_return']*100:+.2f}% | {s['ex_top3_ret_pct']:+.1f}% / {s['ex_top5_ret_pct']:+.1f}% | "
            f"{s['sub_val']*100:+.2f}% | {s['alpha_ann']*100:+.1f}% ({s['t_alpha']:+.2f}) / {s['beta_ew']:+.2f} | {s['funding_paid']:+.0f} |"
        )
    lines.extend([
        "",
        "## 2. Strict Zero-Funding Price-Only Diagnostic (Phase `0`, Unbiased Funding Parity)",
        "",
        "| Arm | 1× Ret / SR / DD | `val` | `ex3` / `ex5` | `α_ann (t)` |",
        "|---|---|---:|---|---|",
    ])
    for name, d in payload["no_fund_diag"].items():
        lines.append(
            f"| `{name}` | {d['total_return']*100:+.2f}% / {d['sharpe']:+.3f} / {d['max_drawdown']*100:.2f}% | "
            f"{d['val_return']*100:+.2f}% | {d['ex_top3_ret_pct']:+.1f}% / {d['ex_top5_ret_pct']:+.1f}% | "
            f"{d['alpha_ann']*100:+.1f}% ({d['t_alpha']:+.2f}) |"
        )
    lines.extend([
        "",
        "## 3. Placebos (`N=20`, Wide Pool No-Funding `h=3`)",
        f"- Median SR `{pl['median_sr']:+.3f}`, max `{pl['max_sr']:+.3f}` | `p_wide={pl['p_wide']}`, `p_tail={pl['p_tail']}`, `p_neg_tar_wide={pl['p_neg_tar_wide']}`",
        "",
        "## 4. Per-Phase Breakdown",
        "",
        "| Arm | Phase | Ret / SR / DD | 2× Ret | `y2024` | `mid` | `val` | `ex3` |",
        "|---|---:|---|---:|---:|---:|---:|---:|",
    ])
    for name in order:
        for r in payload["arms"][name]["phases"]:
            lines.append(
                f"| `{name}` | p={r['phase']} | {r['total_return']*100:+.2f}% / {r['sharpe']:+.3f} / {r['max_drawdown']*100:.2f}% | "
                f"{r['cost2x']['total_return']*100:+.2f}% | {r['subs']['y2024']*100:+.1f}% | {r['subs']['mid']*100:+.1f}% | {r['subs']['val']*100:+.1f}% | "
                f"{r['attr']['ex_top3_ret_pct']:+.1f}% |"
            )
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
