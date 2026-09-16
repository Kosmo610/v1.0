"""leveraged 모듈 테스트.

복리 효과는 부호를 반대로 알기 쉬운 영역이라(흔히 "레버리지는 무조건 녹는다"고 잘못 안다),
손으로 계산되는 경로 두 개를 값까지 못 박아 검증한다.
"""

import math
import unittest

from trading.leveraged import (
    compounding_gap,
    daily_reset_path,
    days_until_drag,
    drag_estimate,
    format_leverage_note,
    rolling_gap,
    tracking_check,
)


class TestDailyResetPath(unittest.TestCase):
    def test_alignment_and_seed(self):
        path = daily_reset_path([100, 110, 100], 3, start_value=50.0)
        self.assertEqual(len(path), 3)
        self.assertEqual(path[0], 50.0)

    def test_round_trip_loses(self):
        """100 -> 110 -> 100. 기초는 제자리인데 3배 상품은 -5.4545%다."""
        path = daily_reset_path([100, 110, 100], 3)
        self.assertAlmostEqual(path[1], 1.30, places=10)
        self.assertAlmostEqual(path[2], 1.30 * (1 - 3 * (10 / 110)), places=10)
        self.assertAlmostEqual(path[2], 0.9454545454545454, places=10)

    def test_trend_beats_nominal(self):
        """+10%가 두 번이면 3배 상품은 명목 3배(63%)보다 많은 69%를 번다."""
        path = daily_reset_path([100, 110, 121], 3)
        self.assertAlmostEqual(path[2], 1.69, places=10)

    def test_wipeout_clamped_at_zero(self):
        """3배 상품은 기초가 하루 -33.4%면 가치가 0이 된다. 0 아래로 내려가지 않는다."""
        path = daily_reset_path([100, 60, 70], 3)
        self.assertEqual(path[1], 0.0)
        self.assertEqual(path[2], 0.0)

    def test_daily_cost_applied(self):
        path = daily_reset_path([100, 100], 3, daily_cost_pct=0.01)
        self.assertAlmostEqual(path[1], 0.99, places=10)

    def test_inverse_leverage(self):
        """음수 배수(인버스)도 같은 식으로 계산된다."""
        path = daily_reset_path([100, 110], -1)
        self.assertAlmostEqual(path[1], 0.90, places=10)

    def test_validation(self):
        with self.assertRaises(ValueError):
            daily_reset_path([100, 110], 0)
        with self.assertRaises(ValueError):
            daily_reset_path([100], 3)
        with self.assertRaises(ValueError):
            daily_reset_path([100, 0], 3)
        with self.assertRaises(ValueError):
            daily_reset_path([100, 110], 3, daily_cost_pct=-0.01)


class TestCompoundingGap(unittest.TestCase):
    def test_gap_negative_when_choppy(self):
        g = compounding_gap([100, 110, 100], 3)
        self.assertAlmostEqual(g["underlying_return"], 0.0, places=10)
        self.assertAlmostEqual(g["nominal_return"], 0.0, places=10)
        self.assertAlmostEqual(g["actual_return"], -0.0545454545454546, places=10)
        self.assertAlmostEqual(g["gap"], -0.0545454545454546, places=10)
        self.assertEqual(g["days"], 2.0)

    def test_gap_positive_when_trending(self):
        g = compounding_gap([100, 110, 121], 3)
        self.assertAlmostEqual(g["underlying_return"], 0.21, places=10)
        self.assertAlmostEqual(g["nominal_return"], 0.63, places=10)
        self.assertAlmostEqual(g["actual_return"], 0.69, places=10)
        self.assertAlmostEqual(g["gap"], 0.06, places=10)

    def test_no_gap_without_leverage(self):
        g = compounding_gap([100, 110, 100, 105], 1)
        self.assertAlmostEqual(g["gap"], 0.0, places=10)


class TestRollingGap(unittest.TestCase):
    def test_alignment(self):
        closes = [100, 110, 100, 110, 100, 110]
        out = rolling_gap(closes, 3, 2)
        self.assertEqual(len(out), len(closes))
        self.assertEqual(out[:2], [None, None])
        self.assertTrue(all(v is not None for v in out[2:]))

    def test_matches_direct_call(self):
        closes = [100, 110, 100, 121, 99]
        out = rolling_gap(closes, 3, 2)
        self.assertAlmostEqual(out[2], compounding_gap(closes[0:3], 3)["gap"], places=12)
        self.assertAlmostEqual(out[4], compounding_gap(closes[2:5], 3)["gap"], places=12)

    def test_window_validation(self):
        with self.assertRaises(ValueError):
            rolling_gap([100, 110], 3, 0)


class TestDragEstimate(unittest.TestCase):
    def test_closed_form_coefficient(self):
        """3배면 계수가 (9-3)/2 = 3이다. 연율 변동성 40%, 1년이면 로그 단위 0.48."""
        est = drag_estimate(0.40, 3, 252)
        self.assertAlmostEqual(est["drag_log"], 3 * 0.16, places=12)
        self.assertAlmostEqual(est["drag_pct"], 1 - math.exp(-0.48), places=12)
        self.assertAlmostEqual(est["annual_drag_pct"], est["drag_pct"], places=12)

    def test_no_drag_without_leverage(self):
        est = drag_estimate(0.40, 1, 252)
        self.assertAlmostEqual(est["drag_log"], 0.0, places=12)
        self.assertAlmostEqual(est["drag_pct"], 0.0, places=12)

    def test_scales_with_days(self):
        ten = drag_estimate(0.40, 3, 10)["drag_log"]
        twenty = drag_estimate(0.40, 3, 20)["drag_log"]
        self.assertAlmostEqual(twenty, 2 * ten, places=12)

    def test_validation(self):
        with self.assertRaises(ValueError):
            drag_estimate(-0.1, 3, 10)
        with self.assertRaises(ValueError):
            drag_estimate(0.4, 3, -1)
        with self.assertRaises(ValueError):
            drag_estimate(0.4, 0, 10)


class TestDaysUntilDrag(unittest.TestCase):
    def test_round_trip_with_estimate(self):
        est = drag_estimate(0.50, 3, 100)
        days = days_until_drag(0.50, 3, est["drag_pct"])
        self.assertAlmostEqual(days, 100.0, places=6)

    def test_none_when_no_drag_possible(self):
        self.assertIsNone(days_until_drag(0.40, 1, 0.02))
        self.assertIsNone(days_until_drag(0.0, 3, 0.02))

    def test_validation(self):
        with self.assertRaises(ValueError):
            days_until_drag(0.4, 3, 0.0)
        with self.assertRaises(ValueError):
            days_until_drag(0.4, 3, 1.0)


class TestTrackingCheck(unittest.TestCase):
    def setUp(self):
        self.underlying = [100.0, 105.0, 102.0, 108.0, 106.0]

    def test_ideal_fund_passes(self):
        fund = daily_reset_path(self.underlying, 3, start_value=self.underlying[0])
        self.assertEqual(tracking_check(fund, self.underlying, 3), [])

    def test_wrong_multiple_flagged(self):
        fund = daily_reset_path(self.underlying, 2, start_value=self.underlying[0])
        warnings = tracking_check(fund, self.underlying, 3)
        self.assertTrue(warnings)
        self.assertTrue(any("하루 등락" in w for w in warnings))

    def test_length_mismatch_raises(self):
        with self.assertRaises(ValueError):
            tracking_check([100.0, 101.0], self.underlying, 3)

    def test_cost_drag_flagged_at_tight_tolerance(self):
        fund = daily_reset_path(
            self.underlying, 3, daily_cost_pct=0.01, start_value=self.underlying[0]
        )
        warnings = tracking_check(fund, self.underlying, 3, tolerance_pct=0.005)
        self.assertTrue(any("구간 끝" in w for w in warnings))


class TestFormatLeverageNote(unittest.TestCase):
    def test_includes_measured_and_estimated(self):
        closes = [100, 110, 100, 110, 100, 110, 100]
        note = format_leverage_note(closes, 3, 2, sigma_annual=0.5)
        self.assertIn("실측", note)
        self.assertIn("추정", note)

    def test_omits_estimate_without_sigma(self):
        closes = [100, 110, 100, 110]
        note = format_leverage_note(closes, 3, 2)
        self.assertIn("실측", note)
        self.assertNotIn("추정", note)

    def test_says_so_when_too_few_bars(self):
        note = format_leverage_note([100, 110], 3, 10)
        self.assertIn("계산 불가", note)


if __name__ == "__main__":
    unittest.main()
