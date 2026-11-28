"""Patch verification loop: generate -> execute -> debug (the AutoGen "AssistantAgent + UserProxyAgent" pattern).

Roles
- Assistant : the LLM. It proposed the patches and, when they fail, proposes corrected ones (`repair` callback).
- User proxy: this module. It applies the patches in a throw-away git worktree, runs YOUR test command, and
              feeds the real output back to the assistant. It stops when the command exits 0 (TERMINATE) or
              after PATCH_VERIFY_MAX_ROUNDS (max_consecutive_auto_reply).

Safety rules baked in
- Opt-in (PATCH_VERIFY_ENABLED). Nothing runs unless the owner configured a repo path and a command.
- Works in a `git worktree` of the local checkout: the owner's working tree, index and current branch are never touched.
- The command is split with shlex and run WITHOUT a shell, with a scrubbed environment (no Discord/GitHub/LLM keys).
- Optional Docker mode (`--network none`) for real isolation. Local mode is NOT a security boundary against
  malicious repository code; it only protects against accidental secret leakage and runaway processes.
- Patches may not edit test files: the tests are the oracle, so the model cannot "fix" a bug by changing them.
- On success the result is committed to a NEW local branch (never pushed, never merged, repo hooks disabled).
"""
import ast
import asyncio
import logging
import os
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Awaitable, Callable

import github_reader
from config import settings

log = logging.getLogger("pixel-bug-agent.verify")

Repair = Callable[[dict[str, Any]], Awaitable[list[dict[str, Any]]]]

OUTPUT_TAIL_CHARS = 6000
MAX_DIFF_CHARS = 60000
MAX_CONTEXT_FILES = 6
MAX_CONTEXT_FILE_CHARS = 12000
GIT_TIMEOUT = 60
NOTES_MARKER = "=== PATCH VERIFICATION (auto-generated) ==="

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_ENV_ALLOWLIST = (
    "PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "WINDIR",
    "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "TERM",
)
_TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|spec|specs|e2e)(/|$)|(^|/)test_[^/]*$|[^/]*_test\.[a-z]+$|[^/]*\.(test|spec)\.[a-z]+$|(^|/)conftest\.py$",
    re.IGNORECASE,
)
_PATH_IN_OUTPUT = re.compile(r"[\w./\\-]+\.(?:py|js|jsx|ts|tsx|html|css|sql)")


# --------------------------------------------------------------------------- helpers
def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _one_line(value: Any, limit: int) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or ""))
    return " ".join(text.split())[:limit]


def _safe_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Allowlisted environment: API keys and tokens from the bot's own environment never reach the command."""
    env = {key: os.environ[key] for key in _ENV_ALLOWLIST if key in os.environ}
    env.update({"CI": "1", "PYTHONDONTWRITEBYTECODE": "1", "GIT_TERMINAL_PROMPT": "0", "NO_COLOR": "1"})
    env.update(extra or {})
    return env


def _split_command(command: str) -> list[str]:
    """shlex split that also works on Windows (where quotes would otherwise be kept inside the tokens)."""
    windows = os.name == "nt"
    parts = shlex.split(command, posix=not windows)
    if windows:
        parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]
    return parts


def is_test_path(path: str) -> bool:
    return bool(_TEST_PATH.search(path.replace("\\", "/")))


def clean_output(text: str, workdir: Path | None = None, limit: int = OUTPUT_TAIL_CHARS) -> str:
    """Make command output safe to store and to send back to the model: no ANSI, no local paths, no secrets."""
    text = _ANSI.sub("", text or "").replace("\r\n", "\n")
    if workdir is not None:
        for variant in {str(workdir), str(workdir.resolve()), str(workdir).replace("\\", "/")}:
            text = text.replace(variant, "<repo>")
    text = github_reader._redact_secret_like_content(text)
    if len(text) > limit:
        text = "[... earlier output cut ...]\n" + text[-limit:]
    return text.strip()


def _run(argv: list[str], cwd: Path, timeout: float, env: dict[str, str]) -> tuple[int | None, str, bool]:
    """Run without a shell. Output goes to a temp file (bounded memory). Kills the whole process group on timeout."""
    with tempfile.TemporaryFile() as sink:
        try:
            proc = subprocess.Popen(
                argv, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=sink, stderr=subprocess.STDOUT,
                start_new_session=(os.name != "nt"),
            )
        except (FileNotFoundError, PermissionError, OSError) as exc:
            return None, f"Could not start the command: {exc}", False
        timed_out = False
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=15)
                else:
                    os.killpg(proc.pid, signal.SIGKILL)
            except (OSError, subprocess.SubprocessError):
                proc.kill()
            proc.wait()
        size = sink.seek(0, os.SEEK_END)
        sink.seek(max(0, size - OUTPUT_TAIL_CHARS * 4))
        output = sink.read().decode("utf-8", errors="replace")
    return (None if timed_out else proc.returncode), output, timed_out


def _git(args: list[str], cwd: Path, extra_env: dict[str, str] | None = None) -> tuple[int, str]:
    try:
        done = subprocess.run(
            ["git", *args], cwd=str(cwd), env=_safe_env(extra_env), capture_output=True, timeout=GIT_TIMEOUT,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)
    out = (done.stdout or b"").decode("utf-8", errors="replace") + (done.stderr or b"").decode("utf-8", errors="replace")
    return done.returncode, out.strip()


# --------------------------------------------------------------------------- readiness
def readiness(cfg=settings) -> dict[str, Any]:
    """Configuration check shown in /api/ai/status. `ready` means a verification could start right now."""
    problems: list[str] = []
    if not cfg.patch_verify_repo_path:
        problems.append("PATCH_VERIFY_REPO_PATH is not set (path of your local git checkout).")
    else:
        repo = Path(cfg.patch_verify_repo_path).expanduser()
        if not repo.is_dir() or not (repo / ".git").exists():
            problems.append("PATCH_VERIFY_REPO_PATH is not a local git checkout.")
    if not cfg.patch_verify_command:
        problems.append("PATCH_VERIFY_COMMAND is not set (for example: python -m unittest discover).")
    else:
        try:
            if not _split_command(cfg.patch_verify_command):
                problems.append("PATCH_VERIFY_COMMAND is empty.")
        except ValueError:
            problems.append("PATCH_VERIFY_COMMAND has unbalanced quotes.")
    if shutil.which("git") is None:
        problems.append("git is not installed or not on PATH.")
    if cfg.patch_verify_docker_image and shutil.which("docker") is None:
        problems.append("PATCH_VERIFY_DOCKER_IMAGE is set but docker is not on PATH.")
    return {
        "enabled": cfg.patch_verify_enabled,
        "ready": cfg.patch_verify_enabled and not problems,
        "problems": problems,
        "sandbox": "docker" if cfg.patch_verify_docker_image else "local",
        "max_rounds": cfg.patch_verify_max_rounds,
        "commit_enabled": cfg.patch_git_commit,
    }


# --------------------------------------------------------------------------- patch application
def _syntax_error(source: str) -> str | None:
    try:
        ast.parse(source)
        return None
    except SyntaxError as exc:
        return f"line {exc.lineno}: {exc.msg}"
    except ValueError as exc:
        return str(exc)


def _apply_patches(workdir: Path, patches: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """Apply before/after patches to the worktree. Returns (changed_paths, problems).

    The worktree is the source of truth: `before` must still appear exactly once in the real file.
    """
    changed: list[str] = []
    problems: list[str] = []
    root = workdir.resolve()
    for patch in patches:
        path = str(patch.get("path", "")).replace("\\", "/")
        before, after = patch.get("before"), patch.get("after")
        if not isinstance(before, str) or not isinstance(after, str) or not before.strip():
            problems.append(f"{path or '?'}: malformed patch (needs non-empty before/after text).")
            continue
        if not github_reader._is_safe_path(path):
            problems.append(f"{path or '?'}: refused (path is not an allowed source file).")
            continue
        if is_test_path(path):
            problems.append(f"{path}: refused (tests are the oracle and must not be edited; fix the source instead).")
            continue
        target = (workdir / PurePosixPath(path)).resolve()
        if root not in target.parents or not target.is_file():
            problems.append(f"{path}: file does not exist in the checkout.")
            continue
        raw = target.read_bytes().decode("utf-8", errors="replace")
        crlf = "\r\n" in raw
        text = raw.replace("\r\n", "\n")
        before, after = before.replace("\r\n", "\n"), after.replace("\r\n", "\n")
        count = text.count(before)
        if count != 1:
            problems.append(
                f"{path}: patch did not apply: the 'before' text was found {count} time(s) in the current file "
                "(it must appear exactly once; the file may differ from the version the model saw)."
            )
            continue
        updated = text.replace(before, after, 1)
        if path.endswith(".py"):
            broken = _syntax_error(updated)
            if broken and _syntax_error(text) is None:
                problems.append(f"{path}: patch refused: the result is not valid Python ({broken}). Nothing was written.")
                continue
        target.write_bytes((updated.replace("\n", "\r\n") if crlf else updated).encode("utf-8"))
        if path not in changed:
            changed.append(path)
    return changed, problems


def _context_files(workdir: Path, touched: list[str], output: str) -> list[dict[str, str]]:
    """Files the model should see when repairing: the ones already patched plus any the failing output points at."""
    root = workdir.resolve()
    wanted: list[str] = list(touched)
    for match in _PATH_IN_OUTPUT.findall(output or ""):
        rel = match.replace("\\", "/")
        for variant in (str(workdir).replace("\\", "/"), str(root).replace("\\", "/")):
            if rel.startswith(variant):
                rel = rel[len(variant):].lstrip("/")
        if rel.startswith("./"):
            rel = rel[2:]
        if rel not in wanted:
            wanted.append(rel)
    files: list[dict[str, str]] = []
    for rel in wanted:
        if len(files) >= MAX_CONTEXT_FILES:
            break
        if not github_reader._is_safe_path(rel):
            continue
        target = (workdir / PurePosixPath(rel)).resolve()
        if root not in target.parents or not target.is_file():
            continue
        content = target.read_bytes().decode("utf-8", errors="replace").replace("\r\n", "\n")
        files.append({"path": rel, "content": github_reader._redact_secret_like_content(content)[:MAX_CONTEXT_FILE_CHARS]})
    return files


# --------------------------------------------------------------------------- git
def _slug(title: str) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", title.lower()))[:40].strip("-") or "fix"


def _unique_branch(repo: Path, prefix: str, report_id: int, title: str) -> str:
    base = f"{prefix}{report_id}-{_slug(title)}"
    candidate, n = base, 1
    while _git(["show-ref", "--verify", "--quiet", f"refs/heads/{candidate}"], repo)[0] == 0:
        n += 1
        candidate = f"{base}-{n}"
        if n > 50:
            raise RuntimeError("Too many existing branches with this name.")
    code, _ = _git(["check-ref-format", "--branch", candidate], repo)
    if code != 0:
        candidate = f"{prefix}{report_id}-fix"
    return candidate


def build_commit_message(report_id: int, title: str, root_cause: str, command: str, round_no: int,
                         fix_demonstrated: bool) -> tuple[str, str]:
    subject = f"fix: {_one_line(title, 60)} (bug #{report_id})"
    evidence = ("a test that failed before the patch passes after it" if fix_demonstrated
                else "the existing tests still pass (no regression; no failing test proved the fix)")
    body = "\n".join([
        f"Root cause (AI hypothesis): {_one_line(root_cause, 300) or 'not stated'}",
        "",
        f"Verified by running: {_one_line(command, 200)}",
        f"Result: exit code 0 on round {round_no}; {evidence}.",
        "",
        "Generated by Pixel Patch from a Discord bug report. AI-proposed change: review before merging.",
        f"Bug-Report: #{report_id}",
    ])
    return subject, body


def _commit(workdir: Path, repo: Path, branch: str, paths: list[str], subject: str, body: str) -> tuple[str, str]:
    """Create `branch` in the worktree and commit only the files the patches touched. Returns (sha, error)."""
    code, out = _git(["checkout", "-b", branch], workdir)
    if code != 0:
        return "", f"git checkout -b failed: {out}"
    code, out = _git(["add", "--", *paths], workdir)
    if code != 0:
        return "", f"git add failed: {out}"
    if _git(["diff", "--cached", "--quiet"], workdir)[0] == 0:
        return "", "patches made no net change; nothing to commit"
    hooks = tempfile.mkdtemp(prefix="pixel-nohooks-")  # empty dir: repo hooks must never run
    try:
        code, out = _git([
            "-c", "user.name=Pixel Patch", "-c", "user.email=pixel-patch@localhost",
            "-c", "commit.gpgsign=false", "-c", f"core.hooksPath={hooks}",
            "commit", "-m", subject, "-m", body,
        ], workdir)
    finally:
        shutil.rmtree(hooks, ignore_errors=True)
    if code != 0:
        return "", f"git commit failed: {out}"
    _, sha = _git(["rev-parse", "HEAD"], workdir)
    return sha.strip(), ""


# --------------------------------------------------------------------------- the loop
def _command_argv(cfg, workdir: Path) -> list[str]:
    argv = _split_command(cfg.patch_verify_command)
    if cfg.patch_verify_docker_image:
        return ["docker", "run", "--rm", "--network", "none", "--memory", "1g", "--pids-limit", "256",
                "-v", f"{workdir}:/work", "-w", "/work", cfg.patch_verify_docker_image, *argv]
    resolved = shutil.which(argv[0])
    return [resolved or argv[0], *argv[1:]]


def _skipped(reason: str, cfg) -> dict[str, Any]:
    return {"status": "skipped", "reason": reason, "command": cfg.patch_verify_command, "rounds": [], "ran_at": _now(),
            "sandbox": "docker" if cfg.patch_verify_docker_image else "local"}


async def run_verification(*, report_id: int, title: str, root_cause: str, patches: list[dict[str, Any]],
                           repair: Repair, cfg=settings) -> dict[str, Any]:
    """Run the loop and return a JSON-serialisable result (stored under ai_analysis["verification"]).

    status: verified | failed | skipped. Never raises for expected problems.
    """
    ready = readiness(cfg)
    if ready["problems"]:
        return _skipped("Verification is not configured: " + " ".join(ready["problems"]), cfg)
    if not patches:
        return _skipped("There is no verified patch to test.", cfg)

    repo = Path(cfg.patch_verify_repo_path).expanduser().resolve()
    scratch = Path(tempfile.mkdtemp(prefix="pixel-verify-"))
    workdir = scratch / "wt"
    started = time.monotonic()
    result: dict[str, Any] = {
        "status": "failed", "reason": "", "command": cfg.patch_verify_command, "rounds": [],
        "baseline": None, "fix_demonstrated": False, "branch": "", "commit": "", "files_changed": [], "diff": "",
        "sandbox": ready["sandbox"], "max_rounds": cfg.patch_verify_max_rounds, "ran_at": _now(),
    }
    worktree_added = False
    try:
        code, out = await asyncio.to_thread(_git, ["worktree", "add", "--detach", str(workdir), "HEAD"], repo)
        if code != 0:
            return _skipped(f"Could not create a git worktree from PATCH_VERIFY_REPO_PATH: {clean_output(out, None, 300)}", cfg)
        worktree_added = True
        env = _safe_env()

        async def run_tests() -> tuple[int | None, str, bool]:
            argv = _command_argv(cfg, workdir)
            code_, out_, timed_ = await asyncio.to_thread(_run, argv, workdir, cfg.patch_verify_timeout, env)
            return code_, clean_output(out_, workdir), timed_

        # Baseline: do the existing tests pass BEFORE the patch? Tells "fix demonstrated" from "no regression".
        b_code, b_out, b_timeout = await run_tests()
        result["baseline"] = {"exit_code": b_code, "timed_out": b_timeout, "output_tail": b_out[-1500:]}

        current, touched = list(patches), []
        attempts: list[dict[str, Any]] = []  # chat-history equivalent: what earlier rounds tried and what happened
        passed_round = 0
        for round_no in range(1, cfg.patch_verify_max_rounds + 1):
            round_started = time.monotonic()
            changed, problems = await asyncio.to_thread(_apply_patches, workdir, current)
            touched += [p for p in changed if p not in touched]
            entry: dict[str, Any] = {
                "round": round_no, "source": "initial" if round_no == 1 else "repair",
                "applied": changed, "problems": problems, "exit_code": None, "timed_out": False, "output_tail": "",
            }
            if changed:
                exit_code, output, timed_out = await run_tests()
                entry.update(exit_code=exit_code, timed_out=timed_out, output_tail=output)
            else:
                output, exit_code, timed_out = "No patch could be applied:\n" + "\n".join(problems), None, False
                entry["output_tail"] = output
            entry["duration_s"] = round(time.monotonic() - round_started, 1)
            result["rounds"].append(entry)

            if changed and exit_code == 0 and not timed_out:
                passed_round = round_no
                break
            if round_no == cfg.patch_verify_max_rounds:
                result["reason"] = f"Tests still failing after {round_no} round(s)."
                break

            feedback = output if not timed_out else f"The command timed out after {cfg.patch_verify_timeout:g}s.\n{output}"
            if problems and changed:
                feedback += "\n\nPatches that did not apply:\n" + "\n".join(problems)
            files = await asyncio.to_thread(_context_files, workdir, touched, feedback)
            try:
                proposed = await repair({
                    "report_id": report_id, "title": title, "root_cause": root_cause, "round": round_no,
                    "command": cfg.patch_verify_command, "output": feedback, "files": files,
                    "touched": list(touched), "history": list(attempts),
                })
            except Exception:
                log.exception("Repair step failed for bug #%s", report_id)
                proposed = []
            attempts.append({
                "round": round_no, "patches": [dict(p) for p in current], "applied": list(changed),
                "problems": list(problems), "exit_code": exit_code, "timed_out": timed_out,
                "output_tail": feedback[-1500:],
            })
            if not proposed:
                result["reason"] = "The model had no further patch to try (see service logs if this looks wrong)."
                break
            current = proposed

        if passed_round:
            result["status"] = "verified"
            result["reason"] = f"Tests passed on round {passed_round}."
            # Baseline red (non-zero, timeout or could not run) and now green: a failing test flipped to passing.
            result["fix_demonstrated"] = result["baseline"]["exit_code"] != 0
            result["files_changed"] = touched
            _, diff = await asyncio.to_thread(_git, ["diff", "HEAD", "--", *touched], workdir)
            result["diff"] = (diff + "\n")[:MAX_DIFF_CHARS] if diff else ""
            if cfg.patch_git_commit and result["diff"]:
                branch = await asyncio.to_thread(_unique_branch, repo, cfg.patch_git_branch_prefix, report_id, title)
                subject, body = build_commit_message(report_id, title, root_cause, cfg.patch_verify_command,
                                                     passed_round, result["fix_demonstrated"])
                sha, error = await asyncio.to_thread(_commit, workdir, repo, branch, touched, subject, body)
                if sha:
                    result["branch"], result["commit"] = branch, sha
                else:
                    result["reason"] += f" Commit skipped: {error}."
        return result
    except Exception:
        log.exception("Patch verification crashed for bug #%s", report_id)
        result.update(status="failed", reason="Unexpected error while verifying (see service logs).")
        return result
    finally:
        result["duration_s"] = round(time.monotonic() - started, 1)
        if worktree_added:
            await asyncio.to_thread(_git, ["worktree", "remove", "--force", str(workdir)], repo)
        shutil.rmtree(scratch, ignore_errors=True)
        await asyncio.to_thread(_git, ["worktree", "prune"], repo)


# --------------------------------------------------------------------------- display
def format_summary(v: dict[str, Any]) -> str:
    """Plain-text block appended to investigation_notes (the dashboard shows notes today)."""
    status = v.get("status", "unknown")
    head = {"verified": "VERIFIED: tests pass with the patch applied", "failed": "NOT VERIFIED: tests did not pass",
            "skipped": "SKIPPED", "running": "RUNNING"}.get(status, status.upper())
    lines = [NOTES_MARKER, head]
    if v.get("reason"):
        lines.append(v["reason"])
    if v.get("command"):
        lines.append(f"Command: {v['command']} ({v.get('sandbox', 'local')})")
    base = v.get("baseline")
    if base is not None:
        lines.append(f"Baseline before patch: {'passed' if base.get('exit_code') == 0 else 'failed or timed out'}")
    for r in v.get("rounds", []):
        state = "applied nothing" if not r.get("applied") else ("timeout" if r.get("timed_out") else f"exit {r.get('exit_code')}")
        lines.append(f"- Round {r['round']} ({r['source']}): {state}")
    if status == "verified":
        lines.append("Proof level: " + ("a failing test now passes" if v.get("fix_demonstrated")
                                        else "no regression only (no existing test failed before the patch)"))
    if v.get("branch"):
        lines.append(f"Git: commit {v.get('commit', '')[:10]} on local branch {v['branch']} (not pushed). "
                     f"Review: git diff HEAD...{v['branch']}   Merge: git merge {v['branch']}")
    lines.append("AI-proposed change. Review the diff before merging.")
    return "\n".join(lines)


def merge_notes(existing: str, block: str) -> str:
    """Replace a previous verification block (if any) and keep everything the owner wrote before it."""
    head = (existing or "").split(NOTES_MARKER)[0].rstrip()
    return (head + "\n\n" if head else "") + block
