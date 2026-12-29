"""Team review rules and memories (Phase 1).

Rules live in the repository, one Markdown file per rule under ``.ai-review/rules/`` (one rule per file, but
plain files and no 10-rule limit). Optional front matter scopes a rule to paths and sets its severity:

    ---
    paths: ["src/api/**", "*.sql"]
    severity: P1
    ---
    Every endpoint must check the caller's tenant before reading data.
    Bad:  repo.get(id)
    Good: repo.get(id, tenant=ctx.tenant)

Rules are read from the TARGET branch, so an MR cannot change the rules its own review uses.
CLAUDE.md / AGENTS.md are already read by PR-Agent's ``config.repo_context_files``.
Memories are short team notes added from an MR comment (``/remember ...``) and kept in the store.
"""

from __future__ import annotations

import fnmatch

import yaml

from pr_agent.config_loader import get_settings
from pr_agent.log import get_logger
from pr_agent.stack_review import store
from pr_agent.stack_review.checkout import RepoCheckout


def _cfg(key: str, default):
    value = get_settings().get(f"stack_review.{key}", default)
    return default if value is None else value


def _split_front_matter(text: str) -> tuple[dict, str]:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            try:
                meta = yaml.safe_load(parts[1]) or {}
                if isinstance(meta, dict):
                    return meta, parts[2].strip()
            except yaml.YAMLError:
                pass
    return {}, text.strip()


def _matches(paths, changed_files: list[str]) -> bool:
    if not paths:
        return True
    if isinstance(paths, str):
        paths = [paths]
    for pattern in paths:
        for f in changed_files:
            if fnmatch.fnmatch(f, pattern) or fnmatch.fnmatch(f, pattern.rstrip("/") + "/*"):
                return True
    return False


def load_rules(checkout: RepoCheckout | None, changed_files: list[str]) -> list[dict]:
    if checkout is None:
        return []
    folder = str(_cfg("rules_dir", ".ai-review/rules")).strip("/")
    rules = []
    for rel in checkout.list_target_files(folder)[: int(_cfg("max_rules", 100))]:
        if not rel.endswith(".md"):
            continue
        text = checkout.read_target_file(rel)
        if not text:
            continue
        meta, body = _split_front_matter(text)
        if body and _matches(meta.get("paths"), changed_files):
            rules.append({"source": rel, "severity": str(meta.get("severity") or "").upper() or None, "text": body})
    return rules


def project_key(git_provider) -> str:
    for attr in ("_superproject_path",):
        fn = getattr(git_provider, attr, None)
        if callable(fn):
            try:
                value = fn()
                if value:
                    return str(value)
            except Exception:
                pass
    repo_path = getattr(git_provider, "repo_path", None)
    if repo_path:
        return f"local:{getattr(repo_path, 'name', repo_path)}"
    return str(getattr(git_provider, "id_project", "") or "unknown")


def build_rules_text(checkout: RepoCheckout | None, changed_files: list[str], project: str) -> str:
    try:
        rules = load_rules(checkout, changed_files)
    except Exception as error:
        get_logger().warning(f"stack_review: could not load rules: {error}")
        rules = []
    memories = store.list_memories(project, int(_cfg("max_memories", 30))) if store.enabled() else []
    if not rules and not memories:
        return ""
    budget = int(_cfg("rules_max_chars", 6000))
    parts = ["Team review rules for this repository. Flag a violation only in the PR's changed lines, name the "
             "rule's file in the issue, and use the rule's severity when it gives one."]
    for rule in rules:
        sev = f" (severity {rule['severity']})" if rule["severity"] else ""
        parts.append(f"### Rule from {rule['source']}{sev}\n{rule['text']}")
    if memories:
        parts.append("### Team notes (from /remember)\n" + "\n".join(f"- {m['text']}" for m in memories))
    text = "\n\n".join(parts)
    return text[:budget]
