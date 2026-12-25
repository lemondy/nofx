"""Pre-registered PIT Top-60 vs Static Core-60 Attribution Study (fq_crypto K=68-70).

Bound to:
  docs/research/2026-12-25-crypto-p2-pit-top60-prereg.md
  PREREG_SHA256 = fc3ed21583a4154e4b3dd66549f353144542487c91f3701e491dbeaec04b53cb

Resolves whether P2_CROWD / NEG_TAR_ONLY edge is:
  - GENUINE_LARGE_CAP (survives causal PIT Top-60 incl. delisted coins)
  - MIXED_PARTIAL     (both liquidity effect and core-100 survivorship bias)
  - SURVIVORSHIP_MIRAGE (collapses once static surviving core-100 selection is removed)

Uses reused NautilusTrader PortfolioEngineSession instances for speed.
Strictly seals crypto holdout (2026-05-29+). Live data/data.db is untouched.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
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
PREREG = REPO / "docs/research/2026-12-25-crypto-p2-pit-top60-prereg.md"
PREREG_SHA256 = "fc3ed21583a4154e4b3dd66549f353144542487c91f3701e491dbeaec04b53cb"
RESULTS_JSON = REPO / "docs/research/2026-12-25-crypto-p2-pit-top60-results.json"
REPORT_MD = REPO / "docs/research/2026-12-25-crypto-p2-pit-top60-report.md"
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
SEED = 20261225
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


def _masked_cs_zscore(df: pd.DataFrame, mask: pd.DataFrame, *, clip: float = 3.0, min_names: int = 5) -> pd.DataFrame:
    arr = df.where(mask).to_numpy(dtype=np.float64, copy=True)
    arr[~np.isfinite(arr)] = np.nan
    cnt = np.sum(np.isfinite(arr), axis=1)
    z = np.full_like(arr, np.nan)
    ok = cnt >= min_names
    if np.any(ok):
        sub = arr[ok]
        with np.errstate(invalid="ignore", divide="ignore"):
            mean = np.nanmean(sub, axis=1, keepdims=True)
            std = np.nanstd(sub, axis=1, ddof=1, keepdims=True)
            zs = (sub - mean) / std
        bad = (~np.isfinite(std[:, 0])) | (std[:, 0] <= 1e-12)
        zs[bad, :] = np.nan
        z[ok] = np.clip(zs, -clip, clip)
    return pd.DataFrame(z, index=df.index, columns=df.columns)


def _build_masked_signals(ar_df: pd.DataFrame, tar_df: pd.DataFrame, mask: pd.DataFrame, *, min_names: int = 5) -> dict[str, pd.DataFrame]:
    neg_ar = -_masked_cs_zscore(d3._safe_log(ar_df), mask, min_names=min_names)
    neg_tar = -_masked_cs_zscore(d3._safe_log(tar_df), mask, min_names=min_names)
    stk = np.stack([neg_ar.to_numpy(dtype=np.float64), neg_tar.to_numpy(dtype=np.float64)], axis=2)
    with np.errstate(invalid="ignore"):
        cnt = np.sum(np.isfinite(stk), axis=2)
        mean = np.nanmean(stk, axis=2)
    mean[cnt < 1] = np.nan
    p2_df = _masked_cs_zscore(pd.DataFrame(mean, index=ar_df.index, columns=ar_df.columns), mask, min_names=min_names)
    return {"P2_CROWD": p2_df, "NEG_TAR_ONLY": neg_tar, "NEG_AR_ONLY": neg_ar}


def _build_pit_rank_masks(
    close_df: pd.DataFrame,
    qvol30_df: pd.DataFrame,
    has_oi_df: pd.DataFrame,
) -> dict[str, pd.DataFrame]:
    elig = close_df.notna() & close_df.gt(0.0) & qvol30_df.notna() & qvol30_df.gt(0.0) & has_oi_df
    ranks = qvol30_df.where(elig).rank(axis=1, ascending=False, method="first")
    return {
        "PIT_TOP30": elig & ranks.le(30),
        "PIT_TOP60": elig & ranks.le(60),
        "PIT_TOP100": elig & ranks.le(100),
        "PIT_RANK61_200": elig & ranks.gt(60) & ranks.le(200),
    }


def _build_invvol_ls_targets(
    scores: pd.DataFrame,
    vol30: pd.DataFrame,
    mask: pd.DataFrame,
    rebal_dates: pd.DatetimeIndex,
    *,
    quantile: float = 0.20,
    gross: float = 0.50,
    max_name: float = 0.10,
    min_universe: int = 10,
) -> pd.DataFrame:
    out = pd.DataFrame(0.0, index=rebal_dates, columns=scores.columns, dtype=float)
    for d in rebal_dates:
        s = scores.loc[d].where(mask.loc[d])
        v = vol30.loc[d].where(mask.loc[d])
        ok = np.isfinite(s) & np.isfinite(v) & (v > 0.0)
        s = s[ok]
        v = v[ok]
        if len(s) < min_universe:
            continue
        s = s.sort_values(kind="stable")
        k = max(1, int(np.floor(len(s) * quantile)))
        longs = list(s.index[-k:])
        shorts = list(s.index[:k])
        inv_l = 1.0 / v.loc[longs]
        inv_s = 1.0 / v.loc[shorts]
        wl = d3._cap_leg(inv_l / float(inv_l.sum()) * gross, gross, max_name)
        ws = d3._cap_leg(inv_s / float(inv_s.sum()) * gross, gross, max_name)
        for sym, val in wl.items():
            out.at[d, sym] = float(val)
        for sym, val in ws.items():
            out.at[d, sym] = -float(val)
    return out


def _per_coin_split_attr(
    fills: list[dict[str, Any]],
    frames: dict[str, pd.DataFrame],
    end_ts: pd.Timestamp,
    core_syms: set[str],
    delisted_syms: set[str],
) -> dict[str, Any]:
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
        df = frames.get(sym)
        end_px = 0.0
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
    core_pnl = sum(v for k, v in pnl.items() if k in core_syms)
    noncore_pnl = sum(v for k, v in pnl.items() if k not in core_syms)
    delist_pnl = sum(v for k, v in pnl.items() if k in delisted_syms)
    return {
        "total_pnl_no_funding": round(tot, 2),
        "ex_top3_ret_pct": round(ex3 / INITIAL_CAPITAL * 100.0, 2),
        "ex_top5_ret_pct": round(ex5 / INITIAL_CAPITAL * 100.0, 2),
        "core_pnl": round(core_pnl, 2),
        "non_core_pnl": round(noncore_pnl, 2),
        "delisted_pnl": round(delist_pnl, 2),
        "non_core_traded": sum(1 for k in pnl if k not in core_syms),
        "delisted_traded": sum(1 for k in pnl if k in delisted_syms),
        "top_3": [[s, round(v, 2)] for s, v in ranked[:3]],
        "bottom_3": [[s, round(v, 2)] for s, v in ranked[-3:]],
    }


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    keys = ("total_return", "cagr", "sharpe", "calmar", "max_drawdown", "volatility", "funding_paid", "fills")
    out = {k: round(float(np.mean([r[k] for r in rows])), 6 if k in ("total_return", "cagr", "max_drawdown", "volatility") else 4) for k in keys}
    out["pos_phases"] = sum(1 for r in rows if r["total_return"] > 0.0 and r["sharpe"] > 0.0)
    out["n_phases"] = len(rows)
    out["ex_top3_ret_pct"] = round(float(np.mean([r["attr"]["ex_top3_ret_pct"] for r in rows])), 2)
    out["ex_top5_ret_pct"] = round(float(np.mean([r["attr"]["ex_top5_ret_pct"] for r in rows])), 2)
    out["core_pnl_mean"] = round(float(np.mean([r["attr"]["core_pnl"] for r in rows])), 2)
    out["non_core_pnl_mean"] = round(float(np.mean([r["attr"]["non_core_pnl"] for r in rows])), 2)
    out["delisted_pnl_mean"] = round(float(np.mean([r["attr"]["delisted_pnl"] for r in rows])), 2)
    out["alpha_ann"] = round(float(np.mean([r["beta"]["alpha_ann"] for r in rows if r["beta"]["alpha_ann"] is not None])), 4)
    out["t_alpha"] = round(float(np.mean([r["beta"]["t_alpha"] for r in rows if r["beta"]["t_alpha"] is not None])), 3)
    out["beta_ew"] = round(float(np.mean([r["beta"]["beta_ew_alt"] for r in rows if r["beta"]["beta_ew_alt"] is not None])), 3)
    out["sub_y2024"] = round(float(np.mean([r["subs"]["y2024"] for r in rows if r["subs"]["y2024"] is not None])), 6)
    out["sub_mid"] = round(float(np.mean([r["subs"]["mid"] for r in rows if r["subs"]["mid"] is not None])), 6)
    out["sub_val"] = round(float(np.mean([r["subs"]["val"] for r in rows if r["subs"]["val"] is not None])), 6)
    return out


def _classify_primary(s1: dict[str, Any], s2_ret: float, placebo_p: float) -> tuple[str, dict[str, Any]]:
    gates = {
        "all_3_phases_pos_sr": s1["pos_phases"] == s1["n_phases"],
        "cost_2x_pos": float(s2_ret) > 0.0,
        "ex_top3_pos": s1["ex_top3_ret_pct"] > 0.0,
        "placebo_ok": float(placebo_p) <= 0.10,
        "alpha_sig": s1["alpha_ann"] > 0.0 and s1["t_alpha"] >= 1.65,
        "val_mean_pos": s1["sub_val"] > 0.0,
    }
    if all(gates.values()):
        return "screen_pass", gates
    if s1["total_return"] > 0.0 and (s1["pos_phases"] >= 2 or s1["t_alpha"] >= 1.5):
        return "partial", gates
    return "fail", gates


def _attribution_label(pit_nf: dict[str, Any], stat_nf: dict[str, Any], r61_200_nf: dict[str, Any], pit_1x: dict[str, Any]) -> dict[str, Any]:
    p_ret = float(pit_nf["total_return"])
    s_ret = float(stat_nf["total_return"])
    r_ret = float(r61_200_nf["total_return"])
    ratio = (p_ret / s_ret) if s_ret > 1e-6 else None
    gap_pp = round((s_ret - p_ret) * 100.0, 2)
    if ratio is not None and ratio >= 0.60 and float(pit_nf["sub_val"]) > 0.0 and p_ret > r_ret:
        label = "GENUINE_LARGE_CAP"
    elif p_ret > r_ret and float(pit_1x["total_return"]) > 0.0 and ratio is not None and ratio >= 0.40:
        label = "MIXED_PARTIAL"
    else:
        label = "SURVIVORSHIP_MIRAGE"
    return {
        "label": label,
        "pit60_no_fund_ret": p_ret,
        "static_core60_no_fund_ret": s_ret,
        "rank61_200_no_fund_ret": r_ret,
        "retention_ratio": round(ratio, 3) if ratio is not None else None,
        "survivorship_gap_pp": gap_pp,
    }


def _pack_res(
    res: dict[str, Any],
    eval_dates: pd.DatetimeIndex,
    frames: dict[str, pd.DataFrame],
    btc_bh: pd.Series,
    ew_bh: pd.Series,
    core_syms: set[str],
    delisted_syms: set[str],
    phase: int,
) -> dict[str, Any]:
    eq = d3._norm_eq(res["equity"], eval_dates)
    em = d3._metrics(eq, 365)
    em["phase"] = phase
    em["fills"] = int(res["fill_count"])
    em["funding_paid"] = round(float((res.get("carry") or {}).get("total_carry_paid", 0.0)), 2)
    em["attr"] = _per_coin_split_attr(res["fills"], frames, eval_dates[-1], core_syms, delisted_syms)
    em["subs"] = _subperiod_rets(eq)
    em["beta"] = d3._beta_regression(eq, btc_bh, ew_bh, ppy=365)
    return em


def run_study(root: Path) -> dict[str, Any]:
    print("1/5 Loading NAS MySQL wide perps + AlphaPilot OI + static core-60 cp.mask (holdout sealed)...", flush=True)
    cfg = dataclasses.replace(nk.load_config(), timeout=60.0)
    cp_core = panel.load_panels("crypto", root)
    keep_c = cp_core.mask.index < pd.Timestamp(d3.SEALED_HOLDOUT)
    core_syms = set(cp_core.mask.columns)
    static_core60_raw = cp_core.mask.loc[keep_c]

    start_ms = int(pd.Timestamp(d3.H3_WARMUP, tz="UTC").timestamp() * 1000)
    end_ms = int(pd.Timestamp(EVAL_END + " 23:59:59", tz="UTC").timestamp() * 1000)

    with nk.ReadOnlyMysqlClient(cfg) as cli:
        _, srows = cli.query(
            "SELECT symbol, MAX(open_time) FROM crypto_klines "
            "WHERE market='binance_um' AND `interval`='1d' GROUP BY symbol"
        )
    all_perp: list[str] = []
    delisted_set: set[str] = set()
    cutoff_delist = int(pd.Timestamp("2026-05-01", tz="UTC").timestamp() * 1000)
    for sym, mx in srows:
        s = str(sym)
        if not s.endswith("USDT") or "_" in s or "SETTLED" in s:
            continue
        all_perp.append(s)
        if int(mx) < cutoff_delist:
            delisted_set.add(s)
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
    overlap_delisted = [s for s in overlap_syms if s in delisted_set]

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
    qvol30_df = qvol_df.rolling(30, min_periods=15).mean()
    vol30_df = close_df.pct_change(fill_method=None).rolling(30, min_periods=20).std(ddof=1)

    ar_piv = oi_big.pivot(index="date", columns="coin", values="account_ratio")
    tar_piv = oi_big.pivot(index="date", columns="coin", values="top_account_ratio")
    ar_df = pd.DataFrame({s: ar_piv[coin_map[s]].reindex(all_dates) for s in active_syms if coin_map[s] in ar_piv.columns}, index=all_dates).reindex(columns=active_syms)
    tar_df = pd.DataFrame({s: tar_piv[coin_map[s]].reindex(all_dates) for s in active_syms if coin_map[s] in tar_piv.columns}, index=all_dates).reindex(columns=active_syms)
    has_oi_df = ar_df.notna() | tar_df.notna()

    pit_masks = _build_pit_rank_masks(close_df, qvol30_df, has_oi_df)
    static_mask = static_core60_raw.reindex(index=all_dates, columns=active_syms, fill_value=False).fillna(False).astype(bool)

    # Funding rates (core 100 cached locally)
    funding_rates: dict[str, dict[Any, float]] = {}
    if "funding" in cp_core.fields:
        for s in active_syms:
            if s in cp_core.fields["funding"].columns:
                sr = cp_core.fields["funding"][s].loc[keep_c].dropna()
                funding_rates[s] = {d.date(): float(v) for d, v in sr.items() if np.isfinite(v)}

    # Composition diagnostics for PIT_TOP60
    p60_eval = pit_masks["PIT_TOP60"].loc[eval_dates]
    daily_core_ov = [
        len(set(p60_eval.columns[p60_eval.loc[d]]) & core_syms) / max(int(p60_eval.loc[d].sum()), 1)
        for d in eval_dates
    ]
    pit60_syms = sorted(p60_eval.columns[p60_eval.any()])
    pit60_noncore = [s for s in pit60_syms if s not in core_syms]
    pit60_delisted = [s for s in pit60_syms if s in delisted_set]
    pit60_fund_cov = round(sum(1 for s in pit60_syms if s in funding_rates) / max(len(pit60_syms), 1) * 100.0, 1)
    daily_fund_cov = [
        sum(1 for s in p60_eval.columns[p60_eval.loc[d]] if s in funding_rates) / max(int(p60_eval.loc[d].sum()), 1)
        for d in eval_dates
    ]
    comp_diag = {
        "pit60_distinct_syms": len(pit60_syms),
        "pit60_noncore_distinct": len(pit60_noncore),
        "pit60_delisted_distinct": len(pit60_delisted),
        "pit60_delisted_names": pit60_delisted,
        "pit60_avg_daily_core100_overlap_pct": round(float(np.mean(daily_core_ov)) * 100.0, 1),
        "pit60_sym_funding_cov_pct": pit60_fund_cov,
        "pit60_avg_daily_funding_cov_pct": round(float(np.mean(daily_fund_cov)) * 100.0, 1),
    }
    print(f"  PIT_TOP60 composition: {comp_diag}", flush=True)

    # Benchmarks (using dynamic PIT_TOP60 equal-weight daily return benchmark + BTC)
    btc_bh = d3._compute_bh_equity(close_df, ["BTCUSDT"], eval_dates)
    rets_all = close_df.reindex(eval_dates).pct_change(fill_method=None)
    p60_shift = p60_eval.shift(1).fillna(False)
    ew_p60_r = rets_all.where(p60_shift).mean(axis=1, skipna=True).fillna(0.0)
    ew_pit60_bh = INITIAL_CAPITAL * (1.0 + ew_p60_r).cumprod()
    print(f"  Benchmarks (2024-01..2026-05): BTC={float(btc_bh.iloc[-1]/INITIAL_CAPITAL-1)*100:+.2f}%, EW_PIT60={float(ew_pit60_bh.iloc[-1]/INITIAL_CAPITAL-1)*100:+.2f}%", flush=True)

    print("2/5 Precomputing masked signals & targets (strictly inside each bucket)...", flush=True)
    sigs = {
        "PIT_TOP60": _build_masked_signals(ar_df, tar_df, pit_masks["PIT_TOP60"], min_names=5),
        "STATIC_CORE60": _build_masked_signals(ar_df, tar_df, static_mask, min_names=5),
        "PIT_TOP30": _build_masked_signals(ar_df, tar_df, pit_masks["PIT_TOP30"], min_names=5),
        "PIT_TOP100": _build_masked_signals(ar_df, tar_df, pit_masks["PIT_TOP100"], min_names=5),
        "PIT_RANK61_200": _build_masked_signals(ar_df, tar_df, pit_masks["PIT_RANK61_200"], min_names=5),
    }

    target_specs: dict[str, dict[int, pd.DataFrame]] = {}
    def _mk_ew(key: str, bucket: str, sig_name: str, mk: pd.DataFrame, min_u: int = 10) -> None:
        target_specs[key] = {p: d3._build_ew_ls_targets(sigs[bucket][sig_name], mk, eval_dates[p::3], min_universe=min_u) for p in PHASES}

    _mk_ew("P2_CROWD_PIT60", "PIT_TOP60", "P2_CROWD", pit_masks["PIT_TOP60"])
    _mk_ew("NEG_TAR_PIT60", "PIT_TOP60", "NEG_TAR_ONLY", pit_masks["PIT_TOP60"])
    _mk_ew("NEG_AR_PIT60", "PIT_TOP60", "NEG_AR_ONLY", pit_masks["PIT_TOP60"])
    _mk_ew("STATIC_CORE60_P2", "STATIC_CORE60", "P2_CROWD", static_mask)
    _mk_ew("STATIC_CORE60_TAR", "STATIC_CORE60", "NEG_TAR_ONLY", static_mask)
    _mk_ew("PIT_TOP30_P2", "PIT_TOP30", "P2_CROWD", pit_masks["PIT_TOP30"])
    _mk_ew("PIT_TOP30_TAR", "PIT_TOP30", "NEG_TAR_ONLY", pit_masks["PIT_TOP30"])
    _mk_ew("PIT_TOP100_P2", "PIT_TOP100", "P2_CROWD", pit_masks["PIT_TOP100"])
    _mk_ew("PIT_TOP100_TAR", "PIT_TOP100", "NEG_TAR_ONLY", pit_masks["PIT_TOP100"])
    _mk_ew("PIT_RANK61_200_P2", "PIT_RANK61_200", "P2_CROWD", pit_masks["PIT_RANK61_200"])
    _mk_ew("PIT_RANK61_200_TAR", "PIT_RANK61_200", "NEG_TAR_ONLY", pit_masks["PIT_RANK61_200"])

    prot_tgts = {
        p: _build_invvol_ls_targets(sigs["PIT_TOP60"]["P2_CROWD"], vol30_df, pit_masks["PIT_TOP60"], eval_dates[p::3])
        for p in PHASES
    }

    # Build minimal union of traded symbols for ultra-fast PortfolioEngineSessions!
    traded_union: set[str] = set()
    for tdict in list(target_specs.values()) + [prot_tgts]:
        for t in tdict.values():
            traded_union.update(t.columns[t.ne(0).any()])
    traded_syms = sorted(s for s in traded_union if s in frames_1d)
    eval_frames = {s: frames_1d[s].loc[(frames_1d[s].index >= eval_dates[0]) & (frames_1d[s].index <= eval_dates[-1])] for s in traded_syms}
    eval_frames = {s: f for s, f in eval_frames.items() if len(f) > 10}
    sess_syms = sorted(eval_frames.keys())
    carry_sess = nt_engine.CarryConfig(market="crypto", funding_rates={s: funding_rates[s] for s in sess_syms if s in funding_rates})
    print(f"  Session universe narrowed from {len(active_syms)} -> {len(sess_syms)} actually traded coins!", flush=True)

    print("3/5 Running 3 reused PortfolioEngineSessions (1x funded + 20x placebos, 2x funded, 1x no_fund)...", flush=True)
    res_1x: dict[str, list[dict[str, Any]]] = {k: [] for k in target_specs}
    res_2x: dict[str, list[dict[str, Any]]] = {k: [] for k in target_specs}
    res_nf: dict[str, list[dict[str, Any]]] = {k: [] for k in target_specs}
    pl_srs: list[float] = []

    def _run_sess_suite(comm: float, slip: float, carry: nt_engine.CarryConfig | None, dst: dict[str, list[dict[str, Any]]], *, do_placebo: bool = False) -> None:
        with nt_engine.PortfolioEngineSession(
            eval_frames, market="crypto", bar_interval="1d", initial_capital=INITIAL_CAPITAL,
            execution="next_open", commission=comm, slippage=slip, leverage=1.0, carry=carry, periods_per_year=365,
        ) as sess:
            for key, tdict in target_specs.items():
                for p in PHASES:
                    t = tdict[p]
                    cols = [c for c in t.columns if c in eval_frames]
                    rr = sess.run(t[cols], compute_full_metrics=True)
                    dst[key].append(_pack_res(rr, eval_dates, eval_frames, btc_bh, ew_pit60_bh, core_syms, delisted_set, p))
                sm = _summarize(dst[key])
                tag = "1x" if (carry and comm == COMM_1X) else ("2x" if carry else "NF")
                print(
                    f"  [{tag}] {key:20s}: ret={sm['total_return']*100:+6.2f}% ({sm['pos_phases']}/3) SR={sm['sharpe']:+.3f} "
                    f"val={sm['sub_val']*100:+6.2f}% ex3={sm['ex_top3_ret_pct']:+.1f}% fund={sm['funding_paid']:+.0f}",
                    flush=True,
                )
            if do_placebo:
                rb0 = eval_dates[0::3]
                for idx in range(PLACEBO_DRAWS):
                    tp = d3._build_ew_ls_targets(
                        sigs["PIT_TOP60"]["P2_CROWD"], pit_masks["PIT_TOP60"], rb0,
                        min_universe=10, random_rng=np.random.default_rng(SEED + idx),
                    )
                    cols = [c for c in tp.columns if c in eval_frames]
                    rr = sess.run(tp[cols], compute_full_metrics=False)
                    pl_srs.append(d3._metrics(d3._norm_eq(rr["equity"], eval_dates), 365)["sharpe"])

    _run_sess_suite(COMM_1X, SLIP_1X, carry_sess, res_1x, do_placebo=True)
    _run_sess_suite(COMM_2X, SLIP_2X, carry_sess, res_2x)
    _run_sess_suite(COMM_1X, SLIP_1X, None, res_nf)

    print("4/5 Running P2_CROWD_PIT60_PROT (K=70, ±20% stops + InvVol)...", flush=True)
    prot_1x: list[dict[str, Any]] = []
    prot_2x: list[dict[str, Any]] = []
    ov = nt_engine.PortfolioRiskOverlay(long_stop_pct=0.20, short_stop_pct=0.20, horizon=3)
    for p in PHASES:
        tp = prot_tgts[p]
        cols = [c for c in tp.columns if c in eval_frames and (tp[c].abs() > 0).any()]
        sub_f = {c: eval_frames[c] for c in cols}
        carry_p = nt_engine.CarryConfig(market="crypto", funding_rates={c: funding_rates[c] for c in cols if c in funding_rates})
        r1 = nt_engine.run_portfolio(
            sub_f, tp[cols], market="crypto", bar_interval="1d", initial_capital=INITIAL_CAPITAL,
            execution="next_open", commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=carry_p, risk_overlay=ov, periods_per_year=365,
        )
        r2 = nt_engine.run_portfolio(
            sub_f, tp[cols], market="crypto", bar_interval="1d", initial_capital=INITIAL_CAPITAL,
            execution="next_open", commission=COMM_2X, slippage=SLIP_2X, leverage=1.0, carry=carry_p, risk_overlay=ov, periods_per_year=365,
        )
        prot_1x.append(_pack_res(r1, eval_dates, sub_f, btc_bh, ew_pit60_bh, core_syms, delisted_set, p))
        prot_2x.append(_pack_res(r2, eval_dates, sub_f, btc_bh, ew_pit60_bh, core_syms, delisted_set, p))
    print(f"  [1x] {'P2_CROWD_PIT60_PROT':20s}: ret={_summarize(prot_1x)['total_return']*100:+6.2f}% SR={_summarize(prot_1x)['sharpe']:+.3f} val={_summarize(prot_1x)['sub_val']*100:+6.2f}%", flush=True)

    print("5/5 Computing verdicts & binary attribution labels...", flush=True)
    sums_1x = {k: _summarize(v) for k, v in res_1x.items()}
    sums_2x = {k: _summarize(v) for k, v in res_2x.items()}
    sums_nf = {k: _summarize(v) for k, v in res_nf.items()}
    sums_1x["P2_CROWD_PIT60_PROT"] = _summarize(prot_1x)
    sums_2x["P2_CROWD_PIT60_PROT"] = _summarize(prot_2x)

    p_p2 = d3._placebo_p(pl_srs, sums_1x["P2_CROWD_PIT60"]["sharpe"])
    p_tar = d3._placebo_p(pl_srs, sums_1x["NEG_TAR_PIT60"]["sharpe"])
    p_prot = d3._placebo_p(pl_srs, sums_1x["P2_CROWD_PIT60_PROT"]["sharpe"])

    v_p2, g_p2 = _classify_primary(sums_1x["P2_CROWD_PIT60"], sums_2x["P2_CROWD_PIT60"]["total_return"], p_p2)
    v_tar, g_tar = _classify_primary(sums_1x["NEG_TAR_PIT60"], sums_2x["NEG_TAR_PIT60"]["total_return"], p_tar)
    v_prot, g_prot = _classify_primary(sums_1x["P2_CROWD_PIT60_PROT"], sums_2x["P2_CROWD_PIT60_PROT"]["total_return"], p_prot)

    attr_p2 = _attribution_label(sums_nf["P2_CROWD_PIT60"], sums_nf["STATIC_CORE60_P2"], sums_nf["PIT_RANK61_200_P2"], sums_1x["P2_CROWD_PIT60"])
    attr_tar = _attribution_label(sums_nf["NEG_TAR_PIT60"], sums_nf["STATIC_CORE60_TAR"], sums_nf["PIT_RANK61_200_TAR"], sums_1x["NEG_TAR_PIT60"])

    return {
        "track": "fq_crypto",
        "window": [EVAL_START, EVAL_END],
        "nas_perps_total": len(all_perp),
        "overlap_symbols": len(active_syms),
        "overlap_delisted_count": len(overlap_delisted),
        "session_symbols": len(sess_syms),
        "composition": comp_diag,
        "benchmarks": {
            "BTC_BH": round(float(btc_bh.iloc[-1] / INITIAL_CAPITAL - 1), 4),
            "EW_PIT60_BH": round(float(ew_pit60_bh.iloc[-1] / INITIAL_CAPITAL - 1), 4),
        },
        "summary_1x": sums_1x,
        "summary_2x": sums_2x,
        "summary_no_fund": sums_nf,
        "phases_1x": {**res_1x, "P2_CROWD_PIT60_PROT": prot_1x},
        "phases_no_fund": res_nf,
        "attribution": {"P2_CROWD": attr_p2, "NEG_TAR_ONLY": attr_tar},
        "placebos": {
            "draws": PLACEBO_DRAWS,
            "median_sr": round(float(np.median(pl_srs)), 4),
            "max_sr": round(float(np.max(pl_srs)), 4),
            "p_p2_pit60": p_p2,
            "p_neg_tar_pit60": p_tar,
            "p_p2_pit60_prot": p_prot,
        },
        "trials": {
            "p2_crowd_pit60_h3": {"idea_id": "fq-crypto-p2-crowd-pit60-h3-v1", "arm": "P2_CROWD_PIT60", "gates": g_p2, "verdict": v_p2, "placebo_p": p_p2},
            "neg_tar_pit60_h3": {"idea_id": "fq-crypto-neg-tar-pit60-h3-v1", "arm": "NEG_TAR_PIT60", "gates": g_tar, "verdict": v_tar, "placebo_p": p_tar},
            "p2_crowd_pit60_prot": {"idea_id": "fq-crypto-p2-crowd-pit60-prot-v1", "arm": "P2_CROWD_PIT60_PROT", "gates": g_prot, "verdict": v_prot, "placebo_p": p_prot},
        },
    }


def append_to_ledger(payload: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    for tkey in ("p2_crowd_pit60_h3", "neg_tar_pit60_h3", "p2_crowd_pit60_prot"):
        tr = payload["trials"][tkey]
        s1 = payload["summary_1x"][tr["arm"]]
        s2 = payload["summary_2x"][tr["arm"]]
        dk = f"fq_crypto:{tr['idea_id']}:{prereg_sha[:12]}"
        metrics = {
            "cand_3p_total_return": s1["total_return"],
            "cand_3p_sharpe": s1["sharpe"],
            "cand_3p_max_drawdown": s1["max_drawdown"],
            "cost2x_total_return": s2["total_return"],
            "ex_top3_ret_pct": s1["ex_top3_ret_pct"],
            "val_mean_return": s1["sub_val"],
            "alpha_ann": s1["alpha_ann"],
            "t_alpha": s1["t_alpha"],
            "pos_phases": s1["pos_phases"],
            "placebo_p": tr["placebo_p"],
            "pit60_noncore_distinct": payload["composition"]["pit60_noncore_distinct"],
            "pit60_delisted_distinct": payload["composition"]["pit60_delisted_distinct"],
        }

        def _build(_k: int, previous: list[dict[str, Any]], _id=tr["idea_id"], _v=tr["verdict"], _dk=dk, _m=metrics) -> dict[str, Any]:
            if any(r.get("dedupe_key") == _dk for r in previous):
                raise RuntimeError(f"duplicate:{_dk}")
            return {
                "stage": "S1",
                "change_type": "A",
                "idea_id": _id,
                "baseline_version": "pit_top60_vs_static_core60_2024_2026",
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
    s1 = payload["summary_1x"]
    s2 = payload["summary_2x"]
    nf = payload["summary_no_fund"]
    cd = payload["composition"]
    at = payload["attribution"]
    pl = payload["placebos"]
    tr = payload["trials"]
    order = [
        "STATIC_CORE60_P2", "P2_CROWD_PIT60", "P2_CROWD_PIT60_PROT",
        "PIT_TOP30_P2", "PIT_TOP100_P2", "PIT_RANK61_200_P2",
        "STATIC_CORE60_TAR", "NEG_TAR_PIT60",
        "PIT_TOP30_TAR", "PIT_TOP100_TAR", "PIT_RANK61_200_TAR",
        "NEG_AR_PIT60",
    ]
    lines = [
        "# `P2_CROWD` / `NEG_TAR_ONLY`: Large-Cap Effect vs Survivorship Bias (PIT Top-60 Report)",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-25-crypto-p2-pit-top60-prereg.md` (`SHA-256: {prereg_sha}`)",
        f"- **Window**: `{payload['window'][0]} .. {payload['window'][1]}` | **`holdout 2026-05-29+` SEALED**",
        f"- **PIT Composition**: `{cd['pit60_distinct_syms']}` distinct coins (`{cd['pit60_noncore_distinct']}` non-core, `{cd['pit60_delisted_distinct']}` delisted: `{cd['pit60_delisted_names']}`), daily core-100 overlap `{cd['pit60_avg_daily_core100_overlap_pct']}%`, daily funding cov `{cd['pit60_avg_daily_funding_cov_pct']}%`",
        f"- **Benchmarks**: `BTC {payload['benchmarks']['BTC_BH']*100:+.2f}%` | `EW_PIT60 {payload['benchmarks']['EW_PIT60_BH']*100:+.2f}%`",
        "",
        "## Headline Binary Attribution",
        f"- **`P2_CROWD`**: **`{at['P2_CROWD']['label']}`** — zero-fund `STATIC_CORE60 {at['P2_CROWD']['static_core60_no_fund_ret']*100:+.2f}%` vs `PIT_TOP60 {at['P2_CROWD']['pit60_no_fund_ret']*100:+.2f}%` (retention `{at['P2_CROWD']['retention_ratio']}`, gap `{at['P2_CROWD']['survivorship_gap_pp']:+.2f} pp`, `RANK61_200 {at['P2_CROWD']['rank61_200_no_fund_ret']*100:+.2f}%`)",
        f"- **`NEG_TAR_ONLY`**: **`{at['NEG_TAR_ONLY']['label']}`** — zero-fund `STATIC_CORE60 {at['NEG_TAR_ONLY']['static_core60_no_fund_ret']*100:+.2f}%` vs `PIT_TOP60 {at['NEG_TAR_ONLY']['pit60_no_fund_ret']*100:+.2f}%` (retention `{at['NEG_TAR_ONLY']['retention_ratio']}`, gap `{at['NEG_TAR_ONLY']['survivorship_gap_pp']:+.2f} pp`, `RANK61_200 {at['NEG_TAR_ONLY']['rank61_200_no_fund_ret']*100:+.2f}%`)",
        "",
        "## Primary Trial Verdicts (`fq_crypto K=68–70`)",
        f"- `P2_CROWD_PIT60_H3` (`K=68`): **`{tr['p2_crowd_pit60_h3']['verdict']}`** — `{tr['p2_crowd_pit60_h3']['gates']}`",
        f"- `NEG_TAR_PIT60_H3` (`K=69`): **`{tr['neg_tar_pit60_h3']['verdict']}`** — `{tr['neg_tar_pit60_h3']['gates']}`",
        f"- `P2_CROWD_PIT60_PROT` (`K=70`): **`{tr['p2_crowd_pit60_prot']['verdict']}`** — `{tr['p2_crowd_pit60_prot']['gates']}`",
        "",
        "## 1. 3-Phase Mean Summary — Cached Funding (`1×` & `2×`)",
        "",
        "| Arm | Phases+ | 1× Ret / SR / DD | 2× Ret | `ex3` / `ex5` | `val` | `α_ann (t)` | `fund_paid` | Core / NonCore PnL |",
        "|---|---:|---|---:|---|---|---|---:|---|",
    ]
    for k in order:
        a = s1[k]
        b = s2[k]
        lines.append(
            f"| `{k}` | {a['pos_phases']}/3 | {a['total_return']*100:+.2f}% / {a['sharpe']:+.3f} / {a['max_drawdown']*100:.2f}% | "
            f"{b['total_return']*100:+.2f}% | {a['ex_top3_ret_pct']:+.1f}% / {a['ex_top5_ret_pct']:+.1f}% | "
            f"{a['sub_val']*100:+.2f}% | {a['alpha_ann']*100:+.1f}% ({a['t_alpha']:+.2f}) | {a['funding_paid']:+.0f} | "
            f"{a['core_pnl_mean']:+.0f} / {a['non_core_pnl_mean']:+.0f} |"
        )
    lines.extend([
        "",
        "## 2. Strict Zero-Funding Parity (`3`-Phase Mean, Removes Funding Coverage Bias)",
        "",
        "| Arm | Phases+ | Zero-Fund Ret / SR / DD | `y2024` | `mid` | `val` | `ex3` |",
        "|---|---:|---|---:|---:|---:|---:|",
    ])
    for k in order:
        if k not in nf:
            continue
        a = nf[k]
        lines.append(
            f"| `{k}` | {a['pos_phases']}/3 | {a['total_return']*100:+.2f}% / {a['sharpe']:+.3f} / {a['max_drawdown']*100:.2f}% | "
            f"{a['sub_y2024']*100:+.1f}% | {a['sub_mid']*100:+.1f}% | {a['sub_val']*100:+.1f}% | {a['ex_top3_ret_pct']:+.1f}% |"
        )
    lines.extend([
        "",
        f"## 3. Placebos (`N={pl['draws']}`, `PIT_TOP60` Funded `h=3`)",
        f"- Median SR `{pl['median_sr']:+.3f}`, max `{pl['max_sr']:+.3f}` | `p_p2_pit60={pl['p_p2_pit60']}`, `p_neg_tar_pit60={pl['p_neg_tar_pit60']}`, `p_p2_pit60_prot={pl['p_p2_pit60_prot']}`",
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
