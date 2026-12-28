import unittest

from novel_engine_v3.agency import agency_brief, opportunities, valid_move


def event(actor, chapter=1, status="埋下", contact="陈姐"):
    return dict(thread=actor + "的线", chapter=chapter, status=status, change="主动提出核对",
                people=[actor], quote="明天再去问问。", initiative={
                    "actor": actor, "goal": "核对", "unknown": "是否在岗", "next": "再去找人",
                    "contact": contact, "route": "电话"})


class AgencyTests(unittest.TestCase):
    def test_other_thread_requires_rechecking_before_suggesting_a_meeting(self):
        old = event("甲")
        change = dict(event("甲", 3, "兑现"), thread="换岗", change="已调去夜班")
        future = dict(event("乙", 5), thread="未来", change="后文")
        board = opportunities({"arcs": [[old], [event("乙")], [change], [future]]}, 4)
        self.assertEqual(board["meetings"], [])
        self.assertEqual(len(board["cards"]), 2)
        self.assertIn("已调去夜班", agency_brief(board))
        self.assertNotIn("后文", agency_brief(board))
        self.assertNotIn("cross_check", board["cards"][1])

    def test_same_chapter_resolution_and_newest_choice(self):
        newer = dict(event("甲", 8), thread="借住", change="还没说住多久")
        closed = dict(event("甲", 8, "兑现"), thread="开门", change="门已经打开")
        board = opportunities({"arcs": [[event("甲")], [newer], [closed]]}, 9)
        text = agency_brief(board)
        self.assertIn("门已经打开", text)
        self.assertIn("还没说住多久", text)
        self.assertEqual(text.count("假设："), 1)

    def test_no_automatic_inference_or_orphaned_suggestions(self):
        first = event("唐曼")
        resolved = event("唐曼", 2, "兑现")
        self.assertIsNone(valid_move(resolved))
        self.assertIsNone(valid_move(dict(first, people=["其他人"])))
        self.assertIsNone(valid_move(dict(first, initiative={})))
        obsolete = dict(event("唐曼", 3), initiative=None)
        board = opportunities({"arcs": [[first, obsolete], [first, resolved], [event("周寻", 4)]]}, 4)
        self.assertEqual(agency_brief(board), "")

    def test_meetings_are_hypotheses_between_different_actors(self):
        arcs = [[event("甲")], [event("乙")], [event("丙", contact="无")], [event("丁", contact="无")]]
        board = opportunities({"arcs": arcs}, 2)
        self.assertEqual(len(board["meetings"]), 1)
        self.assertEqual(board["meetings"][0]["actors"], ["甲", "乙"])
        self.assertIn("非剧情事实", agency_brief(board))
        self.assertIn("明天再去问问。", agency_brief(board))
        self.assertFalse(opportunities({"arcs": [[event("甲")], [event("甲")]]}, 2)["meetings"])

    def test_limited_brief_does_not_truncate_the_underlying_board(self):
        board = opportunities({"arcs": [[event(str(i), contact="无")] for i in range(20)]}, 3)
        self.assertEqual(len(board["cards"]), 20)
        self.assertEqual(agency_brief(board).count("假设："), 6)
