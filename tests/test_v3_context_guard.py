import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import novel_v3
import overview_handoff_service as handoff
from novel_engine_v3 import AuthorEngine
from novel_engine_v3.context_guard import differences
from novel_reader_gate import narrative_sha256


class ContextTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        shutil.copy2(Path(__file__).resolve().parents[1] / "novel_pipeline.json", self.root)
        (self.root / "novel_engine_v3").mkdir()
        (self.root / "novel_engine_v3/system.json").write_text(json.dumps({
            "schema_version": 3, "books": {"book": {"project": "book", "title": "Sample"}}}))
        self.p = self.root / "book"
        (self.p / "chapters").mkdir(parents=True)
        (self.p / "chapter_plans").mkdir()
        self.text = self.p / "chapters/0001-abc.md"
        self.text.write_text("# 第 1 章 abc\n\n她决定去找原件。", encoding="utf8")
        (self.p / "chapter_state.json").write_text('{"next_chapter_number":2,"last_completed_chapter":1}')
        self.plan = self.p / "chapter_plans/0002.json"
        self.plan.write_text("{}")
        self.run_dir = AuthorEngine(self.root).prepare("book")
        handoff._write_meta(self.run_dir, {"status": "pending", "plan_revision": handoff._hash("{}")})
        (self.run_dir / "overview.md").write_text("previously saved")
        self.args = (self.root, self.p, 2, self.run_dir)

    def test_changed_prose_disables_expand_and_allows_new_overview(self):
        self.assertFalse(differences(*self.args))
        with self.assertRaisesRegex(ValueError, "已有接力"):
            handoff.validate_prepare(self.root, "book", 2)
        self.text.write_text("另一版正文", encoding="utf8")
        data = handoff.workspace(self.root, "book", 2)
        self.assertTrue(data["plan_stale"])
        self.assertIn("作品资料或近期正文", data["changed_inputs"])
        with self.assertRaisesRegex(ValueError, "写前依据"):
            handoff.validate_pending(self.root, "book", 2, "expand", data["revision"])
        handoff.validate_prepare(self.root, "book", 2)

    def test_future_draft_is_not_a_prior_event(self):
        (self.p / "chapters/0003-new.md").write_text("not yet")
        (self.p / "chapter_plans/0003.json").write_text("{}")
        self.assertFalse(differences(*self.args))
        (self.p / "story_threads.json").write_text(json.dumps({"chapters": {"1": {
            "chapter_number": 1, "narrative_sha256": narrative_sha256(self.text),
            "story_events": [{"thread": "原件", "kind": "伏笔", "people": [],
                              "status": "埋下", "change": "决定找原件", "quote": "她决定去找原件。"}]}}}))
        self.assertEqual(differences(*self.args), ["人物与伏笔"])

    def test_failed_director_preserves_prior_plan(self):
        def fail(*args):
            self.plan.write_text("invalid")
            raise RuntimeError("interrupted")
        with patch.object(novel_v3, "ROOT", self.root), patch.object(novel_v3, "execute", side_effect=fail):
            with self.assertRaises(RuntimeError):
                novel_v3.ensure_director_plan(self.run_dir, self.p, 2, force=True)
        self.assertEqual(self.plan.read_text(), "{}")
        self.assertEqual((self.run_dir / "failed_director_plan.json").read_text(), "invalid")
