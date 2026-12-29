"""Compare our labels with the published tools on the same PRs.

    python eval/martian/compare_tools.py LABEL [LABEL ...] [--only id1,id2] [--subset subset.json] [--judge DIR]

Published tools: the benchmark repo's offline/results/<judge>/evaluations.json (frontier judges). Ours: results/<label>/
benchmark/evaluations.json (local judge). Different judges: read the comparison as a rough bar, not a tie-break.
"""
import argparse, json, os, re
from pathlib import Path

HERE = Path(__file__).resolve().parent

def pid(url):
    owner, repo, _, n = url.rstrip("/").split("github.com/")[1].split("/")[:4]
    name = repo if owner == "ai-code-review-evaluation" else repo
    return f"{name}-{n}"

def prf(rows):
    tp = sum(r[0] for r in rows); fp = sum(r[1] for r in rows); fn = sum(r[2] for r in rows)
    p = tp / (tp + fp) if tp + fp else 0.0; r = tp / (tp + fn) if tp + fn else 0.0
    return p, r, (2 * p * r / (p + r) if p + r else 0.0), tp, fp, fn

def counts(v):
    return len(v.get("true_positives", [])), len(v.get("false_positives", [])), len(v.get("false_negatives", []))

ap = argparse.ArgumentParser()
ap.add_argument("labels", nargs="+")
ap.add_argument("--only")
ap.add_argument("--subset", default=os.environ.get("MARTIAN_SUBSET", "subset.json"))
ap.add_argument("--judge", default="anthropic_claude-opus-5-5")
ap.add_argument("--tools", default="greptile,greptile-v4,greptile-v4-1,greptile-v5,kodus,kodus-v2,coderabbit,cubic-v2,qodo-extended-v2,augment,claude-code")
a = ap.parse_args()
urls = json.loads((HERE / a.subset).read_text(encoding="utf-8"))["prs"]
ours = {lab: json.loads((HERE / "results" / lab / "benchmark" / "evaluations.json").read_text(encoding="utf-8")) for lab in a.labels}
# only PRs every label has a non-skipped evaluation for, optionally narrowed by --only
want = set(filter(None, (a.only or "").split(",")))
common = [u for u in urls if all(u in ours[l] and not ours[l][u][l].get("skipped") for l in a.labels)]
if want:
    common = [u for u in common if pid(u) in want]
bench = Path(os.environ["MARTIAN_BENCH"]) / "offline" / "results" / a.judge / "evaluations.json"
pub = json.loads(bench.read_text(encoding="utf-8"))
print(f"{len(common)} PRs: {', '.join(pid(u) for u in common)}\n")
rows = []
for lab in a.labels:
    rows.append((lab + " (ours, local judge)",) + prf([counts(ours[lab][u][lab]) for u in common]))
for tool in a.tools.split(","):
    if all(u in pub and tool in pub[u] and not pub[u][tool].get("skipped") for u in common):
        rows.append((f"{tool} ({a.judge})",) + prf([counts(pub[u][tool]) for u in common]))
for name, p, r, f, tp, fp, fn in sorted(rows, key=lambda x: -x[3]):
    print(f"{name:45s} P {p:4.0%}  R {r:4.0%}  F1 {f:4.0%}   tp {tp:2d} fp {fp:2d} fn {fn:2d}")
