"""Apply reader repairs to unique, cited passages in one candidate version."""
import json

from .engine import V3ValidationError


def anchors(text, review):
    items = review.get("blocking")
    if not isinstance(items, list) or not items:
        return []
    result = []
    for row in items:
        quote = row.get("quote") if isinstance(row, dict) else None
        if not isinstance(quote, str) or not quote.strip():
            return []
        quote = quote.strip()
        start = text.find(quote)
        if start <= text.find("\n") or text.find(quote, start + 1) != -1:
            return []
        result.append((start, start + len(quote)))
    return result


def apply_edits(text, review, response):
    locations = anchors(text, review)
    if not locations:
        raise V3ValidationError("返修原句定位失败，保留原稿")
    try:
        edits = json.loads(response)
    except ValueError as exc:
        raise V3ValidationError("局部返修未输出有效 JSON，保留原稿") from exc
    if not isinstance(edits, list) or not edits or len(edits) > len(locations):
        raise V3ValidationError("局部返修数量异常，保留原稿")
    replacements = []
    covered = set()
    for edit in edits:
        if not isinstance(edit, dict) or not all(isinstance(edit.get(k), str) for k in ("old", "new")):
            raise V3ValidationError("局部返修字段缺失")
        old, new = edit["old"], edit["new"]
        left = text.find(old)
        if not old.strip() or left <= text.find("\n") or text.find(old, left + 1) != -1:
            raise V3ValidationError("局部返修片段不唯一或涉及标题")
        right = left + len(old)
        cited = [(a, b) for a, b in locations if left <= a and b <= right]
        if not cited or min(a for a, _ in cited) - left > 100 or right - max(b for _, b in cited) > 100:
            raise V3ValidationError("局部返修超出引文范围")
        covered_until = left
        for begin, end in sorted(cited):
            if begin - covered_until > 200:
                raise V3ValidationError("请分别返修相距较远的片段")
            covered_until = max(covered_until, end)
        if old == new or len(new) > len(old) + 150 or any(
                line.strip().startswith(("#", "---", "```")) for line in new.splitlines()):
            raise V3ValidationError("局部返修内容无效或过长")
        covered.update(cited)
        replacements.append((left, right, new))
    if covered != set(locations):
        raise V3ValidationError("仍有阻塞原句未覆盖")
    boundary = len(text)
    for left, right, new in sorted(replacements, reverse=True):
        if right > boundary:
            raise V3ValidationError("局部返修片段重叠")
        text = text[:left] + new + text[right:]
        boundary = left
    return text
