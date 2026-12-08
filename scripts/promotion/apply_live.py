"""Safe 1-click live promotion & rollback CLI for paper-validated pairs.

Usage:
  python -m scripts.promotion.apply_live approve <pair_id> [--db ...]
  python -m scripts.promotion.apply_live rollback <pair_id> [--db ...] [--reason ...]
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import sqlite3
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if __package__ in (None, ""):
    sys.path.insert(0, str(REPO_ROOT))

from scripts.promotion import create_pair

UTC = timezone.utc
ELIGIBLE_VERDICTS = frozenset({"promote", "ready", "pass"})


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _canonical_json(raw: str) -> str:
    """Canonical compact sorted-key JSON matching Go's CanonicalConfigJSON."""
    try:
        parsed = json.loads(raw)
        return json.dumps(parsed, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError):
        return raw.strip() or "{}"


def _hash_canonical(canonical: str) -> str:
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def _risk_hash_of(raw_config: str) -> str:
    """Best-effort SHA-256[:12] of risk_control object (matches Go when key order aligns)."""
    try:
        parsed = json.loads(raw_config)
    except (ValueError, TypeError):
        return ""
    if not isinstance(parsed, dict) or not isinstance(parsed.get("risk_control"), dict):
        return ""
    return _hash_canonical(
        json.dumps(parsed["risk_control"], sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    )


def _flatten_config(prefix: str, value: Any, out: dict[str, str]) -> None:
    if isinstance(value, dict):
        if not value:
            out[prefix] = "{}"
            return
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            _flatten_config(path, child, out)
    else:
        out[prefix] = json.dumps(value, ensure_ascii=False, allow_nan=False)


def _diff_configs(old_raw: str, new_raw: str) -> list[dict[str, str]]:
    try:
        old_obj = json.loads(old_raw)
        new_obj = json.loads(new_raw)
    except (ValueError, TypeError):
        return []
    if not isinstance(old_obj, dict) or not isinstance(new_obj, dict):
        return []
    flat_old: dict[str, str] = {}
    flat_new: dict[str, str] = {}
    _flatten_config("", old_obj, flat_old)
    _flatten_config("", new_obj, flat_new)
    diffs: list[dict[str, str]] = []
    for path in sorted(set(flat_old) | set(flat_new)):
        o = flat_old.get(path, "")
        n = flat_new.get(path, "")
        if path in flat_old and path in flat_new and o == n:
            continue
        diffs.append({"path": path, "old": o[:120], "new": n[:120]})
    return diffs[:40]


def _record_config_version(
    conn: sqlite3.Connection,
    strategy_id: str,
    old_config: str,
    new_config: str,
    source: str,
    now: datetime,
) -> None:
    has_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='strategy_config_versions'"
    ).fetchone()
    if not has_table:
        return
    canonical_new = _canonical_json(new_config)
    canonical_old = _canonical_json(old_config)
    new_hash = _hash_canonical(canonical_new)
    latest = conn.execute(
        "SELECT config_hash, risk_hash, config FROM strategy_config_versions WHERE strategy_id = ? "
        "ORDER BY changed_at DESC, id DESC LIMIT 1",
        (strategy_id,),
    ).fetchone()
    now_ms = int(now.timestamp() * 1000)

    old_rc_hash = _risk_hash_of(canonical_old)
    new_rc_hash = _risk_hash_of(canonical_new)

    if latest is not None:
        if latest["config_hash"] == new_hash:
            return
        diff = _diff_configs(latest["config"], canonical_new)
        prev_rc_hash = _risk_hash_of(latest["config"])
        if latest["risk_hash"] and new_rc_hash == prev_rc_hash:
            risk_hash = latest["risk_hash"]
        else:
            risk_hash = new_rc_hash
    else:
        if canonical_old != "{}":
            conn.execute(
                "INSERT INTO strategy_config_versions "
                "(strategy_id, config_hash, risk_hash, source, summary, config, changed_at, created_at) "
                "VALUES (?, ?, ?, 'baseline', '[]', ?, ?, ?)",
                (strategy_id, _hash_canonical(canonical_old), old_rc_hash, canonical_old, max(1, now_ms - 1), now_ms),
            )
        diff = _diff_configs(canonical_old, canonical_new)
        risk_hash = new_rc_hash

    conn.execute(
        "INSERT INTO strategy_config_versions "
        "(strategy_id, config_hash, risk_hash, source, summary, config, changed_at, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            strategy_id,
            new_hash,
            risk_hash,
            source,
            json.dumps(diff, ensure_ascii=False, allow_nan=False),
            canonical_new,
            now_ms,
            now_ms,
        ),
    )


def _locate_pair(promotion_dir: Path, pair_id: str) -> tuple[Path, dict, dict, bytes | None, str]:
    """Search pairs.json then fq_pairs.json; return (file_path, doc, pair, raw_bytes, report_name)."""
    for filename, report_name in (
        ("pairs.json", "report.json"),
        ("fq_pairs.json", "fq_report.json"),
    ):
        path = promotion_dir / filename
        if not path.exists():
            continue
        raw = path.read_bytes()
        doc = create_pair.decode(raw.decode("utf-8"))
        pairs = doc.get("pairs")
        if not isinstance(pairs, list):
            continue
        for pair in pairs:
            if isinstance(pair, dict) and pair.get("id") == pair_id:
                return path, doc, pair, raw, report_name
    raise ValueError(f"pair-id 不存在：{pair_id}")


def _read_report_verdict(promotion_dir: Path, report_name: str, pair_id: str) -> str | None:
    for name in (report_name, "fq_report.json" if report_name == "report.json" else "report.json"):
        path = promotion_dir / name
        if not path.exists():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for item in doc.get("pairs") or []:
            if isinstance(item, dict) and item.get("id") == pair_id:
                return item.get("verdict")
    return None


def _sync_report_fields(promotion_dir: Path, report_name: str, pair_id: str, patch: dict[str, Any]) -> None:
    path = promotion_dir / report_name
    if not path.exists():
        return
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    pairs = doc.get("pairs")
    if not isinstance(pairs, list):
        return
    updated = False
    for item in pairs:
        if isinstance(item, dict) and item.get("id") == pair_id:
            item.update(patch)
            updated = True
    if updated:
        create_pair.atomic_write(path, create_pair.document_bytes(doc))


def _sanitize_id(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in value)


def _resolve_targets_path_safe(raw_path: str, factor_mining_dir: Path) -> Path:
    """Anchor relative paths to factor_mining_dir (stripping optional data/factor_mining/),
    reject '..' traversal, and verify symlink-resolved containment inside factor_mining_dir.
    """
    trimmed = raw_path.strip()
    if not trimmed or "\x00" in trimmed:
        raise ValueError("targets path 不可为空")
    posix_parts = PurePosixPath(trimmed.replace("\\", "/")).parts
    if ".." in posix_parts:
        raise ValueError(f"targets path 不允许包含 '..' 路径穿越：{raw_path}")

    fm_real = factor_mining_dir.resolve()
    p = Path(trimmed)
    if p.is_absolute():
        candidate = p
    else:
        norm = trimmed.replace("\\", "/").lstrip("./")
        if norm == "data/factor_mining":
            raise ValueError(f"targets path 必须指向具体文件：{raw_path}")
        if norm.startswith("data/factor_mining/"):
            candidate = fm_real / norm[len("data/factor_mining/"):]
        else:
            candidate = fm_real / norm

    resolved = candidate.resolve()
    if resolved == fm_real or not resolved.is_relative_to(fm_real):
        raise ValueError(f"targets path 越界，必须位于 {fm_real} 内：{raw_path}")
    return resolved


def _resolve_live_targets_path(
    strategy_cfg: dict,
    candidate_doc: dict,
    factor_mining_dir: Path,
) -> Path:
    fq = strategy_cfg.get("factor_quant_config")
    if isinstance(fq, dict) and isinstance(fq.get("targets_path"), str) and fq["targets_path"].strip():
        return _resolve_targets_path_safe(fq["targets_path"].strip(), factor_mining_dir)
    market = (
        (fq.get("market") if isinstance(fq, dict) else None)
        or candidate_doc.get("market")
        or "crypto"
    )
    return _resolve_targets_path_safe(f"{market}/quant_targets.json", factor_mining_dir)


def _fetch_live_strategy(conn: sqlite3.Connection, live_trader_id: str) -> tuple[sqlite3.Row, sqlite3.Row]:
    trader = conn.execute(
        "SELECT id, user_id, strategy_id FROM traders WHERE id = ?",
        (live_trader_id,),
    ).fetchone()
    if trader is None:
        raise ValueError(f"live_trader_id 不存在：{live_trader_id}")
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(strategies)")}
    extra = ", is_default" if "is_default" in cols else ""
    strategy = conn.execute(
        f"SELECT id, config, updated_at{extra} FROM strategies WHERE id = ?",
        (trader["strategy_id"],),
    ).fetchone()
    if strategy is None:
        raise ValueError(f"live strategy 不存在：{trader['strategy_id']}")
    if "is_default" in cols and bool(strategy["is_default"]):
        raise ValueError("拒绝修改系统默认策略（is_default=true）；请先给实盘交易员绑定独立用户策略")
    return trader, strategy


def approve_live(
    db_path: Path,
    promotion_dir: Path,
    pair_id: str,
    *,
    factor_mining_dir: Path | None = None,
    holdback_days: int = 28,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Approve a paper-validated pair and atomically apply it to its live trader."""
    if holdback_days <= 0:
        raise ValueError("holdback_days 必须大于 0")
    now_dt = (now or datetime.now(UTC)).astimezone(UTC)
    now_iso = _iso(now_dt)
    fm_dir = Path(factor_mining_dir or (REPO_ROOT / "data/factor_mining"))

    with create_pair.pairs_lock(promotion_dir):
        pairs_path, doc, pair, previous_bytes, report_name = _locate_pair(promotion_dir, pair_id)
        if pair.get("ended_at"):
            raise ValueError(f"{pair_id} 已结束，拒绝审批")
        if pair.get("rolled_back_at"):
            raise ValueError(f"{pair_id} 已回滚，拒绝审批")
        if pair.get("promoted_at"):
            raise ValueError(f"{pair_id} 已审批上线，请勿重复操作")

        live_trader_id = (pair.get("live_trader_id") or "").strip()
        if not live_trader_id:
            raise ValueError(f"{pair_id} 未绑定 live_trader_id，请先绑定正式交易员")

        verdict = _read_report_verdict(promotion_dir, report_name, pair_id)
        if verdict not in ELIGIBLE_VERDICTS:
            raise ValueError(f"{pair_id} 当前 S2 判定为 {verdict!r}，需要 {sorted(ELIGIBLE_VERDICTS)}")

        # Pre-validate strategy ownership/default & target paths BEFORE backup or mutation.
        with closing(create_pair.open_database(db_path)) as ro_conn:
            _, ro_strategy = _fetch_live_strategy(ro_conn, live_trader_id)
            old_config = ro_strategy["config"]

        new_config = old_config
        if pair.get("feature") and "feature_value" in pair:
            new_config = create_pair.set_feature(old_config, pair["feature"], pair["feature_value"])

        cand_bytes: bytes | None = None
        live_targets_path: Path | None = None
        prev_targets_existed = False
        prev_targets_bytes: bytes | None = None
        targets_backup_path: Path | None = None

        cand_targets_raw = (pair.get("candidate_targets") or "").strip()
        if cand_targets_raw:
            cand_path = _resolve_targets_path_safe(cand_targets_raw, fm_dir)
            if not cand_path.is_file():
                raise ValueError(f"candidate_targets 不存在：{cand_path}")
            cand_bytes = cand_path.read_bytes()
            cand_doc = json.loads(cand_bytes.decode("utf-8"))
            if not isinstance(cand_doc, dict) or cand_doc.get("version") != 1:
                raise ValueError("candidate_targets 不是有效的 v1 quant_targets JSON")
            strategy_cfg = json.loads(old_config or "{}")
            live_targets_path = _resolve_live_targets_path(strategy_cfg, cand_doc, fm_dir)
            if live_targets_path.exists():
                prev_targets_existed = True
                prev_targets_bytes = live_targets_path.read_bytes()
                stamp = now_dt.strftime("%Y%m%dT%H%M%SZ")
                targets_backup_path = (
                    live_targets_path.parent
                    / f"quant_targets.backup.{_sanitize_id(pair_id)}.{stamp}.json"
                )

        backup_path: Path | None = None
        if str(db_path) != ":memory:":
            backup_path = create_pair.backup_database(db_path, promotion_dir / "backups")

        published_pairs = False
        wrote_live_targets = False

        with closing(create_pair.open_database(db_path, writable=True)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                _, strategy = _fetch_live_strategy(conn, live_trader_id)
                if new_config != strategy["config"]:
                    conn.execute(
                        "UPDATE strategies SET config = ?, updated_at = ? WHERE id = ?",
                        (new_config, now_dt.strftime("%Y-%m-%d %H:%M:%S+00:00"), strategy["id"]),
                    )
                    _record_config_version(conn, strategy["id"], strategy["config"], new_config, "promote", now_dt)

                if live_targets_path is not None and cand_bytes is not None:
                    live_targets_path.parent.mkdir(parents=True, exist_ok=True)
                    if prev_targets_existed and prev_targets_bytes is not None and targets_backup_path is not None:
                        create_pair.atomic_write(targets_backup_path, prev_targets_bytes)
                    create_pair.atomic_write(live_targets_path, cand_bytes)
                    wrote_live_targets = True

                holdback_until = _iso(now_dt + timedelta(days=holdback_days))
                pair["promoted_at"] = now_iso
                pair["holdback_until"] = holdback_until
                pair["live_backup_config"] = old_config
                if backup_path is not None:
                    pair["backup_db_path"] = str(backup_path)
                if live_targets_path is not None:
                    pair["live_targets_path"] = str(live_targets_path)
                    pair["previous_targets_existed"] = prev_targets_existed
                    if targets_backup_path is not None:
                        pair["previous_targets_backup"] = str(targets_backup_path)

                create_pair.atomic_write(pairs_path, create_pair.document_bytes(doc))
                published_pairs = True
                conn.commit()
            except BaseException:
                if wrote_live_targets and live_targets_path is not None:
                    if prev_targets_existed and prev_targets_bytes is not None:
                        create_pair.atomic_write(live_targets_path, prev_targets_bytes)
                    else:
                        live_targets_path.unlink(missing_ok=True)
                if published_pairs and previous_bytes is not None:
                    create_pair.atomic_write(pairs_path, previous_bytes)
                conn.rollback()
                raise

        _sync_report_fields(
            promotion_dir,
            report_name,
            pair_id,
            {"promoted_at": now_iso, "holdback_until": pair["holdback_until"]},
        )
        return {
            "pair": pair,
            "promoted_at": now_iso,
            "holdback_until": pair["holdback_until"],
            "backup_path": str(backup_path) if backup_path else None,
        }


def rollback_live(
    db_path: Path,
    promotion_dir: Path,
    pair_id: str,
    *,
    factor_mining_dir: Path | None = None,
    reason: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Rollback a promoted pair to its pre-promotion config & quant_targets backup."""
    now_dt = (now or datetime.now(UTC)).astimezone(UTC)
    now_iso = _iso(now_dt)
    fm_dir = Path(factor_mining_dir or (REPO_ROOT / "data/factor_mining"))

    with create_pair.pairs_lock(promotion_dir):
        pairs_path, doc, pair, previous_bytes, report_name = _locate_pair(promotion_dir, pair_id)
        if not pair.get("promoted_at"):
            raise ValueError(f"{pair_id} 尚未审批上线，无法回滚")
        if pair.get("rolled_back_at"):
            raise ValueError(f"{pair_id} 已回滚，请勿重复操作")

        live_trader_id = (pair.get("live_trader_id") or "").strip()
        if not live_trader_id:
            raise ValueError(f"{pair_id} 缺少 live_trader_id")

        backup_cfg = pair.get("live_backup_config") or ""
        live_targets_raw = (pair.get("live_targets_path") or "").strip()
        prev_targets_backup_raw = (pair.get("previous_targets_backup") or "").strip()
        if "previous_targets_existed" in pair:
            prev_existed = bool(pair["previous_targets_existed"])
        else:
            prev_existed = bool(prev_targets_backup_raw)

        live_targets_path: Path | None = None
        prev_targets_backup: Path | None = None
        if live_targets_raw:
            live_targets_path = _resolve_targets_path_safe(live_targets_raw, fm_dir)
        if prev_existed and prev_targets_backup_raw:
            prev_targets_backup = _resolve_targets_path_safe(prev_targets_backup_raw, fm_dir)

        has_targets_rollback = live_targets_path is not None and (not prev_existed or prev_targets_backup is not None)
        if not backup_cfg and not has_targets_rollback:
            raise ValueError(f"{pair_id} 缺少回滚备份配置或目标文件备份")

        prev_targets_bytes: bytes | None = None
        current_targets_bytes: bytes | None = None
        current_targets_existed = False
        if has_targets_rollback and live_targets_path is not None:
            if live_targets_path.exists():
                current_targets_existed = True
                current_targets_bytes = live_targets_path.read_bytes()
            if prev_existed and prev_targets_backup is not None:
                if not prev_targets_backup.is_file():
                    raise ValueError(f"目标备份文件不存在：{prev_targets_backup}")
                prev_targets_bytes = prev_targets_backup.read_bytes()

        with closing(create_pair.open_database(db_path)) as ro_conn:
            _fetch_live_strategy(ro_conn, live_trader_id)

        backup_path: Path | None = None
        if str(db_path) != ":memory:":
            backup_path = create_pair.backup_database(db_path, promotion_dir / "backups")

        published_pairs = False
        wrote_targets = False
        with closing(create_pair.open_database(db_path, writable=True)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                _, strategy = _fetch_live_strategy(conn, live_trader_id)
                current_cfg = strategy["config"]
                if backup_cfg and backup_cfg != current_cfg:
                    conn.execute(
                        "UPDATE strategies SET config = ?, updated_at = ? WHERE id = ?",
                        (backup_cfg, now_dt.strftime("%Y-%m-%d %H:%M:%S+00:00"), strategy["id"]),
                    )
                    _record_config_version(conn, strategy["id"], current_cfg, backup_cfg, "rollback", now_dt)

                if has_targets_rollback and live_targets_path is not None:
                    if prev_existed and prev_targets_bytes is not None:
                        create_pair.atomic_write(live_targets_path, prev_targets_bytes)
                    else:
                        live_targets_path.unlink(missing_ok=True)
                    wrote_targets = True

                pair["rolled_back_at"] = now_iso
                if reason:
                    pair["rollback_reason"] = reason
                if backup_path is not None:
                    pair["rollback_backup_db_path"] = str(backup_path)
                create_pair.atomic_write(pairs_path, create_pair.document_bytes(doc))
                published_pairs = True
                conn.commit()
            except BaseException:
                if wrote_targets and live_targets_path is not None:
                    if current_targets_existed and current_targets_bytes is not None:
                        create_pair.atomic_write(live_targets_path, current_targets_bytes)
                    else:
                        live_targets_path.unlink(missing_ok=True)
                if published_pairs and previous_bytes is not None:
                    create_pair.atomic_write(pairs_path, previous_bytes)
                conn.rollback()
                raise

        patch = {"rolled_back_at": now_iso}
        if reason:
            patch["rollback_reason"] = reason
        _sync_report_fields(promotion_dir, report_name, pair_id, patch)
        return {
            "pair": pair,
            "rolled_back_at": now_iso,
            "backup_path": str(backup_path) if backup_path else None,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    for cmd in ("approve", "rollback"):
        p = sub.add_parser(cmd)
        p.add_argument("pair_id")
        p.add_argument("--db", type=Path, default=Path(os.environ.get("NOFX_DB") or (REPO_ROOT / "data/data.db")))
        p.add_argument("--promotion-dir", type=Path, default=Path(os.environ.get("PROMOTION_DIR") or (REPO_ROOT / "data/promotion")))
        p.add_argument("--factor-mining-dir", type=Path, default=Path(os.environ.get("FACTOR_MINING_DIR") or (REPO_ROOT / "data/factor_mining")))
        if cmd == "approve":
            p.add_argument("--holdback-days", type=int, default=28)
        else:
            p.add_argument("--reason", default="")

    args = parser.parse_args(argv)
    try:
        if args.command == "approve":
            res = approve_live(
                args.db,
                args.promotion_dir,
                args.pair_id,
                factor_mining_dir=args.factor_mining_dir,
                holdback_days=args.holdback_days,
            )
        else:
            res = rollback_live(
                args.db,
                args.promotion_dir,
                args.pair_id,
                factor_mining_dir=args.factor_mining_dir,
                reason=args.reason,
            )
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"{args.command} 失败：{exc}", file=sys.stderr)
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
