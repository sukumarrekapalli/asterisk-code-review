# Contributing

Thanks for helping. Issues and pull requests are welcome.

## Before you open a pull request

1. Keep changes to the upstream PR-Agent code under `reviewer/` small, so upstream updates stay easy to merge. Put new
   review logic in `reviewer/pr_agent/stack_review/` behind a setting that is off by default.
2. Add or update unit tests. The Asterisk tests need no model server:

   ```bash
   docker build -f reviewer/docker/Dockerfile --target test -t asterisk-test:dev reviewer
   docker run --rm asterisk-test:dev python -m pytest -q tests/unittest/test_stack_review.py \
     tests/unittest/test_stack_review_hunt.py tests/unittest/test_config_reference.py
   ```

3. If you add a setting, also regenerate the settings page:
   `python reviewer/scripts/generate_config_reference.py` (run from `reviewer/`).
4. If your change claims better reviews, show it: run the planted-bug scorer or the Martian benchmark
   (see [docs/benchmarks.md](docs/benchmarks.md)) before and after, and put both numbers in the pull request.

## Ground rules for prompts and benchmarks

Never put benchmark answers, golden comments or wording taken from them into prompts, checklists or rules. Tune on the
benchmark's tuning subset only and report the untouched PRs separately.
