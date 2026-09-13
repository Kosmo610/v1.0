"""주도섹터·대장주 테스트.

핵심 규칙 두 개를 값으로 못 박는다:
- 주도섹터는 "올랐다"가 아니라 "오르면서 돈이 몰렸다"여야 한다.
- 자료가 없는 항목(체결강도)을 0으로 채워 점수에 넣지 않는다.
"""

import unittest

from trading.kr_sector import (
    LeaderBoard,
    format_leaderboard,
    format_leadership,
    format_sectors,
    leadership_history,
    rank_leaders,
    rank_sectors,
)


def sector(code, name, change, value, share=None):
    return {"code": code, "name": name, "change_pct": change, "value": value,
            "value_share": share}


class TestRankSectors(unittest.TestCase):
    def base(self):
        return [
            sector("0021", "전기전자", 3.0, 5_000_000),   # 오르고 돈도 몰림
            sector("0022", "화학", 2.5, 100_000),         # 올랐는데 돈이 없음
            sector("0023", "금융", -0.2, 4_000_000),      # 돈은 있는데 안 오름
            sector("0024", "건설", -1.5, 50_000),
            sector("0025", "운수창고", 0.4, 2_000_000),
        ]

    def test_leading_needs_both_change_and_value(self):
        out = {s.code: s for s in rank_sectors(self.base(), top_n=2)}
        self.assertTrue(out["0021"].leading)
        self.assertFalse(out["0022"].leading)   # 등락률 2위지만 거래대금 꼴찌권
        self.assertFalse(out["0023"].leading)

    def test_note_explains_which_half_is_missing(self):
        out = {s.code: s for s in rank_sectors(self.base(), top_n=2)}
        self.assertIn("돈이 안 붙은 상승", out["0022"].note)
        self.assertIn("매물 소화", out["0023"].note)

    def test_value_share_computed_when_absent(self):
        rows = rank_sectors(self.base())
        top = rows[0]
        total = sum(s["value"] for s in self.base())
        self.assertAlmostEqual(top.value_share, top.value / total * 100)

    def test_given_share_is_kept(self):
        rows = rank_sectors([sector("1", "A", 1.0, 100, share=42.0)])
        self.assertEqual(rows[0].value_share, 42.0)

    def test_sorted_by_score_descending(self):
        rows = rank_sectors(self.base())
        self.assertEqual([r.score for r in rows], sorted((r.score for r in rows), reverse=True))
        self.assertEqual(rows[0].code, "0021")

    def test_ties_share_rank(self):
        rows = rank_sectors([sector("1", "A", 2.0, 10), sector("2", "B", 2.0, 10)])
        self.assertEqual({r.change_rank for r in rows}, {1})

    def test_empty_input(self):
        self.assertEqual(rank_sectors([]), [])

    def test_bad_weight_rejected(self):
        with self.assertRaises(ValueError):
            rank_sectors(self.base(), change_weight=1.5)

    def test_format_marks_leaders(self):
        text = format_sectors(rank_sectors(self.base(), top_n=2))
        self.assertIn("★", text)
        self.assertIn("전기전자", text)


class TestLeadershipHistory(unittest.TestCase):
    def days(self):
        strong = [sector("A", "반도체", 3.0, 900), sector("B", "2차전지", 1.0, 300),
                  sector("C", "바이오", 0.5, 100)]
        flipped = [sector("A", "반도체", 0.1, 100), sector("B", "2차전지", 4.0, 900),
                   sector("C", "바이오", 0.2, 300)]
        return [("20260302", strong), ("20260303", strong), ("20260304", flipped),
                ("20260305", strong), ("20260306", strong), ("20260309", strong)]

    def test_frequency_and_streak(self):
        recs = {r.code: r for r in leadership_history(self.days(), top_n=1)}
        self.assertEqual(recs["A"].days_leading, 5)
        self.assertEqual(recs["A"].total_days, 6)
        self.assertEqual(recs["A"].streak, 3)          # 마지막 사흘 연속
        self.assertEqual(recs["A"].last_date, "20260309")
        self.assertEqual(recs["B"].days_leading, 1)

    def test_pattern_labels(self):
        recs = {r.code: r for r in leadership_history(self.days(), top_n=1)}
        self.assertEqual(recs["A"].pattern, "지속 주도")
        # B는 6일 중 1일(16.7%)이라 순환 주도 기준(20%)에 못 미친다.
        self.assertEqual(recs["B"].pattern, "일회성")

    def test_unsorted_days_rejected(self):
        days = list(reversed(self.days()))
        with self.assertRaises(ValueError):
            leadership_history(days)

    def test_empty(self):
        self.assertEqual(leadership_history([]), [])

    def test_format(self):
        text = format_leadership(leadership_history(self.days(), top_n=1))
        self.assertIn("반도체", text)
        self.assertIn("지속 주도", text)


def stock(code, name, value, change, power=None, cap=None):
    return {"code": code, "name": name, "value": value, "change_pct": change,
            "volume_power": power, "market_cap": cap}


class TestRankLeaders(unittest.TestCase):
    def full(self):
        return [
            stock("A", "대장", 5_000e8, 12.0, 145.0, 3_000e8),
            stock("B", "둘째", 1_000e8, 8.0, 110.0, 2_000e8),
            stock("C", "셋째", 400e8, 3.0, 95.0, 1_500e8),
        ]

    def test_leader_is_first(self):
        board = rank_leaders(self.full())
        self.assertEqual(board.leader.code, "A")
        self.assertEqual(board.components, ["change", "power", "value"])

    def test_turnover_computed_from_market_cap(self):
        board = rank_leaders(self.full())
        row = board.rows[0]
        self.assertAlmostEqual(row.turnover_pct, 5_000e8 / 3_000e8 * 100)

    def test_value_gap(self):
        board = rank_leaders(self.full())
        self.assertAlmostEqual(board.value_gap, 5.0)
        self.assertFalse(board.contested)

    def test_missing_power_drops_component_for_everyone(self):
        rows = self.full()
        rows[1]["volume_power"] = None
        board = rank_leaders(rows)
        self.assertNotIn("power", board.components)
        self.assertTrue(any("체결강도" in n for n in board.notes))

    def test_contested_when_value_and_change_leaders_differ(self):
        rows = [stock("A", "거래대금1등", 5_000e8, 3.0, 120.0),
                stock("B", "상승률1등", 1_000e8, 20.0, 130.0)]
        board = rank_leaders(rows)
        self.assertTrue(board.contested)
        self.assertTrue(any("거래대금 1등" in n for n in board.notes))

    def test_small_gap_warns(self):
        rows = [stock("A", "A", 1_000e8, 5.0, 120.0),
                stock("B", "B", 950e8, 4.0, 118.0)]
        board = rank_leaders(rows)
        self.assertTrue(any("대장이 아직 안 정해졌다" in n for n in board.notes))

    def test_empty_board(self):
        board = rank_leaders([])
        self.assertIsNone(board.leader)
        self.assertIsNone(board.value_gap)
        self.assertIsInstance(board, LeaderBoard)

    def test_zero_weights_rejected(self):
        with self.assertRaises(ValueError):
            rank_leaders(self.full(), weights={"value": 0.0, "change": 0.0, "power": 0.0})

    def test_format(self):
        text = format_leaderboard(rank_leaders(self.full()))
        self.assertIn("대장", text)
        self.assertIn("1등 거래대금 / 2등 거래대금", text)


if __name__ == "__main__":
    unittest.main()
