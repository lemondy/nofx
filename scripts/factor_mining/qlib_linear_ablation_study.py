"""Pre-registered HK & US Qlib LinearModel vs Ensemble + Horizon/Feature Ablation."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import evolution_ledger, nt_engine
from . import data_fetch, panel, qlib_kernel, qlib_s1_study

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / 'docs/research/2026-12-07-hk-us-qlib-linear-ablation-prereg.md'
PREREG_SHA256 = 'cd1ffe51a50c74199e308ef7bacc3c39d9a1aa94a2c813630ca2b6f58b5d980c'
COMMISSION = qlib_s1_study.COMMISSION
SLIPPAGE = qlib_s1_study.SLIPPAGE
PLACEBOS = 200
SEED = 20261207
IDEA_IDS = {
    'fq_hk': 'qlib-hk-linear-ablation-v1',
    'fq_us': 'qlib-us-linear-ablation-v1',
}
BASELINE_VERSIONS = {
    'fq_hk': 'qlib-hk-neutral-v1-ensemble-h5',
    'fq_us': 'qlib-us-broad-neutral-v1-ensemble-h5',
}


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f'Prereg hash mismatch: expected {PREREG_SHA256}, got {actual}')
    return actual


def _extract_model_metrics(qlib_summary: dict[str, Any], name: str) -> dict[str, Any]:
    return next(m for m in qlib_summary['models'] if m['name'] == name)


def _classify_cell(
    *,
    market: str,
    lm_summary: dict[str, Any],
    linear_nt: dict[str, Any],
    ens_nt: dict[str, Any],
    base_nt: dict[str, Any],
    paired_ens: dict[str, Any],
    paired_base: dict[str, Any],
    placebo_p: float,
) -> tuple[str, dict[str, bool]]:
    val_neut = lm_summary.get('val_neutral') or {}
    val_raw = lm_summary.get('val_raw') or {}
    val_trad = lm_summary.get('val_tradable') or {}

    ic_neut = float(val_neut.get('rank_ic') or 0.0)
    nw_t_neut = float(val_neut.get('nw_t') or -99.0)
    ic_raw = float(val_raw.get('rank_ic') or 0.0)
    nw_t_raw = float(val_raw.get('nw_t') or -99.0)
    ic_ok = (ic_neut > 0.0 and nw_t_neut >= 1.65) or (ic_raw > 0.0 and nw_t_raw >= 1.65)
    if market == 'us':
        ic_ok = ic_ok and float(val_trad.get('rank_ic') or 0.0) > 0.0

    lin_sr = float(linear_nt.get('sharpe', 0.0))
    lin_ret = float(linear_nt.get('total_return', 0.0))
    ens_sr = float(ens_nt.get('sharpe', 0.0))
    base_ret = float(base_nt.get('total_return', 0.0))

    z_ens = paired_ens.get('z_week')
    z_base = paired_base.get('z_week')
    beats_ens = (
        lin_sr > ens_sr
        and (paired_ens.get('mean_diff_bps') or -999.0) > 0.0
        and z_ens is not None
        and float(z_ens) > 0.0
    )
    nt_positive = lin_sr > 0.0 and lin_ret > 0.0
    beats_base = (
        (paired_base.get('mean_diff_bps') or -999.0) > 0.0
        and lin_ret > base_ret
        and z_base is not None
        and float(z_base) >= 1.65
    )
    placebo_ok = placebo_p < 0.05

    checks = {
        'ic_ok': bool(ic_ok),
        'beats_ens': bool(beats_ens),
        'nt_positive': bool(nt_positive),
        'beats_base': bool(beats_base),
        'placebo_ok': bool(placebo_ok),
    }
    if all(checks.values()):
        verdict = 'pass'
    elif beats_ens and (ic_ok or nt_positive):
        verdict = 'partial'
    else:
        verdict = 'fail'
    return verdict, checks


def _build_eval_frames(
    panels: panel.Panels,
    active_cols: list[str],
    bt_dates: pd.DatetimeIndex,
) -> dict[str, pd.DataFrame]:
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
        valid = np.isfinite(sub[['open', 'high', 'low', 'close']]).all(axis=1) & (
            sub[['open', 'high', 'low', 'close']] > 0
        ).all(axis=1)
        sub = sub.loc[valid]
        if len(sub) >= 10:
            frames[sym] = sub
    return frames


def _nt_summary(res: dict[str, Any]) -> dict[str, Any]:
    m = res['metrics']
    return {
        'total_return': round(float(m.get('total_return', 0.0)), 6),
        'sharpe': round(float(m.get('sharpe', 0.0)), 4),
        'max_drawdown': round(float(m.get('max_drawdown', 0.0)), 6),
        'fill_count': int(res['fill_count']),
        'commission': round(float(res['commission']), 2),
    }


def run_market_ablation(
    market: str,
    root: Path,
    *,
    placebos: int = PLACEBOS,
    seed: int = SEED,
) -> dict[str, Any]:
    track = f'fq_{market}'
    if market == 'us':
        combined_panels, tradable_mask, _, _, _ = qlib_kernel._build_us_broad_transfer_panels(root)
        panels = combined_panels
        eval_mask_df = pd.DataFrame(tradable_mask, index=panels.mask.index, columns=panels.mask.columns)
        active_cols = [c for c in eval_mask_df.columns if bool(eval_mask_df[c].any())]
        tradable_subset_df = None
        grid = [(h, inc_f) for h in (5, 10, 20) for inc_f in (False, True)]
    else:
        panels = panel.load_panels('hk', root)
        tradable_arr, _ = qlib_kernel._hk_tradable_mask(panels)
        eval_mask_df = panels.mask.copy()
        active_cols = list(panels.mask.columns)
        tradable_subset_df = pd.DataFrame(tradable_arr, index=panels.mask.index, columns=panels.mask.columns)
        grid = [(h, False) for h in (5, 10, 20)]

    c_df = panels.fields['close'][active_cols].astype(float)
    baseline_df = (c_df.shift(21) / c_df.shift(252) - 1.0) if market == 'us' else (c_df / c_df.shift(20) - 1.0)

    cells: list[dict[str, Any]] = []
    # Group by horizon so NautilusTrader frames/session reuse the exact same bt_dates window per horizon
    horizons_order: list[int] = []
    for h, _ in grid:
        if h not in horizons_order:
            horizons_order.append(h)

    for h in horizons_order:
        splits = panel.make_splits(panels.mask.index, h, panels.windows)
        val_mask_days = splits['val'].to_numpy(dtype=bool)
        val_dates = panels.mask.index[val_mask_days]
        val_start_pos = int(np.flatnonzero(val_mask_days)[0])
        val_end_pos = int(np.flatnonzero(val_mask_days)[-1])
        bt_end_pos = min(len(panels.mask.index) - 1, val_end_pos + h + 1)
        bt_dates = panels.mask.index[val_start_pos : bt_end_pos + 1]
        rebal_dates = val_dates[::h]

        frames = _build_eval_frames(panels, active_cols, bt_dates)
        usable_cols = sorted(frames)
        eval_mask_bt = eval_mask_df[usable_cols].reindex(rebal_dates).fillna(False)
        base_weights = qlib_s1_study._topk_dropout_weights(
            baseline_df[usable_cols].reindex(rebal_dates), eval_mask_bt, rebal_dates, topk=10, n_drop=3, min_names=8
        )

        sub_cols: list[str] = []
        sub_mask: pd.DataFrame | None = None
        if tradable_subset_df is not None:
            sub_cols = [c for c in usable_cols if bool(tradable_subset_df[c].reindex(rebal_dates).any())]
            if len(sub_cols) >= 6:
                sub_mask = tradable_subset_df[sub_cols].reindex(rebal_dates).fillna(False)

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
            t_sess = time.monotonic()
            base_res = sess.run(base_weights, compute_full_metrics=True)
            base_nt = _nt_summary(base_res)
            print(f'[{market} h={h}] NT session + baseline ready ({time.monotonic() - t_sess:.1f}s)', file=sys.stderr, flush=True)

            shared_placebo_sharpes: list[float] | None = None
            for cell_h, inc_f in [g for g in grid if g[0] == h]:
                feature_set = 'with_fundamentals' if (market == 'us' and inc_f) else 'ohlcv_only'
                t_qlib = time.monotonic()
                scores_npz = Path('/tmp') / f'nofx_qlib_{market}_h{cell_h}_{feature_set}.npz'
                qlib_out = qlib_kernel.run_qlib_market(
                    market,
                    root=root,
                    horizon=cell_h,
                    include_fundamentals=inc_f,
                    seed=seed,
                    save_outputs=False,
                    scores_out_npz=scores_npz,
                )
                print(f'[{market} h={cell_h} {feature_set}] qlib done ({time.monotonic() - t_qlib:.1f}s)', file=sys.stderr, flush=True)
                try:
                    with np.load(scores_npz, allow_pickle=False) as zf:
                        lin_arr = zf['LinearModel']
                        ens_arr = zf['ensemble']
                finally:
                    scores_npz.unlink(missing_ok=True)

                lin_df = pd.DataFrame(lin_arr, index=panels.mask.index, columns=panels.mask.columns)[usable_cols]
                ens_df = pd.DataFrame(ens_arr, index=panels.mask.index, columns=panels.mask.columns)[usable_cols]

                lin_w = qlib_s1_study._topk_dropout_weights(
                    lin_df.reindex(rebal_dates), eval_mask_bt, rebal_dates, topk=10, n_drop=3, min_names=8
                )
                ens_w = qlib_s1_study._topk_dropout_weights(
                    ens_df.reindex(rebal_dates), eval_mask_bt, rebal_dates, topk=10, n_drop=3, min_names=8
                )
                lin_res = sess.run(lin_w, compute_full_metrics=True)
                ens_res = sess.run(ens_w, compute_full_metrics=True)
                lin_nt = _nt_summary(lin_res)
                ens_nt = _nt_summary(ens_res)

                hk_sub_linear = None
                hk_sub_ens = None
                if sub_mask is not None:
                    sw_l = qlib_s1_study._topk_dropout_weights(
                        lin_df[sub_cols].reindex(rebal_dates), sub_mask, rebal_dates, topk=4, n_drop=1, min_names=6
                    )
                    sw_e = qlib_s1_study._topk_dropout_weights(
                        ens_df[sub_cols].reindex(rebal_dates), sub_mask, rebal_dates, topk=4, n_drop=1, min_names=6
                    )
                    hk_sub_linear = _nt_summary(sess.run(sw_l, compute_full_metrics=True))
                    hk_sub_ens = _nt_summary(sess.run(sw_e, compute_full_metrics=True))

                if shared_placebo_sharpes is None:
                    rng = np.random.default_rng(seed + cell_h * 100)
                    shared_placebo_sharpes = []
                    lin_rebal_arr = lin_df.reindex(rebal_dates).to_numpy(dtype=float)
                    mask_rebal_arr = eval_mask_bt.to_numpy(dtype=bool)
                    t_pl = time.monotonic()
                    for p_i in range(placebos):
                        perm_arr = lin_rebal_arr.copy()
                        for r_i in range(len(rebal_dates)):
                            idx_valid = np.flatnonzero(mask_rebal_arr[r_i] & np.isfinite(perm_arr[r_i]))
                            if len(idx_valid) >= 2:
                                perm_arr[r_i, idx_valid] = rng.permutation(perm_arr[r_i, idx_valid])
                        perm_df = pd.DataFrame(perm_arr, index=rebal_dates, columns=usable_cols)
                        pw = qlib_s1_study._topk_dropout_weights(
                            perm_df, eval_mask_bt, rebal_dates, topk=10, n_drop=3, min_names=8
                        )
                        pr = sess.run(pw, compute_full_metrics=False)
                        _, p_sr = qlib_s1_study._fast_sharpe_from_eq(pr['equity'])
                        shared_placebo_sharpes.append(p_sr)
                        if (p_i + 1) % 50 == 0:
                            print(
                                f'[{market} h={cell_h}] placebo {p_i + 1}/{placebos} ({time.monotonic() - t_pl:.1f}s)',
                                file=sys.stderr,
                                flush=True,
                            )
                placebo_sharpes = shared_placebo_sharpes

                beats_frac = sum(1 for x in placebo_sharpes if lin_nt['sharpe'] > x) / float(max(len(placebo_sharpes), 1))
                placebo_p = 1.0 - beats_frac
                paired_ens = qlib_s1_study._weekly_paired_stats(lin_res['equity'], ens_res['equity'])
                paired_base = qlib_s1_study._weekly_paired_stats(lin_res['equity'], base_res['equity'])

                lm_sum = _extract_model_metrics(qlib_out['summary'], 'LinearModel')
                ens_sum = _extract_model_metrics(qlib_out['summary'], 'ensemble')
                verdict, checks = _classify_cell(
                    market=market,
                    lm_summary=lm_sum,
                    linear_nt=lin_nt,
                    ens_nt=ens_nt,
                    base_nt=base_nt,
                    paired_ens=paired_ens,
                    paired_base=paired_base,
                    placebo_p=placebo_p,
                )

                cells.append({
                    'horizon': cell_h,
                    'feature_set': feature_set,
                    'feature_count': qlib_out['summary']['feature_count'],
                    'linear_alpha': qlib_out['summary']['linear_alpha'],
                    'val_range': qlib_out['summary']['split']['val'],
                    'eval_symbols': len(usable_cols),
                    'linear_qlib': {
                        'val_raw': lm_sum.get('val_raw'),
                        'val_neutral': lm_sum.get('val_neutral'),
                        'val_tradable': lm_sum.get('val_tradable'),
                    },
                    'ensemble_qlib': {
                        'val_raw': ens_sum.get('val_raw'),
                        'val_neutral': ens_sum.get('val_neutral'),
                        'val_tradable': ens_sum.get('val_tradable'),
                    },
                    'linear_nt': lin_nt,
                    'ensemble_nt': ens_nt,
                    'baseline_nt': base_nt,
                    'hk_binance_subset_linear_nt': hk_sub_linear,
                    'hk_binance_subset_ensemble_nt': hk_sub_ens,
                    'paired_vs_ensemble': paired_ens,
                    'paired_vs_baseline': paired_base,
                    'placebo': {
                        'n': len(placebo_sharpes),
                        'mean_sharpe': round(float(np.mean(placebo_sharpes)), 4) if placebo_sharpes else 0.0,
                        'p95_sharpe': round(float(np.percentile(placebo_sharpes, 95)), 4) if placebo_sharpes else 0.0,
                        'beats_frac': round(beats_frac, 4),
                        'p_value': round(placebo_p, 4),
                    },
                    'checks': checks,
                    'verdict': verdict,
                })

    rank_order = {'pass': 2, 'partial': 1, 'fail': 0}
    best_cell = max(
        cells,
        key=lambda c: (rank_order[c['verdict']], float(c['linear_nt']['sharpe']), float(c['linear_nt']['total_return'])),
    )
    return {
        'track': track,
        'market': market,
        'prereg': str(PREREG.relative_to(REPO)),
        'prereg_sha256': PREREG_SHA256,
        'engine': f'nautilus_trader=={nt_engine.nt_version()}',
        'trials_tested': len(cells),
        'verdict': best_cell['verdict'],
        'best_cell': {
            'horizon': best_cell['horizon'],
            'feature_set': best_cell['feature_set'],
            'linear_nt': best_cell['linear_nt'],
            'ensemble_nt': best_cell['ensemble_nt'],
            'baseline_nt': best_cell['baseline_nt'],
            'paired_vs_ensemble': best_cell['paired_vs_ensemble'],
            'paired_vs_baseline': best_cell['paired_vs_baseline'],
            'placebo': best_cell['placebo'],
            'verdict': best_cell['verdict'],
        },
        'cells': cells,
    }


def append_to_ledger(result: dict[str, Any], ledger_path: Path) -> dict[str, Any]:
    track = result['track']
    best = result['best_cell']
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
            'trials_tested': result['trials_tested'],
            'best_cell': {
                'horizon': best['horizon'],
                'feature_set': best['feature_set'],
            },
            'metrics': {
                'linear_nt': best['linear_nt'],
                'ensemble_nt': best['ensemble_nt'],
                'baseline_nt': best['baseline_nt'],
                'paired_vs_ensemble': best['paired_vs_ensemble'],
                'paired_vs_baseline': best['paired_vs_baseline'],
                'placebo': best['placebo'],
            },
        },
    )


def main(argv=None) -> int:
    guard_prereg()
    parser = argparse.ArgumentParser(description='Run pre-registered HK & US Qlib LinearModel ablation study')
    parser.add_argument('--root', type=Path, default=data_fetch.ROOT)
    parser.add_argument('--ledger', type=Path, default=REPO / evolution_ledger.DEFAULT_PATH)
    parser.add_argument('--markets', nargs='+', default=['hk', 'us'], choices=('hk', 'us'))
    parser.add_argument('--placebos', type=int, default=PLACEBOS)
    parser.add_argument('--no-ledger', action='store_true')
    parser.add_argument('--out', type=Path, default=REPO / 'docs/research/2026-12-07-hk-us-qlib-linear-ablation-results.json')
    args = parser.parse_args(argv)

    outputs = {}
    for m in args.markets:
        res = run_market_ablation(m, args.root, placebos=args.placebos)
        if not args.no_ledger:
            res['ledger_row'] = append_to_ledger(res, args.ledger)
        outputs[m] = res
        print(json.dumps({
            'market': m,
            'trials_tested': res['trials_tested'],
            'verdict': res['verdict'],
            'best_cell': res['best_cell'],
        }, ensure_ascii=False))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(outputs, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
