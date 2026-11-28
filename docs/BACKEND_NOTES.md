# Pixel Agency — Bug Intelligence Agent (upgrade 0.3.0)

This service monitors only the configured Discord Forum Channel, stores each forum starter post in SQLite, and performs optional AI-assisted preliminary triage through an OpenAI-compatible FreeLLMAPI endpoint. It does not edit source code, apply fixes, or claim that a proposed root cause has been confirmed.

## Preserve your existing data first

Before replacing any files, stop the running service and make a backup of:
- the entire existing `pixel_bug_agent` folder;
- `.env`;
- `bug_reports.sqlite3`.

This upgrade keeps the existing Discord ingestion flow, report IDs, status/severity fields, `investigation_notes`, and API routes. Startup performs additive SQLite migrations for AI state and structured diagnosis fields. Existing reports are not deleted or rewritten.

Do not share `.env`, Discord tokens, GitHub tokens, LLM keys, or the SQLite database publicly.

## Configuration

Keep your existing `DISCORD_BOT_TOKEN`, `BUG_FORUM_CHANNEL_ID`, and FreeLLMAPI settings. The `.env.example` is a template only; do not replace your working `.env` with it.

Required / existing:
```env
DISCORD_BOT_TOKEN=...
BUG_FORUM_CHANNEL_ID=your_channel_id133
API_HOST=127.0.0.1
API_PORT=8765
ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173

LLM_BASE_URL=http://127.0.0.1:31415/v1
LLM_API_KEY=...
LLM_MODEL=auto
LLM_TIMEOUT=45

GITHUB_REPOSITORY=owner/repository
GITHUB_BRANCH=main
GITHUB_TOKEN=...
```

The FreeLLMAPI base URL above is an example matching the supplied project `.env.example`; keep the actual `/v1` endpoint used by your running router.

### Network security

- Keep `API_HOST=127.0.0.1` for a dashboard and API running on the same PC.
- Do not expose this API to a LAN or the public internet without a deployment-grade authentication and HTTPS/reverse-proxy setup.
- If you intentionally bind `API_HOST` to a non-loopback address, `BUG_API_TOKEN` is required at startup. The dashboard can send it using `VITE_BUG_API_TOKEN`, but Vite environment variables are bundled into browser code; this is suitable only for a trusted private dashboard, not a public client.
- CORS origins are explicit. CORS is not authentication.

### GitHub

Create a fine-grained token restricted to the selected repository with **Contents: Read-only** permission. The agent uses GET requests only.

The reader now allows source/document extensions only, blocks common secret/config filenames and dependency/build folders, redacts several common secret-like patterns, and caps the source context. Retrieval is still based on path keywords; it is not semantic code search and can miss relevant code.

## Install / upgrade on Windows

1. Stop the old bot with `Ctrl+C`.
2. Back up the full existing folder, `.env`, and `bug_reports.sqlite3`.
3. Replace the Python source files with the files from this package. Keep `.env` and `bug_reports.sqlite3`.
4. Activate your existing virtual environment:
```cmd
.venv\Scripts\activate
py -m pip install -r requirements.txt
```
5. Start the service:
```cmd
py bot.py
```
6. Verify:
- `http://127.0.0.1:8765/health`
- `http://127.0.0.1:8765/api/ai/status`
- `http://127.0.0.1:8765/api/bugs`

The first startup adds missing columns without dropping existing records.

## Dashboard integration

The upgraded dashboard's `BugOperations.tsx` shows:
- AI processing state (Pending, Analyzing, Completed, Failed);
- structured category and AI-suggested severity;
- root-cause hypothesis and affected component;
- investigation steps, proposed next action, evidence, missing information;
- confidence explanation and read-only source files inspected;
- a manual **Run again** action for retrying an analysis.

In `pixel-agency/apps/dashboard`, create `.env.local` from `.env.example`:
```env
VITE_BUG_API_URL=http://127.0.0.1:8765
VITE_BUG_API_TOKEN=
```
Keep the token blank for localhost-only use unless you deliberately configured `BUG_API_TOKEN`. Restart the Vite dev server after changing Vite environment variables.

## AI pipeline behavior

1. Discord forum starter post is saved before AI starts.
2. Duplicate Discord message IDs are ignored.
3. AI runs in the background with a maximum of two concurrent analyses.
4. Structured results are stored in `ai_result_json`; the readable legacy summary remains in `investigation_notes`.
5. AI status and errors are stored separately. Failed analysis does not remove the original report.
6. The AI cannot downgrade the deterministic intake severity. It may raise severity when its suggested level is higher; the AI-suggested value is still shown separately in the structured diagnosis.
7. `POST /api/bugs/{id}/reanalyze` queues a fresh analysis. It returns HTTP 409 if that report is already being analyzed.
8. The model is explicitly told to treat reports and repository source as untrusted data, distinguish facts from hypotheses, and never claim it ran tests or edited code.
9. Confidence is an estimate for preliminary triage, not proof.

## AI Senior Researcher flow (per report)

1. **Problem understanding** (`understand_report`): before touching code, the AI works out what the reporter really needs: report type (bug / feature request / question / setup issue / unclear), expected vs actual behavior, exact identifiers and error strings to search for, competing hypotheses, and the real next step. If this call fails it is skipped; the rest still runs.
2. **GitHub check**: those search terms drive the GitHub content search and the file picker. Files are read read-only and the AI says whether the problem already exists in the code (`repo_match`).
3. **Verdict - is it a bug?** (`verdict`): `confirmed_bug`, `likely_bug`, `not_a_bug`, `feature_request`, `config_or_user_error`, or `needs_more_info`. A bug is a mismatch between intended and actual behavior. Every claim is checked by a script: `confirmed_bug` needs an exact code snippet that really exists in the files read; `likely_bug` / `not_a_bug` need a verified snippet or an exact quote from the report. Anything weaker is downgraded to `needs_more_info` and the dashboard says so.
4. **Major root cause** (`root_cause_analysis`): major cause vs contributing factors, causal chain (trigger to symptom), hypotheses ruled out, and verified code evidence. `certainty` is `confirmed` only with a verified snippet; otherwise the text is prefixed "Hypothesis:". The legacy `root_cause` field mirrors `major_cause`.

Cost: one extra small LLM call per analysis. Old stored reports without these fields still render.

## API endpoints

- `GET /health` — service health
- `GET /api/ai/status` — whether AI/GitHub are configured and active analysis count
- `GET /api/bugs` — report list; supports `limit`, `status`, and `severity`
- `GET /api/bugs/{id}` — report detail including structured `ai_analysis`
- `PATCH /api/bugs/{id}` — update status, severity, or investigation notes
- `POST /api/bugs/{id}/fixed` — mark a bug Resolved and announce it in Discord (body: optional `{"note": "..."}`); 409 if already announced, 502 if Discord rejects the message
- `POST /api/bugs/{id}/duplicate` — link a duplicate report
- `POST /api/bugs/{id}/reanalyze` — retry AI analysis
- `GET /api/repository/files` and `GET /api/repository/file?path=...` — allowlisted read-only source browsing

When `BUG_API_TOKEN` is configured, `/api/*` routes require `Authorization: Bearer <token>`.

## Known limitations

- The Discord connector imports only the starter post, not replies.
- Attachments are stored as metadata/URLs; their contents are not sent to the AI.
- GitHub context selection is path-keyword matching, not semantic search or full call-graph analysis.
- AI findings are suggestions for a human to verify.
- The API and SQLite database are intended for local development. For production or multi-user hosting, add proper identity-based authorization, HTTPS, rate limiting, backups, and deployment monitoring.


## Pixel Agency Command Center

The dashboard can poll `GET /api/agency/overview` for live read-only status,
bug-report counts, current AI analysis count, and recent bug reports. The
endpoint reports only integrations the backend can verify; Spark, Orbit, and
Echo remain unconfigured until their services are implemented.

If you set `BUG_API_TOKEN`, also set `VITE_BUG_API_TOKEN` in the dashboard
`.env` for local development. Vite embeds `VITE_` values in browser assets,
so keep the dashboard local and do not expose a token-bearing frontend publicly.


## Fixed button (PATCH announces fixes)

In the HQ dashboard, each bug row has a **Fixed** button. It opens a confirm box with an optional note, then calls `POST /api/bugs/{id}/fixed`. The agent posts a "Bug #N fixed" embed (and pings the reporter) in the reporter's original forum thread, or in `BUG_FIXED_CHANNEL_ID` if you set one, and only then marks the report Resolved. If Discord rejects the message, nothing changes and you can press it again. Setting status to Resolved with **Save Changes** does not post to Discord; only the Fixed button does.
