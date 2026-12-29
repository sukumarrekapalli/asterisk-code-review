"""Unit tests for pr_agent/stack_review (Asterisk additions). No model calls."""

import asyncio
import subprocess
from pathlib import Path
from types import SimpleNamespace

from pr_agent.algo.utils import load_yaml
from pr_agent.stack_review import pipeline, rules
from pr_agent.stack_review.agent import run_tool
from pr_agent.stack_review.checkout import RepoCheckout
from pr_agent.stack_review.context import build_related_code, symbols_from_patch

PATCH = """@@ -1,4 +1,6 @@ class Cart:
 a = 1
-b = 2
+b = 3
+c = 4
 d = 5
@@ -20,2 +22,3 @@ def total():
 x = 1
+y = 2
"""


def test_changed_lines_counts_only_added_lines():
    assert pipeline.changed_lines(PATCH) == {2, 3, 23}


def test_normalize_severity():
    assert pipeline.normalize_severity("p1") == "P1"
    assert pipeline.normalize_severity("Critical") == "P0"
    assert pipeline.normalize_severity("whatever") is None


def _issue(file, start, end, sev="P2", header="Bug"):
    return {"relevant_file": file, "start_line": start, "end_line": end, "issue_header": header,
            "issue_content": "text", "_severity": sev}


def test_guardrails_drop_out_of_diff_and_duplicates():
    files = {"a.py": SimpleNamespace(patch=PATCH)}
    issues = [_issue("a.py", 2, 2), _issue("a.py", 2, 3, "P0"), _issue("a.py", 12, 12), _issue("b.py", 1, 1)]
    kept = pipeline.apply_guardrails(issues, files, near=3)
    assert len(kept) == 1 and kept[0]["_severity"] == "P0"


def test_process_review_gates_caps_and_adds_agent_prompt(monkeypatch):
    settings = {"verify": False, "min_severity": "P1", "max_comments": 1}
    monkeypatch.setattr(pipeline, "_cfg", lambda key, default: settings.get(key, default))
    files = {"a.py": SimpleNamespace(patch=PATCH)}
    review = {"key_issues_to_review": [
        {"relevant_file": "a.py", "start_line": 2, "end_line": 2, "issue_header": "Low", "issue_content": "x",
         "severity": "P3"},
        {"relevant_file": "a.py", "start_line": 23, "end_line": 23, "issue_header": "Crash", "issue_content": "y",
         "severity": "P1"},
    ]}
    asyncio.run(pipeline.process_review(review, files, ai_handler=None, review_model="m"))
    issues = review["key_issues_to_review"]
    assert [i["issue_header"] for i in issues] == ["P1 High · Crash"]
    assert "Prompt for your coding agent" in issues[0]["issue_content"]
    assert not any(k.startswith("_") for k in issues[0])


def test_blockify_repairs_unquoted_values_with_quotes_and_colons():
    text = ("review:\n  key_issues_to_review:\n    - relevant_file: a.py\n"
            "      issue_content: uses f\"x LIKE '%{e}%'\" which: breaks\n      start_line: 3\n")
    data = load_yaml(text, first_key="review")
    assert data["review"]["key_issues_to_review"][0]["start_line"] == 3


def test_symbols_from_patch_finds_changed_and_called_functions():
    patch = ("@@ -1,3 +1,3 @@\n-export function formatPrice(cents: number) {\n"
             "+export function formatPrice(amount: number, currency = \"USD\") {\n+  return toMoney(amount);\n")
    ctx = symbols_from_patch(patch)
    assert ctx.changed_symbols == ["formatPrice"]
    assert "toMoney" in ctx.called_symbols


def _git_repo(tmp_path: Path) -> RepoCheckout:
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.local")
    git("config", "user.name", "t")
    (tmp_path / "price.ts").write_text("export function formatPrice(amount) { return amount }\n")
    (tmp_path / "card.ts").write_text("import { formatPrice } from './price'\nformatPrice(product.priceCents)\n")
    (tmp_path / ".ai-review" / "rules").mkdir(parents=True)
    (tmp_path / ".ai-review" / "rules" / "money.md").write_text(
        "---\npaths: [\"*.ts\"]\nseverity: P1\n---\nMoney is integer cents.\n")
    (tmp_path / ".ai-review" / "rules" / "sql.md").write_text("---\npaths: [\"db/**\"]\n---\nUse parameters.\n")
    git("add", "-A")
    git("commit", "-qm", "init")
    return RepoCheckout(path=tmp_path, target_ref="main", owned=False)


def test_related_code_finds_untouched_caller(tmp_path):
    checkout = _git_repo(tmp_path)
    patch = "@@ -1 +1 @@\n-export function formatPrice(cents) {}\n+export function formatPrice(amount) {}\n"
    text, per_file = build_related_code(checkout, {"price.ts": SimpleNamespace(patch=patch)})
    assert "card.ts:2" in text and "priceCents" in text
    assert "price.ts" in per_file


def test_rules_are_scoped_by_path(tmp_path):
    checkout = _git_repo(tmp_path)
    loaded = rules.load_rules(checkout, ["price.ts"])
    assert [r["source"] for r in loaded] == [".ai-review/rules/money.md"]
    assert loaded[0]["severity"] == "P1"


def test_agent_tools_stay_inside_the_repository(tmp_path):
    checkout = _git_repo(tmp_path)
    assert run_tool(checkout, "read_file", {"path": "../../etc/passwd"}) == "file not found"
    assert "card.ts:2" in run_tool(checkout, "find_usages", {"symbol": "formatPrice"})


# --- experimental features (Dec 2026 research round) ---

def test_parse_verdict_reads_trace_first_answers():
    answer = ("trace: page=1, size=10 gives slice(10, 20): items 0-9 are never shown\n"
              "verdict: confirmed\nseverity: P1\nevidence: line 16 `results.slice(page * PAGE_SIZE, ...)`")
    result = pipeline._parse_verdict(answer)
    assert result["verdict"] == "confirmed" and result["severity"] == "P1"


def test_parse_verdict_falls_back_to_regex_on_broken_yaml():
    answer = "trace: a: b: c \"x' \nverdict: refuted\nseverity: P3\nevidence: guarded by `if not items: return 0`"
    assert pipeline._parse_verdict(answer)["verdict"] == "refuted"


def test_focus_passes_set_the_pass_count(monkeypatch):
    settings = {"pass_focus": "boundaries, encoding, nonsense"}
    monkeypatch.setattr(pipeline, "_cfg", lambda key, default: settings.get(key, default))
    assert pipeline.focus_passes() == ["boundaries", "encoding"]
    assert pipeline.review_passes() == 3


class _Handler:
    def __init__(self, verdicts):
        self.verdicts = list(verdicts)

    async def chat_completion(self, model, system, user, temperature):
        return f"verdict: {self.verdicts.pop(0)}\nseverity: P1\nevidence: line 3", "stop"


def _verify(monkeypatch, verdicts, retries=2):
    settings = {"verify_retry_refuted": retries, "verify_mode": "evidence"}
    monkeypatch.setattr(pipeline, "_cfg", lambda key, default: settings.get(key, default))
    file = SimpleNamespace(patch=PATCH, head_file="a\nb\nc\n")
    return asyncio.run(pipeline.verify_issue(_Handler(verdicts), "m", _issue("a.py", 2, 2), file))


def test_refutation_must_survive_retries(monkeypatch):
    assert _verify(monkeypatch, ["refuted", "confirmed", "uncertain"])["verdict"] == "disputed"
    assert _verify(monkeypatch, ["refuted", "refuted", "confirmed"])["verdict"] == "refuted"
    assert _verify(monkeypatch, ["confirmed"])["verdict"] == "confirmed"


def test_static_hint_patterns_flag_changed_lines_only(monkeypatch):
    from pr_agent.stack_review import hints
    monkeypatch.setattr(hints, "_cfg", lambda key, default: default)
    head = 'const a = 1;\nfetch("/api/search?q=" + query);\nfetch("/api/x?q=" + encodeURIComponent(q));\n'
    patch = "@@ -1,1 +1,3 @@\n const a = 1;\n+fetch(\"/api/search?q=\" + query);\n+fetch(\"/api/x?q=\" + encodeURIComponent(q));\n"
    found = hints._pattern_hints({"src/a.ts": SimpleNamespace(patch=patch, head_file=head)})
    assert len(found) == 1 and "src/a.ts:2" in found[0] and "url-param-not-encoded" in found[0]


def test_funnel_records_where_findings_were_dropped(monkeypatch):
    settings = {"verify": False, "min_severity": "P1"}
    monkeypatch.setattr(pipeline, "_cfg", lambda key, default: settings.get(key, default))
    files = {"a.py": SimpleNamespace(patch=PATCH)}
    review = {"key_issues_to_review": [
        {"relevant_file": "a.py", "start_line": 2, "end_line": 2, "issue_header": "Low", "issue_content": "x",
         "severity": "P3"},
        {"relevant_file": "a.py", "start_line": 12, "end_line": 12, "issue_header": "Far", "issue_content": "y",
         "severity": "P1"},
    ]}
    asyncio.run(pipeline.process_review(review, files, ai_handler=None, review_model="m"))
    stages = {d["issue_header"]: d["stage"] for d in pipeline.FUNNEL}
    assert stages == {"Far": "guardrail", "Low": "severity_gate"}


def test_refute_retries_stop_once_decided(monkeypatch):
    # Second refute settles it: the third call is never made (the handler would fail if it were).
    handler = _Handler(["refuted", "refuted"])
    settings = {"verify_retry_refuted": 2, "verify_mode": "evidence"}
    monkeypatch.setattr(pipeline, "_cfg", lambda key, default: settings.get(key, default))
    file = SimpleNamespace(patch=PATCH, head_file="a\nb\nc\n")
    assert asyncio.run(pipeline.verify_issue(handler, "m", _issue("a.py", 2, 2), file))["verdict"] == "refuted"
    assert handler.verdicts == []
    # With 4 retries, three non-refutes in a row already guarantee "disputed": the last retry is skipped.
    handler = _Handler(["refuted", "confirmed", "confirmed", "confirmed", "refuted"])
    settings["verify_retry_refuted"] = 4
    assert asyncio.run(pipeline.verify_issue(handler, "m", _issue("a.py", 2, 2), file))["verdict"] == "disputed"
    assert handler.verdicts == ["refuted"]


def test_prefix_cache_prompt_puts_shared_parts_first(monkeypatch):
    seen = []

    class Capture(_Handler):
        async def chat_completion(self, model, system, user, temperature):
            seen.append(user)
            return await super().chat_completion(model, system, user, temperature)

    file = SimpleNamespace(patch=PATCH, head_file="a\nb\nc\n")
    for flag in (False, True):
        monkeypatch.setattr(pipeline, "_cfg", lambda key, default, f=flag: {"verify_prefix_cache": f}.get(key, default))
        asyncio.run(pipeline.verify_issue(Capture(["confirmed"]), "m", _issue("a.py", 2, 2), file, related="def caller(): ..."))
    plain, cached = seen
    assert plain.index("Finding (") < plain.index("Changed lines")
    assert cached.index("Changed lines") < cached.index("def caller") < cached.index("Finding (")
    # Same information either way.
    for part in ("Changed lines", "def caller", "Finding (", "line numbers on the left"):
        assert part in plain and part in cached
