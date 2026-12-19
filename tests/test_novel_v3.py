from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from novel_v3 import accept_deep_edit, archive_chapter, ensure_director_plan, execute, normalize_plan_json, review_and_archive, validate_scene_seed
from novel_engine_v3 import V3ValidationError


class DeepEditAcceptanceTests(unittest.TestCase):
    def test_plan_json_literal_newlines_are_escaped(self):
        with tempfile.TemporaryDirectory() as directory:
            plan = Path(directory) / "0016.json"
            plan.write_text('{"scene_explanation":"第一段\n\n第二段"}', encoding="utf-8")
            self.assertTrue(normalize_plan_json(plan))
            self.assertEqual(json.loads(plan.read_text(encoding="utf-8"))["scene_explanation"], "第一段\n\n第二段")
            self.assertFalse(normalize_plan_json(plan))

    def test_valid_existing_plan_skips_expensive_director_call(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan = root / "0015.json"
            plan.write_text("{}", encoding="utf-8")
            with patch("novel_v3.plan_path", return_value=plan), \
                 patch("novel_v3.validate_director"), \
                 patch("novel_v3.execute") as run_model:
                ensure_director_plan(root, root, 15)
            run_model.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Codex desktop CLI fallback is Windows-only")
    def test_execute_finds_desktop_cli_when_path_is_stale(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cli = root / "OpenAI" / "Codex" / "bin" / "current" / "codex.exe"
            cli.parent.mkdir(parents=True)
            cli.touch()
            prompt = root / "prompt.md"
            prompt.write_text("Write a chapter.", encoding="utf-8")
            with patch("novel_v3.shutil.which", return_value=None), \
                    patch.dict("novel_v3.os.environ", {"LOCALAPPDATA": str(root)}), \
                    patch("novel_v3.subprocess.run") as run:
                run.return_value.returncode = 0
                execute(prompt, root / "output.md", root)
            self.assertEqual(run.call_args.args[0][0], str(cli))
            command = run.call_args.args[0]
            self.assertEqual(command[command.index("--model") + 1], "gpt-6.3-astra")
            self.assertIn('model_reasoning_effort="medium"', command)

    def test_usage_limit_shows_reset_time(self):
        with tempfile.TemporaryDirectory() as directory, patch("novel_v3.shutil.which", return_value="codex"), \
                patch("novel_v3.subprocess.run") as process, patch("novel_v3.sys.stderr"):
            root = Path(directory)
            prompt = root / "scene_seed.overview.md"
            prompt.write_text("test", encoding="utf8")
            process.return_value.returncode = 1
            process.return_value.stderr = "ERROR: You’ve hit your usage limit. Please try again at 3:43 PM."
            with self.assertRaisesRegex(V3ValidationError, "额度.*3:43 PM"):
                execute(prompt, root / "output.md", root)

    def test_scene_seed_must_be_prose_before_expansion(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            (run / "scene_seed.md").write_text("- 目标：开门", encoding="utf-8")
            with self.assertRaises(V3ValidationError):
                validate_scene_seed(run)
            (run / "scene_seed.md").write_text("他推开门，先看见灯。" * 40, encoding="utf-8")
            validate_scene_seed(run)

    def test_complete_revision_replaces_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            candidate = run / "candidate.md"
            output = run / "deep_edit.result.md"
            candidate.write_text("# 原标题\n\n" + "原文" * 100, encoding="utf-8")
            output.write_text("# 新标题\n\n" + "修改后的正文" * 90, encoding="utf-8")
            accept_deep_edit(run, output)
            self.assertTrue(candidate.read_text(encoding="utf-8").startswith("# 新标题"))

    def test_incomplete_revision_keeps_original(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            candidate = run / "candidate.md"
            output = run / "deep_edit.result.md"
            original = "# 原标题\n\n" + "原文" * 100
            candidate.write_text(original, encoding="utf-8")
            output.write_text("已完成修改。", encoding="utf-8")
            with self.assertRaises(V3ValidationError):
                accept_deep_edit(run, output)
            self.assertEqual(candidate.read_text(encoding="utf-8"), original)

    def test_archive_removes_model_supplied_chapter_number_and_keeps_hook(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / "run"
            project = root / "book"
            run.mkdir()
            project.mkdir()
            (run / "candidate.md").write_text("# 第二章 不要替她播放\n\n正文。", encoding="utf-8")
            (run / "state_delta.json").write_text('{"next_hook":"查借阅记录","unresolved":["声音来源"]}', encoding="utf-8")
            (project / "chapter_state.json").write_text('{"last_completed_chapter":1,"next_chapter_number":2}', encoding="utf-8")
            archived = archive_chapter(run, project, 2)
            self.assertEqual(archived.name, "0002-不要替她播放.md")
            self.assertTrue(archived.read_text(encoding="utf-8").startswith("# 第 2 章 不要替她播放"))
            self.assertIn("声音来源", (project / "chapter_state.json").read_text(encoding="utf-8"))
            with self.assertRaises(V3ValidationError):
                archive_chapter(run, project, 2)

    def test_archive_rejects_duplicate_title_before_writing_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run, project = root / "run", root / "book"
            run.mkdir()
            (project / "chapters").mkdir(parents=True)
            (project / "chapters" / "0001-墙脚.md").write_text(
                "# 第 1 章 墙脚\n\n旧章", encoding="utf-8"
            )
            (run / "candidate.md").write_text(
                "# 第 2 章 墙 脚！\n\n新章", encoding="utf-8"
            )
            with self.assertRaisesRegex(V3ValidationError, "0001-墙脚.md"):
                archive_chapter(run, project, 2)
            self.assertFalse(list((project / "chapters").glob("0002-*.md")))
            self.assertFalse((project / "drafts").exists())

    def test_approved_archive_rebuilds_handoff_and_backs_up_future_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run, project = root / "run", root / "book"
            run.mkdir()
            (project / "chapter_plans").mkdir(parents=True)
            (project / "character_threads" / "0003").mkdir(parents=True)
            plan = project / "chapter_plans" / "0003.json"
            plan.write_text('{"immediate_goal":"邻楼借窗"}', encoding="utf-8")
            (project / "chapter_plans" / "0001.json").write_text('{}', encoding="utf-8")
            (project / "chapter_state.json").write_text('{"next_chapter_number":2}', encoding="utf-8")
            (run / "candidate.md").write_text('# 第2章 绕路回家\n\n她推车进了后门。', encoding="utf-8")
            (run / "approved_overview.md").write_text('不用邻楼窗口', encoding="utf-8")
            delta = {"next_hook": "旧的错误：借窗口", "unresolved": ["邻楼观察盲区"],
                     "handoff_facts": [{"fact": "住户已回家", "quote": "她推车进了后门。", "status": "completed"}]}
            (run / "state_delta.json").write_text(json.dumps(delta, ensure_ascii=False), encoding="utf-8")
            archive_chapter(run, project, 2)
            state = json.loads((project / "chapter_state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["notes_for_next_chapter"], "已完成：住户已回家")
            self.assertFalse(plan.exists())
            self.assertFalse((project / "character_threads" / "0003").exists())
            self.assertTrue((run / "superseded_future" / "chapter_plans" / "0003.json").is_file())
            self.assertTrue((project / "chapter_plans" / "0001.json").is_file())

    def test_unsupported_handoff_fact_stops_before_archive_or_invalidation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run, project = root / "run", root / "book"
            run.mkdir()
            (project / "chapter_plans").mkdir(parents=True)
            (project / "chapter_plans" / "0003.json").write_text('{}', encoding="utf-8")
            (project / "chapter_state.json").write_text('{"next_chapter_number":2}', encoding="utf-8")
            (run / "candidate.md").write_text('# 第2章 回家\n\n她进门了。', encoding="utf-8")
            (run / "approved_overview.md").write_text('回家', encoding="utf-8")
            (run / "state_delta.json").write_text(json.dumps({"handoff_facts": [
                {"fact": "借窗口", "quote": "不存在的正文", "status": "pending"}
            ]}), encoding="utf-8")
            with self.assertRaisesRegex(V3ValidationError, "事实证据"):
                archive_chapter(run, project, 2)
            self.assertTrue((project / "chapter_plans" / "0003.json").exists())
            self.assertFalse((project / "chapters").exists())
            self.assertEqual(json.loads((project / "chapter_state.json").read_text())["next_chapter_number"], 2)

    def test_unified_archive_uses_final_continuity_hook(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / "run"
            project = root / "book"
            run.mkdir()
            project.mkdir()
            (run / "manifest.json").write_text('{"workflow":["director"]}', encoding="utf-8")
            (run / "candidate.md").write_text("# 第 2 章 新楼层\n\n新楼层出现。", encoding="utf-8")
            (run / "state_delta.json").write_text('{"next_hook":"错误的旧时间"}', encoding="utf-8")
            (run / "continuity_review.json").write_text(
                '{"next_hook":"新楼层已出现","unresolved":["尚未勘验"]}', encoding="utf-8"
            )
            (run / "reader_review.json").write_text(
                '{"verdict":"pass","summary":"楼层变化在场","nonblocking":[{"quote":"新楼层出现。","reason":"可更具体"}]}',
                encoding="utf-8",
            )
            (project / "chapter_state.json").write_text(
                '{"last_completed_chapter":1,"next_chapter_number":2}', encoding="utf-8"
            )
            with patch("novel_v3.validate_unified_run", return_value=None) as gate:
                archive_chapter(run, project, 2)
            gate.assert_called_once()
            state = json.loads((project / "chapter_state.json").read_text(encoding="utf-8"))
            self.assertIn("新楼层已出现", state["notes_for_next_chapter"])
            self.assertNotIn("错误的旧时间", state["notes_for_next_chapter"])
            archived_review = json.loads((project / "chapter_reviews" / "0002.json").read_text(encoding="utf-8"))
            self.assertEqual(archived_review["reader"]["summary"], "楼层变化在场")
            self.assertEqual(archived_review["continuity"]["next_hook"], "新楼层已出现")

    def test_review_and_archive_accepts_utf8_bom_from_powershell(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / "run"
            project = root / "book"
            run.mkdir()
            project.mkdir()
            (run / "candidate.md").write_text("# 第 2 章 原地等候\n\n正文。", encoding="utf-8")
            (run / "reader_review.json").write_text('{"blocking": []}', encoding="utf-8-sig")
            (run / "state_delta.json").write_text('{"next_hook": "继续找人"}', encoding="utf-8-sig")
            (project / "chapter_state.json").write_text('{"last_completed_chapter": 1, "next_chapter_number": 2}', encoding="utf-8")
            archived = review_and_archive(run, project, 2)
            self.assertTrue(archived.is_file())
            self.assertIn("继续找人", (project / "chapter_state.json").read_text(encoding="utf-8"))

    def test_second_repair_can_pass_without_manual_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / "run"
            project = root / "book"
            run.mkdir()
            project.mkdir()
            (run / "candidate.md").write_text("# 第 2 章 原地等候\n\n正文。", encoding="utf-8")
            review_path = run / "reader_review.json"
            review_path.write_text('{"blocking": [{"quote": "第一处"}]}', encoding="utf-8")
            (run / "reader.md").write_text("复读", encoding="utf-8")
            (project / "chapter_state.json").write_text(
                '{"last_completed_chapter": 1, "next_chapter_number": 2}', encoding="utf-8"
            )
            reviews = iter([
                {"blocking": [{"quote": "第二处"}]},
                {"blocking": []},
            ])

            def fake_execute(prompt, output, run_dir, **kwargs):
                if prompt.name == "reader.md":
                    review_path.write_text(json.dumps(next(reviews)), encoding="utf-8")

            with patch("novel_v3.execute", side_effect=fake_execute) as execute:
                archived = review_and_archive(run, project, 2)
            self.assertTrue(archived.is_file())
            self.assertEqual(execute.call_count, 4)
            self.assertTrue((run / "reader_review.before_repair.2.json").is_file())

    def test_unresolved_reader_blocker_does_not_archive_or_advance_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / "run"
            project = root / "book"
            run.mkdir()
            project.mkdir()
            (run / "candidate.md").write_text("# 第 2 章 原地等候\n\n正文。", encoding="utf-8")
            (run / "reader_review.json").write_text(
                '{"blocking": [{"quote": "正文。", "issue": "对白失真"}]}',
                encoding="utf-8",
            )
            (run / "reader.md").write_text("复读", encoding="utf-8")
            state = project / "chapter_state.json"
            original_state = '{"last_completed_chapter": 1, "next_chapter_number": 2}'
            state.write_text(original_state, encoding="utf-8")
            def fake_execute(prompt, output, run_dir, **kwargs):
                if prompt.name == "reader.md":
                    (run / "reader_review.json").write_text(
                        '{"blocking": [{"quote": "正文。", "issue": "对白失真"}]}',
                        encoding="utf-8",
                    )

            with patch("novel_v3.execute", side_effect=fake_execute) as execute:
                with self.assertRaisesRegex(V3ValidationError, "自动返修 3 次后仍有 1 项阻塞.*正文"):
                    review_and_archive(run, project, 2)
            self.assertEqual(execute.call_count, 6)
            self.assertEqual(state.read_text(encoding="utf-8"), original_state)
            self.assertFalse((project / "chapters").exists())

    def test_missing_fresh_review_never_uses_old_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / "run"
            project = root / "book"
            run.mkdir()
            project.mkdir()
            (run / "candidate.md").write_text("# 第 2 章 原地等候\n\n正文。", encoding="utf-8")
            (run / "reader_review.json").write_text('{"blocking": [{"quote": "待修"}]}', encoding="utf-8")
            (run / "reader.md").write_text("复读", encoding="utf-8")
            with patch("novel_v3.execute"):
                with self.assertRaisesRegex(V3ValidationError, "读者检查结果缺失或无效"):
                    review_and_archive(run, project, 2)
            self.assertFalse((project / "chapters").exists())


if __name__ == "__main__":
    unittest.main()
