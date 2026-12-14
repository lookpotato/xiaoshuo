import unittest

from novel_engine_v3.agency import agency_brief, opportunities, valid_move


def event(actor, chapter=1, status="埋下", contact="陈姐"):
    return dict(thread=actor + "的线", chapter=chapter, status=status, change="主动提出核对",
                people=[actor], quote="明天再去问问。", initiative={
                    "actor": actor, "goal": "核对", "unknown": "是否在岗", "next": "再去找人",
                    "contact": contact, "route": "电话"})


class AgencyTests(unittest.TestCase):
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
