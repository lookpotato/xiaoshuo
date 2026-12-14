import json
import tempfile
import unittest
from pathlib import Path

from novel_engine_v3.lesson_review import chapter_source, decide, observations, paused_keys, summary
from novel_engine_v3.story_memory import relevant_lessons


class LessonReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.p = self.root / "novel"
        (self.p / "chapters").mkdir(parents=True)
        self.quote = "到了拐角我就看不见了。"
        self.file = self.p / "chapters/0001-来路.md"
        self.file.write_text("# 第 1 章 来路\n\n" + self.quote, encoding="utf-8")
        (self.p / "chapter_state.json").write_text('{"last_completed_chapter":1}')
        self.rule = dict(scope="book", book_id="book", principle="还原目击位置",
                         applies_when="不同位置导致视线有遮挡", tags=["拐角"])
        self.rules = self.p / "feedback_learning.json"
        self.rules.write_text(json.dumps({"rules": [self.rule]}))
        self.plan = {"immediate_goal": "重走拐角"}
        self.lessons = relevant_lessons(self.p, "book", self.plan)
        self.key = self.lessons[0]["key"]
        (self.root / "scene_lessons.json").write_text(json.dumps(self.lessons))
        self.digest = chapter_source(self.p, 1)["digest"]

    def change(self, action, version=0, **kwargs):
        payload = dict(key=self.key, action=action, revision=version, digest=self.digest,
                       chapter=1, quote=self.quote, rating="问题仍在")
        return decide(self.root, self.p, "book", {**payload, **kwargs})["items"][0]

    def test_revocation_and_scope(self):
        self.assertTrue(self.change("pause")["paused"])
        self.assertEqual(paused_keys(self.root, "other"), [])
        self.assertFalse(relevant_lessons(self.p, "book", self.plan,
                                         paused=paused_keys(self.root, "book")))
        with self.assertRaisesRegex(ValueError, "刷新"):
            self.change("resume")
        self.assertFalse(self.change("resume", 1)["paused"])
        self.assertEqual(len(relevant_lessons(self.p, "book", self.plan)), 1)

    def test_one_rating_per_chapter_per_version(self):
        row = self.change("rate")
        self.assertEqual(row["ratings"]["问题仍在"], 1)
        self.assertEqual(row["recommended"], 0)
        row = self.change("rate", 1, rating="有帮助")
        self.assertEqual(sum(row["ratings"].values()), 1)
        self.assertEqual(row["ratings"]["有帮助"], 1)
        row = self.change("clear", 2)
        self.assertEqual(row["records"], [])

    def test_stale_text_and_changed_rule(self):
        with self.assertRaises(ValueError):
            self.change("rate", quote="不属于这篇文章的句子。")
        self.change("rate")
        self.file.write_text(self.quote + "新稿", encoding="utf8")
        self.assertFalse(summary(self.root, self.p, "book")["items"][0]["records"])
        with self.assertRaisesRegex(ValueError, "正文已修改"):
            self.change("rate", 1)
        self.rules.write_text(json.dumps({"rules": [dict(self.rule, avoid="不在场时")] }))
        with self.assertRaisesRegex(ValueError, "经验已变化"):
            self.change("pause", 1)

    def test_model_citation_is_not_human_rating(self):
        valid = {"slot": 1, "quote": self.quote, "reason": "说明了证词边界", "finding": "可见落实"}
        for entries in ([], [valid, valid], [dict(valid, quote="全文没有出现过的句子")],
                        [dict(valid, slot=True)]):
            trial = observations(self.root, {"lesson_review": entries}, self.quote)
            self.assertEqual(trial, [{"key": self.key, "slot": 1}])
        actual = observations(self.root, {"lesson_review": [valid]}, self.quote)
        (self.p / "chapter_reviews").mkdir()
        review = dict(chapter_number=1, narrative_sha256=self.digest, lesson_observations=actual)
        (self.p / "chapter_reviews/0001.json").write_text(json.dumps(review))
        row = summary(self.root, self.p, "book")["items"][0]
        self.assertEqual((row["recommended"], row["cited"]), (1, 1))
        self.assertEqual(sum(row["ratings"].values()), 0)
        self.assertEqual(row["records"][0]["model"]["quote"], self.quote)
