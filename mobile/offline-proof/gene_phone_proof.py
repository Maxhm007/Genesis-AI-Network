#!/usr/bin/env python3
"""Offline Genesis arithmetic repair proof. No repository or GitHub writes."""

import argparse
import ast
import difflib
import hashlib
import json
import operator
from pathlib import Path
import platform
import sys
import time
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

BASE = "def blocks_needed(minutes, block_size):\n    return minutes // block_size\n"
PROMPT = """Repair this Python function by changing only its return expression.

def blocks_needed(minutes, block_size):
    return minutes // block_size

Inputs are integers: minutes is nonnegative and block_size is positive.
The function must return how many blocks are needed to cover every minute:
zero minutes uses zero blocks, exact multiples use just that many blocks,
and a partial block requires an additional block.

Respond with exactly one JSON object: {"expression":"<new expression>"}.
Use only the names minutes and block_size, integers, parentheses, +, -, *,
integer floor division //, or remainder %. No function calls or commentary."""
OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
}
EXPLICIT = [(0, 15, 0), (1, 15, 1), (15, 15, 1), (16, 15, 2), (29, 7, 5)]


def expression_tree(expression):
    if not isinstance(expression, str) or not 1 <= len(expression) <= 200:
        raise ValueError("Invalid expression size or type")
    tree = ast.parse(expression.strip(), mode="eval").body
    nodes = list(ast.walk(tree))
    if len(nodes) > 40:
        raise ValueError("Expression too complex")
    for node in nodes:
        if isinstance(node, ast.Name) and node.id in {"minutes", "block_size"}:
            continue
        if isinstance(node, ast.Constant) and type(node.value) is int and 0 <= node.value <= 1000:
            continue
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            continue
        if type(node) in OPS or type(node) is ast.Load:
            continue
        raise ValueError("Disallowed syntax: " + type(node).__name__)
    return tree


def evaluate(tree, values):
    if isinstance(tree, ast.Name):
        return values[tree.id]
    if isinstance(tree, ast.Constant):
        return tree.value
    left, right = evaluate(tree.left, values), evaluate(tree.right, values)
    result = OPS[type(tree.op)](left, right)
    if abs(result) > 10**12:
        raise ValueError("Arithmetic limit exceeded")
    return result


def check_expression(expression):
    tree = expression_tree(expression)
    failures = []
    cases = EXPLICIT + [
        (m, b, q + bool(r))
        for m in range(121)
        for b in (1, 2, 3, 7, 15, 30, 64)
        for q, r in (divmod(m, b),)
    ]
    for m, b, expected in cases:
        try:
            actual = evaluate(tree, {"minutes": m, "block_size": b})
        except (ValueError, ZeroDivisionError) as exc:
            actual = type(exc).__name__
        if actual != expected:
            failures.append([m, b, expected, actual])
    return {"cases": len(cases), "failed": len(failures), "examples": failures[:8]}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def propose(timeout):
    endpoint = "http://127.0.0.1:8080/v1/chat/completions"
    payload = {
        "messages": [{"role": "user", "content": PROMPT}],
        "temperature": 0, "max_tokens": 96, "stream": False,
        "response_format": {"type": "json_object"},
    }
    # Explicitly ignore proxies. The only service used is the local model.
    opener = build_opener(ProxyHandler({}), NoRedirect())
    request = Request(endpoint, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with opener.open(request, timeout=timeout) as result:
        response = json.loads(result.read(128 * 1024))
        if result.url != endpoint:
            raise ValueError("Unexpected model endpoint")
    proposal = json.loads(response["choices"][0]["message"]["content"])
    if not isinstance(proposal, dict) or set(proposal) != {"expression"}:
        raise ValueError("Model response must contain exactly one expression")
    expression_tree(proposal["expression"])
    return proposal["expression"].strip(), response.get("model", "not reported")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", action="store_true", help="Run only the known failing baseline")
    parser.add_argument("--output", default="gene-proof-result", help="New directory for the evidence and patch")
    parser.add_argument("--timeout", type=int, choices=range(1, 301), metavar="SECONDS", default=150)
    args = parser.parse_args()
    before = check_expression("minutes // block_size")
    print("Before:", before["failed"], "failed out of", before["cases"], flush=True)
    if not before["failed"]:
        raise SystemExit("Proof invalid: no baseline failing test")
    if args.baseline:
        return 0
    started = time.monotonic()
    try:
        expression, model = propose(args.timeout)
        after = check_expression(expression)
    except (ValueError, SyntaxError, KeyError, IndexError, OSError, TypeError) as exc:
        print(f"No patch was accepted: {exc}", file=sys.stderr)
        return 2
    receipt = {
        "model": model, "system": platform.system(), "architecture": platform.machine(),
        "elapsed_seconds": round(time.monotonic() - started, 2), "before": before, "after": after,
        "baseline_sha256": hashlib.sha256(BASE.encode()).hexdigest(),
        "status": "passed" if after["failed"] == 0 else "candidate_failed",
    }
    out = Path(args.output)
    out.mkdir(exist_ok=False)
    (out / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    if after["failed"]:
        print("After:", after["failed"], "failed; no patch saved")
        return 1
    fixed = f"def blocks_needed(minutes, block_size):\n    return {expression}\n"
    patch = "".join(difflib.unified_diff(BASE.splitlines(True), fixed.splitlines(True), "a/fixture.py", "b/fixture.py"))
    (out / "candidate.diff").write_text(patch, encoding="utf-8")
    print("After: all", after["cases"], "passed. Evidence saved in", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
