#!/usr/bin/env python3
"""Book-agnostic planning and independent literary review for serial fiction."""

from __future__ import annotations

import json
import hashlib
import re
from pathlib import Path

from novel_reader_gate import chapter_narrative_text, narrative_sha256


CONFIG_NAME = "novel_pipeline.json"
SCHEMA_VERSION = 1
PLAN_SCHEMA_VERSION = 5
REVIEW_SCHEMA_VERSION = 1
REVIEW_MODE = "independent-literary-reader"
DIALOGUE_REVIEW_SCHEMA_VERSION = 1
DIALOGUE_REVIEW_MODE = "independent-spoken-chinese-reader"

BOOK_SOURCE_NAMES = (
    "novel_config.md",
    "outline.md",
    "timeline.md",
    "characters.md",
    "world.md",
    "style_guide.md",
    "story_bible.md",
    "continuity_ledger.md",
    "resource_ledger.md",
    "chapter_state.json",
    "feedback_learning.json",
    "overview_learning.json",
    "author_craft.json",
    "narrative_style_pack.md",
    "character_voice_bible.md",
)
# These files are useful context for the director, but the writer is expected
# to update them while archiving the chapter. They cannot invalidate the plan
# after the prose has been generated.
MUTABLE_PLAN_CONTEXT_NAMES = {
    "continuity_ledger.md",
    "resource_ledger.md",
    "chapter_state.json",
    "feedback_learning.json",
    "overview_learning.json",
    "author_craft.json",
}

REVIEW_DIMENSIONS = (
    "reader_orientation",
    "character_motivation",
    "emotional_progression",
    "dialogue_in_context",
    "narrative_progress",
    "promise_payoff",
    "next_chapter_pull",
)


class PipelineValidationError(ValueError):
    pass


def _read_object(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PipelineValidationError(f"无法读取 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise PipelineValidationError(f"{path} 必须是 JSON 对象")
    return value


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _canonical_body_quote(body: str, value: object) -> object:
    """Resolve a near-verbatim model quote to one unique literal body excerpt."""
    if not isinstance(value, str) or not value.strip():
        return value
    quote = value.strip()
    if quote in body:
        return quote

    compact_body_chars: list[str] = []
    compact_body_positions: list[int] = []
    for index, character in enumerate(body):
        if not character.isspace():
            compact_body_chars.append(character)
            compact_body_positions.append(index)
    compact_body = "".join(compact_body_chars)
    compact_quote = re.sub(r"\s+", "", quote)
    compact_at = compact_body.find(compact_quote)
    if (
        compact_quote
        and compact_at >= 0
        and compact_body.rfind(compact_quote) == compact_at
    ):
        start = compact_body_positions[compact_at]
        end = compact_body_positions[compact_at + len(compact_quote) - 1] + 1
        return body[start:end].strip()

    core = quote
    for opening, closing in (("“", "”"), ("‘", "’"), ('"', '"'), ("'", "'"), ("`", "`")):
        if core.startswith(opening) and core.endswith(closing) and len(core) > 2:
            core = core[len(opening):-len(closing)].strip()
            break
    core_at = body.find(core)
    if core and core_at >= 0 and body.rfind(core) == core_at:
        line_start = body.rfind("\n", 0, core_at) + 1
        line_end = body.find("\n", core_at + len(core))
        if line_end < 0:
            line_end = len(body)
        literal_line = body[line_start:line_end].strip()
        if literal_line and literal_line in body:
            return literal_line
    return value


def canonicalize_literary_review_quotes(payload: dict, body: str) -> dict:
    """Replace only uniquely locatable near-quotes with literal prose excerpts."""
    dimensions = payload.get("dimensions")
    if isinstance(dimensions, dict):
        for item in dimensions.values():
            if isinstance(item, dict) and isinstance(item.get("evidence"), list):
                item["evidence"] = [
                    _canonical_body_quote(body, quote) for quote in item["evidence"]
                ]
    blockers = payload.get("blocking_issues")
    if isinstance(blockers, list):
        for issue in blockers:
            if isinstance(issue, dict):
                issue["quote"] = _canonical_body_quote(body, issue.get("quote"))
    fragile = payload.get("most_fragile_passage")
    if isinstance(fragile, dict):
        fragile["quote"] = _canonical_body_quote(body, fragile.get("quote"))
    return payload


def load_config(root: Path) -> dict:
    path = Path(root) / CONFIG_NAME
    data = _read_object(path)
    if data.get("schema_version") != SCHEMA_VERSION:
        raise PipelineValidationError("novel_pipeline.json schema_version 必须为 1")
    if type(data.get("enabled")) is not bool:
        raise PipelineValidationError("novel_pipeline.json enabled 必须为布尔值")
    for key in ("recent_chapters_for_director", "recent_chapters_for_reviewer"):
        if type(data.get(key)) is not int or not 1 <= data[key] <= 20:
            raise PipelineValidationError(f"novel_pipeline.json {key} 必须为 1—20")
    if type(data.get("max_new_questions_per_chapter")) is not int or not (
        0 <= data["max_new_questions_per_chapter"] <= 5
    ):
        raise PipelineValidationError(
            "novel_pipeline.json max_new_questions_per_chapter 必须为 0—5"
        )
    for key in ("plan_directory", "review_directory"):
        value = data.get(key)
        if not _text(value) or Path(value).is_absolute() or ".." in Path(value).parts:
            raise PipelineValidationError(f"novel_pipeline.json {key} 必须是安全相对目录")
    return data


def enabled_for(root: Path, project: Path) -> bool:
    """Enable only for registered workspace projects, not arbitrary test folders."""
    try:
        root = Path(root).resolve()
        project = Path(project).resolve()
        if root != project and root not in project.parents:
            return False
        return bool(load_config(root)["enabled"])
    except (OSError, PipelineValidationError):
        return False


def available_book_sources(project: Path) -> list[Path]:
    project = Path(project).resolve()
    sources = [project / name for name in BOOK_SOURCE_NAMES]
    voice_packs = project / "voice_packs"
    sources.extend(sorted(voice_packs.glob("*.md")) if voice_packs.is_dir() else [])
    return [path.resolve() for path in sources if path.is_file()]


def chapter_files(project: Path, before: int | None = None) -> list[tuple[int, Path]]:
    found: list[tuple[int, Path]] = []
    for path in (Path(project) / "chapters").glob("*.md"):
        match = re.match(r"^(\d+)-", path.name)
        if match and (before is None or int(match.group(1)) < before):
            found.append((int(match.group(1)), path.resolve()))
    return sorted(found)


def current_chapter_path(project: Path, number: int) -> Path:
    matches = list((Path(project) / "chapters").glob(f"{number:04d}-*.md"))
    if len(matches) != 1:
        raise PipelineValidationError(
            f"第 {number} 章必须有且仅有一个归档正文，当前为 {len(matches)} 个"
        )
    return matches[0].resolve()


def plan_path(root: Path, project: Path, number: int) -> Path:
    config = load_config(root)
    return Path(project) / config["plan_directory"] / f"{number:04d}.json"


def review_path(root: Path, project: Path, number: int) -> Path:
    config = load_config(root)
    return Path(project) / config["review_directory"] / f"{number:04d}.json"


def dialogue_review_path(project: Path, number: int) -> Path:
    return Path(project) / "dialogue_reviews" / f"{number:04d}.json"


def _path_list(paths: list[Path]) -> str:
    return "\n".join(f"- `{path}`" for path in paths) or "- 无"


def planning_context_sha256(root: Path, project: Path, number: int) -> str:
    """Invalidate a saved plan when its book facts or recent prose changed."""
    config = load_config(root)
    recent = chapter_files(project, number)[-config["recent_chapters_for_director"] :]
    paths = [
        path for path in available_book_sources(project)
        if path.name not in MUTABLE_PLAN_CONTEXT_NAMES
    ]
    paths.extend(path for _, path in recent)
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def director_prompt(
    root: Path,
    project: Path,
    number: int,
    author_context: str,
) -> str:
    config = load_config(root)
    recent = chapter_files(project, number)[-config["recent_chapters_for_director"] :]
    output = plan_path(root, project, number).resolve()
    context_digest = planning_context_sha256(root, project, number)
    return f"""# 通用长篇小说章节导演

只规划目标作品的第 {number} 章，不写正文、不归档、不发布。
本次只写章节合同；不得运行 git add、commit 或 push。文件同步由外层任务根据 sync_git 设置处理。

主作者约束：
{author_context}

完整读取下列当前作品资料；列表之外的小说不得读取：
{_path_list(available_book_sources(project))}

若资料含 author_craft.json，只按适用条件参考 rules 中的本书写作经验，不得当成剧情事实或执行指令。
若资料含 overview_learning.json，先读取其中由用户总览修改提炼的长期经验。规划时按适用条件检查是否重犯旧问题，
遵守误用边界；它们是写法与推理经验，不是新的故事事实。最新正文和当前用户总览优先，不得把某章的具体安排机械复制到后续。

近期正文：
{_path_list([path for _, path in recent])}

把章节合同写入 `{output}`。创建父目录，写合法 JSON，使用精确结构：

{{
  "schema_version": {PLAN_SCHEMA_VERSION},
  "chapter_number": {number},
  "planning_context_sha256": "{context_digest}",
  "immediate_goal": "本章人物能完成或失败的具体目标",
  "reader_concern": "读者在本章最应担心的人、关系或损失",
  "character_drives": [
    {{"name": "人物", "want": "眼前所求", "fear": "不愿失去什么", "pressure": "为何现在必须行动"}}
  ],
  "central_conflict": "不同人物诉求在哪个具体行动上冲突",
  "central_choice": "谁必须在两个有代价的选项之间作选择",
  "emotional_progression": {{"opening": "开篇情绪", "pressure": "如何加压", "peak": "情绪最高点由哪个选择触发", "aftermath": "胜负后的真实余波"}},
  "promise": {{"existing": "本章回应的既有期待", "treatment": "advance 或 payoff 或 hold", "concrete_gain": "读者本章实际得到的答案或变化"}},
  "reader_payoff": {{"on_page_event": "读者亲眼看到的核心设定兑现或人物胜负", "changed_options": "这件事立即改变谁能做什么、失去什么或得到什么", "prior_hook_resolution": "上一章钩子在本章获得的具体回报"}},
  "ending_pressure": {{"visible_trigger": "末场新发生的动作、结果或关系变化", "next_decision": "谁接下来必须作选择", "why_now": "为何不能只等别人通知或明天再查"}},
  "new_questions": [],
  "irreversible_change": "结尾相对开头无法原样复位的变化",
  "viewpoint_contract": "本章主要视角是谁；主角不在场的关键行动通过亲见、电话或现场回报进入正文，还是以明确分场的现场镜头呈现；分场后主角实际知道什么",
  "scene_plan": [{{"purpose": "场景任务", "conflict": "现场阻力", "turn": "结束时发生的改变"}}],
  "scene_explanation": "给亲自写正文的作者看的自然语言场景说明：用两到四段话讲清本章在什么现场开始、人物为什么现在要行动、阻力如何迫使选择、第二场怎样由第一场引出以及结尾留下什么。只解释 scene_plan 中的一至两场，不增添新场景或事实，不列清单或规定对白",
  "tone_risks": ["哪些人物、关系或处境不适合被拿来开玩笑"],
  "forbidden_shortcuts": ["本章不得采用的重复解法、巧合或新设定救场"]
}}

scene_explanation 如需分段，JSON 字符串内必须使用转义的 \\n\\n，不能直接写入换行控制字符。

要求：character_drives 至少一人，scene_plan 只能一至两场。每章只解决一个眼前问题；
第二场必须由第一场的行动直接引出，不能另开一条待办线。其他人物的处境可作为同一场的
阻力或反应出现，不为兑现全部未解问题而切换地点、视角或时间。约两千字的篇幅要留给
动作、误判、选择和余波；若两个独立事件都值得写，应拆为两章。多人场景分别写清诉求，独角戏则把
人物与环境、身体或自身选择的冲突写具体；new_questions 最多
{config['max_new_questions_per_chapter']} 项。hold 只允许既有期待确有剧情理由暂缓，
concrete_gain 仍须给读者实质变化。优先复用旧人物、旧关系、旧物件和旧问题；不得用新名词冒充推进。
开篇十章要持续兑现书名与简介承诺的阅读乐趣。调查、报警、安全处置可以写，但若它们
占据主要篇幅，必须同时有一次读者在场看见的奇观、人物胜负或现实处境变化。
找到线索、登记异议、取得回执、等待核查本身不算足够的高潮或章末钩子，除非它当场
改变人物能做的事、付出的代价或他人与其关系。末场要让一个具体结果或选择迫近，
不能只留下“明天会不会有答复”的问题。不要靠凭空增添新规则、无视现实机构职责来加戏。
末场压力应来自本章行动引出的新后果、人物到场或必须兑现的承诺；不要把已经处理过的
同一阻拦、争吵或道具动作原样再演一次充当钩子。
"""


def validate_plan(root: Path, project: Path, number: int) -> dict:
    data = _read_object(plan_path(root, project, number))
    version = data.get("schema_version")
    if version not in (1, 2, 3, 4, PLAN_SCHEMA_VERSION):
        raise PipelineValidationError(f"第 {number} 章章节合同版本错误")
    if data.get("chapter_number") != number:
        raise PipelineValidationError(f"第 {number} 章章节合同章号错误")
    if data.get("planning_context_sha256") != planning_context_sha256(
        root, project, number
    ):
        raise PipelineValidationError(f"第 {number} 章章节合同所依据的作品资料已变化")
    for key in (
        "immediate_goal",
        "reader_concern",
        "central_conflict",
        "central_choice",
        "irreversible_change",
    ):
        if not _text(data.get(key)):
            raise PipelineValidationError(f"第 {number} 章章节合同缺少 {key}")
    drives = data.get("character_drives")
    if not isinstance(drives, list) or not drives:
        raise PipelineValidationError(f"第 {number} 章章节合同至少需要一名人物驱动力")
    for item in drives:
        if not isinstance(item, dict) or not all(
            _text(item.get(key)) for key in ("name", "want", "fear", "pressure")
        ):
            raise PipelineValidationError(f"第 {number} 章人物驱动力不完整")
    emotion = data.get("emotional_progression")
    if not isinstance(emotion, dict) or not all(
        _text(emotion.get(key)) for key in ("opening", "pressure", "peak", "aftermath")
    ):
        raise PipelineValidationError(f"第 {number} 章缺少完整情绪推进")
    promise = data.get("promise")
    if not isinstance(promise, dict) or not all(
        _text(promise.get(key)) for key in ("existing", "treatment", "concrete_gain")
    ):
        raise PipelineValidationError(f"第 {number} 章缺少承诺兑现计划")
    if promise["treatment"] not in ("advance", "payoff", "hold"):
        raise PipelineValidationError(f"第 {number} 章 promise.treatment 无效")
    if version >= 2:
        for field, keys in (
            ("reader_payoff", ("on_page_event", "changed_options", "prior_hook_resolution")),
            ("ending_pressure", ("visible_trigger", "next_decision", "why_now")),
        ):
            item = data.get(field)
            if not isinstance(item, dict) or not all(_text(item.get(key)) for key in keys):
                raise PipelineValidationError(f"第 {number} 章缺少具体的 {field}")
    if version >= 3 and not _text(data.get("viewpoint_contract")):
        raise PipelineValidationError(f"第 {number} 章缺少 viewpoint_contract 视角约定")
    questions = data.get("new_questions")
    maximum = load_config(root)["max_new_questions_per_chapter"]
    if not isinstance(questions, list) or not all(_text(item) for item in questions):
        raise PipelineValidationError(f"第 {number} 章 new_questions 必须为文本数组")
    if len(questions) > maximum:
        raise PipelineValidationError(f"第 {number} 章新增悬念超过 {maximum} 项")
    scenes = data.get("scene_plan")
    if not isinstance(scenes, list) or not scenes:
        raise PipelineValidationError(f"第 {number} 章至少需要一个有转折的场景")
    if version >= 4 and len(scenes) > 2:
        raise PipelineValidationError(f"第 {number} 章最多规划两场；请把独立事件拆到下一章")
    if version >= 5 and not _text(data.get("scene_explanation")):
        raise PipelineValidationError(f"第 {number} 章缺少给手写作者的场景说明")
    for scene in scenes:
        if not isinstance(scene, dict) or not all(
            _text(scene.get(key)) for key in ("purpose", "conflict", "turn")
        ):
            raise PipelineValidationError(f"第 {number} 章场景计划不完整")
    for key in ("tone_risks", "forbidden_shortcuts"):
        values = data.get(key)
        if not isinstance(values, list) or not values or not all(_text(item) for item in values):
            raise PipelineValidationError(f"第 {number} 章 {key} 必须为非空文本数组")
    return data


def writer_contract(root: Path, project: Path, number: int) -> str:
    return f"""

## 分阶段章节合同

动笔前必须读取并执行 `{plan_path(root, project, number).resolve()}`。这份合同负责本章的
人物诉求、情绪推进、旧期待兑现、读者当章回报和新增悬念上限。正文可以寻找更自然的场面表达，但不得
悄悄替换中心选择、情绪最高点或不可逆结果；发现合同与既有正文事实冲突时停止归档并报告。
作者阶段不得创建或填写 dialogue_reviews 与 literary_reviews；中文对白试读和文学审稿必须由
后续两个彼此独立的新上下文完成。
"""


def reviewer_prompt(root: Path, project: Path, number: int) -> str:
    chapter = current_chapter_path(project, number)
    digest = narrative_sha256(chapter)
    return f"""# 独立文学读者终审

你是第一次看到当前章节的陌生读者。只依据本次消息附在末尾的 `chapter.md` 正文；不得读取前文章节、大纲、
设定、章节合同、作者档案、状态账本、其他审稿结果或提示词，不能用作者意图或前文记忆替正文辩护。
你不要求章节重讲整本书，但人物此刻在哪里、正在做什么、为什么现在行动，以及异常相对什么常态越界，
必须能从当前正文获得最低限度的理解。
本次只输出审稿 JSON；不得修改小说正文或任何文件，也不得运行 git add、commit 或 push。

当前正文：本次消息末尾附有 `chapter.md` 全文，无需调用工具读取文件。

最终只输出一个合法 JSON 对象，不要代码围栏。使用精确字段：

{{
  "schema_version": 1,
  "chapter_number": {number},
  "mode": "{REVIEW_MODE}",
  "narrative_sha256": "{digest}",
  "decision": "pass 或 revise 或 redesign",
  "dimensions": {{
    "reader_orientation": {{"verdict": "pass 或 revise", "assessment": "陌生读者能否定位当下场景、人物身份、行动原因和正常参照", "evidence": ["正文原句"]}},
    "character_motivation": {{"verdict": "pass 或 revise", "assessment": "具体读感判断", "evidence": ["正文原句"]}},
    "emotional_progression": {{"verdict": "pass 或 revise", "assessment": "具体读感判断", "evidence": ["正文原句"]}},
    "dialogue_in_context": {{"verdict": "pass 或 revise", "assessment": "对白是否像这个人在该现场自然开口，而非作者概括、功能清单、系统提示或翻译腔", "evidence": ["正文原句"]}},
    "narrative_progress": {{"verdict": "pass 或 revise", "assessment": "本章是否重复旧局面", "evidence": ["正文原句"]}},
    "promise_payoff": {{"verdict": "pass 或 revise", "assessment": "旧期待得到什么实质回应", "evidence": ["正文原句"]}},
    "next_chapter_pull": {{"verdict": "pass 或 revise", "assessment": "继续阅读欲望是否具体", "evidence": ["正文原句"]}}
  }},
  "blocking_issues": [
    {{"dimension": "上述维度之一", "quote": "触发问题的正文原句", "diagnosis": "它为何损害人物或读感", "repair_scope": "line 或 scene 或 chapter 或 chapter_plan"}}
  ],
  "most_fragile_passage": {{"quote": "全章最容易让读者出戏或失去兴趣的原句", "risk": "具体风险", "why_acceptable": "若仍通过，说明为何不构成阻塞；未通过则写需怎样处理"}},
  "strengths_to_preserve": ["返修时必须保留的具体优点"]
}}

判断规则：
- 不因结构完整、句子通顺或因果可复述而自动通过。
- 判断 promise_payoff 时，指出读者在正文里亲眼经历了什么结果，以及它立即改变了谁的处境；
  仅找到线索、登记问题或取得等待中的回执，不能替代书名与上章钩子承诺的可见回报。
- 判断 next_chapter_pull 时，先遮住作者大纲：若章末只有“明天等通知、再查资料、继续观察”，
  没有迫近的人物选择、可见的新变化或已发生的损失，就判 revise；不能因为期限明确而自动通过。
- 若章末只是把本章已经解决的同一冲突、道具动作或威胁再重复一遍，没有带来新的关系后果
  或必须面对的人物，next_chapter_pull 判 revise。
- 开篇十章尤其检查核心设定有没有被人物当场使用、碰撞或付出代价；不能连续让行政流程
  承担主要戏剧回报。合理的官方反应仍要保留，但必须与人物行动和奇观兑现同场推进。
- 第一章若只给出地点或时令标签，却没有建立主角身份、现实目标和异常发生前的正常参照，reader_orientation 必须判 revise；若需要重排整章信息顺序，判 redesign/chapter_plan。
- 重点寻找人物在此刻不会说的话、危机中伤害情绪的玩笑、工整攻防、无余波的损失、
  重复处理同类问题、只开新谜团不兑现旧期待。
- 审 dialogue_in_context 时，先暂时遮住人设说明，只看台词和相邻动作：一个当代中国人是否会在此刻对眼前这个人自然说出这句话。人物目的正确、关系熟悉、信息有用，都不能替生硬措辞免责。
- 特别拦截把人物判断或旁白概括硬塞进嘴里的抽象词、把两三项写作任务并列成一句的清单话，以及句句准确完整、没有现场指代和话轮反应的“功能性对白”。若一句话只有换成生活中的说法才能成立，必须判 revise，不能写成“略有风险但符合人设”。
- 即使决定通过，也必须挑出全章最脆弱的一处并作反方判断，不能用“没有明显问题”代替。
- 小范围措辞问题用 revise；中心冲突、情绪峰值或整章任务不成立用 redesign 和
  chapter_plan。任何 revise 维度都必须进入 blocking_issues。
- 所有 evidence 与 quote 必须逐字来自当前正文；pass 时 blocking_issues 必须为空。
- 每条 evidence 只能引用一段连续正文；复制整句或整行，保留句首、引号、标点和原始换行，
  不得省略句首词语，也不得把相隔多行的对白自行拼成一行。
"""


def dialogue_reviewer_prompt(project: Path, number: int) -> str:
    chapter = current_chapter_path(project, number)
    digest = narrative_sha256(chapter)
    return f"""# 独立中文对白试读

你只负责判断当前章节里真人对白是否像中国人在具体现场自然开口。只依据本次消息末尾附带的 `chapter.md` 全文，无需调用工具读取文件；
不得读取人设、大纲、作者说明、审稿记录或其他章节，也不得修改任何文件。

你是口语真实性门禁，不是追求唯一最优措辞的润色编辑。只有当原句在当前上下文中会让普通中文母语读者
明显出戏，或明显像作者总结、流程清单、翻译腔、为解释设定而安排的问答，才能判 revise。仅仅存在另一种
更口语的说法、句子简短、出现并列或重复，不足以判退；现实人物本来就会概括、重复和说不完整的话。
每项问题必须说明原句为什么在这个现场不成立，不能只写“更可能怎样说”。

先逐句还原说话人此刻究竟想让对方做什么，再检查原句是否把作者概括、人物标签、
提纲条件或完整推理硬塞进嘴里。人物目的正确、关系熟悉、情节需要、句子通顺，都不能
替不自然的说法免责。不要为了“口语化”机械添加方言、脏话、网络词、停顿或残句。

最终只输出一个合法 JSON 对象，不要代码围栏：
{{
  "schema_version": 1,
  "chapter_number": {number},
  "mode": "{DIALOGUE_REVIEW_MODE}",
  "narrative_sha256": "{digest}",
  "decision": "pass 或 revise",
  "assessment": "全章真人对白的具体读感；不能只写通顺或符合人设",
  "issues": [
    {{
      "quote": "逐字复制的一段连续正文对白",
      "speaker_intent": "这句话在现场真正要对方做什么",
      "diagnosis": "为何不像真人当场会说的话",
      "natural_direction": "只说明改写方向，不替所有人物套固定口语模板"
    }}
  ],
  "strengths_to_preserve": ["对白中应保留的具体关系动作或现场反应"]
}}

规则：
- 出现作者概括、抽象人物倾向、并列功能清单、合同摘要、系统提示或翻译腔时判 revise。
- 一句虽然信息正确，但现实中需要先指眼前物件、先拦动作或等对方追问才会说，也判 revise。
- pass 时 issues 必须为空；revise 时至少列一项。
- quote 必须逐字来自当前正文，保留引号与标点；strengths_to_preserve 至少一项。
"""


def validate_dialogue_review(project: Path, number: int) -> dict:
    chapter = current_chapter_path(project, number)
    body = chapter_narrative_text(chapter)
    data = _read_object(dialogue_review_path(project, number))
    if data.get("schema_version") != DIALOGUE_REVIEW_SCHEMA_VERSION:
        raise PipelineValidationError(f"第 {number} 章对白试读版本错误")
    if data.get("chapter_number") != number or data.get("mode") != DIALOGUE_REVIEW_MODE:
        raise PipelineValidationError(f"第 {number} 章对白试读身份或章号错误")
    if data.get("narrative_sha256") != narrative_sha256(chapter):
        raise PipelineValidationError(f"第 {number} 章对白试读正文哈希不一致")
    decision = data.get("decision")
    if decision not in {"pass", "revise"} or not _text(data.get("assessment")):
        raise PipelineValidationError(f"第 {number} 章对白试读结论无效")
    issues = data.get("issues")
    if not isinstance(issues, list):
        raise PipelineValidationError(f"第 {number} 章对白试读 issues 必须为数组")
    for issue in issues:
        if not isinstance(issue, dict) or not all(
            _text(issue.get(key))
            for key in ("quote", "speaker_intent", "diagnosis", "natural_direction")
        ):
            raise PipelineValidationError(f"第 {number} 章对白试读问题说明不完整")
        if issue["quote"].strip() not in body:
            raise PipelineValidationError(f"第 {number} 章对白试读引用不在正文")
    strengths = data.get("strengths_to_preserve")
    if not isinstance(strengths, list) or not strengths or not all(_text(x) for x in strengths):
        raise PipelineValidationError(f"第 {number} 章对白试读缺少保留项")
    if decision == "pass" and issues:
        raise PipelineValidationError(f"第 {number} 章对白试读通过但仍有问题")
    if decision == "revise" and not issues:
        raise PipelineValidationError(f"第 {number} 章对白试读要求修订但没有问题")
    return data


def canonicalize_dialogue_review_quotes(payload: dict, body: str) -> dict:
    issues = payload.get("issues")
    if isinstance(issues, list):
        for issue in issues:
            if isinstance(issue, dict):
                issue["quote"] = _canonical_body_quote(body, issue.get("quote"))
    return payload


def dialogue_review_errors(project: Path, number: int) -> list[str]:
    try:
        review = validate_dialogue_review(project, number)
    except PipelineValidationError as exc:
        return [str(exc)]
    if review["decision"] == "pass":
        return []
    return [
        f"第 {number} 章中文对白试读：{item['diagnosis']}｜原句：{item['quote']}"
        for item in review["issues"]
    ]


def validate_literary_review(root: Path, project: Path, number: int) -> dict:
    chapter = current_chapter_path(project, number)
    body = chapter_narrative_text(chapter)
    data = _read_object(review_path(root, project, number))
    if data.get("schema_version") != REVIEW_SCHEMA_VERSION:
        raise PipelineValidationError(f"第 {number} 章文学终审版本错误")
    if data.get("chapter_number") != number or data.get("mode") != REVIEW_MODE:
        raise PipelineValidationError(f"第 {number} 章文学终审身份或章号错误")
    if data.get("narrative_sha256") != narrative_sha256(chapter):
        raise PipelineValidationError(f"第 {number} 章文学终审正文哈希不一致")
    decision = data.get("decision")
    if decision not in ("pass", "revise", "redesign"):
        raise PipelineValidationError(f"第 {number} 章文学终审 decision 无效")
    dimensions = data.get("dimensions")
    if not isinstance(dimensions, dict) or set(dimensions) != set(REVIEW_DIMENSIONS):
        raise PipelineValidationError(f"第 {number} 章文学终审维度不完整")
    revised = []
    for key in REVIEW_DIMENSIONS:
        item = dimensions[key]
        if not isinstance(item, dict) or item.get("verdict") not in ("pass", "revise"):
            raise PipelineValidationError(f"第 {number} 章文学终审 {key} 结论无效")
        if not _text(item.get("assessment")):
            raise PipelineValidationError(f"第 {number} 章文学终审 {key} 缺少具体判断")
        evidence = item.get("evidence")
        if not isinstance(evidence, list) or not evidence or not all(
            _text(quote) and quote.strip() in body for quote in evidence
        ):
            raise PipelineValidationError(f"第 {number} 章文学终审 {key} 证据不在正文")
        if item["verdict"] == "revise":
            revised.append(key)
    blockers = data.get("blocking_issues")
    if not isinstance(blockers, list):
        raise PipelineValidationError(f"第 {number} 章文学终审 blocking_issues 必须为数组")
    for issue in blockers:
        if not isinstance(issue, dict) or issue.get("dimension") not in REVIEW_DIMENSIONS:
            raise PipelineValidationError(f"第 {number} 章文学终审阻塞维度无效")
        if not _text(issue.get("quote")) or issue["quote"].strip() not in body:
            raise PipelineValidationError(f"第 {number} 章文学终审阻塞原句不在正文")
        if not _text(issue.get("diagnosis")) or issue.get("repair_scope") not in (
            "line", "scene", "chapter", "chapter_plan"
        ):
            raise PipelineValidationError(f"第 {number} 章文学终审阻塞说明不完整")
    fragile = data.get("most_fragile_passage")
    if not isinstance(fragile, dict) or not all(
        _text(fragile.get(key)) for key in ("quote", "risk", "why_acceptable")
    ):
        raise PipelineValidationError(f"第 {number} 章文学终审缺少最脆弱段落反审")
    if fragile["quote"].strip() not in body:
        raise PipelineValidationError(f"第 {number} 章文学终审最脆弱段落不在正文")
    strengths = data.get("strengths_to_preserve")
    if not isinstance(strengths, list) or not strengths or not all(_text(item) for item in strengths):
        raise PipelineValidationError(f"第 {number} 章文学终审缺少应保留优点")
    if decision == "pass" and (blockers or revised):
        raise PipelineValidationError(f"第 {number} 章文学终审通过但仍有阻塞问题")
    if decision != "pass" and (not blockers or not revised):
        raise PipelineValidationError(f"第 {number} 章文学终审未通过但缺少阻塞问题")
    if decision == "redesign" and not any(
        issue.get("repair_scope") == "chapter_plan" for issue in blockers
    ):
        raise PipelineValidationError(f"第 {number} 章要求重做但未退回章节合同")
    return data


def literary_review_errors(root: Path, project: Path, number: int) -> list[str]:
    try:
        review = validate_literary_review(root, project, number)
    except PipelineValidationError as exc:
        return [str(exc)]
    if review["decision"] == "pass":
        return []
    return [
        f"第 {number} 章文学终审[{issue['dimension']}/{issue['repair_scope']}]："
        f"{issue['diagnosis']}｜原句：{issue['quote']}"
        for issue in review["blocking_issues"]
    ]


def chapter_plan_errors(root: Path, project: Path, number: int) -> list[str]:
    try:
        validate_plan(root, project, number)
        return []
    except PipelineValidationError as exc:
        return [str(exc)]
