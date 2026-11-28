"""Read-only, allowlisted GitHub source retrieval."""
import base64
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from config import settings

MAX_FILE_BYTES = 200_000
MAX_CONTEXT_FILES = 8
MAX_CONTEXT_CHARS = 60_000
MAX_CHARS_PER_FILE = 12_000
TREE_CACHE_SECONDS = 60
ALLOWED_EXTENSIONS = {".py", ".js", ".jsx", ".ts", ".tsx", ".html", ".css", ".sql", ".md"}
IGNORED_PARTS = {".git", ".venv", "venv", "node_modules", "__pycache__", "dist", "build", "coverage", "migrations"}
SENSITIVE_NAME_PARTS = ("secret", "credential", "token", "private", "service-account", "firebase-admin", "id_rsa", "apikey", "api-key")
SECRET_PATTERNS = [
    re.compile(r"(?i)(api[_-]?key|access[_-]?token|client[_-]?secret|password)\s*[:=]\s*['\"]?([A-Za-z0-9_./+=-]{12,})"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
]


def _is_safe_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    parts = normalized.split("/")
    if not normalized or normalized.startswith("/") or any(part in ("", ".", "..") for part in parts):
        return False
    lower_parts = [part.lower() for part in parts]
    if any(part in IGNORED_PARTS or part.startswith(".env") for part in lower_parts):
        return False
    if any(any(term in part for term in SENSITIVE_NAME_PARTS) for part in lower_parts):
        return False
    suffix = "." + normalized.rsplit(".", 1)[-1].lower() if "." in parts[-1] else ""
    return suffix in ALLOWED_EXTENSIONS


def _redact_secret_like_content(content: str) -> str:
    for pattern in SECRET_PATTERNS:
        content = pattern.sub("[REDACTED_SECRET]", content)
    return content


def _http_get_json(url: str):
    request = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Authorization": "Bearer " + settings.github_token,
        "User-Agent": "Pixel-Bug-Agent-readonly",
    }, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read(MAX_FILE_BYTES * 8).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise FileNotFoundError("GitHub repository or path not found; check repository access") from exc
        if exc.code == 401:
            raise RuntimeError("GitHub token is invalid or expired; replace GITHUB_TOKEN") from exc
        if exc.code == 403:
            raise RuntimeError("GitHub denied access; check token Contents: Read-only permission and rate limits") from exc
        raise RuntimeError(f"GitHub API returned HTTP {exc.code}") from exc


def _request(path: str):
    if not settings.github_repository or not settings.github_token:
        raise RuntimeError("GitHub access is not configured; set GITHUB_TOKEN in .env")
    return _http_get_json("https://api.github.com/repos/" + settings.github_repository + "/" + path)


def search_code_paths(terms: list[str], limit: int = 6) -> list[str]:
    """Best-effort GitHub code search: paths of repo files whose CONTENT contains the report's terms.

    Complements the path-name based picker (a bug about "Invalid credentials" is rarely visible in a file name).
    Read-only, at most 3 queries, and it never raises: GitHub's search API is rate limited and may lag behind pushes.
    """
    if not (settings.github_repository and settings.github_token):
        return []
    found: list[str] = []
    for term in [t for t in terms if t and len(t) >= 4][:3]:
        phrase = '"' + term.replace('"', " ") + '"' if " " in term else term
        query = urllib.parse.quote(f"{phrase} repo:{settings.github_repository}", safe="")
        try:
            data = _http_get_json("https://api.github.com/search/code?per_page=5&q=" + query)
        except Exception:
            continue
        for item in data.get("items", []) if isinstance(data, dict) else []:
            path = str(item.get("path", ""))
            if path and path not in found and _is_safe_path(path):
                found.append(path)
        if len(found) >= limit:
            break
    return found[:limit]


_tree_cache: dict = {"at": 0.0, "key": "", "items": []}


def list_repository_files():
    """Allowlisted source files in the repo. Cached briefly so one analysis does not hit GitHub repeatedly."""
    key = settings.github_repository + "@" + settings.github_branch
    if _tree_cache["key"] == key and time.monotonic() - _tree_cache["at"] < TREE_CACHE_SECONDS:
        return list(_tree_cache["items"])
    tree = _request("git/trees/" + urllib.parse.quote(settings.github_branch, safe="") + "?recursive=1")
    items = [
        {"path": item["path"], "size": item.get("size", 0), "type": item["type"]}
        for item in tree.get("tree", [])
        if item.get("type") == "blob" and item.get("size", 0) <= MAX_FILE_BYTES
        and _is_safe_path(item["path"])
    ]
    _tree_cache.update(at=time.monotonic(), key=key, items=items)
    return list(items)


def list_source_paths(limit: int = 600) -> list[str]:
    """Approved file paths only (no contents), used by the AI file picker."""
    return [item["path"] for item in list_repository_files()][:limit]


def read_files(paths: list[str]) -> list[dict[str, str]]:
    """Read approved files (read-only) within the context budget. Unreadable paths are skipped."""
    context, total = [], 0
    for path in paths[:MAX_CONTEXT_FILES]:
        if total >= MAX_CONTEXT_CHARS:
            break
        try:
            data = read_repository_file(path)
        except (RuntimeError, FileNotFoundError, ValueError):
            continue
        content = data["content"][:min(MAX_CHARS_PER_FILE, MAX_CONTEXT_CHARS - total)]
        if content.strip():
            context.append({"path": data["path"], "content": content})
            total += len(content)
    return context


def read_repository_file(path: str):
    normalized = path.replace("\\", "/")
    if not _is_safe_path(normalized):
        raise ValueError("Path is invalid, sensitive, or not an approved source/document type.")
    result = _request("contents/" + urllib.parse.quote(normalized, safe="/") + "?ref=" + urllib.parse.quote(settings.github_branch, safe=""))
    if result.get("type") != "file" or result.get("size", MAX_FILE_BYTES + 1) > MAX_FILE_BYTES:
        raise ValueError("Not an approved text file or file is too large.")
    if result.get("encoding") != "base64":
        raise ValueError("GitHub did not return a base64 file payload.")
    content = base64.b64decode(result.get("content", ""), validate=False).decode("utf-8", errors="replace")
    return {"path": normalized, "content": _redact_secret_like_content(content)}


def _keywords(text: str) -> set[str]:
    ignored = {"this", "that", "with", "from", "when", "where", "what", "does", "doesn", "not", "the", "and", "for", "are", "was", "were", "have", "has", "into", "button", "click", "user", "users", "error", "issue", "bug", "please", "test"}
    return {word for word in re.findall(r"[a-zA-Z][a-zA-Z0-9_]{2,}", text.lower()) if word not in ignored}


def get_relevant_repository_context(title: str, description: str, tags: list[str]) -> list[dict[str, str]]:
    """Select a small set of source files by path terms; not semantic code search."""
    terms = _keywords(" ".join([title, description, *tags]))
    files = list_repository_files()
    ranked = []
    for item in files:
        path = item["path"]
        path_terms = _keywords(path.replace("/", " ").replace("_", " ").replace("-", " "))
        score = len(terms & path_terms) * 5
        if any(word in path.lower() for word in ("login", "auth", "signin")) and any(word in terms for word in ("login", "signin", "authentication", "auth")):
            score += 8
        if path.lower().endswith((".tsx", ".ts", ".jsx", ".js", ".py")):
            score += 1
        if score > 0:
            ranked.append((score, path, item.get("size", 0)))
    ranked.sort(key=lambda entry: (-entry[0], entry[1]))
    context, total_chars = [], 0
    for _, path, size in ranked[:MAX_CONTEXT_FILES * 2]:
        if len(context) >= MAX_CONTEXT_FILES or total_chars >= MAX_CONTEXT_CHARS:
            break
        if size > MAX_FILE_BYTES:
            continue
        try:
            file_data = read_repository_file(path)
        except (RuntimeError, FileNotFoundError, ValueError):
            continue
        content = file_data["content"]
        remaining = MAX_CONTEXT_CHARS - total_chars
        content = content[:min(MAX_CHARS_PER_FILE, remaining)]
        if content.strip():
            context.append({"path": path, "content": content})
            total_chars += len(content)
    return context
