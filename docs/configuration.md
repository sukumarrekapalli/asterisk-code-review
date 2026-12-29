# Configuration

All Asterisk settings live in the `[stack_review]` section of `reviewer/pr_agent/settings/configuration.toml`. Set any
of them as an environment variable (ConfigMap, `.env`, CI variables): the name is the section and key in capitals,
joined by two underscores. PR-Agent's own settings work the same way (`CONFIG__MODEL`, `GITLAB__URL`,
`PR_REVIEWER__NUM_MAX_FINDINGS`); see `reviewer/docs/docs/usage-guide/configuration_reference.md`.

## The settings you will change

| Setting | Why |
|---|---|
| `CONFIG__MODEL`, `OPENAI__API_BASE` | Which model and server. See [models.md](models.md). |
| `STACK_REVIEW__HUNT_CONCURRENCY`, `STACK_REVIEW__VERIFY_CONCURRENCY` | Parallel model calls: 8 on vLLM, 1-2 on Ollama. |
| `STACK_REVIEW__MIN_SEVERITY` | `P2` posts medium and up; `P1` only high and critical. |
| `STACK_REVIEW__MAX_COMMENTS` | Most comments per review. |
| `STACK_REVIEW__REVIEW_PASSES` | `1` is faster, `2` finds more. |
| `STACK_REVIEW__INVESTIGATE` | Lets the verifier search the repository. Needs a model with tool calling. |
| `GITLAB__URL` | Your GitLab address. |

The files in `deploy/` already contain a tested starting set. Defaults below are what you get with no setting at all;
everything is off until `STACK_REVIEW__ENABLED=true`.

## All pipeline settings

| Key | Environment variable | Default | What it does |
|---|---|---|---|
| `enabled` | `STACK_REVIEW__ENABLED` | `false` | turn on all stack_review steps |
| `min_severity` | `STACK_REVIEW__MIN_SEVERITY` | `"P1"` | post findings at this severity or worse (P0 most severe ... P3) |
| `default_severity` | `STACK_REVIEW__DEFAULT_SEVERITY` | `"P2"` | severity given to a finding the model left untagged |
| `max_comments` | `STACK_REVIEW__MAX_COMMENTS` | `6` | most findings posted per review, most severe first |
| `near_changed_lines` | `STACK_REVIEW__NEAR_CHANGED_LINES` | `3` | a finding must touch a changed line or sit this many lines from one |
| `verify` | `STACK_REVIEW__VERIFY` | `true` | ask the verifier model to confirm or refute each finding before posting |
| `verifier_model` | `STACK_REVIEW__VERIFIER_MODEL` | `""` | LiteLLM model name for the verify step; empty uses config.model |
| `verify_concurrency` | `STACK_REVIEW__VERIFY_CONCURRENCY` | `2` | verifier calls in parallel |
| `keep_uncertain` | `STACK_REVIEW__KEEP_UNCERTAIN` | `false` | keep P2/P3 findings the verifier could not decide (P0/P1 are always kept unless refuted) |
| `agent_prompt` | `STACK_REVIEW__AGENT_PROMPT` | `true` | add a "prompt for your coding agent" block to each finding |
| `review_passes` | `STACK_REVIEW__REVIEW_PASSES` | `1` | run the review prompt this many times (1-4) and merge the findings before dedupe and verify |
| `checklist` | `STACK_REVIEW__CHECKLIST` | `"default"` | bug checklist added to the review prompt: "default", "none", or your own text |
| `dump_findings_path` | `STACK_REVIEW__DUMP_FINDINGS_PATH` | `""` | write the findings about to be published to this JSON file (eval harness); empty = off |
| `rules` | `STACK_REVIEW__RULES` | `false` | add rules from .ai-review/rules/*.md on the target branch (and /remember notes) to the prompt |
| `rules_dir` | `STACK_REVIEW__RULES_DIR` | `".ai-review/rules"` | folder of rule files (Markdown, optional front matter with paths and severity) |
| `rules_max_chars` | `STACK_REVIEW__RULES_MAX_CHARS` | `6000` | most characters of rules and notes added to the prompt |
| `max_rules` | `STACK_REVIEW__MAX_RULES` | `100` | most rule files read |
| `max_memories` | `STACK_REVIEW__MAX_MEMORIES` | `30` | most /remember notes added to the prompt |
| `code_context` | `STACK_REVIEW__CODE_CONTEXT` | `false` | add uses of changed functions and definitions of called functions from the whole repo |
| `context_max_chars` | `STACK_REVIEW__CONTEXT_MAX_CHARS` | `12000` | most characters of related code added to the prompt |
| `context_max_usages` | `STACK_REVIEW__CONTEXT_MAX_USAGES` | `5` | most usage sites shown per changed symbol |
| `context_max_symbols` | `STACK_REVIEW__CONTEXT_MAX_SYMBOLS` | `12` | most symbols looked up per review |
| `checkout_depth` | `STACK_REVIEW__CHECKOUT_DEPTH` | `50` | git history depth of the repository checkout (GitLab) |
| `checkout_timeout` | `STACK_REVIEW__CHECKOUT_TIMEOUT` | `180` | seconds allowed for fetching the repository checkout |
| `investigate` | `STACK_REVIEW__INVESTIGATE` | `false` | the verifier may search and read the repository with tools before deciding |
| `investigate_max_steps` | `STACK_REVIEW__INVESTIGATE_MAX_STEPS` | `4` | most tool-call rounds per finding |
| `db_path` | `STACK_REVIEW__DB_PATH` | `""` | SQLite file for /remember notes and team feedback (e.g. /data/asterisk.db); empty = off |
| `feedback_filter` | `STACK_REVIEW__FEEDBACK_FILTER` | `false` | drop findings that closely resemble comments the team rejected |
| `embedding_model` | `STACK_REVIEW__EMBEDDING_MODEL` | `""` | LiteLLM embedding model for the feedback filter, e.g. "openai/qwen3-embedding:0.6b" |
| `feedback_similarity` | `STACK_REVIEW__FEEDBACK_SIMILARITY` | `0.8` | cosine similarity that counts as "the same kind of comment" (tune on real feedback; model-dependent) |
| `feedback_min_similar` | `STACK_REVIEW__FEEDBACK_MIN_SIMILAR` | `3` | block a finding when at least this many rejected comments are that similar |
| `verify_mode` | `STACK_REVIEW__VERIFY_MODE` | `"strict"` | "evidence": verifier traces one concrete input and may refute only by quoting the code that rules the bug out |
| `verify_retry_refuted` | `STACK_REVIEW__VERIFY_RETRY_REFUTED` | `0` | re-ask the verifier this many times when it refutes; keep the finding unless most runs refute (e.g. 2) |
| `pass_focus` | `STACK_REVIEW__PASS_FOCUS` | `""` | extra passes with a focus instead of "find different bugs", comma list of: boundaries, invariants, encoding |
| `static_hints` | `STACK_REVIEW__STATIC_HINTS` | `false` | run built-in patterns and ruff on the changed lines and give the hits to the model as hints |
| `static_hints_max` | `STACK_REVIEW__STATIC_HINTS_MAX` | `25` | most static hints added to the prompt |
| `extra_pass_findings_only` | `STACK_REVIEW__EXTRA_PASS_FINDINGS_ONLY` | `false` | extra review passes write only findings, not the effort/security/tests sections that get thrown away |
| `verify_prefix_cache` | `STACK_REVIEW__VERIFY_PREFIX_CACHE` | `false` | verifier prompt puts the diff and related code before the finding, so the model server can reuse its prompt cache |
| `hunt` | `STACK_REVIEW__HUNT` | `false` | after the review passes, review the changed files a few at a time with a language bug checklist; the verifier filters the results |
| `hunt_max_files` | `STACK_REVIEW__HUNT_MAX_FILES` | `60` | safety limit for very large PRs: most changed files hunted (the biggest changes win) |
| `hunt_max_chars` | `STACK_REVIEW__HUNT_MAX_CHARS` | `24000` | about how much diff and code goes into one hunt call |
| `hunt_max_findings` | `STACK_REVIEW__HUNT_MAX_FINDINGS` | `8` | most findings kept from one hunt call |
| `hunt_margin` | `STACK_REVIEW__HUNT_MARGIN` | `40` | lines of the new file shown above and below each change |
| `hunt_lenses` | `STACK_REVIEW__HUNT_LENSES` | `"default"` | comma list: default, state (a second pass on races, shared state, error paths) |
| `keep_confirmed_below` | `STACK_REVIEW__KEEP_CONFIRMED_BELOW` | `false` | let a verifier-CONFIRMED finding one level below min_severity through |
| `hunt_split_on_failure` | `STACK_REVIEW__HUNT_SPLIT_ON_FAILURE` | `true` | a bug hunt call that fails (e.g. times out) is replaced by smaller ones instead of being skipped |
| `hunt_concurrency` | `STACK_REVIEW__HUNT_CONCURRENCY` | `1` | bug hunt calls sent at the same time; raise it on servers that batch requests (vLLM: 8), keep 1-2 on Ollama |
| `hunt_tool_steps` | `STACK_REVIEW__HUNT_TOOL_STEPS` | `0` | let the bug hunt search and read the repository, at most this many rounds per call (0 = off) |
| `claude_max_tokens` | `STACK_REVIEW__CLAUDE_MAX_TOKENS` | `16000` | output limit, thinking included, for tool-using calls when the model is a Claude model |
| `dedupe_by_text` | `STACK_REVIEW__DEDUPE_BY_TEXT` | `false` | overlapping findings count as duplicates only if their wording is similar too |
| `dedupe_min_overlap` | `STACK_REVIEW__DEDUPE_MIN_OVERLAP` | `0.25` |  |
