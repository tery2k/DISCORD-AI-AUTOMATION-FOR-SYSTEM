# Phase 1 — Discord intake & report tracking

Scope: Discord intake, persistent report/reply/attachment/activity records, migrations, dashboard display, tests.
Not included (later phases): AI diagnosis, agent orchestration, code generation, auto-fixing, status/severity editing,
the "Fixed" announcement, duplicate linking.

> The uploaded zip contained only the dashboard, so the backend in `services/api` was written from scratch. Its
> `bug_reports` columns follow the shape `BugOperations.tsx` already reads, so the existing list/detail view works unchanged.

## Run it
```bash
cd services/api
python -m venv .venv && .venv\Scripts\activate        # Windows (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env                                 # fill DISCORD_BOT_TOKEN and BUG_FORUM_CHANNEL_ID
python bot.py                                          # API on http://127.0.0.1:8765 + Discord intake
```
Developer Portal → Bot → enable **Message Content Intent**. The bot needs View Channel, Read Message History in the
bug channel. Without a token it starts API-only (handy for dashboard work). Dashboard: `.env.local` with
`VITE_BUG_API_URL=http://127.0.0.1:8765`.

Tests: `cd services/api && python -m unittest discover -s tests -t . -v` (stdlib only; API tests auto-skip without
fastapi/httpx). Dashboard helper tests: `cd apps/dashboard && node --test tests/reportIntake.test.ts`.

## Intake flow
| Discord event | Result |
|---|---|
| New forum post (`on_thread_create` / starter `on_message`) | `bug_reports` row, `BUG-000123` code, `report_created` activity |
| Text-channel message (text-channel mode) | Same; a thread started from it is linked so replies attach |
| Message inside the report's thread | `report_replies` row (bots flagged, the bot's own messages skipped), `reply_added` |
| Message edit (raw event, works for uncached messages) | content updated, `reply_edited`/`report_edited` with before/after |
| Attachment added/removed via edit | `attachment_added` / `attachment_removed` |
| Message / thread delete | soft delete (`is_deleted`), history kept, `reply_deleted`/`report_deleted` |
| Forum post renamed | title updated, `report_edited` |

The channel type (forum or text) is detected at startup from `BUG_FORUM_CHANNEL_ID`.

## Reliability
- **Duplicates:** UNIQUE `discord_message_id`, `discord_thread_id`, `activity.dedupe_key`; every write is one `BEGIN IMMEDIATE` transaction and compares against stored state, so replays never duplicate.
- **Restarts / reconnects:** on every `on_ready` the bot re-reads active + recent archived threads (`BACKFILL_*`), stores missed replies, detects offline edits, and marks replies deleted while you were offline (only when the full history was read).
- **Starter not readable yet:** retries 1s/2s/4s; if still unavailable a metadata-only report is stored and completed silently when the message arrives.
- **Missing attachments:** attachments without a URL are stored as `missing`; malformed ones never crash intake; Discord CDN links expire, so files are also copied to `ATTACHMENT_DIR` (CDN hosts only, size-capped, 3 attempts, retried on restart).
- **Discord errors:** handlers never raise into the gateway loop; failures are logged and shown in `/api/intake/status` (`last_error`).

## Data model (`pixel_agency/migrations/0001_phase1_intake.sql`)
`bug_reports`, `report_replies`, `report_attachments`, `report_activities`, plus `schema_migrations`. Migrations are
forward-only `NNNN_name.sql` files applied automatically at startup.

## API (read-only)
`GET /health` · `GET /api/bugs` (`limit,status,severity,include_deleted`) · `GET /api/bugs/{id}` (adds `replies`,
`activities`, `removed_attachments`) · `GET /api/bugs/{id}/activity` · `GET /api/attachments/{id}/file` ·
`GET /api/intake/status` · `GET /api/agency/overview`. `BUG_API_TOKEN` (Bearer) is enforced when set and required for non-loopback hosts.

## Extending for future AI agents
`pixel_agency/events.py` publishes `report.created|updated|deleted`, `reply.created|updated|deleted`,
`attachment.added|removed` after each commit. A future agent subscribes in `bot.py`
(`bus.subscribe("report.created", handler)`); handlers run in a worker thread and cannot break intake.
Add new tables as new migration files; nothing in Phase 1 needs to change.

## Known limitations
- The real discord.py and FastAPI were not installable where this was built (no network): Discord client logic was tested against a fake `discord` module and the API tests were not executed. Run a live smoke test first (see summary).
- In text-channel mode only messages inside a thread are replies (channel "reply" arrows are not).
- Existing dashboard buttons for later phases (Save Changes, Fixed, AI diagnosis, Debugger, Spark) call endpoints that do not exist yet and will show errors.
- Stored-attachment links open in a new tab without the Bearer token, so they work only when `BUG_API_TOKEN` is unset (localhost default).
