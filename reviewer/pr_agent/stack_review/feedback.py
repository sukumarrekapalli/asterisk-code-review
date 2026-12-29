"""Feedback filter (Phase 3): stay quiet about the kinds of comments this team keeps rejecting.

Learning from feedback: embed every posted comment, record
how the team reacted (thumbs down, thread resolved without a change, or fixed), and block a new comment
when it closely resembles several rejected ones. Security and P0 findings are never blocked.

Signals we can read today on GitLab: thumbs up/down on our comments, and whether the thread was resolved.
PR-Agent's own finding state also marks findings as addressed across pushes.
"""

from __future__ import annotations

import math

import litellm

from pr_agent.config_loader import get_settings
from pr_agent.log import get_logger
from pr_agent.stack_review import store

_NEVER_BLOCK = ("security", "inject", "xss", "auth", "secret", "credential", "permission")


def _cfg(key: str, default):
    value = get_settings().get(f"stack_review.{key}", default)
    return default if value is None else value


def enabled() -> bool:
    return store.enabled() and bool(_cfg("feedback_filter", False)) and bool(_cfg("embedding_model", ""))


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


async def embed(texts: list[str]) -> list[list[float]] | None:
    model = str(_cfg("embedding_model", ""))
    if not model or not texts:
        return None
    kwargs = {"model": model, "input": texts}
    base = get_settings().get("openai.api_base", None)
    if model.startswith("openai/") and base:
        kwargs["api_base"] = base
        kwargs["api_key"] = get_settings().get("openai.key", None) or "none"
    try:
        response = await litellm.aembedding(**kwargs)
        return [item["embedding"] for item in response.data]
    except Exception as error:
        get_logger().warning(f"stack_review: embedding call failed, feedback filter skipped: {error}")
        return None


def finding_text(issue: dict) -> str:
    return f"{str(issue.get('issue_header') or '').strip()}\n{str(issue.get('issue_content') or '').strip()}"[:2000]


async def filter_and_record(issues: list[dict], project: str, mr: str) -> list[dict]:
    """Drop findings that look like ones the team rejected; record the rest for future feedback."""
    if not enabled() or not issues:
        return issues
    vectors = await embed([finding_text(i) for i in issues])
    if vectors is None:
        return issues
    rejected = store.findings_with_feedback(project, ("down", "ignored"))
    threshold = float(_cfg("feedback_similarity", 0.8))
    min_similar = int(_cfg("feedback_min_similar", 3))
    kept = []
    for issue, vector in zip(issues, vectors):
        text = finding_text(issue).lower()
        protected = issue.get("_severity") == "P0" or any(w in text for w in _NEVER_BLOCK)
        similar = [r for r in rejected if _cosine(vector, r["embedding"]) >= threshold]
        if not protected and len(similar) >= min_similar:
            get_logger().info(f"stack_review: feedback filter dropped '{issue.get('issue_header')}' "
                              f"(like {len(similar)} rejected comments)")
            continue
        issue["_embedding"] = vector
        kept.append(issue)
    return kept


def record(issues: list[dict], project: str, mr: str) -> None:
    if not store.enabled():
        return
    for issue in issues:
        try:
            store.add_finding(project, mr, str(issue.get("relevant_file") or "").strip(),
                              str(issue.get("issue_header") or "").strip(), str(issue.get("issue_content") or ""),
                              str(issue.get("_severity_final") or ""), issue.pop("_embedding", None),
                              note_ref=f"{mr}|{str(issue.get('relevant_file') or '').strip()}|"
                                       f"{str(issue.get('issue_header') or '').strip()[:120]}")
        except Exception as error:
            get_logger().warning(f"stack_review: could not record finding: {error}")


def sync_gitlab_feedback(git_provider, project: str) -> int:
    """Read reactions and resolved state for our earlier comments on this MR. Returns how many were updated."""
    if not store.enabled() or type(git_provider).__name__ != "GitLabProvider":
        return 0
    mr = getattr(git_provider, "mr", None)
    if mr is None:
        return 0
    mr_key = str(getattr(mr, "iid", ""))
    pending = [f for f in store.findings_awaiting_feedback(project) if f["mr"] == mr_key]
    if not pending:
        return 0
    updated = 0
    try:
        discussions = mr.discussions.list(get_all=True)
    except Exception as error:
        get_logger().warning(f"stack_review: could not read MR discussions for feedback: {error}")
        return 0
    for finding in pending:
        header = finding["note_ref"].split("|", 2)[-1]
        for discussion in discussions:
            notes = discussion.attributes.get("notes") or []
            if not notes or header not in str(notes[0].get("body") or ""):
                continue
            first = notes[0]
            verdict = None
            try:
                note = mr.notes.get(first["id"])
                awards = [a.name for a in note.awardemojis.list(get_all=True)]
                if "thumbsdown" in awards:
                    verdict = "down"
                elif "thumbsup" in awards:
                    verdict = "up"
            except Exception:
                pass
            if verdict is None and first.get("resolved"):
                author = (first.get("author") or {}).get("username")
                resolver = (first.get("resolved_by") or {}).get("username")
                # we resolve our own thread when the flagged line was fixed (auto_resolve_fixed_inline_threads);
                # a human resolving it with no reply means they chose not to act on it
                if resolver and resolver == author:
                    verdict = "addressed"
                elif len(notes) == 1:
                    verdict = "ignored"
            if verdict:
                store.set_feedback(finding["id"], verdict)
                updated += 1
            break
    if updated:
        get_logger().info(f"stack_review: recorded team feedback for {updated} earlier comment(s)")
    return updated
