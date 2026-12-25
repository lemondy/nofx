"""Create stopped S2 paper trader for Cross-Asset TSMOM_LONG_CASH_VOL15 (`cross_asset`).

Default is read-only dry-run. Pass ``--apply`` to create:
  1. Isolated Paper Futures exchange (``fq-cross-asset-tsmom-lc``, 10,000 USD, 1x, 5bp/2bp/3bp)
  2. Paper-only factor_quant strategy (`market="cross_asset"`, Yahoo daily pricing,
     long-only, zero stops, zero dd-scale, pointing to `cross_asset/quant_targets_tsmom_lc.json`)
  3. Stopped trader (`is_running=0, run_version=0`) ready to start in Qora UI
  4. Entry in `data/promotion/fq_pairs.json` (`fq-cross-asset-tsmom-lc`)

Takes an atomic SQLite online backup before mutating `data/data.db`.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import uuid

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = REPO_ROOT / "data/data.db"
DEFAULT_FM_ROOT = REPO_ROOT / "data/factor_mining"
DEFAULT_PROMOTION_DIR = REPO_ROOT / "data/promotion"

SOURCE_TRADER_NAME = "因子量化-美股-LONG100动量（模拟）"
LIVE_TRADER_NAME = "因子量化-美股（实盘）"
NEW_TRADER_NAME = "因子量化-跨资产-TSMOM_LC（模拟）"
NEW_ACCOUNT_NAME = "fq-cross-asset-tsmom-lc"
PAIR_ID = "fq-cross-asset-tsmom-lc"
TARGET_REL = "cross_asset/quant_targets_tsmom_lc.json"


def _utc_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with open(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        tmp_path.replace(path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _backup_sqlite(db_path: Path, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dst_path = backup_dir / f"data.db.pre-{PAIR_ID}-{stamp}.sqlite"
    src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    dst = sqlite3.connect(str(dst_path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return dst_path


def build_strategy_config(base_config_json: str, targets_path: Path) -> str:
    cfg = json.loads(base_config_json)
    cfg["strategy_type"] = "factor_quant"
    cfg["factor_quant_config"] = {
        "market": "cross_asset",
        "horizon": 0,
        "leverage": 1,
        "max_stale_days": 5,
        "long_stop_pct": 0.0,
        "short_stop_pct": 0.0,
        "us_fee_bps": 5.0,
        "us_slippage_bps": 3.0,
        "targets_path": str(targets_path),
        "regime_tilt": False,
        "rolling_exit": False,
        "vol_adaptive_stop": False,
        "drawdown_scale": False,
    }
    return json.dumps(cfg, ensure_ascii=False)


def apply_registration(*, db_path: Path, fm_root: Path, promotion_dir: Path, apply: bool) -> dict:
    targets_path = fm_root / TARGET_REL
    if not targets_path.exists():
        raise FileNotFoundError(f"Targets file not found: {targets_path}")
    targets_doc = json.loads(targets_path.read_text(encoding="utf-8"))
    as_of = str(targets_doc.get("as_of") or datetime.now(timezone.utc).strftime("%Y-%m-%d"))

    ro = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    ro.row_factory = sqlite3.Row
    try:
        existing = ro.execute("SELECT id, exchange_id, strategy_id FROM traders WHERE name = ?", (NEW_TRADER_NAME,)).fetchone()
        src = ro.execute(
            "SELECT t.*, s.config AS st_config FROM traders t JOIN strategies s ON t.strategy_id = s.id WHERE t.name = ?",
            (SOURCE_TRADER_NAME,),
        ).fetchone()
        live = ro.execute("SELECT id FROM traders WHERE name = ?", (LIVE_TRADER_NAME,)).fetchone()
    finally:
        ro.close()

    if src is None:
        raise ValueError(f"Source template trader not found: {SOURCE_TRADER_NAME}")

    strategy_cfg_str = build_strategy_config(src["st_config"], targets_path)
    paper_cfg_str = json.dumps(
        {"initial_balance": 10000.0, "taker_fee_bps": 5, "maker_fee_bps": 2, "slippage_bps": 3, "default_leverage": 1},
        ensure_ascii=False,
    )
    now_iso = _utc_iso()

    if existing is not None:
        plan = {
            "status": "already_exists",
            "trader_id": existing["id"],
            "exchange_id": existing["exchange_id"],
            "strategy_id": existing["strategy_id"],
            "trader_name": NEW_TRADER_NAME,
            "targets_path": str(targets_path),
            "as_of": as_of,
            "applied": False,
        }
        if not apply:
            return plan
    else:
        ex_id = str(uuid.uuid4())
        st_id = str(uuid.uuid4())
        user_id = str(src["user_id"])
        trader_id = f"{ex_id[:8]}_{user_id}_glm_{uuid.uuid4()}"
        plan = {
            "status": "planned",
            "trader_id": trader_id,
            "exchange_id": ex_id,
            "strategy_id": st_id,
            "trader_name": NEW_TRADER_NAME,
            "user_id": user_id,
            "ai_model_id": str(src["ai_model_id"]),
            "live_trader_id": str(live["id"]) if live is not None else "",
            "targets_path": str(targets_path),
            "as_of": as_of,
            "applied": False,
        }
        if not apply:
            return plan

        backup_path = _backup_sqlite(db_path, promotion_dir / "backups")
        plan["backup"] = str(backup_path)
        rw = sqlite3.connect(str(db_path))
        try:
            with rw:
                rw.execute(
                    """
                    INSERT INTO exchanges (
                      id, exchange_type, account_name, user_id, name, type, enabled,
                      api_key, secret_key, passphrase, testnet,
                      hyperliquid_wallet_addr, hyperliquid_unified_account,
                      aster_user, aster_signer, aster_private_key,
                      lighter_wallet_addr, lighter_private_key, lighter_api_key_private_key, lighter_api_key_index,
                      created_at, updated_at, paper_config
                    ) VALUES (?, 'paper', ?, ?, 'Paper Cross-Asset (模拟盘)', 'paper', 1,
                      '', '', '', 0, '', 1, '', '', '', '', '', '', 0, ?, ?, ?)
                    """,
                    (ex_id, NEW_ACCOUNT_NAME, user_id, now_iso, now_iso, paper_cfg_str),
                )
                rw.execute(
                    """
                    INSERT INTO strategies (
                      id, user_id, name, description, is_active, is_default, is_public,
                      config_visible, config, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 0, 0, 0, 1, ?, ?, ?)
                    """,
                    (
                        st_id,
                        user_id,
                        NEW_TRADER_NAME,
                        "跨资产 9 资产 TSMOM_LONG_CASH_VOL15（无杠杆不做空，Yahoo 日线计价，纯模拟盘 paper-only，28d 调仓）",
                        strategy_cfg_str,
                        now_iso,
                        now_iso,
                    ),
                )
                rw.execute(
                    """
                    INSERT INTO traders (
                      id, user_id, name, ai_model_id, exchange_id, strategy_id,
                      initial_balance, scan_interval_minutes, is_running, is_cross_margin,
                      show_in_competition, created_at, updated_at,
                      btc_eth_leverage, altcoin_leverage, trading_symbols,
                      use_coin_pool, use_oi_top, custom_prompt, override_base_prompt,
                      system_prompt_template, run_version
                    ) VALUES (?, ?, ?, ?, ?, ?, 10000.0, 15, 0, 0, 0, ?, ?, 1, 1, '', 0, 0, '', 0, 'default', 0)
                    """,
                    (trader_id, user_id, NEW_TRADER_NAME, str(src["ai_model_id"]), ex_id, st_id, now_iso, now_iso),
                )
            plan["status"] = "created"
            plan["applied"] = True
        finally:
            rw.close()

    fq_path = promotion_dir / "fq_pairs.json"
    doc = json.loads(fq_path.read_text(encoding="utf-8")) if fq_path.exists() else {"note": "", "pairs": []}
    pairs = doc.setdefault("pairs", [])
    if not any(isinstance(p, dict) and p.get("id") == PAIR_ID for p in pairs):
        pairs.append({
            "id": PAIR_ID,
            "title": "跨资产 TSMOM_LONG_CASH_VOL15 S2 对照观测（纯模拟）",
            "market": "cross_asset",
            "prereg": "docs/research/2026-12-20-cross-asset-tsmom-voltarget-prereg.md",
            "control_trader_id": str(live["id"]) if live is not None else "",
            "live_trader_id": str(live["id"]) if live is not None else "",
            "candidate_trader_id": plan["trader_id"],
            "candidate_strategy_id": plan["strategy_id"],
            "candidate_targets": f"data/factor_mining/{TARGET_REL}",
            "start_as_of": as_of,
            "created_at": now_iso,
            "last_candidate_as_of": as_of,
            "candidate_run_id": targets_doc.get("run_id"),
            "note": "纯 paper-only Go cross_asset 经纪（Yahoo 日线计价），已在 DB 创建为停止状态（is_running=0）；重启 Go 后端后即可在 Qora UI 启动",
        })
        _atomic_write_json(fq_path, doc)
        plan["fq_pairs_updated"] = True
    return plan


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Create stopped cross-asset TSMOM_LC paper trader")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--fm-root", type=Path, default=DEFAULT_FM_ROOT)
    ap.add_argument("--promotion-dir", type=Path, default=DEFAULT_PROMOTION_DIR)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    print(json.dumps(apply_registration(db_path=args.db, fm_root=args.fm_root, promotion_dir=args.promotion_dir, apply=bool(args.apply)), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
