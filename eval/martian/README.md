# Martian code review benchmark

`martian_eval.py` scores Asterisk on the 50 offline PRs of the
[Martian code review benchmark](https://github.com/withmartian/code-review-benchmark) (MIT): real PRs from Sentry,
Cal.com, Grafana, Keycloak and Discourse with human-written "golden comments". Hosted review tools publish their scores
on the same PRs at [codereview.withmartian.com](https://codereview.withmartian.com).

```mermaid
flowchart LR
  L[PR list<br/>subset / holdout / all50] --> P[prepare: merge base + head<br/>as two local branches]
  P --> R[review: scripts/review-local.sh<br/>stock PR-Agent or Asterisk]
  R --> F[findings + funnel]
  F --> D[benchmark dedup]
  D --> J[benchmark judge<br/>vs golden comments]
  J --> S[benchmark scoring<br/>precision, recall, F1]
```

The review step is ours; dedup, judge and scoring are the benchmark's own code, imported from your clone of it.
Each Asterisk finding becomes one candidate, so the benchmark's step 2 (extracting issues from free-text comments) is
not needed.

## Run it

Needs Docker with the CLI image, `gh` signed in (to look up the PRs), a model server for the reviewer, and Python with
`openai` and `tqdm` (plus `anthropic` for the Claude judge).

```bash
docker build -f reviewer/docker/Dockerfile --target cli -t asterisk-cli:dev reviewer
git clone --depth 1 https://github.com/withmartian/code-review-benchmark.git /data/bench
export MARTIAN_BENCH=/data/bench MARTIAN_WORK=/data/martian-work   # PR checkouts: several GB
export REVIEW_MODEL=openai/qwen3.6 MODEL_BASE_URL=http://host.docker.internal:11434/v1

python eval/martian/martian_eval.py prepare                          # default list: subset.json (15 PRs)
python eval/martian/martian_eval.py review my-run --setup stack
python eval/martian/martian_eval.py score my-run
python eval/martian/martian_eval.py report my-run --out my-run.md
```

- **Which PRs:** `MARTIAN_SUBSET=all50.json` for all 50, `holdout.json` for the 10 held-out PRs. `review` skips PRs
  that already have a result (`--force` redoes them, `--only a,b` picks some).
- **Settings:** `--env KEY=VALUE` passes any `STACK_REVIEW__*` setting to the reviewer.
- **Judge:** the published scores we compare with use Claude Opus 5.5 as judge. `JUDGE=opus` with `ANTHROPIC_API_KEY` set uses Claude
  (`JUDGE_MODEL` picks the model); results go to `benchmark-opus/` and `summary-opus.json`. Without it, a local judge
  is used: `JUDGE_BASE_URL` (default `http://localhost:11434/v1`) and `JUDGE_MODEL` (default `qwen3.8:27b`).
  Compare with published numbers only when the judge is the same.
- **Hand check:** `handcheck <label>` prints a 20% sample of the judge's decisions to check by hand.
- **Fair numbers:** tune only on `subset.json`. Report the other 35 PRs, and `holdout.json` within them, separately.

## Results

[`results/v2-all50/`](results/v2-all50/) holds a complete 50-PR run: each PR's findings and timing, the files in
the benchmark's own formats, and the scores. See [docs/benchmarks.md](../../docs/benchmarks.md).
