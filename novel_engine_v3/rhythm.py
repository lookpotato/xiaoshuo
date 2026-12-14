"""Evidence for editorial decisions; no literary scores or publishing gates."""
import re
from collections import defaultdict
from statistics import median

from .story_memory import read_object
from .threads import _version

HAN = re.compile(r"[一-鿿]")
TERMS = re.compile(r"[一-鿿]{7,}")
DIALOGUE = re.compile(r'“([^”\n]*)”|「([^」\n]*)」|"([^"\n]*)"')
MODES = ("发现", "抉择", "行动", "交涉", "等待", "余波")


def chapters(project, through, start=1):
    archive = defaultdict(list)
    for f in (project / "chapters").glob("*.md"):
        number = f.stem.partition("-")[0]
        if number.isdecimal() and start <= int(number) <= through:
            archive[int(number)].append(f)
    for n, files in sorted(archive.items()):
        if len(files) != 1:
            continue
        f = files[0]
        info = f.stat()
        text, digest = _version(f, info.st_mtime_ns, info.st_size, info.st_ctime_ns)
        review = read_object(project / "chapter_reviews" / f"{n:04d}.json")
        if review.get("chapter_number") != n or review.get("narrative_sha256") != digest:
            review = {}
        yield n, f.stem.partition("-")[2], text, digest, review


def measures(text):
    count = len(HAN.findall(text))
    quoted = sum(len(HAN.findall(match.group())) for match in DIALOGUE.finditer(text))
    paragraphs = [len(HAN.findall(line)) for line in text.splitlines() if line.strip()]
    return {"hanzi": count, "quoted": round(100 * quoted / max(1, count), 1),
            "paragraphs": len(paragraphs), "median": median(paragraphs) if paragraphs else 0}


def _sample(text, phrase):
    index = text.find(phrase)
    return text[max(0, index - 20):index + len(phrase) + 24].replace("\n", " ").strip()


def repetitions(bodies, limit=8):
    # Extend shared seven-character fragments using their actual contexts.
    owners = defaultdict(set)
    for n, text in bodies.items():
        for word in TERMS.findall(text):
            for i in range(len(word) - 6):
                owners[word[i:i+7]].add(n)
    ranked = sorted(((len(ids), max(ids), term) for term, ids in owners.items() if len(ids) >= 2),
                    reverse=True)
    found = []
    for _, last, term in ranked:
        ids = sorted(owners[term])
        if any(term in item["phrase"] and item["chapters"] == ids for item in found):
            continue
        text = bodies[last]
        left = text.index(term)
        right = left + len(term)
        while (left and right - left < 28 and HAN.fullmatch(text[left-1])
               and all(text[left-1:right] in bodies[n] for n in ids)):
            left -= 1
        while (right < len(text) and right - left < 28 and HAN.fullmatch(text[right])
               and all(text[left:right+1] in bodies[n] for n in ids)):
            right += 1
        phrase = text[left:right]
        found.append({"phrase": phrase, "chapters": ids,
                      "examples": [{"chapter": n, "sample": _sample(bodies[n], phrase)}
                                   for n in (ids[0], ids[-1])]})
        if len(found) >= limit:
            break
    return found


def response(value, body, source):
    if not isinstance(value, dict):
        return None
    quote = value.get("turn_quote")
    mode = value.get("mode")
    shift = value.get("shift")
    if (not isinstance(quote, str) or not 6 <= len(quote.strip()) <= 240
            or quote.strip() not in body or mode not in MODES
            or not isinstance(shift, str) or not shift.strip()):
        return None
    data = {"turn_quote": quote.strip(), "mode": mode, "shift": shift[:150], "source": source}
    for k in ("expectation", "payoff", "next"):
        if isinstance(value.get(k), str):
            data[k] = value[k][:200]
    return data


def report(project, through, start=1):
    notes = read_object(project / "reading_notes.json")
    rows, bodies, runs = [], {}, []
    for n, title, text, digest, review in chapters(project, through, start):
        reader = review.get("reader")
        read = response(reader.get("reader_response"), text, "归档试读") if isinstance(reader, dict) else None
        entry = notes.get(str(n))
        if not read and isinstance(entry, dict) and entry.get("narrative_sha256") == digest:
            read = response(entry, text, "编辑复盘")
        rows.append({"number": n, "title": title, **measures(text), "reading": read})
        if n > through - 12:
            bodies[n] = text
        if read:
            if runs and runs[-1]["end"] == n - 1 and runs[-1]["mode"] == read["mode"]:
                runs[-1]["end"] = n
            else:
                runs.append({"start": n, "end": n, "mode": read["mode"]})
    numbers = {row["number"] for row in rows}
    # Limit gap output even for a malformed huge chapter-state value.
    missing = []
    for n in range(start, through + 1):
        if n not in numbers:
            missing.append(n)
            if len(missing) == 50:
                break
    return {"through": through, "rows": rows, "gaps": missing,
            "repeated_modes": [r for r in runs if r["end"] - r["start"] >= 2],
            "repeated_text": repetitions(bodies)}


def planning_summary(project, chapter):
    if chapter <= 1:
        return ""
    info = report(project, chapter - 1, max(1, chapter - 12))
    rows = info["rows"]
    if not rows:
        return ""
    lines = ["# 近期节奏复盘，仅供创作判断", "以下为读感和文本统计，不作为剧情证据。保持必要的连续推进，不为变换节奏强插事件。"]
    for row in rows[-4:]:
        reading = row["reading"]
        if reading:
            lines.append(f"第{row['number']}章·{reading['mode']}，{reading['shift']}。"
                         f"读者余问：{reading.get('next') or '未记录'}")
    for run in info["repeated_modes"][-2:]:
        lines.append(f"第{run['start']}至{run['end']}章连续以{run['mode']}为主，检查下一场是否给出不同后果。")
    for repeat in info["repeated_text"][:3]:
        lines.append(f"以下片段在第{'、'.join(map(str, repeat['chapters']))}章出现，"
                     f"如有意呼应可保留：{repeat['phrase']}")
    return "\n".join(lines) if len(lines) > 2 else ""


READER_GUIDE = """
在 reader_response 中另写 mode（按本章主要阅读体验从发现、抉择、行动、交涉、等待、余波中选一项），shift（开篇到章末的感受为什么会改变），turn_quote（直接引自候选稿的转折原句，6至240字）。没有转折就留空，不得编造证据。expectation、payoff、next 分别写成短文本。读感字段与阻塞分开，本项不要求为制造转折而返修。
"""
