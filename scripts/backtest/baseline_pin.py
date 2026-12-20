"""Immutable JSON baseline snapshot pinning and SHA-256 verified loading.

Stdlib-only helper for freezing research/live baseline configuration or target
JSON files under ``<stem>-<sha256[:12]>.json`` so later comparisons fail loudly
if a pinned snapshot ever drifts.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import tempfile
from typing import Any

_HEX_CHARS = frozenset("0123456789abcdef")


def _validate_sha256(expected_sha256: str) -> str:
    expected = (expected_sha256 or "").strip().lower()
    if len(expected) != 64 or not set(expected).issubset(_HEX_CHARS):
        raise ValueError(f"expected_sha256 must be a 64-character hex SHA-256 digest, got {expected_sha256!r}")
    return expected


def sha256_file(path: str | Path) -> str:
    """Return the lowercase hex SHA-256 digest of ``path``."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def pin_json_snapshot(src_path: str | Path, dst_dir: str | Path) -> dict[str, Any]:
    """Copy ``src_path`` to an immutable ``<stem>-<sha256[:12]>.json`` snapshot.

    Validates that ``src_path`` parses as JSON, preserves the exact source bytes,
    refuses to overwrite an existing snapshot whose contents differ, and verifies
    the written snapshot's SHA-256 before returning metadata.
    """
    src = Path(src_path)
    if not src.is_file():
        raise FileNotFoundError(f"snapshot source file does not exist: {src}")
    raw = src.read_bytes()
    json.loads(raw.decode("utf-8"))
    digest = hashlib.sha256(raw).hexdigest()
    short_sha = digest[:12]

    out_dir = Path(dst_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / f"{src.stem}-{short_sha}.json"

    if dst.exists():
        existing_sha = sha256_file(dst)
        if not hmac.compare_digest(existing_sha, digest):
            raise ValueError(
                f"existing immutable snapshot drifted at {dst}: "
                f"expected {digest}, got {existing_sha}"
            )
    else:
        fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.", dir=out_dir)
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.link(tmp_path, dst)
            except FileExistsError:
                existing_sha = sha256_file(dst)
                if not hmac.compare_digest(existing_sha, digest):
                    raise ValueError(
                        f"existing immutable snapshot drifted at {dst}: "
                        f"expected {digest}, got {existing_sha}"
                    )
        finally:
            tmp_path.unlink(missing_ok=True)

    actual_sha = sha256_file(dst)
    if not hmac.compare_digest(actual_sha, digest):
        raise ValueError(
            f"pinned snapshot SHA-256 verification failed for {dst}: "
            f"expected {digest}, got {actual_sha}"
        )
    return {
        "path": str(dst),
        "sha256": digest,
        "short_sha": short_sha,
        "src_path": str(src),
        "size": len(raw),
    }


def load_pinned_json(path: str | Path, expected_sha256: str) -> Any:
    """Load JSON from ``path`` only after verifying its exact SHA-256 digest."""
    expected = _validate_sha256(expected_sha256)
    target = Path(path)
    raw = target.read_bytes()
    actual = hashlib.sha256(raw).hexdigest()
    if not hmac.compare_digest(actual, expected):
        raise ValueError(
            f"pinned JSON SHA-256 mismatch for {target}: expected {expected}, got {actual}"
        )
    return json.loads(raw.decode("utf-8"))
