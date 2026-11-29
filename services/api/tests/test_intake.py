import threading
import unittest

from pixel_agency import db
from pixel_agency.repository import Repository
from tests.helpers import DbTestCase, T0, T1, T2, mk_att, mk_reply, mk_report


class MigrationTests(DbTestCase):
    def test_migrate_is_idempotent(self):
        self.assertEqual(db.migrate(self.path), [])

    def test_duplicate_platform_migration_names_are_safe(self):
        # Simulate an older install where only the alternate migration name was recorded.
        from pixel_agency.db import connect
        conn = connect(self.path)
        try:
            conn.execute("DELETE FROM schema_migrations WHERE version = '0003_intake_platform_tags'")
            conn.execute("INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                         ('0003_platform_tags', '2026-01-01T00:00:00+00:00'))
        finally:
            conn.close()
        self.assertEqual(db.migrate(self.path), ['0003_intake_platform_tags'])
        conn = connect(self.path)
        try:
            columns = [row['name'] for row in conn.execute('PRAGMA table_info(bug_reports)')]
            self.assertEqual(columns.count('platform_tags'), 1)
        finally:
            conn.close()
        conn = db.connect(self.path)
        try:
            names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            conn.close()
        self.assertTrue({"bug_reports", "report_replies", "report_attachments", "report_activities"} <= names)


class ReportIntakeTests(DbTestCase):
    def test_creates_report_with_unique_code_and_activity(self):
        a = self.svc.ingest_report(mk_report("100", attachments=[mk_att()]))
        b = self.svc.ingest_report(mk_report("200", title="Other"))
        self.assertTrue(a.created and b.created)
        da, db_ = self.repo.get_report_detail(a.report_id), self.repo.get_report_detail(b.report_id)
        self.assertNotEqual(da["report_code"], db_["report_code"])
        self.assertRegex(da["report_code"], r"^BUG-\d{6}$")
        self.assertEqual(da["reporter_name"], "Alice")
        self.assertEqual(da["created_at"], T0)
        self.assertEqual(len(da["attachments"]), 1)
        self.assertEqual(self.activity_types(a.report_id), ["report_created"])
        self.assertEqual(len(a.new_attachment_ids), 1)

    def test_duplicate_message_is_not_processed_twice(self):
        first = self.svc.ingest_report(mk_report("100"))
        again = self.svc.ingest_report(mk_report("100"))
        self.assertTrue(first.created)
        self.assertFalse(again.created)
        self.assertFalse(again.touched)
        self.assertEqual(len(self.repo.list_reports()), 1)
        self.assertEqual(self.activity_types(first.report_id), ["report_created"])
        self.assertEqual([e for e, _ in self.seen].count("report.created"), 1)

    def test_concurrent_duplicates_create_one_report(self):
        results = []
        def worker():
            results.append(self.svc.ingest_report(mk_report("100")))
        threads = [threading.Thread(target=worker) for _ in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sum(r.created for r in results), 1)
        self.assertEqual(len(self.repo.list_reports()), 1)

    def test_survives_restart(self):
        rid = self.svc.ingest_report(mk_report("100")).report_id
        self.svc.ingest_reply(mk_reply("101"))
        fresh = Repository(self.path)            # new process, same database
        self.assertEqual(fresh.get_report_detail(rid)["reply_count"], 1)
        self.assertFalse(self.svc.ingest_report(mk_report("100")).created)

    def test_starter_loaded_after_metadata_only_report(self):
        meta = mk_report("100", description="", starter_complete=False)
        rid = self.svc.ingest_report(meta).report_id
        self.assertEqual(self.repo.get_report_detail(rid)["description"], "")
        res = self.svc.ingest_report(mk_report("100", description="Full text", attachments=[mk_att()]))
        self.assertIn("starter_loaded", res.changed)
        d = self.repo.get_report_detail(rid)
        self.assertEqual(d["description"], "Full text")
        self.assertEqual(len(d["attachments"]), 1)
        self.assertEqual(self.activity_types(rid), ["report_created"])      # silent fill-in, not an "edit"

    def test_metadata_only_input_never_overwrites_real_text(self):
        rid = self.svc.ingest_report(mk_report("100")).report_id
        self.svc.ingest_report(mk_report("100", description="", starter_complete=False))
        self.assertEqual(self.repo.get_report_detail(rid)["description"], "It crashes")

    def test_text_channel_report_gets_thread_linked_later(self):
        rid = self.svc.ingest_report(mk_report("100", thread_id=None, source_kind="channel_message")).report_id
        self.assertIsNone(self.repo.report_id_for_thread("100"))
        self.svc.link_thread("100", "100")
        self.assertEqual(self.repo.report_id_for_thread("100"), rid)
        self.assertTrue(self.svc.ingest_reply(mk_reply("101")).created)


class ReplyTests(DbTestCase):
    def setUp(self):
        super().setUp()
        self.rid = self.svc.ingest_report(mk_report("100")).report_id

    def test_reply_is_associated_with_the_right_report(self):
        other = self.svc.ingest_report(mk_report("200", thread_id="200")).report_id
        self.svc.ingest_reply(mk_reply("101", thread="100", content="for first"))
        self.svc.ingest_reply(mk_reply("201", thread="200", content="for second"))
        self.assertEqual([r["content"] for r in self.repo.get_report_detail(self.rid)["replies"]], ["for first"])
        self.assertEqual([r["content"] for r in self.repo.get_report_detail(other)["replies"]], ["for second"])

    def test_duplicate_reply_ignored_and_reply_without_report_skipped(self):
        self.assertTrue(self.svc.ingest_reply(mk_reply("101")).created)
        self.assertFalse(self.svc.ingest_reply(mk_reply("101")).created)
        self.assertEqual(self.repo.get_report_detail(self.rid)["reply_count"], 1)
        self.assertEqual(self.svc.ingest_reply(mk_reply("300", thread="999")).skipped, "no_report")

    def test_starter_message_is_never_stored_as_a_reply(self):
        self.assertEqual(self.svc.ingest_reply(mk_reply("100", thread="100")).skipped, "is_report_message")

    def test_replies_keep_attachments_and_activity_order(self):
        res = self.svc.ingest_reply(mk_reply("101", attachments=[mk_att("r1", "log.txt", "https://cdn.discordapp.com/l.txt")]))
        d = self.repo.get_report_detail(self.rid)
        self.assertEqual(d["replies"][0]["attachments"][0]["filename"], "log.txt")
        self.assertEqual(d["attachments"], [])                       # not mixed into the report's own
        self.assertEqual(self.activity_types(self.rid), ["report_created", "reply_added"])
        self.assertEqual(d["last_activity_at"], T1)
        self.assertEqual(len(res.new_attachment_ids), 1)

    def test_bot_author_flag_is_stored(self):
        self.svc.ingest_reply(mk_reply("101", author_is_bot=True))
        self.assertTrue(self.repo.get_report_detail(self.rid)["replies"][0]["author_is_bot"])


class EditDeleteTests(DbTestCase):
    def setUp(self):
        super().setUp()
        self.rid = self.svc.ingest_report(mk_report("100", attachments=[mk_att("a1")])).report_id
        self.svc.ingest_reply(mk_reply("101", content="v1"))

    def test_reply_edit_logs_before_and_after_once(self):
        r1 = self.svc.handle_edit("101", "v2", None, T2)
        r2 = self.svc.handle_edit("101", "v2", None, T2)           # replayed event
        self.assertEqual(r1.changed, ["content"])
        self.assertFalse(r2.touched)
        d = self.repo.get_report_detail(self.rid)
        self.assertEqual(d["replies"][0]["content"], "v2")
        self.assertEqual(d["replies"][0]["edited_at"], T2)
        edit = next(a for a in d["activities"] if a["type"] == "reply_edited")
        self.assertEqual((edit["details"]["before"], edit["details"]["after"]), ("v1", "v2"))
        self.assertEqual(self.activity_types(self.rid).count("reply_edited"), 1)

    def test_report_edit(self):
        res = self.svc.handle_edit("100", "It crashes on iOS only", None, T2)
        self.assertEqual(res.changed, ["description"])
        self.assertEqual(self.repo.get_report_detail(self.rid)["description"], "It crashes on iOS only")
        self.assertIn("report_edited", self.activity_types(self.rid))

    def test_embed_only_edit_changes_nothing(self):
        self.assertFalse(self.svc.handle_edit("101", None, None, T2).touched)
        self.assertEqual(self.activity_types(self.rid), ["report_created", "reply_added"])

    def test_edit_of_untracked_message_is_ignored(self):
        self.assertEqual(self.svc.handle_edit("555", "x", None, T2).skipped, "unknown_message")

    def test_attachment_added_and_removed_by_edit(self):
        self.svc.handle_edit("100", None, [mk_att("a1"), mk_att("a2", "two.png", "https://cdn.discordapp.com/2.png")], T1)
        d = self.repo.get_report_detail(self.rid)
        self.assertEqual(sorted(a["filename"] for a in d["attachments"]), ["shot.png", "two.png"])
        self.svc.handle_edit("100", None, [mk_att("a2", "two.png", "https://cdn.discordapp.com/2.png")], T2)
        d = self.repo.get_report_detail(self.rid)
        self.assertEqual([a["filename"] for a in d["attachments"]], ["two.png"])
        self.assertEqual([a["filename"] for a in d["removed_attachments"]], ["shot.png"])
        types = self.activity_types(self.rid)
        self.assertIn("attachment_added", types)
        self.assertIn("attachment_removed", types)
        self.assertIn(("attachment.removed"), [e for e, _ in self.seen])

    def test_reply_deleted_is_soft_and_idempotent(self):
        self.svc.ingest_reply(mk_reply("102", attachments=[mk_att("r1", "x.png", "https://cdn.discordapp.com/x.png")]))
        r1 = self.svc.handle_message_delete("102")
        r2 = self.svc.handle_message_delete("102")
        self.assertEqual(r1.changed, ["reply_deleted"])
        self.assertEqual(r2.skipped, "already_deleted")
        d = self.repo.get_report_detail(self.rid)
        deleted = next(r for r in d["replies"] if r["discord_message_id"] == "102")
        self.assertTrue(deleted["is_deleted"])
        self.assertEqual(deleted["attachments"][0]["status"], "removed")
        self.assertEqual(d["reply_count"], 1)
        self.assertEqual(self.activity_types(self.rid).count("reply_deleted"), 1)

    def test_report_deleted_by_message_or_thread(self):
        self.svc.handle_message_delete("100")
        self.assertTrue(self.repo.get_report_detail(self.rid)["is_deleted"])
        self.assertIn("report_deleted", self.activity_types(self.rid))
        rid2 = self.svc.ingest_report(mk_report("200", thread_id="200")).report_id
        self.svc.handle_thread_delete("200")
        self.assertTrue(self.repo.get_report_detail(rid2)["is_deleted"])
        self.assertEqual(self.svc.handle_thread_delete("200").skipped, "already_deleted")
        self.assertEqual(len(self.repo.list_reports(include_deleted=False)), 0)
        self.assertEqual(len(self.repo.list_reports()), 2)

    def test_deleted_text_channel_thread_keeps_report(self):
        rid = self.svc.ingest_report(mk_report("300", thread_id="300", source_kind="channel_message")).report_id
        self.svc.ingest_reply(mk_reply("301", thread="300"))
        self.svc.handle_thread_delete("300")
        d = self.repo.get_report_detail(rid)
        self.assertFalse(d["is_deleted"])
        self.assertTrue(d["replies"][0]["is_deleted"])

    def test_title_rename(self):
        res = self.svc.handle_thread_rename("100", "Login crash (iOS)", T2)
        self.assertEqual(res.changed, ["title"])
        self.assertEqual(self.repo.get_report_detail(self.rid)["title"], "Login crash (iOS)")
        self.assertFalse(self.svc.handle_thread_rename("100", "Login crash (iOS)", T2).touched)


class BackfillTests(DbTestCase):
    def test_backfill_is_idempotent_and_picks_up_offline_changes(self):
        rid = self.svc.ingest_report(mk_report("100")).report_id
        self.svc.ingest_reply(mk_reply("101", content="old"))
        self.svc.ingest_reply(mk_reply("102", content="will be deleted"))
        # bot was offline: 101 edited, 102 deleted, 103 added, report edited
        self.svc.ingest_report(mk_report("100", description="It crashes (edited)", edited_at=T2))
        self.svc.ingest_reply(mk_reply("101", content="new", edited_at=T2))
        self.svc.ingest_reply(mk_reply("103", content="late reply"))
        self.svc.reconcile_thread("100", {"100", "101", "103"})
        for _ in range(2):                                               # replaying changes nothing
            self.svc.ingest_report(mk_report("100", description="It crashes (edited)", edited_at=T2))
            self.svc.ingest_reply(mk_reply("101", content="new", edited_at=T2))
            self.svc.reconcile_thread("100", {"100", "101", "103"})
        d = self.repo.get_report_detail(rid)
        by_id = {r["discord_message_id"]: r for r in d["replies"]}
        self.assertEqual(by_id["101"]["content"], "new")
        self.assertTrue(by_id["102"]["is_deleted"])
        self.assertEqual(by_id["103"]["content"], "late reply")
        types = self.activity_types(rid)
        self.assertEqual((types.count("report_edited"), types.count("reply_edited"), types.count("reply_deleted")), (1, 1, 1))


class MissingAttachmentTests(DbTestCase):
    def test_attachment_without_url_is_kept_as_missing(self):
        from pixel_agency.models import AttachmentInput
        res = self.svc.ingest_report(mk_report("100", attachments=[AttachmentInput(discord_id="x1", filename="gone.png")]))
        a = self.repo.get_report_detail(res.report_id)["attachments"][0]
        self.assertEqual((a["status"], a["download_status"]), ("missing", "skipped"))
        self.assertEqual(res.new_attachment_ids, [])
        # when Discord later provides the URL it becomes available
        self.svc.handle_edit("100", None, [mk_att("x1", "gone.png")], T2)
        self.assertEqual(self.repo.get_report_detail(res.report_id)["attachments"][0]["status"], "available")


class EventTests(DbTestCase):
    def test_events_are_published_after_commit_and_bad_subscriber_is_isolated(self):
        def boom(name, payload):
            raise RuntimeError("subscriber bug")
        self.bus.subscribe("report.created", boom)
        with self.assertLogs("pixel_agency.events", level="ERROR"):
            res = self.svc.ingest_report(mk_report("100"))
        self.assertTrue(res.created)                                    # intake unaffected
        self.assertEqual([e for e, _ in self.seen], ["report.created"])
        self.svc.ingest_reply(mk_reply("101"))
        self.assertIn("reply.created", [e for e, _ in self.seen])


if __name__ == "__main__":
    unittest.main()
