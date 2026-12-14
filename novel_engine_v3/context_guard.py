"""Detect stale writing inputs without hashing draft output or runtime logs."""
import hashlib
import json

from novel_stage_pipeline import planning_context_sha256
from .story_memory import planning_notes, read_object
from .threads import timeline


def _digest(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def capture(root, project, chapter, arcs=None, memory=None):
    state = read_object(project / "chapter_state.json")
    return {
        "作品资料或近期正文": planning_context_sha256(root, project, chapter),
        "人物与伏笔": _digest(timeline(project, chapter) if arcs is None else arcs),
        "章节接力": _digest([state.get("notes_for_next_chapter"),
                          planning_notes(project, chapter) if memory is None else memory]),
        "故事时间线": _digest(read_object(project / "timeline_state.json")),
    }


def differences(root, project, chapter, run):
    snapshot = read_object(run / "manifest.json").get("writing_inputs")
    if not isinstance(snapshot, dict):
        return []  # Pre-upgrade manifests rely on the existing chapter plan checks.
    latest = capture(root, project, chapter)
    return [label for label, digest in latest.items() if snapshot.get(label) != digest]


def require_fresh(root, project, chapter, run):
    changed = differences(root, project, chapter, run)
    if changed:
        raise ValueError("写前依据已变化（" + "、".join(changed) + "），已保留原总览，请刷新并重新准备章节")
