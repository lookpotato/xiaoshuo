import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from novel_engine_v3.blind_read import prepare, vote, DIMENSIONS


class BlindReadingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.p = self.root / "book"
        (self.p / "chapters").mkdir(parents=True)
        (self.p / "chapter_state.json").write_text('{"last_completed_chapter":1}')
        self.file = self.p / "chapters/0001-title.md"
        self.file.write_text("# 第 1 章 标题\n\n" + "甲" * 1200, encoding="utf8")
        self.run = self.root / ".novel_runs_v3/test/0001-now"
        self.run.mkdir(parents=True)
        (self.run / "manifest.json").write_text(json.dumps({
            "book_id": "test", "chapter": 1, "project": str(self.p)}))
        (self.run / "deep_edit.result.md").write_text("# 标题\n\n" + "乙" * 1200, encoding="utf8")

    def payload(self):
        pair = prepare(self.root, self.p, "test", 1)
        self.assertNotIn("labels", pair)
        self.assertNotIn("历史深编稿", json.dumps(pair, ensure_ascii=False))
        return {**pair, "ratings": {d: "A" for d in DIMENSIONS}}

    def test_scores_are_bound_to_versions(self):
        before = self.file.read_bytes()
        packet = self.payload()
        result = vote(self.root, self.p, "test", packet)
        self.assertEqual(result["labels"]["A"], "历史深编稿" if packet["a"][0] == "乙" else "当前归档稿")
        self.assertEqual(result["total"], 1)
        with self.assertRaisesRegex(ValueError, "重复"):
            vote(self.root, self.p, "test", packet)
        self.assertEqual(self.file.read_bytes(), before)
        self.file.write_text("# 第 1 章 标题\n\n" + "丙" * 1200, encoding="utf8")
        with self.assertRaisesRegex(ValueError, "变化"):
            vote(self.root, self.p, "test", packet)
        self.assertEqual(vote(self.root, self.p, "test", self.payload())["total"], 1)

    def test_expired_ticket_and_missing_scores(self):
        packet = self.payload()
        with patch("novel_engine_v3.blind_read._KEY", b"other"), self.assertRaises(ValueError):
            vote(self.root, self.p, "test", packet)
        packet["ratings"] = {}
        with self.assertRaises(ValueError):
            vote(self.root, self.p, "test", packet)
        self.assertFalse((self.root / ".web_runtime").exists())

    def test_missing_or_duplicate_pair(self):
        (self.run / "deep_edit.result.md").write_text("# 标题\n\n" + "甲" * 1200, encoding="utf8")
        self.assertEqual(prepare(self.root, self.p, "test", 1)["options"], [])
        with self.assertRaises(ValueError):
            prepare(self.root, self.p, "test", 2)
