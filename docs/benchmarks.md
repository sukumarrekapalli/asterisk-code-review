# Benchmarks

Two ways to measure Asterisk are included. Both can be rerun with the scripts in `eval/`.

## 1. Martian code review benchmark (50 real PRs)

The [Martian code review benchmark](https://github.com/withmartian/code-review-benchmark) has 50 PRs from Sentry,
Cal.com, Grafana, Keycloak and Discourse, each with human-written "golden comments" naming the real problems. The
benchmark's own dedup, judge and scoring code decides which review comments match a golden comment. Results of hosted
review tools on the same PRs are published at [codereview.withmartian.com](https://codereview.withmartian.com).

### Result: Asterisk v2 with `qwen3.6` on a self-hosted Ollama

| Scoring | Precision | Recall | F1 |
|---|---|---|---|
| Default ("core" categories) | 40.5% (62 of 153 comments) | 39.2% (62 of 158 known bugs) | **39.9%** |
| All golden comments, style included | 40.5% | 35.8% | 38.0% |

On average 3.1 comments per PR. All 50 PRs were reviewed and scored with no judge errors. A review that failed or
timed out would have counted as a miss.

| PR set | F1 |
|---|---|
| All 50 | 39.9% |
| 35 PRs never used for tuning | 36.2% |
| 15 PRs used for tuning | 47.5% |
| 10 holdout PRs (within the 35, never looked at) | 30.3% |

By project (10 PRs each, so one bug moves the number by several points): cal.com 48.0%, grafana 41.9%, keycloak
41.5%, sentry 37.7%, discourse 31.0%.

### Read these numbers with care

- **Different judge.** The published scores of hosted tools were judged by Claude Opus. Our run was judged by
  `qwen3.8:27b` on our own server because no Claude key was available at the time. The comparison is close, not exact.
  On the published leaderboard, F1 on these 50 PRs ranges from about 14% to 63%; our 39.9% sits in the middle.
- **Tuning.** Settings and prompts were tuned on 15 of the 50 PRs (`eval/martian/subset.json`). The 35 untuned PRs
  (36.2%) are the fairer number. No benchmark answers or wording from golden comments were put into prompts,
  checklists or rules.
- **Hardware.** The run used a 4-bit open model on a shared GPU server that handled one request at a time: about 50
  minutes per PR. On 26 of the 50 PRs at least one bug-hunt call timed out and its files were skipped in that step.
  v4 (`hunt_split_on_failure`, `hunt_concurrency`) fixes this; its score has not been measured yet.
- **Where misses come from.** Of the 111 missed golden comments, 90 were never proposed by the model, 10 were cut by
  the severity gate, 4 refuted by the verifier, 4 merged as duplicates and 3 were too far from the changed lines. A
  stronger model is the biggest lever.

The raw data is in [`eval/martian/results/v2-all50/`](../eval/martian/results/v2-all50/): each PR's findings and
timing, the files in the benchmark's own formats, and the scores. To rerun it, see
[`eval/martian/README.md`](../eval/martian/README.md).

## 2. Planted-bug test repositories (quick check)

`test-repos/` holds two small repositories, a Python shop and a React search page, with 11 known bugs on a feature
branch (SQL injection, XSS, auth bypass, off-by-one, missing effect dependency, money as float and others). See
`test-repos/PLANTED-BUGS.md`. A run takes a few minutes and is good for checking a change before a long benchmark run.

```bash
bash test-repos/setup.sh                      # unpacks the bundles
python eval/run_eval.py my-change             # reviews both, scores against eval/bugs.yaml
```

Results are appended to `eval/results/scores.md`. With 11 bugs, a difference of one bug is noise.

### Same review, two model servers

The sample-shop merge request (6 known bugs) reviewed with the same Asterisk settings on two servers, one run each:

| Server and model | Parallel calls | Review time | Known bugs in posted comments |
|---|---|---|---|
| vLLM, `qwen3.8-flash-next` | 8 hunt, 8 verify | 4 min 5 s | 5 of 6 |
| Ollama, `qwen3.6` (4-bit, shared server) | 1 hunt, 2 verify | 17 min 42 s | 5 of 6 |

Both missed one bug, a different one each. On Ollama one bug-hunt call timed out after 10 minutes and was retried
with fewer files, which is where most of its time went.
