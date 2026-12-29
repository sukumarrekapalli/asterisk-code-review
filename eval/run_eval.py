"""Score the reviewer on the planted-bug repos.

    python eval/run_eval.py [label] [--repos sample-shop,sample-web] [--mode stack|stock]

Extra settings are passed as environment variables to scripts/review-local.sh (for example
REVIEW_PASSES=1 VERIFIER_MODEL=openai/qwen3.8:27b STACK_REVIEW__CODE_CONTEXT=true).
Writes eval/results/<label>-<repo>.json and appends a line to eval/results/scores.md.
"""
import argparse
import datetime
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
BASH = next((b for b in (r"C:\Program Files\Git\bin\bash.exe",) if os.path.exists(b)), "bash")  # not WSL bash
ROOT = HERE.parent


def catches(finding, bug):
    if str(finding.get("relevant_file") or "").strip().lstrip("/") != bug["file"]:
        return False
    try:
        start = int(finding.get("start_line"))
        end = int(finding.get("end_line") or start)
    except (TypeError, ValueError):
        return False
    lo, hi = bug["lines"]
    if end < lo - 2 or start > hi + 2:
        return False
    text = (str(finding.get("issue_header") or "") + " " + str(finding.get("issue_content") or "")).lower()
    return any(str(k).lower() in text for k in bug["keywords"])


def assign(findings, bugs):
    """One-to-one: each finding counts for at most one bug (the one whose lines are closest), each bug once."""
    pairs = []
    for fi, f in enumerate(findings):
        for b in bugs:
            if catches(f, b):
                start = int(f.get("start_line"))
                pairs.append((abs(start - b["lines"][0]), fi, b["id"]))
    used_f, caught = set(), {}
    for _, fi, bid in sorted(pairs):
        if fi not in used_f and bid not in caught:
            used_f.add(fi)
            caught[bid] = fi
    return caught, used_f


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("label", nargs="?", default="run")
    ap.add_argument("--repos", default="")
    ap.add_argument("--mode", default="stack")
    args = ap.parse_args()
    spec = yaml.safe_load((HERE / "bugs.yaml").read_text(encoding="utf-8"))
    results_dir = HERE / "results"
    results_dir.mkdir(exist_ok=True)
    wanted = set(filter(None, args.repos.split(",")))
    total_bugs = total_caught = total_findings = total_matched = 0
    per_repo = []
    for repo in spec["repos"]:
        if wanted and repo["name"] not in wanted:
            continue
        repo_path = (HERE / repo["path"]).resolve()
        subprocess.run(["git", "-C", str(repo_path), "checkout", "-q", repo["branch"]], check=True)
        dump = repo_path / "findings.json"
        funnel_file = repo_path / "findings.json.funnel.json"
        for f in (dump, funnel_file):
            if f.exists():
                f.unlink()
        env = dict(os.environ, STACK_REVIEW__DUMP_FINDINGS_PATH="/repo/findings.json")
        t0 = time.time()
        log = results_dir / f"{args.label}-{repo['name']}.log"
        with open(log, "w", encoding="utf-8") as fh:
            subprocess.run([BASH, (ROOT / "scripts" / "review-local.sh").as_posix(), repo_path.as_posix(), repo["target"], args.mode],
                           env=env, stdout=fh, stderr=subprocess.STDOUT)
        seconds = round(time.time() - t0)
        findings = json.loads(dump.read_text(encoding="utf-8")) if dump.exists() else []
        caught_map, used = assign(findings, repo["bugs"])
        caught = [b["id"] for b in repo["bugs"] if b["id"] in caught_map]
        matched = len(used)
        # Funnel: for each missed bug, did the model find it and a stage drop it?
        funnel = json.loads(funnel_file.read_text(encoding="utf-8")) if funnel_file.exists() else []
        lost = {}
        for b in repo["bugs"]:
            if b["id"] in caught_map:
                continue
            for d in funnel:
                if catches(d, b):
                    lost[b["id"]] = f"{d['stage']}: {d['why'][:120]}"
                    break
        out = {"label": args.label, "repo": repo["name"], "seconds": seconds, "caught": caught,
               "missed": [b["id"] for b in repo["bugs"] if b["id"] not in caught],
               "findings": findings, "matched_findings": matched, "lost_in_stage": lost, "funnel": funnel}
        (results_dir / f"{args.label}-{repo['name']}.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
        print(f"{repo['name']}: caught {len(caught)}/{len(repo['bugs'])}, "
              f"{matched}/{len(findings)} findings on a planted bug, {seconds}s; missed {out['missed']}")
        for bug_id, where in lost.items():
            print(f"  found but dropped: {bug_id} at {where}")
        per_repo.append(f"{repo['name']} {len(caught)}/{len(repo['bugs'])}")
        total_bugs += len(repo["bugs"]); total_caught += len(caught)
        total_findings += len(findings); total_matched += matched
        for f in (dump, funnel_file):
            if f.exists():
                f.unlink()
        review_md = repo_path / "review.md"
        if review_md.exists():
            review_md.replace(results_dir / f"{args.label}-{repo['name']}.md")
    recall = total_caught / total_bugs if total_bugs else 0
    precision = total_matched / total_findings if total_findings else 0
    line = (f"| {datetime.datetime.now():%Y-%m-%d %H:%M} | {args.label} | {args.mode} | {', '.join(per_repo)} | "
            f"{total_caught}/{total_bugs} ({recall:.0%}) | {total_matched}/{total_findings} ({precision:.0%}) |")
    scores = results_dir / "scores.md"
    if not scores.exists():
        scores.write_text("| When | Label | Mode | Per repo | Bugs caught | Findings on a planted bug |\n"
                          "|---|---|---|---|---|---|\n", encoding="utf-8")
    with open(scores, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    print(line)


if __name__ == "__main__":
    sys.exit(main())
