import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from novel_engine_v3.threads import check_events, current, timeline, brief, library, cast_memory
from novel_reader_gate import narrative_sha256
from novel_v3 import V3ValidationError, archive_chapter


class ThreadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)
        (self.p / "chapters").mkdir()
        (self.p / "chapter_reviews").mkdir()
        self.event = dict(thread="原片", status="埋下", kind="认知", people=["阿兰"],
                          change="她不知道年份。", quote="拍摄年份记不准了。")
        self.body = "拍摄年份记不准了。她合上信封。"
        self.add(1, "埋下")
        self.add(9, "推进")
        self.add(20, "兑现")
        self.add(21, "重开")

    def add(self, n, status):
        f = self.p / f"chapters/{n:04d}-abc.md"
        f.write_text(f"# 第 {n} 章 abc\n\n{self.body}", encoding="utf8")
        entry = dict(chapter_number=n, narrative_sha256=narrative_sha256(f),
                     story_events=[dict(self.event, status=status)])
        (self.p / f"chapter_reviews/{n:04d}.json").write_text(json.dumps(entry))

    def test_no_future_leak_and_reopen(self):
        self.assertEqual(current(timeline(self.p, 1)), {})
        self.assertEqual(current(timeline(self.p, 20))["原片"]["chapter"], 9)
        self.assertNotIn("拍摄年份", brief(timeline(self.p, 21), 21))
        self.assertIn("拍摄年份", brief(timeline(self.p, 22), 22))

    def test_cast_memory_distinguishes_involvement_from_later_outcome(self):
        plan = {"character_drives": [{"name": "弟弟"}, {"name": "阿兰（姐姐）"}]}
        data = timeline(self.p, 22)
        data["arcs"][0][2].update(people=["弟弟"], change="弟弟已核实年份")
        data["arcs"][0][3]["change"] = "未来的变化"
        text = cast_memory(data, plan, 21)
        self.assertIn("第9章涉及阿兰", text)
        self.assertIn("不能自动算作阿兰已知", text)
        self.assertIn("弟弟已核实年份", text)
        self.assertNotIn("未来的变化", text)
        self.assertNotIn("原片", cast_memory(data, {}, 21))
        self.assertIn("近期已兑现", brief(timeline(self.p, 21), 21))
        self.assertNotIn("近期已兑现", brief(timeline(self.p, 22), 22))

    def test_cast_memory_limits_and_deduplicates_threads(self):
        plan = {"character_drives": [{"name": "阿兰"}, {"name": "弟弟"}]}
        arcs = [[dict(self.event, chapter=i, thread=f"旧事{i}")] for i in range(1, 11)]
        arcs.append([dict(self.event, chapter=1, thread="另一条线", people=["弟弟"])])
        arcs.append([dict(self.event, chapter=12, thread="共同", people=["弟弟", "阿兰"])])
        text = cast_memory({"arcs": arcs}, plan, 13)
        self.assertEqual(text.count("《共同》"), 1)
        self.assertIn("另一条线", text)
        self.assertNotIn("《旧事1》", text)

    def test_stale_first_event_invalidates_orphan_updates(self):
        (self.p / "chapters/0001-abc.md").write_text(self.body + "修改", encoding="utf8")
        index = timeline(self.p, 22)
        self.assertEqual(current(index), {})
        self.assertEqual(len(index["warnings"]), 4)

    def test_citations_and_transitions(self):
        for change in (dict(quote="其他章节才有的句子。"), dict(people="匿名"),
                       dict(status="重开"), dict(status="兑现"), dict(thread=" ")):
            with self.assertRaises(ValueError):
                check_events([{**self.event, **change}], self.body, {})
        with self.assertRaises(ValueError):
            check_events([self.event] * 2, self.body, {})
        with self.assertRaises(ValueError):
            check_events([dict(self.event, status="推进")], self.body, current(timeline(self.p, 21)))

    def test_bad_citation_fails_before_writing(self):
        run = self.p / "run"
        run.mkdir()
        (run / "manifest.json").write_text('{"story_events_version":1}')
        (run / "candidate.md").write_text("# 标题\n\n未写到照片的章节。", encoding="utf8")
        (run / "continuity_review.json").write_text(json.dumps(
            {"story_events": [dict(self.event, status="推进")]}))
        with patch("novel_v3.validate_unified_run", return_value=None):
            with self.assertRaisesRegex(V3ValidationError, "引文"):
                archive_chapter(run, self.p, 22)
        self.assertFalse(list((self.p / "chapters").glob("0022-*")))
        self.assertFalse((self.p / "chapter_state.json").exists())

    def test_library_cutoff_and_search(self):
        (self.p / "chapter_state.json").write_text('{"last_completed_chapter":21}')
        data = library(self.p, 9, "拍摄")
        self.assertEqual(data["linked"], 2)
        self.assertEqual(data["people"], ["阿兰"])
        self.assertEqual([m["chapter"] for m in data["matches"]], [9, 1])
        self.assertEqual(data["arcs"][0][-1]["status"], "推进")
        with self.assertRaises(ValueError):
            library(self.p, 22)
        with self.assertRaises(ValueError):
            library(self.p, 1, "x" * 65)

    def test_version_specific_citation_only_for_known_backfill(self):
        review = self.p / "chapter_reviews/0001.json"
        seed = json.loads(review.read_text())
        review.unlink()
        body = self.p / "chapters/0001-abc.md"
        body.write_text("她想不起拍摄年份。", encoding="utf8")
        other = dict(self.event, quote="她想不起拍摄年份。")
        seed["versions"] = {narrative_sha256(body): [other]}
        (self.p / "story_threads.json").write_text(json.dumps({"chapters": {"1": seed}}))
        self.assertEqual(current(timeline(self.p, 2))["原片"]["quote"], other["quote"])
        body.write_text("改过了。她想不起拍摄年份。", encoding="utf8")
        self.assertFalse(current(timeline(self.p, 2)))
        body.unlink()
        self.assertIn("缺少正文", timeline(self.p, 2)["warnings"][0])

    def test_missing_predecessor_does_not_hide_independent_thread(self):
        (self.p / "chapters/0001-abc.md").unlink()
        p = self.p / "chapter_reviews/0009.json"
        data = json.loads(p.read_text())
        data["story_events"].append(dict(self.event, thread="另一张照片"))
        p.write_text(json.dumps(data))
        index = timeline(self.p, 10)
        self.assertEqual(list(current(index)), ["另一张照片"])
        self.assertEqual(len(index["warnings"]), 1)
