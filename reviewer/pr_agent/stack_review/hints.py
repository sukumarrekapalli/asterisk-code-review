"""Static hints (experimental): cheap, deterministic checks on the changed lines, given to the model as hints.

The pattern from CodeRabbit, reviewdog and the 2026 papers on LLM + analyzer: run tools on the changed files only,
keep what lands on changed lines, and let the model confirm or ignore each hint. Never posted directly.

- Built-in patterns for bug classes local models miss (user input into URLs, HTML, SQL, shell, eval).
  Written here; not Semgrep registry rules (those are not under an open-source licence since Dec 2024).
- ruff (MIT) on changed Python files, bug and security rule groups only (no style codes, to avoid nitpicks).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from pr_agent.config_loader import get_settings
from pr_agent.log import get_logger
from pr_agent.stack_review.pipeline import changed_lines

_JS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte")
_PY = (".py",)

# (id, file suffixes, regex on one added line, hint text)
PATTERNS = [
    ("url-param-not-encoded", _JS,
     re.compile(r"""[?&][\w\[\]-]+=["'`]?\s*(\+|\$\{)(?![^;]*encodeURIComponent)"""),
     "a URL query parameter is built from a variable without encodeURIComponent/URLSearchParams"),
    ("url-param-not-encoded-py", _PY,
     re.compile(r"""[?&][\w-]+=\{[^}]+\}|[?&][\w-]+=["']\s*\+"""),
     "a URL query parameter is built from a variable without urllib.parse.quote/urlencode"),
    ("inner-html", _JS, re.compile(r"dangerouslySetInnerHTML|\.innerHTML\s*=|outerHTML\s*=|document\.write\("),
     "HTML is set from a string; if any part comes from user input this is XSS"),
    ("sql-string-build", _PY,
     re.compile(r"""(execute|executemany|raw|text)\(\s*(f["']|["'][^"']*["']\s*(%|\.format|\+))""", re.I),
     "an SQL statement is built with string formatting instead of bound parameters"),
    ("sql-string-build-js", _JS,
     re.compile(r"""(query|execute|raw)\(\s*`[^`]*\$\{""", re.I),
     "an SQL statement is built with a template string instead of bound parameters"),
    ("shell-injection", _PY, re.compile(r"shell\s*=\s*True|os\.system\(|os\.popen\("),
     "a shell command is run; if any part comes from user input this is command injection"),
    ("eval", _JS + _PY, re.compile(r"(?<![\w.])(eval|exec)\(|new Function\("),
     "code is evaluated from a string"),
    ("unsafe-deserialize", _PY, re.compile(r"pickle\.loads?\(|yaml\.load\((?![^)]*Loader=yaml\.SafeLoader)"),
     "unsafe deserialization"),
    ("float-money", _PY + _JS, re.compile(r"(price|amount|total|cents|discount)\w*\s*[*/]\s*\d+(\.\d+)?\b(?!\s*//)", re.I),
     "arithmetic on money; check rounding, int vs float, and that the result cannot go negative or over 100%"),
]

RUFF_SELECT = "F,B,S,E9,PLE,PLW,RUF006,RUF012,ASYNC"


def _cfg(key: str, default):
    value = get_settings().get(f"stack_review.{key}", default)
    return default if value is None else value


def enabled() -> bool:
    return bool(_cfg("static_hints", False))


def _pattern_hints(diff_files: dict) -> list[str]:
    hints = []
    for path, file in diff_files.items():
        head = (getattr(file, "head_file", None) or "").splitlines()
        for line_no in sorted(changed_lines(getattr(file, "patch", "") or "")):
            if line_no > len(head):
                continue
            text = head[line_no - 1]
            for rule_id, suffixes, regex, message in PATTERNS:
                if path.endswith(suffixes) and regex.search(text):
                    hints.append(f"- {path}:{line_no} [{rule_id}] {message}: `{text.strip()[:160]}`")
    return hints


def _ruff_hints(diff_files: dict) -> list[str]:
    ruff = shutil.which("ruff")
    py = {p: f for p, f in diff_files.items() if p.endswith(_PY) and getattr(f, "head_file", None)}
    if not ruff or not py:
        return []
    hints = []
    with tempfile.TemporaryDirectory(prefix="sr-ruff-") as tmp:
        for path, file in py.items():
            target = Path(tmp) / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(file.head_file, encoding="utf-8")
        try:
            out = subprocess.run([ruff, "check", "--no-cache", "--isolated", "--select", RUFF_SELECT,
                                  "--output-format", "json", "--exit-zero", "."],
                                 cwd=tmp, capture_output=True, text=True, timeout=60).stdout
            results = json.loads(out or "[]")
        except Exception as error:
            get_logger().warning(f"stack_review: ruff failed, skipping: {error}")
            return []
    for item in results:
        rel = Path(item.get("filename", "")).as_posix()
        rel = next((p for p in py if rel.endswith(p)), None)
        row = (item.get("location") or {}).get("row")
        if rel is None or row is None:
            continue
        if any(abs(row - line) <= 1 for line in changed_lines(py[rel].patch or "")):
            hints.append(f"- {rel}:{row} [ruff {item.get('code')}] {item.get('message')}")
    return hints


def build_static_hints(diff_files: dict) -> str:
    try:
        hints = _pattern_hints(diff_files) + _ruff_hints(diff_files)
    except Exception as error:
        get_logger().warning(f"stack_review: static hints failed: {error}")
        return ""
    if not hints:
        return ""
    limit = int(_cfg("static_hints_max", 25))
    get_logger().info(f"stack_review: {len(hints)} static hint(s)")
    return ("Static checks flagged these changed lines. They are hints, not findings: for each one, decide from the "
            "code whether it is a real problem in this PR (for example, whether the value can come from a user) and "
            "report only the real ones, in your own words.\n" + "\n".join(hints[:limit]))
