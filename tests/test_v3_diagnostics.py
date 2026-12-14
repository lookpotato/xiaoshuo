import tempfile
import unittest
from pathlib import Path

from novel_engine_v3.diagnostics import replay, report, run_stats


class DiagnosticsTests(unittest.TestCase):
    def test_interrupted_log_and_missing_review(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            (run / "stage_metrics.jsonl").write_text(
                '{"stage":"reader","seconds":1.25,"success":true}\n'
                '{"stage":"reader","seconds":2,"success":false}\n'
                '{"stage":"draft","seconds":NaN,"success":true}\n'
                '{"stage":')
            (run / "reader_review.before_repair.1.json").write_text('{"blocking":["x"]}')
            stats = run_stats(run)
            self.assertEqual(stats["attempts"], 1)
            self.assertIsNone(stats["blocking"])
            self.assertEqual(stats["stages"], [
                {"name": "reader", "calls": 2, "seconds": 3.25, "failed": 1}])

    def test_before_first_chapter(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(report(Path(directory), 1, None, None),
                             {"memory": [], "runs": [], "lessons": [], "lesson_count": 0})

    def test_replay_prefers_snapshot_to_model_output(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            (run / "reader_review.before_repair.1.json").write_text('{"blocking":[{"quote":"line"}]}')
            (run / "deep_edit.result.md").write_text("# First\n" + "x" * 950)
            self.assertEqual(replay(run), (1, 0))
            (run / "candidate.before_repair.1.md").write_text("# First\nline" + "x" * 950)
            self.assertEqual(replay(run), (1, 1))
