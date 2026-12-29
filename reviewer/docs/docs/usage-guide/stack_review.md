# Asterisk review pipeline

Asterisk additions to `/review` (`pr_agent/stack_review`), off unless `stack_review.enabled = true`. The project's
documentation is in the repository root: `docs/how-it-works.md`, `docs/configuration.md`, `docs/models.md`.

When enabled, after the model's review is parsed and before it is published:

1. **Bug checklist** (`checklist`): common bug classes are added to the review prompt.
2. **Extra passes** (`review_passes`, `pass_focus`): the review runs again, told which findings already exist, to look
   for different bugs; with `pass_focus = "edges"` it looks at boundaries, invariants and encoding.
3. **Bug hunt** (`hunt`): the changed files are reviewed again a few at a time, with a language checklist, the full
   changed regions and related code. Calls run in parallel up to `hunt_concurrency`; a failed call is replaced by
   smaller ones (`hunt_split_on_failure`). `hunt_lenses = "default,state"` adds a pass on races and shared state, and
   `hunt_tool_steps` lets the hunt search the repository.
4. **Severity**: each finding carries P0 (critical) to P3 (low); untagged findings get `default_severity`.
5. **Guardrails**: findings must touch a changed line, or the lines next to a deletion, within `near_changed_lines`.
   Duplicates on the same lines are merged (`dedupe_by_text` also requires similar wording).
6. **Verify** (`verify`, `verifier_model`, `verify_mode`): each finding goes back to a model with the code around it.
   With `verify_mode = "refute"` a finding is dropped only when the verifier can disprove it from the code; undecided
   findings stay. `verify_retry_refuted` asks again before dropping. Calls run in parallel up to `verify_concurrency`.
7. **Gate and cap**: findings at `min_severity` or worse are posted, most severe first, at most `max_comments`.
   `keep_confirmed_below` also lets through findings the verifier confirmed one level below `min_severity`.
8. **Coding-agent prompt** (`agent_prompt`): each finding ends with a collapsible prompt to paste into a coding agent.

## Context from the repository

- **Rules** (`rules`): Markdown files under `.ai-review/rules/` on the target branch, one rule per file, with optional
  front matter `paths:` (globs) and `severity:`. Only rules whose paths match a changed file are used. Read from the
  target branch, so an MR cannot change the rules of its own review. `AGENTS.md` / `CLAUDE.md` come through
  `config.repo_context_files`.
- **Notes** (`db_path`): `/remember <note>` in an MR comment stores a team note for the project; `/remember list`,
  `/remember forget <id>`. Notes are added to every later review of that project.
- **Related code** (`code_context`): a shallow clone of the repository (GitLab: the MR head via
  `refs/merge-requests/<iid>/head`; the token goes in an HTTP header, never in the URL). Uses of changed functions and
  definitions of called functions are added to the prompt and to the verifier.
- **Investigator** (`investigate`): the verifier may call `search_code`, `find_usages` and `read_file` on that clone
  before deciding. It falls back to the plain verifier if the model cannot call tools.

## Learning from feedback

With `db_path`, `feedback_filter` and an `embedding_model`, every posted finding is embedded and stored. Reactions are
read back from GitLab on the next review of the MR: thumbs down = rejected, thumbs up = useful, a thread resolved by
the reviewer after a fix = addressed, a thread a person resolved without replying = ignored. A new finding is dropped
when at least `feedback_min_similar` rejected or ignored findings are within `feedback_similarity`. P0 and security
findings are never dropped.

## Optional and experimental

- `static_hints`: built-in patterns and ruff's bug and security rules run on the changed lines; hits go to the model as
  hints to confirm or ignore and are never posted directly.
- `verify_mode = "evidence"`: the verifier traces one concrete input and may refute only by quoting the code that rules
  the bug out.
- `extra_pass_findings_only`: the extra review pass writes only findings, which saves output tokens.
- `verify_prefix_cache`: the verifier prompt puts shared context first, so the model server can reuse its prompt cache.
- Claude models: set the model to `anthropic/<model>` and the key in `ANTHROPIC__KEY`. `claude_max_tokens` limits the
  output of tool-using calls.
- `dump_findings_path`: writes the posted findings and a "funnel" of which step dropped each other finding, for the
  benchmark harness.

## Configuration

See the `[stack_review]` section of `configuration.toml`.
