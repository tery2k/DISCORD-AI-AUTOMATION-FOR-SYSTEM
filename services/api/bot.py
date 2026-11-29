import asyncio
import hmac
import ipaddress
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Literal

import discord
from discord.ext import commands
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
import uvicorn

from config import settings
from database import (
    init_db, save_report, list_reports, get_report, update_report,
    link_duplicate, set_ai_state, save_ai_result, save_verification, reset_stale_verifications,
    connect as bug_db_connect,
)
from ai_engine import (
    analyze_bug, check_connection, close_ai_client, get_last_error, search_terms_for_report, select_relevant_files,
    understand_report, repair_patches, investigate_repo,
)
import github_reader
import patch_verifier
import repo_search
import spark_db
import spark_engine
import spark_service
import bug_service
import debugger_service
from bug_intake import persist_then_acknowledge

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger("pixel-bug-agent")

intents = discord.Intents.default()
intents.guilds = True
intents.messages = True
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)

ai_tasks: dict[int, asyncio.Task] = {}
ai_semaphore = asyncio.Semaphore(2)
verify_tasks: dict[int, asyncio.Task] = {}
verify_lock = asyncio.Lock()  # one verification at a time: they share one local checkout and run real commands


async def gather_source_files(report_id: int, title: str, body: str, tags: list[str],
                              understanding: dict | None = None) -> list[dict[str, str]]:
    """Read-only repo context. Stage 1: the AI picks files from the real repo tree.
    Stage 2: read them. Falls back to keyword matching if the picker returns nothing."""
    if not (settings.github_token and settings.github_repository):
        return []
    try:
        paths = await asyncio.to_thread(github_reader.list_source_paths)
        picked = await select_relevant_files(title, body, tags, paths, understanding)
        # Also search file CONTENTS on GitHub (error messages, identifiers) so the "does this problem already
        # exist in our repo?" check is not limited to files whose names look related.
        # Terms from the stage 1 problem understanding come first: they are the exact identifiers / error strings
        # the AI expects to find in the code, which beats plain word frequency.
        terms: list[str] = []
        for term in [*((understanding or {}).get("search_terms") or []), *search_terms_for_report(title, body, tags)]:
            if term and term.lower() not in {t.lower() for t in terms}:
                terms.append(term)
        content_hits = await asyncio.to_thread(github_reader.search_code_paths, terms)
        merged: list[str] = []
        for path in [*picked[:5], *content_hits, *picked[5:]]:
            if path not in merged:
                merged.append(path)
        picked = merged[:github_reader.MAX_CONTEXT_FILES]
        files = await asyncio.to_thread(github_reader.read_files, picked) if picked else []
        if not files:
            files = await asyncio.to_thread(github_reader.get_relevant_repository_context, title, body, tags)
        log.info("Retrieved %s GitHub source file(s) for bug #%s", len(files), report_id)
        return files
    except Exception:
        log.exception("GitHub source retrieval failed for bug #%s; continuing without source context", report_id)
        return []


async def run_research(title: str, body: str, tags: list[str], understanding: dict | None) -> tuple[dict | None, list[dict[str, str]]]:
    """Research stage: multi-step search of the real code for the reported feature. Never raises; (None, []) = skipped."""
    if not settings.research_enabled:
        return None, []
    try:
        backend = await asyncio.to_thread(repo_search.get_backend)
        if backend is None:
            return None, []
        return await investigate_repo(title, body, tags, understanding, backend)
    except Exception:
        log.exception("Research stage crashed; continuing with the normal analysis")
        return None, []


def format_research_notes(research: dict | None) -> str:
    """Readable 'does this feature exist?' block for investigation_notes (the dashboard shows notes)."""
    if not research:
        return ""
    label = {"exists": "EXISTS in the code", "partial": "PARTLY in the code", "missing": "NOT FOUND in the code",
             "unclear": "UNCLEAR"}.get(research.get("status"), "UNCLEAR")
    lines = [f"Feature check: {label} ({research.get('backend', '?')} search, {research.get('steps', 0)}/"
             f"{research.get('max_steps', '?')} steps, model {research.get('model', '?')})"]
    if research.get("summary"):
        lines.append(str(research["summary"]))
    for item in research.get("evidence", []):
        first = (item.get("snippet") or "").splitlines()[0][:120] if item.get("snippet") else ""
        lines.append(f"  - {item['path']}:{item.get('line', '?')}  {first}")
    if research.get("searched_terms"):
        lines.append("Searched for: " + ", ".join(research["searched_terms"]))
    for note in research.get("notes", []):
        lines.append(f"Note: {note}")
    return "\n".join(lines) + "\n"


def format_ai_notes(result: dict) -> str:
    """Readable plain-text version stored in investigation_notes (the dashboard shows the structured data)."""
    steps = "\n".join(f"- {step}" for step in result["investigation_steps"])
    evidence = "\n".join(f"- {item}" for item in result["evidence"])
    missing = "\n".join(f"- {item}" for item in result["missing_information"])
    files = ", ".join(result.get("repository_files_inspected", [])) or "None"
    todos = "\n".join(
        f"[ ] ({t['priority']}, {t['kind']}) {t['title']}"
        + (f" [{t['file']}]" if t.get("file") else "")
        + (f"\n      Done when: {t['done_when']}" if t.get("done_when") else "")
        for t in result.get("todo_list", [])
    ) or "None"
    patches = result.get("patches", [])
    patch_text = "\n\n".join(f"{p['explanation']}\n{p['diff']}" for p in patches) or "None (no verified patch could be built from the files read)."
    repo_match = result.get("repo_match") or {}
    match_lines = "\n".join(
        f"- {m['path']}:{m['line']}  {m['snippet'].splitlines()[0][:120] if m.get('snippet') else ''}"
        for m in repo_match.get("matches", [])
    )
    match_text = (
        f"{repo_match.get('status', 'not_checked')} — {repo_match.get('summary', '')}"
        + (f"\n{match_lines}" if match_lines else "")
    )
    verdict = result.get("verdict") or {}
    verdict_text = {
        "confirmed_bug": "BUG (confirmed in code)", "likely_bug": "LIKELY A BUG", "not_a_bug": "NOT A BUG (works as designed)",
        "feature_request": "NOT A BUG (feature request)", "config_or_user_error": "NOT A BUG (setup / usage issue)",
        "needs_more_info": "UNCLEAR (needs more info)",
    }.get(verdict.get("classification"), "UNCLEAR (needs more info)")
    understanding = result.get("understanding") or {}
    rca = result.get("root_cause_analysis") or {}
    chain = "\n".join(f"  {i}. {step}" for i, step in enumerate(rca.get("causal_chain", []), 1))
    contributing = "\n".join(f"  - {item}" for item in rca.get("contributing_factors", []))
    researcher = (
        f"Verdict: {verdict_text}\n"
        + (f"Why: {verdict['reasoning']}\n" if verdict.get("reasoning") else "")
        + (f"Problem understanding: {understanding['summary']}\n" if understanding.get("summary") else "")
        + (f"Next step: {understanding['next_step']}\n" if understanding.get("next_step") else "")
        + (f"Major cause ({rca.get('certainty', 'hypothesis')}): {rca['major_cause']}\n" if rca.get("major_cause") else "")
        + (f"Causal chain:\n{chain}\n" if chain else "")
        + (f"Contributing factors:\n{contributing}\n" if contributing else "")
    )
    research_block = format_research_notes(result.get("research"))
    return (
        "PIXEL BUG AGENT — AI-GENERATED PRELIMINARY DIAGNOSIS\n"
        "Review and verify before changing source code.\n\n"
        f"{researcher}\n"
        + (f"{research_block}\n" if research_block else "") +
        f"Category: {result['category']}\n"
        f"AI Suggested Severity: {result['severity']}\n"
        f"Repository match: {match_text}\n"
        f"Root Cause: {result['root_cause']}\n"
        f"Affected Component: {result['affected_component']}\n\n"
        f"TO-DO LIST:\n{todos}\n\n"
        f"Investigation Steps:\n{steps}\n\n"
        f"Suggested Fix: {result['suggested_fix']}\n\n"
        f"Proposed Patches (verified against the repository text that was read; NOT tested):\n{patch_text}\n\n"
        f"Evidence from Report:\n{evidence}\n\n"
        f"Missing Information:\n{missing}\n\n"
        f"Confidence: {result['confidence']}% — {result['confidence_explanation']}\n"
        f"Read-only repository files inspected: {files}. No files were edited."
    )


async def analyze_and_update_report(report_id: int, title: str, body: str, tags: list[str]) -> None:
    """Analyze after persistence. Any AI failure leaves the original report intact."""
    async with ai_semaphore:
        try:
            await asyncio.to_thread(set_ai_state, report_id, "Analyzing", "")
            # Researcher flow: (1) understand the problem, (2) look for it in the repo, (3) verdict + major cause.
            understanding = await understand_report(title, body, tags)
            # (2) research: several real search/read steps to check whether the reported feature already exists.
            research, research_files = await run_research(title, body, tags, understanding)
            source_files = list(research_files)
            if len(source_files) < 3:  # thin research (or none): top up with the classic file picker + code search
                extra = await gather_source_files(report_id, title, body, tags, understanding)
                have = {f["path"] for f in source_files}
                source_files += [f for f in extra if f["path"] not in have]
            if research:
                log.info("Research for bug #%s: %s after %s step(s)", report_id, research.get("status"), research.get("steps"))

            result = await analyze_bug(title, body, tags, source_files, understanding, research)
            if not result:
                await asyncio.to_thread(
                    set_ai_state, report_id, "Failed",
                    "AI analysis failed: " + (get_last_error() or "unknown error") + " (see service logs, then retry)",
                )
                return

            notes = format_ai_notes(result)
            await asyncio.to_thread(save_ai_result, report_id, result, notes)
            log.info("AI analysis completed for bug report #%s", report_id)
            # Patch is done: hand the report to the Debugger, which investigates the real code on its own.
            debugger_service.auto_start(report_id)
            # The diagnosis is already saved and visible. Testing the patch can take minutes, so it runs afterwards,
            # outside the analysis semaphore, and updates the same report when it finishes.
            if settings.patch_verify_enabled and result.get("patches"):
                schedule_verification(report_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Unexpected AI pipeline failure for bug #%s", report_id)
            try:
                await asyncio.to_thread(
                    set_ai_state, report_id, "Failed",
                    "Unexpected analysis error. Original report was preserved; inspect service logs and retry.",
                )
            except Exception:
                log.exception("Could not persist AI failure state for bug #%s", report_id)


def schedule_ai_analysis(report_id: int, title: str, body: str, tags: list[str]) -> bool:
    existing = ai_tasks.get(report_id)
    if existing and not existing.done():
        return False
    # Persist queue state before yielding control to the background task.
    set_ai_state(report_id, "Pending", "")
    task = asyncio.create_task(analyze_and_update_report(report_id, title, body, tags))
    ai_tasks[report_id] = task

    def finished(done_task: asyncio.Task):
        if ai_tasks.get(report_id) is done_task:
            ai_tasks.pop(report_id, None)
        if not done_task.cancelled():
            error = done_task.exception()
            if error:
                log.error("AI task crashed for report #%s: %s", report_id, error)
    task.add_done_callback(finished)
    return True


async def run_verification_for_report(report_id: int) -> None:
    """Generate -> execute -> debug loop for a stored report's patches. Never loses the analysis on failure."""
    item = await asyncio.to_thread(get_report, report_id)
    analysis = (item or {}).get("ai_analysis") or {}
    patches = analysis.get("patches") or []
    if not patches:
        return
    running = {"status": "running", "reason": "Applying the patch in a scratch git worktree and running the tests...",
               "command": settings.patch_verify_command, "rounds": [], "ran_at": patch_verifier._now()}
    await asyncio.to_thread(save_verification, report_id, running)
    async with verify_lock:
        try:
            verification = await patch_verifier.run_verification(
                report_id=report_id, title=item["title"], root_cause=analysis.get("root_cause", ""),
                patches=patches, repair=repair_patches, cfg=settings,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Verification crashed for bug #%s", report_id)
            verification = {**running, "status": "failed", "reason": "Unexpected error (see service logs)."}
    block = patch_verifier.format_summary(verification)
    await asyncio.to_thread(save_verification, report_id, verification, block, patch_verifier.merge_notes)
    log.info("Patch verification for bug #%s: %s", report_id, verification.get("status"))


def schedule_verification(report_id: int) -> bool:
    existing = verify_tasks.get(report_id)
    if existing and not existing.done():
        return False
    task = asyncio.create_task(run_verification_for_report(report_id))
    verify_tasks[report_id] = task

    def finished(done_task: asyncio.Task):
        if verify_tasks.get(report_id) is done_task:
            verify_tasks.pop(report_id, None)
        if not done_task.cancelled() and done_task.exception():
            log.error("Verification task crashed for report #%s: %s", report_id, done_task.exception())
    task.add_done_callback(finished)
    return True


def is_target_forum_post(message: discord.Message) -> bool:
    channel = message.channel
    return (
        isinstance(channel, discord.Thread)
        and channel.parent_id == settings.bug_forum_channel_id
        and message.id == channel.id
    )


async def ingest_forum_post(message: discord.Message) -> None:
    if not is_target_forum_post(message) or message.author.bot:
        return
    thread = message.channel
    title = getattr(thread, "name", "").strip() or "Untitled bug report"
    body = (message.content or "").strip()
    attachments = [
        {"filename": item.filename, "url": item.url, "content_type": item.content_type}
        for item in message.attachments
    ]
    report = {
        "discord_message_id": str(message.id),
        "discord_thread_id": str(thread.id),
        "discord_channel_id": str(thread.parent_id),
        "guild_id": str(message.guild.id) if message.guild else "",
        "reporter_id": str(message.author.id),
        "reporter_name": str(message.author),
        "title": title,
        "description": body,
        "message_url": message.jump_url,
        "attachments": attachments,
        "tags": [tag.name for tag in getattr(thread, "applied_tags", [])],
    }

    async def after_save(report_id: int) -> None:
        log.info("Captured Discord bug report #%s: %s (%s)", report_id, title, message.id)
        if settings.ai_auto_analyze:
            schedule_ai_analysis(report_id, title, body, report["tags"])
        else:
            await asyncio.to_thread(set_ai_state, report_id, "Not started", "")

    async def acknowledge(report_id: int) -> None:
        await thread.send(
            f"Thanks! Your bug report was received and logged as Bug #{report_id}.",
            allowed_mentions=discord.AllowedMentions.none(),
        )

    report_id = await persist_then_acknowledge(
        report, save=save_report, after_save=after_save, acknowledge=acknowledge,
    )
    if report_id is None:
        log.info("Ignored duplicate Discord message: %s", message.id)


def is_spark_suggestion(message: discord.Message) -> bool:
    channel = message.channel
    if channel.id in settings.spark_suggestion_channel_ids:
        return True
    return (
        isinstance(channel, discord.Thread)
        and channel.parent_id in settings.spark_suggestion_channel_ids
        and message.id == channel.id
    )


async def ingest_spark_suggestion(message: discord.Message) -> None:
    if message.author.bot or not is_spark_suggestion(message):
        return
    channel = message.channel
    is_thread = isinstance(channel, discord.Thread)
    saved = await asyncio.to_thread(spark_service.collect, {
        "discord_message_id": str(message.id),
        "discord_channel_id": str(channel.parent_id if is_thread else channel.id),
        "author_id": str(message.author.id),
        "author_name": str(message.author),
        "title": channel.name.strip() if is_thread else "",
        "content": message.content or "",
        "message_url": message.jump_url,
    })
    if saved:
        log.info("SPARK collected suggestion #%s into idea group #%s", saved["id"], saved["group_id"])


async def backfill_spark_suggestions() -> None:
    for channel_id in settings.spark_suggestion_channel_ids:
        try:
            channel = bot.get_channel(channel_id) or await bot.fetch_channel(channel_id)
            if isinstance(channel, discord.ForumChannel):
                for thread in channel.threads:
                    await ingest_spark_suggestion(await thread.fetch_message(thread.id))
            elif hasattr(channel, "history"):
                async for message in channel.history(limit=500, oldest_first=True):
                    await ingest_spark_suggestion(message)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            log.exception("SPARK backfill failed for channel %s", channel_id)


async def send_spark_embed(channel_id: int, embed: dict) -> str:
    channel = bot.get_channel(channel_id) or await bot.fetch_channel(channel_id)
    sent = await channel.send(embed=discord.Embed.from_dict(embed))
    return str(sent.id)


async def backfill_bug_reports() -> None:
    """Catch up on bug posts made while the backend was off (same idea as SPARK's backfill).

    Safe to run on every start: save_report ignores Discord messages it already stored.
    Covers active AND archived forum threads, oldest first so report IDs stay in order.
    """
    channel_id = settings.bug_forum_channel_id
    try:
        channel = bot.get_channel(channel_id) or await bot.fetch_channel(channel_id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        log.exception("Bug backfill could not open forum channel %s", channel_id)
        return
    if not isinstance(channel, discord.ForumChannel):
        log.warning("BUG_FORUM_CHANNEL_ID %s is not a forum channel; skipping backfill", channel_id)
        return
    threads: dict[int, discord.Thread] = {t.id: t for t in channel.threads}
    try:
        async for thread in channel.archived_threads(limit=None):
            threads[thread.id] = thread
    except (discord.Forbidden, discord.HTTPException):
        log.exception("Bug backfill could not list archived threads; continuing with active threads only")
    scanned = 0
    for thread_id in sorted(threads):
        thread = threads[thread_id]
        try:
            await ingest_forum_post(await thread.fetch_message(thread.id))
            scanned += 1
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            log.warning("Bug backfill could not read starter post of thread %s", thread.id)
    log.info("Bug backfill checked %s forum thread(s)", scanned)


async def send_fix_message(channel_id: int, message: dict) -> str:
    """Post the "bug fixed" message into a thread or channel and return the Discord message ID."""
    channel = bot.get_channel(channel_id) or await bot.fetch_channel(channel_id)
    mention = message.get("content")
    allowed = discord.AllowedMentions(everyone=False, roles=False, users=True)
    sent = await channel.send(
        content=mention,
        embed=discord.Embed.from_dict(message["embed"]),
        allowed_mentions=allowed,
    )
    return str(sent.id)


async def resume_ai_analyses() -> None:
    """Auto-run AI diagnosis for stored reports that never finished.

    Covers reports left Pending/Analyzing by a restart, ones that Failed earlier
    (for example a wrong LLM key that has since been fixed) and old reports that
    were never analyzed. Resolved reports and duplicates are skipped. Runs once
    per backend start; the semaphore keeps at most 2 analyses running at a time.
    """
    if not settings.ai_auto_analyze:
        return
    if not settings.llm_api_key:
        log.warning("AI auto-analysis skipped: LLM_API_KEY is not configured")
        return
    retry = {"Pending", "Analyzing", "Failed", "Not started"}
    items = await asyncio.to_thread(list_reports, 500)
    queued = 0
    for item in sorted(items, key=lambda row: row["id"]):
        if item.get("ai_status") not in retry:
            continue
        if item.get("status") == "Resolved" or item.get("duplicate_of") is not None:
            continue
        if schedule_ai_analysis(item["id"], item["title"], item.get("description") or "", item.get("tags") or []):
            queued += 1
    log.info("AI auto-analysis queued %s existing report(s)", queued)


spark_backfilled = False
bug_backfilled = False


@bot.event
async def on_ready():
    global spark_backfilled, bug_backfilled
    log.info("Discord bot connected as %s", bot.user)
    log.info("Monitoring forum channel ID: %s", settings.bug_forum_channel_id)
    log.info("SPARK monitoring channel IDs: %s", list(settings.spark_suggestion_channel_ids) or "none configured")
    if not bug_backfilled:
        bug_backfilled = True
        await backfill_bug_reports()
        await resume_ai_analyses()
    if not spark_backfilled:
        spark_backfilled = True
        await backfill_spark_suggestions()


@bot.event
async def on_message(message: discord.Message):
    await ingest_forum_post(message)
    await ingest_spark_suggestion(message)
    await bot.process_commands(message)


@bot.event
async def on_thread_create(thread: discord.Thread):
    if thread.parent_id in settings.spark_suggestion_channel_ids:
        try:
            await ingest_spark_suggestion(await thread.fetch_message(thread.id))
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            log.exception("SPARK could not read suggestion post %s", thread.id)
    if thread.parent_id != settings.bug_forum_channel_id:
        return
    try:
        starter = await thread.fetch_message(thread.id)
        await ingest_forum_post(starter)
    except discord.NotFound:
        log.warning("Could not fetch starter post for thread %s", thread.id)
    except discord.Forbidden:
        log.exception("Missing permission to read forum post %s", thread.id)
    except discord.HTTPException:
        log.exception("Discord API error while reading forum post %s", thread.id)


@bot.event
async def on_error(event_method, *args, **kwargs):
    log.exception("Unhandled Discord event error in %s", event_method)


api = FastAPI(title="Pixel Agency Bug Intelligence API", version="0.3.0")
api.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins or [],
    allow_credentials=False,
    allow_methods=["GET", "PATCH", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)


@api.middleware("http")
async def protect_api(request: Request, call_next):
    # Local-only mode is protected by loopback binding. When a token is configured,
    # every API request (except health) must provide it.
    if settings.api_token and request.url.path.startswith("/api/"):
        supplied = request.headers.get("Authorization", "")
        expected = "Bearer " + settings.api_token
        if not hmac.compare_digest(supplied, expected):
            from fastapi.responses import JSONResponse
            return JSONResponse(status_code=401, content={"detail": "Unauthorized"})
    return await call_next(request)


class StrictModel(BaseModel):
    class Config:
        extra = "forbid"


class BugUpdate(StrictModel):
    status: Literal["New", "Reviewing", "In Progress", "Resolved"] | None = None
    severity: Literal["Untriaged", "Low", "Medium", "High", "Critical"] | None = None
    investigation_notes: str | None = Field(default=None, max_length=20000)


class FixRequest(StrictModel):
    note: str = Field(default="", max_length=1000)


class DuplicateLink(StrictModel):
    duplicate_of: int = Field(gt=0)


class DebuggerRunRequest(StrictModel):
    report_id: int | None = Field(default=None, gt=0)
    question: str = Field(default="", max_length=debugger_service.MAX_QUESTION_CHARS)


@api.get("/health")
def health():
    return {"status": "ok", "service": "pixel-agency-bug-intelligence", "version": "0.3.0"}


@api.get("/api/agency/overview")
def agency_overview():
    with bug_db_connect() as db:
        counts = db.execute("""
            SELECT COUNT(*) AS total,
                   COALESCE(SUM(status = 'New'), 0) AS new,
                   COALESCE(SUM(status = 'In Progress'), 0) AS in_progress,
                   COALESCE(SUM(status = 'Resolved'), 0) AS resolved,
                   COALESCE(SUM(severity IN ('High', 'Critical')), 0) AS high_or_critical
            FROM bug_reports
        """).fetchone()
    discord_ready = bot.is_ready()
    spark_active = discord_ready and bool(
        settings.spark_suggestion_channel_ids and settings.spark_report_channel_id and settings.llm_api_key
    )
    debugger_ready = debugger_service.readiness()["ready"]
    return {
        "service": "pixel-agency-bug-intelligence",
        "discord_connected": discord_ready,
        "patch_active": discord_ready,
        "spark_active": spark_active,
        "debugger_active": debugger_ready,
        "configured_agents": int(discord_ready) + int(spark_active) + int(debugger_ready),
        "total_agent_slots": 5,
        "llm_configured": bool(settings.llm_api_key),
        "github_configured": bool(settings.github_token and settings.github_repository),
        "active_analyses": sum(1 for task in ai_tasks.values() if not task.done()),
        "reports": dict(counts),
        "recent_reports": [
            {key: item.get(key) for key in ("id", "title", "status", "severity", "created_at", "ai_status", "message_url")}
            for item in list_reports(limit=5)
        ],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


@api.get("/api/ai/status")
def ai_status():
    return {
        "configured": bool(settings.llm_api_key),
        "model_configured": bool(settings.llm_model),
        "auto_analyze": settings.ai_auto_analyze,
        "base_url": settings.llm_base_url,
        "model": settings.llm_model,
        "strong_model": settings.llm_strong_model or settings.llm_model,
        "repair_model": settings.llm_repair_model or settings.llm_strong_model or settings.llm_model,
        "research": {"enabled": settings.research_enabled, "max_steps": settings.research_max_steps,
                     "backend": ("local" if repo_search.local_repo_path() else
                                 "github" if (settings.github_token and settings.github_repository) else "none")},
        "last_error": get_last_error(),
        "github_configured": bool(settings.github_token and settings.github_repository),
        "active_analyses": sum(1 for task in ai_tasks.values() if not task.done()),
        "max_concurrent_analyses": 2,
        "patch_verification": patch_verifier.readiness(settings),
    }


@api.post("/api/ai/test")
async def ai_test():
    """Live check of the LLM endpoint so a wrong URL/key/model shows up immediately."""
    return await check_connection()


@api.get("/api/repository/files")
def repository_files():
    try:
        return {"repository": settings.github_repository, "branch": settings.github_branch,
                "items": github_reader.list_repository_files()}
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@api.get("/api/repository/file")
def repository_file(path: str):
    try:
        return github_reader.read_repository_file(path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@api.get("/api/bugs")
def bugs(limit: int = 100, status: str | None = None, severity: str | None = None):
    limit = max(1, min(limit, 500))
    return {"items": list_reports(limit=limit, status=status, severity=severity)}


@api.get("/api/bugs/{report_id}")
def bug_detail(report_id: int):
    item = get_report(report_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Bug report not found")
    return item


@api.post("/api/bugs/{report_id}/reanalyze")
async def reanalyze_bug(report_id: int):
    item = get_report(report_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Bug report not found")
    scheduled = schedule_ai_analysis(report_id, item["title"], item.get("description") or "", item.get("tags") or [])
    if not scheduled:
        raise HTTPException(status_code=409, detail="AI analysis is already running for this report.")
    return {"scheduled": True, "report": get_report(report_id)}


@api.post("/api/bugs/{report_id}/verify")
async def verify_bug(report_id: int):
    """Run (or re-run) the test loop on this report's patches: apply, run tests, let the AI fix failures, commit to a local branch."""
    item = get_report(report_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Bug report not found")
    if not settings.patch_verify_enabled:
        raise HTTPException(status_code=422, detail="Patch verification is disabled. Set PATCH_VERIFY_ENABLED=true in services/api/.env.")
    ready = patch_verifier.readiness(settings)
    if ready["problems"]:
        raise HTTPException(status_code=422, detail=" ".join(ready["problems"]))
    if not ((item.get("ai_analysis") or {}).get("patches")):
        raise HTTPException(status_code=422, detail="This report has no verified patch to test. Run the AI analysis first.")
    if not schedule_verification(report_id):
        raise HTTPException(status_code=409, detail="Verification is already running for this report.")
    return {"scheduled": True}


@api.get("/api/bugs/{report_id}/patch", response_class=PlainTextResponse)
def bug_patch(report_id: int):
    """Unified diff of the AI's patches. When the test loop passed, this is the tested final diff. Apply with `git apply` after review."""
    item = get_report(report_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Bug report not found")
    verification = (item.get("ai_analysis") or {}).get("verification") or {}
    if verification.get("status") == "verified" and verification.get("diff"):
        return verification["diff"]
    patches = (item.get("ai_analysis") or {}).get("patches") or []
    if not patches:
        raise HTTPException(status_code=404, detail="No verified patch is available for this report.")
    return "\n".join(p["diff"] for p in patches)


@api.patch("/api/bugs/{report_id}")
def patch_bug(report_id: int, payload: BugUpdate):
    fields = payload.dict(exclude_unset=True)
    fields = {key: value for key, value in fields.items() if value is not None}
    try:
        item = update_report(report_id, fields)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if item is None:
        raise HTTPException(status_code=404, detail="Bug report not found")
    return item


@api.post("/api/bugs/{report_id}/fixed")
async def fix_bug(report_id: int, payload: FixRequest = FixRequest()):
    """Mark the bug Resolved and announce it in Discord (the reporter's thread, or BUG_FIXED_CHANNEL_ID)."""
    if not bot.is_ready():
        raise HTTPException(status_code=503, detail="The Discord bot is not connected yet. Try again in a moment.")
    try:
        return await bug_service.announce_fixed(report_id, payload.note, send_fix_message)
    except bug_service.BugFixError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@api.post("/api/bugs/{report_id}/duplicate")
def duplicate_bug(report_id: int, payload: DuplicateLink):
    try:
        item = link_duplicate(report_id, payload.duplicate_of)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if item is None:
        raise HTTPException(status_code=404, detail="Bug report or target report not found")
    return item


@api.get("/api/debugger/status")
def debugger_status():
    return {**debugger_service.readiness(), "runs": len(debugger_service.list_runs(limit=200))}


@api.post("/api/debugger/check")
async def debugger_check():
    """Live repository check, so 'Not Found' / bad token / wrong branch shows up with a plain explanation."""
    return await asyncio.to_thread(debugger_service.probe_repository)


@api.get("/api/debugger/runs")
def debugger_runs(limit: int = 30, report_id: int | None = None):
    return {"items": debugger_service.list_runs(limit=limit, report_id=report_id)}


@api.get("/api/debugger/runs/{run_id}")
def debugger_run(run_id: int):
    run = debugger_service.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Investigation not found")
    return run


@api.post("/api/debugger/runs")
async def debugger_start(payload: DebuggerRunRequest):
    """Start a read-only code investigation for a bug report or a free-form question. Nothing is changed."""
    try:
        return debugger_service.start_run(payload.report_id, payload.question)
    except debugger_service.DebuggerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@api.get("/api/spark/status")
def spark_status():
    return {
        "configured": bool(settings.llm_api_key),
        "suggestion_channels": [str(i) for i in settings.spark_suggestion_channel_ids],
        "report_channel_configured": bool(settings.spark_report_channel_id),
        "interval_hours": settings.spark_interval_hours,
        "top_n": settings.spark_top_n,
        "min_score": settings.spark_min_score,
        "auto_notify": settings.spark_auto_notify,
        "running": spark_service.is_running(),
        **spark_db.stats(),
    }


@api.get("/api/spark/suggestions")
def spark_suggestions(limit: int = 100):
    return {"items": spark_db.list_suggestions(max(1, min(limit, 500)))}


@api.get("/api/spark/ideas")
def spark_ideas():
    return {"items": spark_db.latest_evaluations()}


@api.get("/api/spark/runs")
def spark_runs(limit: int = 20):
    return {"items": spark_db.list_runs(max(1, min(limit, 100)))}


@api.post("/api/spark/ideas/{group_id}/send")
async def spark_send_idea(group_id: int):
    try:
        return await spark_service.send_idea(group_id, send_spark_embed)
    except spark_service.SparkSendError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@api.post("/api/spark/ideas/{group_id}/dismiss")
def spark_dismiss_idea(group_id: int):
    try:
        return spark_service.dismiss_idea(group_id)
    except spark_service.SparkSendError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@api.post("/api/spark/ideas/{group_id}/restore")
def spark_restore_idea(group_id: int):
    try:
        return spark_service.restore_idea(group_id)
    except spark_service.SparkSendError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@api.post("/api/spark/evaluate")
async def spark_evaluate(notify: bool = False):
    run = await spark_service.run_evaluation("manual", send_spark_embed, notify=notify)
    if run is None:
        raise HTTPException(status_code=409, detail="A SPARK evaluation is already running.")
    return run


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    reset_stale_verifications()
    spark_db.init_db()
    debugger_service.init_db()
    debugger_service.reset_stale_runs()
    bot_task = asyncio.create_task(bot.start(settings.discord_bot_token))
    spark_task = asyncio.create_task(spark_service.schedule_loop(send_spark_embed))
    yield
    spark_task.cancel()
    await asyncio.gather(spark_task, return_exceptions=True)
    await bot.close()
    bot_task.cancel()
    try:
        await bot_task
    except asyncio.CancelledError:
        pass
    pending = [*ai_tasks.values(), *verify_tasks.values()]
    for task in pending:
        task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
    await debugger_service.shutdown()
    await close_ai_client()
    await spark_engine.close_client()


api.router.lifespan_context = lifespan


if __name__ == "__main__":
    uvicorn.run("bot:api", host=settings.api_host, port=settings.api_port, reload=False)