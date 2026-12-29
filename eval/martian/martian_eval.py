"""Offline adapter for the Martian code review benchmark (https://github.com/withmartian/code-review-benchmark, MIT).

Runs the reviewer (stock PR-Agent or with stack_review) on benchmark PRs on your machine, turns its findings into the
benchmark's candidate format and scores them with the benchmark's own dedup and judge code, using a local judge.

    python eval/martian/martian_eval.py prepare
    python eval/martian/martian_eval.py review stock-r1 --setup stock
    python eval/martian/martian_eval.py review stack-r1 --setup stack
    python eval/martian/martian_eval.py score stock-r1
    python eval/martian/martian_eval.py handcheck stock-r1
    python eval/martian/martian_eval.py report stock-r1 stack-r1

Needs: MARTIAN_BENCH = a clone of the benchmark repo, MARTIAN_WORK = a scratch folder for the PR checkouts
(several GB, keep it out of this repo), gh signed in, Docker with the asterisk-cli:dev image, and a model server
(MODEL_BASE_URL for the reviewer, JUDGE_BASE_URL for a local judge; see eval/martian/README.md).
The score step needs the `openai` and `tqdm` packages (the benchmark's own dependencies).
"""
import argparse
import asyncio
import datetime
import glob
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent  # repository root
RESULTS = HERE / "results"
BASH = r"C:\Program Files\Git\bin\bash.exe" if os.path.exists(r"C:\Program Files\Git\bin\bash.exe") else "bash"
# JUDGE=opus scores with Claude Opus 5.5, the judge behind the published leaderboard numbers, through the official
# Anthropic SDK. The key is read from ANTHROPIC_API_KEY (set it in your own shell; it is never written anywhere).
# Results go to benchmark-opus/ and summary-opus.json, next to the local-judge results, never over them.
OPUS = os.environ.get("JUDGE", "").lower() == "opus"
OLLAMA = os.environ.get("JUDGE_BASE_URL", "the Claude API" if OPUS else "http://localhost:11434/v1")
JUDGE_MODEL = os.environ.get("JUDGE_MODEL", "claude-opus-5-5" if OPUS else "qwen3.8:27b")
# passed as reasoning_effort; "none" turns qwen3 thinking off. Not sent to the Opus judge.
JUDGE_THINK = os.environ.get("JUDGE_THINK", "" if OPUS else "none")
SUFFIX = "-opus" if OPUS else ""

# The two setups compared. Both use the review model set for scripts/review-local.sh (REVIEW_MODEL, MODEL_BASE_URL).
SETUPS = {
    "stock": ("stock", {}),
    "stack": ("stack", {
        "STACK_REVIEW__RULES": "true",
        "STACK_REVIEW__CODE_CONTEXT": "true",
        "STACK_REVIEW__INVESTIGATE": "true",
        "STACK_REVIEW__VERIFY_MODE": "evidence",
        "STACK_REVIEW__VERIFY_RETRY_REFUTED": "2",
        "STACK_REVIEW__PASS_FOCUS": "edges",
    }),
}


# ---------------------------------------------------------------- helpers

def env_path(name: str, arg: str | None) -> Path:
    value = arg or os.environ.get(name)
    if not value:
        sys.exit(f"set {name} or pass --{name.split('_')[-1].lower()}")
    return Path(value).resolve()


def subset() -> list[str]:
    # MARTIAN_SUBSET picks another list, e.g. holdout.json (PRs never used while tuning)
    name = os.environ.get("MARTIAN_SUBSET", "subset.json")
    return json.loads((HERE / name).read_text(encoding="utf-8"))["prs"]


def parse_url(url: str) -> tuple[str, str, int]:
    owner, repo, _, number = url.rstrip("/").split("github.com/")[1].split("/")[:4]
    return owner, repo, int(number)


def pr_id(url: str) -> str:
    _, repo, number = parse_url(url)
    return f"{repo}-{number}"


def goldens(bench: Path) -> dict[str, dict]:
    out = {}
    for f in sorted(glob.glob(str(bench / "offline" / "golden_comments" / "*.json"))):
        for entry in json.loads(Path(f).read_text(encoding="utf-8")):
            entry["source_repo"] = Path(f).stem
            out[entry["url"]] = entry
    return out


def gh(path: str) -> dict:
    return json.loads(subprocess.run(["gh", "api", path], capture_output=True, text=True, check=True,
                                     encoding="utf-8").stdout)


def git(repo: Path, *args: str, input: str | None = None) -> str:
    env = dict(os.environ, GIT_AUTHOR_NAME="martian-adapter", GIT_AUTHOR_EMAIL="adapter@localhost",
               GIT_COMMITTER_NAME="martian-adapter", GIT_COMMITTER_EMAIL="adapter@localhost")
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True,
                          input=input, env=env, encoding="utf-8").stdout.strip()


def cgit(repo: Path, script: str) -> str:
    """Run git inside the reviewer image, on the same bind mount the review uses. Checking out there keeps the
    index's stat data Linux-native, so PR-Agent's dirty check takes seconds instead of rehashing every file."""
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    mount = subprocess.run(["cygpath", "-w", str(repo)], capture_output=True, text=True).stdout.strip() or str(repo)
    return subprocess.run(["docker", "run", "--rm", "-v", f"{mount}:/repo", "-w", "/repo", "--entrypoint", "sh",
                           os.environ.get("REVIEWER_IMAGE", "asterisk-cli:dev"), "-c", f"git config --global --add safe.directory /repo && {script}"],
                          capture_output=True, text=True, check=True, env=env, encoding="utf-8").stdout


def load_meta(work: Path) -> dict:
    f = work / "prs.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


# ---------------------------------------------------------------- prepare

def cmd_prepare(args):
    """Shallow-fetch each PR's merge base and head, and make two local branches the local git provider can diff:
    mb-<n> (the merge base) and pr-<n> (one commit on top of it with the head's tree and the PR title/body as message)."""
    work = env_path("MARTIAN_WORK", args.work)
    work.mkdir(parents=True, exist_ok=True)
    meta = load_meta(work)
    for url in subset():
        if url in meta and not args.force:
            continue
        owner, repo, n = parse_url(url)
        pr = gh(f"repos/{owner}/{repo}/pulls/{n}")
        base_repo = pr["base"]["repo"]["full_name"]  # follows renames (calcom/cal.com is now calcom/cal.diy)
        head_sha = pr["head"]["sha"]
        mb = gh(f"repos/{base_repo}/compare/{pr['base']['sha']}...{head_sha}")["merge_base_commit"]["sha"]
        rdir = work / base_repo.replace("/", "__")
        if not (rdir / ".git").exists():
            rdir.mkdir(parents=True, exist_ok=True)
            git(rdir, "init", "-q")
            git(rdir, "config", "core.longpaths", "true")
            git(rdir, "config", "core.autocrlf", "false")  # Git for Windows defaults to CRLF; the container's git
            git(rdir, "config", "core.eol", "lf")          # would then see every file as modified
            git(rdir, "remote", "add", "origin", f"https://github.com/{base_repo}.git")
        print(f"{pr_id(url)}: fetching {mb[:10]} and {head_sha[:10]} into {rdir.name}", flush=True)
        try:
            git(rdir, "fetch", "-q", "--depth", "1", "--no-tags", "origin", mb, head_sha)
        except subprocess.CalledProcessError:
            git(rdir, "fetch", "-q", "--depth", "1", "--no-tags", "origin", mb, f"refs/pull/{n}/head")
        git(rdir, "branch", "-f", f"mb-{n}", mb)
        message = f"{pr['title']}\n\n{(pr.get('body') or '')[:3000]}"
        commit = git(rdir, "commit-tree", f"{head_sha}^{{tree}}", "-p", mb, "-F", "-", input=message)
        git(rdir, "branch", "-f", f"pr-{n}", commit)
        files = len([x for x in git(rdir, "diff", "--name-only", mb, commit).splitlines() if x])
        meta[url] = {"id": pr_id(url), "repo_dir": str(rdir), "number": n, "base_repo": base_repo,
                     "merge_base": mb, "head": head_sha, "title": pr["title"], "files": files,
                     "github_files": pr["changed_files"], "additions": pr["additions"], "deletions": pr["deletions"]}
        if files != pr["changed_files"]:
            print(f"  note: {files} files in our diff, GitHub says {pr['changed_files']}")
        (work / "prs.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"{len(meta)} PRs ready in {work}")


# ---------------------------------------------------------------- review

def cmd_review(args):
    work = env_path("MARTIAN_WORK", args.work)
    meta = load_meta(work)
    mode, extra = SETUPS[args.setup]
    extra = dict(extra)
    for kv in args.env or []:  # --env KEY=VALUE overrides or adds to the setup's settings
        k, _, v = kv.partition("=")
        if not k.startswith(("STACK_REVIEW__", "PR_REVIEWER__", "CONFIG__")):
            sys.exit(f"--env {k}: only STACK_REVIEW__*, PR_REVIEWER__* or CONFIG__* are passed to the reviewer")
        extra[k] = v
    out = RESULTS / args.label
    out.mkdir(parents=True, exist_ok=True)
    (out / "setup.json").write_text(json.dumps({"setup": args.setup, "mode": mode, "env": extra,
                                                "review_model": os.environ.get("REVIEW_MODEL", "openai/qwen3.6"),
                                                "pr_agent_src": os.environ.get("PR_AGENT_SRC", "reviewer/pr_agent")},
                                               indent=2), encoding="utf-8")
    wanted = set(filter(None, (args.only or "").split(",")))
    av_removed: dict[str, list[str]] = {}  # per repo: files antivirus took away, seen on an earlier PR
    for url in subset():
        m = meta[url]
        pid = m["id"]
        if wanted and pid not in wanted:
            continue
        done = out / f"{pid}.meta.json"
        prev = json.loads(done.read_text(encoding="utf-8")) if done.exists() else {}
        if prev.get("ok") and not args.force:
            continue
        # Stop retrying a PR that keeps failing: it counts as a miss. give_up.txt in the run folder names PRs to
        # stop now; otherwise a PR gets MARTIAN_MAX_ATTEMPTS tries (a failed meta without a count is one try).
        attempts = prev.get("attempts", 1) if prev else 0
        give_up = (out / "give_up.txt").read_text(encoding="utf-8").split() if (out / "give_up.txt").exists() else []
        if not args.force and (pid in give_up or attempts >= int(os.environ.get("MARTIAN_MAX_ATTEMPTS", "3"))):
            print(f"{datetime.datetime.now():%H:%M} {args.label} {pid}: not retried after {attempts} failed tries"
                  f"{' (give_up.txt)' if pid in give_up else ''}; counts as a miss", flush=True)
            continue
        rdir = Path(m["repo_dir"])
        env = {k: v for k, v in os.environ.items() if not k.startswith(("STACK_REVIEW__", "PR_REVIEWER__", "CONFIG__"))}
        env.update(extra)
        env["STACK_REVIEW__DUMP_FINDINGS_PATH"] = "/repo/findings.json"
        removed: list[str] = av_removed.get(str(rdir), [])
        checkout_failed = False
        for attempt in range(3):
            # The local git provider refuses a dirty tree. Antivirus on some machines quarantines a few files some
            # seconds after checkout (e.g. discourse config/initializers/logster.rb); when a review fails on that,
            # mark the removed files skip-worktree so the tree reads clean, and run it again.
            # Only files tracked in this PR's checkout can be marked (one missing from it used to crash the pass).
            skip = "".join(f" && {{ ! git ls-files --error-unmatch -- '{p}' >/dev/null 2>&1"
                           f" || git update-index --skip-worktree -- '{p}'; }}" for p in removed)
            unskip = "git ls-files -v | grep '^S ' | cut -c3- | xargs -r -d '\\n' git update-index --no-skip-worktree"
            try:
                cgit(rdir, f"rm -f .git/index.lock && {{ {unskip}; }} && git checkout -q -f pr-{m['number']} && git reset -q --hard"
                           f" && git clean -fdq{skip}")
            except subprocess.CalledProcessError as e:
                # A checkout failure skips this PR (no review, so a later pass retries it) instead of ending the pass.
                print(f"{datetime.datetime.now():%H:%M} {args.label} {pid}: checkout failed ({e.returncode}): "
                      f"{(e.stderr or '').strip()[-300:]}", flush=True)
                checkout_failed = True
                break
            print(f"{datetime.datetime.now():%H:%M} {args.label} {pid}: reviewing ({m['files']} files)", flush=True)
            t0 = time.time()
            # One hung model call (machine asleep, network dropped) once blocked a run for a day: cap each PR's review
            # (MARTIAN_PR_TIMEOUT seconds, default 90 min) and stop its container when the cap is hit.
            limit = int(os.environ.get("MARTIAN_PR_TIMEOUT", "5400"))
            # A file pr_timeout.txt in the run folder overrides it for later passes (read fresh per PR).
            if (out / "pr_timeout.txt").exists():
                limit = int((out / "pr_timeout.txt").read_text(encoding="utf-8").strip())
            # pr_timeout_overrides.txt: lines "<pr id> <seconds>" give single PRs their own cap.
            if (out / "pr_timeout_overrides.txt").exists():
                for line in (out / "pr_timeout_overrides.txt").read_text(encoding="utf-8").splitlines():
                    if len(line.split()) == 2 and line.split()[0] == pid:
                        limit = int(line.split()[1])
            with open(out / f"{pid}.log", "w", encoding="utf-8") as fh:
                try:
                    proc = subprocess.run([BASH, (ROOT / "scripts" / "review-local.sh").as_posix(), rdir.as_posix(),
                                           f"mb-{m['number']}", mode], env=env, stdout=fh, stderr=subprocess.STDOUT,
                                          timeout=limit)
                except subprocess.TimeoutExpired:
                    ids = subprocess.run(["docker", "ps", "-q", "--filter", "ancestor=" + os.environ.get("REVIEWER_IMAGE", "asterisk-cli:dev")],
                                         capture_output=True, text=True).stdout.split()
                    if ids:
                        subprocess.run(["docker", "stop", "-t", "5", *ids], capture_output=True)
                    fh.write(f"\nmartian_eval: stopped after {limit}s (MARTIAN_PR_TIMEOUT)\n")
                    proc = subprocess.CompletedProcess([], 124)
            seconds = round(time.time() - t0)
            ok = (rdir / "findings.json").exists()
            if ok or "not in a clean state" not in (out / f"{pid}.log").read_text(encoding="utf-8", errors="replace"):
                break
            gone = [line[3:].strip() for line in cgit(rdir, "git status --porcelain").splitlines()
                    if line.startswith(" D ")]
            removed = av_removed[str(rdir)] = sorted(set(removed) | set(gone))
            print(f"  dirty tree, files removed by antivirus: {removed[:5]}; retrying", flush=True)
        if checkout_failed:
            continue
        for src, dst in (("findings.json", "findings.json"), ("findings.json.funnel.json", "funnel.json"),
                         ("review.md", "review.md")):
            if (rdir / src).exists():
                shutil.move(str(rdir / src), str(out / f"{pid}.{dst}"))
        n = len(json.loads((out / f"{pid}.findings.json").read_text(encoding="utf-8"))) if ok else 0
        done.write_text(json.dumps({"ok": ok, "exit": proc.returncode, "seconds": seconds, "findings": n,
                                    "attempts": attempts + 1,
                                    "removed_by_antivirus": removed}, indent=2), encoding="utf-8")
        print(f"  {'ok' if ok else 'FAILED'}: {n} findings in {seconds // 60}m{seconds % 60:02d}s", flush=True)


# ---------------------------------------------------------------- score

DETAILS = re.compile(r"<details>.*?</details>", re.S)


def candidate_text(f: dict) -> str:
    """One of our findings as one benchmark candidate: where it is, the header, and the body without the agent prompt."""
    path = str(f.get("relevant_file") or "").strip()
    lines = f"{f.get('start_line')}" + (f"-{f.get('end_line')}" if f.get("end_line") not in (None, f.get("start_line")) else "")
    header = str(f.get("issue_header") or "").strip()
    body = DETAILS.sub("", str(f.get("issue_content") or "")).strip()
    return f"{path}:{lines} {header}: {body}"


def bench_modules(bench: Path):
    sys.path.insert(0, str(bench / "offline"))
    sys.path.insert(0, str(bench / "offline" / "analysis"))
    if OPUS:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            sys.exit("JUDGE=opus needs ANTHROPIC_API_KEY set in your shell")
    os.environ.setdefault("MARTIAN_API_KEY", "unused")
    # the benchmark builds an OpenAI client; with the Opus judge use_claude() replaces it before any call
    os.environ["MARTIAN_BASE_URL"] = "http://127.0.0.1:9/unused" if OPUS else OLLAMA
    os.environ["MARTIAN_MODEL"] = JUDGE_MODEL
    from code_review_benchmark import step2_5_dedup_candidates as dedup
    from code_review_benchmark import step3_judge_comments as judge
    import score_profiles
    # The benchmark expects a fast hosted API. Ollama serves one request at a time, so allow long waits.
    dedup.LLM_CALL_TIMEOUT = judge.LLM_CALL_TIMEOUT = 900
    dedup.BATCH_SIZE = judge.BATCH_SIZE = 4
    return dedup, judge, score_profiles


def use_claude(owner):
    """Give the benchmark's judge or dedup object a client with the one method it calls, backed by the Anthropic SDK."""
    from types import SimpleNamespace as NS

    import anthropic
    claude = anthropic.AsyncAnthropic(max_retries=6)

    async def create(model, messages, **_):
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        turns = [m for m in messages if m["role"] != "system"]
        response = await claude.messages.create(model=model, max_tokens=16000, system=system, messages=turns)
        if response.stop_reason != "end_turn":  # refusal or cut off: an error the benchmark retries and counts
            raise RuntimeError(f"judge stopped with {response.stop_reason}")
        text = "".join(b.text for b in response.content if b.type == "text")
        return NS(choices=[NS(message=NS(content=text))])
    owner.client = NS(chat=NS(completions=NS(create=create)))


def no_think(client):
    create = client.chat.completions.create

    async def wrapped(**kwargs):
        if JUDGE_THINK:
            kwargs.setdefault("extra_body", {})["reasoning_effort"] = JUDGE_THINK
        return await create(**kwargs)
    client.chat.completions.create = wrapped


async def score_label(label: str, bench: Path):
    dedup_mod, judge_mod, profiles = bench_modules(bench)
    out = RESULTS / label
    gold = goldens(bench)
    dedup = dedup_mod.DedupLLM()
    judge = judge_mod.LLMJudge()
    if OPUS:
        use_claude(dedup)
        use_claude(judge)
    else:
        no_think(dedup.client)
        no_think(judge.client)
    log = []
    plain_match = judge.match_comment

    async def logged_match(golden_comment, candidate, _kind="judge"):
        result = await plain_match(golden_comment, candidate)
        log.append({"kind": _kind, "golden": golden_comment, "candidate": candidate, "result": result})
        return result
    judge.match_comment = logged_match

    benchmark_data, candidates_json, groups_json, evaluations, funnel_report = {}, {}, {}, {}, {}
    for url in subset():
        pid = pr_id(url)
        meta_file = out / f"{pid}.meta.json"
        if not meta_file.exists() or not json.loads(meta_file.read_text(encoding="utf-8")).get("ok"):
            # A PR with no review is scored as an empty review: every golden comment on it counts as missed.
            print(f"{pid}: no review, scored as missed")
            findings = []
        else:
            findings = json.loads((out / f"{pid}.findings.json").read_text(encoding="utf-8"))
        funnel_file = out / f"{pid}.funnel.json"
        funnel = json.loads(funnel_file.read_text(encoding="utf-8")) if funnel_file.exists() else []
        entry = gold[url]
        texts = list(dict.fromkeys(candidate_text(f) for f in findings))  # the judge keys candidates by text
        benchmark_data[url] = {"pr_title": entry["pr_title"], "source_repo": entry["source_repo"],
                               "golden_comments": entry["comments"],
                               "reviews": [{"tool": label, "pr_url": url, "review_comments": [
                                   {"path": str(f.get("relevant_file") or "").strip(), "line": f.get("start_line"),
                                    "body": f"{f.get('issue_header')}\n\n{f.get('issue_content')}"} for f in findings]}]}
        candidates_json[url] = {label: [{"text": t, "path": None, "line": None, "source": "stack_review_findings"}
                                        for t in texts]}
        groups = [[i] for i in range(len(texts))]
        if len(texts) >= dedup_mod.MIN_CANDIDATES:
            groups = await dedup.dedup_candidates(texts, dedup_mod.DEDUP_PROMPT) or groups
        groups_json[url] = {label: groups}
        result = await judge_mod.evaluate_review(judge, entry["comments"], texts, groups)
        result["tool"] = label
        evaluations[url] = {label: result}
        # Funnel: for each golden comment we missed, did a stage drop a finding that matches it?
        lost = []
        for fn in result.get("false_negatives", []):
            hit = None
            for d in funnel:
                r = await logged_match(fn["golden_comment"], candidate_text(d), _kind="funnel")
                if r.get("match"):
                    hit = {"stage": d["stage"], "why": d["why"], "dropped": candidate_text(d)[:300]}
                    break
            lost.append({"golden_comment": fn["golden_comment"], "category": fn.get("category"),
                         "severity": fn.get("severity"), "lost_at": hit["stage"] if hit else "never found",
                         "detail": hit})
        funnel_report[url] = {"dropped_findings": len(funnel), "missed": lost}
        print(f"{pid}: {result['tp']}/{result['total_golden']} golden found, {result['fp']} FP of "
              f"{result['total_candidates']} candidates, {result['errors_count']} judge errors", flush=True)

    bdir = out / f"benchmark{SUFFIX}"
    bdir.mkdir(exist_ok=True)
    for name, data in (("benchmark_data.json", benchmark_data), ("candidates.json", candidates_json),
                       ("dedup_groups.json", groups_json), ("evaluations.json", evaluations),
                       ("funnel.json", funnel_report)):
        (bdir / name).write_text(json.dumps(data, indent=2), encoding="utf-8")
    with open(bdir / "judge_log.jsonl", "w", encoding="utf-8") as fh:
        for row in log:
            fh.write(json.dumps(row) + "\n")

    if not evaluations:
        print(f"{label}: nothing to score")
        return
    seconds = [json.loads((out / f"{pr_id(u)}.meta.json").read_text(encoding="utf-8"))["seconds"]
               for u in evaluations]
    summary = {"label": label, "judge": f"{JUDGE_MODEL} via {OLLAMA} (reasoning_effort={JUDGE_THINK})",
               "prs": len(evaluations), "candidates": sum(e[label]["total_candidates"] for e in evaluations.values()),
               "judge_errors": sum(e[label]["errors_count"] for e in evaluations.values()),
               "minutes_per_pr": round(sum(seconds) / 60 / max(1, len(seconds)), 1),
               "lost_at": {}, "profiles": {}}
    summary["comments_per_pr"] = round(summary["candidates"] / max(1, summary["prs"]), 2)
    for profile in ("core", "all"):
        summary["profiles"][profile] = profiles.score_tools(evaluations, {}, profile, 1.0)[label]
    for rep in funnel_report.values():
        for miss in rep["missed"]:
            summary["lost_at"][miss["lost_at"]] = summary["lost_at"].get(miss["lost_at"], 0) + 1
    (out / f"summary{SUFFIX}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    core = summary["profiles"]["core"]
    print(f"{label}: P {core['precision']:.0%} R {core['recall']:.0%} F1 {core['f1']:.0%} (core), "
          f"{summary['comments_per_pr']} comments/PR, missed goldens: {summary['lost_at']}")


def cmd_score(args):
    bench = env_path("MARTIAN_BENCH", args.bench)
    for label in args.labels:
        asyncio.run(score_label(label, bench))


# ---------------------------------------------------------------- hand check

def cmd_handcheck(args):
    """Write a sample of the judge's golden-level decisions (about 20%) with every candidate, to check by hand."""
    out = RESULTS / args.label
    evaluations = json.loads((out / "benchmark" / "evaluations.json").read_text(encoding="utf-8"))
    cands = json.loads((out / "benchmark" / "candidates.json").read_text(encoding="utf-8"))
    rows = []
    for url, ev in evaluations.items():
        r = ev[args.label]
        for tp in r["true_positives"]:
            rows.append((url, "match", tp))
        for fn in r["false_negatives"]:
            rows.append((url, "no match", fn))
    rng = random.Random(args.seed)
    sample = sorted(rng.sample(rows, max(1, round(len(rows) * args.frac))), key=lambda x: x[0])
    lines = [f"# Hand check of the judge: {args.label}", "",
             f"{len(sample)} of {len(rows)} golden-comment decisions (seed {args.seed}). "
             "For each: the golden comment, the judge's call, and every candidate the reviewer posted on that PR.", ""]
    for i, (url, verdict, item) in enumerate(sample, 1):
        lines += [f"## {i}. {pr_id(url)}: judge says **{verdict}**", "", f"Golden ({item.get('category')}, "
                  f"{item.get('severity')}): {item['golden_comment']}", ""]
        if verdict == "match":
            lines += [f"Matched candidate: {item['matched_candidate'][:600]}", "",
                      f"Judge's reasoning: {item.get('reasoning')}", ""]
        lines += ["Candidates:", ""] + [f"- {c['text'][:300]}" for c in cands[url][args.label]] + ["",
                  "My verdict: ", ""]
    (out / "handcheck.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {out / 'handcheck.md'} ({len(sample)} decisions)")


# ---------------------------------------------------------------- report

def cmd_report(args):
    rows, per_pr, lost = [], {}, {}
    for label in args.labels:
        s = json.loads((RESULTS / label / "summary.json").read_text(encoding="utf-8"))
        c, a = s["profiles"]["core"], s["profiles"]["all"]
        rows.append(f"| {label} | {s['prs']} | {c['precision']:.0%} | {c['recall']:.0%} ({c['tp']}/{c['tp'] + c['fn']}) | "
                    f"**{c['f1']:.0%}** | {a['f1']:.0%} | {s['comments_per_pr']} | {s['minutes_per_pr']} | {s['judge_errors']} |")
        ev = json.loads((RESULTS / label / "benchmark" / "evaluations.json").read_text(encoding="utf-8"))
        for url, e in ev.items():
            r = e[label]
            per_pr.setdefault(pr_id(url), {})[label] = f"{r['tp']}/{r['total_golden']} · {r['total_candidates']}"
        lost[label] = s["lost_at"]
    stages = sorted({k for v in lost.values() for k in v})
    md = ["| Run | PRs | Precision | Recall | F1 (core) | F1 (all) | Comments/PR | Min/PR | Judge errors |",
          "|---|---|---|---|---|---|---|---|---|", *rows, "",
          "Per PR (golden comments found / candidates posted):", "",
          "| PR | " + " | ".join(args.labels) + " |", "|---|" + "---|" * len(args.labels)]
    md += [f"| {pid} | " + " | ".join(v.get(l, "-") for l in args.labels) + " |" for pid, v in per_pr.items()]
    md += ["", "Where the missed golden comments went (funnel):", "",
           "| Run | " + " | ".join(stages) + " |", "|---|" + "---|" * len(stages)]
    md += [f"| {l} | " + " | ".join(str(lost[l].get(s, 0)) for s in stages) + " |" for l in args.labels]
    text = "\n".join(md) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", help="scratch folder for PR checkouts (or MARTIAN_WORK)")
    ap.add_argument("--bench", help="clone of withmartian/code-review-benchmark (or MARTIAN_BENCH)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_prepare)
    p = sub.add_parser("review")
    p.add_argument("label")
    p.add_argument("--setup", choices=sorted(SETUPS), required=True)
    p.add_argument("--only", help="comma list of PR ids, e.g. sentry-greptile-1")
    p.add_argument("--env", action="append", metavar="KEY=VALUE",
                   help="extra STACK_REVIEW__/PR_REVIEWER__/CONFIG__ setting for the reviewer (repeatable)")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_review)
    p = sub.add_parser("score")
    p.add_argument("labels", nargs="+")
    p.set_defaults(fn=cmd_score)
    p = sub.add_parser("handcheck")
    p.add_argument("label")
    p.add_argument("--frac", type=float, default=0.2)
    p.add_argument("--seed", type=int, default=1)
    p.set_defaults(fn=cmd_handcheck)
    p = sub.add_parser("report")
    p.add_argument("labels", nargs="+")
    p.add_argument("--out")
    p.set_defaults(fn=cmd_report)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
