from __future__ import annotations

import json
import hashlib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import web_app


class WebAppDataTests(unittest.TestCase):
    def test_outline_hint_ignores_ranges_mentions_and_ambiguous_chapters(self):
        with TemporaryDirectory() as temp:
            project = Path(temp)
            outline = project / "outline.md"
            text = "第29—30章《卷末》\n上文提到第29章《别的》\n- **第29章拟写《拐角》**。证人回来。"
            outline.write_text(text, encoding="utf8")
            self.assertEqual(web_app.chapter_outline(project, 29), {"title": "拐角", "note": "证人回来。"})
            self.assertFalse(web_app.chapter_outline(project, 2))
            outline.write_text(text + "\n第29章《异稿》", encoding="utf8")
            self.assertFalse(web_app.chapter_outline(project, 29))

    def test_automatic_generation_cannot_skip_unconfirmed_preview(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "overview_handoff.json").write_text('{"preview_digest":"waiting"}')
            with patch.object(web_app.overview_handoff_service, "_run", return_value=folder), \
                    patch.object(web_app, "list_runs", return_value=[]), patch.object(web_app, "launch_command") as launch:
                with self.assertRaisesRegex(ValueError, "尚未确认"):
                    web_app.launch_generation({"book_id": "cosmic-404", "count": 1})
                launch.assert_not_called()

    def test_retry_failed_feedback_reuses_record_and_rejects_changed_chapter(self) -> None:
        with TemporaryDirectory() as temp:
            chapter = Path(temp) / "chapter.md"
            chapter.write_bytes("原章节\r\n第二行".encode("utf-8"))
            item = {
                "status": "failed", "chapter_file": str(chapter),
                "chapter_sha256": hashlib.sha256(chapter.read_text(encoding="utf-8").encode("utf-8")).hexdigest(),
                "book_title": "测试书", "chapter": 18,
            }
            with patch.object(web_app.reader_feedback_service, "feedback_item", return_value=item), \
                 patch.object(web_app.reader_feedback_service, "update_status") as update, \
                 patch.object(web_app, "launch_command", return_value={"id": "new-run"}) as launch:
                result = web_app.retry_reader_feedback({"book_id": "demo", "feedback_id": "feedback-id"})
                self.assertEqual(result["run"]["id"], "new-run")
                self.assertIn("--feedback-id", launch.call_args.args[0])
                self.assertEqual(update.call_args.kwargs["status"], "queued")
                chapter.write_text("改过的章节", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "章节已变化"):
                    web_app.retry_reader_feedback({"book_id": "demo", "feedback_id": "feedback-id"})

    def test_human_plan_launches_director_worker(self) -> None:
        fake = {"id": "run-id", "status": "running"}
        with patch.object(web_app, "launch_command", return_value=fake) as launch, \
             patch.object(web_app, "list_runs", return_value=[]), \
             patch.object(web_app.human_draft_service, "validate_plan_request"):
            result = web_app.launch_human_plan({"book_id": "night-floor", "chapter": 16})
        self.assertEqual(result, fake)
        command = launch.call_args.args[0]
        self.assertTrue(command[1].endswith("human_draft_worker.py"))
        self.assertEqual(command[-5:], ["--book", "night-floor", "--chapter", "16", "--plan"])

    def test_human_polish_launches_preview_worker_without_archive(self) -> None:
        fake = {"id": "run-id", "status": "running"}
        with patch.object(web_app, "launch_command", return_value=fake) as launch, \
             patch.object(web_app, "list_runs", return_value=[]), \
             patch.object(web_app.human_draft_service, "validate_polish_request"):
            result = web_app.launch_human_polish({"book_id": "night-floor", "chapter": 15})
        self.assertEqual(result, fake)
        command = launch.call_args.args[0]
        self.assertTrue(command[1].endswith("human_draft_worker.py"))
        self.assertEqual(command[-4:], ["--book", "night-floor", "--chapter", "15"])

    def test_cancel_run_stops_process_tree_and_records_cancellation(self) -> None:
        with TemporaryDirectory() as temp, patch.object(web_app, "RUNS_ROOT", Path(temp)):
            web_app.write_json(web_app.run_metadata_path("12345678"), {
                "id": "12345678", "status": "running", "kind": "batch_rewrite", "pid": 4321,
            })
            process = Mock(pid=4321)
            process.poll.return_value = None
            with patch.dict(web_app.RUN_PROCESSES, {"12345678": process}, clear=True), \
                 patch.object(web_app.os, "name", "nt"), \
                 patch.object(web_app.subprocess, "run", return_value=Mock(returncode=0)) as stop:
                result = web_app.cancel_run({"run_id": "12345678"})
                self.assertNotIn("12345678", web_app.RUN_PROCESSES)
            self.assertEqual(stop.call_args.args[0], ["taskkill", "/PID", "4321", "/T", "/F"])
            self.assertEqual(result["status"], "cancelled")
            self.assertEqual(web_app.read_json(web_app.run_metadata_path("12345678"))["status"], "cancelled")

    def test_batch_rewrite_launches_local_v3_tail(self) -> None:
        fake = {"id": "run-id", "status": "running"}
        with TemporaryDirectory() as temp, patch.object(web_app, "project_for", return_value=Path(temp)), \
             patch.object(web_app, "launch_command", return_value=fake) as launch, \
             patch.object(web_app, "list_runs", return_value=[]):
            project = Path(temp)
            (project / "chapter_state.json").write_text('{"last_completed_chapter": 4}')
            (project / "chapters").mkdir()
            for chapter in (3, 4):
                (project / "chapters" / f"{chapter:04d}-test.md").write_text("test")
            result = web_app.launch_batch_rewrite({"book_id": "night-floor", "from_chapter": 3})
        self.assertEqual(result, fake)
        command = launch.call_args.args[0]
        self.assertTrue(command[1].endswith("batch_rewrite.py"))
        self.assertEqual(command[-4:], ["--book", "night-floor", "--from-chapter", "3"])

    def test_overview_summary_launches_revision_bound_analysis(self) -> None:
        with patch.object(web_app, "launch_command", return_value={"id": "summary"}) as launch, \
             patch.object(web_app, "list_runs", return_value=[]), \
             patch.object(web_app.overview_handoff_service, "validate_pending") as validate:
            result = web_app.launch_overview_handoff({"book_id": "night-floor", "chapter": 25, "revision": "revision"}, "summarize")
        self.assertEqual(result["id"], "summary")
        command, kind, label = launch.call_args.args
        self.assertEqual(command[2], "summarize")
        self.assertEqual(command[-2:], ["--revision", "revision"])
        self.assertEqual(kind, "overview_summarize")
        self.assertIn("总结修改理解", label)
        validate.assert_called_once()

    def test_overview_revision_launches_for_selected_answer(self) -> None:
        with patch.object(web_app, "launch_command", return_value={"id": "proposal"}) as launch, \
             patch.object(web_app, "list_runs", return_value=[]), \
             patch.object(web_app.overview_handoff_service, "validate_pending") as validate:
            result = web_app.launch_overview_handoff(
                {"book_id": "night-floor", "chapter": 25, "revision": "revision", "question_index": 2}, "revise")
        self.assertEqual(result["id"], "proposal")
        command, kind, label = launch.call_args.args
        self.assertEqual(command[2], "revise")
        self.assertEqual(command[-4:], ["--revision", "revision", "--question-index", "2"])
        self.assertEqual(kind, "overview_revise")
        self.assertIn("生成总览修改稿", label)
        validate.assert_called_once()

    def test_react_frontend_is_configured(self) -> None:
        package = web_app.read_json(web_app.ROOT / "web" / "package.json", {})
        self.assertIn("react", package.get("dependencies", {}))
        self.assertEqual(web_app.WEB_ROOT, web_app.ROOT / "web" / "dist")

    def test_overview_exposes_registered_books_without_chapter_body(self) -> None:
        payload = web_app.overview()
        ids = {book["id"] for book in payload["books"]}
        enabled_ids = {
            book["id"]
            for book in web_app.config().get("books", [])
            if book.get("enabled")
        }
        self.assertEqual(ids, enabled_ids)
        self.assertTrue(payload["books"])
        self.assertTrue(all("content" not in book for book in payload["books"]))
        self.assertTrue(all(book["author"] for book in payload["books"]))

    def test_chapter_document_is_explicit_and_excludes_metadata(self) -> None:
        document = web_app.chapter_document("cosmic-404", 1)
        self.assertEqual(document["number"], 1)
        self.assertIn("第 1 章", document["content"])
        self.assertNotIn("## Metadata", document["content"])

    def test_generation_reuses_existing_cli(self) -> None:
        fake = {"id": "run-id", "status": "running"}
        with patch.object(web_app, "launch_command", return_value=fake) as launch:
            result = web_app.launch_generation({"book_id": "cosmic-404", "count": 3})
        self.assertEqual(result, fake)
        command = launch.call_args.args[0]
        self.assertEqual(command[-2:], ["--book", "cosmic-404"])
        self.assertIn("3", command)
        self.assertTrue(command[1].endswith("xiaoshuo.py"))

    def test_generation_rejects_unsafe_count(self) -> None:
        with self.assertRaisesRegex(ValueError, "1—20"):
            web_app.launch_generation({"book_id": "cosmic-404", "count": 21})

    def test_generation_rejects_book_without_author(self) -> None:
        fake_book = {"id": "unbound", "title": "未绑定", "path": "missing"}
        with (
            patch.object(web_app, "registered_book", return_value=fake_book),
            self.assertRaisesRegex(ValueError, "作者门禁未通过"),
        ):
            web_app.launch_generation({"book_id": "unbound", "count": 1})

    def test_generation_passes_delivery_options_to_worker(self) -> None:
        fake = {"id": "run-id", "status": "running"}
        with patch.object(web_app, "launch_command", return_value=fake) as launch, patch.object(web_app.generation_version, "selected", return_value="v2"):
            web_app.launch_generation(
                {
                    "book_id": "free-sky",
                    "count": 10,
                    "sync_git": True,
                    "publish_fanqie": True,
                }
            )
        command = launch.call_args.args[0]
        self.assertIn("--sync-git", command)
        self.assertIn("--publish-fanqie", command)

    def test_generation_defaults_both_delivery_options_off(self) -> None:
        fake = {"id": "run-id", "status": "running"}
        with patch.object(web_app, "launch_command", return_value=fake) as launch:
            web_app.launch_generation({"book_id": "cosmic-404", "count": 2})
        command = launch.call_args.args[0]
        self.assertIn("--no-sync-git", command)
        self.assertIn("--no-publish-fanqie", command)

    def test_generation_rejects_unbound_fanqie_production(self) -> None:
        with patch.object(web_app.generation_version, "selected", return_value="v2"), self.assertRaisesRegex(ValueError, "尚未绑定番茄正式环境"):
            web_app.launch_generation(
                {
                    "book_id": "cosmic-404",
                    "count": 1,
                    "sync_git": False,
                    "publish_fanqie": True,
                }
            )

    def test_generation_rejects_non_boolean_delivery_boolean(self) -> None:
        with self.assertRaisesRegex(ValueError, "必须是布尔值"):
            web_app.launch_generation(
                {"book_id": "cosmic-404", "count": 1, "sync_git": "yes"}
            )

    def test_resume_rejects_bad_job_id(self) -> None:
        with self.assertRaisesRegex(ValueError, "格式"):
            web_app.launch_resume({"job_id": "../secret"})

    def test_resume_uses_the_job_book_and_saved_options(self) -> None:
        fake = {"id": "run-id", "status": "running"}
        with (
            patch.object(
                web_app.manager,
                "read_job",
                return_value={"id": "12345678", "book_id": "free-sky"},
            ),
            patch.object(web_app, "launch_command", return_value=fake) as launch,
        ):
            web_app.launch_resume({"job_id": "12345678"})
        command = launch.call_args.args[0]
        self.assertEqual(command[-2:], ["--book", "free-sky"])
        self.assertIn("--resume", command)

    def test_reader_feedback_launches_author_judgment_worker(self) -> None:
        item = {
            "id": "feedback-12345678",
            "book_id": "free-sky-rewrite",
            "book_title": "道友重写版",
            "chapter": 1,
        }
        run = {"id": "run-12345678", "status": "running"}
        with (
            patch.object(web_app.reader_feedback_service, "create_feedback", return_value=item),
            patch.object(web_app.reader_feedback_service, "update_status"),
            patch.object(web_app.reader_feedback_service, "feedback_item", return_value=item),
            patch.object(web_app, "launch_command", return_value=run) as launch,
        ):
            result = web_app.launch_reader_feedback({"book_id": "free-sky-rewrite"})
        command = launch.call_args.args[0]
        self.assertTrue(command[1].endswith("reader_feedback_worker.py"))
        self.assertIn("free-sky-rewrite", command)
        self.assertEqual(result["run"], run)

    def test_author_dialogue_launches_follow_up_worker(self) -> None:
        queued = {"dialogue": {"status": "queued", "messages": []}}
        item = {"book_title": "测试书", "chapter": 2}
        run = {"id": "run-dialogue", "status": "running"}
        with (
            patch.object(
                web_app.reader_feedback_service,
                "append_author_dialogue_message",
                return_value=queued,
            ),
            patch.object(
                web_app.reader_feedback_service, "feedback_item", return_value=item
            ),
            patch.object(web_app, "launch_command", return_value=run) as launch,
        ):
            result = web_app.launch_author_dialogue({
                "book_id": "demo", "feedback_id": "feedback-12345678",
                "content": "原判断不对。",
            })
        command = launch.call_args.args[0]
        self.assertIn("--follow-up", command)
        self.assertEqual(result["run"], run)

    def test_delete_chapter_tail_uses_registered_project(self) -> None:
        book = {"id": "demo", "path": "demo", "title": "测试书"}
        expected = {"deleted_chapters": [2, 3], "next_chapter_number": 2}
        with (
            patch.object(web_app, "registered_book", return_value=book),
            patch.object(web_app, "project_for", return_value=Path("C:/demo")),
            patch.object(web_app, "list_runs", return_value=[]),
            patch.object(
                web_app.chapter_admin_service,
                "delete_chapter_tail",
                return_value=expected,
            ) as delete,
        ):
            result = web_app.delete_chapter_tail({
                "book_id": "demo", "from_chapter": 2, "confirm_from_chapter": 2,
            })
        self.assertEqual(result, expected)
        delete.assert_called_once_with(
            Path("C:/demo"), "demo", 2, confirmed_chapter=2
        )

    def test_delete_chapter_tail_rejects_while_job_is_running(self) -> None:
        with (
            patch.object(web_app, "registered_book", return_value={"id": "demo"}),
            patch.object(web_app, "list_runs", return_value=[{"status": "running"}]),
            self.assertRaisesRegex(ValueError, "后台任务正在运行"),
        ):
            web_app.delete_chapter_tail({
                "book_id": "demo", "from_chapter": 2, "confirm_from_chapter": 2,
            })

    def test_run_log_returns_tail_and_redacts_credentials(self) -> None:
        with TemporaryDirectory() as temp, patch.object(
            web_app, "RUNS_ROOT", Path(temp)
        ):
            log_path = Path(temp) / "12345678.log"
            log_path.write_text(
                "第一行\n+段野抬起头，这是一段小说正文。\n"
                "Token: abc123\n项目校验失败：缺少人物线\n",
                encoding="utf-8",
            )
            payload = web_app.run_log("12345678", 20)
        self.assertIn("项目校验失败", payload["content"])
        self.assertIn("Token=<已隐藏>", payload["content"])
        self.assertNotIn("abc123", payload["content"])
        self.assertNotIn("段野抬起头", payload["content"])
        self.assertIn("已隐藏小说正文", payload["content"])
        self.assertIn("项目校验失败", payload["error_summary"])

    def test_run_log_rejects_unsafe_id(self) -> None:
        with self.assertRaisesRegex(ValueError, "格式"):
            web_app.run_log("../outside")

    def test_run_log_prefers_root_cause_over_batch_exit_code(self) -> None:
        with TemporaryDirectory() as temp, patch.object(web_app, "RUNS_ROOT", Path(temp)):
            (Path(temp) / "12345678.log").write_text(
                "V3 错误：时间线状态没有接上上一章\n"
                "night-floor 执行失败，退出码 1；继续处理剩余小说。\n",
                encoding="utf-8",
            )
            payload = web_app.run_log("12345678", 20)
        self.assertEqual(payload["error_summary"], "V3 错误：时间线状态没有接上上一章")

    def test_run_log_shows_validation_exception_from_traceback(self) -> None:
        with TemporaryDirectory() as temp, patch.object(web_app, "RUNS_ROOT", Path(temp)):
            (Path(temp) / "12345678.log").write_text(
                "Traceback (most recent call last):\n"
                "  File \"overview_handoff_service.py\", line 219, in expand\n"
                "novel_engine_v3.engine.V3ValidationError: 第 0024 章自动返修 3 次后仍有 1 项阻塞\n",
                encoding="utf-8",
            )
            payload = web_app.run_log("12345678", 20)
        self.assertIn("自动返修 3 次", payload["content"])
        self.assertIn("自动返修 3 次", payload["error_summary"])

    def test_manual_edit_analysis_launches_background_worker(self) -> None:
        with patch.object(web_app.reader_feedback_service, "prepare_manual_edit_analysis"), patch.object(
            web_app.reader_feedback_service, "update_manual_edit_status"
        ) as update, patch.object(web_app, "registered_book", return_value={"title": "测试书"}), patch.object(
            web_app, "launch_command", return_value={"id": "run-12345"}
        ) as launch:
            result = web_app.launch_manual_edit_analysis("demo", 3, "edit-12345")
        self.assertEqual(result["id"], "run-12345")
        self.assertEqual(launch.call_args.args[1], "manual_edit_analysis")
        self.assertIn("manual_edit_learning_worker.py", launch.call_args.args[0][1])
        update.assert_called_once_with(web_app.ROOT, "demo", 3, "edit-12345", "queued")

    def test_batch_rewrite_progress_is_visible_without_prose(self) -> None:
        lines, hidden = web_app.operational_log_lines(
            "批量重写：正在处理第 3/9 章\n小说正文一段\n"
        )
        self.assertIn("批量重写：正在处理第 3/9 章", lines)
        self.assertTrue(hidden)
        self.assertNotIn("小说正文一段", lines)

    def test_batch_rewrite_progress_survives_log_truncation(self) -> None:
        with TemporaryDirectory() as temp:
            root = Path(temp)
            work = root / ".batch_rewrites" / "night-floor" / "run-1"
            stage = work / "project"
            stage.mkdir(parents=True)
            (work / "manifest.json").write_text(
                '{"book_id":"night-floor","from_chapter":3,"through_chapter":9}', encoding="utf-8"
            )
            (stage / "chapter_state.json").write_text(
                '{"last_completed_chapter":4}', encoding="utf-8"
            )
            runs = root / ".web_runtime" / "runs"
            runs.mkdir(parents=True)
            (runs / "12345678.log").write_text(
                f"批量重写：工作目录 {work}\n" + "大量旧日志\n" * 1000,
                encoding="utf-8",
            )
            active = root / ".novel_runs_v3" / "night-floor" / "0005-run"
            active.mkdir(parents=True)
            (active / "manifest.json").write_text(
                json.dumps({"project": str(stage)}), encoding="utf-8"
            )
            (active / "author_room.md").write_text("正在写初稿", encoding="utf-8")
            with patch.object(web_app, "ROOT", root), patch.object(web_app, "RUNS_ROOT", runs):
                progress = web_app.batch_rewrite_progress(
                    {"id": "12345678", "kind": "batch_rewrite", "status": "running"}
                )
        self.assertEqual(progress["completed"], 2)
        self.assertEqual(progress["total"], 7)
        self.assertEqual(progress["current_chapter"], 5)
        self.assertEqual(progress["stage"], "正文初稿")

    def test_refresh_run_recovers_completed_batch_rewrite(self) -> None:
        with (
            TemporaryDirectory() as temp,
            patch.object(web_app, "RUNS_ROOT", Path(temp)),
            patch.object(web_app.manager, "process_is_running", return_value=False),
        ):
            (Path(temp) / "12345678.log").write_text(
                "批量重写：完成第 3—9 章；原文备份已保留\n", encoding="utf-8"
            )
            meta = web_app.refresh_run(
                {"id": "12345678", "kind": "batch_rewrite", "pid": 4321, "status": "running"}
            )
        self.assertEqual(meta["status"], "success")

    def test_refresh_run_recovers_finished_process_after_server_restart(self) -> None:
        with (
            TemporaryDirectory() as temp,
            patch.object(web_app, "RUNS_ROOT", Path(temp)),
            patch.object(web_app.manager, "process_is_running", return_value=False),
        ):
            (Path(temp) / "12345678.log").write_text(
                '{"result": "failed", "message": "门禁失败"}',
                encoding="utf-8",
            )
            meta = web_app.refresh_run(
                {"id": "12345678", "pid": 4321, "status": "running"}
            )
        self.assertEqual(meta["status"], "failed")
        self.assertTrue(meta["recovered_after_restart"])


if __name__ == "__main__":
    unittest.main()
