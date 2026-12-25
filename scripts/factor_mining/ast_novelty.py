"""AlphaAgent-style AST Structural Novelty Pre-Filter (zero evaluation compute).

Canonicalizes expressions parsed via ``scripts/factor_mining/expr.py``'s allowlist:
  - Normalizes equivalent operator families (SMOOTH, DISPERSION, EXTREME, CSNORM)
  - Buckets rolling window literals (W_S<=5, W_M<=15, W_L<=40, W_XL>40) and Quantile q
  - Computes Jaccard similarity over structural subtree signatures (size >= 2 nodes)
"""
from __future__ import annotations

import ast
from typing import Iterable

from . import expr

OP_FAMILY: dict[str, str] = {
    "Mean": "SMOOTH",
    "EMA": "SMOOTH",
    "WMA": "SMOOTH",
    # Keep Median separate: outlier-robust smoothing behaves very differently from Mean on crypto crash tails (H1xH2: f_80aea7d6 vs f_448899ef).
    "Median": "ROBUST_SMOOTH",
    "Std": "DISPERSION",
    "Var": "DISPERSION",
    "Mad": "DISPERSION",
    "Max": "EXTREME",
    "Min": "EXTREME",
    "CSRank": "CSNORM",
    "CSZ": "CSNORM",
    "CSDemean": "CSNORM",
}

DEFAULT_MAX_SIM = 0.75


def _window_bucket(n: int) -> str:
    if n <= 5:
        return "W_S"
    if n <= 15:
        return "W_M"
    if n <= 40:
        return "W_L"
    return "W_XL"


def canonical_signature_set(expression: str) -> frozenset[str]:
    """Return set of canonical subtree signatures for Jaccard novelty matching."""
    root, _ = expr._parse(expression)
    sigs: set[str] = set()

    def _visit(node: ast.AST) -> tuple[str, int]:
        if isinstance(node, ast.Constant):
            val = expr._literal(node)
            return f"C({round(val, 1)})", 1
        if isinstance(node, ast.Name):
            return f"${node.id[2:]}", 1
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            inner_s, inner_n = _visit(node.operand)
            sig = f"NEG({inner_s})"
            size = inner_n + 1
            if size >= 2:
                sigs.add(sig)
            return sig, size
        if isinstance(node, ast.BinOp):
            op = expr._BINARY[type(node.op)]
            ls, ln = _visit(node.left)
            rs, rn = _visit(node.right)
            if op in ("+", "*"):
                args = sorted((ls, rs))
                sig = f"{op}({args[0]},{args[1]})"
            else:
                sig = f"{op}({ls},{rs})"
            size = ln + rn + 1
            if size >= 2:
                sigs.add(sig)
            return sig, size
        if isinstance(node, ast.Compare):
            op = expr._COMPARE[type(node.ops[0])]
            ls, ln = _visit(node.left)
            rs, rn = _visit(node.comparators[0])
            sig = f"CMP{op}({ls},{rs})"
            size = ln + rn + 1
            if size >= 2:
                sigs.add(sig)
            return sig, size
        if isinstance(node, ast.Call):
            raw_name = node.func.id
            fam = OP_FAMILY.get(raw_name, raw_name)
            wpos = expr._WINDOW_POS.get(raw_name)
            parts: list[str] = []
            size = 1
            for idx, arg in enumerate(node.args):
                if wpos is not None and idx == wpos and isinstance(arg, ast.Constant) and type(arg.value) is int:
                    parts.append(_window_bucket(arg.value))
                    size += 1
                elif raw_name == "Quantile" and idx == 2:
                    parts.append(f"Q({round(expr._literal(arg), 1)})")
                    size += 1
                else:
                    s, n = _visit(arg)
                    parts.append(s)
                    size += n
            sig = f"{fam}({','.join(parts)})"
            if size >= 2:
                sigs.add(sig)
            return sig, size
        raise expr.ExprError(f"Unsupported AST node in novelty check: {type(node).__name__}")

    top_sig, _ = _visit(root)
    if not sigs:
        sigs.add(top_sig)
    return frozenset(sigs)


def jaccard_similarity(a: frozenset[str], b: frozenset[str]) -> float:
    if not a and not b:
        return 1.0
    union = len(a | b)
    if union == 0:
        return 0.0
    return float(len(a & b)) / float(union)


def max_similarity(candidate: frozenset[str], existing: Iterable[frozenset[str]]) -> float:
    best = 0.0
    for sig in existing:
        s = jaccard_similarity(candidate, sig)
        if s > best:
            best = s
            if best >= 1.0:
                return 1.0
    return best
