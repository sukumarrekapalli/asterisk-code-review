"""Asterisk additions to PR-Agent's /review. See pipeline.py and docs/how-it-works.md."""

from pr_agent.stack_review.checkout import open_checkout
from pr_agent.stack_review.context import build_related_code
from pr_agent.stack_review.hints import build_static_hints
from pr_agent.stack_review.hints import enabled as static_hints_enabled
from pr_agent.stack_review.pipeline import (
    FOCUS_PASSES,
    checklist,
    code_context_enabled,
    dump_findings,
    focus_passes,
    is_enabled,
    process_review,
    review_passes,
    rules_enabled,
    wants_checkout,
)
from pr_agent.stack_review.rules import build_rules_text, project_key
from pr_agent.stack_review.store import enabled as store_enabled

__all__ = ["FOCUS_PASSES", "build_static_hints", "focus_passes", "static_hints_enabled", "build_related_code", "build_rules_text", "checklist", "code_context_enabled", "dump_findings",
           "is_enabled", "open_checkout", "process_review", "project_key", "review_passes", "rules_enabled",
           "store_enabled", "wants_checkout"]
