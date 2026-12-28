"""Separate observed character actions from possible continuations."""
from collections import defaultdict

FIELDS = ("actor", "goal", "unknown", "next", "contact", "route")


def valid_move(event):
    """Return only complete bounded suggestions, never an inferred state."""
    move = event.get("initiative")
    if not isinstance(move, dict) or event.get("status") == "兑现":
        return None
    if not all(isinstance(move.get(k), str) and 0 < len(move[k].strip()) <= 100 for k in FIELDS):
        return None
    action = {k: move[k].strip() for k in FIELDS}
    if action["actor"] not in event.get("people", []) or action["contact"] == action["actor"]:
        return None
    return action


def opportunities(data, chapter):
    """Only the last event can propose a next step. Old suggestions expire."""
    cards = []
    contacts = defaultdict(list)
    recent = defaultdict(list)
    for arc in data.get("arcs", []):
        if arc and arc[-1]["chapter"] < chapter:
            for person in arc[-1]["people"]:
                recent[person].append(arc[-1])
    for arc in data.get("arcs", []):
        if not arc:
            continue
        latest = arc[-1]
        action = valid_move(latest)
        if not action or latest["chapter"] >= chapter:
            continue
        card = {**action, "thread": latest["thread"], "chapter": latest["chapter"],
                "observed": latest["change"], "quote": latest["quote"],
                "gap": chapter - latest["chapter"]}
        # Another thread can change the actor's options without closing this one.
        related = [e for e in recent[action["actor"]] if e["thread"] != latest["thread"]
                   and (e["chapter"] > latest["chapter"] or
                        (e["chapter"] == latest["chapter"] and e["status"] == "兑现"))]
        if related:
            newer = max(related, key=lambda e: e["chapter"])
            card["cross_check"] = {k: newer[k] for k in ("chapter", "thread", "change")}
        cards.append(card)
        if not related:
            contacts[card["contact"]].append(card)
    cards.sort(key=lambda card: card["gap"])
    meetings = []
    for contact, rows in contacts.items():
        actors = list(dict.fromkeys(r["actor"] for r in rows))
        if contact not in ("无", "未知", "待定") and len(actors) > 1:
            meetings.append({"contact": contact, "actors": actors,
                             "threads": [r["thread"] for r in rows]})
    return {"cards": cards, "meetings": meetings}


def agency_brief(board):
    if not board["cards"]:
        return ""
    lines = ["# 人物可能的下一步（非剧情事实）",
             "先核对来源章之后的人物行动和故事时钟，已过期的设想直接舍弃。下列行动都没有自动发生。"]
    for row in board["meetings"][:3]:
        lines.append(f"可能相遇：{'、'.join(row['actors'])}都可能去找{row['contact']}。"
                     "确认双方动机、时间和地点成立后再决定是否交会。")
    # Give different people space in a bounded planning prompt.
    people = set()
    for card in board["cards"]:
        if card["actor"] in people:
            continue
        people.add(card["actor"])
        lines.append(f"- {card['actor']}｜第{card['chapter']}章《{card['thread']}》{card['observed']}"
                     f" 原句「{card['quote'][:100]}」")
        if check := card.get("cross_check"):
            lines.append(f"  先核对第{check['chapter']}章《{check['thread']}》：{check['change']}"
                         " 判断原打算是否还成立，不推定本人已知。")
        lines.append(f"  想要：{card['goal']}｜仍需核实：{card['unknown']}"
                     f"\n  假设：{card['next']}｜消息边界：{card['route']}")
        if len(people) >= 6:
            break
    return "\n".join(lines)


DIRECTOR_GUIDE = """
若写前材料含人物可能的下一步，挑一件即使主角不在也有人愿意办的事。核对来路和时间，比较它办成、落空、被人抢先三种结果会怎样改变本章选择。
与当前目标无关就留在场外。不可为回收线索而强塞角色，也不可把未写出的猜想说成前章事实。若采用，在 scene_explanation 说明谁先动、影响谁、消息怎么传到当前视角。
"""

CHARACTER_GUIDE = """
对真正会影响本章结果的场外行动，在交织表写出动机、谁先采取行动、谁会因此改变安排、消息怎么抵达现场。没有可靠获报途径就保持主角不知情。
写清人物能自行办成的具体一步，别让他们总等主角来解决。对同一件事有不同利益的人，可以各自走不同路线。
"""

CONTINUITY_GUIDE = """
在 story_events 中，若一条未结线确实留下了某人主动做事的动机，可以附加 initiative 对象。只选最有后果的一至三项，不必凑数。示例结构：
{"actor":"原条目 people 内的一人","goal":"其本人想办的事","unknown":"仍待核实的条件","next":"假设主角不在，此人可能自行采取的行动","contact":"可能联系的具体人名或无","route":"若行动发生，消息怎样抵达视角人物或为何不会抵达"}。
各字段最多100字。把后续推测只放在 initiative，change 和 quote 只写正文已发生的事实。已兑现或没有具体动机就省略该对象。
"""
