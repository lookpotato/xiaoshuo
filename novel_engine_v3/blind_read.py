"""Local paired readings. Reveal labels after voting, never replace a manuscript."""
import hashlib
import hmac
import json
import secrets
import re
from datetime import datetime
from pathlib import Path

from novel_reader_gate import chapter_narrative_text
from .story_memory import read_object

_KEY = secrets.token_bytes(32)
DIMENSIONS = ("对白自然度", "人物可信度", "情节推进", "继续阅读意愿")


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def trial_pair(root, book_id, chapter):
    """Only files named in the matching local trial manifest can be previewed."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", book_id):
        return None
    home = (root / "docs/试读").resolve()
    spec = read_object(home / f"{book_id}-{chapter:04d}.json")
    versions = spec.get("versions")
    if (spec.get("book_id") != book_id or spec.get("chapter") != chapter
            or not isinstance(versions, list) or len(versions) != 2):
        return None
    texts, labels = [], []
    for version in versions:
        if not isinstance(version, dict):
            return None
        name, label = version.get("file"), version.get("label")
        if (not isinstance(name, str) or Path(name).name != name or not name.endswith(".md")
                or not isinstance(label, str) or not label.strip() or label == "相当"):
            return None
        file = home / name
        if not file.is_file() or file.resolve().parent != home:
            return None
        heading = file.read_text(encoding="utf-8-sig").partition("\n")[0]
        if not re.match(rf"^#\s*第\s*{chapter}\s*章\s+", heading):
            return None
        texts.append(chapter_narrative_text(file))
        labels.append(label)
    if not all(texts) or texts[0] == texts[1] or labels[0] == labels[1]:
        return None
    return ("独立试稿", *texts, *labels)


def trial_number(root, project, book_id):
    state = read_object(project / "chapter_state.json")
    number = int(state.get("last_completed_chapter", 0)) + 1
    if (number != state.get("next_chapter_number") or list((project / "chapters").glob(f"{number:04d}-*.md"))):
        return None
    return number if trial_pair(root, book_id, number) else None


def pairs(root, project, book_id, chapter):
    state = read_object(project / "chapter_state.json")
    if not 0 < chapter <= int(state.get("last_completed_chapter", 0)):
        if chapter == trial_number(root, project, book_id):
            pair = trial_pair(root, book_id, chapter)
            if pair:
                return {"trial": pair}
        raise ValueError("该章未归档或没有可对照的独立试稿")
    files = list((project / "chapters").glob(f"{chapter:04d}-*.md"))
    if len(files) != 1:
        raise ValueError("本章正文缺失或有多个版本")
    text = chapter_narrative_text(files[0])
    result = {}
    if book_id == "night-floor" and chapter == 28:
        sample = root / "docs/试读/旧楼第28章对白候选.md"
        start = "刘桂芳一直没说话，这时将照片慢慢往信封里装。"
        end = "急用的东西，能不能先给我记上？”"
        if (sample.is_file() and text.count(start) == text.count(end) == 1
                and text.index(start) < text.index(end)):
            original = text[text.index(start):text.index(end) + len(end)]
            other = chapter_narrative_text(sample)
            if original and other and other != original:
                result["dialogue"] = ("对白片段", original, other, "现稿", "试读改稿")
    parent = root / ".novel_runs_v3" / book_id
    for run in sorted(parent.glob(f"{chapter:04d}-*"), reverse=True):
        meta = read_object(run / "manifest.json")
        if (meta.get("book_id") != book_id or meta.get("chapter") != chapter
                or meta.get("original_chapter") or not isinstance(meta.get("project"), str)
                or Path(meta["project"]).resolve() != project.resolve()):
            continue
        for filename in ("candidate.before_repair.1.md", "deep_edit.result.md"):
            path = run / filename
            if not path.is_file():
                continue
            first = path.read_text(encoding="utf-8-sig").strip()
            if not first.startswith("# ") or "\n" not in first:
                continue
            first = first.split("\n", 1)[1].split("\n---", 1)[0].strip()
            if (len(first) >= 900 and 0.6 <= len(first) / max(1, len(text)) <= 1.6
                    and first != text and not first.startswith("```")):
                result["chapter"] = ("完整章节", first, text, "历史深编稿", "当前归档稿")
            break
        if "chapter" in result:
            break
    return result


def _identity(book_id, number, mode, pair):
    return _digest(json.dumps([book_id, number, mode, *pair[1:]]))


def _layout(identity, token):
    if not isinstance(token, str) or len(token) != 32:
        raise ValueError("试读凭据无效")
    signature = hmac.new(_KEY, (identity + token).encode(), hashlib.sha256).hexdigest()
    return int(signature[0], 16) % 2, signature


def prepare(root, project, book_id, chapter, mode=""):
    options = pairs(root, project, book_id, chapter)
    if not options:
        return {"options": []}
    mode = mode or next(iter(options))
    if mode not in options:
        raise ValueError("试读版本已变化，请重新加载")
    pair = options[mode]
    identity = _identity(book_id, chapter, mode, pair)
    token = secrets.token_hex(16)
    flip, signature = _layout(identity, token)
    return {"options": [{"mode": k, "name": v[0]} for k, v in options.items()],
            "chapter": chapter, "mode": mode, "token": token, "signature": signature,
            "a": pair[1 + flip], "b": pair[2 - flip], "dimensions": DIMENSIONS}


def vote(root, project, book_id, payload):
    chapter, mode = int(payload["chapter"]), payload.get("mode")
    if mode not in ("dialogue", "chapter", "trial"):
        raise ValueError("试读类型无效")
    pair = pairs(root, project, book_id, chapter).get(mode)
    if not pair:
        raise ValueError("试读版本已失效")
    identity = _identity(book_id, chapter, mode, pair)
    flip, signature = _layout(identity, payload.get("token"))
    if not hmac.compare_digest(signature.encode(), str(payload.get("signature")).encode()):
        raise ValueError("稿件或工作台会话已变化，请重新试读")
    ratings = payload.get("ratings")
    if (not isinstance(ratings, dict) or set(ratings) != set(DIMENSIONS)
            or any(value not in ("A", "B", "相当") for value in ratings.values())):
        raise ValueError("请完成全部四项选择")
    note = payload.get("note", "")
    if not isinstance(note, str) or len(note) > 1000:
        raise ValueError("试读备注最多1000字")
    labels = {"A": pair[3 + flip], "B": pair[4 - flip], "相当": "相当"}
    saved = {"book_id": book_id, "chapter": chapter, "mode": mode, "pair_sha256": identity,
             "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
             "ratings": {k: labels[v] for k, v in ratings.items()}, "note": note.strip(),
             "labels": labels}
    folder = root / ".web_runtime" / "blind_readings" / identity
    folder.mkdir(exist_ok=True, parents=True)
    target = folder / (signature + ".json")
    try:
        with target.open("x", encoding="utf8") as handle:
            json.dump(saved, handle, ensure_ascii=False, indent=2)
    except FileExistsError:
        raise ValueError("本轮已提交，请勿重复记录") from None
    summary = {k: {label: 0 for label in labels.values()} for k in DIMENSIONS}
    total = 0
    for path in folder.glob("*.json"):
        item = read_object(path)
        if item.get("pair_sha256") != identity or not isinstance(item.get("ratings"), dict):
            continue
        if all(item["ratings"].get(k) in labels.values() for k in DIMENSIONS):
            total += 1
            for key in DIMENSIONS:
                summary[key][item["ratings"][key]] += 1
    return {"labels": labels, "summary": summary, "total": total}
