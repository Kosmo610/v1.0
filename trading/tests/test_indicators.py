"""기술적 지표 검증.

정렬 규칙(입력과 같은 길이, 워밍업은 None)을 모든 지표에 대해 강제한다. 지표 간 인덱스가
한 칸이라도 어긋나면 신호가 조용히 밀리는데, 이건 결과만 봐서는 거의 못 잡는다.
"""

import math
import unittest

from trading.indicators import (
    adx,
    atr,
    bollinger,
    crossover,
    ema,
    log_returns,
    macd,
    obv,
    realized_volatility,
    rsi,
    sma,
    stochastic,
    true_range,
    vwap,
    wilder_smooth,
)

# Wilder가 『New Concepts in Technical Trading Systems』에서 쓴 RSI 예제 데이터.
WILDER_CLOSES = [
    44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08,
    45.89, 46.03, 45.61, 46.28, 46.28, 46.00, 46.03, 46.41, 46.22, 45.64,
    46.21, 46.25, 45.71, 46.45, 45.78, 45.35, 44.03, 44.18, 44.22, 44.57,
    43.42, 42.66, 43.13,
]


class TestSMA(unittest.TestCase):
    def test_known_values(self):
        got = sma([1, 2, 3, 4, 5], 3)
        self.assertEqual(got, [None, None, 2.0, 3.0, 4.0])

    def test_period_one_is_identity(self):
        self.assertEqual(sma([3.0, 1.0, 2.0], 1), [3.0, 1.0, 2.0])

    def test_period_longer_than_data(self):
        self.assertEqual(sma([1, 2], 5), [None, None])

    def test_rolling_sum_does_not_drift(self):
        """증분 갱신을 쓰므로 긴 시계열에서 누적 오차가 생기지 않아야 한다."""
        data = [1000.0 + (i % 7) * 0.1 for i in range(5000)]
        got = sma(data, 20)
        expected = sum(data[-20:]) / 20
        self.assertAlmostEqual(got[-1], expected, places=9)

    def test_rejects_bad_period(self):
        with self.assertRaises(ValueError):
            sma([1, 2, 3], 0)


class TestEMA(unittest.TestCase):
    def test_known_values(self):
        # period=3 → k=0.5, 시드는 앞 3개의 SMA
        self.assertEqual(ema([1, 2, 3, 4, 5], 3), [None, None, 2.0, 3.0, 4.0])

    def test_constant_series_stays_constant(self):
        # k=2/11이 유한소수가 아니라 정확히 7.0로 떨어지지는 않는다
        for v in ema([7.0] * 30, 10)[9:]:
            self.assertAlmostEqual(v, 7.0, places=12)

    def test_reacts_faster_than_sma(self):
        data = [10.0] * 20 + [20.0] * 5
        e, s = ema(data, 10), sma(data, 10)
        self.assertGreater(e[-1], s[-1])


class TestWilderSmooth(unittest.TestCase):
    def test_seed_is_arithmetic_mean(self):
        got = wilder_smooth([1, 2, 3, 4], 4)
        self.assertAlmostEqual(got[3], 2.5, places=12)

    def test_slower_than_ema_of_same_period(self):
        data = [10.0] * 20 + [20.0] * 10
        w, e = wilder_smooth(data, 10), ema(data, 10)
        self.assertLess(w[-1], e[-1])


class TestRSI(unittest.TestCase):
    def test_wilder_reference_values(self):
        """손계산 대조.

        인덱스 14는 직접 검산했다: 앞 14개 변화분의 상승합 3.34, 하락합 1.40 →
        RS = (3.34/14)/(1.40/14) = 2.385714 → RSI = 100 - 100/3.385714 = 70.4641.

        시중 자료에 70.53으로 표기된 표가 돌아다니지만 같은 원본 데이터로 검산하면
        70.4641이 맞다. 반올림된 중간값을 다시 평활에 넣은 표로 보인다.
        """
        got = rsi(WILDER_CLOSES, 14)
        # 첫 값은 인덱스 14에서 나온다
        self.assertIsNone(got[13])
        self.assertIsNotNone(got[14])
        for idx, expected in [
            (14, 70.4641),
            (15, 66.2496),
            (16, 66.4809),
            (17, 69.3469),
            (26, 40.0194),
            (32, 37.7888),
        ]:
            self.assertAlmostEqual(got[idx], expected, places=3, msg=f"index {idx}")

    def test_length_preserved(self):
        self.assertEqual(len(rsi(WILDER_CLOSES, 14)), len(WILDER_CLOSES))

    def test_monotonic_rise_gives_100(self):
        self.assertAlmostEqual(rsi(list(range(1, 40)), 14)[-1], 100.0, places=9)

    def test_monotonic_fall_gives_0(self):
        self.assertAlmostEqual(rsi(list(range(40, 1, -1)), 14)[-1], 0.0, places=9)

    def test_flat_series_is_neutral(self):
        # 상승도 하락도 없으면 RS가 0/0이라 중립값으로 둔다
        self.assertEqual(rsi([5.0] * 30, 14)[-1], 50.0)

    def test_bounded(self):
        for v in rsi(WILDER_CLOSES, 14):
            if v is not None:
                self.assertTrue(0.0 <= v <= 100.0, v)

    def test_too_short_returns_all_none(self):
        self.assertTrue(all(v is None for v in rsi([1, 2, 3], 14)))


class TestMACD(unittest.TestCase):
    def setUp(self):
        self.data = [100 + 10 * math.sin(i / 5) for i in range(120)]
        self.out = macd(self.data)

    def test_lengths_aligned(self):
        for key in ("macd", "signal", "histogram"):
            self.assertEqual(len(self.out[key]), len(self.data), key)

    def test_first_macd_at_slow_period(self):
        self.assertIsNone(self.out["macd"][24])
        self.assertIsNotNone(self.out["macd"][25])  # slow=26 → index 25

    def test_histogram_equals_macd_minus_signal(self):
        for m, s, h in zip(self.out["macd"], self.out["signal"], self.out["histogram"]):
            if None in (m, s, h):
                continue
            self.assertAlmostEqual(h, m - s, places=12)

    def test_signal_starts_after_macd(self):
        first_macd = next(i for i, v in enumerate(self.out["macd"]) if v is not None)
        first_sig = next(i for i, v in enumerate(self.out["signal"]) if v is not None)
        self.assertGreater(first_sig, first_macd)

    def test_rejects_fast_not_shorter(self):
        with self.assertRaises(ValueError):
            macd(self.data, fast=26, slow=12)


class TestBollinger(unittest.TestCase):
    def test_known_values(self):
        closes = [2, 4, 4, 4, 5, 5, 7, 9]  # 평균 5, 모집단 표준편차 2
        out = bollinger(closes, period=8, num_std=2.0)
        self.assertAlmostEqual(out["middle"][7], 5.0, places=12)
        self.assertAlmostEqual(out["upper"][7], 9.0, places=12)
        self.assertAlmostEqual(out["lower"][7], 1.0, places=12)
        self.assertAlmostEqual(out["bandwidth"][7], 160.0, places=12)
        self.assertAlmostEqual(out["percent_b"][7], 1.0, places=12)

    def test_band_ordering(self):
        data = [100 + 5 * math.sin(i / 3) for i in range(60)]
        out = bollinger(data, 20)
        for i in range(19, 60):
            self.assertLess(out["lower"][i], out["middle"][i])
            self.assertLess(out["middle"][i], out["upper"][i])

    def test_flat_series_has_zero_width(self):
        out = bollinger([50.0] * 30, 20)
        self.assertAlmostEqual(out["upper"][-1], 50.0, places=12)
        self.assertAlmostEqual(out["lower"][-1], 50.0, places=12)
        self.assertIsNone(out["percent_b"][-1])  # 폭이 0이라 정의되지 않음


class TestTrueRangeATR(unittest.TestCase):
    def test_true_range_first_bar_uses_high_low(self):
        tr = true_range([11, 12], [9, 10], [10, 11])
        self.assertAlmostEqual(tr[0], 2.0, places=12)

    def test_true_range_includes_gap(self):
        # 갭 상승: 전일 종가 10, 당일 저가 15 → TR은 고저폭이 아니라 갭을 반영해야 한다
        tr = true_range([11, 20], [9, 15], [10, 18])
        self.assertAlmostEqual(tr[1], 10.0, places=12)  # |20 - 10|

    def test_atr_positive_and_aligned(self):
        n = 50
        highs = [100 + i % 5 + 1 for i in range(n)]
        lows = [100 + i % 5 - 1 for i in range(n)]
        closes = [100 + i % 5 for i in range(n)]
        got = atr(highs, lows, closes, 14)
        self.assertEqual(len(got), n)
        self.assertIsNone(got[12])
        self.assertIsNotNone(got[13])
        self.assertTrue(all(v > 0 for v in got[13:]))

    def test_mismatched_lengths_rejected(self):
        with self.assertRaises(ValueError):
            true_range([1, 2], [1], [1, 2])


class TestADX(unittest.TestCase):
    def _trend(self, n=80, step=1.0):
        highs = [100 + i * step + 1 for i in range(n)]
        lows = [100 + i * step - 1 for i in range(n)]
        closes = [100 + i * step for i in range(n)]
        return highs, lows, closes

    def test_lengths_aligned(self):
        h, l, c = self._trend()
        out = adx(h, l, c, 14)
        for key in ("adx", "plus_di", "minus_di"):
            self.assertEqual(len(out[key]), len(c), key)

    def test_uptrend_has_plus_di_dominant(self):
        h, l, c = self._trend()
        out = adx(h, l, c, 14)
        self.assertGreater(out["plus_di"][-1], out["minus_di"][-1])

    def test_downtrend_has_minus_di_dominant(self):
        h, l, c = self._trend(step=-1.0)
        out = adx(h, l, c, 14)
        self.assertGreater(out["minus_di"][-1], out["plus_di"][-1])

    def test_strong_trend_gives_high_adx(self):
        h, l, c = self._trend()
        self.assertGreater(adx(h, l, c, 14)["adx"][-1], 50.0)

    def test_choppy_market_gives_low_adx(self):
        n = 120
        closes = [100 + 2 * math.sin(i / 2) for i in range(n)]
        highs = [v + 0.5 for v in closes]
        lows = [v - 0.5 for v in closes]
        self.assertLess(adx(highs, lows, closes, 14)["adx"][-1], 40.0)

    def test_values_bounded(self):
        h, l, c = self._trend()
        out = adx(h, l, c, 14)
        for key in ("adx", "plus_di", "minus_di"):
            for v in out[key]:
                if v is not None:
                    self.assertTrue(0.0 <= v <= 100.0, f"{key}={v}")

    def test_di_first_value_index(self):
        h, l, c = self._trend()
        out = adx(h, l, c, 14)
        self.assertIsNone(out["plus_di"][13])
        self.assertIsNotNone(out["plus_di"][14])


class TestStochastic(unittest.TestCase):
    def test_known_value_at_range_top(self):
        highs = [10] * 14
        lows = [0] * 14
        closes = [5] * 13 + [10]
        out = stochastic(highs, lows, closes, 14, 3)
        self.assertAlmostEqual(out["k"][13], 100.0, places=12)

    def test_known_value_at_range_bottom(self):
        out = stochastic([10] * 14, [0] * 14, [5] * 13 + [0], 14, 3)
        self.assertAlmostEqual(out["k"][13], 0.0, places=12)

    def test_flat_range_is_neutral(self):
        out = stochastic([5] * 20, [5] * 20, [5] * 20, 14, 3)
        self.assertEqual(out["k"][-1], 50.0)

    def test_bounded_and_aligned(self):
        n = 60
        closes = [100 + 5 * math.sin(i / 4) for i in range(n)]
        highs = [v + 1 for v in closes]
        lows = [v - 1 for v in closes]
        out = stochastic(highs, lows, closes, 14, 3)
        self.assertEqual(len(out["k"]), n)
        self.assertEqual(len(out["d"]), n)
        for v in out["k"]:
            if v is not None:
                self.assertTrue(0.0 <= v <= 100.0, v)


class TestOBV(unittest.TestCase):
    def test_known_values(self):
        got = obv([10, 11, 10, 12, 12], [100, 200, 300, 400, 500])
        self.assertEqual(got, [0.0, 200.0, -100.0, 300.0, 300.0])

    def test_mismatched_lengths_rejected(self):
        with self.assertRaises(ValueError):
            obv([1, 2, 3], [1, 2])


class TestVWAP(unittest.TestCase):
    def test_single_bar(self):
        self.assertAlmostEqual(vwap([10], [10], [10], [100])[0], 10.0, places=12)

    def test_volume_weighting(self):
        # 두 번째 봉의 거래량이 훨씬 크므로 VWAP은 그쪽으로 끌려가야 한다
        got = vwap([10, 20], [10, 20], [10, 20], [1, 999])
        self.assertGreater(got[1], 19.9)

    def test_zero_volume_gives_none(self):
        self.assertIsNone(vwap([10], [10], [10], [0])[0])


class TestVolatility(unittest.TestCase):
    def test_log_returns_known(self):
        got = log_returns([100, 110])
        self.assertAlmostEqual(got[0], math.log(1.1), places=12)

    def test_log_returns_rejects_nonpositive(self):
        with self.assertRaises(ValueError):
            log_returns([100, 0, 50])

    def test_constant_growth_has_zero_vol(self):
        closes = [100 * (1.01**i) for i in range(40)]
        self.assertAlmostEqual(realized_volatility(closes, 20)[-1], 0.0, places=9)

    def test_annualization_scale(self):
        # 일간 수익률의 표본표준편차가 sd면 연율화 RV는 sd*sqrt(252)
        closes = [100.0]
        for i in range(40):
            closes.append(closes[-1] * (1.01 if i % 2 == 0 else 1 / 1.01))
        rv = realized_volatility(closes, 20)[-1]
        rets = log_returns(closes)[-20:]
        mean = sum(rets) / 20
        sd = math.sqrt(sum((r - mean) ** 2 for r in rets) / 19)
        self.assertAlmostEqual(rv, sd * math.sqrt(252), places=12)

    def test_aligned_length(self):
        closes = [100 + i for i in range(50)]
        self.assertEqual(len(realized_volatility(closes, 20)), 50)

    def test_rejects_tiny_window(self):
        with self.assertRaises(ValueError):
            realized_volatility([1, 2, 3], 1)


class TestCrossover(unittest.TestCase):
    def test_golden_cross(self):
        fast = [1.0, 2.0, 5.0]
        slow = [3.0, 3.0, 3.0]
        self.assertEqual(crossover(fast, slow), [None, 0, 1])

    def test_death_cross(self):
        fast = [5.0, 4.0, 1.0]
        slow = [3.0, 3.0, 3.0]
        self.assertEqual(crossover(fast, slow), [None, 0, -1])

    def test_none_where_undefined(self):
        self.assertEqual(crossover([None, 1.0, 2.0], [None, 3.0, 1.0]), [None, None, 1])

    def test_mismatched_lengths_rejected(self):
        with self.assertRaises(ValueError):
            crossover([1.0], [1.0, 2.0])


class TestAlignment(unittest.TestCase):
    """모든 지표가 입력과 같은 길이를 돌려주는지 한 번에 확인한다."""

    def test_all_indicators_preserve_length(self):
        n = 100
        closes = [100 + 10 * math.sin(i / 6) for i in range(n)]
        highs = [v + 1 for v in closes]
        lows = [v - 1 for v in closes]
        vols = [1000.0 + i for i in range(n)]

        singles = [
            sma(closes, 20),
            ema(closes, 20),
            rsi(closes, 14),
            atr(highs, lows, closes, 14),
            vwap(highs, lows, closes, vols),
            realized_volatility(closes, 20),
            obv(closes, vols),
            true_range(highs, lows, closes),
        ]
        for series in singles:
            self.assertEqual(len(series), n)

        for group in (macd(closes), bollinger(closes, 20), adx(highs, lows, closes, 14),
                      stochastic(highs, lows, closes, 14, 3)):
            for key, series in group.items():
                self.assertEqual(len(series), n, key)


if __name__ == "__main__":
    unittest.main()
