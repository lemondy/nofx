import json
import tempfile
import unittest
from pathlib import Path

from scripts.backtest import evolution_ledger as ledger


def row(stage='S1', verdict='fail', **extra):
    base = dict(baseline_version='h0', change_type='B', stage=stage, idea_id='i', verdict=verdict)
    return {**base, **extra}


class EvolutionLedgerTest(unittest.TestCase):
    def test_k_counts_non_invalid_s1_per_track(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ledger.jsonl'
            a = ledger.append_event(path, 'crypto_llm', lambda k, _: row())
            b = ledger.append_event(path, 'crypto_llm', lambda k, _: row(verdict='invalid'))
            c = ledger.append_event(path, 'crypto_llm', lambda k, _: row(verdict='screen_pass'))
            d = ledger.append_event(path, 'us_llm', lambda k, _: row())
            e = ledger.append_event(path, 'crypto_llm', lambda k, _: row(stage='S2', verdict='promote'))
            self.assertEqual([a['K'], b['K'], c['K'], d['K'], e['K']], [1, None, 2, 1, None])
            self.assertEqual(ledger.next_k(ledger.read_rows(path), 'crypto_llm'), 3)

    def test_build_sees_k_before_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ledger.jsonl'
            ledger.append_event(path, 'fq_crypto', lambda k, _: row())
            seen = []
            ledger.append_event(path, 'fq_crypto', lambda k, prev: seen.append((k, len(prev))) or row())
            self.assertEqual(seen, [(2, 1)])

    def test_append_only_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ledger.jsonl'
            ledger.append_event(path, 'crypto_llm', lambda k, _: row(delta=float('inf')))
            first = path.read_bytes()
            with self.assertRaises(ValueError):
                ledger.append_event(path, 'crypto_llm', lambda k, _: row(change_type='Z'))
            with self.assertRaises(ValueError):
                ledger.append_event(path, 'nope', lambda k, _: row())
            self.assertEqual(path.read_bytes(), first)
            self.assertEqual(json.loads(first)['delta'], 'inf')
            path.write_bytes(first + b'{"partial"')
            with self.assertRaises(ValueError):
                ledger.append_event(path, 'crypto_llm', lambda k, _: row())

    def test_hash_chain_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ledger.jsonl'
            # Simulate a legacy unhashed prefix line
            legacy_line = json.dumps(dict(track='fq_us', baseline_version='v0', change_type='B',
                                          stage='S1', idea_id='old', verdict='fail', K=1), separators=(',', ':'))
            path.write_text(legacy_line + '\n', encoding='utf-8')
            r1 = ledger.append_event(path, 'fq_us', lambda k, _: row(idea_id='n1'))
            r2 = ledger.append_event(path, 'fq_us', lambda k, _: row(idea_id='n2'))
            self.assertEqual(r2['prev_hash'], r1['record_hash'])
            ok = ledger.verify_chain(path)
            self.assertTrue(ok['ok'])
            self.assertEqual(ok['legacy_rows'], 1)
            self.assertEqual(ok['chained_rows'], 2)
            # Tamper middle row -> must detect broken hash
            lines = path.read_text(encoding='utf-8').splitlines()
            obj = json.loads(lines[1])
            obj['verdict'] = 'screen_pass'
            lines[1] = json.dumps(obj, separators=(',', ':'))
            path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
            bad = ledger.verify_chain(path)
            self.assertFalse(bad['ok'])
            self.assertEqual(bad['broken_line'], 2)


if __name__ == '__main__':
    unittest.main()
