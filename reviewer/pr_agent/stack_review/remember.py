"""``/remember`` comment command: team notes the reviewer applies to every later review of this project.

    /remember money is always integer cents in this repo; never flag int division on amounts
    /remember list
    /remember forget 3
"""

from __future__ import annotations

from pr_agent.config_loader import get_settings
from pr_agent.git_providers import get_git_provider_with_context
from pr_agent.log import get_logger
from pr_agent.stack_review import store
from pr_agent.stack_review.rules import project_key


class PRRemember:
    def __init__(self, pr_url: str, args=None, ai_handler=None):
        self.git_provider = get_git_provider_with_context(pr_url)
        self.args = [str(a) for a in (args or [])]

    def _reply(self, text: str) -> None:
        if get_settings().config.publish_output:
            self.git_provider.publish_comment(text)
        get_logger().info(f"stack_review /remember: {text}")

    async def run(self):
        if not store.enabled():
            self._reply("Memories are not switched on for this reviewer (`stack_review.db_path` is empty).")
            return ""
        project = project_key(self.git_provider)
        words = [a for a in self.args if not a.startswith("--")]
        if not words:
            self._reply("Usage: `/remember <note>`, `/remember list`, `/remember forget <id>`")
            return ""
        if words[0].lower() == "list":
            memories = store.list_memories(project)
            body = "\n".join(f"- **{m['id']}**: {m['text']}" for m in memories) or "No notes yet."
            self._reply(f"**Team notes for this project**\n\n{body}")
            return ""
        if words[0].lower() == "forget" and len(words) == 2 and words[1].isdigit():
            ok = store.forget_memory(project, int(words[1]))
            self._reply(f"Forgot note {words[1]}." if ok else f"There is no note {words[1]}.")
            return ""
        text = " ".join(words).strip()
        if len(text) > 500:
            self._reply("Please keep a note under 500 characters.")
            return ""
        memory_id = store.add_memory(project, text)
        self._reply(f"Noted (#{memory_id}). I'll apply this in later reviews of this project: {text}")
        return ""
