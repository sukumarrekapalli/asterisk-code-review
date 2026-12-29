"""A local copy of the repository under review, so later steps can search the whole codebase.

- Local git provider: the repository is already on disk; the head is the working tree.
- GitLab: a shallow clone of the target project, with the MR head fetched through
  ``refs/merge-requests/<iid>/head`` (works for MRs from forks too). The token is sent as an HTTP
  header for each git command only: it never lands in the remote URL, .git/config or the logs.

The repository is cloned once per review, shallow, and deleted afterwards.
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from pr_agent.config_loader import get_settings
from pr_agent.log import get_logger


@dataclass
class RepoCheckout:
    path: Path              # working tree at the MR head
    target_ref: str         # git ref of the target branch tip (for trusted files such as rules)
    owned: bool             # True when we created it and must delete it

    def git(self, *args: str, timeout: int = 60) -> str:
        result = subprocess.run(["git", "-C", str(self.path), *args], capture_output=True, text=True,
                                timeout=timeout, encoding="utf-8", errors="replace")
        return result.stdout if result.returncode in (0, 1) else ""

    def read_target_file(self, rel_path: str) -> str | None:
        """A file as it is on the target branch (trusted: an MR cannot change it for its own review)."""
        out = subprocess.run(["git", "-C", str(self.path), "show", f"{self.target_ref}:{rel_path}"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        return out.stdout if out.returncode == 0 else None

    def list_target_files(self, prefix: str) -> list[str]:
        out = self.git("ls-tree", "-r", "--name-only", self.target_ref, "--", prefix)
        return [line for line in out.splitlines() if line]

    def cleanup(self) -> None:
        if self.owned:
            shutil.rmtree(self.path, ignore_errors=True)


def _run_git(args: list[str], cwd: str | None, header: str | None, timeout: int) -> None:
    cmd = ["git"]
    if header:
        cmd += ["-c", f"http.extraHeader={header}"]
    cmd += args
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
    if result.returncode != 0:
        # git prints the URL, never the header; strip anything that looks like credentials anyway
        err = re.sub(r"//[^@/\s]+@", "//***@", result.stderr or "")[-500:]
        raise RuntimeError(f"git {args[0]} failed: {err}")


def _local_checkout(git_provider) -> RepoCheckout | None:
    repo_path = getattr(git_provider, "repo_path", None)
    target = getattr(git_provider, "target_branch_name", None)
    if not repo_path or not target:
        return None
    return RepoCheckout(path=Path(repo_path), target_ref=str(target), owned=False)


def _gitlab_checkout(git_provider) -> RepoCheckout | None:
    mr = getattr(git_provider, "mr", None)
    gl = getattr(git_provider, "gl", None)
    project_id = getattr(git_provider, "id_project", None)
    if mr is None or gl is None or project_id is None:
        return None
    token = get_settings().get("gitlab.personal_access_token", "")
    project = gl.projects.get(project_id)
    clone_url = getattr(project, "http_url_to_repo", None)
    if not clone_url:
        return None
    header = None
    if token:
        basic = base64.b64encode(f"oauth2:{token}".encode()).decode()
        header = f"Authorization: Basic {basic}"
    depth = str(int(get_settings().get("stack_review.checkout_depth", 50)))
    timeout = int(get_settings().get("stack_review.checkout_timeout", 180))
    root = Path(tempfile.mkdtemp(prefix="ai-review-"))
    try:
        _run_git(["init", "-q", str(root)], None, None, 30)
        _run_git(["remote", "add", "origin", clone_url], str(root), None, 30)
        _run_git(["fetch", "-q", "--depth", depth, "origin",
                  f"+refs/heads/{mr.target_branch}:refs/remotes/origin/target",
                  f"+refs/merge-requests/{mr.iid}/head:refs/remotes/origin/mr-head"], str(root), header, timeout)
        _run_git(["checkout", "-q", "--detach", "refs/remotes/origin/mr-head"], str(root), None, 120)
    except Exception:
        shutil.rmtree(root, ignore_errors=True)
        raise
    return RepoCheckout(path=root, target_ref="refs/remotes/origin/target", owned=True)


def open_checkout(git_provider) -> RepoCheckout | None:
    """Best effort: returns None (and logs) when no checkout can be made; the review then runs on the diff only."""
    try:
        name = type(git_provider).__name__
        if name == "LocalGitProvider":
            return _local_checkout(git_provider)
        if name == "GitLabProvider":
            return _gitlab_checkout(git_provider)
        get_logger().info(f"stack_review: no repository checkout for provider {name}")
    except Exception as error:
        get_logger().warning(f"stack_review: repository checkout failed, reviewing the diff only: {error}")
    return None
