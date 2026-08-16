"""옵션 엔진 검증.

그릭스는 해석해와 수치미분을 대조한다. 공식을 옮겨 적을 때의 부호·항 누락은 값이
그럴듯해 보여서 눈으로는 못 잡는데, 수치미분과 대조하면 바로 드러난다.
"""

import math
import unittest

from trading.options import (
    Greeks,
    bs_price,
    expected_move,
    greeks,
    implied_volatility,
    norm_cdf,
    put_call_parity_gap,
    price_bounds,
    scaled_greeks,
    straddle_implied_move,
    year_fraction,
)


class TestNormal(unittest.TestCase):
    def test_cdf_reference_values(self):
        self.assertAlmostEqual(norm_cdf(0.0), 0.5, places=12)
        self.assertAlmostEqual(norm_cdf(1.96), 0.975002, places=6)
        self.assertAlmostEqual(norm_cdf(-1.96), 0.024998, places=6)

    def test_cdf_symmetry(self):
        for x in (0.3, 1.1, 2.7):
            self.assertAlmostEqual(norm_cdf(x) + norm_cdf(-x), 1.0, places=12)


class TestPrice(unittest.TestCase):
    """교과서 기준값: S=100, K=100, T=1, r=5%, sigma=20% → 콜 10.4506 / 풋 5.5735."""

    S, K, T, R, SIG = 100.0, 100.0, 1.0, 0.05, 0.20

    def test_call_reference(self):
        self.assertAlmostEqual(
            bs_price(self.S, self.K, self.T, self.R, self.SIG, "call"), 10.450584, places=5
        )

    def test_put_reference(self):
        self.assertAlmostEqual(
            bs_price(self.S, self.K, self.T, self.R, self.SIG, "put"), 5.573526, places=5
        )

    def test_put_call_parity(self):
        c = bs_price(self.S, self.K, self.T, self.R, self.SIG, "call", q=0.02)
        p = bs_price(self.S, self.K, self.T, self.R, self.SIG, "put", q=0.02)
        gap = put_call_parity_gap(c, p, self.S, self.K, self.T, self.R, q=0.02)
        self.assertAlmostEqual(gap, 0.0, places=10)

    def test_expiry_gives_intrinsic(self):
        self.assertAlmostEqual(bs_price(110, 100, 0.0, 0.05, 0.3, "call"), 10.0, places=10)
        self.assertAlmostEqual(bs_price(90, 100, 0.0, 0.05, 0.3, "call"), 0.0, places=10)
        self.assertAlmostEqual(bs_price(90, 100, 0.0, 0.05, 0.3, "put"), 10.0, places=10)

    def test_zero_vol_is_discounted_intrinsic(self):
        got = bs_price(100, 90, 1.0, 0.05, 0.0, "call")
        self.assertAlmostEqual(got, 100 - 90 * math.exp(-0.05), places=10)

    def test_price_monotonic_in_vol(self):
        prices = [bs_price(100, 100, 1.0, 0.05, s, "call") for s in (0.1, 0.2, 0.4, 0.8)]
        self.assertEqual(prices, sorted(prices))

    def test_price_within_no_arbitrage_bounds(self):
        for k in (70, 100, 130):
            for typ in ("call", "put"):
                lo, hi = price_bounds(100, k, 1.0, 0.05, typ, q=0.01)
                px = bs_price(100, k, 1.0, 0.05, 0.25, typ, q=0.01)
                self.assertGreaterEqual(px, lo - 1e-12)
                self.assertLessEqual(px, hi + 1e-12)

    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            bs_price(-1, 100, 1.0, 0.05, 0.2, "call")
        with self.assertRaises(ValueError):
            bs_price(100, 100, -1.0, 0.05, 0.2, "call")
        with self.assertRaises(ValueError):
            bs_price(100, 100, 1.0, 0.05, 0.2, "banana")  # type: ignore[arg-type]


class TestGreeksAgainstNumerical(unittest.TestCase):
    """해석해 vs 중심차분. 부호와 스케일을 동시에 검증한다."""

    CASES = [
        (100.0, 100.0, 1.00, 0.05, 0.20, 0.00),
        (100.0, 120.0, 0.50, 0.03, 0.35, 0.01),
        (100.0, 80.0, 0.25, 0.05, 0.45, 0.02),
        (250.0, 240.0, 0.08, 0.04, 0.28, 0.00),
    ]

    def _both_types(self):
        for s, k, t, r, sig, q in self.CASES:
            for typ in ("call", "put"):
                yield s, k, t, r, sig, q, typ

    def test_delta(self):
        h = 1e-5
        for s, k, t, r, sig, q, typ in self._both_types():
            num = (
                bs_price(s + h, k, t, r, sig, typ, q) - bs_price(s - h, k, t, r, sig, typ, q)
            ) / (2 * h)
            self.assertAlmostEqual(greeks(s, k, t, r, sig, typ, q).delta, num, places=6)

    def test_gamma(self):
        h = 1e-3
        for s, k, t, r, sig, q, typ in self._both_types():
            num = (
                bs_price(s + h, k, t, r, sig, typ, q)
                - 2 * bs_price(s, k, t, r, sig, typ, q)
                + bs_price(s - h, k, t, r, sig, typ, q)
            ) / (h * h)
            self.assertAlmostEqual(greeks(s, k, t, r, sig, typ, q).gamma, num, places=5)

    def test_vega(self):
        h = 1e-6
        for s, k, t, r, sig, q, typ in self._both_types():
            num = (
                bs_price(s, k, t, r, sig + h, typ, q) - bs_price(s, k, t, r, sig - h, typ, q)
            ) / (2 * h)
            self.assertAlmostEqual(greeks(s, k, t, r, sig, typ, q).vega, num, places=4)

    def test_theta_is_negative_time_derivative(self):
        h = 1e-6
        for s, k, t, r, sig, q, typ in self._both_types():
            # theta = -dV/dT (만기가 짧아질수록의 변화)
            num = -(
                bs_price(s, k, t + h, r, sig, typ, q) - bs_price(s, k, t - h, r, sig, typ, q)
            ) / (2 * h)
            self.assertAlmostEqual(greeks(s, k, t, r, sig, typ, q).theta, num, places=3)

    def test_rho(self):
        h = 1e-7
        for s, k, t, r, sig, q, typ in self._both_types():
            num = (
                bs_price(s, k, t, r + h, sig, typ, q) - bs_price(s, k, t, r - h, sig, typ, q)
            ) / (2 * h)
            self.assertAlmostEqual(greeks(s, k, t, r, sig, typ, q).rho, num, places=3)

    def test_vanna(self):
        h = 1e-5
        for s, k, t, r, sig, q, typ in self._both_types():
            num = (
                greeks(s, k, t, r, sig + h, typ, q).delta
                - greeks(s, k, t, r, sig - h, typ, q).delta
            ) / (2 * h)
            self.assertAlmostEqual(greeks(s, k, t, r, sig, typ, q).vanna, num, places=4)

    def test_volga(self):
        h = 1e-5
        for s, k, t, r, sig, q, typ in self._both_types():
            num = (
                greeks(s, k, t, r, sig + h, typ, q).vega
                - greeks(s, k, t, r, sig - h, typ, q).vega
            ) / (2 * h)
            self.assertAlmostEqual(greeks(s, k, t, r, sig, typ, q).volga, num, places=3)


class TestGreeksSigns(unittest.TestCase):
    def test_delta_ranges(self):
        c = greeks(100, 100, 1.0, 0.05, 0.2, "call").delta
        p = greeks(100, 100, 1.0, 0.05, 0.2, "put").delta
        self.assertTrue(0.0 < c < 1.0, c)
        self.assertTrue(-1.0 < p < 0.0, p)

    def test_gamma_and_vega_positive_for_both(self):
        for typ in ("call", "put"):
            g = greeks(100, 100, 0.5, 0.05, 0.25, typ)
            self.assertGreater(g.gamma, 0)
            self.assertGreater(g.vega, 0)

    def test_long_theta_is_negative(self):
        for typ in ("call", "put"):
            self.assertLess(greeks(100, 100, 0.5, 0.02, 0.3, typ).theta, 0)

    def test_gamma_identical_for_call_and_put(self):
        c = greeks(100, 105, 0.4, 0.04, 0.3, "call")
        p = greeks(100, 105, 0.4, 0.04, 0.3, "put")
        self.assertAlmostEqual(c.gamma, p.gamma, places=12)
        self.assertAlmostEqual(c.vega, p.vega, places=12)

    def test_delta_parity(self):
        # 배당 없을 때 delta_call - delta_put = 1
        c = greeks(100, 95, 0.7, 0.03, 0.22, "call").delta
        p = greeks(100, 95, 0.7, 0.03, 0.22, "put").delta
        self.assertAlmostEqual(c - p, 1.0, places=12)

    def test_at_expiry_delta_is_step(self):
        self.assertEqual(greeks(110, 100, 0.0, 0.05, 0.2, "call").delta, 1.0)
        self.assertEqual(greeks(90, 100, 0.0, 0.05, 0.2, "call").delta, 0.0)
        self.assertEqual(greeks(90, 100, 0.0, 0.05, 0.2, "put").delta, -1.0)


class TestScaledGreeks(unittest.TestCase):
    def test_units(self):
        g = greeks(100, 100, 1.0, 0.05, 0.2, "call")
        s = scaled_greeks(g)
        self.assertAlmostEqual(s["vega_per_1pct"], g.vega / 100, places=12)
        self.assertAlmostEqual(s["theta_per_day"], g.theta / 365, places=12)
        self.assertAlmostEqual(s["rho_per_1pct"], g.rho / 100, places=12)

    def test_vega_per_1pct_matches_actual_reprice(self):
        g = greeks(100, 100, 1.0, 0.05, 0.20, "call")
        actual = bs_price(100, 100, 1.0, 0.05, 0.21, "call") - g.price
        # 1차 근사이므로 완전히 같지는 않지만 오차가 1% 이내여야 한다.
        self.assertLess(abs(scaled_greeks(g)["vega_per_1pct"] - actual) / actual, 0.01)


class TestImpliedVolatility(unittest.TestCase):
    def test_round_trip_across_grid(self):
        for k in (60, 80, 95, 100, 105, 120, 150):
            for t in (0.02, 0.1, 0.5, 2.0):
                for sig in (0.08, 0.2, 0.55, 1.2):
                    for typ in ("call", "put"):
                        px = bs_price(100, k, t, 0.045, sig, typ, q=0.015)
                        got = implied_volatility(px, 100, k, t, 0.045, typ, q=0.015)
                        if got is None:
                            # 가격이 무차익 경계에 붙어 해가 없는 극단 조합만 허용된다.
                            lo, hi = price_bounds(100, k, t, 0.045, typ, q=0.015)
                            self.assertTrue(
                                px <= lo + 1e-6 or px >= hi - 1e-6,
                                f"해가 있어야 하는데 실패: K={k} T={t} sig={sig} {typ}",
                            )
                            continue
                        self.assertAlmostEqual(
                            got, sig, places=5, msg=f"K={k} T={t} sig={sig} {typ}"
                        )

    def test_returns_none_below_intrinsic(self):
        # 무차익 하한 아래의 호가 — 해가 존재하지 않는다
        lo, _ = price_bounds(100, 80, 1.0, 0.05, "call")
        self.assertIsNone(implied_volatility(lo * 0.5, 100, 80, 1.0, 0.05, "call"))

    def test_returns_none_above_upper_bound(self):
        _, hi = price_bounds(100, 80, 1.0, 0.05, "call")
        self.assertIsNone(implied_volatility(hi * 1.5, 100, 80, 1.0, 0.05, "call"))

    def test_returns_none_at_expiry(self):
        self.assertIsNone(implied_volatility(5.0, 100, 100, 0.0, 0.05, "call"))

    def test_returns_none_for_nonpositive_price(self):
        self.assertIsNone(implied_volatility(0.0, 100, 100, 1.0, 0.05, "call"))
        self.assertIsNone(implied_volatility(-1.0, 100, 100, 1.0, 0.05, "call"))

    def test_deep_otm_low_vega_still_converges(self):
        """베가가 0에 가까운 구간 — 순수 뉴턴이 발산하는 지점이다."""
        px = bs_price(100, 200, 0.05, 0.05, 0.6, "call")
        got = implied_volatility(px, 100, 200, 0.05, 0.05, "call")
        self.assertIsNotNone(got)
        self.assertAlmostEqual(got, 0.6, places=4)


class TestHelpers(unittest.TestCase):
    def test_year_fraction(self):
        self.assertAlmostEqual(year_fraction(365), 1.0, places=12)
        self.assertAlmostEqual(year_fraction(30), 30 / 365, places=12)
        with self.assertRaises(ValueError):
            year_fraction(-1)

    def test_expected_move(self):
        # 연 20% 변동성, 1년 → 1sd는 정확히 20달러
        self.assertAlmostEqual(expected_move(100, 0.20, 1.0), 20.0, places=10)
        self.assertAlmostEqual(expected_move(100, 0.20, 1.0, num_std=2), 40.0, places=10)

    def test_straddle_implied_move(self):
        r = straddle_implied_move(5.0, 4.0, 100.0)
        self.assertAlmostEqual(r["move_dollars"], 9.0, places=10)
        self.assertAlmostEqual(r["move_percent"], 9.0, places=10)
        self.assertAlmostEqual(r["upper"], 109.0, places=10)
        self.assertAlmostEqual(r["lower"], 91.0, places=10)

    def test_parity_gap_flags_bad_data(self):
        # 콜 가격만 부풀린 비정상 조합은 잔차가 크게 벌어져야 한다
        gap = put_call_parity_gap(20.0, 5.573526, 100, 100, 1.0, 0.05)
        self.assertGreater(abs(gap), 9.0)


if __name__ == "__main__":
    unittest.main()
