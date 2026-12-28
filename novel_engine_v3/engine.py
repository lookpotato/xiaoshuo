"""Compile the v3 author-room workflow.

V3 is deliberately not a larger checklist.  It gives a fresh context a small
author room: the book's promise, the characters' current lives, the immediate
scene, a few research conclusions, and the failures that must not recur.  The
actual prose remains free to discover its own sentences.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from novel_engine_v3.context_guard import capture
from novel_engine_v3.agency import (
    CHARACTER_GUIDE, CONTINUITY_GUIDE, DIRECTOR_GUIDE, agency_brief, opportunities,
)
from novel_engine_v3.lesson_review import LESSON_GUIDE, paused_keys
from novel_engine_v3.rhythm import READER_GUIDE, planning_summary
from novel_engine_v3.threads import brief, cast_memory, timeline, EVENT_CONTRACT
from novel_engine_v3.story_memory import planning_notes, relevant_lessons, speaker_revision_chapters
from novel_stage_pipeline import director_prompt, plan_path, load_config


WORKFLOW = ["director", "characters", "author_room", "scene_seed", "draft", "deep_edit", "reader", "continuity"]
LEGACY_WORKFLOW = ["director", "characters", "author_room", "draft", "deep_edit", "reader", "continuity"]


class V3ValidationError(ValueError):
    pass


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise V3ValidationError(f"无法读取 {path}: {exc}") from exc


def _json(path: Path) -> dict:
    try:
        value = json.loads(_read(path))
    except json.JSONDecodeError as exc:
        raise V3ValidationError(f"JSON 无效：{path}: {exc}") from exc
    if not isinstance(value, dict):
        raise V3ValidationError(f"配置必须是对象：{path}")
    return value


class AuthorEngine:
    """Prepare a bounded, author-led context for one chapter."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.home = self.root / "novel_engine_v3"
        self.config = _json(self.home / "system.json")
        if self.config.get("schema_version") != 3:
            raise V3ValidationError("novel_engine_v3/system.json 必须是 schema_version 3")

    def book(self, book_id: str) -> tuple[Path, dict]:
        raw = self.config.get("books", {}).get(book_id)
        if not isinstance(raw, dict):
            raise V3ValidationError(f"未知 V3 作品：{book_id}")
        project = (self.root / raw["project"]).resolve()
        if self.root != project and self.root not in project.parents:
            raise V3ValidationError(f"作品目录越界：{project}")
        return project, raw

    def _recent(self, project: Path, number: int) -> list[Path]:
        found = []
        for path in (project / "chapters").glob("*.md"):
            match = re.match(r"^(\d+)-", path.name)
            if match and int(match.group(1)) < number:
                found.append((int(match.group(1)), path))
        limit = load_config(self.root)["recent_chapters_for_director"]
        return [p for _, p in sorted(found)[-limit:]]

    def _existing(self, project: Path, names: list[str]) -> list[Path]:
        return [project / name for name in names if (project / name).is_file()]

    def prepare(self, book_id: str, chapter: int | None = None, *, project_override: Path | None = None,
                original_chapter: Path | None = None) -> Path:
        project, book = self.book(book_id)
        if project_override is not None:
            project = project_override.resolve()
            if self.root not in project.parents:
                raise V3ValidationError("重写工作目录越界")
        if chapter is None:
            state = _json(project / "chapter_state.json")
            chapter = state.get("next_chapter_number")
        if not isinstance(chapter, int) or chapter < 1:
            raise V3ValidationError("缺少有效章节号")

        run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
        run = self.root / ".novel_runs_v3" / book_id / f"{chapter:04d}-{run_id}"
        run.mkdir(parents=True, exist_ok=False)
        sources = self._existing(project, book.get("sources", []))
        recent = self._recent(project, chapter)
        manifest = {
            "schema_version": 3,
            "book_id": book_id,
            "chapter": chapter,
            "run_id": run_id,
            "run_dir": str(run.resolve()),
            "project": str(project),
            "sources": [str(p.resolve()) for p in sources],
            "recent_chapters": [str(p.resolve()) for p in recent],
            "original_chapter": str(original_chapter.resolve()) if original_chapter else None,
            "workflow": WORKFLOW,
            "story_events_version": 1,
        }
        arcs = timeline(project, chapter)
        memory = planning_notes(project, chapter)
        manifest["writing_inputs"] = capture(self.root, project, chapter, arcs, memory)
        (run / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (run / "story_arcs.json").write_text(json.dumps(arcs, ensure_ascii=False, indent=2), encoding="utf8")
        board = opportunities(arcs, chapter)
        (run / "initiatives.json").write_text(json.dumps(board, ensure_ascii=False, indent=2), encoding="utf8")
        if arcs["arcs"] or arcs["warnings"]:
            memory += "\n\n" + brief(arcs, chapter)
        if board["cards"]:
            memory += "\n\n" + agency_brief(board)
        rhythm = planning_summary(project, chapter)
        if rhythm:
            (run / "recent_rhythm.md").write_text(rhythm, encoding="utf-8")
        if memory:
            (run / "story_memory.md").write_text(memory, encoding="utf-8")
        prompts = self._prompts(project, book, manifest, sources, recent, run)
        for name, text in prompts.items():
            (run / f"{name}.md").write_text(text, encoding="utf-8")
            if name in ("author_room", "scene_seed"):
                (run / f"{name}.prompt.md").write_text(text, encoding="utf-8")
        return run

    def _prompts(
        self, project: Path, book: dict, manifest: dict,
        sources: list[Path], recent: list[Path], run: Path,
    ) -> dict[str, str]:
        source_list = "\n".join(f"- `{p.resolve()}`" for p in sources)
        recent_list = "\n".join(f"- `{p.resolve()}`" for p in recent) or "- 无历史正文"
        number = manifest["chapter"]
        plan = plan_path(self.root, project, number).resolve()
        thread_dir = project / "character_threads" / f"{number:04d}"
        director = director_prompt(self.root, project, number, (
            f"作品：{book['title']}。保持人物独立行动与既有时间、空间、承诺连续；"
            "本章若跨过固定增层时刻，章节合同须明确增层及现场后果。"
        ))
        if manifest["book_id"] == "night-floor":
            director += f"""
读取 `{project / 'timeline_state.json'}`。章节合同 JSON 另须加入 story_clock 对象：
{{"start_day": 整数, "end_day": 整数, "start_after_2347": true或false,
"end_after_2347": true或false, "start_floor": 整数, "end_floor": 整数,
"crossed_2347": 从上一章终点到本章终点经过的次数}}。
故事日从首次增层当天为第 1 天；当日 23:47 前最高楼层为 6+故事日-1，之后再加一层。
不能用章节号代替故事日；有时间跳跃也要计算其间每个 23:47。
"""
        memory = run / "story_memory.md"
        recall = f"先读 `{memory}`，按原句复核人物所知与上章未决事项。" if memory.exists() else ""
        director += f"""
{recall}
先比较两种可能的推进方式，选一条能改变人物下一步行动的线写进合同。若删掉一场戏后读者的判断与人物的选择都不变，合并或省掉它。旧疑问得到什么回应，新疑问由哪一个可见后果引出？不增加合同字段。
"""
        characters = f"""# 人物独立故事线

先读 `{plan}`、作品资料和最近正文：
{source_list}
{recent_list}

{recall}
读 `{run / 'cast_memory.md'}`，对照人物最后一次参与和事情最新进展。若两者不同，找出传话、亲见或仍不知情的依据。
遇到关键决定，交代这个人凭什么知道、哪一步只有别人能办、等不到答复时他自己能先做什么。让信息传递有具体来源，允许人物误判；互相矛盾的证词分别保留，不能替人物读大纲。
再读 `shared/parallel_character_pipeline.md`。检索本书 `character_threads/` 中每位出场人物最近一次私线，区分人物知道的事实与读者知道的事实。
为本章全部有戏份人物创建 `{thread_dir}`，写 `00-cast.md`、每人独立的 `序号-人物名.md` 和 `interaction_map.md`。名单使用 `## 角色名单`，每人一行 `- 人物名：本章身份与目标`。
每条私线写明故事日与时刻、地点、个人目标、已知与未知、独立行动、代价及下一步；交织表按时间排序。
此阶段不得写正式正文。`state_update.md` 留给成稿后的回写阶段。
把章节合同的 `viewpoint_contract` 原文抄到 `interaction_map.md` 首部，格式必须是 `**视角合同**：原文`。交织表每个主角不在场的重要行动都要注明采用获报或明确分场；不能另定与合同相反的视角规则。
"""
        clock_check = (
            "先按 timeline.md 核对本章开始和结束的故事日、跨过的 23:47、当时最高楼层，"
            "并把人物说的‘明天’‘后天’换成故事日；若跨过 23:47，正文必须交代新增楼层。"
            if manifest["book_id"] == "night-floor" else ""
        )
        room = f"""# 作者房间：先活一遍，再决定怎么写

作品：{book['title']}；章节：{manifest['chapter']}。

你不是提示词执行器。你要像一个长期写中国故事的作者，先理解这一章的人为什么此刻来到这里、各自还要过自己的生活、彼此有什么说不出口的顾虑，再决定这章怎样发生。

先读 `{run / "scene_lessons.json"}` 中按场景词匹配的本书经验。只在适用条件吻合时参考，核对误用边界；不得把经验当作剧情事实或台词模板。
先读取本章简要写作依据 `{run / 'prose_brief.md'}` 与人物私线 `{thread_dir}`；再读取这些资料：
- `{run / 'cast_memory.md'}`，核对人物行动有没有用到尚未传给他的消息。
{source_list}

最近正文：
{recent_list}

{clock_check}

另读 `shared/writing_playbook.md`、`shared/narrative_prose_foundation.md`、`shared/chinese_corpus_registry.md`，只提取判断，不复制原文，不把研究结论变成台词规则。

请写 `{run / 'author_room.md'}`。它不是提纲，也不是表格。用自然语言记录：

- 这一章每个人在主线之外本来要做什么；
- 他们带着什么旧经验、关系债和现实压力进入现场；
- 如果主角迟到十分钟，谁会先行动，谁会因此改主意？只把实际选中的行动留在场景里；
- 场景里谁想把事情办成，谁想把事情拖住，谁在保护什么；
- 哪些话大家心里明白但不会当面说；
- 场景会怎样在办事、帮忙、推诿、误会或冲突中自然变形；
- 本章结束后，哪些人的生活和关系真的改变了。

不要设计固定对白，不要列“人物应该说什么”，不要把人物属性写成标签。先让人物在没有主角帮助时各自行动，再让他们相遇。
"""
        latest_chapter = f"`{recent[-1].resolve()}`" if recent else "无历史正文"
        seed = f"""# 场景粗稿：先找到小说的声音

读取 `{run / 'author_room.md'}`、`{run / 'prose_brief.md'}`、本章人物私线和最近一章正文（{latest_chapter}）。写入 `{run / 'scene_seed.md'}`。
只写约 400—800 汉字的小说正文片段，不写提纲、分析、人物卡、解释或审稿意见。让人物在现场做事、互相说话；可以粗糙，但要有可继续扩写的动作、语气和关系。不要试图在这几百字里塞进全章所有事件。
一句对白若同时交代眼前动作、将来安排和对别人的要求，先只保留此刻最需要对方回应的一件事；其余让动作或后续场景承担。不要为了给扩写阶段留事实而让人物报清单。
写交接时分清新到场的听者与一直在场的读者。听者确实需要知道的事可以说，但已演过的争论不必重演。让对方的一个具体误会或选择改变下一步，不要用逐项问答复述整场。
这份粗稿只为下一次独立调用提供真实的叙述起点；章节合同由后续事实核对把关。
"""
        draft = f"""# 从场景粗稿扩成完整章节

只读取 `{run / 'scene_seed.md'}`、`{run / 'prose_brief.md'}`，以及存在时的 `{run / 'approved_overview.md'}`。作者确认的总览是本次扩写的情节与人物意图依据；若它修正了粗稿中的安排，以总览为准。不要读取章节合同、作者房间、人物私线、风格规则、反馈知识库或审稿提示。

以粗稿已经建立的人物口气、动作顺序和叙述节奏为起点，写成完整章节。自然补足场景、因果和后果。事实边界只用于防止写错，不要把它们逐条改写成台词或说明。

人物可以误会、绕开、改口、沉默，也可以暂时只顾自己的事。不要为了覆盖规划条目让他们轮流汇报情况。

保存 `{run / 'candidate.md'}`，只含标题和正文；另存 `{run / 'state_delta.json'}`，记录本章真实改变。不要读取 reader.md，不要边写边自评。
"""
        if manifest.get("original_chapter"):
            reference = manifest["original_chapter"]
            rewrite_note = (f"\n本次是批量重写。先阅读原第 {number} 章 `{reference}`：保留仍有效的人物、伏笔和场景成果，"
                            "把不符合当前设定、时间线或读感的部分重新创作。原文是参考材料，不能压过新章节合同和此前已重写的章节。\n")
            director += rewrite_note
            room += rewrite_note
            seed += rewrite_note
        edit = f"""# 深层编辑：保留故事，恢复人的生活

只读取 `{run / 'candidate.md'}`、`{run / 'scene_seed.md'}`、`{run / 'prose_brief.md'}`，以及存在时的 `{run / 'approved_overview.md'}`。若作者确认的总览改动了情节，以总览为准。事实核对另有独立阶段。

不要做表面口语润色。检查每个关键场景：人物是否真的带着自己的生活进入；是否先处理了眼前的事、物品、面子或边界；是否把只有作者知道的信息提前说完；是否所有人都在高效配合剧情；是否有一句话只是为了传递设定。
修订场景时遵守 `viewpoint_contract`，不要把原本获报的行动改成无标记的楼内镜头，也不要让主角在分场后忽然知道未获报的细节。

逐句检查关键对白：这句话是对谁说的，此刻想让对方做什么，删掉后人物反应或关系会不会改变。熟人互相帮忙不等于必须说俏皮话；只为显得熟络的机锋应删掉。人物已看到的动作和结果，不要再由另一人完整口播成维修步骤、办事流程或整齐的三段说明；保留对方此刻确实需要听到的信息即可。
特别检查同一句话是否塞进两件以上互不依赖的交代，例如手上物件、晚上的去处、对别人东西的要求。逐项问听者现在是否需要知道；不需要的留在动作、停顿或后续对话中。

只改会破坏中国读者现场感的地方，同时保留情节、人物选择、事实变化和原创表达。把假对白改成真实交涉，把解释还给动作、停顿、关系和后果。修订后再读一遍新写的对白，确认没有把原句改成操作播报。不要统一人物口吻，不要强行增加“嗯、啊、您、吧”。

不要调用工具修改任何文件。最终回复只输出完整修订后的 Markdown 章节，从 `# 标题` 开始，保留完整正文，不加说明或代码围栏。系统会检查并一次性替换候选稿。
"""
        reader = f"""# 陌生中国读者：只判断读感，不替作者改写

只读取 `{run / 'candidate.md'}`。

请以一个真正读中国网文的读者判断：人物是否像在过自己的日子，而不是等剧情发问；场景里的办事、交易、帮忙、推诿和冲突是否可信；人物关系是否能从动作、称呼、避答和让步中看出来；对白是否像演员能自然说出来；哪些地方像翻译、客服、会议纪要或作者把信息塞进人物嘴里。

特别留意两种出戏对白：没有眼前目的、只为表现熟络而硬造的俏皮话或机锋；把读者已看见的动作与结果重新说成操作说明、流程交接或完整的信息清单。对每处可疑台词，结合说话对象和下一步反应判断：删掉它是否几乎不影响现场？人物会不会真在这个时候对这个人说这句话？也检查同一信息是否在章内反复口播。不要仅因整章其他部分可信，就放过具体的假对白。
即使一句话里的每个事实都正确，也要检查它是否把眼前动作、未来去向、对人的要求连续说全，像人物状态表。若听者此刻只需回应其中一件事，余下部分可由动作或后来冲突呈现，应列入 blocking 并指出多余交代。

另用 reader_response 对象记录 expectation（读到开头想知道什么）、payoff（哪一处改变了判断，附原句）、next（还想追什么或为什么不想追）。没有依据就留空，追读偏好本身不阻塞归档。
把明显破坏人物或现场可信度的具体句子列入 blocking，触发返修；轻微卡顿列入 nonblocking。每项引用原句并说明它为什么不像此人此刻会说的话。不要因为个人偏好要求方言、网络梗或更短句，也不要把必要的安全提醒和现实办事信息一概判错。结果写入 `{run / 'reader_review.json'}`。
"""
        continuity = f"""# 成稿后连续性审查与人物状态回写

读取 `{run / 'candidate.md'}`、`{plan}`、`{thread_dir}`、作品时间线、前一章和 `shared/parallel_character_pipeline.md`。若存在 `{run / 'approved_overview.md'}`，也要读取；作者确认的总览可修正章节合同里的场景安排、人物选择和当章回报，但不能推翻既有世界规则、已发生事实、时间线与人物知情边界。
按正文真实发生的事更新 `{thread_dir / 'state_update.md'}`，逐人记录结尾时间地点、资源、知识、关系、承诺、秘密和下一步；未写进正文的私线标为读者未见。
逐项核对 `{thread_dir / '00-cast.md'}` 的角色名单：state_update.md 必须逐字写出名单中的每个角色名；如果名单用“现场民警”等群称而正文区分个人，先写该群称的综合状态，再分别写每个人的状态。不得遗漏名单角色。
写 `{run / 'continuity_review.json'}`，将下文各项审查结果合并进同一个 JSON 对象。数组按实际内容填写：
{{"chapter": {number}, "blocking": [], "evidence": {{"begin": "正文原句", "end": "正文原句"}},
"handoff_facts": [{{"fact": "当章结果或未完承诺", "quote": "正文原句", "status": "completed或pending"}}],
"story_events": [], "lesson_review": [],
"next_hook": "依据最终正文写给下一章的事实与待办", "unresolved": ["仍未解决的具体事项"]}}
handoff_facts 只记能由原句证实的已完成结果（completed）和明确待办（pending）。人物可能采取的行动只放在 story_events 的可选 initiative 中，不能当作承诺写进接力。
发现正文违反既有世界规则、上一章已发生事实、故事时钟、人物实际知情边界，或没有兑现作者确认总览（无总览时为章节合同）的核心选择与读者回报时，把具体问题写入 blocking，不得替正文补事实。
章节合同与人物交织表中的送货时刻、物品摆放、人物到场和消息传递是写前设想；正文若换了合理做法，但核心冲突、选择、回报和时间线仍成立，不要因未逐项照演而阻塞。人物状态只记正文实际发生与实际获知，未发生的设想留在“读者未见”。
另核对章节合同的 `viewpoint_contract`、交织表与正文：主角离场后的关键行动究竟是获报还是明确分场，分场后主角知道的内容有无越界。只有视角边界真的被突破才写入 blocking；交织表预定的非关键消息未传递，不构成视角违约。
"""
        if manifest["book_id"] == "night-floor":
            continuity += f"""
另写 `{run / 'chronology.json'}`：
{{"chapter": {number}, "start_day": 整数, "end_day": 整数, "start_after_2347": true或false, "end_after_2347": true或false,
"start_floor": 整数, "end_floor": 整数,
"crossed_2347": 整数, "events": [{{"day": 整数, "floor": 整数, "quote": "正文中新增楼层的原句"}}],
"start_quote": "正文开头的时间依据原句", "end_quote": "正文结尾的时间依据原句"}}
故事日从首次增层当天为第 1 天；每天 23:47 必增一层。先读取 `{project / 'timeline_state.json'}` 的上一章终点，crossed_2347 是从上一章终点到本章终点经过的次数；events 应逐次写出正文中明确交代的新楼层。引用必须来自候选正文；不确定故事日或跨夜次数就写入 blocking，不能猜。
"""
        continuity += f"\n完整索引路径 `{run / 'story_arcs.json'}`。\n" + EVENT_CONTRACT
        if (run / "recent_rhythm.md").is_file():
            director += f"\n读 `{run / 'recent_rhythm.md'}` 判断前几章有没有把同一个疑问反复推迟。读感只作创作参考。\n"
            phrases = [line for line in _read(run / "recent_rhythm.md").splitlines()
                       if line.startswith("以下片段在第")]
            if phrases:
                edit += "\n近期正文中的重复片段，先判断是否承担新的信息或情绪变化再决定保留。\n" + "\n".join(phrases)
        revisions = speaker_revision_chapters(project, number)
        if len(revisions) >= 2:
            # Keep private revision notes and old dialogue out of the model context.
            chapters = "、".join(map(str, revisions))
            cue = f"\n本书第{chapters}章曾因对白归属不清改稿。"
            draft += cue + "连续问答或第三人插话时，在容易认错人的换人处，先用称谓或现场已有的动作带出台词。归属清楚的短答保留原节奏。\n"
            edit += cue + "遮住后文逐句读，检查读者听到台词时能否认出谁在说、问的是谁。只修需要回读的地方，别逐句加“某某说”或硬塞动作。\n"
            reader += "\n连续对白中，若要回读才能分清谁在说话，请引用发生歧义的原句并指出可能的两个说话人。不要仅因缺少提示语判错。\n"
        reader += READER_GUIDE
        director += DIRECTOR_GUIDE
        characters += CHARACTER_GUIDE
        continuity += CONTINUITY_GUIDE
        continuity += f"\n本章推荐经验路径 `{run / 'scene_lessons.json'}`。\n" + LESSON_GUIDE
        return {"director": director, "characters": characters, "author_room": room, "scene_seed": seed,
                "draft": draft, "deep_edit": edit, "reader": reader, "continuity": continuity}

    def write_prose_brief(self, run: Path) -> Path:
        """Give the prose call a small factual boundary without planning prose."""
        manifest = _json(run / "manifest.json")
        plan = _json(plan_path(self.root, Path(manifest["project"]), manifest["chapter"]))
        book_id = manifest.get("book_id", "")
        index = run / "story_arcs.json"
        memory = cast_memory(_json(index) if index.exists() else {}, plan, manifest["chapter"])
        (run / "cast_memory.md").write_text(memory + "\n", encoding="utf-8")
        lessons = relevant_lessons(Path(manifest["project"]), book_id, plan,
                                   paused=paused_keys(self.root, book_id))
        (run / "scene_lessons.json").write_text(json.dumps(lessons, ensure_ascii=False, indent=2), encoding="utf-8")
        facts = [f"# 第 {manifest['chapter']} 章简要写作依据",
                 "以下只确定故事方向与事实边界，不要求逐项写进正文或对白。"]
        for key, label in (
            ("immediate_goal", "眼前目标"), ("central_choice", "关键选择"),
            ("viewpoint_contract", "视角边界"),
        ):
            value = plan.get(key)
            if isinstance(value, str) and value.strip():
                facts.append(f"- {label}：{value.strip()}")
        payoff = plan.get("reader_payoff") or {}
        if isinstance(payoff, dict) and isinstance(payoff.get("on_page_event"), str):
            facts.append(f"- 当章可见回报：{payoff['on_page_event'].strip()}")
        clock = plan.get("story_clock")
        if isinstance(clock, dict):
            facts.append("- 时间与最高楼层：" + json.dumps(clock, ensure_ascii=False))
        recent = manifest.get("recent_chapters", [])
        if recent:
            latest = Path(recent[-1]).read_text(encoding="utf-8-sig").split("\n---", 1)[0]
            facts.extend(("", "## 上章结尾参考", latest[-900:]))
        path = run / "prose_brief.md"
        path.write_text("\n".join(facts).strip() + "\n", encoding="utf-8")
        return path
