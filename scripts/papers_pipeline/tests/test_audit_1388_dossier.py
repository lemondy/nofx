"""Unit tests for scripts.papers_pipeline.audit_1388_dossier."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audit_1388_dossier as a1388  # noqa: E402


SAMPLE_RAW_YAML = """meta:
  source: "ssrn"
  id: "7219938"
  title: "Hybrid Momentum Strategy"
  authors: ["A. Author", "B. Author"]
  year: 2025
  venue: "SSRN"
  pdf_path: "/Volumes/homes/liz/nofx_data/papers/example.pdf"
  pages_read: "1-12"
classification:
  domain: factor
  has_explicit_rules: true
  rule_locations: ["p.4 Eq.(1)"]
strategy:
  name: "混合动量与反转"
  markets: ["us_equity"]
  timeframe: "前一周收益形成信号；基准持有4周，期满重新选股。"
  universe: "74只 S&P 500 股票"
  data_required:
    - {name: "Adjusted Close", freq: "周频", source_hint: "Yahoo"}
signals:
  - name: "1周收益"
    formula: "r_{t-1}"
entry_rules:
  - "Top/Bottom quintile"
exit_rules:
  - "4周持有后平仓"
position_sizing: "等权"
risk_rules:
  - "无杠杆"
results_reported:
  - {metric: "Sharpe", value: "1.10"}
caveats:
  - "样本期2004-2024"
notes: "extra text that should be stripped"
"""


class TestAudit1388Dossier(unittest.TestCase):
    def test_compact_card_yaml_preserves_rules_and_strips_metadata(self) -> None:
        compact = a1388.compact_card_yaml(SAMPLE_RAW_YAML)
        self.assertIn("data_required:", compact)
        self.assertIn("signals:", compact)
        self.assertIn("entry_rules:", compact)
        self.assertIn("results_reported:", compact)
        self.assertIn("caveats:", compact)
        self.assertNotIn("authors:", compact)
        self.assertNotIn("pdf_path:", compact)
        self.assertNotIn("rule_locations:", compact)
        self.assertNotIn("notes:", compact)

    def test_classify_s05_handles_cjk_weeks_and_ticker_vs_tick(self) -> None:
        hmc_card = {
            "raw_text": SAMPLE_RAW_YAML,
            "timeframe": "前一周收益形成信号；基准持有4周，期满重新选股。",
            "universe": "S&P 500 74只股票",
            "title": "Hybrid Momentum",
            "markets": ["us_equity"],
            "domain": "factor",
            "entry_text": "",
            "results_text": "Sharpe 1.10",
            "caveats_text": "",
        }
        bucket, us_hint = a1388.classify_s05_card(hmc_card)
        self.assertEqual(bucket, "deep_audit_candidates")
        self.assertTrue(us_hint)

        # Ensure substring "ticker" does not trigger \btick\b intraday filter
        ticker_card = dict(hmc_card, timeframe="周度调仓、持有一周；ticker方案为2005-2020。")
        self.assertEqual(a1388.classify_s05_card(ticker_card)[0], "deep_audit_candidates")

        # Ensure explicit "分钟级" is filtered as intraday
        minute_card = dict(hmc_card, timeframe="分钟级；每期预测下一分钟价格。")
        self.assertEqual(a1388.classify_s05_card(minute_card)[0], "auto_intraday_or_micro")

        # Ensure SEC 10-K data requirement is filtered as external fundamental
        sec_card = {
            **hmc_card,
            "raw_text": "strategy:\n  data_required:\n    - {name: 'SEC 10-K net income', freq: 'quarterly'}\nsignals:\n  - name: x",
        }
        self.assertEqual(a1388.classify_s05_card(sec_card)[0], "auto_ext_fund_macro_alt")

    def test_export_validate_and_merge_roundtrip(self) -> None:
        cards = []
        # 28 deep + 12 auto = 40 total
        for i in range(40):
            if i < 28:
                tf = "日频收盘计算，每日调仓"
                rel = f"arxiv/2401.{i:05d}.yaml"
            else:
                tf = "分钟级日内微结构执行"
                rel = f"ssrn/{7000000 + i}.yaml"
            raw = SAMPLE_RAW_YAML.replace("前一周收益形成信号；基准持有4周，期满重新选股。", tf)
            cards.append(
                {
                    "rel_path": rel,
                    "title": f"Title {i}",
                    "strategy_name": f"Strat {i}",
                    "domain": "portfolio",
                    "markets": ["us_equity"],
                    "timeframe": tf,
                    "universe": "S&P 500",
                    "entry_text": "",
                    "results_text": "2000-2020 Sharpe 1.2",
                    "caveats_text": "",
                    "raw_text": raw,
                    "triage_score": 8,
                }
            )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            report_path = tmp_dir / "report.md"
            with mock.patch.object(a1388, "EXPECTED_TOTAL", 40):
                summary = a1388.build_manifest_and_shards(cards, out_dir=tmp_dir)
                self.assertEqual(summary["total"], 40)
                self.assertEqual(summary["deep_audit_candidates"], 28)

                manifest = json.loads((tmp_dir / "manifest_1388.json").read_text(encoding="utf-8"))
                for shard_id in range(1, a1388.SHARD_COUNT + 1):
                    shard_entries = [m for m in manifest if m["shard"] == shard_id]
                    self.assertEqual(len(shard_entries), 2)
                    payload = []
                    for pos, meta in enumerate(shard_entries):
                        is_exec = (shard_id == 1 and pos == 0)
                        payload.append(
                            {
                                "rel_path": meta["rel_path"],
                                "status": "executable_fq_us" if is_exec else "disqualified_non_ohlcv",
                                "mechanism_bucket": "volatility_scaling" if is_exec else "macro_ext",
                                "strategy_name": meta["strategy_name"],
                                "data_match": "US daily OHLCV",
                                "exact_formula_summary": "w_t = signal / sigma_t" if is_exec else "",
                                "nofx_incremental_hook": "overlay weight · test" if is_exec else "",
                                "rejection_reason": "" if is_exec else "Needs Compustat",
                                "novelty_vs_ledger": "Novel vs K=1..15",
                                "priority_tier": "P1_high" if is_exec else "N/A",
                                "caveats_key": "No caveat",
                            }
                        )
                    (tmp_dir / f"audit_shard_{shard_id}.json").write_text(
                        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
                    )

                (tmp_dir / "audit_rescues.json").write_text(
                    json.dumps(
                        [
                            {
                                "rel_path": f"ssrn/{7000000 + 28}.yaml",
                                "status": "executable_both",
                                "mechanism_bucket": "rescued_vol_cap",
                                "strategy_name": "Rescued ETF Vol Control",
                                "data_match": "Daily ETF close",
                                "exact_formula_summary": "w = min(1, 0.07/sigma_11) * w_tgt",
                                "nofx_incremental_hook": "11d cov vol cap overlay",
                                "rejection_reason": "",
                                "novelty_vs_ledger": "Spotcheck rescue",
                                "priority_tier": "P2_medium",
                                "caveats_key": "AGG proxied by TLT",
                            }
                        ],
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )

                merged = a1388.merge_shards(audit_dir=tmp_dir, report_path=report_path)
                self.assertEqual(len(merged), 40)
                report_txt = report_path.read_text(encoding="utf-8")
                self.assertNotIn("\u00b7", report_txt)
                self.assertIn("40 / 40", report_txt)
                self.assertIn("s05_spotcheck_rescued", report_txt)
                exec_list = json.loads((tmp_dir / "audit_1388_executable.json").read_text(encoding="utf-8"))
                self.assertEqual(len(exec_list), 2)
                self.assertNotIn("\u00b7", exec_list[0]["nofx_incremental_hook"])


if __name__ == "__main__":
    unittest.main()
