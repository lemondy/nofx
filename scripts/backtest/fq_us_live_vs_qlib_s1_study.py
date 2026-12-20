"""Pre-registered 8.5-Year Head-to-Head: US Live Baseline (mom_ls_invvol_v1) vs Qlib Multi-Factor (base_180).

Bound to:
  docs/research/2026-12-19-fq-us-live-vs-qlib-prereg.md
  PREREG_SHA256 = 42ed4b17261d8ae344d02708deaa2f9235f9523c3f6df2bdabac0f03aca8bd8e

Per AGENTS.md (2026-12-19), the baseline is strictly the strategy actually running live
in `因子量化-美股（实盘）` (`03e23a06`): `mom_ls_invvol_v1` (20-trading-day rebalance,
1/vol30 capped 0.10/name, 0.5/0.5 gross, long_stop=0.20, short_stop=0.20, drawdown_scale=True).
All backtests execute via scripts/backtest/nt_engine.py (NautilusTrader 1.222.0 + QuantStats).
Holdout (2026-06-18+) remains strictly sealed and untouched.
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
    evolution_ledger,
    fq_us_momentum_study as mom_s1,
    nt_engine,
    p0_qlib_rank_mvo_s1_study as p0,
    us_sue4_walkforward_s1_study as wf,
)
from scripts.factor_mining import (
    convex_mvo,
    data_fetch,
    qlib_kernel,
    qlib_s1_study,
    quant_targets,
)

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-19-fq-us-live-vs-qlib-prereg.md"
PREREG_SHA256 = "42ed4b17261d8ae344d02708deaa2f9235f9523c3f6df2bdabac0f03aca8bd8e"
RESULTS_JSON = REPO / "docs/research/2026-12-19-fq-us-live-vs-qlib-results.json"
REPORT_MD = REPO / "docs/research/2026-12-19-fq-us-live-vs-qlib-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"
CACHED_SCORES_NPZ = REPO / "data/factor_mining/us/wf_base180_oos_scores_2018_2026h1.npz"

SEED = 20261219
WF_SEED = 20261218
PLACEBO_DRAWS = 20
OOS_START = "2018-01-02"
OOS_END = "2026-06-08"


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _strip_eq(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if k != "equity"}


def _equity_metrics(eq: pd.Series) -> dict[str, Any]:
    s = eq.dropna().astype(float)
    r = s.pct_change().dropna()
    if len(r) < 5:
        return {}
    tot_ret = float(s.iloc[-1] / s.iloc[0] - 1.0)
    years = max(len(r) / 252.0, 1e-6)
    cagr = float((s.iloc[-1] / s.iloc[0]) ** (1.0 / years) - 1.0) if s.iloc[-1] > 0 else -1.0
    vol = float(r.std(ddof=1) * np.sqrt(252.0))
    sr = float(r.mean() / r.std(ddof=1) * np.sqrt(252.0)) if r.std(ddof=1) > 1e-12 else 0.0
    dd = float((s / s.cummax() - 1.0).min())
    calmar = float(cagr / abs(dd)) if abs(dd) > 1e-9 else 0.0
    return {
        "total_return": round(tot_ret, 6),
        "cagr": round(cagr, 6),
        "ann_vol": round(vol, 6),
        "sharpe": round(sr, 4),
        "max_drawdown": round(dd, 6),
        "calmar": round(calmar, 4),
    }


def _build_momentum_targets(
    panels_obj,
    universe: list[str],
    rebal_dates: pd.DatetimeIndex,
    *,
    perps_filter: dict[str, str | None] | None = None,
) -> pd.DataFrame:
    """Exact parity with live `quant_targets.py` (`mom_ls_invvol_v1`: 0.5/0.5 gross, 0.10 cap)."""
    cal = panels_obj.mask.index
    frames_pd: dict[str, pd.DataFrame] = {}
    for s in universe:
        if s not in panels_obj.fields["close"].columns:
            continue
        df = pd.DataFrame(
            {
                "open": panels_obj.fields["open"][s],
                "high": panels_obj.fields["high"][s],
                "low": panels_obj.fields["low"][s],
                "close": panels_obj.fields["close"][s],
                "volume": panels_obj.fields["volume"][s],
            },
            index=cal,
        )
        frames_pd[s] = df.where(mom_s1.valid_rows(df), np.nan)

    present = sorted(frames_pd.keys())
    feats = mom_s1.build_features(frames_pd, present, cal)
    # Exclude symbols missing a valid 12-1m lookback bar or positive 30d vol on that date (zero lookahead).
    feats["eligible"] = (
        feats["eligible"]
        & np.isfinite(feats["signal"])
        & np.isfinite(feats["volatility"])
        & feats["volatility"].gt(0)
    )
    rows: dict[pd.Timestamp, dict[str, float]] = {}
    for d in rebal_dates:
        dn = pd.Timestamp(d).tz_localize(None) if pd.Timestamp(d).tzinfo is not None else pd.Timestamp(d)
        if dn not in cal:
            continue
        dec = mom_s1.decision_at(feats, dn)
        if dec["eligible_count"] < mom_s1.PARAMS["min_eligible"]:
            continue
        longs = [s for s in dec["long"] if perps_filter is None or s in perps_filter]
        shorts = [
            s for s in dec["short"]
            if perps_filter is None or (isinstance(perps_filter.get(s), str) and str(perps_filter.get(s)).strip())
        ]
        if not longs or not shorts:
            continue
        vol = pd.Series(dec["volatility"], dtype=float)
        w = pd.concat([
            quant_targets._capped_invvol(vol.loc[longs], 0.5, 0.10),
            -quant_targets._capped_invvol(vol.loc[shorts], 0.5, 0.10),
        ])
        rows[pd.Timestamp(dn, tz="UTC")] = {str(s): float(val) for s, val in w.items() if abs(float(val)) > 1e-12}
    return pd.DataFrame.from_dict(rows, orient="index").reindex(columns=present, fill_value=0.0).sort_index()


def _make_nt_frames(panels_obj, syms: list[str], bt_dates: pd.DatetimeIndex) -> dict[str, pd.DataFrame]:
    frames: dict[str, pd.DataFrame] = {}
    for sym in syms:
        if sym not in panels_obj.fields["close"].columns:
            continue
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
    return frames


def _load_or_compute_base180_oos(panels_obj, eval_mask_df: pd.DataFrame, active_cols: list[str], root: Path) -> pd.DataFrame:
    cal = panels_obj.mask.index
    syms = panels_obj.mask.columns
    if CACHED_SCORES_NPZ.is_file():
        with np.load(CACHED_SCORES_NPZ, allow_pickle=False) as zf:
            c_dates = pd.DatetimeIndex(zf["dates"])
            c_syms = [str(s) for s in zf["symbols"]]
            arr = zf["scores"]
        if len(c_dates) == len(cal) and (c_dates == cal).all() and c_syms == [str(s) for s in syms]:
            print(f"Loaded cached base_180 OOS scores from {CACHED_SCORES_NPZ}", flush=True)
            return pd.DataFrame(arr, index=cal, columns=syms, dtype=float)

    qlib_py = qlib_kernel.find_qlib_python()
    if not qlib_py:
        raise RuntimeError(".venv-qlib Python interpreter not found")

    base_feats = qlib_kernel.compute_alpha158_features(panels_obj.fields)
    base_feats.update(qlib_kernel.compute_overnight_intraday_features(panels_obj.fields))
    base_feats.update(
        qlib_kernel.compute_us_macro_features(
            panels_obj.fields, root, base_feats, panels_obj.benchmark_close, subset="risk4",
        )
    )
    styles, style_names = qlib_kernel.compute_style_exposures(panels_obj, "us", market_cap=None)
    excess_target = wf._compute_forward_excess_target(panels_obj, wf.HORIZON)

    base_names = sorted(base_feats.keys())
    dates_str = np.asarray([d.strftime("%Y-%m-%d") for d in cal])
    syms_str = np.asarray([str(c) for c in syms])
    x_base = np.stack([base_feats[n].to_numpy(dtype=np.float32) for n in base_names], axis=2)
    z_cube = np.stack([styles[n].to_numpy(dtype=np.float32) for n in style_names], axis=2)
    y_raw = excess_target.to_numpy(dtype=np.float32)
    mask_arr = panels_obj.mask.to_numpy(dtype=bool)
    full_trad_df = pd.DataFrame(False, index=cal, columns=syms)
    full_trad_df[active_cols] = eval_mask_df[active_cols]
    trad_arr = full_trad_df.to_numpy(dtype=bool)
    open_arr = panels_obj.fields["open"].to_numpy(dtype=np.float32)

    base_oos = pd.DataFrame(np.nan, index=cal, columns=syms, dtype=float)
    for f_idx, fold in enumerate(wf.FOLDS):
        tr_m = np.asarray((cal >= pd.Timestamp(fold["tr_start"])) & (cal <= pd.Timestamp(fold["tr_end"])), dtype=bool)
        te_m = np.asarray((cal >= pd.Timestamp(fold["te_start"])) & (cal <= pd.Timestamp(fold["te_end"])), dtype=bool)
        tr_pos = np.flatnonzero(tr_m)
        te_pos = np.flatnonzero(te_m)
        s0, s1 = int(tr_pos[0]), int(te_pos[-1]) + 1
        arr, sm = wf._run_qlib_fold(
            qlib_py=qlib_py,
            dates_str=dates_str[s0:s1], syms_str=syms_str,
            x_cube=x_base[s0:s1], z_cube=z_cube[s0:s1],
            y_raw=y_raw[s0:s1], mask_arr=mask_arr[s0:s1],
            tradable_arr=trad_arr[s0:s1], open_arr=open_arr[s0:s1],
            feat_names=base_names, style_names=style_names,
            train_days=tr_m[s0:s1], val_days=te_m[s0:s1],
            seed=WF_SEED + f_idx,
        )
        base_oos.iloc[te_pos] = arr[te_m[s0:s1]]
        b_ic = float((sm.get("val_neutral") or {}).get("rank_ic") or 0.0)
        b_tic = float((sm.get("val_tradable") or {}).get("rank_ic") or 0.0)
        print(f"[base_180 Fold {fold['name']:11s}] broad_ic={b_ic:+.4f} trad_ic={b_tic:+.4f}", flush=True)

    CACHED_SCORES_NPZ.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        CACHED_SCORES_NPZ,
        dates=dates_str,
        symbols=syms_str,
        scores=base_oos.to_numpy(dtype=np.float32),
    )
    print(f"Saved cached base_180 OOS scores to {CACHED_SCORES_NPZ}", flush=True)
    return base_oos


def _run_arm(
    *,
    panels_obj,
    frames: dict[str, pd.DataFrame],
    targets: pd.DataFrame,
    oos_dates: pd.DatetimeIndex,
    horizon: int,
    long_stop_pct: float,
    short_stop_pct: float,
    drawdown_scale: bool,
) -> dict[str, Any]:
    setup = {
        "market": "us",
        "horizon": horizon,
        "periods_per_year": 252,
        "panels": panels_obj,
        "risk_overlay": nt_engine.PortfolioRiskOverlay(
            long_stop_pct=long_stop_pct,
            short_stop_pct=short_stop_pct,
            vol_adaptive_stop=False,
            rolling_exit=False,
            drawdown_scale=drawdown_scale,
            horizon=horizon,
        ),
        "carry": None,
    }
    res = p0._run_nt(setup=setup, frames=frames, targets=targets, val_dates=oos_dates)
    em = _equity_metrics(res["equity"])
    for k in ("cagr", "ann_vol", "calmar"):
        if k in em and k not in res:
            res[k] = em[k]
    return res


def _classify_vs_live(
    *,
    cand_nt: dict[str, Any],
    live_exact: dict[str, Any],
    paired_vs_live: dict[str, Any],
    folds_pos_diff: int,
    beats_live_no_dd: bool,
    placebo_p: float | None = None,
) -> tuple[str, dict[str, bool]]:
    ret_ok = float(cand_nt["total_return"]) > float(live_exact["total_return"])
    sr_ok = float(cand_nt["sharpe"]) > float(live_exact["sharpe"])
    dd_ok = abs(float(cand_nt["max_drawdown"])) <= abs(float(live_exact["max_drawdown"])) + 0.05
    delta = paired_vs_live.get("mean_diff_bps")
    zw = paired_vs_live.get("z_week")
    z_ok = delta is not None and float(delta) > 0.0 and zw is not None and float(zw) >= 1.65
    cons_ok = folds_pos_diff >= 5
    p_ok = True if placebo_p is None else (placebo_p <= 0.10)
    gates = {
        "ret_ok": ret_ok,
        "sr_ok": sr_ok,
        "dd_ok": dd_ok,
        "z_ok": z_ok,
        "cons_ok": cons_ok,
        "beats_live_no_dd": beats_live_no_dd,
        "p_ok": p_ok,
    }
    if all(gates.values()):
        return "screen_pass", gates
    if delta is not None and float(delta) > 0.0 and (sr_ok or ret_ok):
        return "partial", gates
    return "fail", gates


def run_study(root: Path, *, placebos: int = PLACEBO_DRAWS) -> dict[str, Any]:
    panels_obj, eval_mask_df, active_cols = wf.build_extended_us_panels(root)
    cal = panels_obj.mask.index
    oos_mask = (cal >= pd.Timestamp(OOS_START)) & (cal <= pd.Timestamp(OOS_END))
    oos_dates = cal[oos_mask]
    oos_start_pos = int(np.flatnonzero(oos_mask)[0])
    oos_end_pos = int(np.flatnonzero(oos_mask)[-1])
    bt_end_pos = min(len(cal) - 1, oos_end_pos + wf.HORIZON + 1)
    bt_dates = cal[oos_start_pos : bt_end_pos + 1]

    rebal_20 = oos_dates[::20]
    rebal_5 = oos_dates[::5]

    base_oos = _load_or_compute_base180_oos(panels_obj, eval_mask_df, active_cols, root)
    base_sc_tr = base_oos[active_cols]

    close_sub = panels_obj.fields["close"][active_cols].astype(float)
    vol30_df, beta60_df, bm_vol_sr = convex_mvo.compute_causal_style_inputs(close_sub, panels_obj.benchmark_close)
    frames_trad = _make_nt_frames(panels_obj, active_cols, bt_dates)

    # 1. Tradable-universe targets (exact parity)
    mom_tgt = _build_momentum_targets(panels_obj, active_cols, rebal_20)
    qlib_mvo_tgt, _ = p0._build_mvo_targets(
        market="us", panels_obj=panels_obj, scores_df=base_sc_tr,
        eval_mask_df=eval_mask_df, vol30_df=vol30_df, beta60_df=beta60_df,
        bm_vol_sr=bm_vol_sr, rebal_dates=rebal_5, min_names=4,
    )
    qlib_inv_tgt = p0._build_equity_stateless_invvol(base_sc_tr, eval_mask_df, vol30_df, rebal_5, 4)

    # Exact live universe90 parity check
    mom_u90 = json.loads(quant_targets.US_UNIVERSE.read_text(encoding="utf-8"))["symbols"]
    perps_map = quant_targets._load_perp_map(None)
    mom_u90_tgt = _build_momentum_targets(panels_obj, mom_u90, rebal_20, perps_filter=perps_map)
    frames_u90 = _make_nt_frames(panels_obj, sorted(set(active_cols) | set(mom_u90_tgt.columns)), bt_dates)

    # 2. Execute all tradable-universe arms
    print("Running NautilusTrader tradable-universe arms...", flush=True)
    live_exact = _run_arm(
        panels_obj=panels_obj, frames=frames_trad, targets=mom_tgt, oos_dates=oos_dates,
        horizon=20, long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=True,
    )
    live_no_dd = _run_arm(
        panels_obj=panels_obj, frames=frames_trad, targets=mom_tgt, oos_dates=oos_dates,
        horizon=20, long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=False,
    )
    live_u90 = _run_arm(
        panels_obj=panels_obj, frames=frames_u90, targets=mom_u90_tgt, oos_dates=oos_dates,
        horizon=20, long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=True,
    )
    h1_qlib_paper = _run_arm(
        panels_obj=panels_obj, frames=frames_trad, targets=qlib_mvo_tgt, oos_dates=oos_dates,
        horizon=5, long_stop_pct=0.0, short_stop_pct=0.20, drawdown_scale=False,
    )
    h2_qlib_matched = _run_arm(
        panels_obj=panels_obj, frames=frames_trad, targets=qlib_mvo_tgt, oos_dates=oos_dates,
        horizon=5, long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=True,
    )
    qlib_mvo_no_dd = _run_arm(
        panels_obj=panels_obj, frames=frames_trad, targets=qlib_mvo_tgt, oos_dates=oos_dates,
        horizon=5, long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=False,
    )
    qlib_inv_no_dd = _run_arm(
        panels_obj=panels_obj, frames=frames_trad, targets=qlib_inv_tgt, oos_dates=oos_dates,
        horizon=5, long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=False,
    )

    # 3. 50/50 Blend (no-DD pure signal mix) & SPY B&H
    r_live_nodd = live_no_dd["equity"].pct_change().dropna()
    r_qlib_nodd = qlib_mvo_no_dd["equity"].pct_change().dropna()
    common_idx = r_live_nodd.index.intersection(r_qlib_nodd.index)
    corr_nodd = float(r_live_nodd.loc[common_idx].corr(r_qlib_nodd.loc[common_idx]))
    blend_r = 0.5 * r_live_nodd.loc[common_idx] + 0.5 * r_qlib_nodd.loc[common_idx]
    blend_eq = (1.0 + blend_r).cumprod()
    blend_metrics = _equity_metrics(blend_eq)

    r_live_ex = live_exact["equity"].pct_change().dropna()
    r_h2 = h2_qlib_matched["equity"].pct_change().dropna()
    ci_ex = r_live_ex.index.intersection(r_h2.index)
    corr_dd = float(r_live_ex.loc[ci_ex].corr(r_h2.loc[ci_ex]))
    blend_dd_eq = (1.0 + 0.5 * r_live_ex.loc[ci_ex] + 0.5 * r_h2.loc[ci_ex]).cumprod()
    blend_dd_metrics = _equity_metrics(blend_dd_eq)

    spy_close = panels_obj.benchmark_close.reindex(oos_dates).dropna()
    spy_metrics = _equity_metrics(spy_close)

    # 4. Paired stats & year-by-year folds vs LIVE_EXACT
    paired_h1 = qlib_s1_study._weekly_paired_stats(h1_qlib_paper["equity"], live_exact["equity"])
    paired_h2 = qlib_s1_study._weekly_paired_stats(h2_qlib_matched["equity"], live_exact["equity"])
    paired_mvo_nodd = qlib_s1_study._weekly_paired_stats(qlib_mvo_no_dd["equity"], live_no_dd["equity"])
    paired_inv_nodd = qlib_s1_study._weekly_paired_stats(qlib_inv_no_dd["equity"], live_no_dd["equity"])

    folds_table: list[dict[str, Any]] = []
    h1_folds_pos = 0
    h2_folds_pos = 0
    for f in wf.FOLDS:
        ts, te = f["te_start"], f["te_end"]
        m_live = wf._subperiod_metrics(live_exact["equity"], live_exact["equity"], ts, te)
        m_live_nodd = wf._subperiod_metrics(live_no_dd["equity"], live_no_dd["equity"], ts, te)
        m_h1 = wf._subperiod_metrics(h1_qlib_paper["equity"], live_exact["equity"], ts, te)
        m_h2 = wf._subperiod_metrics(h2_qlib_matched["equity"], live_exact["equity"], ts, te)
        m_qnodd = wf._subperiod_metrics(qlib_mvo_no_dd["equity"], live_no_dd["equity"], ts, te)
        if (m_h1.get("paired") or {}).get("mean_diff_bps", -1.0) > 0:
            h1_folds_pos += 1
        if (m_h2.get("paired") or {}).get("mean_diff_bps", -1.0) > 0:
            h2_folds_pos += 1
        folds_table.append({
            "fold": f["name"],
            "test": [ts, te],
            "live_exact": {"ret": m_live.get("cand_ret"), "sharpe": m_live.get("cand_sharpe"), "dd": m_live.get("cand_dd")},
            "live_no_dd": {"ret": m_live_nodd.get("cand_ret"), "sharpe": m_live_nodd.get("cand_sharpe"), "dd": m_live_nodd.get("cand_dd")},
            "h1_qlib_paper": {"ret": m_h1.get("cand_ret"), "sharpe": m_h1.get("cand_sharpe"), "dd": m_h1.get("cand_dd"), "paired": m_h1.get("paired")},
            "h2_qlib_matched": {"ret": m_h2.get("cand_ret"), "sharpe": m_h2.get("cand_sharpe"), "dd": m_h2.get("cand_dd"), "paired": m_h2.get("paired")},
            "qlib_mvo_no_dd": {"ret": m_qnodd.get("cand_ret"), "sharpe": m_qnodd.get("cand_sharpe"), "dd": m_qnodd.get("cand_dd"), "paired_vs_live_nodd": m_qnodd.get("paired")},
        })

    subperiods = {
        "pre_2022_2018_2021": {
            "h1_vs_live": wf._subperiod_metrics(h1_qlib_paper["equity"], live_exact["equity"], "2018-01-02", "2021-12-31"),
            "h2_vs_live": wf._subperiod_metrics(h2_qlib_matched["equity"], live_exact["equity"], "2018-01-02", "2021-12-31"),
            "qlib_nodd_vs_live_nodd": wf._subperiod_metrics(qlib_mvo_no_dd["equity"], live_no_dd["equity"], "2018-01-02", "2021-12-31"),
        },
        "post_2022_2022_2026h1": {
            "h1_vs_live": wf._subperiod_metrics(h1_qlib_paper["equity"], live_exact["equity"], "2022-01-03", "2026-06-08"),
            "h2_vs_live": wf._subperiod_metrics(h2_qlib_matched["equity"], live_exact["equity"], "2022-01-03", "2026-06-08"),
            "qlib_nodd_vs_live_nodd": wf._subperiod_metrics(qlib_mvo_no_dd["equity"], live_no_dd["equity"], "2022-01-03", "2026-06-08"),
        },
    }

    # 5. 20 matched random-score MVO placebos for H2 (matched live risk)
    print(f"Running {placebos} random-score MVO placebos (matched live risk)...", flush=True)
    placebo_sharpes: list[float] = []
    for idx in range(placebos):
        rng = np.random.default_rng(SEED + 500 + idx)
        rnd_sc = p0._random_scores_df(base_sc_tr, rng)
        p_tgt, _ = p0._build_mvo_targets(
            market="us", panels_obj=panels_obj, scores_df=rnd_sc,
            eval_mask_df=eval_mask_df, vol30_df=vol30_df, beta60_df=beta60_df,
            bm_vol_sr=bm_vol_sr, rebal_dates=rebal_5, min_names=4,
        )
        p_nt = _run_arm(
            panels_obj=panels_obj, frames=frames_trad, targets=p_tgt, oos_dates=oos_dates,
            horizon=5, long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=True,
        )
        placebo_sharpes.append(float(p_nt["sharpe"]))
    h2_placebo_p = (
        float(sum(1 for s in placebo_sharpes if s >= float(h2_qlib_matched["sharpe"])) + 1) / (len(placebo_sharpes) + 1)
        if placebo_sharpes else None
    )

    # 6. Low-Survivorship Broad S&P 500 Robustness Check (~541 stocks, InvVol vs InvVol)
    print("Running broad S&P 500 low-survivorship check...", flush=True)
    broad_cols = list(panels_obj.mask.columns)
    frames_broad = _make_nt_frames(panels_obj, broad_cols, bt_dates)
    broad_close = panels_obj.fields["close"][broad_cols].astype(float)
    broad_vol30, _, _ = convex_mvo.compute_causal_style_inputs(broad_close, panels_obj.benchmark_close)
    broad_mom_tgt = _build_momentum_targets(panels_obj, broad_cols, rebal_20)
    broad_qlib_inv_tgt = p0._build_equity_stateless_invvol(base_oos[broad_cols], panels_obj.mask, broad_vol30, rebal_5, 15)

    broad_live_dd = _run_arm(
        panels_obj=panels_obj, frames=frames_broad, targets=broad_mom_tgt, oos_dates=oos_dates,
        horizon=20, long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=True,
    )
    broad_live_nodd = _run_arm(
        panels_obj=panels_obj, frames=frames_broad, targets=broad_mom_tgt, oos_dates=oos_dates,
        horizon=20, long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=False,
    )
    broad_qlib_inv_nodd = _run_arm(
        panels_obj=panels_obj, frames=frames_broad, targets=broad_qlib_inv_tgt, oos_dates=oos_dates,
        horizon=5, long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=False,
    )
    broad_qlib_inv_dd = _run_arm(
        panels_obj=panels_obj, frames=frames_broad, targets=broad_qlib_inv_tgt, oos_dates=oos_dates,
        horizon=5, long_stop_pct=0.20, short_stop_pct=0.20, drawdown_scale=True,
    )
    paired_broad_nodd = qlib_s1_study._weekly_paired_stats(broad_qlib_inv_nodd["equity"], broad_live_nodd["equity"])

    # Verdicts
    h1_verdict, h1_gates = _classify_vs_live(
        cand_nt=h1_qlib_paper, live_exact=live_exact, paired_vs_live=paired_h1,
        folds_pos_diff=h1_folds_pos,
        beats_live_no_dd=float(h1_qlib_paper["sharpe"]) > float(live_no_dd["sharpe"]),
        placebo_p=None,
    )
    h2_verdict, h2_gates = _classify_vs_live(
        cand_nt=h2_qlib_matched, live_exact=live_exact, paired_vs_live=paired_h2,
        folds_pos_diff=h2_folds_pos,
        beats_live_no_dd=float(qlib_mvo_no_dd["sharpe"]) > float(live_no_dd["sharpe"]),
        placebo_p=h2_placebo_p,
    )

    return {
        "track": "fq_us",
        "oos_window": [str(oos_dates[0].date()), str(oos_dates[-1].date())],
        "oos_days": int(len(oos_dates)),
        "tradable_symbols": len(active_cols),
        "broad_symbols": len(broad_cols),
        "arms_tradable": {
            "LIVE_EXACT": _strip_eq(live_exact),
            "LIVE_NO_DD": _strip_eq(live_no_dd),
            "LIVE_EXACT_UNIV90": _strip_eq(live_u90),
            "H1_QLIB_PAPER_EXACT": _strip_eq(h1_qlib_paper),
            "H2_QLIB_MATCHED_RISK": _strip_eq(h2_qlib_matched),
            "QLIB_MVO_NO_DD": _strip_eq(qlib_mvo_no_dd),
            "QLIB_INVVOL_NO_DD": _strip_eq(qlib_inv_no_dd),
        },
        "blend_and_benchmark": {
            "daily_corr_no_dd": round(corr_nodd, 4),
            "BLEND_50_50_NO_DD": blend_metrics,
            "daily_corr_dd_scaled": round(corr_dd, 4),
            "BLEND_50_50_DD_SCALED": blend_dd_metrics,
            "SPY_BUY_AND_HOLD": spy_metrics,
        },
        "paired": {
            "h1_vs_live_exact": paired_h1,
            "h2_vs_live_exact": paired_h2,
            "qlib_mvo_nodd_vs_live_nodd": paired_mvo_nodd,
            "qlib_inv_nodd_vs_live_nodd": paired_inv_nodd,
            "broad_qlib_inv_nodd_vs_broad_live_nodd": paired_broad_nodd,
        },
        "placebo_h2": {
            "draws": placebos,
            "median_sharpe": round(float(np.median(placebo_sharpes)), 4) if placebo_sharpes else None,
            "p90_sharpe": round(float(np.quantile(placebo_sharpes, 0.90)), 4) if placebo_sharpes else None,
            "placebo_p": round(h2_placebo_p, 4) if h2_placebo_p is not None else None,
        },
        "broad_sp500": {
            "LIVE_BROAD_DD": _strip_eq(broad_live_dd),
            "LIVE_BROAD_NO_DD": _strip_eq(broad_live_nodd),
            "QLIB_BROAD_INVVOL_DD": _strip_eq(broad_qlib_inv_dd),
            "QLIB_BROAD_INVVOL_NO_DD": _strip_eq(broad_qlib_inv_nodd),
        },
        "subperiods": subperiods,
        "folds": folds_table,
        "trials": {
            "h1_qlib_paper_vs_live": {
                "idea_id": "qlib-us-base180-paper-vs-live-mom28-v1",
                "folds_pos_diff": h1_folds_pos,
                "gates": h1_gates,
                "verdict": h1_verdict,
            },
            "h2_qlib_matched_vs_live": {
                "idea_id": "qlib-us-base180-matched-risk-vs-live-mom28-v1",
                "folds_pos_diff": h2_folds_pos,
                "gates": h2_gates,
                "verdict": h2_verdict,
            },
        },
    }


def append_to_ledger(payload: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    live = payload["arms_tradable"]["LIVE_EXACT"]
    specs = [
        ("h1_qlib_paper_vs_live", "H1_QLIB_PAPER_EXACT", "h1_vs_live_exact", None),
        ("h2_qlib_matched_vs_live", "H2_QLIB_MATCHED_RISK", "h2_vs_live_exact", payload["placebo_h2"]["placebo_p"]),
    ]
    for tkey, arm_key, pair_key, pp in specs:
        tr = payload["trials"][tkey]
        arm = payload["arms_tradable"][arm_key]
        paired = payload["paired"][pair_key]
        dedupe_key = f"fq_us:{tr['idea_id']}:{prereg_sha[:12]}"
        metrics = {
            "live_total_return": round(float(live["total_return"]), 6),
            "cand_total_return": round(float(arm["total_return"]), 6),
            "live_sharpe": round(float(live["sharpe"]), 4),
            "cand_sharpe": round(float(arm["sharpe"]), 4),
            "live_max_drawdown": round(float(live["max_drawdown"]), 6),
            "cand_max_drawdown": round(float(arm["max_drawdown"]), 6),
            "paired_mean_diff_bps": paired.get("mean_diff_bps"),
            "paired_z_week": paired.get("z_week"),
            "folds_pos_diff": tr["folds_pos_diff"],
            "placebo_p": pp,
        }

        def _build(_k: int, previous: list[dict[str, Any]], _id=tr["idea_id"], _v=tr["verdict"], _dk=dedupe_key, _m=metrics) -> dict[str, Any]:
            if any(r.get("dedupe_key") == _dk for r in previous):
                raise RuntimeError(f"duplicate:{_dk}")
            return {
                "stage": "S1",
                "change_type": "A",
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
    a = payload["arms_tradable"]
    b = payload["blend_and_benchmark"]
    p = payload["paired"]
    br = payload["broad_sp500"]
    t1 = payload["trials"]["h1_qlib_paper_vs_live"]
    t2 = payload["trials"]["h2_qlib_matched_vs_live"]

    def _row(name: str, m: dict[str, Any], pair_s: str = "—", verdict: str = "diag") -> str:
        return (
            f"| {name} | {m['total_return']*100:+.2f}% | {m.get('cagr', 0.0)*100:+.2f}% | "
            f"{m.get('ann_vol', 0.0)*100:.2f}% | {m['sharpe']:.3f} | "
            f"{m['max_drawdown']*100:.2f}% | {m.get('avg_turnover', 0.0):.3f} | {pair_s} | {verdict} |"
        )

    def _fp(d: dict[str, Any]) -> str:
        if d.get("mean_diff_bps") is None:
            return "—"
        return f"{d['mean_diff_bps']:+.2f} (z={d.get('z_week', 0.0):+.2f})"

    lines = [
        "# US Live Baseline (`mom_ls_invvol_v1`) vs Qlib Multi-Factor (`base_180`) 8.5-Year Head-to-Head Report",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-19-fq-us-live-vs-qlib-prereg.md` (`SHA-256: {prereg_sha}`)",
        f"- **Window**: `{payload['oos_window'][0]}` -> `{payload['oos_window'][1]}` ({payload['oos_days']} trading days, `holdout 2026-06-18+` **SEALED**)",
        f"- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader 1.222.0 + QuantStats, `next_open`, 5 bps commission + 3 bps slippage)",
        f"- **Verdicts**: `H1_QLIB_PAPER_EXACT` = **`{t1['verdict']}`** (`{t1['folds_pos_diff']}/8` folds+), `H2_QLIB_MATCHED_RISK` = **`{t2['verdict']}`** (`{t2['folds_pos_diff']}/8` folds+, placebo `p={payload['placebo_h2']['placebo_p']}`)",
        "",
        "## 1. Tradable US Universe (`" + str(payload["tradable_symbols"]) + "` bStock underlyings, SAME universe & costs)",
        "> Note: today's bStock list carries winner/survivorship bias over 2018–2026; it affects both strategies equally. See Section 3 for the low-survivorship S&P 500 broad check.",
        "",
        "| Arm | Total Ret | CAGR | Ann Vol | Sharpe | MaxDD | Avg Turn | Paired vs Baseline (z_w) | Role / Verdict |",
        "|---|---:|---:|---:|---:|---:|---:|---|---|",
        _row("**`LIVE_EXACT` (`mom_ls_invvol_v1`, DD缩放+20%止损)**", a["LIVE_EXACT"], "baseline", "**LIVE BASELINE**"),
        _row("`LIVE_EXACT_UNIV90` (`us_momentum_universe.json`)", a["LIVE_EXACT_UNIV90"], "—", "parity diag"),
        _row("`LIVE_NO_DD` (`mom_ls_invvol_v1`, 关DD缩放)", a["LIVE_NO_DD"], "—", "pure-signal ref"),
        _row(f"**`H1_QLIB_PAPER_EXACT` (`base_180` MVO, 无L止损/关DD)**", a["H1_QLIB_PAPER_EXACT"], _fp(p["h1_vs_live_exact"]), f"**{t1['verdict']}**"),
        _row(f"**`H2_QLIB_MATCHED_RISK` (`base_180` MVO, 匹配实盘风控)**", a["H2_QLIB_MATCHED_RISK"], _fp(p["h2_vs_live_exact"]), f"**{t2['verdict']}**"),
        _row("`QLIB_MVO_NO_DD` (`base_180` MVO, 关DD vs `LIVE_NO_DD`)", a["QLIB_MVO_NO_DD"], _fp(p["qlib_mvo_nodd_vs_live_nodd"]), "pure-signal diag"),
        _row("`QLIB_INVVOL_NO_DD` (`base_180` InvVol, 关DD vs `LIVE_NO_DD`)", a["QLIB_INVVOL_NO_DD"], _fp(p["qlib_inv_nodd_vs_live_nodd"]), "no-MVO diag"),
        "",
        "## 2. Diversification Blend & Market Benchmark (`2018–2026H1`)",
        f"- Daily return correlation (`LIVE_NO_DD` vs `QLIB_MVO_NO_DD`): **`{b['daily_corr_no_dd']:+.4f}`**",
        f"- `BLEND_50_50_NO_DD`: Ret `{b['BLEND_50_50_NO_DD'].get('total_return', 0)*100:+.2f}%`, Sharpe `{b['BLEND_50_50_NO_DD'].get('sharpe', 0):.3f}`, MaxDD `{b['BLEND_50_50_NO_DD'].get('max_drawdown', 0)*100:.2f}%`",
        f"- Daily return correlation (`LIVE_EXACT` vs `H2_QLIB_MATCHED_RISK`): **`{b['daily_corr_dd_scaled']:+.4f}`**",
        f"- `BLEND_50_50_DD_SCALED`: Ret `{b['BLEND_50_50_DD_SCALED'].get('total_return', 0)*100:+.2f}%`, Sharpe `{b['BLEND_50_50_DD_SCALED'].get('sharpe', 0):.3f}`, MaxDD `{b['BLEND_50_50_DD_SCALED'].get('max_drawdown', 0)*100:.2f}%`",
        f"- `SPY` Buy & Hold: Ret `{b['SPY_BUY_AND_HOLD'].get('total_return', 0)*100:+.2f}%`, Sharpe `{b['SPY_BUY_AND_HOLD'].get('sharpe', 0):.3f}`, MaxDD `{b['SPY_BUY_AND_HOLD'].get('max_drawdown', 0)*100:.2f}%`",
        "",
        "## 3. Low-Survivorship Broad S&P 500 Check (`" + str(payload["broad_symbols"]) + "` symbols, InvVol vs InvVol)",
        "",
        "| Arm | Total Ret | CAGR | Ann Vol | Sharpe | MaxDD | Avg Turn | Paired vs `LIVE_BROAD_NO_DD` |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
        _row("`LIVE_BROAD_DD` (`mom_ls_invvol_v1`, DD缩放)", br["LIVE_BROAD_DD"], "—", "diag").rsplit("|", 2)[0] + "|",
        _row("`LIVE_BROAD_NO_DD` (`mom_ls_invvol_v1`, 关DD缩放)", br["LIVE_BROAD_NO_DD"], "baseline", "diag").rsplit("|", 2)[0] + "|",
        _row("`QLIB_BROAD_INVVOL_DD` (`base_180` InvVol, DD缩放)", br["QLIB_BROAD_INVVOL_DD"], "—", "diag").rsplit("|", 2)[0] + "|",
        _row("`QLIB_BROAD_INVVOL_NO_DD` (`base_180` InvVol, 关DD缩放)", br["QLIB_BROAD_INVVOL_NO_DD"], _fp(p["broad_qlib_inv_nodd_vs_broad_live_nodd"]), "diag").rsplit("|", 2)[0] + "|",
        "",
        "## 4. Year-by-Year Fold Breakdown (Tradable Universe)",
        "",
        "| Fold | `LIVE_EXACT` (Ret / SR / DD) | `LIVE_NO_DD` (Ret / SR) | `H1_QLIB_PAPER` (Ret / SR / DD) | `H2_QLIB_MATCHED` (Ret / SR / DD) | `H2` vs `LIVE` bps/d |",
        "|---|---|---|---|---|---|",
    ]
    for f in payload["folds"]:
        le, ln, h1, h2 = f["live_exact"], f["live_no_dd"], f["h1_qlib_paper"], f["h2_qlib_matched"]
        p2 = h2.get("paired") or {}
        lines.append(
            f"| `{f['fold']}` | {le['ret']*100:+.2f}% / {le['sharpe']:.2f} / {le['dd']*100:.1f}% | "
            f"{ln['ret']*100:+.2f}% / {ln['sharpe']:.2f} | "
            f"{h1['ret']*100:+.2f}% / {h1['sharpe']:.2f} / {h1['dd']*100:.1f}% | "
            f"{h2['ret']*100:+.2f}% / {h2['sharpe']:.2f} / {h2['dd']*100:.1f}% | "
            f"{p2.get('mean_diff_bps', 0.0):+.2f} (z={p2.get('z_week', 0.0):+.2f}) |"
        )
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(REPO / "data/factor_mining"))
    ap.add_argument("--placebos", type=int, default=PLACEBO_DRAWS)
    ap.add_argument("--append-ledger", action="store_true")
    args = ap.parse_args()

    t0 = time.monotonic()
    prereg_sha = guard_prereg()
    res = run_study(Path(args.root), placebos=args.placebos)
    res["generated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    res["prereg_sha256"] = prereg_sha
    res["elapsed_sec"] = round(time.monotonic() - t0, 2)

    RESULTS_JSON.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report(res, prereg_sha, REPORT_MD)

    if args.append_ledger:
        written = append_to_ledger(res, prereg_sha)
        print("Appended ledger:", [(r.get("track"), r.get("idea_id"), r.get("K"), r.get("verdict")) for r in written])

    a = res["arms_tradable"]
    for name in ("LIVE_EXACT", "LIVE_NO_DD", "H1_QLIB_PAPER_EXACT", "H2_QLIB_MATCHED_RISK", "QLIB_MVO_NO_DD", "QLIB_INVVOL_NO_DD"):
        m = a[name]
        print(f"{name:22s}: ret={m['total_return']*100:+7.2f}% sr={m['sharpe']:+.3f} dd={m['max_drawdown']*100:6.2f}% turn={m.get('avg_turnover',0):.3f}")
    print(f"H1 verdict={res['trials']['h1_qlib_paper_vs_live']['verdict']} | H2 verdict={res['trials']['h2_qlib_matched_vs_live']['verdict']} | placebo_p={res['placebo_h2']['placebo_p']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
