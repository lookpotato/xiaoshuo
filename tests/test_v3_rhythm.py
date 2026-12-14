import json
import tempfile
import unittest
from pathlib import Path

from novel_engine_v3.rhythm import measures, planning_summary, report, repetitions, response
from novel_reader_gate import narrative_sha256


class RhythmTests(unittest.TestCase):
    def test_short_quotation_estimate(self):
        self.assertEqual(measures("甲乙：“丙丁。”")["quoted"], 50)
        self.assertEqual(measures("甲「乙」")["quoted"], 50)
        self.assertEqual(measures("…")["quoted"], 0)
        self.assertEqual(measures("一二\n\n三四五六")["median"], 3)

    def test_repeats_are_cross_chapter_and_coalesced(self):
        phrase = "她把钥匙放回口袋里"
        self.assertEqual(repetitions({1: phrase + phrase}), [])
        rows = repetitions({1: "早晨" + phrase, 8: "后来" + phrase})
        self.assertEqual([r["phrase"] for r in rows], [phrase])
        self.assertEqual(rows[0]["chapters"], [1, 8])

    def test_no_inference_from_unverified_excerpt(self):
        item = {"turn_quote": "她把钥匙放回口袋里", "mode": "抉择", "shift": "她决定留下"}
        self.assertIsNone(response(item, "没有引文", "编辑复盘"))
        self.assertIsNone(response({**item, "mode": {}}, item["turn_quote"], "编辑复盘"))

    def test_missing_and_edited_chapters_interrupt_runs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "chapters").mkdir()
            entries = {}
            for n in (1, 2, 3, 5):
                f = root / f"chapters/{n:04d}-测试.md"
                f.write_text(f"# 第 {n} 章 测试\n\n她把钥匙放回口袋里。", encoding="utf8")
                entries[n] = {"narrative_sha256": narrative_sha256(f), "mode": "等待",
                              "shift": "仍在门外", "turn_quote": "她把钥匙放回口袋里"}
            (root / "reading_notes.json").write_text(json.dumps(entries))
            data = report(root, 5)
            self.assertEqual(data["gaps"], [4])
            self.assertEqual(data["repeated_modes"], [{"start": 1, "end": 3, "mode": "等待"}])
            self.assertNotIn("第3章", planning_summary(root, 3))
            (root / "chapters/0002-测试.md").write_text("她把钥匙放回口袋里。她走了。", encoding="utf8")
            edited = report(root, 5)
            self.assertIsNone(edited["rows"][1]["reading"])
            self.assertFalse(edited["repeated_modes"])
