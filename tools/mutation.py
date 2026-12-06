"""Mutation check: break the app one small way at a time in scratch copies and run the tests against each break.

A break no test notices is behaviour no test guards. Run by hand before a release (minutes, not seconds):

    .venv/bin/python tools/mutation.py healthconsole/core/graph.py          # every spot in one file
    .venv/bin/python tools/mutation.py healthconsole --sample 300           # a random 300 across the app

It writes mutation-report.json (every surviving break: file, line, what changed) and never touches the repo itself.
"""
import argparse
import ast
import concurrent.futures as cf
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SWAP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq,
        ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
KINDS = {"cmp": "comparison flipped", "boolop": "and/or swapped", "ret": "returns None", "not": "`not` dropped",
         "num": "number + 1"}


def sites(path):
    """Every spot in a file one break can be made at: (kind, line, column)."""
    found = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Compare) and type(node.ops[0]) in SWAP:
            found.append(("cmp", node.lineno, node.col_offset))
        elif isinstance(node, ast.BoolOp):
            found.append(("boolop", node.lineno, node.col_offset))
        elif isinstance(node, ast.Return) and node.value is not None \
                and not (isinstance(node.value, ast.Constant) and node.value.value is None):
            found.append(("ret", node.lineno, node.col_offset))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            found.append(("not", node.lineno, node.col_offset))
        elif isinstance(node, ast.Constant) and type(node.value) is int and node.value != 0:
            found.append(("num", node.lineno, node.col_offset))
    return found


def broken(source, kind, line, col):
    """The source with one break made at (line, col)."""
    class Break(ast.NodeTransformer):
        def generic_visit(self, node):
            super().generic_visit(node)
            if getattr(node, "lineno", None) != line or getattr(node, "col_offset", None) != col:
                return node
            if kind == "cmp" and isinstance(node, ast.Compare):
                node.ops[0] = SWAP[type(node.ops[0])]()
            elif kind == "boolop" and isinstance(node, ast.BoolOp):
                node.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
            elif kind == "ret" and isinstance(node, ast.Return):
                node.value = ast.Constant(None)
            elif kind == "not" and isinstance(node, ast.UnaryOp):
                return node.operand
            elif kind == "num" and isinstance(node, ast.Constant):
                node.value += 1
            return node
    return ast.unparse(Break().visit(ast.parse(source)))


def run_one(copy, job, timeout):
    path, kind, line, col = job
    target = copy / path.relative_to(REPO)
    original = target.read_text()
    try:
        target.write_text(broken(original, kind, line, col))
        done = subprocess.run([sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "tests"],
                              cwd=copy, capture_output=True, text=True, timeout=timeout)
        caught = done.returncode != 0
    except subprocess.TimeoutExpired:
        caught = True
    finally:
        target.write_text(original)
    return {"file": str(path.relative_to(REPO)), "line": line, "kind": KINDS[kind], "caught": caught,
            "code": path.read_text().splitlines()[line - 1].strip()[:160]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("paths", nargs="+", help="files or folders under healthconsole/")
    parser.add_argument("--sample", type=int, default=0, help="test this many random spots (default: every spot)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    parser.add_argument("--timeout", type=int, default=300, help="seconds per run; a run past it counts as caught")
    parser.add_argument("--report", default="mutation-report.json")
    args = parser.parse_args(argv)
    files = sorted({f for p in args.paths for f in ([Path(p).resolve()] if p.endswith(".py") else Path(p).resolve().rglob("*.py"))
                    if "__pycache__" not in f.parts})
    jobs = [(f, *s) for f in files for s in sites(f)]
    if args.sample:
        jobs = random.Random(args.seed).sample(jobs, min(args.sample, len(jobs)))
    print(f"{len(jobs)} breaks to try in {len(files)} file(s), {args.workers} at a time")
    with tempfile.TemporaryDirectory(prefix="ahc-mutation-") as scratch:
        copies = []
        for i in range(args.workers):
            copy = Path(scratch) / f"copy{i}"
            shutil.copytree(REPO, copy, ignore=shutil.ignore_patterns(".venv", ".git", "__pycache__", "build", "dist", "*.egg-info"))
            copies.append(copy)
        groups = [jobs[i::args.workers] for i in range(args.workers)]  # one copy per worker: never two runs in one copy
        with cf.ThreadPoolExecutor(args.workers) as pool:
            results = [r for batch in pool.map(lambda pair: [run_one(pair[0], j, args.timeout) for j in pair[1]],
                                               zip(copies, groups)) for r in batch]
    missed = sorted((r for r in results if not r["caught"]), key=lambda r: (r["file"], r["line"]))
    Path(args.report).write_text(json.dumps({"tried": len(results), "missed": missed}, indent=1))
    caught = len(results) - len(missed)
    print(f"{caught}/{len(results)} breaks caught ({100 * caught / max(len(results), 1):.0f}%); report: {args.report}")
    for r in missed:
        print(f"  {r['file']}:{r['line']}  {r['kind']}: {r['code']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
