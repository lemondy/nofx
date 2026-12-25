"""Pre-registered crypto_carry v2 S1 Study (crypto_carry K=2-4, 2022-2026H1).

Bound to:
  docs/research/2026-12-25-crypto-carry-v2-s1-prereg.md
  PREREG_SHA256 = edf636b8ff8f3dfb2ddc943aa16003165ec557c48cdca774537f00209a2a8e7b

Primary trials:
  - K=2 CS_FUNDING_CARRY_H3        (perp-only CS -mean(funding, 7), h=3, 3 phases)
  - K=3 CS_FUNDING_CARRY_H7        (perp-only CS -mean(funding, 7), h=7, 3 phases)
  - K=4 MULTI_SPOT_PERP_CARRY_TOP5 (dynamic delta-neutral spot-long + perp-short, Top-5, 12%/3% ann hysteresis)

All simulations run 100% via scripts/backtest/nt_engine.py (NautilusTrader 1.222.0 + QuantStats).
Verified funding units: alt_daily/funding stores mean 8h rate -> CarryConfig(funding_multiplier=3.0)
charges 3 * rate_8h_mean per UTC day; annualized funding = mean(funding, 7) * 3.0 * 365.0 (= * 1095.0).
Holdout (2026-05-29+) is strictly sealed. Live data/data.db is untouched.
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
    crypto_deriv3_h123_s1_study as d3,
    crypto_p2_crowd_s1_study as p2,
    evolution_ledger,
    nt_engine,
)
from scripts.factor_mining import alphapilot_data as ad, panel

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-25-crypto-carry-v2-s1-prereg.md"
PREREG_SHA256 = "edf636b8ff8f3dfb2ddc943aa16003165ec557c48cdca774537f00209a2a8e7b"
RESULTS_JSON = REPO / "docs/research/2026-12-25-crypto-carry-v2-s1-results.json"
REPORT_MD = REPO / "docs/research/2026-12-25-crypto-carry-v2-s1-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

INITIAL_CAPITAL = d3.INITIAL_CAPITAL
HALF_CAPITAL = INITIAL_CAPITAL * 0.50
COMM_1X, SLIP_1X = d3.COMM_1X, d3.SLIP_1X
COMM_2X, SLIP_2X = d3.COMM_2X, d3.SLIP_2X
SEALED_HOLDOUT = d3.SEALED_HOLDOUT

EVAL_START, EVAL_END = "2022-01-15", "2026-05-28"
VAL_START, VAL_END = "2025-05-04", "2026-05-28"
SUB_WINDOWS = [
    ("y2022", "2022-01-15", "2022-12-31"),
    ("y2023", "2023-01-01", "2023-12-31"),
    ("y2024", "2024-01-01", "2024-12-31"),
    ("val", VAL_START, VAL_END),
]
H3_PHASES = (0, 1, 2)
H7_PHASES = (0, 2, 4)
SEED = 20261225
PLACEBO_DRAWS = 20
ANN_MULT = 3.0 * 365.0  # alt_daily/funding is mean 8h rate -> 1095.0 for annualized rate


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


def _build_dynamic_carry_targets(
    ann_f7: pd.DataFrame,
    valid_pair: pd.DataFrame,
    rebal_dates: pd.DatetimeIndex,
    *,
    max_names: int = 5,
    enter_thr: float = 0.12,
    exit_thr: float = 0.03,
) -> pd.DataFrame:
    out = pd.DataFrame(0.0, index=rebal_dates, columns=ann_f7.columns, dtype=float)
    held: set[str] = set()
    slot_w = 1.0 / float(max_names)
    for d in rebal_dates:
        f_row = ann_f7.loc[d]
        v_row = valid_pair.loc[d]
        # Keep existing positions meeting exit hysteresis & valid spot/perp prices
        new_held: set[str] = set()
        for s in list(held):
            fv = float(f_row.get(s, np.nan))
            if bool(v_row.get(s, False)) and np.isfinite(fv) and fv >= exit_thr:
                new_held.add(s)
        # Fill remaining slots from highest-ann_f7 candidates >= enter_thr
        if len(new_held) < max_names:
            cands = f_row[v_row.astype(bool) & np.isfinite(f_row) & (f_row >= enter_thr)]
            cands = cands.drop(labels=[s for s in new_held if s in cands.index], errors="ignore")
            cands = cands.sort_values(ascending=False, kind="stable")
            for s in cands.index[: max_names - len(new_held)]:
                new_held.add(str(s))
        held = new_held
        for s in held:
            out.at[d, s] = slot_w
    return out


def _run_spot_perp_pair(
    spot_frames: dict[str, pd.DataFrame],
    perp_frames: dict[str, pd.DataFrame],
    funding_rates: dict[str, dict[Any, float]],
    targets_pos: pd.DataFrame,
    eval_dates: pd.DatetimeIndex,
    btc_bh: pd.Series,
    ew_alt_bh: pd.Series,
    *,
    comm: float,
    slip: float,
) -> dict[str, Any]:
    cols = [c for c in targets_pos.columns if c in spot_frames and c in perp_frames and (targets_pos[c].abs() > 0).any()]
    if not cols:
        eq = pd.Series(INITIAL_CAPITAL, index=eval_dates)
        return {**d3._metrics(eq, 365), "funding_received_usd": 0.0, "basis_and_cost_usd": 0.0, "avg_slots": 0.0, "subs": _subperiod_rets(eq), "beta": {}, "equity": eq}
    # Unified single-account delta-neutral execution (cross-collateralized S_<SYM> +0.5w / P_<SYM> -0.5w).
    # Spot instruments (S_) are intentionally omitted from funding_rates (default_funding_rate=0.0).
    # leverage=2.0 is strictly a rounding/drift margin buffer; target gross sum(|w|) <= 1.0 (unlevered).
    comb_frames: dict[str, pd.DataFrame] = {}
    t_cols: dict[str, pd.Series] = {}
    fr_prefixed: dict[str, dict[Any, float]] = {}
    for c in cols:
        s_sym = f"S_{c}"
        p_sym = f"P_{c}"
        common_i = spot_frames[c].index.intersection(perp_frames[c].index)
        if len(common_i) < 30:
            continue
        comb_frames[s_sym] = spot_frames[c].loc[common_i]
        comb_frames[p_sym] = perp_frames[c].loc[common_i]
        t_cols[s_sym] = 0.50 * targets_pos[c]
        t_cols[p_sym] = -0.50 * targets_pos[c]
        if c in funding_rates:
            fr_prefixed[p_sym] = funding_rates[c]
    if not t_cols:
        eq = pd.Series(INITIAL_CAPITAL, index=eval_dates)
        return {**d3._metrics(eq, 365), "funding_received_usd": 0.0, "basis_and_cost_usd": 0.0, "avg_slots": 0.0, "subs": _subperiod_rets(eq), "beta": {}, "equity": eq}
    targets_comb = pd.DataFrame(t_cols, index=targets_pos.index, dtype=float)
    carry = nt_engine.CarryConfig(
        market="crypto",
        funding_rates=fr_prefixed,
        default_funding_rate=0.0,
        funding_multiplier=3.0,
    )
    res = nt_engine.run_portfolio(
        comb_frames, targets_comb, market="crypto", bar_interval="1d", initial_capital=INITIAL_CAPITAL,
        execution="next_open", commission=comm, slippage=slip, leverage=2.0, carry=carry, periods_per_year=365,
    )
    eq = d3._norm_eq(res["equity"], eval_dates)
    em = d3._metrics(eq, 365)
    # In CarryFundingModule, total_carry_paid < 0 means credited to account (received funding).
    fund_paid = float((res.get("carry") or {}).get("total_carry_paid", 0.0))
    fund_recv = -fund_paid
    tot_pnl = float(eq.iloc[-1] - INITIAL_CAPITAL)
    comm_paid = float(res.get("commission", 0.0))
    fills = res.get("fills") or []
    fills_spot = sum(1 for f in fills if str(f.get("symbol", "")).startswith("S_"))
    fills_perp = sum(1 for f in fills if str(f.get("symbol", "")).startswith("P_"))
    used_cols = [c for c in cols if f"S_{c}" in t_cols]
    active_slots = float((targets_pos[used_cols].gt(0)).sum(axis=1).mean())
    em.update({
        "fills_spot": int(fills_spot),
        "fills_perp": int(fills_perp),
        "bankrupt": bool(res.get("bankrupt", False)),
        "commission_usd": round(comm_paid, 2),
        "turnover_usd": round(float(res.get("turnover", 0.0)), 2),
        "funding_paid": round(fund_paid, 2),
        "funding_received_usd": round(fund_recv, 2),
        "basis_and_cost_usd": round(tot_pnl - fund_recv, 2),
        "basis_and_slippage_usd": round(tot_pnl - fund_recv + comm_paid, 2),
        "avg_slots": round(active_slots, 2),
        "subs": _subperiod_rets(eq),
        "beta": d3._beta_regression(eq, btc_bh, ew_alt_bh, ppy=365),
        "equity": eq,
    })
    return em


def _avg_cs_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    keys = ("total_return", "cagr", "sharpe", "calmar", "max_drawdown", "volatility", "funding_paid", "fills")
    out = {k: round(float(np.mean([r[k] for r in rows])), 6 if k in ("total_return", "cagr", "max_drawdown", "volatility") else 4) for k in keys}
    out["pos_phases"] = sum(1 for r in rows if r["total_return"] > 0.0 and r["sharpe"] > 0.0)
    out["n_phases"] = len(rows)
    out["ex_top3_ret_pct"] = round(float(np.mean([r["attr"]["ex_top3_ret_pct"] for r in rows])), 2)
    out["ex_top5_ret_pct"] = round(float(np.mean([r["attr"]["ex_top5_ret_pct"] for r in rows])), 2)
    out["alpha_ann"] = round(float(np.mean([r["beta"]["alpha_ann"] for r in rows if r["beta"].get("alpha_ann") is not None])), 4)
    out["t_alpha"] = round(float(np.mean([r["beta"]["t_alpha"] for r in rows if r["beta"].get("t_alpha") is not None])), 3)
    out["beta_ew"] = round(float(np.mean([r["beta"]["beta_ew_alt"] for r in rows if r["beta"].get("beta_ew_alt") is not None])), 3)
    for lbl, _, _ in SUB_WINDOWS:
        vals = [r["subs"][lbl] for r in rows if r["subs"][lbl] is not None]
        out[f"sub_{lbl}"] = round(float(np.mean(vals)), 6) if vals else None
    return out


def _classify_cs(s1: dict[str, Any], s2_ret: float, placebo_p: float) -> tuple[str, dict[str, Any]]:
    gates = {
        "ret_pos": s1["total_return"] > 0.0,
        "sr_ge_070": s1["sharpe"] >= 0.70,
        "cost_2x_pos": float(s2_ret) > 0.0,
        "val_pos": (s1.get("sub_val") or -1.0) > 0.0,
        "dd_ok": s1["max_drawdown"] >= -0.25,
        "all_3_phases_pos": s1["pos_phases"] == s1["n_phases"],
        "ex_top3_pos": s1["ex_top3_ret_pct"] > 0.0,
        "placebo_ok": float(placebo_p) <= 0.10,
    }
    if all(gates.values()):
        return "screen_pass", gates
    if s1["total_return"] > 0.0 and s1["sharpe"] >= 0.30:
        return "partial", gates
    return "fail", gates


def _classify_spot_perp(m1: dict[str, Any], m2: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    gates = {
        "ret_pos": m1["total_return"] > 0.0,
        "sr_ge_070": m1["sharpe"] >= 0.70,
        "cost_2x_pos": m2["total_return"] > 0.0,
        "val_pos": (m1["subs"].get("val") or -1.0) > 0.0,
        "dd_ok": m1["max_drawdown"] >= -0.25,
    }
    if all(gates.values()):
        return "screen_pass", gates
    if m1["total_return"] > 0.0 and m1["sharpe"] >= 0.30:
        return "partial", gates
    return "fail", gates


def _compute_ema_vol20_diag(cp: panel.Panels, eval_dates: pd.DatetimeIndex) -> pd.Series | None:
    """Quick causal EMA6/EMA60 Vol20 equity over 10 major coins for synergy/corr diagnostic only."""
    majors = [s for s in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT", "AVAXUSDT", "LINKUSDT", "DOTUSDT") if s in cp.mask.columns]
    if len(majors) < 5:
        return None
    closes = cp.fields["close"][majors].reindex(cp.mask.index)
    ema6 = closes.ewm(span=6, adjust=False).mean()
    ema60 = closes.ewm(span=60, adjust=False).mean()
    raw_sig = np.sign(ema6 - ema60).where(ema6.notna() & ema60.notna(), 0.0)
    rets = closes.pct_change(fill_method=None)
    vol30 = rets.rolling(30, min_periods=20).std(ddof=1) * np.sqrt(365.0)
    # Daily trend return approximation with vol20 scaling [0.25, 1.0] (diagnostic only, not headline!)
    ew_r = (raw_sig.shift(1).fillna(0.0) * rets).mean(axis=1, skipna=True).reindex(eval_dates).fillna(0.0)
    port_vol = ew_r.rolling(20, min_periods=10).std(ddof=1).shift(1) * np.sqrt(365.0)
    scale = (0.20 / port_vol.clip(lower=0.05)).clip(lower=0.25, upper=1.0).fillna(1.0)
    eq = INITIAL_CAPITAL * (1.0 + ew_r * scale).cumprod()
    return eq


def run_study(root: Path) -> dict[str, Any]:
    print("1/4 Loading crypto panels (100 funding, 84 ap_spot_close, holdout 2026-05-29+ sealed)...", flush=True)
    cp = panel.load_panels("crypto", root)
    keep = cp.mask.index < pd.Timestamp(SEALED_HOLDOUT)
    cp = panel.Panels(
        fields={k: v.loc[keep] for k, v in cp.fields.items()},
        mask=cp.mask.loc[keep],
        benchmark_close=cp.benchmark_close.loc[keep] if cp.benchmark_close is not None else None,
        benchmark_open=cp.benchmark_open.loc[keep] if cp.benchmark_open is not None else None,
        meta=dict(cp.meta),
        windows=dict(cp.windows),
    )
    funding_df = cp.fields["funding"]
    f7_mean = funding_df.rolling(7, min_periods=5).mean()
    ann_f7 = f7_mean * ANN_MULT
    cs_score = -f7_mean

    eval_dates = cp.mask.index[(cp.mask.index >= pd.Timestamp(EVAL_START)) & (cp.mask.index <= pd.Timestamp(EVAL_END))]
    alt_syms = [s for s in cp.mask.columns if s != "BTCUSDT"]
    btc_bh = d3._compute_bh_equity(cp.fields["close"], ["BTCUSDT"], eval_dates)
    ew_alt_bh = d3._compute_bh_equity(cp.fields["close"], alt_syms, eval_dates)
    print(f"  Window: {eval_dates[0].date()}..{eval_dates[-1].date()} ({len(eval_dates)} days) | BTC={float(btc_bh.iloc[-1]/INITIAL_CAPITAL-1)*100:+.2f}% EW_ALT={float(ew_alt_bh.iloc[-1]/INITIAL_CAPITAL-1)*100:+.2f}%", flush=True)

    # Build perp frames & funding rate dicts
    perp_frames: dict[str, pd.DataFrame] = {}
    funding_rates: dict[str, dict[Any, float]] = {}
    for s in cp.mask.columns:
        df = pd.DataFrame({k: cp.fields[k][s] for k in ("open", "high", "low", "close", "volume")}, index=cp.mask.index).loc[eval_dates].dropna()
        if len(df) > 10:
            perp_frames[s] = df
            sr = funding_df[s].reindex(eval_dates).dropna()
            funding_rates[s] = {d.date(): float(v) for d, v in sr.items() if np.isfinite(v)}

    carry_all = nt_engine.CarryConfig(market="crypto", funding_rates=funding_rates, funding_multiplier=3.0)

    print("2/4 Running CS funding carry (H3 & H7, 3 phases, 1x/2x + 20x H7 placebos)...", flush=True)
    h3_1x, h3_2x, h7_1x, h7_2x = [], [], [], []
    h3_eqs, h7_eqs = [], []
    pl_h7_srs: list[float] = []

    def _pack_cs(res: dict[str, Any], phase: int) -> tuple[dict[str, Any], pd.Series]:
        eq = d3._norm_eq(res["equity"], eval_dates)
        em = d3._metrics(eq, 365)
        em["phase"] = phase
        em["fills"] = int(res["fill_count"])
        em["funding_paid"] = round(float((res.get("carry") or {}).get("total_carry_paid", 0.0)), 2)
        em["attr"] = p2._per_coin_ex_top_n(res["fills"], perp_frames, eval_dates[-1])
        em["subs"] = _subperiod_rets(eq)
        em["beta"] = d3._beta_regression(eq, btc_bh, ew_alt_bh, ppy=365)
        return em, eq

    t_h3_by_p = {p: d3._build_ew_ls_targets(cs_score, cp.mask, eval_dates[p::3]) for p in H3_PHASES}
    t_h7_by_p = {p: d3._build_ew_ls_targets(cs_score, cp.mask, eval_dates[p::7]) for p in H7_PHASES}

    with nt_engine.PortfolioEngineSession(
        perp_frames, market="crypto", bar_interval="1d", initial_capital=INITIAL_CAPITAL,
        execution="next_open", commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=carry_all, periods_per_year=365,
    ) as sess1:
        for p in H3_PHASES:
            cols = [c for c in t_h3_by_p[p].columns if c in perp_frames]
            em, eq = _pack_cs(sess1.run(t_h3_by_p[p][cols], compute_full_metrics=True), p)
            h3_1x.append(em); h3_eqs.append(eq)
        for p in H7_PHASES:
            cols = [c for c in t_h7_by_p[p].columns if c in perp_frames]
            em, eq = _pack_cs(sess1.run(t_h7_by_p[p][cols], compute_full_metrics=True), p)
            h7_1x.append(em); h7_eqs.append(eq)
        for idx in range(PLACEBO_DRAWS):
            tp = d3._build_ew_ls_targets(cs_score, cp.mask, eval_dates[0::7], random_rng=np.random.default_rng(SEED + idx))
            cols = [c for c in tp.columns if c in perp_frames]
            rr = sess1.run(tp[cols], compute_full_metrics=False)
            pl_h7_srs.append(d3._metrics(d3._norm_eq(rr["equity"], eval_dates), 365)["sharpe"])

    with nt_engine.PortfolioEngineSession(
        perp_frames, market="crypto", bar_interval="1d", initial_capital=INITIAL_CAPITAL,
        execution="next_open", commission=COMM_2X, slippage=SLIP_2X, leverage=1.0, carry=carry_all, periods_per_year=365,
    ) as sess2:
        for p in H3_PHASES:
            cols = [c for c in t_h3_by_p[p].columns if c in perp_frames]
            em, _ = _pack_cs(sess2.run(t_h3_by_p[p][cols], compute_full_metrics=True), p)
            h3_2x.append(em)
        for p in H7_PHASES:
            cols = [c for c in t_h7_by_p[p].columns if c in perp_frames]
            em, _ = _pack_cs(sess2.run(t_h7_by_p[p][cols], compute_full_metrics=True), p)
            h7_2x.append(em)

    s_h3_1 = _avg_cs_summary(h3_1x); s_h3_2 = _avg_cs_summary(h3_2x)
    s_h7_1 = _avg_cs_summary(h7_1x); s_h7_2 = _avg_cs_summary(h7_2x)
    p_h3 = d3._placebo_p(pl_h7_srs, s_h3_1["sharpe"])
    p_h7 = d3._placebo_p(pl_h7_srs, s_h7_1["sharpe"])
    print(f"  [CS_H3] ret1={s_h3_1['total_return']*100:+6.2f}% ({s_h3_1['pos_phases']}/3) SR={s_h3_1['sharpe']:+.3f} 2x={s_h3_2['total_return']*100:+6.2f}% val={s_h3_1['sub_val']*100:+6.2f}% fund={s_h3_1['funding_paid']:+.0f} ex3={s_h3_1['ex_top3_ret_pct']:+.1f}%", flush=True)
    print(f"  [CS_H7] ret1={s_h7_1['total_return']*100:+6.2f}% ({s_h7_1['pos_phases']}/3) SR={s_h7_1['sharpe']:+.3f} 2x={s_h7_2['total_return']*100:+6.2f}% val={s_h7_1['sub_val']*100:+6.2f}% fund={s_h7_1['funding_paid']:+.0f} ex3={s_h7_1['ex_top3_ret_pct']:+.1f}%", flush=True)

    print("3/4 Running Multi-Coin Delta-Neutral Spot-Perp Carry (Top-5, 12%/3% & diag 5%/0%)...", flush=True)
    ap_fields = ad.load_crypto_ap_fields(cp.mask.index, cp.mask.columns, root=root)
    spot_close_df = ap_fields["ap_spot_close"]
    spot_syms = sorted(s for s in spot_close_df.columns if s in perp_frames and spot_close_df[s].reindex(eval_dates).notna().sum() >= 30)
    spot_frames: dict[str, pd.DataFrame] = {}
    for s in spot_syms:
        sc_raw = spot_close_df[s].reindex(eval_dates)
        sc_raw = sc_raw.where(sc_raw > 0)
        sc_ff = sc_raw.ffill()
        # ap_spot_close[t] is the 23:00-23:59 UTC close of day t -> shift(1) equals day t+1 00:00 UTC open.
        so_ff = sc_ff.shift(1)
        common_idx = perp_frames[s].index.intersection(sc_ff.dropna().index).intersection(so_ff.dropna().index)
        if len(common_idx) < 30:
            continue
        sc = sc_ff.loc[common_idx]
        so = so_ff.loc[common_idx]
        spot_frames[s] = pd.DataFrame(
            {"open": so, "high": np.maximum(so, sc), "low": np.minimum(so, sc), "close": sc, "volume": 1e9},
            index=common_idx,
        )
    valid_pair = pd.DataFrame(
        {s: (spot_close_df[s].reindex(eval_dates).notna() & cp.fields["close"][s].reindex(eval_dates).notna() & f7_mean[s].reindex(eval_dates).notna()) for s in spot_frames},
        index=eval_dates,
    )
    rb_w = eval_dates[0::7]
    t_sp_main = _build_dynamic_carry_targets(ann_f7.reindex(index=eval_dates, columns=list(spot_frames)), valid_pair, rb_w, max_names=5, enter_thr=0.12, exit_thr=0.03)
    t_sp_low = _build_dynamic_carry_targets(ann_f7.reindex(index=eval_dates, columns=list(spot_frames)), valid_pair, rb_w, max_names=5, enter_thr=0.05, exit_thr=0.00)

    sp_main_1 = _run_spot_perp_pair(spot_frames, perp_frames, funding_rates, t_sp_main, eval_dates, btc_bh, ew_alt_bh, comm=COMM_1X, slip=SLIP_1X)
    sp_main_2 = _run_spot_perp_pair(spot_frames, perp_frames, funding_rates, t_sp_main, eval_dates, btc_bh, ew_alt_bh, comm=COMM_2X, slip=SLIP_2X)
    sp_low_1 = _run_spot_perp_pair(spot_frames, perp_frames, funding_rates, t_sp_low, eval_dates, btc_bh, ew_alt_bh, comm=COMM_1X, slip=SLIP_1X)
    sp_low_2 = _run_spot_perp_pair(spot_frames, perp_frames, funding_rates, t_sp_low, eval_dates, btc_bh, ew_alt_bh, comm=COMM_2X, slip=SLIP_2X)
    print(f"  [SP_12/3] ret1={sp_main_1['total_return']*100:+6.2f}% SR={sp_main_1['sharpe']:+.3f} DD={sp_main_1['max_drawdown']*100:.2f}% 2x={sp_main_2['total_return']*100:+6.2f}% val={sp_main_1['subs']['val']*100:+6.2f}% fund_recv={sp_main_1['funding_received_usd']:+.0f} comm={sp_main_1['commission_usd']:.0f} basis+slip={sp_main_1['basis_and_slippage_usd']:+.0f} fills={sp_main_1['fills_spot']}/{sp_main_1['fills_perp']} bankrupt={sp_main_1['bankrupt']} slots={sp_main_1['avg_slots']}", flush=True)
    print(f"  [SP_5/0 ] ret1={sp_low_1['total_return']*100:+6.2f}% SR={sp_low_1['sharpe']:+.3f} DD={sp_low_1['max_drawdown']*100:.2f}% 2x={sp_low_2['total_return']*100:+6.2f}% val={sp_low_1['subs']['val']*100:+6.2f}% fund_recv={sp_low_1['funding_received_usd']:+.0f} comm={sp_low_1['commission_usd']:.0f} basis+slip={sp_low_1['basis_and_slippage_usd']:+.0f} fills={sp_low_1['fills_spot']}/{sp_low_1['fills_perp']} bankrupt={sp_low_1['bankrupt']} slots={sp_low_1['avg_slots']}", flush=True)

    print("4/4 Computing synergy diagnostics vs EMA6/60-Vol20 & BTC_BH...", flush=True)
    ema_eq = _compute_ema_vol20_diag(cp, eval_dates)
    h7_avg_eq = INITIAL_CAPITAL * (1.0 + pd.concat([e.pct_change().fillna(0.0) for e in h7_eqs], axis=1).mean(axis=1)).cumprod()
    synergy: dict[str, Any] = {}
    for label, eq in [("CS_FUNDING_CARRY_H7", h7_avg_eq), ("MULTI_SPOT_PERP_CARRY_TOP5", sp_main_1["equity"]), ("MULTI_SPOT_PERP_LOW_THR", sp_low_1["equity"])]:
        r_c = eq.pct_change().dropna()
        r_b = btc_bh.reindex(eq.index).pct_change().dropna()
        entry: dict[str, Any] = {"corr_btc": round(float(r_c.corr(r_b)), 3)}
        if ema_eq is not None:
            r_e = ema_eq.reindex(eq.index).pct_change().dropna()
            idx = r_c.index.intersection(r_e.index)
            entry["corr_ema_vol20_diag"] = round(float(r_c.loc[idx].corr(r_e.loc[idx])), 3)
            b_eq = INITIAL_CAPITAL * (1.0 + 0.50 * r_c.loc[idx] + 0.50 * r_e.loc[idx]).cumprod()
            bm = d3._metrics(b_eq, 365)
            em = d3._metrics(ema_eq.loc[idx], 365)
            entry["blend50_ema_diag"] = {"ret": bm["total_return"], "sharpe": bm["sharpe"], "dd": bm["max_drawdown"]}
            entry["ema_diag_only"] = {"ret": em["total_return"], "sharpe": em["sharpe"], "dd": em["max_drawdown"]}
        synergy[label] = entry

    v_h3, g_h3 = _classify_cs(s_h3_1, s_h3_2["total_return"], p_h3)
    v_h7, g_h7 = _classify_cs(s_h7_1, s_h7_2["total_return"], p_h7)
    v_sp, g_sp = _classify_spot_perp(sp_main_1, sp_main_2)

    strip = lambda d: {k: v for k, v in d.items() if k != "equity"}
    return {
        "track": "crypto_carry",
        "window": [EVAL_START, EVAL_END],
        "spot_overlap_syms": len(spot_frames),
        "funding_multiplier": 3.0,
        "benchmarks": {
            "BTC_BH": round(float(btc_bh.iloc[-1] / INITIAL_CAPITAL - 1), 4),
            "EW_ALT_BH": round(float(ew_alt_bh.iloc[-1] / INITIAL_CAPITAL - 1), 4),
        },
        "CS_FUNDING_CARRY_H3": {"summary_1x": s_h3_1, "summary_2x": s_h3_2, "phases_1x": h3_1x},
        "CS_FUNDING_CARRY_H7": {"summary_1x": s_h7_1, "summary_2x": s_h7_2, "phases_1x": h7_1x},
        "MULTI_SPOT_PERP_CARRY_TOP5": {"net_1x": strip(sp_main_1), "net_2x": strip(sp_main_2)},
        "MULTI_SPOT_PERP_CARRY_LOW_THR": {"net_1x": strip(sp_low_1), "net_2x": strip(sp_low_2)},
        "placebos": {
            "draws": PLACEBO_DRAWS,
            "h7_median_sr": round(float(np.median(pl_h7_srs)), 4),
            "p_h3": p_h3,
            "p_h7": p_h7,
        },
        "synergy": synergy,
        "trials": {
            "cs_funding_carry_h3": {"idea_id": "crypto-carry-cs-funding-h3-v2", "verdict": v_h3, "gates": g_h3, "placebo_p": p_h3},
            "cs_funding_carry_h7": {"idea_id": "crypto-carry-cs-funding-h7-v2", "verdict": v_h7, "gates": g_h7, "placebo_p": p_h7},
            "multi_spot_perp_carry_top5": {"idea_id": "crypto-carry-multi-spot-perp-top5-v2", "verdict": v_sp, "gates": g_sp, "placebo_p": None},
        },
    }


def append_to_ledger(payload: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    specs = [
        ("cs_funding_carry_h3", payload["CS_FUNDING_CARRY_H3"]["summary_1x"], payload["CS_FUNDING_CARRY_H3"]["summary_2x"]["total_return"]),
        ("cs_funding_carry_h7", payload["CS_FUNDING_CARRY_H7"]["summary_1x"], payload["CS_FUNDING_CARRY_H7"]["summary_2x"]["total_return"]),
        ("multi_spot_perp_carry_top5", payload["MULTI_SPOT_PERP_CARRY_TOP5"]["net_1x"], payload["MULTI_SPOT_PERP_CARRY_TOP5"]["net_2x"]["total_return"]),
    ]
    for tkey, m1, ret2 in specs:
        tr = payload["trials"][tkey]
        dk = f"crypto_carry:{tr['idea_id']}:{prereg_sha[:12]}"
        metrics = {
            "total_return": m1["total_return"],
            "cagr": m1["cagr"],
            "sharpe": m1["sharpe"],
            "max_drawdown": m1["max_drawdown"],
            "cost2x_total_return": ret2,
            "val_return": m1["sub_val"] if "sub_val" in m1 else m1["subs"]["val"],
            "funding_paid": m1["funding_paid"],
            "placebo_p": tr["placebo_p"],
        }

        def _build(_k: int, previous: list[dict[str, Any]], _id=tr["idea_id"], _v=tr["verdict"], _dk=dk, _m=metrics) -> dict[str, Any]:
            if any(r.get("dedupe_key") == _dk for r in previous):
                raise RuntimeError(f"duplicate:{_dk}")
            return {
                "stage": "S1",
                "change_type": "E",
                "idea_id": _id,
                "baseline_version": "crypto-funding-carry-v1",
                "verdict": _v,
                "dedupe_key": _dk,
                "prereg": str(PREREG.relative_to(REPO)),
                "prereg_sha256": prereg_sha,
                "report": str(REPORT_MD.relative_to(REPO)),
                "metrics": _m,
            }

        try:
            written.append(evolution_ledger.append_event(ledger_path, "crypto_carry", _build))
        except RuntimeError as exc:
            if not str(exc).startswith("duplicate:"):
                raise
    return written


def write_report(payload: dict[str, Any], prereg_sha: str, path: Path) -> None:
    tr = payload["trials"]
    bm = payload["benchmarks"]
    pl = payload["placebos"]
    lines = [
        "# `crypto_carry` v2: Multi-Coin Spot-Perp Carry & CS Funding Carry (S1 Report)",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-25-crypto-carry-v2-s1-prereg.md` (`SHA-256: {prereg_sha}`)",
        f"- **Window**: `{payload['window'][0]} .. {payload['window'][1]}` (`holdout 2026-05-29+` **SEALED**)",
        f"- **Funding Units**: `alt_daily/funding` mean 8h rate × `funding_multiplier=3.0` (exact 3×8h/day settlement); spot-perp overlap `{payload['spot_overlap_syms']}` coins",
        f"- **Benchmarks**: `BTC_BH {bm['BTC_BH']*100:+.2f}%` | `EW_ALT_BH {bm['EW_ALT_BH']*100:+.2f}%`",
        "",
        "## Verdicts (`crypto_carry K=2–4`)",
        f"- `CS_FUNDING_CARRY_H3` (`K=2`): **`{tr['cs_funding_carry_h3']['verdict']}`** — `{tr['cs_funding_carry_h3']['gates']}`",
        f"- `CS_FUNDING_CARRY_H7` (`K=3`): **`{tr['cs_funding_carry_h7']['verdict']}`** — `{tr['cs_funding_carry_h7']['gates']}`",
        f"- `MULTI_SPOT_PERP_CARRY_TOP5` (`K=4`): **`{tr['multi_spot_perp_carry_top5']['verdict']}`** — `{tr['multi_spot_perp_carry_top5']['gates']}`",
        "",
        "## 1. Performance Summary (`1×` & `2×`, Real Binance Funding)",
        "",
        "| Arm | 1× Ret / CAGR / SR / DD | 2× Ret | `y2022` / `y2023` / `y2024` / `val` | Funding Recv | Extra |",
        "|---|---|---:|---|---:|---|",
    ]
    for label, key in [("CS_FUNDING_CARRY_H3", "CS_FUNDING_CARRY_H3"), ("CS_FUNDING_CARRY_H7", "CS_FUNDING_CARRY_H7")]:
        s1 = payload[key]["summary_1x"]
        s2 = payload[key]["summary_2x"]
        lines.append(
            f"| `{label}` ({s1['pos_phases']}/3+) | {s1['total_return']*100:+.2f}% / {s1['cagr']*100:+.2f}% / {s1['sharpe']:+.3f} / {s1['max_drawdown']*100:.2f}% | "
            f"{s2['total_return']*100:+.2f}% | {s1['sub_y2022']*100:+.1f}% / {s1['sub_y2023']*100:+.1f}% / {s1['sub_y2024']*100:+.1f}% / {s1['sub_val']*100:+.1f}% | "
            f"{-s1['funding_paid']:+.0f} | `ex3={s1['ex_top3_ret_pct']:+.1f}% α={s1['alpha_ann']*100:+.1f}%({s1['t_alpha']:+.2f})` |"
        )
    for label, key in [("MULTI_SPOT_PERP_CARRY_TOP5 (12%/3%)", "MULTI_SPOT_PERP_CARRY_TOP5"), ("diag SPOT_PERP_LOW_THR (5%/0%)", "MULTI_SPOT_PERP_CARRY_LOW_THR")]:
        m1 = payload[key]["net_1x"]
        m2 = payload[key]["net_2x"]
        sb = m1["subs"]
        lines.append(
            f"| `{label}` | {m1['total_return']*100:+.2f}% / {m1['cagr']*100:+.2f}% / {m1['sharpe']:+.3f} / {m1['max_drawdown']*100:.2f}% | "
            f"{m2['total_return']*100:+.2f}% | {sb['y2022']*100:+.1f}% / {sb['y2023']*100:+.1f}% / {sb['y2024']*100:+.1f}% / {sb['val']*100:+.1f}% | "
            f"{m1['funding_received_usd']:+.0f} | `comm=-{m1['commission_usd']:.0f}, basis+slip={m1['basis_and_slippage_usd']:+.0f}, fills={m1['fills_spot']}/{m1['fills_perp']}, slots={m1['avg_slots']}` |"
        )
    lines.extend([
        "",
        "### Pre-Ledger Implementation Bugfix Note (`MULTI_SPOT_PERP_CARRY`)",
        "- Initial `--no-ledger` dry run caught two modeling bugs (not logged to ledger): (1) using same-day `ap_spot_close` (23:59 UTC close) as `spot_open` created a ±24% execution timing gap vs `perp_open` (00:00 UTC); fixed to `spot_open = ap_spot_close.shift(1)` (median `spot_open/perp_open = 1.0005`, 98% within `±34 bps`); (2) running two isolated `50k/50k` `leverage=1.0` accounts let the perp short sleeve hit `-$87k` (`bankrupt=True`) in Nov 2024 with zero collateral transfer from the winning spot sleeve (`fills=487/236`). Fixed by running both legs (`S_<SYM>: +0.5w`, `P_<SYM>: -0.5w`, unlevered gross `<= 1.0`) in one unified cross-collateralized `nt_engine.run_portfolio` account (`leverage=2.0` rounding buffer only, zero borrowed capital, `S_` omitted from `funding_rates`).",
        "",
        f"## 2. Placebos (`N={pl['draws']}`, `CS_H7` phase `0`)",
        f"- Median SR `{pl['h7_median_sr']:+.3f}` | `p_h3={pl['p_h3']}`, `p_h7={pl['p_h7']}`",
        "",
        "## 3. Synergy Diagnostics vs `EMA6/60-Vol20` & `BTC_BH`",
        f"```json\n{json.dumps(payload['synergy'], indent=2)}\n```",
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
