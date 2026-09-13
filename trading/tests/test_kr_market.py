"""시장 환경(수급·선물·나스닥 선물) 테스트.

'보류를 우호로 취급하지 않는다'는 규칙과, 수급 부호 해석이 뒤집히지 않는지를 못 박는다.
"""

import unittest

from trading.kr_market import (
    basis_item,
    basis_view,
    flow_item,
    flow_summary,
    format_gate,
    index_trend,
    market_gate,
    net_streak,
    overnight_item,
)


def day(date, ind, frg, org):
    return {"date": date, "individual": ind, "foreign": frg, "institution": org}


class TestNetStreak(unittest.TestCase):
    def test_positive_streak(self):
        days = [day("1", 0, -10, 0), day("2", 0, 5, 0), day("3", 0, 7, 0)]
        self.assertEqual(net_streak(days, "foreign"), 2)

    def test_negative_streak_is_signed(self):
        days = [day("1", 0, 5, 0), day("2", 0, -3, 0), day("3", 0, -8, 0)]
        self.assertEqual(net_streak(days, "foreign"), -2)

    def test_zero_today_is_zero(self):
        self.assertEqual(net_streak([day("1", 0, 5, 0), day("2", 0, 0, 0)], "foreign"), 0)

    def test_empty(self):
        self.assertEqual(net_streak([], "foreign"), 0)

    def test_bad_who(self):
        with self.assertRaises(ValueError):
            net_streak([day("1", 1, 1, 1)], "프로그램")


class TestFlowSummary(unittest.TestCase):
    def days(self):
        return [day("20260309", 100, -50, -50), day("20260310", -80, 40, 40),
                day("20260311", -120, 70, 50)]

    def test_today_values_and_smart_money(self):
        s = flow_summary(self.days())
        self.assertEqual(s.date, "20260311")
        self.assertEqual(s.foreign, 70)
        self.assertEqual(s.smart_money, 120)
        self.assertEqual(s.foreign_streak, 2)

    def test_window_sums_only_tail(self):
        s = flow_summary(self.days(), window=2)
        self.assertEqual(s.window_days, 2)
        self.assertEqual(s.window_foreign, 110)

    def test_program_read_from_last_row(self):
        s = flow_summary(self.days(), program=[{"total": -10}, {"total": 900}])
        self.assertEqual(s.program, 900)

    def test_investor_level_program_table_rejected(self):
        with self.assertRaises(ValueError):
            flow_summary(self.days(), program=[{"investor": "외국인", "total": -680}])

    def test_driver_is_largest_absolute(self):
        self.assertEqual(flow_summary(self.days()).driver, "개인")

    def test_both_buying_is_good(self):
        self.assertEqual(flow_item(flow_summary(self.days())).status, "good")

    def test_both_selling_is_bad(self):
        days = [day("1", 100, -30, -40)]
        self.assertEqual(flow_item(flow_summary(days)).status, "bad")

    def test_split_is_neutral(self):
        days = [day("1", -10, 60, -20)]
        item = flow_item(flow_summary(days))
        self.assertEqual(item.status, "neutral")
        self.assertIn("방향이 갈린", item.detail)

    def test_empty_rejected(self):
        with self.assertRaises(ValueError):
            flow_summary([])


class TestBasis(unittest.TestCase):
    def test_contango(self):
        v = basis_view({"futures": 350.1, "spot": 349.8, "basis": 0.3, "disparity": 0.05})
        self.assertEqual(v.state, "콘탱고")
        self.assertEqual(basis_item(v).status, "good")

    def test_backwardation(self):
        v = basis_view({"futures": 349.5, "spot": 350.0, "basis": -0.5, "disparity": -0.1})
        self.assertEqual(v.state, "백워데이션")
        self.assertEqual(basis_item(v).status, "bad")

    def test_missing_basis_is_unknown(self):
        v = basis_view({"futures": None, "spot": None, "basis": None, "disparity": None})
        self.assertEqual(basis_item(v).status, "unknown")

    def test_large_disparity_noted(self):
        v = basis_view({"futures": 350.0, "spot": 349.0, "basis": 1.0, "disparity": 0.9})
        self.assertIn("괴리율", v.note)

    def test_program_detail_attached(self):
        v = basis_view({"futures": 350.1, "spot": 349.8, "basis": 0.3, "disparity": None})
        item = basis_item(v, program=[{"arbitrage": 100, "non_arbitrage": -400, "total": -300}])
        self.assertIn("비차익", item.detail)


class TestIndexAndNasdaq(unittest.TestCase):
    def bars(self, closes):
        return {"date": [str(i) for i in range(len(closes))], "close": closes}

    def test_above_ma_rising_is_good(self):
        closes = [100 + i for i in range(40)]
        self.assertEqual(index_trend(self.bars(closes)).status, "good")

    def test_below_ma_falling_is_bad(self):
        closes = [140 - i for i in range(40)]
        self.assertEqual(index_trend(self.bars(closes)).status, "bad")

    def test_short_series_is_unknown(self):
        self.assertEqual(index_trend(self.bars([1, 2, 3])).status, "unknown")

    def test_nasdaq_thresholds(self):
        self.assertEqual(overnight_item({"change_pct": 1.2}).status, "good")
        self.assertEqual(overnight_item({"change_pct": -0.9}).status, "bad")
        self.assertEqual(overnight_item({"change_pct": 0.1}).status, "neutral")
        self.assertEqual(overnight_item({"change_pct": None}).status, "unknown")

    def test_nasdaq_flags_missing_timestamp(self):
        self.assertIn("기준시각 불명", overnight_item({"change_pct": 1.0}).detail)


class TestGate(unittest.TestCase):
    def test_missing_data_is_unknown_not_good(self):
        gate = market_gate(asof="20260311")
        self.assertEqual(len(gate.unknown), 4)
        self.assertEqual(gate.verdict, "중립")

    def test_two_bad_is_hostile(self):
        gate = market_gate(
            asof="20260311",
            flow=flow_summary([day("1", 100, -30, -40)]),
            nasdaq={"change_pct": -1.5},
        )
        self.assertEqual(gate.verdict, "비우호")

    def test_one_bad_is_caution(self):
        gate = market_gate(asof="20260311", nasdaq={"change_pct": -1.5})
        self.assertEqual(gate.verdict, "주의")

    def test_all_good_needs_no_unknown(self):
        closes = [100 + i for i in range(40)]
        gate = market_gate(
            asof="20260311",
            flow=flow_summary([day("1", -100, 40, 60)]),
            basis=basis_view({"futures": 350.1, "spot": 349.8, "basis": 0.3, "disparity": None}),
            nasdaq={"change_pct": 1.2, "asof_date": "20260311", "asof_time": "103000"},
            index_bars={"date": [str(i) for i in range(40)], "close": closes},
        )
        self.assertEqual(gate.verdict, "우호")
        self.assertIn("오늘 환경: 우호", format_gate(gate))


if __name__ == "__main__":
    unittest.main()
