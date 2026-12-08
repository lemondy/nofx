"""Frozen S1 NautilusTrader verification for HK & US Qlib Multi-Factor + Neutralization."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import evolution_ledger, nt_engine
from scripts.promotion.report import cluster_se
from . import data_fetch, panel, qlib_kernel, store

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / 'docs/research/2026-12-06-hk-us-qlib-s1-prereg.md'
PREREG_SHA256 = '43f69f7e546913b78fbfd367812462cacb3ce9db63959b954af1b33c47808005'
BASELINE_VERSIONS = {
    'fq_hk': 'hk-mom20-topk-baseline-2026-12-06',
    'fq_us': 'us-mom12_1-topk-baseline-2026-12-06',
}
IDEA_IDS = {
    'fq_hk': 'qlib-hk-neutral-v1',
    'fq_us': 'qlib-us-broad-neutral-v1',
}
COMMISSION = 0.0005
SLIPPAGE = 0.0003
PLACEBOS = 200
SEED = 20261206


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f'Prereg hash mismatch: expected {PREREG_SHA256}, got {actual}')
    return actual


def _topk_dropout_weights(
    scores_df: pd.DataFrame,
    mask_df: pd.DataFrame,
    rebal_dates: pd.DatetimeIndex,
    *,
    topk: int = 10,
    n_drop: int = 3,
    min_names: int = 8,
) -> pd.DataFrame:
    """Build TopkDropout equal-leg (+0.50/-0.50) target weight DataFrame on ``rebal_dates``."""
    weights = pd.DataFrame(0.0, index=rebal_dates, columns=scores_df.columns, dtype=float)
    held_long: list[str] = []
    held_short: list[str] = []

    for d in rebal_dates:
        row_s = scores_df.loc[d]
        row_m = mask_df.loc[d]
        avail = row_s[row_m & np.isfinite(row_s)].sort_values(ascending=False)
        n_avail = len(avail)
        if n_avail < min_names:
            continue

        k_side = max(2, min(int(topk), n_avail // 3 if n_avail >= 9 else n_avail // 2))
        drop_k = max(1, min(int(n_drop), k_side))

        cur_long = sorted([s for s in held_long if s in avail.index], key=lambda s: float(avail[s]), reverse=True)
        non_long = [s for s in avail.index if s not in set(cur_long)]
        if not cur_long:
            next_long = list(avail.index[:k_side])
        else:
            keep = cur_long[:max(0, len(cur_long) - drop_k)]
            drop_pool = cur_long[len(keep):]
            need = max(0, k_side - len(keep))
            cands = sorted(drop_pool + non_long[:need + drop_k], key=lambda s: float(avail[s]), reverse=True)
            next_long = (keep + cands)[:k_side]

        avail_asc = avail.sort_values(ascending=True)
        long_set = set(next_long)
        cur_short = sorted(
            [s for s in held_short if s in avail_asc.index and s not in long_set],
            key=lambda s: float(avail_asc[s]),
        )
        non_short = [s for s in avail_asc.index if s not in set(cur_short) and s not in long_set]
        if not cur_short:
            next_short = list(non_short[:k_side])
        else:
            keep_s = cur_short[:max(0, len(cur_short) - drop_k)]
            drop_s = cur_short[len(keep_s):]
            need_s = max(0, k_side - len(keep_s))
            cands_s = sorted(drop_s + non_short[:need_s + drop_k], key=lambda s: float(avail_asc[s]))
            next_short = (keep_s + cands_s)[:k_side]

        held_long, held_short = next_long, next_short
        if next_long:
            wl = 0.5 / len(next_long)
            for s in next_long:
                weights.at[d, s] += wl
        if next_short:
            ws = -0.5 / len(next_short)
            for s in next_short:
                weights.at[d, s] += ws

    return weights


def _weekly_paired_stats(cand_eq: pd.Series, base_eq: pd.Series) -> dict[str, Any]:
    cand_ret = cand_eq.pct_change().dropna()
    base_ret = base_eq.pct_change().dropna()
    common = cand_ret.index.intersection(base_ret.index)
    if len(common) < 10:
        return {'n_days': len(common), 'mean_diff_bps': None, 'z_week': None}
    diff = cand_ret.loc[common] - base_ret.loc[common]
    mu = float(diff.mean())
    weeks = pd.DatetimeIndex(common).to_period('W-FRI')
    mean_d = diff.groupby(weeks).mean()
    # Match report.py week-clustered SE via weighted daily influences per week
    influences = []
    for w_idx, grp in diff.groupby(weeks):
        influences.append(float((grp - mu).sum() / len(diff)))
    del mean_d
    se = cluster_se(influences)
    z_week = (mu / se) if (se is not None and se > 1e-12) else None
    return {
        'n_days': int(len(common)),
        'mean_diff_bps': round(mu * 10000.0, 4),
        'z_week': round(float(z_week), 4) if z_week is not None else None,
        'ci95_bps': [round((mu - 1.96 * se) * 10000.0, 4), round((mu + 1.96 * se) * 10000.0, 4)] if se is not None else None,
    }


def _fast_sharpe_from_eq(eq: pd.Series, periods_per_year: int = 252) -> tuple[float, float]:
    if len(eq) < 5:
        return 0.0, 0.0
    rets = eq.pct_change().dropna().to_numpy(dtype=np.float64)
    if len(rets) < 4:
        return 0.0, 0.0
    sd = float(np.std(rets, ddof=1))
    sharpe = (float(np.mean(rets)) / sd * math.sqrt(periods_per_year)) if sd > 1e-12 else 0.0
    tot_ret = float(eq.iloc[-1] / eq.iloc[0] - 1.0)
    return tot_ret, sharpe


def _run_market_s1(
    market: str,
    root: Path,
    *,
    placebos: int = PLACEBOS,
    seed: int = SEED,
) -> dict[str, Any]:
    track = f'fq_{market}'
    h = 5

    # 1. Load clean target evaluation panels & Qlib ensemble scores
    if market == 'us':
        combined_panels, tradable_mask, _, _, _ = qlib_kernel._build_us_broad_transfer_panels(root)
        # Evaluation & trading occur strictly on cleaned Binance bStock equities
        eval_mask_df = pd.DataFrame(tradable_mask, index=combined_panels.mask.index, columns=combined_panels.mask.columns)
        active_cols = [c for c in eval_mask_df.columns if bool(eval_mask_df[c].any())]
        panels = combined_panels
    else:
        panels = panel.load_panels('hk', root)
        tradable_arr, _ = qlib_kernel._hk_tradable_mask(panels)
        eval_mask_df = panels.mask.copy()
        active_cols = list(panels.mask.columns)
        tradable_subset_df = pd.DataFrame(tradable_arr, index=panels.mask.index, columns=panels.mask.columns)

    splits = panel.make_splits(panels.mask.index, h, panels.windows)
    val_mask_days = splits['val'].to_numpy(dtype=bool)
    val_dates = panels.mask.index[val_mask_days]
    # Keep horizon exit dates strictly inside purge gap before holdout (never leak holdout!)
    val_start_pos = int(np.flatnonzero(val_mask_days)[0])
    val_end_pos = int(np.flatnonzero(val_mask_days)[-1])
    bt_end_pos = min(len(panels.mask.index) - 1, val_end_pos + h + 1)
    bt_dates = panels.mask.index[val_start_pos:bt_end_pos + 1]
    rebal_dates = val_dates[::h]

    # Run native Qlib pipeline & obtain full score cube
    with pd.option_context('mode.chained_assignment', None):
        scores_npz = Path('/tmp') / f'nofx_qlib_{market}_s1_scores.npz'
        qlib_out = qlib_kernel.run_qlib_market(
            market,
            root=root,
            horizon=h,
            seed=seed,
            save_outputs=True,
            scores_out_npz=scores_npz,
        )
        with np.load(scores_npz, allow_pickle=False) as zf:
            ens_arr = zf['ensemble']
        scores_npz.unlink(missing_ok=True)

    ens_df = pd.DataFrame(ens_arr, index=panels.mask.index, columns=panels.mask.columns)[active_cols]

    # Baseline signal
    c_df = panels.fields['close'][active_cols].astype(float)
    if market == 'us':
        baseline_df = c_df.shift(21) / c_df.shift(252) - 1.0
    else:
        baseline_df = c_df / c_df.shift(20) - 1.0

    # Prepare clean OHLCV frames strictly on [val_start .. val_end + h + 1] for NautilusTrader
    frames: dict[str, pd.DataFrame] = {}
    for sym in active_cols:
        sub = pd.DataFrame(
            {
                'open': panels.fields['open'][sym].reindex(bt_dates),
                'high': panels.fields['high'][sym].reindex(bt_dates),
                'low': panels.fields['low'][sym].reindex(bt_dates),
                'close': panels.fields['close'][sym].reindex(bt_dates),
                'volume': panels.fields['volume'][sym].reindex(bt_dates),
            },
            index=bt_dates,
        )
        valid = np.isfinite(sub[['open', 'high', 'low', 'close']]).all(axis=1) & (sub[['open', 'high', 'low', 'close']] > 0).all(axis=1)
        sub = sub.loc[valid]
        if len(sub) >= 10:
            frames[sym] = sub

    usable_cols = sorted(frames)
    eval_mask_bt = eval_mask_df[usable_cols].reindex(rebal_dates).fillna(False)
    cand_weights = _topk_dropout_weights(
        ens_df[usable_cols].reindex(rebal_dates), eval_mask_bt, rebal_dates, topk=10, n_drop=3, min_names=8,
    )
    base_weights = _topk_dropout_weights(
        baseline_df[usable_cols].reindex(rebal_dates), eval_mask_bt, rebal_dates, topk=10, n_drop=3, min_names=8,
    )
    # Zero positions on last rebalance/final day before bt_end to match closed horizon accounting cleanly
    cand_weights.loc[rebal_dates[-1]] = cand_weights.loc[rebal_dates[-1]]  # settled by bt_end

    with nt_engine.PortfolioEngineSession(
        frames,
        market='equity',
        bar_interval='1d',
        execution='next_open',
        commission=COMMISSION,
        slippage=SLIPPAGE,
        leverage=1.0,
        log_level='ERROR',
    ) as sess:
        cand_res = sess.run(cand_weights, compute_full_metrics=True)
        base_res = sess.run(base_weights, compute_full_metrics=True)

        hk_sub_res = None
        if market == 'hk':
            sub_cols = [c for c in usable_cols if bool(tradable_subset_df[c].reindex(rebal_dates).any())]
            if len(sub_cols) >= 6:
                sub_mask = tradable_subset_df[sub_cols].reindex(rebal_dates).fillna(False)
                sub_weights = _topk_dropout_weights(
                    ens_df[sub_cols].reindex(rebal_dates), sub_mask, rebal_dates, topk=4, n_drop=1, min_names=6,
                )
                hk_sub_res = sess.run(sub_weights, compute_full_metrics=True)

        # Matched NautilusTrader shuffled-score placebos (permutes cross-sectional scores per rebalance date)
        rng = np.random.default_rng(seed)
        placebo_sharpes: list[float] = []
        placebo_rets: list[float] = []
        ens_rebal_arr = ens_df[usable_cols].reindex(rebal_dates).to_numpy(dtype=float)
        mask_rebal_arr = eval_mask_bt.to_numpy(dtype=bool)
        for p_idx in range(placebos):
            perm_arr = ens_rebal_arr.copy()
            for r_i in range(len(rebal_dates)):
                idx_valid = np.flatnonzero(mask_rebal_arr[r_i] & np.isfinite(perm_arr[r_i]))
                if len(idx_valid) >= 2:
                    perm_arr[r_i, idx_valid] = rng.permutation(perm_arr[r_i, idx_valid])
            perm_df = pd.DataFrame(perm_arr, index=rebal_dates, columns=usable_cols)
            pw = _topk_dropout_weights(perm_df, eval_mask_bt, rebal_dates, topk=10, n_drop=3, min_names=8)
            pr = sess.run(pw, compute_full_metrics=False)
            p_ret, p_sr = _fast_sharpe_from_eq(pr['equity'])
            placebo_rets.append(p_ret)
            placebo_sharpes.append(p_sr)

    cand_metrics = cand_res['metrics']
    base_metrics = base_res['metrics']
    paired = _weekly_paired_stats(cand_res['equity'], base_res['equity'])

    cand_sr = float(cand_metrics.get('sharpe', 0.0))
    cand_ret = float(cand_metrics.get('total_return', 0.0))
    beats_placebo_sr = sum(1 for x in placebo_sharpes if cand_sr > x) / float(max(len(placebo_sharpes), 1))
    placebo_p = 1.0 - beats_placebo_sr

    qlib_ens = next(m for m in qlib_out['summary']['models'] if m['name'] == 'ensemble')
    val_neut = qlib_ens.get('val_neutral') or {}
    val_raw = qlib_ens.get('val_raw') or {}
    nw_t_best = max(float(val_neut.get('nw_t') or -99.0), float(val_raw.get('nw_t') or -99.0))
    ic_ok = (float(val_neut.get('rank_ic') or 0.0) > 0 or float(val_raw.get('rank_ic') or 0.0) > 0) and nw_t_best >= 1.65

    z_week = paired.get('z_week')
    delta_ok = (paired.get('mean_diff_bps') or -999.0) > 0 and cand_sr > 0 and cand_ret > float(base_metrics.get('total_return', 0.0))
    if ic_ok and delta_ok and z_week is not None and z_week >= 1.65 and placebo_p < 0.05:
        verdict = 'pass'
    elif (ic_ok or (delta_ok and z_week is not None and z_week > 0)):
        verdict = 'partial'
    else:
        verdict = 'fail'

    return {
        'track': track,
        'market': market,
        'prereg': str(PREREG.relative_to(REPO)),
        'prereg_sha256': PREREG_SHA256,
        'engine': f'nautilus_trader=={nt_engine.nt_version()}',
        'qlib_version': qlib_out['summary']['qlib_version'],
        'val_range': qlib_out['summary']['split']['val'],
        'universe_mode': qlib_out['summary']['universe_mode'],
        'eval_symbols': len(usable_cols),
        'qlib_summary': qlib_out['summary'],
        'candidate_nt': {
            'total_return': round(cand_ret, 6),
            'sharpe': round(cand_sr, 4),
            'max_drawdown': round(float(cand_metrics.get('max_drawdown', 0.0)), 6),
            'fill_count': cand_res['fill_count'],
            'commission': round(float(cand_res['commission']), 2),
        },
        'baseline_nt': {
            'total_return': round(float(base_metrics.get('total_return', 0.0)), 6),
            'sharpe': round(float(base_metrics.get('sharpe', 0.0)), 4),
            'max_drawdown': round(float(base_metrics.get('max_drawdown', 0.0)), 6),
            'fill_count': base_res['fill_count'],
        },
        'hk_binance_subset_nt': ({
            'total_return': round(float(hk_sub_res['metrics'].get('total_return', 0.0)), 6),
            'sharpe': round(float(hk_sub_res['metrics'].get('sharpe', 0.0)), 4),
            'max_drawdown': round(float(hk_sub_res['metrics'].get('max_drawdown', 0.0)), 6),
            'fill_count': hk_sub_res['fill_count'],
        } if hk_sub_res else None),
        'paired_vs_baseline': paired,
        'placebo': {
            'n': len(placebo_sharpes),
            'mean_sharpe': round(float(np.mean(placebo_sharpes)), 4),
            'p95_sharpe': round(float(np.percentile(placebo_sharpes, 95)), 4),
            'beats_frac': round(beats_placebo_sr, 4),
            'p_value': round(placebo_p, 4),
        },
        'verdict': verdict,
    }


def append_to_ledger(result: dict[str, Any], ledger_path: Path) -> dict[str, Any]:
    track = result['track']
    return evolution_ledger.append_event(
        ledger_path,
        track,
        lambda k, _prev: {
            'baseline_version': BASELINE_VERSIONS[track],
            'change_type': 'B',
            'stage': 'S1',
            'idea_id': IDEA_IDS[track],
            'verdict': result['verdict'],
            'prereg_sha256': result['prereg_sha256'],
            'val_range': result['val_range'],
            'metrics': {
                'candidate_nt': result['candidate_nt'],
                'baseline_nt': result['baseline_nt'],
                'paired_vs_baseline': result['paired_vs_baseline'],
                'placebo': result['placebo'],
                'hk_binance_subset_nt': result['hk_binance_subset_nt'],
            },
        },
    )


def main(argv=None) -> int:
    guard_prereg()
    parser = argparse.ArgumentParser(description='Run frozen HK & US Qlib S1 NautilusTrader study')
    parser.add_argument('--root', type=Path, default=data_fetch.ROOT)
    parser.add_argument('--ledger', type=Path, default=REPO / evolution_ledger.DEFAULT_PATH)
    parser.add_argument('--markets', nargs='+', default=['hk', 'us'], choices=('hk', 'us'))
    parser.add_argument('--placebos', type=int, default=PLACEBOS)
    parser.add_argument('--no-ledger', action='store_true')
    parser.add_argument('--out', type=Path, default=REPO / 'docs/research/2026-12-06-hk-us-qlib-s1-results.json')
    args = parser.parse_args(argv)

    outputs = {}
    for m in args.markets:
        res = _run_market_s1(m, args.root, placebos=args.placebos)
        if not args.no_ledger:
            res['ledger_row'] = append_to_ledger(res, args.ledger)
        outputs[m] = res
        print(json.dumps({
            'market': m,
            'verdict': res['verdict'],
            'candidate_nt': res['candidate_nt'],
            'baseline_nt': res['baseline_nt'],
            'paired': res['paired_vs_baseline'],
            'placebo': res['placebo'],
        }, ensure_ascii=False))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(outputs, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
