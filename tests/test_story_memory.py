import json
import tempfile
import unittest
from pathlib import Path

from novel_engine_v3.story_memory import chapter_memory, planning_notes, relevant_lessons
from novel_reader_gate import narrative_sha256


class StoryMemoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "chapters").mkdir()
        (self.root / "chapter_reviews").mkdir()
        self.chapter = self.root / "chapters/0001-first.md"
        self.chapter.write_text("# 第 1 章 电话\n\n电话没通。\n---\n## Metadata\n秘密", encoding="utf8")
        data = {"chapter_number": 1, "narrative_sha256": narrative_sha256(self.chapter),
                "continuity": {"handoff_facts": [
                    {"status": "pending", "fact": "找人", "quote": "电话没通。"},
                    {"status": "completed", "fact": "找到人了", "quote": "秘密"}]}}
        (self.root / "chapter_reviews/0001.json").write_text(json.dumps(data))

    def test_planning_uses_only_prior_body(self):
        self.assertEqual(planning_notes(self.root, 1), "")
        notes = planning_notes(self.root, 2)
        self.assertIn("待核 找人", notes)
        self.assertNotIn("找到人了", notes)
        self.assertNotIn("秘密", notes)
        self.assertIn("曾待办", planning_notes(self.root, 3))

    def test_modified_chapter(self):
        self.chapter.write_text("# 第 1 章 电话\n\n电话没通。再试。", encoding="utf8")
        result = chapter_memory(self.root, 1)
        self.assertFalse(result["facts"])
        self.assertIn("隔离", result["warning"])
        self.assertIn("再试", result["ending"])

    def test_ambiguous_chapter(self):
        (self.root / "chapters/0001-other.md").write_text("other")
        self.assertFalse(chapter_memory(self.root, 1)["ending"])

    def test_lesson_scope_match_and_deduplication(self):
        rule = {"scope": "book", "book_id": "one", "principle": "核实位置",
                "tags": ["断口"], "applies_when": "辨认旧梯", "avoid": "不替人物下结论"}
        rules = [rule, rule, {**rule, "book_id": "other", "principle": "他书"},
                 {**rule, "scope": "author", "principle": "作者通用"}]
        (self.root / "feedback_learning.json").write_text(json.dumps({"rules": rules}))
        self.assertFalse(relevant_lessons(self.root, "one", {"central_choice": "开门"}))
        found = relevant_lessons(self.root, "one", {"immediate_goal": "查看断口"})
        self.assertEqual([row["principle"] for row in found], ["核实位置"])
        self.assertEqual(found[0]["avoid"], rule["avoid"])
