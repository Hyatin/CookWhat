import ast
import json
import pathlib
import sys
from graphlib import TopologicalSorter

from radon.complexity import cc_visit
from radon.raw import analyze

out = {}
graph = {}
funcs = []
for p in pathlib.Path("backend/app").rglob("*.py"):
    if (
        p.parts[2] not in ("web", "domain", "auth", "recommendation")
        and str(p) != "backend/app/vision/upload.py"
    ):
        continue
    s = p.read_text()
    tree = ast.parse(s)
    cc = cc_visit(s)
    name = ".".join(p.with_suffix("").parts)
    deps = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            root = ".".join(name.split(".")[: -n.level]) if n.level else ""
            base = (root + "." if root else "") + (n.module or "")
            if base.startswith("backend.app"):
                deps.update([base] if n.module else [base + x.name for x in n.names])
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs.append([n.end_lineno - n.lineno + 1, name, n.name])
    graph[name] = deps

    def visit(blocks):
        for b in blocks:
            if hasattr(b, "methods"):
                continue
            else:
                yield [b.complexity, b.name]
                yield from visit(b.closures)

    out[name] = [analyze(s).sloc, sorted(visit(cc), reverse=True)]
g = {k: v & graph.keys() for k, v in graph.items()}
list(TopologicalSorter(g).static_order())
cs = sorted([[a, k, b] for k, (_, vs) in out.items() for a, b in vs], reverse=True)
print(
    len(g),
    sum(x[0] for x in out.values()),
    len(funcs),
    sum(x[0] > 60 for x in funcs),
    sum(x[0] > 15 for x in cs),
    sum(map(len, g.values())),
)
print(
    sorted(funcs, reverse=True)[:4],
    cs[:5],
    sorted([(len(v), k) for k, v in g.items()], reverse=True)[:3],
)
with open(sys.argv[1], "w") as stream:
    json.dump([out, funcs, {k: sorted(v) for k, v in g.items()}], stream)
