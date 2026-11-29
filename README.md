# AI Office — Pixel Agency

A personal "AI office" for running a mobile app's community and product feedback. It watches your Discord server, uses an LLM to triage bug reports and score feature ideas, and shows everything in a pixel-art isometric office dashboard.

- **Backend (`services/api/`)** — Python Discord bot + FastAPI service with SQLite storage.
- **Frontend (`apps/dashboard/`)** — React + TypeScript + Vite dashboard with a PixiJS isometric office.

<p align="center">
  <img src="apps/dashboard/src/assets/dashboard.png" alt="Dashboard Preview">
</p>

```
Discord server ──► Bot + API (Python, :8765) ──► SQLite
                        │   ▲
                        ▼   │
            LLM endpoint    │ REST (polling)
          (OpenAI-compatible)│
                        GitHub (optional,     Dashboard (React/Vite, :5173)
                         read-only source)
```

## What it does

### The agents

| Code  | Agent     | Role                                      | Status                                 |
| ----- | --------- | ----------------------------------------- | -------------------------------------- |
| PX-00 | **Pixel** | Agency Director — command center overview | Live status via `/api/agency/overview` |
| PX-01 | **Patch** | Bug Intelligence Analyst                  | Implemented                            |
| PX-02 | **Spark** | Idea Researcher                           | Implemented                            |
| PX-03 | **Orbit** | Release Manager                           | Placeholder (not implemented)          |
| PX-04 | **Echo**  | Community Manager                         | Placeholder (not implemented)          |

### Patch — bug triage

1. Watches **one Discord forum channel** (your `#report-a-bug`). Each starter post is saved to SQLite with a report ID, status, and severity. Only after the save succeeds, the bot posts a short acknowledgment ("logged as Bug #N") in the thread. Duplicate deliveries of the same post (live events, restart backfill) are stored once and acknowledged once.
2. Optionally runs an AI preliminary diagnosis: category, suggested severity, root-cause hypothesis, affected component, investigation steps, suggested fix, evidence, missing info, and a confidence estimate.
3. If a GitHub token is configured, it reads relevant source files (read-only, allowlisted, secrets redacted) to give the AI context.
4. In the dashboard you can review reports, edit status/severity/notes, link duplicates, re-run the analysis, and press **Fixed** to post a "Bug #N fixed" embed back to the reporter's thread and mark the report Resolved.

The AI only _suggests_. It never edits code, never claims to have run tests, and it cannot silently lower the intake severity.

#### Patch verification loop (generate → execute → debug)

Inspired by AutoGen's [AssistantAgent + UserProxyAgent code-execution pattern](https://microsoft.github.io/autogen/0.2/docs/notebooks/agentchat_auto_feedback_from_code_execution/), implemented natively in `patch_verifier.py` (no `autogen` dependency). Off by default.

1. After the diagnosis is saved, the proposed patches are applied in a temporary `git worktree` of your **local checkout** (`PATCH_VERIFY_REPO_PATH`). Your working tree and current branch are never touched.
2. Your test command (`PATCH_VERIFY_COMMAND`) runs once **before** the patch (baseline) and once after.
3. If it fails, the real output and the patched files go back to the AI (`repair_patches`), which returns corrected patches. Each one is re-checked against the file text. This repeats up to `PATCH_VERIFY_MAX_ROUNDS`, or stops early if the AI has no further fix. Exit code 0 plays the role of `TERMINATE`.
4. On success the change is **committed to a new local branch** (default `ai/bug-<id>-<slug>`) with a generated message that records the command, the round and the proof level. Nothing is pushed or merged. Review with `git diff HEAD...ai/bug-12-...`, merge with `git merge ai/bug-12-...`.
5. The result is stored under `ai_analysis.verification` and appended to the report's notes. Your own note text is preserved.

Safety rules: no shell, scrubbed environment (no Discord/GitHub/LLM keys reach the command), timeout with process-group kill, patches may **not** edit test files (tests are the oracle), repo git hooks are disabled for the commit, and `PATCH_VERIFY_DOCKER_IMAGE` runs the command with `--network none`. Local mode is not a security boundary against malicious repository code. Bug reports are untrusted input, so use Docker for repos you do not fully trust.

"Verified" has two proof levels: **a failing test now passes** (the baseline was red), or **no regression only** (tests were already green, so nothing proved the bug is fixed). Add a failing test that reproduces the bug to get the stronger kind.

### Debugger — code investigation (read-only)

Open a bug report in the dashboard and the **Code Investigation** panel looks for the code that could cause it. It uses the report (title, description, tags) as its only input and reads your **connected GitHub repository** (`GITHUB_REPOSITORY` / `GITHUB_TOKEN`) through the same allowlisted, secret-redacting reader Patch uses.

1. A cheap check rejects reports with almost no words (fewer than 6): no LLM or GitHub call is made and the panel lists what to ask the reporter for.
2. Otherwise the model works in steps (search, read, finish, like the generate → execute → feedback loop of the AutoGen pattern above, but with read-only tools). Every search/read is executed here and the real result is fed back. The step budget is `INVESTIGATION_MAX_STEPS`.
3. The result has: a short summary of the possible cause, up to 4 ranked causes with `path:start-end` line ranges and the quoted code, a confidence score with an explanation, what is uncertain, what extra information is needed, and the files and search terms used.

How it avoids inventing things (enforced by script, not trusted to the model):

- A code location is shown only if the file exists in the repo **and** the quoted snippet is really in it. Line numbers are computed from the file text; the model never supplies them.
- A cause is labelled **"code verified"** only with at least one verified location. Everything else is shown as **"Hypothesis"**.
- Confidence is capped: 30 when nothing could be verified, 50 when the investigation did not finish, 85 at most otherwise (nothing is ever executed, so it is never "certain").

It is strictly read-only: it never edits files, generates patches, commits or pushes, and it only ever calls the GitHub reader's list/search/read. It is independent of Patch's analysis (its own `investigation_*` columns), so re-running Patch never erases it. It always reads the connected GitHub branch, not a local clone.

Starts automatically the first time a report is opened (once per report, never retried automatically after a failure; the **Investigate code** / **Investigate again** button always works). Set `INVESTIGATION_AUTO_ON_SELECT=false` for button-only. Missing LLM/GitHub configuration, bad or expired token, 403/rate limits, unknown repo or branch, unreachable GitHub and LLM errors are shown in the panel as a plain message.

### Spark — idea evaluation

1. Watches your suggestion channel(s) (text or forum channels).
2. Groups similar suggestions into one idea.
3. Scores each idea with the LLM on user value, usefulness, feasibility, impact, and complexity, and combines them into one weighted score.
4. Posts the top ideas to a Discord report channel — manually from the dashboard (**Run evaluation** / **Send**) or on a schedule.

## Requirements

- **Python 3.10+**
- **Node.js 20.19+ or 22.12+** (current LTS is fine) and npm
- A **Discord bot** you created in the [Discord Developer Portal](https://discord.com/developers/applications)
- _(Optional)_ an **OpenAI-compatible LLM endpoint** for AI triage and Spark scoring. The project is set up for a local FreeLLMAPI router at `http://127.0.0.1:31415/v1`, but any OpenAI-compatible `/v1` endpoint works. Without it, reports are still saved, but AI analysis shows **Failed** and Spark cannot score ideas.
- _(Optional)_ a **GitHub fine-grained token** (Contents: Read-only) so the AI can read your repo

## Run locally

Run the commands below from the repo root.

### 1. Set up the Discord bot

1. In the Developer Portal, create an application → **Bot** → copy the bot token (you'll put it in `.env` — never in code or chat).
2. Under **Bot → Privileged Gateway Intents**, enable **Message Content Intent**. The bot requires it and will fail to connect without it.
3. Invite the bot to your server with permission to view channels, read message history, and send messages / embeds (including in threads, since it replies in forum threads).
4. In Discord, enable **Developer Mode** (User Settings → Advanced), then right-click your channels → **Copy Channel ID** for the bug forum, the suggestion channel(s), and the report channels.

### 2. Start the backend

**Windows (PowerShell / CMD)**

```cmd
cd services/api
py -m venv .venv
.venv\Scripts\activate
py -m pip install -r requirements.txt
copy .env.example .env
```

**macOS / Linux**

```bash
cd services/api
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Open `.env` and fill in **your own** values (see [Configuration](#configuration)). Then start it:

```bash
python bot.py        # on Windows: py bot.py
```

This starts the Discord bot and the API together. SQLite files are created automatically on first run.

Verify it's up:

- http://127.0.0.1:8765/health
- http://127.0.0.1:8765/api/ai/status
- http://127.0.0.1:8765/api/bugs

### 3. Start the dashboard

In a second terminal:

```bash
cd apps/dashboard
npm install
cp .env.example .env.local      # Windows: copy .env.example .env.local
npm run dev
```

Open **http://localhost:5173**.

`.env.local` should contain:

```env
VITE_BUG_API_URL=http://127.0.0.1:8765
VITE_BUG_API_TOKEN=
```

Leave the token blank for localhost-only use. Restart `npm run dev` whenever you change a `VITE_` variable.

> **Windows tip:** if PowerShell blocks `npm`, use `npm.cmd install` and `npm.cmd run dev`.

### Other dashboard commands

```bash
npm run build      # type-check + production build
npm run lint       # ESLint
npm run preview    # preview the production build
```

## Configuration

All backend settings live in `services/api/.env`. **Use placeholders below as a guide only — put your real values in your local `.env` and never commit it.**

| Variable                       | Required                           | Description                                                                                                                                                                              |
| ------------------------------ | ---------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `DISCORD_BOT_TOKEN`            | Yes                                | Your bot token from the Developer Portal                                                                                                                                                 |
| `BUG_FORUM_CHANNEL_ID`         | Yes                                | ID of the Discord **forum** channel for bug reports                                                                                                                                      |
| `API_HOST`                     | No                                 | Default `127.0.0.1`. Keep it loopback for same-PC use                                                                                                                                    |
| `API_PORT`                     | No                                 | Default `8765`                                                                                                                                                                           |
| `ALLOWED_ORIGINS`              | No                                 | CORS origins, default `http://localhost:5173,http://127.0.0.1:5173`                                                                                                                      |
| `BUG_API_TOKEN`                | Only if `API_HOST` is not loopback | Bearer token required on `/api/*` routes                                                                                                                                                 |
| `LLM_BASE_URL`                 | For AI                             | OpenAI-compatible base URL, e.g. `http://127.0.0.1:31415/v1`                                                                                                                             |
| `LLM_API_KEY`                  | For AI                             | Key for your LLM endpoint                                                                                                                                                                |
| `LLM_MODEL`                    | No                                 | Default `auto`                                                                                                                                                                           |
| `LLM_TIMEOUT`                  | No                                 | Seconds, default `45`                                                                                                                                                                    |
| `AI_AUTO_ANALYZE`              | No                                 | Default `true`: run AI diagnosis automatically when a bug report arrives, and on startup for reports still Pending/Analyzing/Failed. `false` = manual only (**Run AI Diagnosis** button) |
| `GITHUB_REPOSITORY`            | For source context                 | `owner/repository`                                                                                                                                                                       |
| `GITHUB_BRANCH`                | No                                 | Default `main`                                                                                                                                                                           |
| `GITHUB_TOKEN`                 | For source context                 | Fine-grained token, Contents: Read-only                                                                                                                                                  |
| `BUG_FIXED_CHANNEL_ID`         | No                                 | Post "fixed" messages here; leave `0`/empty to reply in the reporter's thread                                                                                                            |
| `SPARK_SUGGESTION_CHANNEL_IDS` | For Spark                          | Comma-separated suggestion channel IDs                                                                                                                                                   |
| `SPARK_REPORT_CHANNEL_ID`      | For Spark                          | Channel that receives Spark recommendation embeds                                                                                                                                        |
| `SPARK_INTERVAL_HOURS`         | No                                 | Hours between scheduled runs. `0` = manual only (code default is `24`)                                                                                                                   |
| `SPARK_TOP_N`                  | No                                 | Ideas sent per run, default `3`                                                                                                                                                          |
| `SPARK_MIN_SCORE`              | No                                 | Minimum score to send, default `60`                                                                                                                                                      |
| `SPARK_AUTO_NOTIFY`            | No                                 | `true` = scheduled runs also post to Discord; default `false`                                                                                                                            |
| `SPARK_GROUP_THRESHOLD`        | No                                 | Similarity threshold for grouping suggestions, default `0.4`                                                                                                                             |
| `INVESTIGATION_MAX_STEPS`      | No                                 | Search/read steps per Code Investigation, 1–15, default `8`. Uses `LLM_*` and `GITHUB_*` above (no other settings needed)                                                               |
| `INVESTIGATION_AUTO_ON_SELECT` | No                                 | `true` (default) starts an investigation the first time a report is opened; `false` = button only                                                                                        |
| `PATCH_VERIFY_ENABLED`         | No                                 | `true` turns on the patch verification loop (default `false`)                                                                                                                            |
| `PATCH_VERIFY_REPO_PATH`       | If verifying                       | Local git checkout of your app. Used through a temporary worktree, never modified                                                                                                        |
| `PATCH_VERIFY_COMMAND`         | If verifying                       | Test command, run without a shell from the repo root (e.g. `python -m unittest discover`)                                                                                                |
| `PATCH_VERIFY_MAX_ROUNDS`      | No                                 | Max patch → test → repair rounds, 1–10, default `3`                                                                                                                                      |
| `PATCH_VERIFY_TIMEOUT`         | No                                 | Seconds per test run, default `180`                                                                                                                                                      |
| `PATCH_VERIFY_DOCKER_IMAGE`    | No                                 | Run the command in this Docker image with `--network none` (Docker mode is not covered by the automated tests)                                                                           |
| `PATCH_GIT_COMMIT`             | No                                 | Commit a passing patch to a new local branch, default `true`                                                                                                                             |
| `PATCH_GIT_BRANCH_PREFIX`      | No                                 | Branch name prefix, default `ai/bug-`                                                                                                                                                    |
| `SPARK_LLM_MODEL`              | No                                 | Spark-only model override (defaults to `LLM_MODEL`)                                                                                                                                      |

## API reference

When `BUG_API_TOKEN` is set, every `/api/*` route needs `Authorization: Bearer <token>`.

| Method | Route                                                        | Purpose                                                                                                                              |
| ------ | ------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------ |
| GET    | `/health`                                                    | Service health                                                                                                                       |
| GET    | `/api/agency/overview`                                       | Command-center status, bug counts, recent reports                                                                                    |
| GET    | `/api/ai/status`                                             | Whether AI/GitHub are configured, active analyses                                                                                    |
| GET    | `/api/bugs`                                                  | List reports (`limit`, `status`, `severity` filters)                                                                                 |
| GET    | `/api/bugs/{id}`                                             | Report detail with structured AI analysis                                                                                            |
| PATCH  | `/api/bugs/{id}`                                             | Update status, severity, or notes                                                                                                    |
| POST   | `/api/bugs/{id}/fixed`                                       | Mark Resolved and announce in Discord                                                                                                |
| POST   | `/api/bugs/{id}/duplicate`                                   | Link a duplicate report                                                                                                              |
| POST   | `/api/bugs/{id}/reanalyze`                                   | Re-run AI analysis (409 if already running)                                                                                          |
| POST   | `/api/bugs/{id}/investigate`                                 | Start the read-only Code Investigation (404 unknown report, 422 LLM/GitHub not configured, 409 already running). Result is on `GET /api/bugs/{id}` as `investigation` + `investigation_status` / `investigation_error` |
| POST   | `/api/bugs/{id}/verify`                                      | Run the patch verification loop now (409 if running, 422 if disabled / not configured / no patch)                                    |
| GET    | `/api/bugs/{id}/patch`                                       | Unified diff as plain text: the tested final diff if verification passed, otherwise the AI's original verified patches (404 if none) |
| GET    | `/api/repository/files`, `/api/repository/file?path=`        | Allowlisted read-only source browsing                                                                                                |
| GET    | `/api/spark/status`, `/suggestions`, `/ideas`, `/runs`       | Spark data                                                                                                                           |
| POST   | `/api/spark/evaluate`                                        | Run an evaluation now                                                                                                                |
| POST   | `/api/spark/ideas/{group_id}/send` · `/dismiss` · `/restore` | Manage an idea                                                                                                                       |

## Tests

```bash
cd services/api
python -m unittest discover -s tests
```

Current state: 184 tests, 173 passing. The 11 failures are all in `test_patch_report.py` and come from the unfinished Discord patch-report feature (see below). The Code Investigation tests are in `tests/test_code_investigation.py` (offline: fake repository, scripted model).

Dashboard helper tests (Node 22.18+ runs TypeScript directly):

```bash
cd apps/dashboard
node --test tests/investigation.test.ts tests/ai-employees.test.ts
```

## Project structure

```
ai-office/
├── services/api/               # Backend (Python)
│   ├── bot.py                  # Entry point: Discord bot + FastAPI routes
│   ├── config.py               # Settings loaded from .env
│   ├── database.py             # Bug reports (SQLite)
│   ├── ai_engine.py            # LLM bug triage
│   ├── github_reader.py        # Read-only GitHub source context
│   ├── code_investigator.py    # Debugger: read-only code investigation of one report
│   ├── bug_service.py          # Bug "Fixed" announcements
│   ├── patch_reporter.py       # Discord patch reports (in progress)
│   ├── patch_verifier.py       # Apply patch -> run tests -> AI repair loop -> local git commit
│   ├── spark_db.py / spark_engine.py / spark_service.py   # Spark
│   ├── tests/
│   ├── requirements.txt
│   └── .env.example
├── apps/dashboard/             # Frontend (Vite + React + PixiJS)
│   └── src/
│       ├── App.tsx
│       ├── components/         # BugOperations, CodeInvestigation, SparkOperations, DiscordReports
│       │   └── world/          # IsometricWorld, officeScene, PixelEmployee
│       └── styles/
├── docs/                       # Old setup notes, screenshots, legacy copies
└── packages/                   # (reserved for shared code)
```

## Security

- **Never commit or share** `.env`, your Discord/GitHub/LLM keys, or the `.sqlite3` databases. The repo `.gitignore` already excludes them.
- Keep `API_HOST=127.0.0.1`. Don't expose the API to a LAN or the internet without real authentication and HTTPS.
- `VITE_BUG_API_TOKEN` gets bundled into browser code. Only use it for a trusted, local dashboard.
- CORS is not authentication.
- If a token was ever pasted into a file that was shared, zipped, or pushed, **revoke it and generate a new one**.

## Known limitations

- Only the **starter post** of a forum thread is imported, not replies. Attachments are stored as URLs/metadata and are not sent to the AI.
- GitHub context selection is path-keyword matching, not semantic search, so it can miss relevant code.
- AI output is preliminary triage for a human to verify.
- **In progress:** Discord patch reporting. `patch_reporter.py` and its tests expect a `bug_report_channel_id` setting that isn't in `config.py` yet, and the dashboard's `DiscordReports` panel calls `/api/bugs/send-pending` and `/api/spark/ideas/send-pending`, which the backend doesn't expose yet.
- Orbit and Echo are placeholders.
- Older stray copies of the dashboard's `App.tsx`, `components/`, and `styles/` were moved to `docs/legacy-dashboard-root-copies/`. The app uses the copies inside `apps/dashboard/src/`.
- The API and SQLite database are intended for local development, not multi-user hosting.

## Troubleshooting

| Problem                              | Fix                                                                                                                                                                                                                                                                                                                     |
| ------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `DISCORD_BOT_TOKEN is missing`       | You haven't created `.env`, or the token is still a placeholder                                                                                                                                                                                                                                                         |
| Bot connects but ignores posts       | Enable **Message Content Intent**; check the channel IDs and that the bot can see those channels                                                                                                                                                                                                                        |
| `BUG_API_TOKEN is required…`         | `API_HOST` isn't loopback. Set it back to `127.0.0.1` or set a token                                                                                                                                                                                                                                                    |
| Dashboard shows no data / CORS error | Backend isn't running, `VITE_BUG_API_URL` is wrong, or your dashboard origin isn't in `ALLOWED_ORIGINS`. Restart Vite after editing `.env.local`                                                                                                                                                                        |
| AI status stays **Failed**           | Open the report in the dashboard: the red message under **AI Diagnosis** says the exact reason (key missing, endpoint unreachable, bad model...). Click **Test LLM connection**, fix `services/api/.env`, restart `py bot.py`, then **Run AI Diagnosis again**. You can also open `http://127.0.0.1:8765/api/ai/status` |
| Port 8765 already in use             | Change `API_PORT` and update `VITE_BUG_API_URL` to match                                                                                                                                                                                                                                                                |
