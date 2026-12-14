#!/usr/bin/env python3
"""Local full-stack dashboard for the Fanqie novel manager."""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import os
import signal
import re
import subprocess
import sys
import threading
import uuid
import webbrowser
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import fanqie_novel_manager as manager
import character_story_service
import settings_service
import generation_version
import author_registry
import reader_feedback_service
import chapter_admin_service
import human_draft_service
import overview_handoff_service


ROOT = Path(__file__).resolve().parent
WEB_ROOT = ROOT / "web" / "dist"
RUNTIME_ROOT = ROOT / ".web_runtime"
RUNS_ROOT = RUNTIME_ROOT / "runs"
SAFE_JOB_ID = re.compile(r"^[0-9A-Za-z_-]{8,80}$")
RUN_LOCK = threading.Lock()
WRITING_LOCK = threading.Lock()
RUN_PROCESSES: dict[str, subprocess.Popen[str]] = {}
MAX_LOG_BYTES = 256 * 1024
MAX_LOG_LINE_LENGTH = 1600
API_VERSION = 18
OPERATIONAL_LOG_PREFIXES = (
    "[",
    "本批进度",
    "正在调用",
    "正在排期",
    "当天",
    "已完成本地",
    "已记录",
    "本次运行失败",
    "项目校验失败",
    "V3 错误：",
    "本地归档门禁",
    "人物线门禁",
    "并行人物线门禁",
    "批量执行",
    "批量重写",
    "警告",
    "错误",
    "失败",
    "字数：",
    "校验：",
    "Traceback",
    "File \"",
    "usage:",
    "fatal:",
    "error:",
)
SAFE_JSON_LOG_FIELDS = re.compile(
    r'^\s*"(?:type|at|chapter|platform_status|status|result|message|finished_at|'
    r'completed|target|git_push_pending|publish_fanqie|sync_git)"\s*:'
)


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(temp, path)


def config() -> dict:
    return manager.config()


def registered_book(book_id: str) -> dict:
    return manager.find_book(config(), book_id)


def project_for(book: dict) -> Path:
    project = (ROOT / str(book["path"])).resolve()
    if ROOT != project and ROOT not in project.parents:
        raise ValueError("书籍目录越界")
    return project


def chapter_rows(project: Path, limit: int = 80) -> list[dict]:
    rows: list[dict] = []
    for path in (project / "chapters").glob("*.md"):
        match = re.match(r"^(\d+)-(.+)\.md$", path.name)
        if not match:
            continue
        number = int(match.group(1))
        source = ""
        title = match.group(2)
        try:
            source = path.read_text(encoding="utf-8")
            first = source.splitlines()[0].strip()
            title_match = re.match(r"^#\s*第\s*\d+\s*章\s*(.*)$", first)
            if title_match and title_match.group(1).strip():
                title = title_match.group(1).strip()
        except (OSError, IndexError):
            pass
        rows.append(
            {
                "number": number,
                "title": title,
                "filename": path.name,
                "hanzi": len(re.findall(r"[一-鿿]", source.partition("\n")[2].partition("\n---")[0])),
                "updated_at": datetime.fromtimestamp(path.stat().st_mtime).isoformat(),
            }
        )
    rows.sort(key=lambda item: item["number"], reverse=True)
    return rows[: max(1, min(limit, 300))]


def compact_job(job: dict) -> dict:
    completed = job.get("completed_chapters", [])
    return {
        "id": job.get("id"),
        "book_id": job.get("book_id"),
        "target": int(job.get("target_chapters", 0) or 0),
        "completed": len(completed) if isinstance(completed, list) else 0,
        "status": job.get("status", "unknown"),
        "result": job.get("result"),
        "message": str(job.get("message", ""))[:1200],
        "created_at": job.get("created_at"),
        "updated_at": job.get("updated_at"),
        "finished_at": job.get("finished_at"),
        "events": job.get("events", [])[-12:],
        "options": job.get("run_options", {}),
    }


def recent_jobs(limit: int = 16) -> list[dict]:
    if not manager.JOB_DIR.is_dir():
        return []
    jobs = []
    paths = sorted(
        manager.JOB_DIR.glob("*.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in paths[: max(1, min(limit, 100))]:
        job = read_json(path)
        if isinstance(job, dict):
            jobs.append(compact_job(job))
    return jobs


def chapter_outline(project: Path, number: int) -> dict:
    """Only show a uniquely labelled single-chapter outline, never a volume range."""
    try:
        text = (project / "outline.md").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return {}
    prefix = rf"^[\s*+#-]*第\s*0*{number}\s*章\s*(?:拟写|暂定)?\s*"
    matches = []
    for line in text.splitlines():
        match = re.match(prefix + r"《([^》]{1,80})》[。 ：:·*]*(.*)", line)
        if match:
            title, note = match.groups()
            if re.match(r"^第\s*\d+\s*章", note):
                continue
            matches.append({"title": title, "note": note[:1800]})
    return matches[0] if len(matches) == 1 else {}


def book_summary(book: dict, include_chapters: bool = True) -> dict:
    project = project_for(book)
    state = read_json(project / "chapter_state.json", {}) or {}
    errors = manager.validate_book(book, require_publish_complete=False)
    try:
        author = author_registry.book_author(ROOT, book["id"])
    except author_registry.AuthorConfigError as exc:
        author = None
        errors.append(str(exc))
    chapters = chapter_rows(project, 300) if include_chapters else []
    publish_text = ""
    try:
        publish_text = (project / "publish_config.md").read_text(encoding="utf-8")
    except OSError:
        pass
    writer_url = re.search(
        r"(?m)^\s*fanqie_writer_url\s*:\s*(\S+)\s*$", publish_text
    )
    platform_book_id = re.search(r"(?m)^\s*book_id\s*:\s*(\S+)\s*$", publish_text)
    fanqie_ready = bool(
        writer_url
        and writer_url.group(1).upper() != "UNBOUND"
        and platform_book_id
        and platform_book_id.group(1).upper() != "UNBOUND"
    )
    return {
        "id": book["id"],
        "title": book.get("title", book["id"]),
        "author": author,
        "mode": book.get("mode", "unknown"),
        "enabled": bool(book.get("enabled", True)),
        "daily_target": int(book.get("daily_chapter_target", 1)),
        "publish_times": book.get("default_publish_times", []),
        "last_completed_chapter": int(state.get("last_completed_chapter", 0) or 0),
        "next_chapter_number": int(state.get("next_chapter_number", 1) or 1),
        "last_uploaded_chapter": int(state.get("last_uploaded_chapter", 0) or 0),
        "upload_status": state.get("upload_status", state.get("last_uploaded_status")),
        "fanqie_ready": fanqie_ready,
        "notes_for_next_chapter": state.get("notes_for_next_chapter", ""),
        "next_outline": chapter_outline(project, int(state.get("next_chapter_number") or 1)) if include_chapters else {},
        "validation": {"ok": not errors, "errors": errors[:40]},
        "chapter_count": len(list((project / "chapters").glob("*.md"))),
        "chapters": chapters,
    }


def overview() -> dict:
    data = config()
    books = [book_summary(book) for book in data.get("books", []) if book.get("enabled")]
    return {
        "api_version": API_VERSION,
        "name": "番茄小说工作台",
        "generated_at": datetime.now().astimezone().isoformat(),
        "default_book_id": data.get("default_book_id"),
        "generation_version": generation_version.selected(),
        "books": books,
        "jobs": recent_jobs(),
        "runs": list_runs(),
    }


def chapter_document(book_id: str, number: int) -> dict:
    book = registered_book(book_id)
    project = project_for(book)
    matches = list((project / "chapters").glob(f"{number:04d}-*.md"))
    if len(matches) != 1:
        raise ValueError(f"找不到第 {number} 章")
    text = matches[0].read_text(encoding="utf-8")
    metadata_marker = re.search(r"\n---\s*\n+\s*##\s+Metadata\b", text, re.I)
    narrative = text[: metadata_marker.start()] if metadata_marker else text
    return {
        "book_id": book_id,
        "number": number,
        "filename": matches[0].name,
        "content": narrative.strip(),
    }


def run_metadata_path(run_id: str) -> Path:
    return RUNS_ROOT / f"{run_id}.json"


def refresh_run(meta: dict) -> dict:
    run_id = str(meta.get("id", ""))
    with RUN_LOCK:
        process = RUN_PROCESSES.get(run_id)
        if process is not None:
            code = process.poll()
            if code is not None and meta.get("status") == "running":
                meta["status"] = "success" if code == 0 else "failed"
                meta["exit_code"] = code
                meta["finished_at"] = datetime.now().astimezone().isoformat()
                write_json(run_metadata_path(run_id), meta)
                RUN_PROCESSES.pop(run_id, None)
        elif meta.get("status") == "running":
            pid = int(meta.get("pid", 0) or 0)
            if pid and not manager.process_is_running(pid):
                log_path = RUNS_ROOT / f"{run_id}.log"
                log_tail = ""
                if log_path.is_file():
                    with log_path.open("rb") as handle:
                        handle.seek(max(0, log_path.stat().st_size - 64 * 1024))
                        log_tail = handle.read().decode("utf-8", errors="replace")
                rewrite = meta.get("kind") == "batch_rewrite"
                if (rewrite and "批量重写失败：" in log_tail) or '"result": "failed"' in log_tail or "本次运行失败" in log_tail or "真实读者反馈审稿失败：" in log_tail:
                    meta["status"] = "failed"
                elif (rewrite and "批量重写：完成第 " in log_tail) or '"result": "success"' in log_tail or "真实读者反馈分析完成" in log_tail:
                    meta["status"] = "success"
                else:
                    meta["status"] = "finished"
                meta["finished_at"] = datetime.now().astimezone().isoformat()
                meta["recovered_after_restart"] = True
                write_json(run_metadata_path(run_id), meta)
    return meta


def batch_rewrite_progress(meta: dict) -> dict | None:
    """Read small on-disk artifacts so progress survives truncated logs and restarts."""
    if meta.get("kind") != "batch_rewrite" or meta.get("status") not in ("running", "success"):
        return None
    run_id = str(meta.get("id", ""))
    if not SAFE_JOB_ID.fullmatch(run_id):
        return None
    log_path = RUNS_ROOT / f"{run_id}.log"
    if not log_path.is_file():
        return None
    with log_path.open("r", encoding="utf-8", errors="replace") as handle:
        first_line = handle.readline().strip()
    prefix = "批量重写：工作目录 "
    if not first_line.startswith(prefix):
        return None
    work = Path(first_line[len(prefix):]).resolve()
    if work.parent.parent != (ROOT / ".batch_rewrites").resolve():
        return None
    manifest = read_json(work / "manifest.json", {}) or {}
    book_id = str(manifest.get("book_id", ""))
    if work.parent.name != book_id or not re.fullmatch(r"[A-Za-z0-9_-]+", book_id):
        return None
    start = int(manifest.get("from_chapter", 0) or 0)
    last = int(manifest.get("through_chapter", 0) or 0)
    if start < 1 or last < start:
        return None
    stage_project = work / "project"
    stage_state = read_json(stage_project / "chapter_state.json", {}) or {}
    completed_through = int(stage_state.get("last_completed_chapter", start - 1) or 0)
    completed = max(0, min(last - start + 1, completed_through - start + 1))
    total = last - start + 1
    if meta.get("status") == "success" or manifest.get("status") == "completed":
        return {"completed": total, "total": total, "current_chapter": None,
                "stage": "整批完成", "percent": 100}
    current = min(last, start + completed)
    stage_label = "剧情总设计师"
    run_parent = ROOT / ".novel_runs_v3" / book_id
    for candidate in sorted(run_parent.glob(f"{current:04d}-*"), reverse=True):
        run_manifest = read_json(candidate / "manifest.json", {}) or {}
        if Path(run_manifest.get("project", "")).resolve() != stage_project.resolve():
            continue
        if (candidate / "continuity_review.json").is_file():
            stage_label = "连续性验收"
        elif (candidate / "reader_review.json").is_file():
            stage_label = "读者验收"
        elif (candidate / "candidate.md").is_file():
            stage_label = "编辑与审稿"
        elif (candidate / "author_room.md").is_file():
            stage_label = "正文初稿"
        elif (stage_project / "character_threads" / f"{current:04d}" / "00-cast.md").is_file():
            stage_label = "作者房间"
        elif (stage_project / "chapter_plans" / f"{current:04d}.json").is_file():
            stage_label = "人物独立线"
        break
    return {"completed": completed, "total": total, "current_chapter": current,
            "stage": stage_label, "percent": round(completed / total * 100)}


def list_runs(limit: int = 12) -> list[dict]:
    if not RUNS_ROOT.is_dir():
        return []
    rows = []
    paths = sorted(
        RUNS_ROOT.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True
    )
    for path in paths[:limit]:
        meta = read_json(path)
        if isinstance(meta, dict):
            current = refresh_run(meta)
            rows.append({**current, "progress": batch_rewrite_progress(current)})
    return rows


def operational_log_lines(content: str) -> tuple[list[str], bool]:
    """Keep diagnostics and progress while removing model prose and file diffs."""
    kept: list[str] = []
    hidden = False
    in_diff = False
    for raw_line in content.splitlines():
        line = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", raw_line).rstrip()
        stripped = line.strip()
        if stripped.startswith("diff --git "):
            in_diff = True
            hidden = True
            continue
        operational = (
            stripped.startswith(OPERATIONAL_LOG_PREFIXES)
            or bool(SAFE_JSON_LOG_FIELDS.match(line))
            or "退出码" in stripped
            or "回传给 AI 自动修复" in stripped
            or "已由 AI 自动修复" in stripped
            or stripped.startswith("检测到上一轮遗留")
            or "Exception:" in stripped
            or re.match(r"^[A-Za-z_][\w.]*(?:Error|Exception):", stripped) is not None
            or re.search(r"\b(?:ERROR|WARN)\b", stripped) is not None
            or re.match(
                r"(?i)^(?:password|passwd|token|cookie|authorization)\b", stripped
            )
            is not None
        )
        if in_diff and not operational:
            hidden = True
            continue
        if operational:
            in_diff = False
            kept.append(line)
        elif stripped:
            hidden = True
    if hidden:
        kept.insert(0, "[已隐藏小说正文和补丁内容，仅显示进度与报错]")
    return kept, hidden


def run_log(run_id: str, tail_lines: int = 240) -> dict:
    if not SAFE_JOB_ID.fullmatch(run_id):
        raise ValueError("run id 格式不正确")
    tail_lines = max(20, min(int(tail_lines), 500))
    path = RUNS_ROOT / f"{run_id}.log"
    if not path.is_file():
        raise ValueError("找不到该运行日志")
    with path.open("rb") as handle:
        size = path.stat().st_size
        start = max(0, size - MAX_LOG_BYTES)
        handle.seek(start)
        raw = handle.read()
    content = raw.decode("utf-8", errors="replace")
    if start:
        content = content.split("\n", 1)[-1]
    lines, content_hidden = operational_log_lines(content)
    filtered_line_count = len(lines)
    lines = lines[-tail_lines:]
    hidden_notice = "[已隐藏小说正文和补丁内容，仅显示进度与报错]"
    if content_hidden and hidden_notice not in lines:
        lines.insert(0, hidden_notice)
    clipped_lines = []
    for line in lines:
        line = re.sub(
            r"(?i)\b(password|passwd|token|cookie|authorization)\b\s*[:=]\s*\S+",
            r"\1=<已隐藏>",
            line,
        )
        if len(line) > MAX_LOG_LINE_LENGTH:
            line = line[:MAX_LOG_LINE_LENGTH] + "… [本行过长，已截断]"
        clipped_lines.append(line)
    error_summary = ""
    for line in reversed(clipped_lines):
        stripped = line.strip()
        if stripped.startswith("V3 错误：") or re.match(
            r"^[A-Za-z_][\w.]*(?:Error|Exception):", stripped
        ):
            error_summary = stripped
            break
    for line in reversed(clipped_lines):
        if error_summary:
            break
        stripped = line.strip()
        if (
            "本次运行失败" in stripped
            or "门禁未通过" in stripped
            or "项目校验失败" in stripped
            or "执行失败" in stripped
            or "ERROR" in stripped
            or "Exception:" in stripped
        ):
            error_summary = stripped
            break
    meta = read_json(run_metadata_path(run_id), {}) or {}
    return {
        "id": run_id,
        "status": refresh_run(meta).get("status", "unknown") if meta else "unknown",
        "content": "\n".join(clipped_lines),
        "truncated": bool(start or filtered_line_count > tail_lines),
        "content_hidden": content_hidden,
        "error_summary": error_summary,
        "context_limit": {
            "lines": tail_lines,
            "max_lines": 500,
            "max_bytes": MAX_LOG_BYTES,
        },
        "updated_at": datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(),
    }


def launch_command(command: list[str], kind: str, label: str) -> dict:
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
    RUNS_ROOT.mkdir(parents=True, exist_ok=True)
    log_path = RUNS_ROOT / f"{run_id}.log"
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    child_env = os.environ.copy()
    child_env["PYTHONIOENCODING"] = "utf-8"
    child_env["PYTHONUTF8"] = "1"
    log_handle = log_path.open("w", encoding="utf-8")
    try:
        process = subprocess.Popen(
            command,
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
            start_new_session=os.name != "nt",
            env=child_env,
        )
    finally:
        log_handle.close()
    meta = {
        "id": run_id,
        "kind": kind,
        "label": label,
        "status": "running",
        "pid": process.pid,
        "started_at": datetime.now().astimezone().isoformat(),
        "finished_at": None,
        "exit_code": None,
    }
    write_json(run_metadata_path(run_id), meta)
    with RUN_LOCK:
        RUN_PROCESSES[run_id] = process
    return meta


def cancel_run(payload: dict) -> dict:
    run_id = str(payload.get("run_id", ""))
    if not SAFE_JOB_ID.fullmatch(run_id):
        raise ValueError("任务 id 格式不正确")
    path = run_metadata_path(run_id)
    meta = read_json(path)
    if not isinstance(meta, dict) or meta.get("id") != run_id:
        raise ValueError("找不到任务")
    with RUN_LOCK:
        process = RUN_PROCESSES.get(run_id)
        if meta.get("status") != "running" or process is None or process.poll() is not None:
            raise ValueError("任务已结束或不属于当前服务，刷新状态后重试")
        if os.name == "nt":
            stopped = subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if stopped.returncode != 0 and process.poll() is None:
                raise RuntimeError("停止任务进程失败")
        else:
            os.killpg(process.pid, signal.SIGTERM)
        meta["status"] = "cancelled"
        meta["finished_at"] = datetime.now().astimezone().isoformat()
        meta["exit_code"] = process.poll()
        write_json(path, meta)
        RUN_PROCESSES.pop(run_id, None)
    return meta


def launch_generation(payload: dict) -> dict:
    with WRITING_LOCK:
        return _launch_generation(payload)


def _launch_generation(payload: dict) -> dict:
    count = int(payload.get("count", 1))
    if not 1 <= count <= 20:
        raise ValueError("单次生成章数必须在 1—20 之间")
    scope = str(payload.get("book_id", ""))
    sync_git = payload.get("sync_git", False)
    publish_fanqie = payload.get("publish_fanqie", False)
    if not isinstance(sync_git, bool) or not isinstance(publish_fanqie, bool):
        raise ValueError("sync_git 和 publish_fanqie 必须是布尔值")
    version = generation_version.selected()
    if version == "v3" and (sync_git or publish_fanqie):
        raise ValueError("V3 新生成链当前只支持本地归档，请关闭 Git/番茄同步选项")
    selected_books: list[dict]
    if scope == "all":
        selected_books = [
            book for book in config().get("books", []) if book.get("enabled", True)
        ]
    else:
        selected_books = [registered_book(scope)]
    author_errors = author_registry.binding_errors(ROOT, selected_books)
    if author_errors:
        raise ValueError("作者门禁未通过：" + "；".join(author_errors))
    if any(run.get("status") == "running" and run.get("kind", "").startswith("overview_")
           for run in list_runs(100)):
        raise ValueError("正在进行章节创作，请等任务完成后再自动生成")
    for selected in selected_books:
        state = read_json(project_for(selected) / "chapter_state.json", {}) or {}
        number = int(state.get("next_chapter_number") or 1)
        handoff = overview_handoff_service._run(ROOT, selected["id"], number)
        if handoff:
            meta = read_json(handoff / "overview_handoff.json", {}) or {}
            if meta.get("preview_digest") or meta.get("status") == "expanding":
                raise ValueError(f"第 {number} 章尚未确认，请先返回创作页审阅，避免自动生成另一个版本")
    if publish_fanqie:
        unbound = [
            book.get("title", book["id"])
            for book in selected_books
            if not book_summary(book, include_chapters=False)["fanqie_ready"]
        ]
        if unbound:
            raise ValueError(
                "以下作品尚未绑定番茄正式环境：" + "、".join(unbound)
            )
    command = [sys.executable, str(ROOT / "xiaoshuo.py"), str(count)]
    command.extend(["--generation-version", version])
    command.append("--sync-git" if sync_git else "--no-sync-git")
    command.append(
        "--publish-fanqie" if publish_fanqie else "--no-publish-fanqie"
    )
    if scope == "all":
        command.append("--all")
        label = f"{version.upper()} 全部作品各生成 {count} 章"
    else:
        book = selected_books[0]
        command.extend(["--book", book["id"]])
        label = f"{version.upper()}《{book.get('title', book['id'])}》生成 {count} 章"
    deliveries = ["本地归档"]
    if publish_fanqie:
        deliveries.append("番茄正式环境")
    if sync_git:
        deliveries.append("Git")
    label += " · " + " + ".join(deliveries)
    return launch_command(command, "generate", label)


def launch_resume(payload: dict) -> dict:
    job_id = str(payload.get("job_id", ""))
    if not SAFE_JOB_ID.fullmatch(job_id):
        raise ValueError("job id 格式不正确")
    job = manager.read_job(job_id)
    book_id = str(job.get("book_id", ""))
    registered_book(book_id)
    command = [
        sys.executable,
        str(ROOT / "xiaoshuo.py"),
        "--resume",
        job_id,
        "--book",
        book_id,
    ]
    return launch_command(command, "resume", f"续跑任务 {job_id}")


def launch_batch_rewrite(payload: dict) -> dict:
    book_id = str(payload.get("book_id", "")).strip()
    book = registered_book(book_id)
    try:
        start = int(payload.get("from_chapter"))
    except (TypeError, ValueError) as exc:
        raise ValueError("请选择有效的起始章节") from exc
    if generation_version.selected() != "v3":
        raise ValueError("批量重写需要先在系统设置中启用 V3 流水线")
    if any(run.get("status") == "running" for run in list_runs(100)):
        raise ValueError("当前有后台任务正在运行，请等待任务结束后再批量重写")
    from batch_rewrite import validate_request
    last = validate_request(project_for(book), start)
    label = f"V3《{book.get('title', book_id)}》批量重写第 {start}—{last} 章 · 仅本地"
    return launch_command([sys.executable, str(ROOT / "batch_rewrite.py"), "--book", book_id,
                           "--from-chapter", str(start)], "batch_rewrite", label)


def launch_human_polish(payload: dict) -> dict:
    book_id = str(payload.get("book_id", "")).strip()
    book = registered_book(book_id)
    chapter = int(payload.get("chapter"))
    human_draft_service.validate_polish_request(ROOT, book_id, chapter)
    if any(run.get("status") == "running" for run in list_runs(100)):
        raise ValueError("当前有后台任务正在运行，请等待后再润色")
    return launch_command(
        [sys.executable, str(ROOT / "human_draft_worker.py"), "--book", book_id,
         "--chapter", str(chapter)],
        "human_polish", f"《{book.get('title', book_id)}》第 {chapter} 章手写稿润色预览",
    )


def launch_human_plan(payload: dict) -> dict:
    book_id = str(payload.get("book_id", "")).strip()
    book = registered_book(book_id)
    chapter = int(payload.get("chapter"))
    human_draft_service.validate_plan_request(ROOT, book_id, chapter)
    if any(run.get("status") == "running" for run in list_runs(100)):
        raise ValueError("当前有后台任务正在运行，请等待后再生成规划")
    return launch_command(
        [sys.executable, str(ROOT / "human_draft_worker.py"), "--book", book_id,
         "--chapter", str(chapter), "--plan"],
        "human_plan", f"《{book.get('title', book_id)}》第 {chapter} 章手写前规划",
    )


def launch_overview_handoff(payload: dict, action: str) -> dict:
    with WRITING_LOCK:
        return _launch_overview_handoff(payload, action)


def _launch_overview_handoff(payload: dict, action: str) -> dict:
    book_id = str(payload.get("book_id", "")).strip()
    book = registered_book(book_id)
    chapter = int(payload.get("chapter"))
    if any(run.get("status") == "running" for run in list_runs(100)):
        raise ValueError("当前有后台任务正在运行，请等待任务结束")
    command = [sys.executable, str(ROOT / "overview_handoff_service.py"), action,
               "--book", book_id, "--chapter", str(chapter)]
    if action == "prepare":
        overview_handoff_service.validate_prepare(ROOT, book_id, chapter)
        request = str(payload.get("request") or "").strip()
        if len(request) > 2000:
            raise ValueError("本章要求限 2000 字")
        if request:
            command.append("--question=" + request)
        label = f"《{book.get('title', book_id)}》第 {chapter} 章生成写前总览"
    else:
        overview_handoff_service.validate_pending(ROOT, book_id, chapter, action,
                                                   payload.get("revision"), payload.get("question"),
                                                   payload.get("question_index"))
        command.extend(["--revision", str(payload.get("revision", ""))])
        if action in ("adjust", "confirm", "redraft", "restore"):
            digest = str(payload.get("digest", ""))
            _, run, meta = overview_handoff_service._paths(ROOT, book_id, chapter)
            overview_handoff_service.check_preview(run, meta, payload.get("revision"), digest)
            command.extend(["--digest", digest])
        if action == "adjust" and not 1 <= len(str(payload.get("question") or "").strip()) <= 2000:
            raise ValueError("修改意见限 1 至 2000 字")
        if action in ("ask", "adjust"):
            command.append("--question=" + str(payload.get("question", "")))
        if action == "revise":
            command.extend(["--question-index", str(payload.get("question_index"))])
        label = f"《{book.get('title', book_id)}》第 {chapter} 章" + ({"preview": "生成正文供审阅", "confirm": "确认归档", "adjust": "按意见修改正文", "ask": "作者答疑", "revise": "生成总览修改稿", "summarize": "总结修改理解"}.get(action, "按总览扩写"))
    return launch_command(command, f"overview_{action}", label)


def resume_batch_rewrite(payload: dict) -> dict:
    run_id = str(payload.get("run_id", ""))
    if not SAFE_JOB_ID.fullmatch(run_id):
        raise ValueError("任务 id 格式不正确")
    previous = read_json(run_metadata_path(run_id), {}) or {}
    if previous.get("kind") != "batch_rewrite" or refresh_run(previous).get("status") != "failed":
        raise ValueError("这不是可续跑的失败批量重写任务")
    log_path = RUNS_ROOT / f"{run_id}.log"
    if not log_path.is_file():
        raise ValueError("找不到批量重写工作目录")
    with log_path.open("r", encoding="utf-8", errors="replace") as handle:
        first_line = handle.readline().strip()
    prefix = "批量重写：工作目录 "
    if not first_line.startswith(prefix):
        raise ValueError("批量重写日志缺少工作目录")
    work = Path(first_line[len(prefix):]).resolve()
    if work.parent.parent != (ROOT / ".batch_rewrites").resolve():
        raise ValueError("批量重写工作目录越界")
    manifest = read_json(work / "manifest.json", {}) or {}
    book_id = str(manifest.get("book_id", ""))
    book = registered_book(book_id)
    start = int(manifest.get("from_chapter", 0))
    from batch_rewrite import resume_workspace, validate_request
    from novel_engine_v3 import AuthorEngine
    if validate_request(project_for(book), start) != int(manifest.get("through_chapter", 0)):
        raise ValueError("作品章节范围已变化，不能续跑旧批次")
    # The runner repeats these checks before touching any chapter.
    resume_workspace(AuthorEngine(ROOT), book_id, work, start, int(manifest.get("through_chapter", 0)))
    if any(run.get("status") == "running" for run in list_runs(100)):
        raise ValueError("当前有后台任务正在运行，请等待后再续跑")
    label = f"V3《{book.get('title', book_id)}》续跑批量重写第 {start}—{manifest['through_chapter']} 章 · 仅本地"
    return launch_command([sys.executable, str(ROOT / "batch_rewrite.py"), "--book", book_id,
                           "--from-chapter", str(start), "--resume-work", str(work)],
                          "batch_rewrite", label)


def launch_reader_feedback(payload: dict) -> dict:
    item = reader_feedback_service.create_feedback(ROOT, payload)
    command = [
        sys.executable,
        str(ROOT / "reader_feedback_worker.py"),
        "--book",
        item["book_id"],
        "--feedback-id",
        item["id"],
    ]
    try:
        review_label = str(item.get("review_mode_label", "双重审稿"))
        run = launch_command(
            command,
            "reader_feedback",
            f"《{item['book_title']}》第 {item['chapter']} 章{review_label}",
        )
    except Exception as exc:
        reader_feedback_service.update_status(
            ROOT,
            item["book_id"],
            item["id"],
            status="failed",
            message=f"无法启动{item.get('review_mode_label', '审稿')}：{exc}",
        )
        raise
    reader_feedback_service.update_status(
        ROOT,
        item["book_id"],
        item["id"],
        status="queued",
        message=f"反馈已保存，{item.get('review_mode_label', '审稿')}任务已启动",
        run_id=run["id"],
    )
    return {
        "feedback": reader_feedback_service.feedback_item(
            ROOT, item["book_id"], item["id"]
        ),
        "run": run,
    }


def retry_reader_feedback(payload: dict) -> dict:
    book_id = str(payload.get("book_id", ""))
    feedback_id = str(payload.get("feedback_id", ""))
    item = reader_feedback_service.feedback_item(ROOT, book_id, feedback_id)
    if item["status"] != "failed":
        raise ValueError("只有失败的审稿任务可以重新运行")
    source = Path(item["chapter_file"])
    if not source.is_file() or hashlib.sha256(
        source.read_text(encoding="utf-8").encode("utf-8")
    ).hexdigest() != item["chapter_sha256"]:
        raise ValueError("章节已变化，请针对当前版本重新提交反馈")
    command = [sys.executable, str(ROOT / "reader_feedback_worker.py"),
               "--book", book_id, "--feedback-id", feedback_id]
    run = launch_command(command, "reader_feedback",
                         f"《{item['book_title']}》第 {item['chapter']} 章重新审稿")
    reader_feedback_service.update_status(
        ROOT, book_id, feedback_id, status="queued",
        message="正在重新运行失败的审稿任务", run_id=run["id"],
    )
    return {"feedback": reader_feedback_service.feedback_item(ROOT, book_id, feedback_id),
            "run": run}


def launch_author_dialogue(payload: dict) -> dict:
    book_id = str(payload.get("book_id", "")).strip()
    feedback_id = str(payload.get("feedback_id", "")).strip()
    content = str(payload.get("content", "")).strip()
    queued = reader_feedback_service.append_author_dialogue_message(
        ROOT, book_id, feedback_id, content
    )
    item = reader_feedback_service.feedback_item(ROOT, book_id, feedback_id)
    command = [
        sys.executable,
        str(ROOT / "reader_feedback_worker.py"),
        "--book", book_id,
        "--feedback-id", feedback_id,
        "--follow-up",
    ]
    try:
        run = launch_command(
            command,
            "reader_feedback_dialogue",
            f"《{item['book_title']}》第 {item['chapter']} 章继续讨论作者判断",
        )
    except Exception as exc:
        reader_feedback_service.update_author_dialogue(
            ROOT, book_id, feedback_id,
            status="failed", error=f"无法启动作者回复：{exc}", pending_message_id=None,
        )
        raise
    return {"dialogue": queued["dialogue"], "run": run}


def launch_manual_edit_analysis(book_id: str, chapter: int, edit_id: str) -> dict:
    reader_feedback_service.prepare_manual_edit_analysis(ROOT, book_id, chapter, edit_id)
    book = registered_book(book_id)
    reader_feedback_service.update_manual_edit_status(
        ROOT, book_id, chapter, edit_id, "queued",
    )
    try:
        return launch_command(
            [sys.executable, str(ROOT / "manual_edit_learning_worker.py"),
             "--book", book_id, "--chapter", str(chapter), "--edit-id", edit_id],
            "manual_edit_analysis",
            f"《{book.get('title', book_id)}》第 {chapter} 章手动修改分析",
        )
    except Exception as exc:
        reader_feedback_service.update_manual_edit_status(
            ROOT, book_id, chapter, edit_id, "failed", str(exc),
        )
        raise


def launch_interview_author_review(payload: dict) -> dict:
    book_id = str(payload.get("book_id", "")).strip()
    feedback_id = str(payload.get("feedback_id", "")).strip()
    item = reader_feedback_service.feedback_item(ROOT, book_id, feedback_id)
    command = [
        sys.executable,
        str(ROOT / "reader_feedback_worker.py"),
        "--book", book_id,
        "--feedback-id", feedback_id,
        "--from-interview",
    ]
    run = launch_command(
        command,
        "reader_feedback_author_review",
        f"《{item['book_title']}》第 {item['chapter']} 章理解审校并生成候选修订",
    )
    return {"run": run}


def delete_chapter_tail(payload: dict) -> dict:
    book_id = str(payload.get("book_id", "")).strip()
    chapter = int(payload.get("from_chapter", 0) or 0)
    confirmed = int(payload.get("confirm_from_chapter", 0) or 0)
    book = registered_book(book_id)
    if any(run.get("status") == "running" for run in list_runs(100)):
        raise ValueError("当前有后台任务正在运行，请等待任务结束后再删除章节")
    return chapter_admin_service.delete_chapter_tail(
        project_for(book), book_id, chapter, confirmed_chapter=confirmed
    )


class AppHandler(BaseHTTPRequestHandler):
    server_version = "FanqieWorkbench/1.0"

    def log_message(self, format_string: str, *args) -> None:
        sys.stdout.write("[web] " + format_string % args + "\n")

    def send_json(self, data, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, message: str, status: int) -> None:
        self.send_json({"ok": False, "error": message}, status)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/api/overview":
                self.send_json(overview())
                return
            if parsed.path == "/api/jobs":
                limit = int(parse_qs(parsed.query).get("limit", ["30"])[0])
                self.send_json({"jobs": recent_jobs(limit)})
                return
            if parsed.path == "/api/runs":
                self.send_json({"runs": list_runs()})
                return
            if parsed.path == "/api/run-log":
                query = parse_qs(parsed.query)
                run_id = query.get("run_id", [""])[0]
                tail_lines = int(query.get("tail", ["240"])[0])
                self.send_json(run_log(run_id, tail_lines))
                return
            if parsed.path == "/api/story-documents":
                book_id = parse_qs(parsed.query).get("book_id", [""])[0]
                self.send_json({"documents": settings_service.story_documents(book_id)})
                return
            if parsed.path == "/api/settings":
                query = parse_qs(parsed.query)
                scope = query.get("scope", [""])[0]
                book_id = query.get("book_id", [""])[0]
                self.send_json(settings_service.get_settings(scope, book_id))
                return
            if parsed.path == "/api/character-stories":
                query = parse_qs(parsed.query)
                book_id = query.get("book_id", [""])[0]
                character = query.get("character", [""])[0]
                self.send_json(character_story_service.get_character_stories(book_id, character))
                return
            if parsed.path in ("/api/review-studio", "/api/lesson-review", "/api/review-source"):
                from novel_engine_v3 import lesson_review, rhythm
                from novel_engine_v3.agency import opportunities
                from novel_engine_v3.story_memory import read_object
                from novel_engine_v3.threads import timeline
                query = parse_qs(parsed.query)
                book_id = query.get("book_id", [""])[0]
                project = project_for(registered_book(book_id))
                if parsed.path == "/api/lesson-review":
                    self.send_json(lesson_review.summary(ROOT, project, book_id))
                elif parsed.path == "/api/review-source":
                    self.send_json(lesson_review.chapter_source(project, int(query.get("chapter", ["0"])[0])))
                else:
                    last = int(read_object(project / "chapter_state.json").get("last_completed_chapter", 0))
                    through = int(query.get("through", [last])[0])
                    if not 0 <= through <= last:
                        raise ValueError("只能查看已归档的章节")
                    arcs = timeline(project, through + 1)
                    self.send_json({**rhythm.report(project, through), "last": last,
                                    "board": opportunities(arcs, through + 1), "warnings": arcs["warnings"]})
                return
            if parsed.path == "/api/blind-reading/trial":
                from novel_engine_v3.blind_read import trial_number
                book_id = parse_qs(parsed.query).get("book_id", [""])[0]
                project = project_for(registered_book(book_id))
                self.send_json({"number": trial_number(ROOT, project, book_id)})
                return
            if parsed.path == "/api/blind-reading":
                from novel_engine_v3.blind_read import prepare
                query = parse_qs(parsed.query)
                book_id = query.get("book_id", [""])[0]
                project = project_for(registered_book(book_id))
                self.send_json(prepare(ROOT, project, book_id, int(query.get("chapter", ["0"])[0]),
                                       query.get("mode", [""])[0]))
                return
            if parsed.path == "/api/story-threads":
                from novel_engine_v3.threads import library
                query = parse_qs(parsed.query)
                project = project_for(registered_book(query.get("book_id", [""])[0]))
                through = query.get("through", [""])[0]
                self.send_json(library(project, int(through) if through else None, query.get("q", [""])[0]))
                return
            if parsed.path == "/api/chapter":
                query = parse_qs(parsed.query)
                book_id = query.get("book_id", [""])[0]
                number = int(query.get("number", ["0"])[0])
                self.send_json(chapter_document(book_id, number))
                return
            if parsed.path == "/api/human-draft":
                query = parse_qs(parsed.query)
                book_id = query.get("book_id", [""])[0]
                chapter = int(query.get("chapter", ["0"])[0])
                registered_book(book_id)
                self.send_json(human_draft_service.workspace(ROOT, book_id, chapter))
                return
            if parsed.path == "/api/overview-handoff":
                query = parse_qs(parsed.query)
                book_id = query.get("book_id", [""])[0]
                chapter = int(query.get("chapter", ["0"])[0])
                registered_book(book_id)
                self.send_json(overview_handoff_service.workspace(ROOT, book_id, chapter))
                return
            if parsed.path == "/api/reader-feedback":
                query = parse_qs(parsed.query)
                book_id = query.get("book_id", [""])[0]
                chapter_text = query.get("chapter", [""])[0]
                chapter = int(chapter_text) if chapter_text else None
                book = registered_book(book_id)
                title = str(book.get("title", book_id))
                feedback_runs = [
                    run for run in list_runs(60)
                    if (str(run.get("kind", "")).startswith("reader_feedback")
                        or run.get("kind") == "manual_edit_analysis")
                    and title in str(run.get("label", ""))
                    and (chapter is None or f"第 {chapter} 章" in str(run.get("label", "")))
                ]
                payload = {
                    "items": reader_feedback_service.list_feedback(
                        ROOT, book_id, chapter
                    ),
                    "categories": reader_feedback_service.CATEGORIES,
                    "runs": feedback_runs,
                }
                if chapter is not None:
                    payload.update(reader_feedback_service.chapter_versions(
                        ROOT, book_id, chapter
                    ))
                    payload["manual_edits"] = reader_feedback_service.manual_edit_history(
                        ROOT, book_id, chapter
                    )
                self.send_json(payload)
                return
            self.serve_static(parsed.path)
        except (ValueError, KeyError) as exc:
            self.send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self.send_error_json(f"服务器处理失败：{exc}", HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        origin = self.headers.get("Origin")
        if origin and not re.match(r"^http://(?:127\.0\.0\.1|localhost)(?::\d+)?$", origin):
            self.send_error_json("拒绝非本机页面请求", HTTPStatus.FORBIDDEN)
            return
        if "application/json" not in self.headers.get("Content-Type", ""):
            self.send_error_json("请求必须使用 application/json", HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            return
        try:
            declared_length = int(self.headers.get("Content-Length", "0"))
            body_limits = {
                "/api/settings": 1024 * 1024,
                "/api/story-documents": 1024 * 1024,
                "/api/book/delete": 16 * 1024,
                "/api/character-story": 256 * 1024,
                "/api/reader-feedback": 64 * 1024,
                "/api/reader-feedback/retry": 16 * 1024,
                "/api/reader-feedback/apply": 16 * 1024,
                "/api/reader-feedback/promote": 16 * 1024,
                "/api/reader-feedback/dialogue": 16 * 1024,
                "/api/reader-feedback/interview-answers": 64 * 1024,
                "/api/reader-feedback/manual-edit": 1024 * 1024,
                "/api/reader-feedback/manual-edit/retry": 16 * 1024,
                "/api/reader-feedback/manual-edit/promote": 16 * 1024,
                "/api/chapter/delete-tail": 16 * 1024,
                "/api/chapter/batch-rewrite": 16 * 1024,
                "/api/chapter/batch-rewrite/resume": 16 * 1024,
                "/api/human-draft/save": 256 * 1024,
                "/api/human-draft/plan": 16 * 1024,
                "/api/human-draft/polish": 16 * 1024,
                "/api/overview-handoff/save": 256 * 1024,
                "/api/overview-handoff/prepare": 16 * 1024,
                "/api/overview-handoff/ask": 16 * 1024,
                "/api/overview-handoff/summarize": 16 * 1024,
                "/api/overview-handoff/expand": 16 * 1024,
                "/api/run/cancel": 16 * 1024,
            }
            body_limit = body_limits.get(parsed.path, 64 * 1024)
            if declared_length < 0:
                self.send_error_json("Content-Length 无效", HTTPStatus.BAD_REQUEST)
                return
            if declared_length > body_limit:
                self.send_error_json("请求内容过大", HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                return
            length = declared_length
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            if parsed.path == "/api/lesson-review/decide":
                from novel_engine_v3.lesson_review import decide
                book_id = str(payload.get("book_id", ""))
                self.send_json(decide(ROOT, project_for(registered_book(book_id)), book_id, payload))
                return
            if parsed.path == "/api/blind-reading/vote":
                from novel_engine_v3.blind_read import vote
                book_id = str(payload.get("book_id", ""))
                self.send_json(vote(ROOT, project_for(registered_book(book_id)), book_id, payload))
                return
            if parsed.path == "/api/run":
                self.send_json({"ok": True, "run": launch_generation(payload)}, HTTPStatus.ACCEPTED)
                return
            if parsed.path == "/api/run/cancel":
                self.send_json({"ok": True, "run": cancel_run(payload)})
                return
            if parsed.path == "/api/resume":
                self.send_json({"ok": True, "run": launch_resume(payload)}, HTTPStatus.ACCEPTED)
                return
            if parsed.path == "/api/story-documents":
                with WRITING_LOCK:
                    if any(run.get("status") == "running" for run in list_runs(100)):
                        raise ValueError("请等后台任务结束后再保存小说资料")
                    saved = settings_service.save_story_document(payload)
                self.send_json({"document": saved})
                return
            if parsed.path == "/api/settings":
                self.send_json({"ok": True, "settings": settings_service.save_settings(payload)})
                return
            if parsed.path == "/api/book/delete":
                self.send_json({"ok": True, "deletion": settings_service.delete_book(payload)})
                return
            if parsed.path == "/api/character-story":
                self.send_json({"ok": True, "stories": character_story_service.save_character_story(payload)})
                return
            if parsed.path == "/api/reader-feedback":
                self.send_json(
                    {"ok": True, **launch_reader_feedback(payload)},
                    HTTPStatus.ACCEPTED,
                )
                return
            if parsed.path == "/api/reader-feedback/retry":
                self.send_json({"ok": True, **retry_reader_feedback(payload)}, HTTPStatus.ACCEPTED)
                return
            if parsed.path == "/api/reader-feedback/apply":
                book_id = str(payload.get("book_id", ""))
                feedback_id = str(payload.get("feedback_id", ""))
                self.send_json({
                    "ok": True,
                    **reader_feedback_service.apply_revision(
                        ROOT, book_id, feedback_id
                    ),
                })
                return
            if parsed.path == "/api/reader-feedback/manual-edit":
                book_id = str(payload.get("book_id", ""))
                chapter = int(payload.get("chapter"))
                saved = reader_feedback_service.save_manual_revision(
                    ROOT, book_id, chapter, payload.get("content"), payload.get("sha256"),
                )
                edit_id = saved["receipt"]["edit_id"]
                run = None
                analysis_error = ""
                try:
                    run = launch_manual_edit_analysis(book_id, chapter, edit_id)
                except Exception as exc:
                    analysis_error = str(exc)
                    reader_feedback_service.update_manual_edit_status(
                        ROOT, book_id, chapter, edit_id, "failed", analysis_error,
                    )
                self.send_json({"ok": True, **saved, "run": run,
                                "analysis_error": analysis_error,
                                "manual_edits": reader_feedback_service.manual_edit_history(
                                    ROOT, book_id, chapter,
                                )})
                return
            if parsed.path == "/api/reader-feedback/manual-edit/retry":
                book_id = str(payload.get("book_id", ""))
                chapter = int(payload.get("chapter"))
                edit_id = str(payload.get("edit_id", ""))
                record = reader_feedback_service.manual_edit_record(ROOT, book_id, chapter, edit_id)
                if record["status"] not in {"failed", "unavailable"} and not (
                    record["status"] == "completed" and not record["structured_analysis"]
                ):
                    raise ValueError("只有失败或旧版手动修改记录可以重新分析")
                run = launch_manual_edit_analysis(book_id, chapter, edit_id)
                self.send_json({"ok": True, "run": run,
                                "manual_edits": reader_feedback_service.manual_edit_history(
                                    ROOT, book_id, chapter,
                                )}, HTTPStatus.ACCEPTED)
                return
            if parsed.path == "/api/reader-feedback/manual-edit/promote":
                book_id = str(payload.get("book_id", ""))
                chapter = int(payload.get("chapter"))
                edit_id = str(payload.get("edit_id", ""))
                index = int(payload.get("candidate_index"))
                self.send_json({"ok": True, **reader_feedback_service.promote_manual_edit_learning(
                    ROOT, book_id, chapter, edit_id, index,
                )})
                return
            if parsed.path == "/api/reader-feedback/promote":
                book_id = str(payload.get("book_id", ""))
                feedback_id = str(payload.get("feedback_id", ""))
                scope = payload.get("scope")
                self.send_json({
                    "ok": True,
                    **reader_feedback_service.promote_learning(
                        ROOT, book_id, feedback_id, scope
                    ),
                })
                return
            if parsed.path == "/api/reader-feedback/dialogue":
                self.send_json(
                    {"ok": True, **launch_author_dialogue(payload)},
                    HTTPStatus.ACCEPTED,
                )
                return
            if parsed.path == "/api/reader-feedback/interview-answers":
                book_id = str(payload.get("book_id", ""))
                feedback_id = str(payload.get("feedback_id", ""))
                answers = payload.get("answers", {})
                saved = reader_feedback_service.save_chapter_interview_answers(
                    ROOT, book_id, feedback_id, answers, payload.get("response")
                )
                review = launch_interview_author_review({
                    "book_id": book_id, "feedback_id": feedback_id,
                })
                reader_feedback_service.update_status(
                    ROOT, book_id, feedback_id, status="analyzing",
                    message="正在理解主作者的审校判断并生成候选修订稿",
                    run_id=review["run"]["id"],
                )
                self.send_json({"ok": True, "answers": saved, "review": review}, HTTPStatus.ACCEPTED)
                return
            if parsed.path == "/api/chapter/delete-tail":
                self.send_json({"ok": True, "deletion": delete_chapter_tail(payload)})
                return
            if parsed.path == "/api/chapter/batch-rewrite":
                self.send_json({"ok": True, "run": launch_batch_rewrite(payload)}, HTTPStatus.ACCEPTED)
                return
            if parsed.path == "/api/chapter/batch-rewrite/resume":
                self.send_json({"ok": True, "run": resume_batch_rewrite(payload)}, HTTPStatus.ACCEPTED)
                return
            if parsed.path == "/api/human-draft/save":
                book_id = str(payload.get("book_id", ""))
                registered_book(book_id)
                chapter = int(payload.get("chapter"))
                result = human_draft_service.save_draft(
                    ROOT, book_id, chapter, payload.get("content"), str(payload.get("revision", ""))
                )
                self.send_json({"ok": True, **result})
                return
            if parsed.path == "/api/human-draft/polish":
                self.send_json({"ok": True, "run": launch_human_polish(payload)}, HTTPStatus.ACCEPTED)
                return
            if parsed.path == "/api/human-draft/plan":
                self.send_json({"ok": True, "run": launch_human_plan(payload)}, HTTPStatus.ACCEPTED)
                return
            if parsed.path == "/api/overview-handoff/save":
                book_id = str(payload.get("book_id", ""))
                registered_book(book_id)
                with WRITING_LOCK:
                    if any(run.get("status") == "running" and run.get("kind", "").startswith("overview_")
                           for run in list_runs(100)):
                        raise ValueError("正在处理章节构思，请等当前任务结束后再保存")
                    result = overview_handoff_service.save(ROOT, book_id, int(payload.get("chapter")),
                                                           payload.get("content"), str(payload.get("revision", "")))
                self.send_json({"ok": True, **result})
                return
            for action in ("prepare", "ask", "revise", "summarize", "expand", "preview", "adjust", "confirm", "redraft", "restore"):
                if parsed.path == f"/api/overview-handoff/{action}":
                    self.send_json({"ok": True, "run": launch_overview_handoff(payload, action)}, HTTPStatus.ACCEPTED)
                    return
            self.send_error_json("接口不存在", HTTPStatus.NOT_FOUND)
        except settings_service.SettingsConflict as exc:
            self.send_error_json(str(exc), HTTPStatus.CONFLICT)
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            self.send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self.send_error_json(f"启动失败：{exc}", HTTPStatus.INTERNAL_SERVER_ERROR)

    def serve_static(self, request_path: str) -> None:
        if not WEB_ROOT.is_dir():
            self.send_error_json(
                "React 前端尚未构建；请在 web 目录运行 npm install 和 npm run build",
                HTTPStatus.SERVICE_UNAVAILABLE,
            )
            return
        relative = "index.html" if request_path in {"", "/"} else request_path.lstrip("/")
        candidate = (WEB_ROOT / relative).resolve()
        if WEB_ROOT != candidate and WEB_ROOT not in candidate.parents:
            self.send_error_json("路径越界", HTTPStatus.FORBIDDEN)
            return
        if not candidate.is_file():
            candidate = WEB_ROOT / "index.html"
        body = candidate.read_bytes()
        mime = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        if mime.startswith("text/") or mime in {"application/javascript", "application/json"}:
            mime += "; charset=utf-8"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)


def main() -> int:
    parser = argparse.ArgumentParser(description="启动番茄小说本地前后端工作台")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("端口必须在 1024—65535 之间")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), AppHandler)
    url = f"http://127.0.0.1:{args.port}"
    print(f"番茄小说工作台已启动：{url}")
    print("按 Ctrl+C 停止；服务只监听本机。")
    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
