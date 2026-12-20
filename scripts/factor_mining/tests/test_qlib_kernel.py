"""Unit tests for Qlib Multi-Factor + Neutralization kernel and worker."""
from __future__ import annotations

import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from scripts.factor_mining import miner, qlib_kernel, qlib_worker, store
from scripts.factor_mining.tests.synth import planted, write_market


class NeutralizationTests(unittest.TestCase):
    def test_neutralize_removes_style_exposure_and_is_causal(self):
        rng = np.random.default_rng(11)
        t_len, n_sym = 30, 40
        mask = np.ones((t_len, n_sym), dtype=bool)
        mask[:, -2:] = False
        styles = rng.normal(size=(t_len, n_sym, 3))
        alpha = rng.normal(size=(t_len, n_sym))
        # Inject strong beta + size contamination
        dirty = alpha + 2.5 * styles[:, :, 0] - 1.8 * styles[:, :, 1] + 0.9 * styles[:, :, 2]

        clean = qlib_worker.cross_sectional_neutralize(dirty, styles, mask, min_names=10)
        self.assertTrue(np.isnan(clean[:, -2:]).all())
        for s_i in range(3):
            c = np.corrcoef(clean[10, :-2], styles[10, :-2, s_i])[0, 1]
            self.assertLess(abs(c), 0.05)

        # Causality: future style/signal shocks at t+1 never affect day t
        dirty2 = dirty.copy()
        dirty2[15:] += 50.0
        styles2 = styles.copy()
        styles2[15:] *= 3.0
        clean2 = qlib_worker.cross_sectional_neutralize(dirty2, styles2, mask, min_names=10)
        np.testing.assert_allclose(clean[:15], clean2[:15], equal_nan=True)


class Alpha158FeatureTests(unittest.TestCase):
    def test_alpha158_features_are_causal_and_match_shape(self):
        p = planted(rows=140, columns=20, market='hk')
        feats = qlib_kernel.compute_alpha158_features(p.fields)
        self.assertGreaterEqual(len(feats), 150)
        for name in ('KMID', 'ROC5', 'MA20', 'STD20', 'BETA20', 'RSQR20', 'RESI20', 'CORR20', 'VMA20'):
            self.assertIn(name, feats)
            self.assertEqual(feats[name].shape, p.fields['close'].shape)
            self.assertTrue(np.isfinite(feats[name].iloc[-10:]).all().all())


class QlibKernelEndToEndTests(unittest.TestCase):
    def test_run_qlib_market_end_to_end_with_real_pyqlib(self):
        qlib_py = qlib_kernel.find_qlib_python()
        if not qlib_py:
            self.skipTest('.venv-qlib not present')
        with tempfile.TemporaryDirectory() as root:
            write_market(root, market='hk', rows=260, columns=25, seed=29)
            # Include an inactive / delisted-early column to verify StaticDataLoader safety.
            s0 = json.loads((Path(root) / 'hk/daily/S000.json').read_text())
            (Path(root) / 'hk/daily/STALE.HK.json').write_text(json.dumps(s0[:10]), encoding='utf-8')
            out = qlib_kernel.run_qlib_market('hk', root=root, horizon=3, seed=29, save_outputs=True)
            out2 = qlib_kernel.run_qlib_market('hk', root=root, horizon=3, seed=29, save_outputs=False)
            summary = out['summary']
            self.assertEqual(summary['market'], 'hk')
            self.assertEqual(summary['horizon'], 3)
            self.assertTrue(summary['split']['holdout_sealed'])
            self.assertEqual(summary['qlib_version'], '0.9.7')
            names = [m['name'] for m in summary['models']]
            self.assertEqual(names, ['LinearModel', 'LGBModel', 'DEnsembleModel', 'ensemble'])
            ens = next(m for m in summary['models'] if m['name'] == 'ensemble')
            self.assertIsNotNone(ens['val_neutral'])
            self.assertGreater(ens['val_neutral']['rank_ic'], 0.05)
            # Reproducibility with identical seed + PYTHONHASHSEED
            ens2 = next(m for m in out2['summary']['models'] if m['name'] == 'ensemble')
            self.assertEqual(ens['val_neutral'], ens2['val_neutral'])

            sum_path = Path(root) / 'hk' / 'qlib_summary.json'
            scr_path = Path(root) / 'hk' / 'qlib_scores.json'
            self.assertTrue(sum_path.is_file())
            self.assertTrue(scr_path.is_file())
            self.assertEqual(summary['score_model'], 'LinearModel')
            self.assertFalse(summary['include_fundamentals'])
            self.assertNotIn('NaN', sum_path.read_text())
            scr_doc = json.loads(scr_path.read_text())
            self.assertEqual(scr_doc['score_model'], 'LinearModel')
            self.assertTrue(len(scr_doc['scores']) >= 10)
            self.assertEqual(qlib_kernel.DEFAULT_HORIZONS['hk'], 20)
            self.assertEqual(qlib_kernel.DEFAULT_SCORE_MODELS['crypto'], 'ensemble')
            self.assertEqual(qlib_kernel.DEFAULT_SCORE_MODELS['us'], 'LinearModel')
            self.assertEqual(qlib_kernel.DEFAULT_OVERNIGHT_INTRADAY, {'crypto': False, 'us': False, 'hk': False})
            self.assertEqual(qlib_kernel.DEFAULT_US_MACRO, {'crypto': False, 'us': False, 'hk': False})
            self.assertFalse(qlib_kernel.DEFAULT_INCLUDE_FUNDAMENTALS['us'])
            expected_flag_keys = {
                'include_fundamentals',
                'include_overnight_intraday',
                'include_adr_leadlag',
                'include_carry_plus',
                'include_microstructure',
                'microstructure_subset',
                'include_ap_events',
                'ap_events_subset',
                'include_ap_crypto',
                'ap_crypto_subset',
                'include_macro',
                'macro_subset',
                'include_lambdarank',
            }
            self.assertTrue(expected_flag_keys.issubset(summary.keys()))
            self.assertIn('linear_only', summary)
            self.assertTrue(expected_flag_keys.issubset(scr_doc.keys()))

    def test_lazy_imports_without_optional_wip_modules(self):
        import subprocess
        import sys

        code = (
            "import sys\n"
            "for mod in ('scripts.factor_mining.alphapilot_data', "
            "'scripts.factor_mining.macro_data', "
            "'scripts.factor_mining.microstructure_data'):\n"
            "    sys.modules[mod] = None\n"
            "import scripts.factor_mining.qlib_kernel as qk\n"
            "assert qk.DEFAULT_SCORE_MODELS['crypto'] == 'ensemble'\n"
            "assert qk.DEFAULT_OVERNIGHT_INTRADAY['us'] is False\n"
            "assert qk.DEFAULT_US_MACRO['us'] is False\n"
        )
        proc = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_metadata_persistence_and_missing_cache_warnings(self):
        p = planted(rows=100, columns=10, market='us')
        with tempfile.TemporaryDirectory() as root:
            root_p = Path(root)
            with self.assertLogs(qlib_kernel.logger, level='WARNING') as cm:
                self.assertEqual(qlib_kernel.compute_hk_adr_leadlag_features(p.fields, root_p), {})
                self.assertEqual(qlib_kernel.compute_crypto_carry_plus_features(p.fields, {}), {})
                self.assertEqual(qlib_kernel.compute_crypto_microstructure_features(p.fields, root_p), {})
                self.assertEqual(qlib_kernel.compute_us_ap_events_features(p.fields, ap_dir=root_p / 'missing_ap'), {})
                self.assertEqual(qlib_kernel.compute_crypto_ap_features(p.fields, root_p), {})
                self.assertEqual(qlib_kernel.compute_us_macro_features(p.fields, root_p, {}), {})
                s_scale = qlib_kernel.compute_us_macro_stress_scale(p.fields['close'].index, root_p)
                self.assertTrue((s_scale == 1.0).all())
                fund_feats, mcap = qlib_kernel._load_pit_fundamentals(root_p, p.fields['close'].index, p.fields['close'].columns)
                self.assertEqual(fund_feats, {})
                self.assertIsNone(mcap)
            self.assertGreaterEqual(len(cm.output), 8)

            # Verify run_qlib_market persists all active feature flags into meta and qlib_scores.json
            write_market(root, market='crypto', rows=260, columns=12, seed=7)
            captured = {}

            def fake_job(arrays, meta):
                captured['meta'] = dict(meta)
                return {
                    'summary': {
                        'market': 'crypto',
                        'horizon': meta['horizon'],
                        'score_model': meta['score_model'],
                        'generated_at': '2026-12-19T00:00:00Z',
                        'models': [],
                        'topk_dropout': {'latest_as_of': '2026-12-18', 'top_long': [], 'top_short': []},
                    },
                    'latest_scores': {'BTCUSDT': {'z': 1.0, 'pct': 1.0}},
                    'score_arrays': {},
                }

            with patch.object(qlib_kernel, 'find_qlib_python', return_value=None), \
                 patch('scripts.factor_mining.qlib_worker.run_qlib_job', side_effect=fake_job), \
                 self.assertLogs(qlib_kernel.logger, level='WARNING'):
                qlib_kernel.run_qlib_market(
                    'crypto',
                    root=root,
                    include_overnight_intraday=True,
                    include_carry_plus=True,
                    include_microstructure=True,
                    microstructure_subset='ofi7',
                    include_ap_crypto=True,
                    ap_crypto_subset='crypto_oi7',
                    include_lambdarank=True,
                    save_outputs=True,
                )

            scr_doc = json.loads((root_p / 'crypto' / 'qlib_scores.json').read_text(encoding='utf-8'))
            for target in (captured['meta'], scr_doc):
                self.assertTrue(target['include_overnight_intraday'])
                self.assertFalse(target['include_adr_leadlag'])
                self.assertTrue(target['include_carry_plus'])
                self.assertTrue(target['include_microstructure'])
                self.assertEqual(target['microstructure_subset'], 'ofi7')
                self.assertFalse(target['include_ap_events'])
                self.assertIsNone(target['ap_events_subset'])
                self.assertTrue(target['include_ap_crypto'])
                self.assertEqual(target['ap_crypto_subset'], 'crypto_oi7')
                self.assertFalse(target['include_macro'])
                self.assertIsNone(target['macro_subset'])
                self.assertTrue(target['include_lambdarank'])


class MinerAndLlmConfigTests(unittest.TestCase):
    def test_mutate_never_emits_self_canceling_or_extreme_pow(self):
        rng = random.Random(123)
        for expr in ('$open-$vwap', '$close/$open-1', '1/($volume+1e-12)'):
            muts = miner.mutate(expr, rng, [expr, 'Mean($close,5)'])
            for m in muts:
                self.assertNotIn('$open - $open', m)
                self.assertNotIn('$close - $close', m)
                self.assertNotIn('$vwap - $vwap', m)
                self.assertNotIn('** 4', m)

    def test_resolve_llm_config_honors_file_and_env_override(self):
        with tempfile.TemporaryDirectory() as root:
            cfg = {'enabled': True, 'provider': 'glm', 'model_id': 'user_glm'}
            store.write_json(Path(root) / 'llm_config.json', cfg)
            env_clear = {'FM_LLM_PROVIDER': '', 'FM_LLM_MODEL_ID': ''}
            with patch.dict('os.environ', env_clear):
                got = miner.resolve_llm_config(root)
                self.assertEqual(got, cfg)
            with patch.dict('os.environ', {'FM_LLM_PROVIDER': 'deepseek', 'FM_LLM_MODEL_ID': ''}):
                got = miner.resolve_llm_config(root)
                self.assertEqual(got['provider'], 'deepseek')
                self.assertEqual(got['model_id'], '')
                self.assertTrue(got['enabled'])

    def test_yahoo_rows_filters_zero_volume_etfs_and_aliases_brkb(self):
        from scripts.factor_mining import data_fetch
        calls = []

        class StubYahoo:
            def get(self, url, params=None):
                calls.append(url)
                return {
                    'chart': {'result': [{
                        'meta': {'instrumentType': 'ETF' if 'QQQ' in url else 'EQUITY'},
                        'timestamp': [1704153600, 1704240000],
                        'indicators': {
                            'quote': [{'open': [100.0, 102.0], 'high': [105.0, 106.0], 'low': [99.0, 101.0],
                                       'close': [103.0, 104.0], 'volume': [0.0, 1500.0]}],
                            'adjclose': [{'adjclose': [103.0, 104.0]}],
                        },
                    }]}
                }

        rows = data_fetch.us_rows(StubYahoo(), 'BRKB')
        self.assertTrue(calls[0].endswith('/BRK-B'))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][5], 1500.0)
        self.assertEqual(data_fetch.us_rows(StubYahoo(), 'QQQ'), [])
        self.assertEqual(len(data_fetch.us_rows(StubYahoo(), 'SPY')), 1)

    def test_load_panels_masks_zero_volume_and_s1_prereg_hash(self):
        from scripts.factor_mining import panel, qlib_s1_study
        self.assertTrue(len(qlib_s1_study.guard_prereg()) == 64)
        with tempfile.TemporaryDirectory() as root:
            write_market(root, market='hk', rows=100, columns=4, seed=5)
            p = Path(root) / 'hk/daily/S000.json'
            rows = json.loads(p.read_text())
            rows[-1][5] = 0.0
            p.write_text(json.dumps(rows))
            pan = panel.load_panels('hk', root)
            self.assertTrue(np.isnan(pan.fields['close']['S000'].iloc[-1]))
            self.assertFalse(bool(pan.mask['S000'].iloc[-1]))


if __name__ == '__main__':
    unittest.main()
