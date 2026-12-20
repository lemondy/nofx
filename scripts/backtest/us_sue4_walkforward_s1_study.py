"""Pre-registered US `us_sue4` 8-Fold Multi-Year Rolling Walk-Forward S1 Study (2018-2026H1).

Bound to:
  docs/research/2026-12-18-us-sue4-walkforward-prereg.md
  PREREG_SHA256 = 5f4fa46e8a24bbffd88d1f685a38215a4af041f419fa313879f1fe92d5fa9a1f

Compares `sue4_184` (Alpha158 + ON/ID + risk4 + 4 AlphaPilot PIT SUE/PEAD features)
against `base_180` (Alpha158 + ON/ID + risk4) across 8 non-overlapping annual OOS folds
from 2018-01-02 through 2026-06-08 (~424 weekly rebalances), with 2026-06-18+ holdout
strictly sealed. All portfolio backtests run via scripts/backtest/nt_engine.py
(NautilusTrader 1.222.0 + QuantStats).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import (
    evolution_ledger,
    nas_klines,
    p0_qlib_rank_mvo_s1_study as p0,
)
from scripts.factor_mining import (
    config as fm_config,
    convex_mvo,
    data_fetch,
    panel,
    qlib_kernel,
    qlib_s1_study,
)

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-18-us-sue4-walkforward-prereg.md"
PREREG_SHA256 = "5f4fa46e8a24bbffd88d1f685a38215a4af041f419fa313879f1fe92d5fa9a1f"
RESULTS_JSON = REPO / "docs/research/2026-12-18-us-sue4-walkforward-results.json"
REPORT_MD = REPO / "docs/research/2026-12-18-us-sue4-walkforward-report.md"
LEDGER = REPO / "data/evolution/ledger.jsonl"

SEED = 20261218
PLACEBO_DRAWS = 20
HORIZON = 5
WARMUP_START = "2014-01-02"
SEALED_HOLDOUT_START = "2026-06-18"  # Zero rows >= this date ever enter training/eval/backtest

FOLDS: tuple[dict[str, str], ...] = (
    {"name": "2018", "tr_start": "2015-01-02", "tr_end": "2017-12-22", "te_start": "2018-01-02", "te_end": "2018-12-31"},
    {"name": "2019", "tr_start": "2016-01-04", "tr_end": "2018-12-21", "te_start": "2019-01-02", "te_end": "2019-12-31"},
    {"name": "2020", "tr_start": "2017-01-03", "tr_end": "2019-12-23", "te_start": "2020-01-02", "te_end": "2020-12-31"},
    {"name": "2021", "tr_start": "2018-01-02", "tr_end": "2020-12-23", "te_start": "2021-01-04", "te_end": "2021-12-31"},
    {"name": "2022", "tr_start": "2019-01-02", "tr_end": "2021-12-23", "te_start": "2022-01-03", "te_end": "2022-12-30"},
    {"name": "2023", "tr_start": "2020-01-02", "tr_end": "2022-12-22", "te_start": "2023-01-03", "te_end": "2023-12-29"},
    {"name": "2024", "tr_start": "2021-01-04", "tr_end": "2023-12-21", "te_start": "2024-01-02", "te_end": "2024-12-31"},
    {"name": "2025-2026H1", "tr_start": "2022-01-03", "tr_end": "2024-12-23", "te_start": "2025-01-02", "te_end": "2026-06-08"},
)


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _fetch_nas_us_frames(symbols: list[str], start_date: str, end_date: str) -> dict[str, pd.DataFrame]:
    """Fetch Yahoo-adjusted daily OHLCV bars from local LAN NAS MariaDB ``us_daily``."""
    cfg = nas_klines.load_config()
    cfg = nas_klines.NasMysqlConfig(
        host=cfg.host, port=cfg.port, user=cfg.user,
        password=cfg.password, database=cfg.database, timeout=60.0,
    )
    out: dict[str, pd.DataFrame] = {}
    with nas_klines.ReadOnlyMysqlClient(cfg) as cli:
        for sym in symbols:
            q_sym = data_fetch.US_YAHOO_ALIAS.get(sym, sym)
            _, rows = cli.query(
                "SELECT date, open, high, low, close, volume "
                "FROM us_daily "
                f"WHERE symbol='{q_sym}' AND date >= '{start_date}' AND date < '{end_date}' "
                "ORDER BY date ASC"
            )
            if not rows:
                continue
            valid: dict[pd.Timestamp, list[float]] = {}
            for d_s, o, h, l, c, v in rows:
                try:
                    of, hf, lf, cf, vf = float(o), float(h), float(l), float(c), float(v)
                    if not (np.isfinite(of) and np.isfinite(hf) and np.isfinite(lf) and np.isfinite(cf) and np.isfinite(vf)):
                        continue
                    if min(of, hf, lf, cf) <= 0.0 or vf <= 0.0 or hf < max(of, cf) or lf > min(of, cf):
                        continue
                    vwap = (hf + lf + cf) / 3.0
                    valid[pd.Timestamp(str(d_s)).normalize()] = [of, hf, lf, cf, vf, vwap]
                except (TypeError, ValueError):
                    continue
            if valid:
                out[sym] = pd.DataFrame.from_dict(valid, orient="index", columns=panel.FIELD_NAMES).sort_index()
    return out


def build_extended_us_panels(root: Path) -> tuple[panel.Panels, pd.DataFrame, list[str]]:
    """Build 2014-01-02 .. 2026-06-17 US panel (broad + tradable), zero sealed-holdout rows."""
    us_dir = root / "us" / "daily"
    broad_dir = root / "us_broad" / "daily"

    local_us: dict[str, pd.DataFrame] = {}
    for p in sorted(us_dir.glob("*.json")):
        df = panel._read_symbol(p)
        if not df.empty:
            local_us[p.stem] = df[df.index < pd.Timestamp(SEALED_HOLDOUT_START)]

    spy_local = local_us.pop("SPY", pd.DataFrame())
    nas_spy_map = _fetch_nas_us_frames(["SPY"], WARMUP_START, "2021-01-01")
    spy_nas = nas_spy_map.get("SPY", pd.DataFrame())
    spy_df = spy_local.combine_first(spy_nas).sort_index()
    spy_df = spy_df[(spy_df.index >= pd.Timestamp(WARMUP_START)) & (spy_df.index < pd.Timestamp(SEALED_HOLDOUT_START))]
    calendar = pd.DatetimeIndex(spy_df.index)
    calendar.name = "date"

    inv_alias = {v: k for k, v in data_fetch.US_YAHOO_ALIAS.items()}
    broad_frames: dict[str, pd.DataFrame] = {}
    for p in sorted(broad_dir.glob("*.json")):
        df = panel._read_symbol(p)
        if not df.empty:
            sym_key = inv_alias.get(p.stem, p.stem)
            broad_frames[sym_key] = df[df.index < pd.Timestamp(SEALED_HOLDOUT_START)]

    tradable_syms = sorted(s for s in local_us if s not in data_fetch.US_EXCLUDED)
    need_nas = [s for s in tradable_syms if s not in broad_frames]
    nas_trad_backfill = _fetch_nas_us_frames(need_nas, WARMUP_START, "2021-01-01")

    all_syms = sorted((set(broad_frames) | set(tradable_syms)) - set(data_fetch.US_EXCLUDED))
    merged_fields: dict[str, dict[str, pd.Series]] = {f: {} for f in panel.FIELD_NAMES}
    for s in all_syms:
        lf = local_us.get(s)
        bf = broad_frames.get(s)
        nf = nas_trad_backfill.get(s)
        for name in panel.FIELD_NAMES:
            sr = pd.Series(np.nan, index=calendar, dtype=float)
            if lf is not None and name in lf:
                sr = sr.combine_first(lf[name].reindex(calendar))
            if bf is not None and name in bf:
                sr = sr.combine_first(bf[name].reindex(calendar))
            if nf is not None and name in nf:
                sr = sr.combine_first(nf[name].reindex(calendar))
            merged_fields[name][s] = sr

    fields = {
        name: pd.DataFrame({s: merged_fields[name][s] for s in all_syms}, index=calendar, dtype=float)
        for name in panel.FIELD_NAMES
    }
    zero_vol = fields["volume"].le(0)
    if zero_vol.to_numpy().any():
        for name in panel.FIELD_NAMES:
            fields[name] = fields[name].mask(zero_vol)

    observed = fields["close"].notna()
    cfg = fm_config.MARKETS["us"]
    mask = (observed & observed.cumsum().ge(cfg["min_history"])).astype(bool)

    tradable_set = set(tradable_syms)
    tradable_mask_df = mask.copy()
    for col in all_syms:
        if col not in tradable_set:
            tradable_mask_df[col] = False
    active_tradable = [c for c in all_syms if bool(tradable_mask_df[c].any())]

    panels_obj = panel.Panels(
        fields=fields,
        mask=mask,
        benchmark_close=spy_df["close"].reindex(calendar),
        benchmark_open=spy_df["open"].reindex(calendar),
        meta={"market": "us", "symbols": len(all_syms), "start": str(calendar[0].date()), "end": str(calendar[-1].date())},
        windows=dict(cfg["windows"]),
    )
    return panels_obj, tradable_mask_df[active_tradable], active_tradable


def _compute_forward_excess_target(panels_obj: panel.Panels, h: int) -> pd.DataFrame:
    """Strictly open[t+h]/open[t+1]-1 excess over equal-weighted/benchmark return (no holdout)."""
    o = panels_obj.fields["open"].astype(np.float64)
    ret = o.shift(-(h + 1)) / o.shift(-1) - 1.0
    if panels_obj.benchmark_open is not None:
        bo = panels_obj.benchmark_open.astype(np.float64)
        bm_ret = bo.shift(-(h + 1)) / bo.shift(-1) - 1.0
        excess = ret.sub(bm_ret, axis=0)
    else:
        excess = ret.sub(ret.mean(axis=1), axis=0)
    return excess.where(panels_obj.mask)


def _run_qlib_fold(
    *,
    qlib_py: str,
    dates_str: np.ndarray,
    syms_str: np.ndarray,
    x_cube: np.ndarray,
    z_cube: np.ndarray,
    y_raw: np.ndarray,
    mask_arr: np.ndarray,
    tradable_arr: np.ndarray,
    open_arr: np.ndarray,
    feat_names: list[str],
    style_names: list[str],
    train_days: np.ndarray,
    val_days: np.ndarray,
    seed: int,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Run native pyqlib LinearModel strictly on one fold's (train_days, val_days)."""
    infer_days = np.zeros(len(dates_str), dtype=bool)
    val_idx = np.flatnonzero(val_days)
    if len(val_idx):
        infer_days[val_idx[-1]] = True

    arrays = {
        "dates": dates_str,
        "symbols": syms_str,
        "X": x_cube,
        "Z": z_cube,
        "y_raw": y_raw,
        "mask": mask_arr,
        "tradable_mask": tradable_arr,
        "open": open_arr,
    }
    meta = {
        "market": "us",
        "horizon": HORIZON,
        "score_model": "LinearModel",
        "linear_only": True,
        "seed": seed,
        "feature_names": feat_names,
        "neutralizers": style_names,
        "train_days": train_days.tolist(),
        "val_days": val_days.tolist(),
        "infer_days": infer_days.tolist(),
        "holdout_sealed": True,
        "universe_mode": "broad_to_tradable",
        "train_symbols": int(len(syms_str)),
        "eval_symbols": int(len(syms_str)),
        "tradable_subset_symbols": int(tradable_arr.any(axis=0).sum()),
        "topk": 10,
        "n_drop": 3,
        "commission": 0.0005,
        "slippage": 0.0003,
    }
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="nofx_wf_") as tmp:
        tmp_p = Path(tmp)
        npz_path = tmp_p / "in.npz"
        meta_path = tmp_p / "meta.json"
        out_path = tmp_p / "out.json"
        scores_path = tmp_p / "scores.npz"
        np.savez_compressed(npz_path, **arrays)
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        env = dict(os.environ)
        env["PYTHONPATH"] = f"{REPO}:{env.get('PYTHONPATH', '')}".rstrip(":")
        env["PYTHONHASHSEED"] = str(seed)
        cmd = [
            qlib_py, "-m", "scripts.factor_mining.qlib_worker",
            "--input", str(npz_path),
            "--meta", str(meta_path),
            "--output", str(out_path),
            "--scores-out", str(scores_path),
        ]
        proc = subprocess.run(cmd, cwd=str(REPO), env=env, capture_output=True, text=True, timeout=300)
        if proc.returncode != 0:
            raise RuntimeError(f"qlib_worker failed ({proc.returncode}): {proc.stderr[-3000:]}")
        payload = json.loads(out_path.read_text(encoding="utf-8"))
        with np.load(scores_path, allow_pickle=False) as zf:
            lm_scores = zf["LinearModel"].copy()
    lm_sum = next(m for m in payload["summary"]["models"] if m["name"] == "LinearModel")
    return lm_scores, {
        "linear_alpha": payload["summary"].get("linear_alpha"),
        "val_neutral": lm_sum.get("val_neutral"),
        "val_tradable": lm_sum.get("val_tradable"),
    }


def _strip_eq(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if k != "equity"}


def _subperiod_metrics(eq_cand: pd.Series, eq_base: pd.Series, start: str, end: str) -> dict[str, Any]:
    idx_c = pd.DatetimeIndex(eq_cand.index).tz_localize(None)
    idx_b = pd.DatetimeIndex(eq_base.index).tz_localize(None)
    sc = pd.Series(eq_cand.to_numpy(dtype=float), index=idx_c).loc[start:end]
    sb = pd.Series(eq_base.to_numpy(dtype=float), index=idx_b).loc[start:end]
    if len(sc) < 10 or len(sb) < 10:
        return {"n_days": int(min(len(sc), len(sb)))}
    rc = sc.pct_change().dropna()
    rb = sb.pct_change().dropna()
    ret_c = float(sc.iloc[-1] / sc.iloc[0] - 1.0)
    ret_b = float(sb.iloc[-1] / sb.iloc[0] - 1.0)
    sr_c = float(rc.mean() / rc.std(ddof=1) * np.sqrt(252)) if rc.std(ddof=1) > 1e-12 else 0.0
    sr_b = float(rb.mean() / rb.std(ddof=1) * np.sqrt(252)) if rb.std(ddof=1) > 1e-12 else 0.0
    dd_c = float((sc / sc.cummax() - 1.0).min())
    dd_b = float((sb / sb.cummax() - 1.0).min())
    paired = qlib_s1_study._weekly_paired_stats(sc, sb)
    return {
        "n_days": int(len(sc)),
        "base_ret": round(ret_b, 6),
        "cand_ret": round(ret_c, 6),
        "base_sharpe": round(sr_b, 4),
        "cand_sharpe": round(sr_c, 4),
        "base_dd": round(dd_b, 6),
        "cand_dd": round(dd_c, 6),
        "paired": paired,
    }


def run_walkforward(root: Path, *, placebos: int = PLACEBO_DRAWS) -> dict[str, Any]:
    qlib_py = qlib_kernel.find_qlib_python()
    if not qlib_py:
        raise RuntimeError(".venv-qlib Python interpreter not found")

    panels_obj, eval_mask_df, active_cols = build_extended_us_panels(root)
    cal = panels_obj.mask.index
    syms = panels_obj.mask.columns

    # Compute base 180 features + 4 SUE features ONCE over the full 2014-01-02..2026-06-17 panel (all strictly causal)
    base_feats = qlib_kernel.compute_alpha158_features(panels_obj.fields)
    base_feats.update(qlib_kernel.compute_overnight_intraday_features(panels_obj.fields))
    base_feats.update(
        qlib_kernel.compute_us_macro_features(
            panels_obj.fields, root, base_feats, panels_obj.benchmark_close, subset="risk4",
        )
    )
    sue_feats = qlib_kernel.compute_us_ap_events_features(panels_obj.fields, subset="us_sue4")
    cand_feats = dict(base_feats)
    cand_feats.update(sue_feats)

    styles, style_names = qlib_kernel.compute_style_exposures(panels_obj, "us", market_cap=None)
    excess_target = _compute_forward_excess_target(panels_obj, HORIZON)

    base_names = sorted(base_feats.keys())
    cand_names = sorted(cand_feats.keys())
    dates_str = np.asarray([d.strftime("%Y-%m-%d") for d in cal])
    syms_str = np.asarray([str(c) for c in syms])

    x_base = np.stack([base_feats[n].to_numpy(dtype=np.float32) for n in base_names], axis=2)
    x_cand = np.stack([cand_feats[n].to_numpy(dtype=np.float32) for n in cand_names], axis=2)
    z_cube = np.stack([styles[n].to_numpy(dtype=np.float32) for n in style_names], axis=2)
    y_raw = excess_target.to_numpy(dtype=np.float32)
    mask_arr = panels_obj.mask.to_numpy(dtype=bool)
    full_trad_df = pd.DataFrame(False, index=cal, columns=syms)
    full_trad_df[active_cols] = eval_mask_df[active_cols]
    trad_arr = full_trad_df.to_numpy(dtype=bool)
    open_arr = panels_obj.fields["open"].to_numpy(dtype=np.float32)

    base_oos = pd.DataFrame(np.nan, index=cal, columns=syms, dtype=float)
    cand_oos = pd.DataFrame(np.nan, index=cal, columns=syms, dtype=float)
    fold_summaries: list[dict[str, Any]] = []

    for f_idx, fold in enumerate(FOLDS):
        tr_m = np.asarray((cal >= pd.Timestamp(fold["tr_start"])) & (cal <= pd.Timestamp(fold["tr_end"])), dtype=bool)
        te_m = np.asarray((cal >= pd.Timestamp(fold["te_start"])) & (cal <= pd.Timestamp(fold["te_end"])), dtype=bool)

        # Slice strictly up to te_end + HORIZON + 1 so qlib_worker never sees future folds!
        te_pos = np.flatnonzero(te_m)
        tr_pos = np.flatnonzero(tr_m)
        s0 = int(tr_pos[0])
        s1 = int(te_pos[-1]) + 1

        b_arr, b_sum = _run_qlib_fold(
            qlib_py=qlib_py,
            dates_str=dates_str[s0:s1], syms_str=syms_str,
            x_cube=x_base[s0:s1], z_cube=z_cube[s0:s1],
            y_raw=y_raw[s0:s1], mask_arr=mask_arr[s0:s1],
            tradable_arr=trad_arr[s0:s1], open_arr=open_arr[s0:s1],
            feat_names=base_names, style_names=style_names,
            train_days=tr_m[s0:s1], val_days=te_m[s0:s1],
            seed=SEED + f_idx,
        )
        c_arr, c_sum = _run_qlib_fold(
            qlib_py=qlib_py,
            dates_str=dates_str[s0:s1], syms_str=syms_str,
            x_cube=x_cand[s0:s1], z_cube=z_cube[s0:s1],
            y_raw=y_raw[s0:s1], mask_arr=mask_arr[s0:s1],
            tradable_arr=trad_arr[s0:s1], open_arr=open_arr[s0:s1],
            feat_names=cand_names, style_names=style_names,
            train_days=tr_m[s0:s1], val_days=te_m[s0:s1],
            seed=SEED + f_idx,
        )
        rel_te = te_m[s0:s1]
        base_oos.iloc[te_pos] = b_arr[rel_te]
        cand_oos.iloc[te_pos] = c_arr[rel_te]

        b_ic = float((b_sum.get("val_neutral") or {}).get("rank_ic") or 0.0)
        c_ic = float((c_sum.get("val_neutral") or {}).get("rank_ic") or 0.0)
        b_tic = float((b_sum.get("val_tradable") or {}).get("rank_ic") or 0.0)
        c_tic = float((c_sum.get("val_tradable") or {}).get("rank_ic") or 0.0)
        fold_summaries.append({
            "fold": fold["name"],
            "train": [fold["tr_start"], fold["tr_end"]],
            "test": [fold["te_start"], fold["te_end"]],
            "test_days": int(te_m.sum()),
            "base_alpha": b_sum.get("linear_alpha"),
            "cand_alpha": c_sum.get("linear_alpha"),
            "base_broad_ic": round(b_ic, 5),
            "cand_broad_ic": round(c_ic, 5),
            "broad_ic_diff": round(c_ic - b_ic, 5),
            "base_trad_ic": round(b_tic, 5),
            "cand_trad_ic": round(c_tic, 5),
        })
        print(
            f"[Fold {fold['name']:11s}] broad_ic {b_ic:+.4f} -> {c_ic:+.4f} ({c_ic-b_ic:+.4f}) | "
            f"trad_ic {b_tic:+.4f} -> {c_tic:+.4f}",
            flush=True,
        )

    # Full stitched OOS NautilusTrader MVO + InvVol backtest (2018-01-02 .. 2026-06-08)
    oos_mask = (cal >= pd.Timestamp("2018-01-02")) & (cal <= pd.Timestamp("2026-06-08"))
    oos_dates = cal[oos_mask]
    oos_start_pos = int(np.flatnonzero(oos_mask)[0])
    oos_end_pos = int(np.flatnonzero(oos_mask)[-1])
    bt_end_pos = min(len(cal) - 1, oos_end_pos + HORIZON + 1)
    bt_dates = cal[oos_start_pos : bt_end_pos + 1]
    rebal_dates = oos_dates[::HORIZON]

    setup = {
        "market": "us",
        "horizon": HORIZON,
        "periods_per_year": 252,
        "panels": panels_obj,
        "eval_mask_df": eval_mask_df,
        "active_cols": active_cols,
        "risk_overlay": p0.nt_engine.PortfolioRiskOverlay(
            long_stop_pct=0.0, short_stop_pct=0.20,
            vol_adaptive_stop=False, rolling_exit=False, drawdown_scale=False,
        ),
        "carry": None,
        "min_names": 4,
        "baseline_ver": "qlib-us-wf-2018-2026h1-onid-risk4-mvo",
    }

    close_sub = panels_obj.fields["close"][active_cols].astype(float)
    vol30_df, beta60_df, bm_vol_sr = convex_mvo.compute_causal_style_inputs(close_sub, panels_obj.benchmark_close)

    frames: dict[str, pd.DataFrame] = {}
    for sym in active_cols:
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

    base_sc_tr = base_oos[active_cols]
    cand_sc_tr = cand_oos[active_cols]

    base_mvo_tgt, _ = p0._build_mvo_targets(
        market="us", panels_obj=panels_obj, scores_df=base_sc_tr,
        eval_mask_df=eval_mask_df, vol30_df=vol30_df, beta60_df=beta60_df,
        bm_vol_sr=bm_vol_sr, rebal_dates=rebal_dates, min_names=setup["min_names"],
    )
    cand_mvo_tgt, _ = p0._build_mvo_targets(
        market="us", panels_obj=panels_obj, scores_df=cand_sc_tr,
        eval_mask_df=eval_mask_df, vol30_df=vol30_df, beta60_df=beta60_df,
        bm_vol_sr=bm_vol_sr, rebal_dates=rebal_dates, min_names=setup["min_names"],
    )
    base_inv_tgt = p0._build_equity_stateless_invvol(base_sc_tr, eval_mask_df, vol30_df, rebal_dates, setup["min_names"])
    cand_inv_tgt = p0._build_equity_stateless_invvol(cand_sc_tr, eval_mask_df, vol30_df, rebal_dates, setup["min_names"])

    base_mvo_nt = p0._run_nt(setup=setup, frames=frames, targets=base_mvo_tgt, val_dates=oos_dates)
    cand_mvo_nt = p0._run_nt(setup=setup, frames=frames, targets=cand_mvo_tgt, val_dates=oos_dates)
    base_inv_nt = p0._run_nt(setup=setup, frames=frames, targets=base_inv_tgt, val_dates=oos_dates)
    cand_inv_nt = p0._run_nt(setup=setup, frames=frames, targets=cand_inv_tgt, val_dates=oos_dates)

    paired_mvo = qlib_s1_study._weekly_paired_stats(cand_mvo_nt["equity"], base_mvo_nt["equity"])
    paired_inv = qlib_s1_study._weekly_paired_stats(cand_inv_nt["equity"], base_inv_nt["equity"])

    # Attach per-fold MVO metrics onto fold_summaries
    for fs in fold_summaries:
        fm = _subperiod_metrics(cand_mvo_nt["equity"], base_mvo_nt["equity"], fs["test"][0], fs["test"][1])
        fs["mvo"] = fm

    subperiods = {
        "pre_2022_2018_2021": _subperiod_metrics(cand_mvo_nt["equity"], base_mvo_nt["equity"], "2018-01-02", "2021-12-31"),
        "post_2022_2022_2026h1": _subperiod_metrics(cand_mvo_nt["equity"], base_mvo_nt["equity"], "2022-01-03", "2026-06-08"),
    }

    # 20 matched random-score MVO placebo draws over full 8.5y OOS
    placebo_sharpes: list[float] = []
    for idx in range(placebos):
        rng = np.random.default_rng(SEED + 300 + idx)
        rnd_sc = p0._random_scores_df(base_sc_tr, rng)
        p_tgt, _ = p0._build_mvo_targets(
            market="us", panels_obj=panels_obj, scores_df=rnd_sc,
            eval_mask_df=eval_mask_df, vol30_df=vol30_df, beta60_df=beta60_df,
            bm_vol_sr=bm_vol_sr, rebal_dates=rebal_dates, min_names=setup["min_names"],
        )
        p_nt = p0._run_nt(setup=setup, frames=frames, targets=p_tgt, val_dates=oos_dates)
        placebo_sharpes.append(float(p_nt["sharpe"]))
    placebo_p = (
        float(sum(1 for s in placebo_sharpes if s >= float(cand_mvo_nt["sharpe"])) + 1) / (len(placebo_sharpes) + 1)
        if placebo_sharpes else None
    )

    # Frozen decision rule evaluation
    mean_base_broad_ic = float(np.mean([f["base_broad_ic"] for f in fold_summaries]))
    mean_cand_broad_ic = float(np.mean([f["cand_broad_ic"] for f in fold_summaries]))
    mean_base_trad_ic = float(np.mean([f["base_trad_ic"] for f in fold_summaries]))
    mean_cand_trad_ic = float(np.mean([f["cand_trad_ic"] for f in fold_summaries]))
    folds_ic_improved = sum(1 for f in fold_summaries if f["cand_broad_ic"] > f["base_broad_ic"])
    folds_mvo_pos_diff = sum(
        1 for f in fold_summaries
        if (f.get("mvo", {}).get("paired") or {}).get("mean_diff_bps") is not None
        and float(f["mvo"]["paired"]["mean_diff_bps"]) > 0.0
    )

    ic_ok = mean_cand_broad_ic > mean_base_broad_ic and mean_cand_broad_ic > 0.0 and mean_cand_trad_ic > 0.0
    sr_ok = float(cand_mvo_nt["sharpe"]) > float(base_mvo_nt["sharpe"])
    dd_ok = abs(float(cand_mvo_nt["max_drawdown"])) <= abs(float(base_mvo_nt["max_drawdown"])) + 0.03
    delta_bps = paired_mvo.get("mean_diff_bps")
    z_week = paired_mvo.get("z_week")
    z_ok = delta_bps is not None and float(delta_bps) > 0.0 and z_week is not None and float(z_week) >= 1.65
    p_ok = placebo_p is None or placebo_p <= 0.10
    cons_ok = folds_ic_improved >= 5 and folds_mvo_pos_diff >= 5

    if ic_ok and sr_ok and dd_ok and z_ok and p_ok and cons_ok:
        verdict = "screen_pass"
    elif delta_bps is not None and float(delta_bps) > 0.0 and (sr_ok or ic_ok):
        verdict = "partial"
    else:
        verdict = "fail"

    return {
        "track": "fq_us",
        "idea_id": "qlib-us-sue4-walkforward-2018-2026h1-v1",
        "baseline_version": setup["baseline_ver"],
        "oos_window": [str(oos_dates[0].date()), str(oos_dates[-1].date())],
        "oos_days": int(len(oos_dates)),
        "rebalances": int(len(rebal_dates)),
        "base_feature_count": len(base_names),
        "cand_feature_count": len(cand_names),
        "mean_ic": {
            "base_broad": round(mean_base_broad_ic, 5),
            "cand_broad": round(mean_cand_broad_ic, 5),
            "base_tradable": round(mean_base_trad_ic, 5),
            "cand_tradable": round(mean_cand_trad_ic, 5),
        },
        "consistency": {
            "folds_ic_improved": folds_ic_improved,
            "folds_mvo_pos_diff": folds_mvo_pos_diff,
            "total_folds": len(fold_summaries),
        },
        "base_mvo_nt": _strip_eq(base_mvo_nt),
        "cand_mvo_nt": _strip_eq(cand_mvo_nt),
        "paired_mvo": paired_mvo,
        "base_invvol_nt": _strip_eq(base_inv_nt),
        "cand_invvol_nt": _strip_eq(cand_inv_nt),
        "paired_invvol": paired_inv,
        "placebo": {
            "draws": placebos,
            "median_sharpe": round(float(np.median(placebo_sharpes)), 4) if placebo_sharpes else None,
            "p90_sharpe": round(float(np.quantile(placebo_sharpes, 0.90)), 4) if placebo_sharpes else None,
            "placebo_p": round(placebo_p, 4) if placebo_p is not None else None,
        },
        "subperiods": subperiods,
        "folds": fold_summaries,
        "gates": {
            "ic_ok": ic_ok,
            "sr_ok": sr_ok,
            "dd_ok": dd_ok,
            "z_ok": z_ok,
            "p_ok": p_ok,
            "cons_ok": cons_ok,
        },
        "verdict": verdict,
    }


def append_to_ledger(payload: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> dict[str, Any] | None:
    dedupe_key = f"fq_us:{payload['idea_id']}:{prereg_sha[:12]}"
    bm, cm = payload["base_mvo_nt"], payload["cand_mvo_nt"]
    paired = payload["paired_mvo"]

    def _build(_k: int, previous: list[dict[str, Any]]) -> dict[str, Any]:
        if any(row.get("dedupe_key") == dedupe_key for row in previous):
            raise RuntimeError(f"duplicate:{dedupe_key}")
        return {
            "stage": "S1",
            "change_type": "A",
            "idea_id": payload["idea_id"],
            "baseline_version": payload["baseline_version"],
            "verdict": payload["verdict"],
            "dedupe_key": dedupe_key,
            "prereg": str(PREREG.relative_to(REPO)),
            "prereg_sha256": prereg_sha,
            "report": str(REPORT_MD.relative_to(REPO)),
            "metrics": {
                "oos_window": payload["oos_window"],
                "mean_base_broad_ic": payload["mean_ic"]["base_broad"],
                "mean_cand_broad_ic": payload["mean_ic"]["cand_broad"],
                "mean_cand_tradable_ic": payload["mean_ic"]["cand_tradable"],
                "base_mvo_sharpe": round(float(bm["sharpe"]), 4),
                "cand_mvo_sharpe": round(float(cm["sharpe"]), 4),
                "base_mvo_total_return": round(float(bm["total_return"]), 6),
                "cand_mvo_total_return": round(float(cm["total_return"]), 6),
                "cand_mvo_max_drawdown": round(float(cm["max_drawdown"]), 6),
                "paired_mean_diff_bps": paired.get("mean_diff_bps"),
                "paired_z_week": paired.get("z_week"),
                "placebo_p": payload["placebo"]["placebo_p"],
                "folds_ic_improved": payload["consistency"]["folds_ic_improved"],
                "folds_mvo_pos_diff": payload["consistency"]["folds_mvo_pos_diff"],
            },
        }

    try:
        return evolution_ledger.append_event(ledger_path, "fq_us", _build)
    except RuntimeError as exc:
        if str(exc).startswith("duplicate:"):
            return None
        raise


def write_report(payload: dict[str, Any], prereg_sha: str, path: Path) -> None:
    bm, cm = payload["base_mvo_nt"], payload["cand_mvo_nt"]
    bi, ci = payload["base_invvol_nt"], payload["cand_invvol_nt"]
    pm, pi = payload["paired_mvo"], payload["paired_invvol"]
    mi = payload["mean_ic"]
    cs = payload["consistency"]
    pl = payload["placebo"]
    g = payload["gates"]

    lines = [
        "# US `us_sue4` 8-Fold Rolling Walk-Forward S1 Report (2018–2026H1)",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-18-us-sue4-walkforward-prereg.md` (`SHA-256: {prereg_sha}`)",
        f"- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader 1.222.0 + QuantStats, `SEED = {SEED}`, `PLACEBO_DRAWS = {pl['draws']}`, `holdout 2026-06-18+` **SEALED**)",
        f"- **Stitched OOS Window**: `{payload['oos_window'][0]}` -> `{payload['oos_window'][1]}` ({payload['oos_days']} trading days, {payload['rebalances']} 5-day rebalances)",
        f"- **Verdict**: **`{payload['verdict']}`** (gates: `{g}`)",
        "",
        "## 1. Stitched 8.5-Year OOS Summary",
        "",
        "| Portfolio | Variant | Mean Broad IC | Mean Trad IC | Total Return | Sharpe | MaxDD | Paired bps/d (z_w) | Placebo p |",
        "|---|---|---:|---:|---:|---:|---:|---|---:|",
        f"| **MVO (Primary)** | `base_180` | {mi['base_broad']:+.5f} | {mi['base_tradable']:+.5f} | {bm['total_return']*100:+.2f}% | {bm['sharpe']:.3f} | {bm['max_drawdown']*100:.2f}% | baseline | — |",
        f"| **MVO (Primary)** | **`sue4_184`** | **{mi['cand_broad']:+.5f}** | **{mi['cand_tradable']:+.5f}** | **{cm['total_return']*100:+.2f}%** | **{cm['sharpe']:.3f}** | **{cm['max_drawdown']*100:.2f}%** | **{pm.get('mean_diff_bps'):+.2f} (z={pm.get('z_week'):+.2f})** | **{pl['placebo_p']:.4f}** |",
        f"| InvVol (Diag) | `base_180` | — | — | {bi['total_return']*100:+.2f}% | {bi['sharpe']:.3f} | {bi['max_drawdown']*100:.2f}% | baseline | — |",
        f"| InvVol (Diag) | `sue4_184` | — | — | {ci['total_return']*100:+.2f}% | {ci['sharpe']:.3f} | {ci['max_drawdown']*100:.2f}% | {pi.get('mean_diff_bps'):+.2f} (z={pi.get('z_week'):+.2f}) | — |",
        "",
        f"- **Cross-Regime Consistency**: Broad RankIC improved in **{cs['folds_ic_improved']}/{cs['total_folds']}** folds; MVO paired excess return positive in **{cs['folds_mvo_pos_diff']}/{cs['total_folds']}** folds.",
        "",
        "## 2. Sub-Period Breakdown (MVO)",
        "",
        "| Sub-Period | Base Ret / SR / DD | SUE4 Ret / SR / DD | Paired bps/d (z_w) |",
        "|---|---|---|---|",
    ]
    for sp_name, sp in payload["subperiods"].items():
        p_sp = sp.get("paired") or {}
        lines.append(
            f"| `{sp_name}` | {sp['base_ret']*100:+.2f}% / {sp['base_sharpe']:.3f} / {sp['base_dd']*100:.2f}% | "
            f"{sp['cand_ret']*100:+.2f}% / {sp['cand_sharpe']:.3f} / {sp['cand_dd']*100:.2f}% | "
            f"{p_sp.get('mean_diff_bps', 0.0):+.2f} (z={p_sp.get('z_week', 0.0):+.2f}) |"
        )

    lines.extend([
        "",
        "## 3. Year-by-Year Fold Breakdown",
        "",
        "| Fold | Test Window | Base -> Cand Broad IC | Base -> Cand Trad IC | Base -> Cand MVO Ret | Base -> Cand MVO SR | Paired bps/d (z_w) |",
        "|---|---|---|---|---|---|---|",
    ])
    for f in payload["folds"]:
        fm = f.get("mvo") or {}
        pf = fm.get("paired") or {}
        lines.append(
            f"| `{f['fold']}` | `{f['test'][0]}..{f['test'][1]}` | "
            f"{f['base_broad_ic']:+.4f} -> {f['cand_broad_ic']:+.4f} | "
            f"{f['base_trad_ic']:+.4f} -> {f['cand_trad_ic']:+.4f} | "
            f"{fm.get('base_ret', 0.0)*100:+.2f}% -> {fm.get('cand_ret', 0.0)*100:+.2f}% | "
            f"{fm.get('base_sharpe', 0.0):.3f} -> {fm.get('cand_sharpe', 0.0):.3f} | "
            f"{pf.get('mean_diff_bps', 0.0):+.2f} (z={pf.get('z_week', 0.0):+.2f}) |"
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
    res = run_walkforward(Path(args.root), placebos=args.placebos)
    res["generated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    res["prereg_sha256"] = prereg_sha
    res["elapsed_sec"] = round(time.monotonic() - t0, 2)

    RESULTS_JSON.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report(res, prereg_sha, REPORT_MD)

    if args.append_ledger:
        rec = append_to_ledger(res, prereg_sha)
        if rec:
            print("Appended ledger:", (rec.get("track"), rec.get("idea_id"), rec.get("K"), rec.get("verdict")))

    bm, cm, pm = res["base_mvo_nt"], res["cand_mvo_nt"], res["paired_mvo"]
    print(
        f"\nFINAL [{res['verdict']}]: broad_ic={res['mean_ic']['base_broad']:+.5f}->{res['mean_ic']['cand_broad']:+.5f} "
        f"mvo_ret={bm['total_return']*100:+.2f}%->{cm['total_return']*100:+.2f}% "
        f"mvo_sr={bm['sharpe']:.3f}->{cm['sharpe']:.3f} dd={bm['max_drawdown']*100:.2f}%->{cm['max_drawdown']*100:.2f}% "
        f"paired={pm.get('mean_diff_bps'):+.2f}bps/d z={pm.get('z_week'):+.2f} "
        f"placebo_p={res['placebo']['placebo_p']:.4f} "
        f"folds_ic={res['consistency']['folds_ic_improved']}/8 folds_mvo={res['consistency']['folds_mvo_pos_diff']}/8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
