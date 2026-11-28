"""Read-only repository search used by the AI research stage ("does this feature already exist in our app?").

Two interchangeable backends with the same three calls: list_paths(), search(term), read(path).

- LocalGitBackend: `git grep` / `git show` on HEAD of a local clone. Exact, fast, no rate limit, sees every file.
  Used when RESEARCH_REPO_PATH (or PATCH_VERIFY_REPO_PATH) points at a git checkout. HEAD is whatever you last
  committed or pulled there; nothing in the clone is ever modified.
- GitHubBackend: GitHub code search for candidate files, then an in-memory line search of the files it read.
  Slower and rate limited, but needs no local clone.

Both only expose allowlisted source files (github_reader._is_safe_path) and redact secret-like text.
"""
import logging
import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath
from typing import Protocol

import github_reader
from config import settings
from patch_verifier import _safe_env

log = logging.getLogger("pixel-bug-agent.research")

MAX_HITS_PER_SEARCH = 25
MAX_LINE_CHARS = 200
MAX_READ_BYTES = github_reader.MAX_FILE_BYTES
GIT_SEARCH_TIMEOUT = 20


class RepoBackend(Protocol):
    name: str

    def list_paths(self) -> list[str]: ...
    def search(self, term: str) -> list[dict]: ...
    def read(self, path: str) -> str: ...


def _hit(path: str, line: int, text: str) -> dict:
    return {"path": path, "line": line, "text": github_reader._redact_secret_like_content(text.strip())[:MAX_LINE_CHARS]}


def _name_hits(term: str, paths: list[str]) -> list[dict]:
    """File-name matches: a feature called 'export' is often visible as export.py / ExportButton.tsx."""
    needle = re.sub(r"[\s_\-]+", "", term.lower())
    if len(needle) < 3:
        return []
    return [_hit(p, 0, "(file name matches)") for p in paths
            if needle in re.sub(r"[\s_\-/]+", "", p.lower())][:8]


# --------------------------------------------------------------------------- local git
class LocalGitBackend:
    name = "local"

    def __init__(self, repo: Path):
        self.repo = repo
        self._paths: list[str] | None = None

    def _git(self, args: list[str], timeout: float = GIT_SEARCH_TIMEOUT) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=str(self.repo), env=_safe_env(), capture_output=True,
                              timeout=timeout, stdin=subprocess.DEVNULL)

    def list_paths(self) -> list[str]:
        if self._paths is None:
            done = self._git(["ls-tree", "-r", "--name-only", "HEAD"])
            names = done.stdout.decode("utf-8", errors="replace").splitlines() if done.returncode == 0 else []
            self._paths = [n for n in names if github_reader._is_safe_path(n)]
        return list(self._paths)

    def search(self, term: str) -> list[dict]:
        term = term.strip()
        hits: list[dict] = _name_hits(term, self.list_paths())
        # -F literal, -i case-insensitive, -I skip binaries, no shell involved.
        try:
            done = self._git(["grep", "-n", "-I", "-i", "-F", "--no-color", "-e", term, "HEAD", "--"])
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("git grep failed: %s", exc)
            return hits
        if done.returncode not in (0, 1):  # 1 = no match
            return hits
        for raw in done.stdout.decode("utf-8", errors="replace").splitlines():
            # format: HEAD:path:line:text
            parts = raw.split(":", 3)
            if len(parts) < 4 or parts[0] != "HEAD" or not parts[2].isdigit():
                continue
            path = parts[1]
            if not github_reader._is_safe_path(path):
                continue
            hits.append(_hit(path, int(parts[2]), parts[3]))
            if len(hits) >= MAX_HITS_PER_SEARCH:
                break
        return hits

    def read(self, path: str) -> str:
        normalized = path.replace("\\", "/")
        if not github_reader._is_safe_path(normalized):
            raise ValueError("Path is invalid, sensitive, or not an approved source/document type.")
        done = self._git(["show", f"HEAD:{PurePosixPath(normalized)}"])
        if done.returncode != 0:
            raise FileNotFoundError(f"{normalized} is not in the repository HEAD")
        if len(done.stdout) > MAX_READ_BYTES:
            raise ValueError("File is too large.")
        return github_reader._redact_secret_like_content(done.stdout.decode("utf-8", errors="replace"))


# --------------------------------------------------------------------------- GitHub
class GitHubBackend:
    name = "github"

    def __init__(self):
        self._cache: dict[str, str] = {}
        self._paths: list[str] | None = None

    def list_paths(self) -> list[str]:
        if self._paths is None:
            self._paths = github_reader.list_source_paths(limit=3000)
        return list(self._paths)

    def search(self, term: str) -> list[dict]:
        term = term.strip()
        hits: list[dict] = _name_hits(term, self.list_paths())
        needle = term.lower()
        for path in github_reader.search_code_paths([term], limit=5):
            try:
                content = self.read(path)
            except (RuntimeError, FileNotFoundError, ValueError):
                continue
            for number, line in enumerate(content.splitlines(), 1):
                if needle in line.lower():
                    hits.append(_hit(path, number, line))
                    if len(hits) >= MAX_HITS_PER_SEARCH:
                        return hits
        return hits

    def read(self, path: str) -> str:
        normalized = path.replace("\\", "/")
        if normalized not in self._cache:
            self._cache[normalized] = github_reader.read_repository_file(normalized)["content"]
        return self._cache[normalized]


# --------------------------------------------------------------------------- selection
def local_repo_path() -> Path | None:
    raw = (settings.research_repo_path or settings.patch_verify_repo_path or "").strip()
    if not raw or shutil.which("git") is None:
        return None
    repo = Path(raw).expanduser()
    return repo if repo.is_dir() and (repo / ".git").exists() else None


def get_backend() -> RepoBackend | None:
    """Best available backend, or None when the repository cannot be searched at all."""
    repo = local_repo_path()
    if repo is not None:
        return LocalGitBackend(repo)
    if settings.github_token and settings.github_repository:
        return GitHubBackend()
    return None
