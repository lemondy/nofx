"""Pre-registered S1 study for Long/Short Candidate Selection & Construction Upgrades.

Strictly bound to:
  docs/research/2026-12-08-ls-selection-upgrade-prereg.md
  PREREG_SHA256 = acd5672bf6a0a3b44342fd4a45ad50602ed430c467d6477611774124459ec6f0

Hypotheses:
  H1 (fq_us K=22, fq_hk K=4): Stateful TopkDropout invvol vs stateless Top/Bottom 20% invvol
  H2 (fq_us K=23): Asymmetric L/S stops (0% long / 20% short) vs symmetric 20%/20% (same entries)
  H3 (fq_crypto K=26): Short-leg exclusion sequential backfill (pct <= 0.35) vs no-backfill

All backtests execute exclusively via scripts/backtest/nt_engine.py (NautilusTrader + QuantStats).
evaluate.py remains frozen and read-only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import tempfile
import time
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import (
    evolution_ledger,
    fq_crypto_squeeze_cooldown_study as squeeze,
    fq_crypto_yaml_s1_study as yaml_study,
    ltw_crypto_study as ltw,
    nt_engine,
)
from scripts.factor_mining import ensemble, panel, qlib_kernel, qlib_s1_study, quant_targets

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-08-ls-selection-upgrade-prereg.md"
PREREG_SHA256 = "acd5672bf6a0a3b44342fd4a45ad50602ed430c467d6477611774124459ec6f0"
LEDGER = REPO / "data/evolution/ledger.jsonl"

SEED = 20261208
INITIAL_CAPITAL = 100_000.0
COMMISSION = 0.0005
SLIPPAGE = 0.0003
PLACEBO_DRAWS = 20
VOL_WINDOW = 30
CRYPTO_VAL_RANGE = ("2025-06-07", "2026-06-01")
CRYPTO_HO_RANGE = ("2026-06-07", "2026-12-03")
CRYPTO_HORIZON = 3
CRYPTO_MIN_LISTING_DAYS = 90
CRYPTO_RET7_Q = 0.90
CRYPTO_BACKFILL_PCT_FLOOR = 0.35


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _effective_cap(leg_n: int, gross: float = 0.50, base_cap: float = 0.10) -> float:
    if leg_n > 0 and leg_n * base_cap < gross:
        return min(0.25, round(gross / leg_n, 6))
    return base_cap


def _invvol_leg_weights(
    syms: list[str],
    vol_row: pd.Series,
    *,
    gross: float = 0.50,
    cap: float = 0.10,
) -> dict[str, float]:
    if not syms or gross <= 0:
        return {}
    raw_vols = {s: float(vol_row[s]) if (s in vol_row.index and np.isfinite(vol_row[s]) and float(vol_row[s]) > 0) else None for s in syms}
    valid = [v for v in raw_vols.values() if v is not None]
    if valid:
        med = float(np.median(valid))
        filled = pd.Series({s: (v if v is not None else med) for s, v in raw_vols.items()}, dtype=float)
        w = quant_targets._capped_invvol(filled, gross, cap).to_dict()
        return {str(s): round(float(v), 6) for s, v in w.items() if round(float(v), 6) != 0.0}
    per = min(cap, gross / len(syms))
    return {str(s): round(float(per), 6) for s in syms}


def _compute_turnover(targets: pd.DataFrame) -> float:
    if targets.empty or len(targets) < 2:
        return 0.0
    diffs = targets.diff().abs().iloc[1:].sum(axis=1) * 0.5
    return float(diffs.mean())


def build_stateless_invvol_targets(
    scores_df: pd.DataFrame,
    mask_df: pd.DataFrame,
    vol30_df: pd.DataFrame,
    rebal_dates: pd.DatetimeIndex,
    *,
    quantile: float = 0.20,
    max_topk: int = 10,
    min_names: int = 4,
) -> pd.DataFrame:
    """Stateless top/bottom quantile with 30d invvol weighting (matching pipeline_lifecycle)."""
    weights = pd.DataFrame(0.0, index=rebal_dates, columns=scores_df.columns, dtype=float)
    for d in rebal_dates:
        row_s = scores_df.loc[d]
        row_m = mask_df.loc[d]
        avail = row_s[row_m & np.isfinite(row_s)]
        if len(avail) < min_names:
            continue
        ordered = sorted(avail.index.tolist(), key=lambda s: (float(avail[s]), str(s)))
        n_total = len(ordered)
        leg_n = max(1, min(max_topk, int(math.floor(n_total * quantile)) or 1))
        if leg_n * 2 > n_total:
            leg_n = n_total // 2
        shorts = ordered[:leg_n]
        longs = list(reversed(ordered[-leg_n:]))
        cap = _effective_cap(leg_n, 0.50, 0.10)
        vol_row = vol30_df.loc[d]
        for s, w in _invvol_leg_weights(longs, vol_row, gross=0.50, cap=cap).items():
            weights.at[d, s] = w
        for s, w in _invvol_leg_weights(shorts, vol_row, gross=0.50, cap=cap).items():
            weights.at[d, s] = -w
    return weights


def build_stateful_topk_dropout_invvol_targets(
    scores_df: pd.DataFrame,
    mask_df: pd.DataFrame,
    vol30_df: pd.DataFrame,
    rebal_dates: pd.DatetimeIndex,
    *,
    topk: int = 10,
    n_drop: int = 3,
    min_names: int = 4,
    rng: np.random.Generator | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Stateful TopkDropout selection with 30d invvol weighting (+ optional matched random replacement)."""
    weights = pd.DataFrame(0.0, index=rebal_dates, columns=scores_df.columns, dtype=float)
    held_long: list[str] = []
    held_short: list[str] = []
    replacements_long = 0
    replacements_short = 0

    for d in rebal_dates:
        row_s = scores_df.loc[d]
        row_m = mask_df.loc[d]
        avail_desc = row_s[row_m & np.isfinite(row_s)].sort_values(ascending=False)
        n_avail = len(avail_desc)
        if n_avail < min_names:
            continue
        k_side = max(1, min(int(topk), n_avail // 2))
        drop_k = max(1, min(int(n_drop), k_side))

        cur_long = sorted([s for s in held_long if s in avail_desc.index], key=lambda s: float(avail_desc[s]), reverse=True)
        non_long = [s for s in avail_desc.index if s not in set(cur_long)]
        if not cur_long:
            next_long = list(avail_desc.index[:k_side])
        else:
            keep_l = cur_long[: max(0, len(cur_long) - drop_k)]
            drop_pool_l = cur_long[len(keep_l) :]
            need_l = max(0, k_side - len(keep_l))
            if rng is None:
                cands_l = sorted(drop_pool_l + non_long[: need_l + drop_k], key=lambda s: float(avail_desc[s]), reverse=True)
                next_long = (keep_l + cands_l)[:k_side]
            else:
                # Matched replacement count: pick exact same number of newly added seats randomly from non_long
                cands_true = sorted(drop_pool_l + non_long[: need_l + drop_k], key=lambda s: float(avail_desc[s]), reverse=True)
                true_next = (keep_l + cands_true)[:k_side]
                kept_from_cur = [s for s in true_next if s in set(cur_long)]
                n_new = k_side - len(kept_from_cur)
                if n_new > 0 and non_long:
                    pick_n = min(n_new, len(non_long))
                    chosen = [non_long[int(i)] for i in rng.choice(len(non_long), size=pick_n, replace=False)]
                    next_long = kept_from_cur + chosen
                else:
                    next_long = kept_from_cur
            replacements_long += len(set(next_long) - set(cur_long))

        avail_asc = avail_desc.sort_values(ascending=True)
        long_set = set(next_long)
        cur_short = sorted([s for s in held_short if s in avail_asc.index and s not in long_set], key=lambda s: float(avail_asc[s]))
        non_short = [s for s in avail_asc.index if s not in set(cur_short) and s not in long_set]
        if not cur_short:
            next_short = list(non_short[:k_side])
        else:
            keep_s = cur_short[: max(0, len(cur_short) - drop_k)]
            drop_pool_s = cur_short[len(keep_s) :]
            need_s = max(0, k_side - len(keep_s))
            if rng is None:
                cands_s = sorted(drop_pool_s + non_short[: need_s + drop_k], key=lambda s: float(avail_asc[s]))
                next_short = (keep_s + cands_s)[:k_side]
            else:
                cands_true_s = sorted(drop_pool_s + non_short[: need_s + drop_k], key=lambda s: float(avail_asc[s]))
                true_next_s = (keep_s + cands_true_s)[:k_side]
                kept_from_cur_s = [s for s in true_next_s if s in set(cur_short)]
                n_new_s = k_side - len(kept_from_cur_s)
                if n_new_s > 0 and non_short:
                    pick_n_s = min(n_new_s, len(non_short))
                    chosen_s = [non_short[int(i)] for i in rng.choice(len(non_short), size=pick_n_s, replace=False)]
                    next_short = kept_from_cur_s + chosen_s
                else:
                    next_short = kept_from_cur_s
            replacements_short += len(set(next_short) - set(cur_short))

        held_long, held_short = next_long, next_short
        cap = _effective_cap(k_side, 0.50, 0.10)
        vol_row = vol30_df.loc[d]
        for s, w in _invvol_leg_weights(next_long, vol_row, gross=0.50, cap=cap).items():
            weights.at[d, s] = w
        for s, w in _invvol_leg_weights(next_short, vol_row, gross=0.50, cap=cap).items():
            weights.at[d, s] = -w

    return weights, {"replacements_long": replacements_long, "replacements_short": replacements_short}


def _run_equity_nt(
    frames: dict[str, pd.DataFrame],
    targets: pd.DataFrame,
    *,
    risk_overlay: nt_engine.PortfolioRiskOverlay | None = None,
) -> dict[str, Any]:
    tz_targets = targets.copy()
    tz_targets.index = pd.DatetimeIndex(tz_targets.index).tz_localize("UTC") if pd.DatetimeIndex(tz_targets.index).tz is None else pd.DatetimeIndex(tz_targets.index)
    active = [c for c in tz_targets.columns if c in frames and (tz_targets[c].abs() > 0).any()]
    if not active:
        raise ValueError("No active target symbols in equity NT run")
    sub_frames = {s: frames[s] for s in active}
    bt = nt_engine.run_portfolio(
        sub_frames,
        tz_targets[active],
        market="equity",
        bar_interval="1d",
        initial_capital=INITIAL_CAPITAL,
        execution="next_open",
        commission=COMMISSION,
        slippage=SLIPPAGE,
        leverage=1.0,
        risk_overlay=risk_overlay,
        periods_per_year=252,
    )
    m = bt["metrics"]
    return {
        "total_return": round(float(m.get("total_return", 0.0)), 6),
        "annual_return": round(float(m.get("annual_return", 0.0)), 6),
        "sharpe": round(float(m.get("sharpe", 0.0)), 4),
        "calmar": round(float(m.get("calmar", 0.0)), 4),
        "max_drawdown": round(float(m.get("max_drawdown", 0.0)), 6),
        "fills": int(m.get("fills", 0)),
        "avg_turnover": round(_compute_turnover(targets), 6),
        "equity": bt["equity"],
    }


def _classify_verdict(
    *,
    paired: dict[str, Any],
    cand_m: dict[str, Any],
    base_m: dict[str, Any],
    placebo_p: float | None = None,
    ho_delta_bps: float | None = None,
) -> str:
    delta = paired.get("mean_diff_bps")
    z_week = paired.get("z_week")
    cand_sr = float(cand_m["sharpe"])
    base_sr = float(base_m["sharpe"])
    cand_dd = abs(float(cand_m["max_drawdown"]))
    base_dd = abs(float(base_m["max_drawdown"]))

    if delta is None or float(delta) <= 0.0 or cand_sr <= base_sr:
        return "fail"
    if ho_delta_bps is not None and float(ho_delta_bps) < 0.0:
        return "fail"
    dd_ok = cand_dd <= 0.25 or cand_dd <= base_dd
    z_ok = z_week is not None and float(z_week) >= 1.65
    placebo_ok = True if placebo_p is None else (placebo_p <= 0.10)
    if z_ok and dd_ok and placebo_ok:
        return "screen_pass"
    return "partial"


def run_h1_and_h2(root: Path, *, placebos: int = PLACEBO_DRAWS) -> dict[str, Any]:
    out: dict[str, Any] = {}
    configs = [
        ("us", 5, 10, 3),
        ("hk", 20, 3, 1),
    ]
    for market, h, topk, n_drop in configs:
        if market == "us":
            panels, tradable_mask, _, _, _ = qlib_kernel._build_us_broad_transfer_panels(root)
            eval_mask_df = pd.DataFrame(tradable_mask, index=panels.mask.index, columns=panels.mask.columns)
            active_cols = [c for c in eval_mask_df.columns if bool(eval_mask_df[c].any())]
        else:
            panels = panel.load_panels("hk", root)
            tradable_arr, _ = qlib_kernel._hk_tradable_mask(panels)
            eval_mask_df = pd.DataFrame(tradable_arr, index=panels.mask.index, columns=panels.mask.columns)
            active_cols = [c for c in eval_mask_df.columns if bool(eval_mask_df[c].any())]

        splits = panel.make_splits(panels.mask.index, h, panels.windows)
        val_mask = splits["val"].to_numpy(dtype=bool)
        val_dates = panels.mask.index[val_mask]
        val_start = int(np.flatnonzero(val_mask)[0])
        val_end = int(np.flatnonzero(val_mask)[-1])
        bt_end = min(len(panels.mask.index) - 1, val_end + h + 1)
        bt_dates = panels.mask.index[val_start : bt_end + 1]
        rebal_dates = val_dates[::h]

        with tempfile.TemporaryDirectory(prefix=f"nofx_ls_{market}_") as tmpdir:
            npz_path = Path(tmpdir) / f"{market}_scores.npz"
            qlib_kernel.run_qlib_market(
                market,
                root=root,
                horizon=h,
                include_fundamentals=False,
                score_model="LinearModel",
                seed=SEED,
                save_outputs=False,
                scores_out_npz=npz_path,
            )
            with np.load(npz_path, allow_pickle=False) as zf:
                lm_arr = zf["LinearModel"]

        scores_df = pd.DataFrame(lm_arr, index=panels.mask.index, columns=panels.mask.columns)[active_cols]
        eval_mask_sub = eval_mask_df[active_cols]
        close_df = panels.fields["close"][active_cols].astype(float)
        vol30_df = close_df.pct_change(fill_method=None).rolling(VOL_WINDOW, min_periods=VOL_WINDOW).std(ddof=1)

        frames: dict[str, pd.DataFrame] = {}
        for sym in active_cols:
            sub = pd.DataFrame(
                {
                    "open": panels.fields["open"][sym].reindex(bt_dates),
                    "high": panels.fields["high"][sym].reindex(bt_dates),
                    "low": panels.fields["low"][sym].reindex(bt_dates),
                    "close": panels.fields["close"][sym].reindex(bt_dates),
                    "volume": panels.fields["volume"][sym].reindex(bt_dates),
                },
                index=bt_dates,
            ).dropna()
            if len(sub) >= 10:
                sub.index = pd.DatetimeIndex(sub.index).tz_localize("UTC")
                frames[sym] = sub.astype(float)

        base_targets = build_stateless_invvol_targets(
            scores_df, eval_mask_sub, vol30_df, rebal_dates, quantile=0.20, max_topk=10, min_names=4
        )
        cand_targets, cand_diag = build_stateful_topk_dropout_invvol_targets(
            scores_df, eval_mask_sub, vol30_df, rebal_dates, topk=topk, n_drop=n_drop, min_names=4
        )

        base_res = _run_equity_nt(frames, base_targets)
        cand_res = _run_equity_nt(frames, cand_targets)
        paired = qlib_s1_study._weekly_paired_stats(cand_res["equity"], base_res["equity"])

        placebo_sharpes: list[float] = []
        placebo_deltas: list[float] = []
        for idx in range(placebos):
            rng = np.random.default_rng(SEED + (1000 if market == "us" else 2000) + idx)
            p_targets, _ = build_stateful_topk_dropout_invvol_targets(
                scores_df, eval_mask_sub, vol30_df, rebal_dates, topk=topk, n_drop=n_drop, min_names=4, rng=rng
            )
            p_res = _run_equity_nt(frames, p_targets)
            p_pair = qlib_s1_study._weekly_paired_stats(p_res["equity"], base_res["equity"])
            placebo_sharpes.append(float(p_res["sharpe"]))
            placebo_deltas.append(float(p_pair.get("mean_diff_bps") or 0.0))

        placebo_p = (
            float(sum(1 for s in placebo_sharpes if s >= float(cand_res["sharpe"])) + 1) / (placebos + 1)
            if placebos > 0
            else None
        )
        verdict = _classify_verdict(paired=paired, cand_m=cand_res, base_m=base_res, placebo_p=placebo_p)

        out[f"h1_{market}"] = {
            "track": f"fq_{market}",
            "idea_id": f"fq-{market}-qlib-topk-dropout-v1",
            "horizon": h,
            "universe_symbols": len(frames),
            "val_window": [str(val_dates[0].date()), str(val_dates[-1].date())],
            "rebalances": int(len(rebal_dates)),
            "baseline": {k: v for k, v in base_res.items() if k != "equity"},
            "candidate": {k: v for k, v in cand_res.items() if k != "equity"},
            "candidate_diag": cand_diag,
            "paired_vs_baseline": paired,
            "placebo": {
                "draws": placebos,
                "median_sharpe": round(float(np.median(placebo_sharpes)), 4) if placebo_sharpes else None,
                "p90_sharpe": round(float(np.quantile(placebo_sharpes, 0.90)), 4) if placebo_sharpes else None,
                "placebo_p": round(placebo_p, 4) if placebo_p is not None else None,
            },
            "verdict": verdict,
        }

        if market == "us":
            sym_overlay = nt_engine.PortfolioRiskOverlay(
                long_stop_pct=0.20, short_stop_pct=0.20, vol_adaptive_stop=False, rolling_exit=False, drawdown_scale=False
            )
            asym_overlay = nt_engine.PortfolioRiskOverlay(
                long_stop_pct=0.0, short_stop_pct=0.20, vol_adaptive_stop=False, rolling_exit=False, drawdown_scale=False
            )
            sym_res = _run_equity_nt(frames, cand_targets, risk_overlay=sym_overlay)
            asym_res = _run_equity_nt(frames, cand_targets, risk_overlay=asym_overlay)
            paired_h2 = qlib_s1_study._weekly_paired_stats(asym_res["equity"], sym_res["equity"])
            paired_vs_nostop = qlib_s1_study._weekly_paired_stats(asym_res["equity"], cand_res["equity"])
            verdict_h2 = _classify_verdict(paired=paired_h2, cand_m=asym_res, base_m=sym_res)
            out["h2_us"] = {
                "track": "fq_us",
                "idea_id": "fq-us-qlib-asym-stop-v1",
                "horizon": h,
                "val_window": [str(val_dates[0].date()), str(val_dates[-1].date())],
                "baseline_sym_20_20": {k: v for k, v in sym_res.items() if k != "equity"},
                "candidate_asym_0_20": {k: v for k, v in asym_res.items() if k != "equity"},
                "diagnostic_no_stop_0_0": {k: v for k, v in cand_res.items() if k != "equity"},
                "paired_vs_sym": paired_h2,
                "paired_vs_no_stop": paired_vs_nostop,
                "verdict": verdict_h2,
            }
    return out


def _load_crypto_h3_factors(root: Path) -> tuple[list[dict[str, Any]], dict[str, str]]:
    cdir = root / "crypto"
    ens_raw = (cdir / "ensemble.json").read_bytes()
    zoo_raw = (cdir / "zoo.json").read_bytes()
    hashes = {
        "crypto/ensemble.json": hashlib.sha256(ens_raw).hexdigest(),
        "crypto/zoo.json": hashlib.sha256(zoo_raw).hexdigest(),
    }
    ens_doc = json.loads(ens_raw)
    zoo_doc = json.loads(zoo_raw)
    ids = ens_doc.get("horizons", {}).get(str(CRYPTO_HORIZON), {}).get("factor_ids") or []
    lookup = {f["id"]: f for f in zoo_doc.get("factors", []) if int(f.get("horizon", 0)) == CRYPTO_HORIZON}
    factors = [{k: lookup[fid][k] for k in ("id", "horizon", "expr", "direction")} for fid in ids if fid in lookup]
    if not factors:
        raise ValueError("No h=3 factors found in crypto/ensemble.json + zoo.json")
    return factors, hashes


def build_crypto_backfill_targets(
    panels_obj: panel.Panels,
    scores_df: pd.DataFrame,
    rebal_dates: list[pd.Timestamp],
    *,
    backfill: bool,
    pct_floor: float = CRYPTO_BACKFILL_PCT_FLOOR,
    rng: np.random.Generator | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    close = panels_obj.fields["close"].where(lambda x: np.isfinite(x) & x.gt(0))
    vol30 = close.pct_change(fill_method=None).rolling(VOL_WINDOW, min_periods=VOL_WINDOW).std(ddof=1)
    history = close.notna().cumsum()
    cols = sorted(panels_obj.mask.columns)
    rows: dict[pd.Timestamp, dict[str, float]] = {}
    excluded_total = 0
    backfilled_total = 0
    short_counts: list[int] = []
    long_counts: list[int] = []

    for d in rebal_dates:
        dn = pd.Timestamp(d).tz_localize(None) if pd.Timestamp(d).tzinfo is not None else pd.Timestamp(d)
        if dn not in panels_obj.mask.index or dn not in scores_df.index:
            continue
        mask_row = panels_obj.mask.loc[dn].fillna(False)
        sc_row = scores_df.loc[dn]
        v_row = vol30.loc[dn]
        h_row = history.loc[dn]
        elig = [
            str(s)
            for s in cols
            if bool(mask_row.get(s, False))
            and np.isfinite(sc_row.get(s, np.nan))
            and np.isfinite(v_row.get(s, np.nan))
            and float(v_row.get(s, 0.0)) > 0
        ]
        if len(elig) < 15:
            continue

        # 7-calendar-day return across eligible coins
        d_prev = dn - pd.Timedelta(days=7)
        ret7_map: dict[str, float] = {}
        for s in elig:
            if d_prev in close.index and np.isfinite(close.at[dn, s]) and np.isfinite(close.at[d_prev, s]) and float(close.at[d_prev, s]) > 0:
                ret7_map[s] = float(close.at[dn, s]) / float(close.at[d_prev, s]) - 1.0
        ret7_thr = float(np.quantile(list(ret7_map.values()), CRYPTO_RET7_Q)) if ret7_map else math.inf

        ordered = sorted(elig, key=lambda s: (float(sc_row[s]), s))
        n_total = len(ordered)
        pct_map = {s: (i + 1) / n_total for i, s in enumerate(ordered)}
        leg_n = max(1, int(math.floor(n_total * 0.20)))
        longs = list(reversed(ordered[-leg_n:]))
        long_set = set(longs)
        init_shorts = ordered[:leg_n]

        def _is_short_excluded(sym: str) -> bool:
            if float(h_row.get(sym, 0)) < CRYPTO_MIN_LISTING_DAYS:
                return True
            if sym in ret7_map and ret7_map[sym] >= ret7_thr:
                return True
            return False

        kept_shorts = [s for s in init_shorts if not _is_short_excluded(s)]
        removed = leg_n - len(kept_shorts)
        excluded_total += removed

        if backfill and removed > 0:
            if rng is None:
                pool = [
                    s
                    for s in ordered[leg_n:]
                    if s not in long_set and pct_map[s] <= pct_floor and not _is_short_excluded(s)
                ]
                adds = pool[:removed]
            else:
                pool = [s for s in ordered[leg_n:] if s not in long_set and not _is_short_excluded(s)]
                pick = min(removed, len(pool))
                adds = [pool[int(i)] for i in rng.choice(len(pool), size=pick, replace=False)] if pick > 0 else []
            kept_shorts = kept_shorts + adds
            backfilled_total += len(adds)

        if not longs or not kept_shorts:
            continue
        long_counts.append(len(longs))
        short_counts.append(len(kept_shorts))

        lw = quant_targets._capped_invvol(pd.Series({s: float(v_row[s]) for s in longs}, dtype=float), 0.50, 0.10).to_dict()
        sw = quant_targets._capped_invvol(pd.Series({s: float(v_row[s]) for s in kept_shorts}, dtype=float), 0.50, 0.10).to_dict()
        w_row: dict[str, float] = {}
        for s, v in lw.items():
            rv = round(float(v), 6)
            if rv != 0.0:
                w_row[str(s)] = rv
        for s, v in sw.items():
            rv = round(float(-v), 6)
            if rv != 0.0:
                w_row[str(s)] = rv
        if w_row:
            rows[pd.Timestamp(dn, tz="UTC")] = w_row

    df = pd.DataFrame.from_dict(rows, orient="index").reindex(columns=cols, fill_value=0.0).sort_index()
    diag = {
        "rebalances": len(rows),
        "excluded_short_seats_total": excluded_total,
        "backfilled_short_seats_total": backfilled_total,
        "avg_long_seats": round(float(np.mean(long_counts)), 2) if long_counts else 0.0,
        "avg_short_seats": round(float(np.mean(short_counts)), 2) if short_counts else 0.0,
    }
    return df, diag


def run_h3_crypto(root: Path, *, placebos: int = PLACEBO_DRAWS) -> dict[str, Any]:
    panels_obj = panel.load_panels("crypto", root=root, tier="all")
    factors, hashes = _load_crypto_h3_factors(root)
    scores_df = ensemble.ensemble_scores(factors, panels_obj)
    carry_cfg = ltw._build_crypto_carry(panels_obj)
    frames = yaml_study.frames_from_panels(panels_obj)

    all_idx = panels_obj.mask.index
    val_dates = [d for d in all_idx if CRYPTO_VAL_RANGE[0] <= d.strftime("%Y-%m-%d") <= CRYPTO_VAL_RANGE[1]]
    ho_dates = [d for d in all_idx if CRYPTO_HO_RANGE[0] <= d.strftime("%Y-%m-%d") <= CRYPTO_HO_RANGE[1]]
    val_rebal = val_dates[::CRYPTO_HORIZON]
    ho_rebal = ho_dates[::CRYPTO_HORIZON]

    overlay = nt_engine.PortfolioRiskOverlay(
        long_stop_pct=0.20, short_stop_pct=0.20, vol_adaptive_stop=False, rolling_exit=False, drawdown_scale=False
    )

    t_base_val, base_val_diag = build_crypto_backfill_targets(panels_obj, scores_df, val_rebal, backfill=False)
    t_base_ho, base_ho_diag = build_crypto_backfill_targets(panels_obj, scores_df, ho_rebal, backfill=False)
    t_cand_val, cand_val_diag = build_crypto_backfill_targets(panels_obj, scores_df, val_rebal, backfill=True)
    t_cand_ho, cand_ho_diag = build_crypto_backfill_targets(panels_obj, scores_df, ho_rebal, backfill=True)

    bt_base_val = squeeze._run_nt_with_overlay(frames, t_base_val, eval_start=val_dates[0], eval_end=val_dates[-1], carry=carry_cfg, risk_overlay=overlay)
    bt_base_ho = squeeze._run_nt_with_overlay(frames, t_base_ho, eval_start=ho_dates[0], eval_end=ho_dates[-1], carry=carry_cfg, risk_overlay=overlay)
    bt_cand_val = squeeze._run_nt_with_overlay(frames, t_cand_val, eval_start=val_dates[0], eval_end=val_dates[-1], carry=carry_cfg, risk_overlay=overlay)
    bt_cand_ho = squeeze._run_nt_with_overlay(frames, t_cand_ho, eval_start=ho_dates[0], eval_end=ho_dates[-1], carry=carry_cfg, risk_overlay=overlay)

    paired_val = qlib_s1_study._weekly_paired_stats(bt_cand_val["equity"], bt_base_val["equity"])
    paired_ho = qlib_s1_study._weekly_paired_stats(bt_cand_ho["equity"], bt_base_ho["equity"])

    placebo_val_sharpes: list[float] = []
    for idx in range(placebos):
        rng = np.random.default_rng(SEED + 3000 + idx)
        tp_val, _ = build_crypto_backfill_targets(panels_obj, scores_df, val_rebal, backfill=True, rng=rng)
        btp_val = squeeze._run_nt_with_overlay(frames, tp_val, eval_start=val_dates[0], eval_end=val_dates[-1], carry=carry_cfg, risk_overlay=overlay)
        placebo_val_sharpes.append(float(btp_val["metrics"]["sharpe"]))

    placebo_p = (
        float(sum(1 for s in placebo_val_sharpes if s >= float(bt_cand_val["metrics"]["sharpe"])) + 1) / (placebos + 1)
        if placebos > 0
        else None
    )

    def _pack(bt: dict[str, Any], tgt: pd.DataFrame) -> dict[str, Any]:
        m = bt["metrics"]
        return {
            "total_return": round(float(m.get("total_return", 0.0)), 6),
            "annual_return": round(float(m.get("annual_return", 0.0)), 6),
            "sharpe": round(float(m.get("sharpe", 0.0)), 4),
            "calmar": round(float(m.get("calmar", 0.0)), 4),
            "max_drawdown": round(float(m.get("max_drawdown", 0.0)), 6),
            "fills": int(m.get("fills", 0)),
            "funding_paid": round(float(bt.get("carry", {}).get("funding_paid", 0.0)), 2),
            "avg_turnover": round(_compute_turnover(tgt), 6),
        }

    base_val_m = _pack(bt_base_val, t_base_val)
    cand_val_m = _pack(bt_cand_val, t_cand_val)
    verdict = _classify_verdict(
        paired=paired_val,
        cand_m=cand_val_m,
        base_m=base_val_m,
        placebo_p=placebo_p,
        ho_delta_bps=paired_ho.get("mean_diff_bps"),
    )
    return {
        "track": "fq_crypto",
        "idea_id": "fq-crypto-short-backfill-v1",
        "horizon": CRYPTO_HORIZON,
        "factor_ids": [f["id"] for f in factors],
        "artifact_sha256": hashes,
        "val_window": list(CRYPTO_VAL_RANGE),
        "holdout_window": list(CRYPTO_HO_RANGE),
        "baseline_val": base_val_m,
        "candidate_val": cand_val_m,
        "baseline_ho": _pack(bt_base_ho, t_base_ho),
        "candidate_ho": _pack(bt_cand_ho, t_cand_ho),
        "diag_val": {"baseline": base_val_diag, "candidate": cand_val_diag},
        "diag_ho": {"baseline": base_ho_diag, "candidate": cand_ho_diag},
        "paired_val": paired_val,
        "paired_ho": paired_ho,
        "placebo_val": {
            "draws": placebos,
            "median_sharpe": round(float(np.median(placebo_val_sharpes)), 4) if placebo_val_sharpes else None,
            "p90_sharpe": round(float(np.quantile(placebo_val_sharpes, 0.90)), 4) if placebo_val_sharpes else None,
            "placebo_p": round(placebo_p, 4) if placebo_p is not None else None,
        },
        "verdict": verdict,
    }


def append_results_to_ledger(results: dict[str, Any], *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    entries = [
        ("fq_us", "B", results["h1_us"]["idea_id"], "qlib-us-linear-h5-stateless-invvol", results["h1_us"]["verdict"], results["h1_us"]),
        ("fq_hk", "B", results["h1_hk"]["idea_id"], "qlib-hk-linear-h20-stateless-invvol", results["h1_hk"]["verdict"], results["h1_hk"]),
        ("fq_us", "C", results["h2_us"]["idea_id"], "qlib-us-linear-h5-sym-20-20", results["h2_us"]["verdict"], results["h2_us"]),
        ("fq_crypto", "B", results["h3_crypto"]["idea_id"], "ls_invvol_protected_v1_nobackfill", results["h3_crypto"]["verdict"], results["h3_crypto"]),
    ]
    for track, change_type, idea_id, base_ver, verdict, payload in entries:
        dedupe_key = f"{track}:{idea_id}:{PREREG_SHA256[:12]}"

        def _build(_k: int, previous: list[dict[str, Any]], _t=track, _ct=change_type, _id=idea_id, _bv=base_ver, _v=verdict, _p=payload, _dk=dedupe_key) -> dict[str, Any]:
            if any(row.get("dedupe_key") == _dk for row in previous):
                raise RuntimeError(f"duplicate:{_dk}")
            return {
                "stage": "S1",
                "change_type": _ct,
                "idea_id": _id,
                "baseline_version": _bv,
                "verdict": _v,
                "dedupe_key": _dk,
                "prereg": str(PREREG.relative_to(REPO)),
                "prereg_sha256": PREREG_SHA256,
                "report": "docs/research/2026-12-08-ls-selection-upgrade-report.md",
                "summary": {
                    k: v
                    for k, v in _p.items()
                    if k in ("verdict", "baseline", "candidate", "baseline_sym_20_20", "candidate_asym_0_20", "baseline_val", "candidate_val", "baseline_ho", "candidate_ho", "paired_vs_baseline", "paired_vs_sym", "paired_val", "paired_ho", "placebo", "placebo_val")
                },
            }

        try:
            row = evolution_ledger.append_event(ledger_path, track, _build)
            written.append(row)
        except RuntimeError as exc:
            if not str(exc).startswith("duplicate:"):
                raise
    return written


def run_all(*, root: Path | None = None, placebos: int = PLACEBO_DRAWS, out_json: Path | None = None, write_ledger: bool = False) -> dict[str, Any]:
    t0 = time.monotonic()
    sha = guard_prereg()
    fm_root = Path(root) if root is not None else REPO / "data/factor_mining"
    h12 = run_h1_and_h2(fm_root, placebos=placebos)
    h3 = run_h3_crypto(fm_root, placebos=placebos)
    results = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "prereg": str(PREREG.relative_to(REPO)),
        "prereg_sha256": sha,
        "nt_version": nt_engine.nt_version(),
        "seed": SEED,
        "placebos": placebos,
        "elapsed_s": round(time.monotonic() - t0, 2),
        **h12,
        "h3_crypto": h3,
    }
    if out_json is not None:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if write_ledger:
        results["ledger_written"] = append_results_to_ledger(results)
    return results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Pre-registered S1 study for L/S candidate selection upgrades")
    ap.add_argument("--root", type=Path, default=REPO / "data/factor_mining")
    ap.add_argument("--placebos", type=int, default=PLACEBO_DRAWS)
    ap.add_argument("--out-json", type=Path, default=REPO / "docs/research/2026-12-08-ls-selection-upgrade-results.json")
    ap.add_argument("--write-ledger", action="store_true")
    args = ap.parse_args(argv)
    res = run_all(root=args.root, placebos=args.placebos, out_json=args.out_json, write_ledger=args.write_ledger)
    summary = {
        k: {
            "verdict": res[k]["verdict"],
            "paired": res[k].get("paired_vs_baseline") or res[k].get("paired_vs_sym") or res[k].get("paired_val"),
        }
        for k in ("h1_us", "h1_hk", "h2_us", "h3_crypto")
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
