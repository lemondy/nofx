"""Tests for HK & US Qlib LinearModel ablation study."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from scripts.factor_mining import qlib_kernel, qlib_linear_ablation_study as study
from scripts.factor_mining.tests.synth import write_market


class LinearAblationStudyTests(unittest.TestCase):
    def test_prereg_hash_matches(self):
        self.assertEqual(study.guard_prereg(), study.PREREG_SHA256)

    def test_classify_cell_verdict_tiers(self):
        good_lm = {
            'val_neutral': {'rank_ic': 0.02, 'nw_t': 2.1},
            'val_raw': {'rank_ic': 0.015, 'nw_t': 1.8},
            'val_tradable': {'rank_ic': 0.018, 'nw_t': 1.7},
        }
        v_pass, c_pass = study._classify_cell(
            market='hk',
            lm_summary=good_lm,
            linear_nt={'sharpe': 1.2, 'total_return': 0.15},
            ens_nt={'sharpe': -0.5, 'total_return': -0.10},
            base_nt={'sharpe': 0.6, 'total_return': 0.08},
            paired_ens={'mean_diff_bps': 10.0, 'z_week': 2.4},
            paired_base={'mean_diff_bps': 4.0, 'z_week': 1.9},
            placebo_p=0.01,
        )
        self.assertEqual(v_pass, 'pass')
        self.assertTrue(all(c_pass.values()))

        # Partial: beats ensemble cleanly and positive IC, but trails momentum baseline
        v_part, _ = study._classify_cell(
            market='hk',
            lm_summary=good_lm,
            linear_nt={'sharpe': 0.3, 'total_return': 0.03},
            ens_nt={'sharpe': -1.0, 'total_return': -0.15},
            base_nt={'sharpe': 1.8, 'total_return': 0.30},
            paired_ens={'mean_diff_bps': 8.0, 'z_week': 2.0},
            paired_base={'mean_diff_bps': -9.0, 'z_week': -2.1},
            placebo_p=0.30,
        )
        self.assertEqual(v_part, 'partial')

        # US requires positive val_tradable rank_ic for pass
        v_us_part, c_us = study._classify_cell(
            market='us',
            lm_summary={**good_lm, 'val_tradable': {'rank_ic': -0.005, 'nw_t': -0.3}},
            linear_nt={'sharpe': 1.1, 'total_return': 0.12},
            ens_nt={'sharpe': -0.4, 'total_return': -0.05},
            base_nt={'sharpe': 0.5, 'total_return': 0.05},
            paired_ens={'mean_diff_bps': 6.0, 'z_week': 1.9},
            paired_base={'mean_diff_bps': 3.0, 'z_week': 1.7},
            placebo_p=0.02,
        )
        self.assertFalse(c_us['ic_ok'])
        self.assertEqual(v_us_part, 'partial')

    def test_include_fundamentals_false_skips_fund_features(self):
        qlib_py = qlib_kernel.find_qlib_python()
        if not qlib_py:
            self.skipTest('.venv-qlib not present')
        with tempfile.TemporaryDirectory() as root:
            write_market(root, market='us', rows=260, columns=25, seed=31)
            out = qlib_kernel.run_qlib_market(
                'us',
                root=root,
                horizon=5,
                include_fundamentals=False,
                seed=31,
                save_outputs=False,
            )
            self.assertEqual(out['summary']['market'], 'us')
            self.assertLessEqual(out['summary']['feature_count'], 160)
            self.assertTrue(out['summary']['split']['holdout_sealed'])

    def test_run_market_ablation_end_to_end_synthetic(self):
        qlib_py = qlib_kernel.find_qlib_python()
        if not qlib_py:
            self.skipTest('.venv-qlib not present')
        with tempfile.TemporaryDirectory() as root:
            write_market(root, market='hk', rows=260, columns=20, seed=41)
            # Shrink grid dynamically in test via monkeypatch only of market grid? Run full 3-horizon small synthetic!
            res = study.run_market_ablation('hk', Path(root), placebos=3, seed=41)
            self.assertEqual(res['track'], 'fq_hk')
            self.assertEqual(res['trials_tested'], 3)
            self.assertEqual([c['horizon'] for c in res['cells']], [5, 10, 20])
            for c in res['cells']:
                self.assertIn('linear_nt', c)
                self.assertIn('ensemble_nt', c)
                self.assertIn('paired_vs_ensemble', c)
                self.assertEqual(c['placebo']['n'], 3)


if __name__ == '__main__':
    unittest.main()
