"""Read-only repository access for the Debugger: local clone or GitHub. Never writes, never runs code."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path, PurePosixPath
from typing import Optional
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

ALLOWED_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".json", ".md", ".txt", ".html", ".css", ".scss", ".sql", ".yml",
               ".yaml", ".toml", ".ini", ".cfg", ".go", ".rs", ".java", ".kt", ".cs", ".php", ".rb", ".c", ".h",
               ".cpp", ".sh", ".vue", ".svelte"}
SKIP_DIRS = {".git", "node_modules", "dist", "build", "__pycache__", ".venv", "venv", ".next", "coverage"}
DENY_NAME = re.compile(r"(^\.env|\.pem$|\.key$|^id_rsa|\.sqlite3?$|\.db$|secret|credential|package-lock\.json$|\.lock$)", re.I)
MAX_FILE_BYTES = 200_000
MAX_FILES = 5000

SECRET_PATTERNS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "[REDACTED KEY]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), "[REDACTED]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "[REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), "[REDACTED]"),
    (re.compile(r"\b[MN][A-Za-z\d]{23,}\.[\w-]{6}\.[\w-]{27,}\b"), "[REDACTED]"),
    (re.compile(r"(?i)((?:api[_-]?key|secret|token|passwd|password)\s*[:=]\s*['\"]?)[^\s'\"]{6,}"), r"\1[REDACTED]"),
]


class RepoError(RuntimeError):
    pass


def redact(text: str) -> str:
    for pattern, repl in SECRET_PATTERNS:
        text = pattern.sub(repl, text)
    return text


def allowed_path(path: str) -> bool:
    p = PurePosixPath(path)
    if p.is_absolute() or ".." in p.parts or any(part in SKIP_DIRS for part in p.parts):
        return False
    return p.suffix.lower() in ALLOWED_EXT and not DENY_NAME.search(p.name)


class Repo:
    backend = "none"
    name = ""
    branch = ""

    def files(self) -> list[str]:
        raise NotImplementedError

    def _raw(self, path: str) -> str:
        raise NotImplementedError

    def read(self, path: str) -> str:
        """Only indexed, allowlisted paths. Returns redacted text."""
        if path not in set(self.files()) or not allowed_path(path):
            raise RepoError(f"File not available: {path}")
        return redact(self._raw(path))

    def search(self, term: str, limit: int = 15) -> list[dict]:
        raise NotImplementedError

    def path_hits(self, term: str, limit: int) -> list[dict]:
        t = term.lower()
        return [{"path": p, "line": 0, "text": ""} for p in self.files() if t in p.lower()][:limit]


class LocalRepo(Repo):
    backend = "local"

    def __init__(self, root: str):
        self.root = Path(root).expanduser().resolve()
        self.name, self.branch = self.root.name, "local"
        self._files: Optional[list[str]] = None

    def files(self) -> list[str]:
        if self._files is None:
            if not self.root.is_dir():
                raise RepoError(f"RESEARCH_REPO_PATH is not a folder: {self.root}")
            out: list[str] = []
            for p in self.root.rglob("*"):
                if len(out) >= MAX_FILES:
                    break
                rel = p.relative_to(self.root).as_posix()
                if p.is_file() and allowed_path(rel) and p.stat().st_size <= MAX_FILE_BYTES:
                    out.append(rel)
            self._files = sorted(out)
        return self._files

    def _raw(self, path: str) -> str:
        full = (self.root / path).resolve()
        if self.root not in full.parents:
            raise RepoError("Path escapes the repository")
        return full.read_text(encoding="utf-8", errors="replace")

    def search(self, term: str, limit: int = 15) -> list[dict]:
        t, hits = term.lower(), self.path_hits(term, limit)
        for rel in self.files():
            if len(hits) >= limit:
                break
            try:
                for n, line in enumerate(redact(self._raw(rel)).splitlines(), 1):
                    if t in line.lower():
                        hits.append({"path": rel, "line": n, "text": line.strip()[:160]})
                        break
            except (OSError, RepoError):
                continue
        return hits[:limit]


class GitHubRepo(Repo):
    backend = "github"

    def __init__(self, repository: str, branch: str, token: str):
        self.name, self.branch, self.token = repository, branch or "main", token
        self._files: Optional[list[str]] = None
        self._at = 0.0

    def _get(self, path: str, accept: str = "application/vnd.github+json") -> bytes:
        req = Request(f"https://api.github.com{path}", headers={
            "Authorization": f"Bearer {self.token}", "Accept": accept, "User-Agent": "pixel-debugger",
            "X-GitHub-Api-Version": "2022-11-28"})
        try:
            with urlopen(req, timeout=30) as r:
                return r.read()
        except HTTPError as exc:
            if exc.code in (401, 403):
                raise RepoError(f"GitHub refused access (HTTP {exc.code}). Check GITHUB_TOKEN (Contents: Read-only).") from exc
            if exc.code == 404:
                raise RepoError("GitHub says Not Found. Check GITHUB_REPOSITORY / GITHUB_BRANCH, or give the token "
                                "Contents: Read-only access to that exact repo.") from exc
            raise RepoError(f"GitHub returned HTTP {exc.code}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise RepoError(f"Could not reach GitHub: {exc}") from exc

    def files(self) -> list[str]:
        if self._files is None or time.time() - self._at > 300:
            data = json.loads(self._get(f"/repos/{self.name}/git/trees/{quote(self.branch)}?recursive=1"))
            self._files = sorted(
                i["path"] for i in data.get("tree", [])
                if i.get("type") == "blob" and (i.get("size") or 0) <= MAX_FILE_BYTES and allowed_path(i["path"]))[:MAX_FILES]
            self._at = time.time()
        return self._files

    def _raw(self, path: str) -> str:
        return self._get(f"/repos/{self.name}/contents/{quote(path)}?ref={quote(self.branch)}",
                         "application/vnd.github.raw").decode("utf-8", errors="replace")

    def search(self, term: str, limit: int = 15) -> list[dict]:
        hits = self.path_hits(term, limit)
        try:
            data = json.loads(self._get(f"/search/code?q={quote(term)}+repo:{self.name}&per_page=10"))
            known = set(self.files())
            for item in data.get("items", []):
                if item["path"] in known and all(h["path"] != item["path"] for h in hits):
                    hits.append({"path": item["path"], "line": 0, "text": ""})
        except (RepoError, ValueError):
            pass
        return hits[:limit]


def open_repo(local_path: str, repository: str, branch: str, token: str) -> Optional[Repo]:
    if local_path.strip():
        return LocalRepo(local_path.strip())
    if repository.strip() and token.strip():
        return GitHubRepo(repository.strip(), branch.strip(), token.strip())
    return None
