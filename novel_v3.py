#!/usr/bin/env python3
"""V3 author-room chapter generation and local archiving entry point."""

from __future__ import annotations

import argparse
import hashlib
import time
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from datetime import datetime

from novel_engine_v3 import AuthorEngine, V3ValidationError
from novel_engine_v3.archive_io import archive_lock, install, replace_bytes
from novel_engine_v3.context_guard import differences
from novel_engine_v3.lesson_review import observations
from novel_engine_v3.threads import check_events, current, timeline
from novel_engine_v3.local_edits import anchors, apply_edits
from novel_engine_v3.engine import WORKFLOW, LEGACY_WORKFLOW
from novel_stage_pipeline import plan_path
from novel_reader_gate import narrative_sha256
from chapter_titles import duplicate_title_message, duplicate_title_paths
import novel_codex_model
from novel_engine_v3.continuity import (
    stamp_candidate, validate_characters, validate_director, validate_timeline_head,
    validate_unified_run, validate_viewpoint_contract,
)


ROOT = Path(__file__).resolve().parent
MAX_READER_REPAIRS = 3
OVERVIEW_CONTINUITY_CONTRACT = """
作者确认总览后，接力状态必须依据最终 candidate.md 重建，不能照抄旧合同、旧人物线或旧接力摘要。
continuity_review.json 额外提供非空 handoff_facts 数组，每项结构为：
{"fact": "正文已兑现的结果或仍待兑现的明确承诺", "quote": "最终正文逐字原句", "status": "completed或pending"}。
逐项记录已完成结果与真正未完成事项。已在正文解决的回家路线等不能再作为待办。
被总览删除且正文没有发生的事件、观察盲区、人物承诺必须从接力中删除。
引句必须能支持该事实和完成状态；不得把写前打算、作者猜测作为下一章已知事实。
发现事实与引句不符写入 blocking。下一章接力将由程序从这些事实重建。
"""


def invalidate_future_planning(run: Path, project: Path, chapter: int) -> list[tuple[Path, Path]]:
    """Preserve unfinished future derivatives outside the active book context."""
    targets = []
    for directory in ("chapter_plans", "character_threads", "human_guides"):
        for path in (project / directory).glob("*"):
            match = re.match(r"^(\d+)(?:[.-]|$)", path.name)
            if match and int(match.group(1)) > chapter:
                if project.resolve() not in path.resolve().parents:
                    raise V3ValidationError(f"后续规划目录越界：{path}")
                number = int(match.group(1))
                if list((project / "chapters").glob(f"{number:04d}-*.md")):
                    raise V3ValidationError("已有后续正式章节，不能自动撤销其规划，请先处理章节顺序")
                targets.append(path)
    saved = []
    try:
        for path in targets:
            # Unique backup directories permit a safe retry after an interrupted archive.
            parent = run / "superseded_future" / path.parent.name
            parent.mkdir(parents=True, exist_ok=True)
            target = parent / path.name
            if target.exists():
                raise V3ValidationError(f"后续规划备份已存在，请检查：{target}")
            path.rename(target)
            saved.append((path, target))
    except BaseException:
        for path, target in reversed(saved):
            target.rename(path)
        raise
    return saved


def validate_scene_seed(run: Path) -> None:
    path = run / "scene_seed.md"
    try:
        seed = path.read_text(encoding="utf-8-sig").strip()
    except OSError as exc:
        raise V3ValidationError("场景粗稿缺失，不能直接从章节合同扩写") from exc
    hanzi = sum("\u4e00" <= char <= "\u9fff" for char in seed)
    if hanzi < 200 or seed.startswith(("```", "# ", "- ", "1. ")):
        raise V3ValidationError("场景粗稿必须是至少 200 汉字的小说正文")


def ensure_director_plan(run: Path, project: Path, chapter: int, *, force=False) -> None:
    existing = plan_path(ROOT, project, chapter)
    if existing.is_file() and not force:
        try:
            normalize_plan_json(existing)
            validate_director(ROOT, project, chapter)
        except V3ValidationError:
            pass
        else:
            print(f"复用已校验的第 {chapter} 章规划：{existing}", flush=True)
            return
    original = existing.read_bytes() if existing.is_file() else None
    if original is not None:
        (run / "prior_director_plan.json").write_bytes(original)
    try:
        execute(run / "director.md", run / "director.result.md", run)
        normalize_plan_json(existing)
        validate_director(ROOT, project, chapter)
    except Exception:
        if original is not None and existing.exists() and existing.read_bytes() != original:
            (run / "failed_director_plan.json").write_bytes(existing.read_bytes())
        if original is not None:
            replace_bytes(existing, original)
        raise


def normalize_plan_json(path: Path) -> bool:
    """Escape literal newlines a model placed inside JSON strings."""
    raw = path.read_text(encoding="utf-8-sig")
    try:
        json.loads(raw)
        return False
    except json.JSONDecodeError:
        try:
            value = json.loads(raw, strict=False)
        except json.JSONDecodeError as exc:
            raise V3ValidationError(f"章节合同 JSON 无法自动修复：{path}: {exc}") from exc
    if not isinstance(value, dict):
        return False
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    return True


def save_chapter_review(run: Path, project: Path, chapter: int, final_path: Path, *, lessons=None) -> Path:
    reader_path = run / "reader_review.json"
    continuity_path = run / "continuity_review.json"
    if not reader_path.is_file() or not continuity_path.is_file():
        raise V3ValidationError(f"第 {chapter} 章归档前缺少成稿审读记录")
    reader = json.loads(reader_path.read_text(encoding="utf-8-sig"))
    continuity = json.loads(continuity_path.read_text(encoding="utf-8-sig"))
    review = {
        "schema_version": 1,
        "chapter_number": chapter,
        "narrative_sha256": narrative_sha256(final_path),
        "reader": {
            "verdict": reader.get("verdict", ""),
            "summary": reader.get("summary", ""),
            "reader_response": reader.get("reader_response", {}),
            "nonblocking": reader.get("nonblocking", []),
        },
        "continuity": {
            "next_hook": continuity.get("next_hook", ""),
            "unresolved": continuity.get("unresolved", []),
            "handoff_facts": continuity.get("handoff_facts", []),
        },
    }
    if lessons:
        review["lesson_observations"] = lessons
    if "story_events" in continuity:
        review["story_events"] = continuity["story_events"]
    destination = project / "chapter_reviews" / f"{chapter:04d}.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".tmp")
    temporary.write_text(json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(destination)
    return destination


def accept_deep_edit(run_dir: Path, output: Path) -> None:
    """Validate a complete replacement before atomically updating the candidate."""
    candidate = run_dir / "candidate.md"
    original = candidate.read_text(encoding="utf-8-sig").strip()
    revised = output.read_text(encoding="utf-8-sig").strip()
    if not revised.startswith("# ") or "\n" not in revised:
        raise V3ValidationError("深层编辑未返回完整的 Markdown 章节，原候选稿已保留")
    if len(revised) < len(original) * 0.6 or revised.startswith("```"):
        raise V3ValidationError("深层编辑返回的正文不完整，原候选稿已保留")
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=run_dir,
        prefix=".candidate-", suffix=".tmp", delete=False,
    ) as handle:
        handle.write(revised + "\n")
        temporary = Path(handle.name)
    try:
        os.replace(temporary, candidate)
    finally:
        temporary.unlink(missing_ok=True)


def execute(prompt: Path, output: Path, run_dir: Path, *, capture_candidate: bool = False,
            read_only: bool = False) -> None:
    codex = shutil.which("codex")
    if not codex and os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            app_bins = Path(local_app_data) / "OpenAI" / "Codex" / "bin"
            candidates = app_bins.glob("*/codex.exe") if app_bins.is_dir() else ()
            codex = next(iter(sorted(candidates, key=lambda path: path.stat().st_mtime, reverse=True)), None)
    if not codex:
        raise V3ValidationError("找不到 codex CLI；请先安装并登录")
    # Keep the subprocess outside the repository.  It can read/write only the
    # explicitly added project and run directories, so project-level Git and
    # publishing instructions cannot hijack an internal creative stage.
    manifest_path = run_dir / "manifest.json"
    book_id = json.loads(manifest_path.read_text(encoding="utf-8-sig")).get("book_id") if manifest_path.is_file() else None
    source = (run_dir / "candidate.md").read_bytes() if capture_candidate else None
    isolated_cwd = Path(tempfile.mkdtemp(prefix="xiaoshuo-v3-"))
    started = time.monotonic()
    success = False
    try:
        try:
            result = subprocess.run(
                [*novel_codex_model.exec_prefix(str(codex), book_id, ROOT), "--ephemeral", "--skip-git-repo-check",
                 "-C", str(isolated_cwd),
                 "--add-dir", str(ROOT), "--add-dir", str(run_dir),
                 "--sandbox", "read-only" if capture_candidate or read_only else "workspace-write",
                 "--config", 'approval_policy="never"',
                 "--output-last-message", str(output), "-"],
                cwd=isolated_cwd,
                input=prompt.read_text(encoding="utf-8"),
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        finally:
            shutil.rmtree(isolated_cwd, ignore_errors=True)
        stderr = result.stderr if isinstance(result.stderr, str) else ""
        if stderr:
            sys.stderr.write(stderr)
        if result.returncode:
            if re.search(r"(?im)^ERROR: .*?(?:hit your usage limit|usage_limit_reached)", stderr):
                reset = re.search(r"try again at (\d{1,2}:\d{2} [AP]M)", stderr, re.I)
                when = f"（{reset[1]} 后）" if reset else ""
                raise V3ValidationError(f"{prompt.name}：Codex 使用额度已用完，请在额度恢复后重试{when}")
            raise V3ValidationError(f"阶段失败：{prompt.name}，退出码 {result.returncode}")
        if capture_candidate:
            candidate = run_dir / "candidate.md"
            if candidate.read_bytes() != source:
                raise V3ValidationError("编辑期间原稿有变化，已保留新版本")
            if output.name.endswith(".edits.json"):
                review = json.loads((run_dir / "reader_review.json").read_text(encoding="utf-8-sig"))
                revised = apply_edits(candidate.read_text(encoding="utf-8-sig"), review,
                                      output.read_text(encoding="utf-8-sig"))
                output = output.with_suffix(".md")
                output.write_text(revised, encoding="utf-8")
            accept_deep_edit(run_dir, output)

        success = True
    finally:
        try:
            with (run_dir / "stage_metrics.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps({
                    "stage": prompt.stem, "success": success,
                    "seconds": round(time.monotonic() - started, 2),
                    "prompt_bytes": prompt.stat().st_size,
                    "reply_bytes": output.stat().st_size if success and output.exists() else None,
                }) + "\n")
        except OSError as exc:
            print(f"未能记录阶段耗时：{exc}", flush=True)


def archive_chapter(run: Path, project: Path, chapter: int) -> Path:
    with archive_lock(project):
        return _archive_locked(run, project, chapter)


def _archive_locked(run: Path, project: Path, chapter: int, *, dry_run=False) -> Path:
    manifest_path = run / "manifest.json"
    chronology_state = None
    clock = project / "timeline_state.json"
    prior_clock = clock.read_bytes() if clock.exists() else None
    source_bytes = (run / "candidate.md").read_bytes()
    if manifest_path.is_file():
        changed = differences(ROOT, project, chapter, run)
        if changed:
            raise V3ValidationError("归档前发现写前依据已变化：" + "、".join(changed) + "，请重新准备章节")
        chronology_state = validate_unified_run(ROOT, run, project, chapter)
    candidate = run / "candidate.md"
    text = source_bytes.decode("utf-8-sig").replace("\r\n", "\n").strip()
    lines = text.splitlines()
    if not lines or not lines[0].startswith("# "):
        raise V3ValidationError("候选稿缺少章节标题")
    title = re.sub(r"^第\s*[0-9零〇一二三四五六七八九十百千两]+\s*章\s*", "", lines[0][2:].strip()).strip()
    if not title:
        raise V3ValidationError("候选稿缺少章节标题")
    body = text.split("\n---", 1)[0].strip()
    body_lines = body.splitlines()
    body = "\n".join(body_lines[1:]).strip()
    if not body:
        raise V3ValidationError("候选稿正文为空")
    word_count = sum(1 for char in body if "\u4e00" <= char <= "\u9fff")
    now = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    final = (
        f"# 第 {chapter} 章 {title}\n\n{body}\n\n---\n\n## Metadata\n\n"
        f"- chapter_number: {chapter}\n- word_count: {word_count}\n"
        f"- generated_at: {now}\n- upload_status: not_uploaded\n"
    )
    safe_title = re.sub(r'[\\/:*?"<>|]', "", title).strip() or f"第{chapter}章"
    final_path = project / "chapters" / f"{chapter:04d}-{safe_title}.md"
    draft_path = project / "drafts" / f"{now[:10]}-chapter-{chapter:04d}.md"
    existing = list((project / "chapters").glob(f"{chapter:04d}-*.md"))
    if existing:
        raise V3ValidationError(f"第 {chapter} 章已有归档，已保留现有正文")
    duplicates = duplicate_title_paths(project, title)
    if duplicates:
        raise V3ValidationError(duplicate_title_message(chapter, title, duplicates))
    delta_path = run / "state_delta.json"
    if manifest_path.is_file():
        delta = json.loads((run / "continuity_review.json").read_text(encoding="utf-8-sig"))
    else:
        delta = json.loads(delta_path.read_text(encoding="utf-8-sig")) if delta_path.is_file() else {}
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        if manifest.get("story_events_version") or "story_events" in delta:
            try:
                check_events(delta.get("story_events"), body, current(timeline(project, chapter)))
            except ValueError as exc:
                raise V3ValidationError(f"人物与伏笔接力校验失败：{exc}") from exc
    next_hook = str(delta.get("next_hook", "")).strip()
    unresolved = delta.get("unresolved", [])
    if isinstance(unresolved, list) and unresolved:
        next_hook += " 待解问题：" + "；".join(str(item) for item in unresolved if item)
    if (run / "approved_overview.md").is_file():
        facts = delta.get("handoff_facts")
        if not isinstance(facts, list) or not facts:
            raise V3ValidationError("确认总览后的接力缺少最终正文事实依据")
        for fact in facts:
            if (not isinstance(fact, dict) or not isinstance(fact.get("fact"), str) or not fact["fact"].strip()
                    or not isinstance(fact.get("quote"), str) or not fact["quote"].strip()
                    or fact["quote"] not in body
                    or fact.get("status") not in ("completed", "pending")):
                raise V3ValidationError("后续接力包含缺失或不在最终正文中的事实证据")
        next_hook = "；".join(
            ("已完成：" if item["status"] == "completed" else "待办：") + item["fact"].strip()
            for item in facts
        )
        delta["next_hook"] = next_hook
        delta["unresolved"] = [item["fact"] for item in facts if item["status"] == "pending"]
    state_path = project / "chapter_state.json"
    prior_state = state_path.read_bytes()
    state = json.loads(prior_state.decode("utf-8-sig"))
    if (int(state.get("next_chapter_number", chapter)) != chapter
            or int(state.get("last_completed_chapter", chapter - 1)) != chapter - 1):
        raise V3ValidationError(f"书籍进度已变化，不能跳章或重复归档第 {chapter} 章")
    state["last_completed_chapter"] = max(int(state.get("last_completed_chapter", 0)), chapter)
    state["next_chapter_number"] = max(int(state.get("next_chapter_number", 1)), chapter + 1)
    state["last_uploaded_status"] = "not_uploaded"
    state["last_uploaded_at"] = None
    state["notes_for_next_chapter"] = next_hook.strip() or "请从本章结尾和未解决问题承接。"
    state["status"] = "ready"
    def encode(data):
        return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf8")

    # Stage the review and digest against the exact bytes we intend to install.
    content = final.encode("utf8")
    files = [(final_path, None, content),
             (draft_path, draft_path.read_bytes() if draft_path.exists() else None, content)]
    approved = (run / "approved_overview.md").is_file()
    if manifest_path.is_file():
        with tempfile.TemporaryDirectory(prefix="novel-archive-") as temp:
            stage = Path(temp)
            staged = stage / "chapter.md"
            staged.write_bytes(content)
            (stage / "reader_review.json").write_bytes((run / "reader_review.json").read_bytes())
            (stage / "continuity_review.json").write_bytes(encode(delta))
            review = save_chapter_review(stage, stage, chapter, staged,
                                         lessons=observations(run, delta, body))
            target = project / "chapter_reviews" / review.name
            files.append((target, target.read_bytes() if target.exists() else None, review.read_bytes()))
        if approved:
            source = run / "continuity_review.json"
            files.append((source, source.read_bytes(), encode(delta)))
    if chronology_state is not None:
        files.append((clock, prior_clock, encode(chronology_state)))
    files.append((state_path, prior_state, encode(state)))
    if candidate.read_bytes() != source_bytes:
        raise V3ValidationError("候选稿在归档期间变化，请重新审读")
    if dry_run:
        return candidate
    moved = invalidate_future_planning(run, project, chapter) if approved else []
    install(files, moved)
    return final_path


def read_reader_review(review_path: Path, chapter: int) -> dict:
    try:
        review = json.loads(review_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise V3ValidationError(f"第 {chapter:04d} 章读者检查结果缺失或无效：{review_path}") from exc
    if not isinstance(review, dict) or not isinstance(review.get("blocking"), list):
        raise V3ValidationError(f"第 {chapter:04d} 章读者检查缺少有效的 blocking 列表：{review_path}")
    if not review["blocking"] and (
        review.get("needs_revision") is True or review.get("requires_revision") is True
        or str(review.get("verdict")).strip().lower() in {
            "revise", "reject", "needs_revision", "blocking", "返修", "需返修", "需要返修", "不通过"
        }
    ):
        raise V3ValidationError("读者检查判定需要返修却未给出阻塞项，请重新审读")
    return review


def review_and_archive(run: Path, project: Path, chapter: int, *, preview=False) -> Path:
    review_path = run / "reader_review.json"
    candidate = run / "candidate.md"
    binding = run / "reader_candidate.sha256"
    def digest():
        return hashlib.sha256(candidate.read_bytes()).hexdigest()

    def reread(output):
        review_path.unlink(missing_ok=True)
        before = digest()
        binding.write_text("pending", encoding="ascii")
        execute(run / "reader.md", output, run)
        result = read_reader_review(review_path, chapter)
        if before != digest():
            raise V3ValidationError("审读期间候选稿发生变化，请重新审读")
        binding.write_text(before, encoding="ascii")
        return result

    stale = binding.read_text() != digest() if binding.exists() else (run / "manifest.json").exists()
    if not review_path.is_file() or stale:
        review = reread(run / "reader.resume.result.md")
    else:
        try:
            review = read_reader_review(review_path, chapter)
        except V3ValidationError:
            binding.write_text("pending", encoding="ascii")
            raise
        binding.write_text(digest(), encoding="ascii")

    # Keep the repair budget across resume, including legacy packages.
    history = sorted(int(p.stem.split(".")[-1]) for p in run.glob("reader_review.before_repair.*.json")
                     if p.stem.split(".")[-1].isdigit())
    baseline = run / "repair_baseline.json"
    overview = run / "approved_overview.md"
    revision = hashlib.sha256(overview.read_bytes()).hexdigest() if overview.exists() else ""
    try:
        prior = json.loads(baseline.read_text()) if baseline.exists() else None
    except ValueError:
        prior = None
    budget = {"revision": revision, "start": 0}
    if isinstance(prior, dict) and isinstance(prior.get("revision"), str):
        if prior["revision"] != revision:
            budget["start"] = len(history)
        elif type(prior.get("start")) is int and 0 <= prior["start"] <= len(history):
            budget["start"] = prior["start"]
    if prior != budget:
        temporary = baseline.with_suffix(".tmp")
        temporary.write_text(json.dumps(budget), encoding="ascii")
        temporary.replace(baseline)
    used = len(history) - budget["start"]
    for index in range(max(0, MAX_READER_REPAIRS - used)):
        if not review["blocking"]:
            break
        attempt = max(history, default=0) + index + 1
        if binding.read_text() != digest():
            raise V3ValidationError("审读后候选稿发生变化，请重新审读")
        saved_review = run / f"reader_review.before_repair.{attempt}.json"
        shutil.copy2(review_path, saved_review)
        shutil.copy2(candidate, run / f"candidate.before_repair.{attempt}.md")
        repair_prompt = run / f"repair.{attempt}.md"
        local = anchors(candidate.read_text(encoding="utf-8-sig"), review)
        repair_output = run / (f"repair.{attempt}.edits.json" if local else f"repair.{attempt}.result.md")
        response_format = (
            '只输出 JSON 数组 [{"old":"候选稿中的原片段","new":"改后的片段"}]，不要代码围栏。'
            "每段完整包含至少一条 blocking 原句，全部阻塞都要覆盖。原文须逐字唯一，可连同前后各至多100字，"
            "多处相邻原句可合并，间隔超过200字须分开。片段不得重叠，不改标题，每段增幅至多150字，可删句。"
            if local else "只输出完整修订后的 Markdown 章节，从 `# 标题` 开始，不加说明或代码围栏。"
        )
        repair_prompt.write_text(
            "# 阻塞问题返修\n\n"
            f"读取 `{run / 'candidate.md'}`、`{saved_review}` 和 `{project / 'world.md'}`。\n"
            "只处理读者检查的 blocking 问题，保持人物选择、已发生事件和其他正文不变。"
            "若设备状态造成因果冲突，须让动作和物理状态前后一致，不要凭空添加新能力。\n\n"
            "若问题是重复交代，优先删去已演过的信息，核对下一人的反应仍能接上，不要改成另一组流程问答。"
            "不要调用工具修改任何文件。" + response_format + "\n",
            encoding="utf-8",
        )
        execute(repair_prompt, repair_output, run, capture_candidate=True)
        review = reread(run / f"reader.after_repair.{attempt}.result.md")
    if review["blocking"]:
        issues = "；".join(
            str(item.get("quote") or item.get("reason") or item)[:100]
            if isinstance(item, dict) else str(item)[:100]
            for item in review["blocking"][:3]
        )
        raise V3ValidationError(
            f"第 {chapter:04d} 章自动返修 {MAX_READER_REPAIRS} 次后仍有 "
            f"{len(review['blocking'])} 项阻塞：{issues}。请调整场景或手动修稿后复读。运行包：{run}"
        )
    manifest_path = run / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        if manifest.get("workflow") not in (WORKFLOW, LEGACY_WORKFLOW):
            raise V3ValidationError("旧运行包没有完整统一流程，请重新准备章节")
        stamp_candidate(run)
        # A successful process exit cannot certify a report left by an older run.
        previous = [p for p in (run / "continuity_review.json", run / "chronology.json") if p.exists()]
        if previous:
            backup = Path(tempfile.mkdtemp(prefix="prior-continuity-", dir=run))
            for path in previous:
                path.rename(backup / path.name)
        execute(run / "continuity.md", run / "continuity.result.md", run)
        if not (run / "continuity_review.json").is_file():
            raise V3ValidationError("本次连续性审查没有生成新报告，不能归档")
    if binding.read_text() != digest():
        raise V3ValidationError("审读后候选稿发生变化，请重新审读")
    if preview:
        with archive_lock(project):
            return _archive_locked(run, project, chapter, dry_run=True)
    return archive_chapter(run, project, chapter)


def main() -> int:
    parser = argparse.ArgumentParser(description="V3 作者房间长篇生成链")
    parser.add_argument("command", choices=("prepare", "run", "resume"))
    parser.add_argument("--book", required=True)
    parser.add_argument("--chapter", type=int)
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--run-dir", type=Path, help="resume 使用的 V3 运行包路径")
    args = parser.parse_args()
    engine = AuthorEngine(ROOT)
    if args.count < 1 or args.count > 20:
        parser.error("count 必须在 1 到 20 之间")
    project, _ = engine.book(args.book)
    if args.command == "resume":
        if not args.run_dir:
            parser.error("resume 必须指定 --run-dir")
        run = args.run_dir.resolve()
        expected_parent = (ROOT / ".novel_runs_v3" / args.book).resolve()
        if run.parent != expected_parent:
            parser.error("运行包不属于所选作品")
        manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        if manifest.get("book_id") != args.book or Path(manifest.get("project", "")).resolve() != project:
            parser.error("运行包清单与所选作品不一致")
        archived = review_and_archive(run, project, int(manifest["chapter"]))
        print(f"V3 已归档：{archived}")
        return 0
    chapter = args.chapter
    for index in range(args.count):
        if args.command != "prepare" or index == 0:
            requested_chapter = chapter if chapter is not None else json.loads(
                (project / "chapter_state.json").read_text(encoding="utf-8-sig")
            )["next_chapter_number"]
            validate_timeline_head(project, requested_chapter)
        run = engine.prepare(args.book, chapter)
        print(f"V3 运行包：{run}")
        if args.command == "prepare":
            chapter = (chapter or 1) + 1
            continue
        for stage in WORKFLOW[:WORKFLOW.index("reader")]:
            if stage == "director":
                ensure_director_plan(run, project, int(run.name[:4]))
                engine.write_prose_brief(run)
                continue
            execute(run / f"{stage}.md", run / f"{stage}.result.md", run,
                    capture_candidate=stage == "deep_edit")
            if stage == "characters":
                validate_characters(project, int(run.name[:4]), final=False)
                validate_viewpoint_contract(ROOT, project, int(run.name[:4]))
            elif stage == "scene_seed":
                validate_scene_seed(run)
        archived = review_and_archive(run, project, int(run.name[:4]))
        print(f"V3 已归档：{archived}")
        chapter = None
    if args.command == "prepare":
        print("V3 已生成准备包，未写正文、未归档。")
    else:
        print("V3 已完成总设计师、人物私线、作者房间、初稿、编辑、读者与连续性检查和本地归档。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except V3ValidationError as exc:
        raise SystemExit(f"V3 错误：{exc}")
