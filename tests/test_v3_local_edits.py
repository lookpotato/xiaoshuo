import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import novel_v3
from novel_engine_v3.local_edits import anchors, apply_edits


class LocalEditTests(unittest.TestCase):
    text = "# 电话\n\n唐曼把登记本递给他。\n\n“还是所有人都拦？”\n\n警员停了一下笔。\n\n铃声响起来了。"
    review = {"blocking": [{"quote": "还是所有人都拦？"}]}
    edits = [{"old": "还是所有人都拦？", "new": "他也得等？"}]

    def test_exact_replacement(self):
        result = apply_edits(self.text, self.review, json.dumps(self.edits))
        self.assertEqual(result, self.text.replace("还是所有人都拦？", "他也得等？"))
        self.assertFalse(anchors(self.text * 2, self.review))
        self.assertFalse(anchors(self.text, {"blocking": ["自由描述"]}))

    def test_rejects_out_of_scope(self):
        for edits in ([], [{"old": "电话", "new": "来电"}], [{"old": "警员", "new": "他"}],
                      self.edits * 2, [{"old": "还是所有人都拦？", "new": "# 新标题"}]):
            with self.assertRaises(novel_v3.V3ValidationError):
                apply_edits(self.text, self.review, json.dumps(edits))

    def test_all_issues_and_distinct_spans(self):
        other = {"old": "停了一下笔", "new": "抬起头"}
        review = {"blocking": self.review["blocking"] + [{"quote": other["old"]}]}
        with self.assertRaises(novel_v3.V3ValidationError):
            apply_edits(self.text, review, json.dumps(self.edits))
        result = apply_edits(self.text, review, json.dumps([other] + self.edits))
        self.assertIn("他也得等", result)
        self.assertIn("警员抬起头", result)

    def test_process_output_validated_before_write(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            candidate = run / "candidate.md"
            candidate.write_text(self.text, encoding="utf8")
            (run / "reader_review.json").write_text(json.dumps(self.review))
            prompt = run / "repair.1.md"
            prompt.write_text("test")
            output = run / "repair.1.edits.json"
            with patch("novel_v3.shutil.which", return_value="codex"), \
                 patch("novel_v3.novel_codex_model.exec_prefix", return_value=["codex"]), \
                 patch("novel_v3.subprocess.run") as process:
                process.return_value.returncode = 0
                output.write_text("invalid")
                with self.assertRaises(novel_v3.V3ValidationError):
                    novel_v3.execute(prompt, output, run, capture_candidate=True)
                self.assertEqual(candidate.read_text(encoding="utf8"), self.text)
                output.write_text(json.dumps(self.edits))
                novel_v3.execute(prompt, output, run, capture_candidate=True)
                self.assertIn("他也得等", candidate.read_text(encoding="utf8"))
                self.assertIn("read-only", process.call_args.args[0])
