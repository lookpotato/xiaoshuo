"""Book-local editorial judgments, distinct from model observations."""
import hashlib
import json
from datetime import datetime
from threading import Lock

from .rhythm import chapters
from .story_memory import lesson_catalog, read_object

_LOCK = Lock()
RATINGS = ("有帮助", "问题仍在", "不适用")


def _storage(root, book_id):
    key = hashlib.sha256(book_id.encode()).hexdigest()
    return root / ".web_runtime" / "lesson_review" / (key + ".json")


def _read(root, book_id):
    path = _storage(root, book_id)
    if not path.exists():
        return {"revision": 0, "paused": [], "ratings": {}}
    saved = read_object(path)
    if (not isinstance(saved.get("ratings"), dict) or type(saved.get("revision")) is not int
            or not isinstance(saved.get("paused"), list)):
        raise ValueError("本机经验复核记录异常，已保留原文件")
    return saved


def paused_keys(root, book_id):
    return _read(root, book_id)["paused"]


def observations(run, continuity, body):
    """Only count grounded matches to the actual recommendations for this draft."""
    try:
        items = json.loads((run / "scene_lessons.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    if not isinstance(items, list):
        return []
    judgments = continuity.get("lesson_review")
    judgments = judgments if isinstance(judgments, list) else []
    result = []
    for i, item in enumerate(items[:3], 1):
        if not isinstance(item, dict) or not isinstance(item.get("key"), str):
            continue
        row = {"key": item["key"], "slot": i}
        candidates = [e for e in judgments if isinstance(e, dict) and type(e.get("slot")) is int and e["slot"] == i]
        if len(candidates) == 1:
            value = candidates[0]
            quote = value.get("quote")
            if (value.get("finding") in ("可见落实", "疑似复发")
                    and isinstance(quote, str) and 6 <= len(quote.strip()) <= 240
                    and quote.strip() in body and isinstance(value.get("reason"), str) and value["reason"].strip()):
                row.update(finding=value["finding"], quote=quote.strip(), reason=value["reason"].strip()[:200])
        result.append(row)
    return result


def _last(project):
    return int(read_object(project / "chapter_state.json").get("last_completed_chapter", 0))


def summary(root, project, book_id):
    saved = _read(root, book_id)
    catalog = lesson_catalog(project, book_id)
    book = {}
    for key, rule in catalog.items():
        book[key] = {**rule, "paused": key in saved["paused"], "records": [],
                     "recommended": 0, "cited": 0, "ratings": {r: 0 for r in RATINGS}}
    for number, title, text, digest, review in chapters(project, _last(project)):
        model = review.get("lesson_observations")
        by_key = {x["key"]: x for x in model if isinstance(x, dict)
                  and isinstance(x.get("key"), str)} if isinstance(model, list) else {}
        local = saved["ratings"].get(str(number), {})
        for key in set(by_key).union(local).intersection(book):
            rule = book[key]
            row = {"chapter": number, "title": title}
            if key in by_key:
                item = by_key[key]
                rule["recommended"] += 1
                row["recommended"] = True
                if (isinstance(item.get("quote"), str) and len(item["quote"]) >= 6
                        and item["quote"] in text and isinstance(item.get("reason"), str)
                        and item.get("finding") in ("可见落实", "疑似复发")):
                    rule["cited"] += 1
                    row["model"] = {k: item[k] for k in ("quote", "finding", "reason")}
            rating = local.get(key)
            if (isinstance(rating, dict) and rating.get("digest") == digest and rating.get("rating") in RATINGS
                    and isinstance(rating.get("quote"), str) and rating["quote"] in text):
                rule["ratings"][rating["rating"]] += 1
                row["human"] = rating
            if len(row) > 2:
                rule["records"].append(row)
    items = list(book.values())
    for rule in items:
        rule["records"].reverse()
    return {"items": items, "revision": saved["revision"], "last": _last(project)}


def chapter_source(project, number):
    if not 0 < number <= _last(project):
        raise ValueError("仅能复核已归档章节")
    data = next(chapters(project, number, number), None)
    if not data:
        raise ValueError("本章正文缺失或不唯一")
    _, title, text, digest, _ = data
    return {"chapter": number, "title": title, "body": text, "digest": digest}


def decide(root, project, book_id, payload):
    from .archive_io import replace_bytes
    key = payload.get("key")
    action = payload.get("action")
    with _LOCK:
        if not isinstance(key, str) or key not in lesson_catalog(project, book_id):
            raise ValueError("经验已变化，刷新后再复核")
        saved = _read(root, book_id)
        if payload.get("revision") != saved["revision"]:
            raise ValueError("复核记录已更新，请刷新")
        if action in ("pause", "resume"):
            paused = set(saved["paused"])
            if action == "pause":
                paused.add(key)
            else:
                paused.discard(key)
            saved["paused"] = sorted(paused)
        elif action in ("rate", "clear"):
            number = payload.get("chapter")
            if type(number) is not int:
                raise ValueError("请选择章节")
            source = chapter_source(project, number)
            if payload.get("digest") != source["digest"]:
                raise ValueError("正文已修改，请重新选择原句")
            group = saved["ratings"].setdefault(str(number), {})
            if action == "clear":
                group.pop(key, None)
            else:
                quote, note = payload.get("quote"), payload.get("note", "")
                if payload.get("rating") not in RATINGS:
                    raise ValueError("请选择评价")
                if (not isinstance(quote, str) or not 6 <= len(quote.strip()) <= 240
                        or quote.strip() not in source["body"]):
                    raise ValueError("请从当前正文选择6至240字的连续原文")
                if not isinstance(note, str) or len(note) > 500:
                    raise ValueError("备注最多500字")
                group[key] = {"digest": source["digest"], "quote": quote.strip(), "note": note.strip(),
                              "rating": payload["rating"], "at": datetime.now().astimezone().isoformat(timespec="seconds")}
        else:
            raise ValueError("不支持的复核操作")
        saved["revision"] += 1
        replace_bytes(_storage(root, book_id), json.dumps(saved, ensure_ascii=False, indent=2).encode())
    return summary(root, project, book_id)


LESSON_GUIDE = """
最后核对 scene_lessons.json 中至多三条本书经验。按原顺序从1编号，continuity_review.json 可另写 lesson_review 数组，每项为：
{"slot":1,"finding":"可见落实或疑似复发","quote":"候选正文连续原句，6到240字","reason":"这句话在当前场景中产生的具体影响"}。
只在适用条件成立且能引用原句时记录，finding 只填“可见落实”或“疑似复发”。未采用、无证据或不适用的条目跳过。不要声称建议导致了结果，不要仅据此阻止归档。
"""
