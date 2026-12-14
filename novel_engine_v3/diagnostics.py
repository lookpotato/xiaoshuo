"""Local V3 diagnostics. Count artifacts, never infer token use or publication."""
import json
import math
from collections import Counter
from pathlib import Path

from .local_edits import anchors
from .story_memory import read_object, recall


def run_stats(run):
    history = list(run.glob("reader_review.before_repair.*.json"))
    stages = {}
    metrics = run / "stage_metrics.jsonl"
    if metrics.is_file():
        for line in metrics.read_text(encoding="utf8", errors="replace").splitlines():
            try:
                event = json.loads(line)
                stage = event["stage"].split(".")[0]
                seconds = float(event["seconds"])
                if not math.isfinite(seconds) or seconds < 0 or type(event["success"]) is not bool:
                    continue
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
                continue
            row = stages.setdefault(stage, {"name": stage, "calls": 0, "failed": 0, "seconds": 0})
            row["calls"] += 1
            row["failed"] += int(not event["success"])
            row["seconds"] = round(row["seconds"] + seconds, 2)
    review = read_object(run / "reader_review.json")
    blocking = review.get("blocking")
    repeats = Counter()
    for item in history:
        items = read_object(item).get("blocking")
        if isinstance(items, list):
            repeats.update({row["quote"].strip() for row in items if isinstance(row, dict)
                            and isinstance(row.get("quote"), str) and row["quote"].strip()})
    return {"run": run.name, "attempts": len(history),
            "reviewed": isinstance(blocking, list) or bool(history),
            "blocking": len(blocking) if isinstance(blocking, list) else None,
            "recurring": sum(n > 1 for n in repeats.values()),
            "stages": sorted(stages.values(), key=lambda r: -r["seconds"])}


def report(project, chapter, run, previous):
    memories = recall(project, chapter)
    rules = read_object(project / "feedback_learning.json").get("rules")
    lessons = []
    for row in rules if isinstance(rules, list) else []:
        if isinstance(row, dict) and isinstance(row.get("principle"), str):
            lessons.append({key: str(row.get(key) or "")[:220]
                            for key in ("principle", "applies_when", "avoid")})
    return {"memory": memories, "runs": [run_stats(p) for p in (run, previous) if p],
            "lesson_count": len(lessons), "lessons": lessons[-3:]}


def replay(run):
    """Check whether all citations could be located before each historical edit."""
    comparable = eligible = 0
    for path in run.glob("reader_review.before_repair.*.json"):
        index = path.stem.split(".")[-1]
        if not index.isdigit():
            continue
        n = int(index)
        previous = run / ("deep_edit.result.md" if n == 1 else f"repair.{n-1}.result.md")
        snapshot = run / f"candidate.before_repair.{n}.md"
        source = snapshot if snapshot.is_file() else previous
        if not source.is_file():
            continue
        text = source.read_text(encoding="utf-8-sig", errors="replace").strip()
        if not text.startswith("# ") or len(text) < 900:
            continue
        comparable += 1
        eligible += bool(anchors(text, read_object(path)))
    return comparable, eligible


def baseline(root: Path):
    books = read_object(root / "novel_engine_v3/system.json")["books"]
    for book_id, book in books.items():
        project = root / book["project"]
        runs = []
        comparable = eligible = 0
        for path in (root / ".novel_runs_v3" / book_id).glob("*/manifest.json"):
            manifest = read_object(path)
            if manifest.get("book_id") != book_id or manifest.get("original_chapter"):
                continue
            runs.append(run_stats(path.parent))
            total, hits = replay(path.parent)
            comparable += total
            eligible += hits
        reviewed = [r for r in runs if r["reviewed"]]
        yield {"book": book_id, "files": len(list(project.glob("chapters/*.md"))),
               "comparable": comparable, "local_eligible": eligible,
               "runs": len(runs), "reviewed_runs": len(reviewed),
               "repair_attempts": sum(r["attempts"] for r in reviewed),
               "repaired_runs": sum(r["attempts"] > 0 for r in reviewed),
               "three_or_more": sum(r["attempts"] >= 3 for r in reviewed),
               "repeated_quotes": sum(r["recurring"] for r in reviewed)}


if __name__ == "__main__":
    print(json.dumps(list(baseline(Path(__file__).resolve().parents[1])), indent=2))
