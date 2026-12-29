# Asterisk

**Self-hosted AI code review for GitLab merge requests.** Asterisk reads each merge request, finds real bugs and
security problems, checks every finding against the code before posting it, and leaves inline comments with a fix
you can paste into your coding agent. It runs on your own infrastructure with the model you choose, so your code
never has to leave your network.

[![tests](https://github.com/sukumarrekapalli/asterisk-code-review/actions/workflows/ci.yml/badge.svg)](https://github.com/sukumarrekapalli/asterisk-code-review/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

- **Private by design.** Works with any OpenAI-compatible server: vLLM, Ollama, LM Studio, or a hosted API if you
  prefer. One setting switches models.
- **Fewer false alarms.** Every finding goes to a second check that tries to disprove it from the code, and can search
  the repository to do so. Only findings at your chosen severity or worse are posted.
- **Fewer missed bugs.** Two review passes plus a per-file bug hunt with language checklists, and context from the
  whole repository: callers of changed functions and definitions of the functions they call.
- **Learns your team.** Rules in `.ai-review/rules/`, notes with `/remember`, and a filter that stops repeating the
  kinds of comment your team keeps dismissing.
- **Measured.** Scored on the public [Martian code review benchmark](https://github.com/withmartian/code-review-benchmark),
  with the harness and raw results in this repository.

## How it works

```mermaid
flowchart LR
  GL[GitLab<br/>MR opened or updated] -- webhook --> A[Asterisk server]
  A -- clone, diff --> GL
  A <-- prompts --> M[Your model server<br/>vLLM, Ollama, any OpenAI-compatible API]
  A -- inline comments --> GL
  A --- DB[(SQLite: team notes,<br/>feedback)]
```

Inside a review:

```mermaid
flowchart TD
  C[Context: rules, notes, related code] --> R[Review, 2 passes]
  R --> H[Bug hunt per file, in parallel]
  H --> G[Guardrails: changed lines only, no duplicates]
  G --> V[Verify: try to disprove each finding]
  V --> S[Severity gate and comment cap]
  S --> P[Post comments with a fix prompt]
```

Details: [docs/how-it-works.md](docs/how-it-works.md).

## Quick start

### Try it on your machine (no GitLab needed)

Needs Docker and a model server; [Ollama](https://ollama.com) with a coding model is the quickest to start.

```bash
git clone https://github.com/sukumarrekapalli/asterisk-code-review.git && cd asterisk-code-review
docker build -f reviewer/docker/Dockerfile --target cli -t asterisk-cli:dev reviewer
bash test-repos/setup.sh                                  # two small repos with known bugs

export REVIEW_MODEL=openai/qwen3.6                        # any model your server lists
export MODEL_BASE_URL=http://host.docker.internal:11434/v1
bash scripts/review-local.sh test-repos/sample-shop main  # writes test-repos/sample-shop/review.md
```

The review of your own repository works the same way: check out the branch, then
`scripts/review-local.sh <path> <target-branch>`.

### Run it for your team

| Option | Use when | Guide |
|---|---|---|
| Docker Compose | one server, quick start | [deploy/docker](deploy/docker/docker-compose.yml) |
| Kubernetes | production; one manifest file | [deploy/kubernetes](deploy/kubernetes/asterisk.yaml) |
| GitLab CI job | GitLab cannot reach your servers | [deploy/gitlab-ci](deploy/gitlab-ci/asterisk-review.gitlab-ci.yml) |

Step by step, including the GitLab bot user and webhook: **[docs/setup.md](docs/setup.md)**.

The image is built from [`reviewer/docker/Dockerfile`](reviewer/docker/Dockerfile) (target `gitlab_webhook`) for
`linux/amd64` and `linux/arm64`.

## Models

Any model behind an OpenAI-compatible API works. For teams, vLLM serving an open coding model with a 64k+ context is
the best fit: it handles parallel requests, so a review takes a few minutes. Set
`STACK_REVIEW__HUNT_CONCURRENCY=8` and `STACK_REVIEW__VERIFY_CONCURRENCY=8` there; keep 1-2 on Ollama.
See [docs/models.md](docs/models.md).

## Benchmark

On the 50 PRs of the Martian code review benchmark, Asterisk v2 with the open `qwen3.6` model (4-bit, self-hosted)
scored **39.9% F1** (40.5% precision, 39.2% recall), 36.2% on the 35 PRs not used for tuning. Our run used a local
judge model, while the published scores of hosted tools used Claude Opus, so compare with care.
Full results, caveats and how to rerun: **[docs/benchmarks.md](docs/benchmarks.md)**.

## Commands in merge requests

| Comment | Effect |
|---|---|
| `/review` | review again |
| `/remember <note>` | save a team note that later reviews use |
| `/remember list`, `/remember forget <id>` | manage notes |

## Configuration

Every setting can be set as an environment variable. The ones you are likely to change, and the full list:
[docs/configuration.md](docs/configuration.md).

## Repository layout

```
reviewer/          the reviewer: PR-Agent fork with the Asterisk pipeline in pr_agent/stack_review/
deploy/            Docker Compose, Kubernetes and GitLab CI setups
docs/              setup, models, configuration, how it works, benchmarks
eval/              benchmark harnesses: Martian benchmark and planted-bug scorer, with results
test-repos/        two small repositories with planted bugs
scripts/           review-local.sh: review a local branch without GitLab
```

## Status and limits

- GitLab is the tested platform. PR-Agent's GitHub, Bitbucket and Azure DevOps support is still in the code but the
  Asterisk pipeline has not been tested there.
- Review quality depends mostly on the model. Small models miss more and are slower to verify.
- One server replica: the SQLite file for notes and feedback has a single writer.

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

## Licence

MIT, see [LICENSE](LICENSE). Asterisk is built on [PR-Agent](https://github.com/the-pr-agent/pr-agent) (MIT); see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
