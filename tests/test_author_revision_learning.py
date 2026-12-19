import tempfile
import unittest
from pathlib import Path

import author_revision_learning as craft
from novel_engine_v3.story_memory import relevant_lessons


class LearningTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.run = self.root / "run"
        craft.write(self.run / "manifest.json", {"book_id": "book"})
        (self.root / "chapters").mkdir()
        self.bank = self.root / "author_craft.json"
        self.ids = []
        self.text = "她攥皱了取件单。"

    def execute(self, prompt, output, run, *, read_only):
        self.assertTrue(read_only)
        if prompt.name == "craft_review.md":
            craft.write(output, {"rules": [dict(sources=self.ids, principle="用手上动作表现紧张",
                applies_when="人物等待消息", avoid="不堆动作", tags=["等待消息"])]})
        else:
            craft.write(output, dict(problem="解释情绪", reason="留白", scope="偏好",
                principle="动作表现情绪", applies_when="等待", avoid="不机械套用", evidence=self.text))

    def edit(self, chapter, after=None):
        path = craft.begin(self.root, chapter, "v", "别解释", "她很紧张。")
        self.ids.append(path.stem)
        craft.capture(path, after or self.text)
        return craft.analyze(self.run, path, self.execute)

    def save(self, n, edits, final=None):
        text = final or self.text
        (self.root / "chapters" / f"{n:04d}-测试.md").write_text(text, encoding="utf8")
        return craft.consolidate(self.root, self.run, n, edits, text, self.execute)

    def test_failed_analysis_retries_and_removed_evidence_is_ignored(self):
        original = self.text
        self.text = "不存在的句子"
        edit = self.edit(1, original)
        self.assertEqual(edit["status"], "failed")
        self.text = original
        edits = [edit]
        self.assertEqual(self.save(1, edits)["accepted"], 1)
        edit = edits[0]
        self.assertEqual(edit["status"], "ready")
        self.assertEqual(self.save(1, [edit], "改回去了")["count"], 0)
        edit["note"]["scope"] = "单次"
        self.assertEqual(self.save(1, [edit])["count"], 0)

    def test_separate_quotes_must_all_be_verbatim(self):
        self.text = "她很紧张。\n她攥皱了取件单。"
        after = "她很紧张。\n\n门开了。\n她攥皱了取件单。"
        edit = self.edit(1, after)
        self.assertEqual(edit["note"]["evidence"], "她攥皱了取件单。")
        self.assertEqual(edit["note"]["scope"], "偏好")
        self.text += "\n不存在的句子。"
        self.assertEqual(self.edit(2, after)["status"], "failed")

    def test_ten_distinct_chapters_and_book_local_retrieval(self):
        for n in range(1, 10):
            self.assertEqual(self.save(n, [self.edit(n), self.edit(n)])["count"], n)
        self.assertFalse(self.bank.exists())
        batch = self.save(10, [self.edit(10)])
        self.assertEqual(batch["reviewed"], 10)
        self.assertEqual(batch["count"], 0)
        plan = {"scene_plan": "她在等待消息"}
        self.assertEqual(len(relevant_lessons(self.root, "book", plan)), 1)
        self.assertFalse(relevant_lessons(self.root, "other", plan))

    def test_bad_sources_do_not_consume_queue(self):
        for n in range(1, 10):
            self.save(n, [self.edit(n)])
        ids = self.ids
        self.ids = []
        with self.assertRaises(ValueError):
            self.save(10, [self.edit(10), self.edit(10)])
        self.assertFalse(self.bank.exists())
        self.ids += ids
        self.assertEqual(self.save(11, [])["reviewed"], 10)

    def test_old_chapter_manual_rewrite_invalidates_evidence(self):
        for n in range(1, 10):
            self.save(n, [self.edit(n)])
        (self.root / "chapters" / "0001-测试.md").write_text("新文", encoding="utf8")
        self.assertEqual(self.save(10, [self.edit(10)])["count"], 9)
        self.assertFalse(self.bank.exists())
