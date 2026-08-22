"""상대강도(지수 대비)와 이평선 접점 테스트.

날짜 정렬은 어긋나도 계산이 정상 진행되고 상대강도만 조용히 전부 틀리는 부분이라
값을 못 박아 검증한다.
"""

import unittest

from trading.backtest import (
    attach_index,
    build_panel,
    near_ma,
    outperforms_index,
    touched_mas,
    trend_pullback,
    trend_pullback_rs,
)


def make_bars(rows, dates=None):
    n = len(rows)
    return {
        "date": dates or [f"202401{i + 1:02d}" for i in range(n)],
        "open": [float(r[0]) for r in rows],
        "high": [float(r[1]) for r in rows],
        "low": [float(r[2]) for r in rows],
        "close": [float(r[3]) for r in rows],
        "volume": [1000.0] * n,
        "value": [1e10] * n,
    }


def flat_rows(n, price=100.0, span=0.5):
    return [(price, price + span, price - span, price)] * n


def index_bars(dates, closes):
    return {"date": list(dates), "close": list(closes)}


class TestBuildPanelMaSet(unittest.TestCase):
    def test_default_korean_ma_keys_present(self):
        panel = build_panel(make_bars(flat_rows(10)))
        for p in (5, 10, 20, 60, 120, 240):
            self.assertIn(f"sma_{p}", panel)
            self.assertEqual(len(panel[f"sma_{p}"]), 10)

    def test_custom_ma_periods(self):
        panel = build_panel(make_bars(flat_rows(10)), ma_periods=(3,))
        self.assertIn("sma_3", panel)
        self.assertNotIn("sma_60", panel)
        self.assertAlmostEqual(panel["sma_3"][5], 100.0)

    def test_long_ma_is_none_when_data_short(self):
        panel = build_panel(make_bars(flat_rows(10)))
        self.assertTrue(all(v is None for v in panel["sma_240"]))


class TestAttachIndex(unittest.TestCase):
    def _panel(self, n=6, dates=None):
        return build_panel(make_bars(flat_rows(n), dates=dates))

    def test_rs_is_close_over_index_matched_by_date(self):
        panel = self._panel(3)
        idx = index_bars(panel["date"], [2000.0, 2500.0, 2000.0])
        attach_index(panel, idx)
        self.assertAlmostEqual(panel["rs_line"][0], 100.0 / 2000.0)
        self.assertAlmostEqual(panel["rs_line"][1], 100.0 / 2500.0)

    def test_alignment_is_by_date_not_position(self):
        # 지수 자료가 뒤섞여 오고 여분의 날짜가 섞여 있어도, 날짜로 맞으면 값이 같아야 한다.
        panel = self._panel(3)
        d = panel["date"]
        idx = index_bars(
            [d[2], "20231229", d[0], d[1]],       # 순서 뒤섞임 + 무관한 날짜
            [3000.0, 9999.0, 1000.0, 2000.0],
        )
        attach_index(panel, idx)
        self.assertAlmostEqual(panel["rs_line"][0], 100.0 / 1000.0)
        self.assertAlmostEqual(panel["rs_line"][1], 100.0 / 2000.0)
        self.assertAlmostEqual(panel["rs_line"][2], 100.0 / 3000.0)

    def test_missing_index_date_gives_none_not_shift(self):
        panel = self._panel(3)
        d = panel["date"]
        idx = index_bars([d[0], d[2]], [1000.0, 3000.0])  # 가운데 날짜 결측
        attach_index(panel, idx)
        self.assertIsNone(panel["rs_line"][1])
        self.assertAlmostEqual(panel["rs_line"][2], 100.0 / 3000.0)  # 밀리지 않았다

    def test_rs_ma_warmup_and_none_windows(self):
        panel = self._panel(6)
        idx = index_bars(panel["date"], [1000.0] * 6)
        attach_index(panel, idx, rs_ma_period=3)
        self.assertIsNone(panel["rs_ma"][1])            # 워밍업
        self.assertAlmostEqual(panel["rs_ma"][2], 0.1)  # 100/1000 평균

    def test_mostly_unmatched_dates_raise(self):
        panel = self._panel(4)
        idx = index_bars(["19990101", "19990102"], [1.0, 2.0])
        with self.assertRaises(ValueError) as cm:
            attach_index(panel, idx)
        self.assertIn("겹칩니다", str(cm.exception))

    def test_bad_index_bars_rejected(self):
        panel = self._panel(3)
        with self.assertRaises(ValueError):
            attach_index(panel, {"date": ["20240101"], "close": []})
        with self.assertRaises(ValueError):
            attach_index(panel, index_bars(panel["date"], [1.0] * 3), rs_ma_period=0)


class TestOutperformsIndex(unittest.TestCase):
    def _rising_rs_panel(self):
        # 종목은 오르는데 지수는 제자리 -> 상대강도 상승
        rows = [(100 + i, 101 + i, 99 + i, 100 + i) for i in range(30)]
        panel = build_panel(make_bars(rows))
        attach_index(panel, index_bars(panel["date"], [1000.0] * 30))
        return panel

    def test_true_when_stock_beats_index(self):
        self.assertTrue(outperforms_index(self._rising_rs_panel(), 25, lookback=20))

    def test_false_when_stock_lags_index(self):
        rows = flat_rows(30)  # 종목 제자리
        panel = build_panel(make_bars(rows))
        attach_index(panel, index_bars(panel["date"], [1000.0 + 10 * i for i in range(30)]))
        self.assertFalse(outperforms_index(panel, 25, lookback=20))

    def test_false_during_warmup(self):
        self.assertFalse(outperforms_index(self._rising_rs_panel(), 5, lookback=20))

    def test_requires_attach_index(self):
        panel = build_panel(make_bars(flat_rows(30)))
        with self.assertRaises(ValueError) as cm:
            outperforms_index(panel, 25)
        self.assertIn("attach_index", str(cm.exception))


class TestNearMa(unittest.TestCase):
    def _panel(self):
        # 20봉 평평 -> sma_5 = 100 근처. ATR을 1.0으로 고정해 거리 판정을 명확하게.
        panel = build_panel(make_bars(flat_rows(20)), ma_periods=(5,))
        panel["atr"] = [1.0] * 20
        return panel

    def test_bar_crossing_ma_is_touch(self):
        panel = self._panel()
        panel["low"][10], panel["high"][10], panel["close"][10] = 99.0, 101.0, 101.0
        self.assertTrue(near_ma(panel, 10, 5))

    def test_close_within_band_is_touch(self):
        panel = self._panel()
        panel["low"][10], panel["high"][10], panel["close"][10] = 100.2, 100.6, 100.4
        self.assertTrue(near_ma(panel, 10, 5, band_atr=0.5))   # 거리 0.4 <= 0.5xATR

    def test_far_from_ma_is_not_touch(self):
        panel = self._panel()
        panel["low"][10], panel["high"][10], panel["close"][10] = 101.5, 102.5, 102.0
        self.assertFalse(near_ma(panel, 10, 5, band_atr=0.5))  # 거리 2.0

    def test_warmup_is_not_touch(self):
        self.assertFalse(near_ma(self._panel(), 2, 5))  # sma_5 워밍업 구간

    def test_unknown_period_raises_with_available_list(self):
        with self.assertRaises(ValueError) as cm:
            near_ma(self._panel(), 10, 60)
        self.assertIn("[5]", str(cm.exception))

    def test_touched_mas_lists_periods(self):
        panel = build_panel(make_bars(flat_rows(30)), ma_periods=(5, 10))
        panel["atr"] = [1.0] * 30
        self.assertEqual(touched_mas(panel, 20), [5, 10])  # 평평하니 둘 다 접점


class TestTrendPullbackRs(unittest.TestCase):
    def _uptrend_panel(self, n=340):
        rows = []
        price = 50.0
        for i in range(n):
            price *= 1.008 if i % 20 < 14 else 0.988
            rows.append((price * 0.999, price * 1.010, price * 0.990, price))
        return build_panel(make_bars(
            rows, dates=[f"2024{(i // 28) + 1:02d}{(i % 28) + 1:02d}" for i in range(n)]
        ))

    def test_requires_attach_index(self):
        panel = self._uptrend_panel()
        with self.assertRaises(ValueError):
            trend_pullback_rs(panel, 300)

    def test_fires_when_outperforming_near_support(self):
        panel = self._uptrend_panel()
        attach_index(panel, index_bars(panel["date"], [1000.0] * len(panel["date"])))
        fired = [i for i in range(len(panel["close"])) if trend_pullback_rs(panel, i)]
        self.assertTrue(fired, "지수가 제자리인데 눌림목 신호가 하나도 없다")
        for i in fired:  # 기본 눌림목 조건의 부분집합이어야 한다
            self.assertTrue(trend_pullback(panel, i))
            self.assertTrue(outperforms_index(panel, i))

    def test_blocked_when_underperforming_index(self):
        panel = self._uptrend_panel()
        # 지수가 종목보다 훨씬 빠르게 오른다 -> 상대강도 하락 -> 전부 차단
        idx = [1000.0 * (1.02 ** i) for i in range(len(panel["date"]))]
        attach_index(panel, index_bars(panel["date"], idx))
        fired = [i for i in range(len(panel["close"])) if trend_pullback_rs(panel, i)]
        self.assertEqual(fired, [])

    def test_is_strict_subset_of_plain_pullback(self):
        panel = self._uptrend_panel()
        attach_index(panel, index_bars(panel["date"], [1000.0] * len(panel["date"])))
        plain = {i for i in range(len(panel["close"])) if trend_pullback(panel, i)}
        rs = {i for i in range(len(panel["close"])) if trend_pullback_rs(panel, i)}
        self.assertTrue(rs <= plain)


if __name__ == "__main__":
    unittest.main()
