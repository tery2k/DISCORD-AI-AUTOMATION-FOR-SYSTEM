# Patch Notes — Discord Forum Bug Intake

## Implemented in this patch
- Made the duplicate `platform_tags` SQLite migration safe across fresh installs and databases that recorded either legacy migration name. Removed the redundant migration file from future installs.
- Canonicalized Discord platform tag names (`ios`/`IOS` → `iOS`, `ANDROID` → `Android`, `web` → `Web`) while preserving multiple distinct tags.
- Added API platform filtering (`/api/bugs?platform=iOS&platform=Web`) and a platform filter in the Bug Laboratory dashboard.
- Displayed the stable `BUG-000001` report code in report rows and report details.
- Changed Agency integration health fields that this intake service cannot verify from misleading `false`/`0` values to `null` (unknown).
- Made forum acknowledgment optional when a thread adapter has no `send()` method, so a notification failure cannot break report intake.

## Verification
- Python backend: 57 unit tests pass.
- Discord live-server behavior has not been exercised from this environment.
- Frontend production build was not run because dashboard npm dependencies were not installed; `npm ci` did not complete within the available execution window.

## Still outstanding
- Similarity-based duplicate detection (current unique Discord message/thread handling remains idempotent, but does not identify semantically similar reports).
- Live Discord verification of tag configuration, permissions, attachment edge cases, and forum event flow.
- Frontend build/lint verification on a machine with dependencies available.
- Agency health integration with the actual Patch/Spark/Debugger, LLM, and GitHub runtime providers.


## Follow-up batch (items 1–5)
- Added advisory similarity-based duplicate suggestions through `GET /api/bugs/{id}/similar`; the dashboard report detail shows ranked matches and never merges automatically.
- Added integration configuration metadata for Discord, Patch, Spark, Debugger, LLM and GitHub. Active worker status remains `unknown` for services this process does not own; configuration is not misrepresented as live health.
- Added automated tests for similarity ranking, unrelated reports, deleted/self exclusion and API response behavior.
- Live Discord verification remains environment-dependent and requires the owner's bot token, forum channel, configured tags, permissions and a real test post. A checklist is included in `LIVE_DISCORD_VERIFICATION.md`.
- Python suite now passes 62 tests; TypeScript/TSX syntax transpilation passed for 20 files. Full Vite build and ESLint remain blocked because `npm ci` timed out and the dependencies were unavailable in this environment. See `VERIFICATION_STATUS.md`.
