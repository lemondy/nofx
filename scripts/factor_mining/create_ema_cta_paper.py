"""Create stopped S2 paper observation trader for H2 EMA6/EMA60 Vol20 CTA.

Default is read-only dry-run. Pass ``--apply`` to create:
  1. Isolated Paper Futures exchange (``fq-crypto-ema6-60-vol20``, 10,000 USDT, 3x, 5bp/2bp/3bp)
  2. Cloned factor_quant strategy pointing to ``crypto/quant_targets_ema_cta.json`` (horizon=1)
  3. Stopped trader (``is_running=0, run_version=0``) ready to start in Qora UI
  4. Entry in ``data/promotion/fq_pairs.json`` tracked against ``因子量化-加密（程序化模拟）``

Takes an atomic SQLite online backup before mutating the DB, matching
``scripts/promotion/create_pair.py`` guarantees.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
import uuid

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = REPO_ROOT / "data/data.db"
DEFAULT_FM_ROOT = REPO_ROOT / "data/factor_mining"
DEFAULT_PROMOTION_DIR = REPO_ROOT / "data/promotion"

SOURCE_TRADER_NAME = "因子量化-加密-Qlib多因子（模拟）"
CONTROL_TRADER_NAME = "因子量化-加密（程序化模拟）"
NEW_TRADER_NAME = "因子量化-加密-EMA6_60-Vol20（模拟）"
NEW_ACCOUNT_NAME = "fq-crypto-ema6-60-vol20"
PAIR_ID = "fq-crypto-ema6-60-vol20"
TARGET_REL = "crypto/quant_targets_ema_cta.json"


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
            import os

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
        "market": "crypto",
        "horizon": 1,
        "max_stale_days": 5,
        "leverage": 3,
        "long_stop_pct": 0.2,
        "short_stop_pct": 0.2,
        "targets_path": str(targets_path),
        "regime_tilt": False,
        "rolling_exit": False,
        "vol_adaptive_stop": False,
        "drawdown_scale": False,
    }
    return json.dumps(cfg, ensure_ascii=False)


def apply_registration(
    *,
    db_path: Path,
    fm_root: Path,
    promotion_dir: Path,
    apply: bool,
) -> dict:
    targets_path = fm_root / TARGET_REL
    if not targets_path.exists():
        raise FileNotFoundError(f"Targets file not found: {targets_path}. Run ema_cta_targets --write first.")
    targets_doc = json.loads(targets_path.read_text(encoding="utf-8"))
    as_of = str(targets_doc.get("as_of") or datetime.now(timezone.utc).strftime("%Y-%m-%d"))

    ro = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    ro.row_factory = sqlite3.Row
    try:
        existing = ro.execute("SELECT id, exchange_id, strategy_id FROM traders WHERE name = ?", (NEW_TRADER_NAME,)).fetchone()
        src = ro.execute(
            "SELECT t.*, e.paper_config, s.config AS st_config "
            "FROM traders t JOIN exchanges e ON t.exchange_id = e.id JOIN strategies s ON t.strategy_id = s.id "
            "WHERE t.name = ?",
            (SOURCE_TRADER_NAME,),
        ).fetchone()
        ctrl = ro.execute("SELECT id FROM traders WHERE name = ?", (CONTROL_TRADER_NAME,)).fetchone()
    finally:
        ro.close()

    if src is None:
        raise ValueError(f"Source template trader not found: {SOURCE_TRADER_NAME}")

    strategy_cfg_str = build_strategy_config(src["st_config"], targets_path)
    paper_cfg_str = json.dumps(
        {"initial_balance": 10000.0, "taker_fee_bps": 5, "maker_fee_bps": 2, "slippage_bps": 3, "default_leverage": 3},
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
            "control_trader_id": str(ctrl["id"]) if ctrl is not None else "",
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
                    ) VALUES (?, 'paper', ?, ?, 'Paper Futures (模拟盘)', 'paper', 1,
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
                        "加密货币 10 大主流币双向 EMA6/EMA60 趋势 + 20% 年化波动率目标 CTA 模拟交易员（S1->S2 观测，horizon=1 每日检测翻向与 7 日再平衡，20% 对称止损）",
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
                    ) VALUES (?, ?, ?, ?, ?, ?, 10000.0, 5, 0, 1, 0, ?, ?, 10, 5, '', 0, 0, '', 0, 'default', 0)
                    """,
                    (trader_id, user_id, NEW_TRADER_NAME, str(src["ai_model_id"]), ex_id, st_id, now_iso, now_iso),
                )
            plan["status"] = "created"
            plan["applied"] = True
        finally:
            rw.close()

    # Register in fq_pairs.json idempotently when applying
    fq_path = promotion_dir / "fq_pairs.json"
    doc = json.loads(fq_path.read_text(encoding="utf-8")) if fq_path.exists() else {"note": "", "pairs": []}
    pairs = doc.setdefault("pairs", [])
    if not any(isinstance(p, dict) and p.get("id") == PAIR_ID for p in pairs):
        pairs.append({
            "id": PAIR_ID,
            "title": "CRYPTO EMA6/60 Vol20 CTA S2 观测",
            "market": "crypto",
            "prereg": "docs/research/2026-12-12-crypto-ema6-60-cta-s1-prereg.md",
            "control_trader_id": str(ctrl["id"]) if ctrl is not None else "",
            "candidate_trader_id": plan["trader_id"],
            "candidate_strategy_id": plan["strategy_id"],
            "candidate_targets": f"data/factor_mining/{TARGET_REL}",
            "start_as_of": as_of,
            "created_at": now_iso,
            "last_candidate_as_of": as_of,
            "candidate_run_id": targets_doc.get("run_id"),
            "note": "已在数据库创建为停止状态（is_running=0）；在 Qora 界面手动启动后开始 S2 实盘前观测",
        })
        _atomic_write_json(fq_path, doc)
        plan["fq_pairs_updated"] = True
    return plan


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create stopped H2 EMA6/60 Vol20 paper trader")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--fm-root", type=Path, default=DEFAULT_FM_ROOT)
    parser.add_argument("--promotion-dir", type=Path, default=DEFAULT_PROMOTION_DIR)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    res = apply_registration(
        db_path=args.db,
        fm_root=args.fm_root,
        promotion_dir=args.promotion_dir,
        apply=bool(args.apply),
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
