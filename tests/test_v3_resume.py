import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from novel_v3 import WORKFLOW, review_and_archive, V3ValidationError


class ResumeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run_dir = Path(temp.name)
        self.candidate = self.run_dir / "candidate.md"
        self.candidate.write_text("# A\n\n正文", encoding="utf8")
        self.review = self.run_dir / "reader_review.json"
        self.review.write_text('{"blocking":["B"]}')

    def run_review(self):
        return review_and_archive(self.run_dir, self.run_dir, 1)

    def test_resume_limit_and_revision(self):
        def execute(prompt, *args, **kwargs):
            if prompt.name == "reader.md":
                self.review.write_text('{"blocking":["B"]}')
        with patch("novel_v3.execute", side_effect=execute) as call:
            for expected in [6, 6, 12]:
                if expected == 12:
                    (self.run_dir / "approved_overview.md").write_text("new")
                with self.assertRaisesRegex(V3ValidationError, "3 次"):
                    self.run_review()
                self.assertEqual(call.call_count, expected)
            self.assertEqual((self.run_dir / "candidate.before_repair.1.md").read_bytes(),
                             self.candidate.read_bytes())

    def test_manual_edit_invalidates_review(self):
        self.review.write_text('{"blocking":[]}')
        with patch("novel_v3.archive_chapter") as archive, patch("novel_v3.execute") as call:
            self.run_review()
            self.candidate.write_text("# B\n\nnew")
            with self.assertRaisesRegex(V3ValidationError, "缺失"):
                self.run_review()
            call.assert_called_once()
            archive.assert_called_once()

    def test_change_during_read_cannot_pass(self):
        self.review.unlink()
        def execute(*args):
            self.review.write_text('{"blocking":[]}')
            self.candidate.write_text("# B\n\nnew")
        with patch("novel_v3.execute", side_effect=execute):
            with self.assertRaisesRegex(V3ValidationError, "期间"):
                self.run_review()

    def test_negative_verdict_without_blockers_cannot_pass(self):
        self.review.write_text('{"verdict":"revise","blocking":[]}')
        with self.assertRaisesRegex(V3ValidationError, "阻塞项"):
            self.run_review()

    def test_stale_continuity_is_not_reused(self):
        (self.run_dir / "manifest.json").write_text(json.dumps({"workflow": WORKFLOW}))
        old = self.run_dir / "continuity_review.json"
        old.write_text('{"blocking":[]}')
        def execute(prompt, *args):
            if prompt.name == "reader.md":
                self.review.write_text('{"blocking":[]}')
        with patch("novel_v3.execute", side_effect=execute), patch("novel_v3.archive_chapter") as archive:
            with self.assertRaisesRegex(V3ValidationError, "没有生成新报告"):
                self.run_review()
            archive.assert_not_called()
        self.assertFalse(old.exists())
        self.assertTrue(list(self.run_dir.glob("prior-continuity-*/continuity_review.json")))
