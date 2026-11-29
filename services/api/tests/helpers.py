import os
import tempfile
import unittest

from pixel_agency import db
from pixel_agency.events import EventBus
from pixel_agency.intake import IntakeService
from pixel_agency.models import AttachmentInput, ReplyInput, ReportInput
from pixel_agency.repository import Repository

T0 = "2026-11-29T01:00:00.000+00:00"
T1 = "2026-11-29T01:05:00.000+00:00"
T2 = "2026-11-29T01:10:00.000+00:00"


def mk_att(i="a1", name="shot.png", url="https://cdn.discordapp.com/attachments/1/2/shot.png"):
    return AttachmentInput(discord_id=i, filename=name, url=url, content_type="image/png", size=10)


def mk_report(mid="100", **kw):
    kw.setdefault("thread_id", mid)
    return ReportInput(message_id=mid, channel_id="9", guild_id="1", author_id="u1", author_name="Alice",
                       title=kw.pop("title", "Crash on login"), description=kw.pop("description", "It crashes"),
                       created_at=kw.pop("created_at", T0), **kw)


def mk_reply(mid, thread="100", content="me too", **kw):
    return ReplyInput(message_id=mid, thread_id=thread, author_id=kw.pop("author_id", "u2"),
                      author_name=kw.pop("author_name", "Bob"), content=content,
                      created_at=kw.pop("created_at", T1), **kw)


class DbTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "test.sqlite3")
        db.migrate(self.path)
        self.repo = Repository(self.path)
        self.bus = EventBus()
        self.seen: list[tuple[str, dict]] = []
        self.bus.subscribe("*", lambda name, payload: self.seen.append((name, payload)))
        self.svc = IntakeService(self.repo, self.bus)

    def activity_types(self, report_id):
        return [a["type"] for a in reversed(self.repo.get_report_detail(report_id)["activities"])]
