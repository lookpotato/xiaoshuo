"""Exercise the real V3 archive gates on an isolated sample, without a model call."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import novel_v3
from novel_engine_v3 import AuthorEngine
from novel_engine_v3.continuity import stamp_candidate
from novel_engine_v3.lesson_review import summary
from novel_engine_v3.threads import current, timeline
from novel_stage_pipeline import planning_context_sha256


ROOT = Path(__file__).resolve().parents[1]


def store(path, value):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf8")


class TrialArchiveTests(unittest.TestCase):
    def test_trial_29_and_next_chapter(self):
        self.check_handoff(False)

    def test_second_trial_29_preserves_uncertain_identity(self):
        self.check_handoff(True)

    def check_handoff(self, second):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "novel_engine_v3").mkdir()
            for name in ("novel_engine_v3/system.json", "novel_pipeline.json"):
                shutil.copy2(ROOT / name, root / name)
            engine = AuthorEngine(root)
            book = "night-floor"
            project, _ = engine.book(book)
            project.mkdir()
            prior = project / "chapters/0028-退路.md"
            prior.parent.mkdir()
            prior.write_text("# 第 28 章 退路\n\n“留这条线索的人还在附近吗？”", encoding="utf8")
            store(project / "chapter_state.json", dict(last_completed_chapter=28, next_chapter_number=29))
            store(project / "timeline_state.json", dict(last_chapter=28, day=10, floor=15, after_2347=False))
            store(project / "feedback_learning.json", {"rules": [
                dict(scope="book", book_id=book, principle="让证人说清能看见的范围",
                     applies_when="目击现场有遮挡", tags=["目击"])]})
            run = engine.prepare(book)
            self.assertTrue((run / "story_arcs.json").is_file())
            prompt = (run / "continuity.md").read_text(encoding="utf8")
            for key in ("story_events", "handoff_facts", "lesson_review"):
                self.assertIn(f'"{key}"', prompt)
            variant = "对照" if second else "候选"
            shutil.copy2(ROOT / f"docs/试读/旧楼第29章{variant}.md", run / "candidate.md")
            stamp_candidate(run)
            clock = dict(start_day=10, end_day=10, start_floor=15, end_floor=15,
                         start_after_2347=False, end_after_2347=False, crossed_2347=0)
            view = "全程跟随周寻，以现场动作和听见的证言推进。"
            plan = dict(
                schema_version=5, chapter_number=29, story_clock=clock, viewpoint_contract=view,
                planning_context_sha256=planning_context_sha256(root, project, 29),
                immediate_goal="核对最后一次目击", reader_concern="他到底有没有进楼？",
                central_conflict="证言与视线冲突", central_choice="证人主动更正",
                irreversible_change="亲眼进楼改为见到拐角",
                character_drives=[dict(name="证人", want="把事情说清", fear="耽误找人", pressure="昨夜作过证")],
                emotional_progression=dict(opening="焦急", pressure="犹疑", peak="看不见门", aftermath="发现另一个人"),
                promise=dict(existing="追问留线索者", treatment="advance", concrete_gain="更正目击范围"),
                reader_payoff=dict(on_page_event="周寻蹲下看不见门", changed_options="追查说话者",
                                   prior_hook_resolution="留线索的人来了"),
                ending_pressure=dict(visible_trigger="纱布", next_decision="找老板娘的弟弟", why_now="他昨晚在现场"),
                new_questions=["进的是哪扇门？"],
                scene_plan=[dict(purpose="重走目击路线", conflict="墙角遮挡", turn="改证词"),
                            dict(purpose="分辨两段录像", conflict="机位有限", turn="辨认伤脚")],
                scene_explanation="重走后重新理解录像", tone_risks=["口播"], forbidden_shortcuts=["跨夜混证"])
            if second:
                plan["reader_payoff"]["on_page_event"] = "周寻走到墙后，证人看不见他"
                plan["scene_plan"][1]["turn"] = "王叔认出伤脚，提及早晨留的豆浆"
                plan["ending_pressure"] = dict(visible_trigger="杯盖上的陶字",
                    next_decision="找老板娘的弟弟核实订豆浆的人", why_now="豆浆还没人来拿")
            store(project / "chapter_plans/0029.json", plan)
            engine.write_prose_brief(run)
            cast = project / "character_threads/0029"
            cast.mkdir(parents=True)
            states = {"周寻": "看见砖墙遮挡", "唐曼": "更正记录", "证人": "认出纱布",
                      "王叔": "联系儿子送原卡", "老板娘": "搬凳进门", "警员": "调出昨晚录像"}
            if second:
                states.update(周寻="收到漏水住户回信，按证人的要求停在墙后", 证人="确认视线终点",
                              王叔="认出伤脚，取出留给陶姓客人的豆浆", 老板娘="叫人过去问弟弟")
            entries = "\n".join(f"- {person}：{action}" for person, action in states.items())
            (cast / "00-cast.md").write_text("## 角色名单\n" + entries, encoding="utf8")
            for i, (name, state) in enumerate(states.items(), 1):
                (cast / f"{i:02}-{name}.md").write_text(state, encoding="utf8")
            (cast / "state_update.md").write_text(entries, encoding="utf8")
            (cast / "interaction_map.md").write_text("**视角合同**：" + view, encoding="utf8")
            quote = "我也看不见你了。" if second else "这几个字得改。就到拐角。"
            facts = [dict(status="completed", quote=quote, fact="证人更正目击地点"),
                     dict(status="pending", quote="她弟弟。", fact="向老板娘的弟弟核实情况")]
            if second:
                facts.append(dict(status="pending", quote="一会儿有个姓陶的自己过来拿",
                                  fact="核实取豆浆的人是否就是失联者"))
            (run / "approved_overview.md").write_text("目击者改口", encoding="utf8")
            store(run / "reader_review.json", dict(blocking=[], summary="离线测试输入",
                reader_response=dict(mode="发现", shift="进楼的说法失去了依据", turn_quote=quote,
                                     next="拐角后是谁在说话？")))
            store(run / "chronology.json", dict(clock, chapter=29,
                start_quote="今早我买菜回来" if second else "还在楼里找他",
                end_quote="六点半。我送完他家" if second else "她弟弟。", events=[]))
            store(run / "continuity_review.json", dict(
                chapter=29, blocking=[], next_hook="核实门口的人", unresolved=["追查说话人"],
                handoff_facts=facts,
                lesson_review=[dict(slot=1, finding="可见落实", quote=quote, reason="证人说明视线终点")],
                story_events=[dict(thread="拐角证词", kind="认知", status="埋下", quote=quote,
                                   initiative=dict(actor="唐曼", goal="核实目击范围", unknown="拐角后的人",
                                                   next="单独回访证人", contact="证人", route="当面转告周寻"),
                                   people=["证人", "唐曼"], change="只能确定走到拐角")]))
            with patch.object(novel_v3, "ROOT", root):
                before = {p: p.read_bytes() for p in project.rglob("*") if p.is_file()}
                self.assertEqual(novel_v3._archive_locked(run, project, 29, dry_run=True), run / "candidate.md")
                self.assertEqual(before, {p: p.read_bytes() for p in project.rglob("*") if p.is_file()})
                original = (run / "continuity_review.json").read_bytes()
                broken = json.loads(original)
                broken["handoff_facts"][0]["quote"] = "未在正文出现的承诺"
                store(run / "continuity_review.json", broken)
                with self.assertRaisesRegex(novel_v3.V3ValidationError, "事实证据"):
                    novel_v3._archive_locked(run, project, 29, dry_run=True)
                (run / "continuity_review.json").write_bytes(original)
                final = novel_v3.archive_chapter(run, project, 29)
            self.assertTrue(final.is_file())
            self.assertEqual(current(timeline(project, 30))["拐角证词"]["chapter"], 29)
            next_run = engine.prepare(book)
            self.assertTrue(next_run.name.startswith("0030-"))
            memory = (next_run / "story_memory.md").read_text(encoding="utf8")
            self.assertIn("拐角证词", memory)
            self.assertIn("待核 向老板娘的弟弟核实情况", memory)
            self.assertEqual("待核 核实取豆浆的人是否就是失联者" in memory, second)
            facts, _, suggestions = memory.partition("# 人物可能的下一步（非剧情事实）")
            self.assertNotIn("单独回访证人", facts)
            self.assertIn("单独回访证人", suggestions)
            board = json.loads((next_run / "initiatives.json").read_text(encoding="utf8"))
            self.assertEqual(board["cards"][0]["next"], "单独回访证人")
            rhythm = (next_run / "recent_rhythm.md").read_text(encoding="utf8")
            self.assertIn("拐角后是谁在说话？", rhythm)
            rule = summary(root, project, book)["items"][0]
            self.assertEqual((rule["recommended"], rule["cited"], sum(rule["ratings"].values())), (1, 1, 0))
            self.assertEqual(json.loads((project / "timeline_state.json").read_text())["floor"], 15)
