import json
import shutil
import tempfile
import unittest
from pathlib import Path

from novel_engine_v3 import AuthorEngine
from novel_engine_v3.story_memory import speaker_revision_chapters


class SpeakerRevisionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "novel_engine_v3").mkdir()
        for name in ("novel_engine_v3/system.json", "novel_pipeline.json"):
            shutil.copy2(Path(__file__).resolve().parents[1] / name, root / name)
        self.engine = AuthorEngine(root)
        self.project, _ = self.engine.book("night-floor")
        (self.project / "chapters").mkdir(parents=True)

    def record(self, n, name="a", status="ready", scope="偏好", problem="读者要猜谁在问"):
        path = self.project / "author_revisions" / f"{n:04d}" / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        note = dict(scope=scope, problem=problem, evidence="她把伞收好。")
        path.write_text(json.dumps(dict(chapter=n, status=status, note=note)), encoding="utf8")
        body = self.project / "chapters" / f"{n:04d}-雨.md"
        body.write_text(note["evidence"], encoding="utf8")
        return body

    def test_only_distinct_recent_prior_chapters(self):
        for n in (1, 2, 12, 13):
            self.record(n)
        self.record(2, "b")
        self.assertEqual(speaker_revision_chapters(self.project, 12), [2])
        run = self.engine.prepare("night-floor", 12)
        self.assertNotIn("对白归属不清", (run / "draft.md").read_text(encoding="utf8"))

    def test_ignore_unverified_or_unrelated_edits(self):
        self.record(1, status="failed")
        self.record(2, scope="单次")
        self.record(3, problem="说话人反复交代流程")
        self.record(4).write_text("已改\n---\n## Metadata\n她把伞收好。", encoding="utf8")
        self.record(5).with_name("0005-副本.md").touch()
        self.assertEqual(speaker_revision_chapters(self.project, 6), [])

    def test_new_run_uses_verified_notes_without_exposing_them(self):
        self.record(29)
        body = self.record(31, scope="本书", problem="说话人不明，私有改稿备注")
        run = self.engine.prepare("night-floor", 33)
        for stage in ("draft", "deep_edit", "reader"):
            prompt = (run / f"{stage}.md").read_text(encoding="utf8")
            self.assertNotIn("私有改稿备注", prompt)
            if stage == "reader":
                self.assertIn("发生歧义的原句", prompt)
                self.assertNotIn("第29、31章", prompt)
            else:
                self.assertIn("第29、31章曾因对白归属不清改稿", prompt)
        body.write_text("已经换稿。", encoding="utf8")
        self.assertEqual(speaker_revision_chapters(self.project, 33), [29])
