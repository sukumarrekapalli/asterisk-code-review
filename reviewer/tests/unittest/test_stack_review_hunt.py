"""Tests for the bug-hunt recall stage (pr_agent/stack_review/hunt.py)."""
import asyncio
from types import SimpleNamespace

from pr_agent.config_loader import get_settings
from pr_agent.stack_review import hunt


def _file(name, patch="@@ -1,2 +1,3 @@\n+x = 1\n", head="a\nb\nc\n", edit_type="MODIFIED"):
    return SimpleNamespace(filename=name, patch=patch, head_file=head, edit_type=edit_type)


def test_eligible_skips_lockfiles_minified_and_deleted():
    assert hunt._eligible(_file("src/app.py"))
    assert not hunt._eligible(_file("package-lock.json"))
    assert not hunt._eligible(_file("src/app.py", edit_type="DELETED"))
    assert not hunt._eligible(_file("src/app.py", patch=""))


def test_affinity_puts_test_next_to_source():
    src, test = _file("pkg/foo.py"), _file("pkg/tests/test_foo.py")
    assert hunt._affinity_key(src) == hunt._affinity_key(test)


def test_batches_respect_budget_and_file_cap():
    files = [_file(f"pkg/f{i}.py", patch="@@ -1 +1 @@\n+" + "y" * 1000) for i in range(30)]
    groups = hunt.batches(files, max_chars=6000, max_files=12)
    assert sum(len(g) for g in groups) == 12
    assert all(len(g) <= 10 for g in groups)
    assert all(len(g) >= 1 for g in groups)


def test_numbered_regions_merges_close_hunks():
    head = "\n".join(f"line{i}" for i in range(1, 101))
    patch = "@@ -10,1 +10,1 @@\n+x\n@@ -14,1 +14,1 @@\n+y\n"
    text = hunt.numbered_regions(head, patch, margin=3, max_chars=10000)
    assert "    7 | line7" in text and "   17 | line17" in text
    assert "..." not in text


def test_parse_strips_think_and_fences_and_drops_incomplete():
    response = ("<think>hmm</think>```yaml\nfindings:\n"
                "- relevant_file: a.py\n  issue_header: Bug\n  issue_content: x\n"
                "- issue_header: no file\n```")
    found = hunt._parse(response)
    assert len(found) == 1 and found[0]["relevant_file"] == "a.py"
    assert hunt._parse("not yaml: [") == []


def test_checklist_adds_language_blocks():
    text = hunt.checklist_for([_file("a.py"), _file("b.go")])
    assert hunt.LANGUAGE["python"] in text and hunt.LANGUAGE["go"] in text


def test_hunt_off_by_default():
    assert get_settings().get("stack_review.hunt") is False
    assert not hunt.enabled()


def test_hunt_never_raises_when_model_fails():
    class Broken:
        async def chat_completion(self, **_):
            raise RuntimeError("model down")

    found = asyncio.run(hunt.hunt(Broken(), "m", [_file("src/app.py")], []))
    assert found == []


def test_refute_addon_is_appended_in_refute_mode():
    from pr_agent.stack_review.agent import REFUTE_ADDON
    assert "uncertain" in REFUTE_ADDON.lower()


class _Model:
    """Answers with one finding per file, and times out when a call holds more than `limit` files."""

    def __init__(self, limit):
        self.limit, self.calls, self.replays = limit, [], []

    async def chat_completion(self, model, system, user, temperature=0.2):
        names = [line[4:] for line in user.splitlines() if line.startswith("### ")]
        self.calls.append(names)
        self.replays.append(get_settings().config.get("retry_same_model_on_timeout"))
        if len(names) > self.limit:
            raise TimeoutError("busy")
        return "findings:\n" + "".join(f"- relevant_file: {n}\n  start_line: 1\n  end_line: 1\n  severity: P2\n"
                                       f"  issue_header: bug\n  issue_content: x\n" for n in names), None


def _hunt(model, count, monkeypatch, **settings):
    monkeypatch.setitem(get_settings().config, "retry_same_model_on_timeout", True)
    for key, value in settings.items():
        monkeypatch.setitem(get_settings().stack_review, key, value)
    return asyncio.run(hunt.hunt(model, "m", [_file(f"src/m{i}.py") for i in range(count)], []))


def test_failed_batch_is_split_twice_and_not_replayed(monkeypatch):
    model = _Model(limit=1)
    assert len(_hunt(model, 4, monkeypatch)) == 4
    assert sorted(len(c) for c in model.calls) == [1, 1, 1, 1, 2, 2, 4]
    assert model.replays[0] is False  # a batch that can be split is not sent again as it was
    assert get_settings().config.get("retry_same_model_on_timeout") is True


def test_failed_batch_is_lost_when_splitting_is_off(monkeypatch):
    model = _Model(limit=1)
    assert _hunt(model, 4, monkeypatch, hunt_split_on_failure=False) == []
    assert len(model.calls) == 1 and model.replays == [True]


def test_single_file_gets_one_smaller_try_then_gives_up(monkeypatch):
    model = _Model(limit=0)
    assert _hunt(model, 1, monkeypatch) == []
    assert len(model.calls) == 2


def test_batch_of_ten_ends_when_nothing_answers(monkeypatch):
    model = _Model(limit=0)
    assert _hunt(model, 10, monkeypatch) == []
    assert len(model.calls) <= 15


def _finding(**kw):
    return {"relevant_file": "a.py", "start_line": 1, "end_line": 1, "issue_header": "h", "issue_content": "c",
            "_severity": "P2", **kw}


def test_finding_on_a_deletion_only_hunk_is_kept():
    from pr_agent.stack_review import pipeline
    file = _file("a.py", patch="@@ -40,5 +40,4 @@\n a\n b\n-    check()\n c\n d\n")
    assert pipeline.deletion_edges(file.patch) == {41, 42}
    assert pipeline.apply_guardrails([_finding(start_line=42, end_line=42)], {"a.py": file}, 0)
    assert not pipeline.apply_guardrails([_finding(start_line=60, end_line=60)], {"a.py": file}, 3)


def test_reversed_line_range_keeps_the_finding_at_its_start():
    from pr_agent.stack_review import pipeline
    kept = pipeline.apply_guardrails([_finding(start_line=2, end_line=1)], {"a.py": _file("a.py")}, 3)
    assert [(k["start_line"], k["end_line"]) for k in kept] == [(2, 2)]


def test_keep_confirmed_below_lets_only_confirmed_findings_through(monkeypatch):
    from pr_agent.stack_review import pipeline
    monkeypatch.setitem(get_settings().stack_review, "min_severity", "P2")
    monkeypatch.setitem(get_settings().stack_review, "keep_confirmed_below", True)

    async def verdict(_ai, _model, issue, *_):
        return {"verdict": issue["issue_header"], "severity": "P3", "evidence": ""}

    monkeypatch.setattr(pipeline, "verify_issue", verdict)
    # same file, separate lines, so dedupe leaves both alone
    patch = "@@ -1,1 +1,20 @@\n" + "+x\n" * 20
    issues = [_finding(issue_header="confirmed", severity="P3"),
              _finding(issue_header="uncertain", severity="P3", start_line=9, end_line=9)]
    review = asyncio.run(pipeline.process_review({"key_issues_to_review": issues}, {"a.py": _file("a.py", patch=patch)},
                                                 None, "m"))
    assert [i["issue_header"].split(" · ")[1] for i in review["key_issues_to_review"]] == ["confirmed"]


def _reply(content="", calls=None, thinking=None):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
        content=content, tool_calls=calls, thinking_blocks=thinking))])


def test_tool_loop_follows_claude_rules(monkeypatch):
    from pr_agent.stack_review import agent
    sent = []
    call = SimpleNamespace(id="t1", function=SimpleNamespace(name="search_code", arguments='{"pattern": "x"}'),
                           model_dump=lambda: {"id": "t1"})
    replies = [_reply(calls=[call], thinking=[{"type": "thinking", "signature": "s"}]), _reply("findings: []")]

    async def fake(**kwargs):
        sent.append({**kwargs, "messages": list(kwargs["messages"])})
        return replies[len(sent) - 1]

    monkeypatch.setattr(agent.litellm, "acompletion", fake)
    monkeypatch.setattr(agent, "run_tool", lambda *_: "nothing")
    out = asyncio.run(agent.tool_loop("anthropic/claude-opus-5-5", None, "s", "u", 1))
    assert out == "findings: []"
    assert all("temperature" not in s and s["tools"] for s in sent)
    assert sent[1]["tool_choice"] == "none"
    assert sent[1]["messages"][2]["thinking_blocks"][0]["signature"] == "s"


def test_batches_run_side_by_side_up_to_the_limit(monkeypatch):
    running, peak = 0, 0

    class Slow(_Model):
        async def chat_completion(self, **kwargs):
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0.02)
            running -= 1
            return await super().chat_completion(**kwargs)

    model = Slow(limit=99)
    found = _hunt(model, 6, monkeypatch, hunt_max_chars=1, hunt_concurrency=3)
    assert len(model.calls) == 6 and peak == 3
    assert [f["relevant_file"] for f in found] == [f"src/m{i}.py" for i in range(6)]  # order does not depend on timing
