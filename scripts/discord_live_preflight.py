"""Read-only Discord preflight: verifies bot login, channel type, forum tags and permissions.
Run from services/api after configuring .env. It does not create or modify Discord content.
"""
from __future__ import annotations
import asyncio
import sys
from pathlib import Path

from dotenv import load_dotenv
import discord

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api"))
from pixel_agency.config import Config  # noqa: E402

REQUIRED_TAGS = {"ios", "android", "web"}

async def main() -> int:
    load_dotenv(ROOT / "services" / "api" / ".env")
    cfg = Config.from_env()
    if not cfg.discord_token or not cfg.channel_id:
        print("FAIL: Set DISCORD_BOT_TOKEN and BUG_FORUM_CHANNEL_ID in services/api/.env")
        return 2

    intents = discord.Intents.none()
    client = discord.Client(intents=intents)
    result = {"ok": False}

    @client.event
    async def on_ready():
        try:
            channel = await client.fetch_channel(int(cfg.channel_id))
            if not isinstance(channel, discord.ForumChannel):
                print(f"FAIL: target is {type(channel).__name__}, expected ForumChannel")
                return
            guild = channel.guild
            me = guild.me or await guild.fetch_member(client.user.id)
            perms = channel.permissions_for(me)
            checks = {
                "view_channel": perms.view_channel,
                "read_message_history": perms.read_message_history,
                "send_messages": perms.send_messages,
                "send_messages_in_threads": perms.send_messages_in_threads,
                "manage_threads": perms.manage_threads,
                "attach_files": perms.attach_files,
            }
            names = {tag.name.casefold() for tag in channel.available_tags}
            missing = REQUIRED_TAGS - names
            print(f"Bot: {client.user} ({client.user.id})")
            print(f"Forum: #{channel.name} ({channel.id}) in {guild.name}")
            print("Permissions:")
            for name, ok in checks.items(): print(f"  {'PASS' if ok else 'FAIL'} {name}")
            print("Forum platform tags:")
            for tag in sorted(REQUIRED_TAGS): print(f"  {'PASS' if tag in names else 'FAIL'} {tag}")
            result["ok"] = all(checks.values()) and not missing
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL: {type(exc).__name__}: {exc}")
        finally:
            await client.close()

    try:
        await client.start(cfg.discord_token)
    except discord.LoginFailure:
        print("FAIL: Discord rejected the bot token")
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: Discord connection error: {type(exc).__name__}: {exc}")
        return 2
    return 0 if result["ok"] else 1

if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
