# Third-party notices

Asterisk includes or uses the work below. Each part keeps its own licence. The MIT licences require that the
copyright notice and permission notice stay with every copy, so they are reproduced here and kept in place.

## PR-Agent (MIT): included, modified

`reviewer/` is a fork of [PR-Agent](https://github.com/the-pr-agent/pr-agent) v0.51.0, an open-source project
originally created by Qodo and now maintained by its community. Its licence and copyright notice are kept unchanged in
[`reviewer/LICENSE`](reviewer/LICENSE) ("Copyright (c) 2026 The PR Agent").

Asterisk changed it: the review pipeline in `reviewer/pr_agent/stack_review/` is new, and PR-Agent's reviewer,
settings, prompts and command registry have small changes to call it (see `docs/how-it-works.md`, "Changes to
PR-Agent itself"). Asterisk is not affiliated with or endorsed by the PR-Agent maintainers or Qodo. "PR-Agent" and
"Qodo" are used here only to say where the code comes from.

## Martian code review benchmark (MIT): data included in results

`eval/martian/` runs the dedup, judge and scoring code of
[withmartian/code-review-benchmark](https://github.com/withmartian/code-review-benchmark) from your own clone; that
code is not copied here. The result files in `eval/martian/results/` do contain data from the benchmark (PR titles
and golden comments), so its licence applies to those parts:

```
MIT License

Copyright (c) 2025 Martian (withmartian.com)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

The benchmark PRs come from Sentry, Cal.com, Grafana, Keycloak and Discourse. Review findings in the result files
quote short excerpts of their code to point at a line; that code stays under each project's own licence.

## Used at run time, not included

The container image installs [ruff](https://github.com/astral-sh/ruff) (MIT) for optional static hints, and the Python
packages listed in `reviewer/pyproject.toml` and `reviewer/uv.lock`, each under its own licence.

## Ideas, not code

Some review techniques were inspired by published research papers and by how other review tools describe their
approach. No code or prompt text from them is included; all prompts are written for Asterisk.
