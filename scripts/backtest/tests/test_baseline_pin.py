"""Unit tests for scripts.backtest.baseline_pin."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from scripts.backtest import baseline_pin


class TestBaselinePin(unittest.TestCase):
    def test_pin_creates_verified_snapshot_and_load_succeeds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "quant_targets.json"
            payload = {"rule": {"name": "mom_ls_invvol_v1"}, "weights": {"AAPLBUSDT": 0.1}}
            raw = (json.dumps(payload, indent=2) + "\n").encode("utf-8")
            src.write_bytes(raw)
            expected_sha = hashlib.sha256(raw).hexdigest()

            snap = baseline_pin.pin_json_snapshot(src, root / "pins")
            dst = Path(snap["path"])
            self.assertEqual(dst.name, f"quant_targets-{expected_sha[:12]}.json")
            self.assertEqual(snap["sha256"], expected_sha)
            self.assertEqual(snap["short_sha"], expected_sha[:12])
            self.assertEqual(snap["size"], len(raw))
            self.assertEqual(dst.read_bytes(), raw)
            self.assertEqual(baseline_pin.load_pinned_json(dst, expected_sha), payload)
            self.assertEqual(baseline_pin.load_pinned_json(dst, expected_sha.upper()), payload)

            # Re-pinning identical source bytes is idempotent.
            again = baseline_pin.pin_json_snapshot(src, root / "pins")
            self.assertEqual(again["path"], str(dst))
            self.assertEqual(again["sha256"], expected_sha)
            self.assertEqual(list((root / "pins").iterdir()), [dst])

    def test_pin_refuses_to_overwrite_drifted_existing_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "baseline.json"
            src.write_text('{"k": 1}\n', encoding="utf-8")
            snap = baseline_pin.pin_json_snapshot(src, root / "pins")
            dst = Path(snap["path"])
            dst.write_text('{"k": 999}\n', encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "drifted"):
                baseline_pin.pin_json_snapshot(src, root / "pins")
            self.assertEqual(dst.read_text(encoding="utf-8"), '{"k": 999}\n')

    def test_pin_rejects_missing_or_invalid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                baseline_pin.pin_json_snapshot(root / "missing.json", root / "pins")
            bad = root / "broken.json"
            bad.write_text("{not json", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                baseline_pin.pin_json_snapshot(bad, root / "pins")
            self.assertFalse((root / "pins").exists())

    def test_load_pinned_json_rejects_hash_drift_and_bad_digest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "cfg.json"
            src.write_text('{"stop": 0.2}\n', encoding="utf-8")
            snap = baseline_pin.pin_json_snapshot(src, root / "pins")
            dst = Path(snap["path"])

            with self.assertRaisesRegex(ValueError, "64-character"):
                baseline_pin.load_pinned_json(dst, snap["short_sha"])

            dst.write_text('{"stop": 0.1}\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                baseline_pin.load_pinned_json(dst, snap["sha256"])


if __name__ == "__main__":
    unittest.main()
