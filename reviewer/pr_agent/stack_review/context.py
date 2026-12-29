"""Code context from the rest of the repository (Phase 2a).

For the functions and classes an MR changes, find where they are used elsewhere (blast radius), and for
the functions the new code calls, find their definitions. The snippets go into the review prompt as
unchanged "related code", so the model can see e.g. that a changed signature breaks an untouched caller.

Like a code graph lookup (dependencies, usage sites), but simpler: it uses
git grep on a checkout instead of a stored graph: no index to build or keep fresh, good enough for
small and mid-size repos. A tree-sitter graph in Postgres can replace `_find_*` later without changing callers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from pr_agent.config_loader import get_settings
from pr_agent.stack_review.checkout import RepoCheckout

_DEF_PATTERNS = [
    re.compile(r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)"),                                  # Python
    re.compile(r"^\s*class\s+([A-Za-z_]\w*)"),                                              # Python/JS/TS/Java
    re.compile(r"\bfunction\s*\*?\s*([A-Za-z_$][\w$]*)"),                                   # JS/TS
    re.compile(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>"),
    re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)"),                              # Go
    re.compile(r"^\s*(?:pub\s+)?fn\s+([A-Za-z_]\w*)"),                                      # Rust
    re.compile(r"^\s*(?:export\s+)?(?:interface|type|enum)\s+([A-Za-z_]\w*)"),              # TS types
]
_CALL_RE = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)\s*\(")
_HUNK_CONTEXT_RE = re.compile(r"^@@ [^@]+ @@\s*(.*)$")
_SKIP = {
    "if", "for", "while", "return", "print", "len", "str", "int", "float", "dict", "list", "set", "tuple", "range",
    "super", "self", "this", "new", "typeof", "await", "async", "function", "catch", "switch", "elif", "else",
    "not", "and", "or", "isinstance", "getattr", "setattr", "open", "map", "filter", "sum", "min", "max", "sorted",
    "console", "require", "import", "export", "from", "with", "assert", "raise", "throw", "try", "useState",
    "useEffect", "useMemo", "useCallback", "useRef", "then", "push", "slice", "join", "split", "format", "get",
    "append", "extend", "keys", "values", "items", "toString", "parseInt", "fetch", "Promise", "Error", "String",
    "Number", "Boolean", "Array", "Object", "Math", "JSON", "Date",
}
_MIN_NAME = 3


@dataclass
class FileContext:
    changed_symbols: list[str] = field(default_factory=list)
    called_symbols: list[str] = field(default_factory=list)


def _cfg(key: str, default):
    value = get_settings().get(f"stack_review.{key}", default)
    return default if value is None else value


def _names_in(line: str) -> list[str]:
    names = []
    for pattern in _DEF_PATTERNS:
        names += pattern.findall(line)
    return [n for n in names if len(n) >= _MIN_NAME and n not in _SKIP]


def symbols_from_patch(patch: str) -> FileContext:
    ctx = FileContext()
    changed: list[str] = []
    called: list[str] = []
    for raw in (patch or "").splitlines():
        match = _HUNK_CONTEXT_RE.match(raw)
        if match:
            changed += _names_in(match.group(1))
            continue
        if raw.startswith(("+++", "---")):
            continue
        if raw.startswith(("+", "-")):
            body = raw[1:]
            changed += _names_in(body)
            if raw.startswith("+"):
                called += [n for n in _CALL_RE.findall(body) if len(n) >= _MIN_NAME and n not in _SKIP]
    ctx.changed_symbols = list(dict.fromkeys(changed))
    ctx.called_symbols = [n for n in dict.fromkeys(called) if n not in ctx.changed_symbols]
    return ctx


def _snippet(checkout: RepoCheckout, rel_path: str, line_no: int, before: int, after: int) -> str:
    try:
        lines = (checkout.path / rel_path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    lo, hi = max(1, line_no - before), min(len(lines), line_no + after)
    return "\n".join(f"{n:>5} | {lines[n - 1]}" for n in range(lo, hi + 1))


def _grep(checkout: RepoCheckout, args: list[str]) -> list[tuple[str, int]]:
    out = checkout.git("grep", "-n", "-I", "--no-color", *args, timeout=30)
    hits = []
    for line in out.splitlines():
        parts = line.split(":", 2)
        if len(parts) >= 2 and parts[1].isdigit():
            hits.append((parts[0], int(parts[1])))
    return hits


def _find_usages(checkout: RepoCheckout, name: str, exclude_file: str, limit: int) -> list[tuple[str, int]]:
    hits = _grep(checkout, ["-w", "-e", name, "--", ".", f":!{exclude_file}"])
    return hits[:limit]


def _find_definition(checkout: RepoCheckout, name: str, exclude_file: str) -> tuple[str, int] | None:
    pattern = (rf"((def|function|func|fn|class|interface|type)\s+{re.escape(name)}\b)|"
               rf"((const|let|var)\s+{re.escape(name)}\s*[:=])")
    for path, line in _grep(checkout, ["-E", "-e", pattern, "--", ".", f":!{exclude_file}"]):
        return path, line
    return None


def build_related_code(checkout: RepoCheckout, diff_files: dict) -> tuple[str, dict[str, str]]:
    """Returns (text for the review prompt, per-file text for the verifier)."""
    max_chars = int(_cfg("context_max_chars", 12000))
    max_usages = int(_cfg("context_max_usages", 5))
    max_symbols = int(_cfg("context_max_symbols", 12))
    sections: list[tuple[str, str]] = []  # (file it is about, text)
    seen_sites: set[tuple[str, int]] = set()
    symbols_done = 0
    for rel_path, file in diff_files.items():
        ctx = symbols_from_patch(getattr(file, "patch", "") or "")
        for name in ctx.changed_symbols:
            if symbols_done >= max_symbols:
                break
            usages = [u for u in _find_usages(checkout, name, rel_path, max_usages) if u not in seen_sites]
            if not usages:
                continue
            symbols_done += 1
            parts = [f"### Uses of `{name}` (changed in {rel_path}) elsewhere in the repository"]
            for path, line in usages:
                seen_sites.add((path, line))
                parts.append(f"{path}:{line}\n{_snippet(checkout, path, line, 3, 3)}")
            sections.append((rel_path, "\n".join(parts)))
        for name in ctx.called_symbols:
            if symbols_done >= max_symbols:
                break
            found = _find_definition(checkout, name, rel_path)
            if not found or found in seen_sites:
                continue
            symbols_done += 1
            seen_sites.add(found)
            path, line = found
            sections.append((rel_path, f"### Definition of `{name}` (called in {rel_path})\n{path}:{line}\n"
                                       f"{_snippet(checkout, path, line, 1, 12)}"))
    if not sections:
        return "", {}
    header = ("Related code from the rest of the repository. It is unchanged by this PR; use it to check how the "
              "changed code is called and what it calls (for example a changed signature or return value that "
              "breaks a caller). Report problems only in the PR's changed lines.\n\n")
    text, per_file, used = header, {}, len(header)
    for rel_path, section in sections:
        if used + len(section) + 2 > max_chars:
            break
        text += section + "\n\n"
        used += len(section) + 2
        per_file[rel_path] = per_file.get(rel_path, "") + section + "\n\n"
    return text.rstrip(), per_file
