# How Asterisk works

Asterisk is built on [PR-Agent](https://github.com/the-pr-agent/pr-agent) (MIT). PR-Agent provides the GitLab integration,
diff handling and comment publishing. Asterisk adds a review pipeline in `reviewer/pr_agent/stack_review/` that aims
for fewer missed bugs and fewer false alarms, with open models running on your own hardware.

```mermaid
flowchart TD
  E[MR opened or updated] --> D[Diff + MR title and description]
  D --> C[Context: team rules, /remember notes,<br/>callers and definitions from the whole repo]
  C --> R[Review: 2 passes, the second told what the first found<br/>and focused on edge cases]
  R --> H[Bug hunt: changed files a few at a time,<br/>with a language checklist, calls in parallel]
  H --> G[Guardrails: on changed lines only, no duplicates]
  G --> V[Verify each finding: the model tries to disprove it,<br/>and may search and read the repo]
  V --> S[Severity gate P0-P3, feedback filter, comment cap]
  S --> P[Inline MR comments, each with a<br/>paste-ready prompt for a coding agent]
```

## The steps

| Step | What it does | Main settings |
|---|---|---|
| Context | Clones the MR head (shallow, token in a header), finds callers of changed functions and definitions of called ones, reads team rules from `.ai-review/rules/` on the target branch and `/remember` notes | `code_context`, `rules`, `db_path` |
| Review | PR-Agent's review prompt with a bug checklist, run twice; the second pass is told what the first found and looks at boundaries, invariants and encoding | `review_passes`, `pass_focus`, `checklist` |
| Bug hunt | Looks at each changed file again, a few files per call, with the full changed regions, the other files' changes and the related code. Failed calls are retried with smaller batches | `hunt`, `hunt_concurrency`, `hunt_split_on_failure` |
| Guardrails | Drops findings that do not touch a changed line (or the lines next to a deletion) and merges duplicates | `near_changed_lines`, `dedupe_by_text` |
| Verify | Each finding goes back to a model that must disprove it from the code to drop it. With `investigate`, the verifier can call `search_code`, `find_usages` and `read_file` | `verify_mode`, `investigate`, `verify_concurrency` |
| Gate and cap | Posts findings at `min_severity` or worse, most severe first, at most `max_comments` | `min_severity`, `max_comments`, `keep_confirmed_below` |
| Feedback | Remembers thumbs up/down and resolved threads, and stops posting the kinds of comment the team keeps rejecting (needs an embedding model) | `feedback_filter`, `embedding_model` |
| Coding-agent prompt | Each comment ends with a short prompt you can paste into Claude Code, Codex or Cursor to fix it | `agent_prompt` |

Every setting is in the `[stack_review]` section of `reviewer/pr_agent/settings/configuration.toml` and can be set as
an environment variable: `stack_review.min_severity` becomes `STACK_REVIEW__MIN_SEVERITY`. The full list with defaults
is in [configuration.md](configuration.md).

## Why these steps

- **Recall.** A single review call with a mid-size open model names only a few findings, so most real bugs are never
  proposed. The extra pass and the per-file bug hunt ask again with different framing.
- **Precision.** Every finding has to survive a verifier that tries to disprove it with evidence from the code, and
  code-enforced rules (changed lines only, severity gate, cap), not just prompt instructions.
- **Context.** Many real bugs sit between files: a changed signature with an untouched caller, a wrapper that no longer
  reaches the wrapped object. Related code and the investigator tools make those visible.
- **Measurable.** Every review can write which step dropped each finding (`dump_findings_path`), and the benchmark
  harness uses that to show where missed bugs were lost.

## Changes to PR-Agent itself

Kept small so upstream updates stay easy to merge:

- `pr_agent/commands/pr_reviewer.py`: adds context before the model call, runs the pipeline after it.
- `pr_agent/agent/command_registry.py`: registers `/remember`.
- `pr_agent/settings/pr_reviewer_prompts.toml`: asks for a severity per finding when the pipeline is on.
- `pr_agent/algo/utils.py`: one more YAML repair for answers from local models.
- `pr_agent/settings/configuration.toml`: the `[stack_review]` defaults (everything off unless `enabled = true`).
