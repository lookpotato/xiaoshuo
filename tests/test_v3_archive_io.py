import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from novel_engine_v3 import V3ValidationError, archive_io
from novel_v3 import archive_chapter


class ArchiveIOTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.p, self.run = root / "book", root / "run"
        self.run.mkdir()
        self.plan = self.p / "chapter_plans/0003.json"
        self.plan.parent.mkdir(parents=True)
        self.plan.write_text("future")
        self.state = self.p / "chapter_state.json"
        self.state.write_text('{"last_completed_chapter":1,"next_chapter_number":2}')
        (self.run / "candidate.md").write_text("# 信封\n\n她收好那张照片。", encoding="utf8")
        (self.run / "approved_overview.md").write_text("yes")
        (self.run / "state_delta.json").write_text(json.dumps({"handoff_facts": [
            {"status": "completed", "quote": "她收好那张照片。", "fact": "照片已收好"}]}))

    def test_lock_releases_after_failure(self):
        with archive_io.archive_lock(self.p):
            with self.assertRaisesRegex(V3ValidationError, "其他归档"):
                archive_chapter(self.run, self.p, 2)
        self.assertTrue(archive_chapter(self.run, self.p, 2).is_file())

    def test_state_failure_reverts_review_timeline_and_future_materials(self):
        clock = self.p / "timeline_state.json"
        clock.write_text('{"last_chapter":1}')
        (self.run / "manifest.json").write_text("{}")
        (self.run / "reader_review.json").write_text('{"blocking":[]}')
        original = (self.run / "state_delta.json").read_bytes()
        continuity = self.run / "continuity_review.json"
        continuity.write_bytes(original)
        review = self.p / "chapter_reviews/0002.json"
        review.parent.mkdir()
        review.write_text("old")
        real = archive_io.replace_bytes

        def fail_state(path, content):
            if path == self.state:
                raise OSError("disk")
            real(path, content)

        with patch("novel_v3.validate_unified_run", return_value={"last_chapter": 2}), \
             patch.object(archive_io, "replace_bytes", side_effect=fail_state):
            with self.assertRaisesRegex(OSError, "disk"):
                archive_chapter(self.run, self.p, 2)
        self.assertEqual(self.plan.read_text(), "future")
        self.assertEqual(review.read_text(), "old")
        self.assertEqual(continuity.read_bytes(), original)
        self.assertEqual(json.loads(clock.read_text())["last_chapter"], 1)
        self.assertEqual(json.loads(self.state.read_text())["next_chapter_number"], 2)
        self.assertFalse(list((self.p / "chapters").glob("*.md")))
        self.assertFalse(list((self.p / "drafts").glob("*.md")))

    def test_stale_state_is_rejected_before_install(self):
        self.state.write_text('{"last_completed_chapter":2,"next_chapter_number":3}')
        with self.assertRaisesRegex(V3ValidationError, "进度"):
            archive_chapter(self.run, self.p, 2)
        self.assertTrue(self.plan.exists())
        self.assertFalse((self.p / "chapters").exists())

    def test_conflicting_manual_creation_is_untouched(self):
        with self.assertRaises(FileExistsError):
            archive_io.install([(self.plan, None, b"new")], [])
        self.assertEqual(self.plan.read_text(), "future")
