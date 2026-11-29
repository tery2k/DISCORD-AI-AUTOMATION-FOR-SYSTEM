# Live Discord verification (read-only preflight)

The automated test suite uses mocks and cannot authenticate to the owner's Discord server. Before calling intake production-ready:

1. Put the real `DISCORD_BOT_TOKEN` and `BUG_FORUM_CHANNEL_ID` in `services/api/.env` (never commit this file).
2. Enable **Message Content Intent** for the bot in Discord Developer Portal; the bot uses this privileged intent to read forum starter content and replies.
3. Invite the bot with View Channel, Read Message History, Send Messages, Send Messages in Threads, Manage Threads, and Attach Files permissions in the target forum.
4. Configure forum tags named `iOS`, `Android`, and `Web` (Discord forum tags are configured in the channel UI).
5. From the repository root, run `python scripts/discord_live_preflight.py`. This check is read-only; it verifies login, forum channel type, permissions, and tag names.
6. Start the API/bot with `cd services/api && python bot.py`. Create one controlled test post in a private/test forum with title, description, each platform tag, and a harmless image attachment. Confirm a single `BUG-xxxxxx` row appears in the dashboard and that replies/edits/deletes sync.
7. Repeat the same backfill/restart scenario and confirm no second report is created. Then remove the test post and verify the report is soft-deleted, not physically erased.

The preflight intentionally does not post test content or change forum tags. A real Discord test post must be created by an authorized server member. Attachment persistence depends on `ATTACHMENT_DOWNLOAD`, CDN URL validity, and the configured byte limit.
