"""종목 성격(끼)과 시총 대비 거래대금 테스트.

특히 미래 참조가 없는지(판단은 그날 종가, 결과는 그 다음)와 표본 부족 경고가
빠지지 않는지를 못 박는다.
"""

import unittest

from trading.kr_stock import (
    MIN_SAMPLES,
    format_personality,
    format_study,
    personality,
    pooled_turnover_study,
    turnover_series,
    turnover_study,
    value_multiple,
)


def bars_from(rows, values=None):
    n = len(rows)
    return {
        "date": [f"2026{(i // 28) + 1:02d}{(i % 28) + 1:02d}" for i in range(n)],
        "open": [float(r[0]) for r in rows],
        "high": [float(r[1]) for r in rows],
        "low": [float(r[2]) for r in rows],
        "close": [float(r[3]) for r in rows],
        "volume": [1000.0] * n,
        "value": list(values) if values is not None else [1e9] * n,
    }


def quiet_bars(n=70, price=10_000.0):
    """하루 0.5%만 움직이고 끝은 중간에서 끝나는 종목."""
    rows = []
    for i in range(n):
        p = price * (1.0005 ** i)
        rows.append((p, p * 1.0025, p * 0.9975, p))
    return bars_from(rows)


def wild_bars(n=70, price=10_000.0):
    """진폭이 크고 이따금 크게 오르며 종가가 고가 부근에서 끝나는 종목."""
    rows, p = [], price
    for i in range(n):
        if i % 10 == 0:
            o, h, l, c = p * 1.03, p * 1.12, p * 1.02, p * 1.11
        else:
            o, h, l, c = p, p * 1.04, p * 0.96, p * 1.005
        rows.append((o, h, l, c))
        p = c
    return bars_from(rows)


class TestPersonality(unittest.TestCase):
    def test_wild_scores_higher_than_quiet(self):
        self.assertGreater(personality(wild_bars()).kki_score,
                           personality(quiet_bars()).kki_score)

    def test_score_is_bounded(self):
        for bars in (quiet_bars(), wild_bars()):
            s = personality(bars).kki_score
            self.assertGreaterEqual(s, 0.0)
            self.assertLessEqual(s, 100.0)

    def test_counts_big_up_and_gap_days(self):
        p = personality(wild_bars(n=70))
        self.assertGreaterEqual(p.big_up_days, 6)     # 10일마다 +11%
        self.assertGreaterEqual(p.gap_up_days, 6)     # 그날 시가가 +3%
        self.assertEqual(p.limit_up_days, 0)

    def test_window_limits_lookback(self):
        self.assertEqual(personality(wild_bars(n=70), window=20).days, 20)

    def test_avg_value_uses_window(self):
        bars = quiet_bars(n=40)
        bars["value"] = [1e8] * 20 + [5e8] * 20
        self.assertAlmostEqual(personality(bars, window=20).avg_value, 5e8)

    def test_short_series_rejected(self):
        with self.assertRaises(ValueError):
            personality(bars_from([(1, 1, 1, 1)]))

    def test_bad_window_rejected(self):
        with self.assertRaises(ValueError):
            personality(quiet_bars(), window=1)

    def test_format_mentions_score(self):
        self.assertIn("끼 점수", format_personality(personality(wild_bars()), "테스트"))


class TestTurnover(unittest.TestCase):
    def test_turnover_series_is_value_over_cap(self):
        bars = quiet_bars(n=3)
        bars["close"] = [100.0, 100.0, 100.0]
        bars["value"] = [1_000.0, 2_000.0, 0.0]
        out = turnover_series(bars, shares=1_000.0)
        self.assertAlmostEqual(out[0], 1.0)     # 1000 / (100*1000) = 1%
        self.assertAlmostEqual(out[1], 2.0)
        self.assertIsNone(out[2])               # 거래대금 0 → 계산 안 함

    def test_turnover_requires_positive_shares(self):
        with self.assertRaises(ValueError):
            turnover_series(quiet_bars(), shares=0)

    def test_value_multiple_excludes_today_from_average(self):
        bars = quiet_bars(n=25)
        bars["value"] = [100.0] * 24 + [1000.0]
        out = value_multiple(bars, window=20)
        self.assertAlmostEqual(out[-1], 10.0)   # 당일을 평균에 넣었으면 10배가 안 나온다
        self.assertIsNone(out[19 - 1])

    def test_value_multiple_needs_full_window(self):
        bars = quiet_bars(n=25)
        self.assertIsNone(value_multiple(bars, window=20)[19])


class TestTurnoverStudy(unittest.TestCase):
    def study_bars(self, n=200):
        """손바뀜률이 큰 날 다음 날에 실제로 오르도록 만든 합성 자료."""
        rows, values, p = [], [], 10_000.0
        for i in range(n):
            spike = (i % 10 == 0)
            nxt_up = ((i - 1) % 10 == 0)
            o = p * 1.05 if nxt_up else p       # 급증 다음 날은 갭 상승으로 시작
            rows.append((o, o * 1.01, o * 0.99, o))
            # 급증일 손바뀜률 500%, 평소 1% — 구간이 확실히 갈리게 한다
            values.append(5e10 if spike else 1e8)
            p = o
        return bars_from(rows, values)

    def test_high_bucket_shows_the_next_day_move(self):
        study = turnover_study(self.study_bars(), shares=1_000_000.0, horizon=1, code="TEST")
        top = study.buckets[-1]
        self.assertGreater(top.n, 0)
        self.assertGreater(top.gap_median, 4.0)      # 다음 날 시가가 +5% 근처
        self.assertEqual(study.codes, ["TEST"])

    def test_single_stock_warning_always_present(self):
        study = turnover_study(self.study_bars(), shares=1_000_000.0)
        self.assertTrue(any("종목 하나의 결과" in w for w in study.warnings))

    def test_thin_buckets_flagged(self):
        study = turnover_study(self.study_bars(n=60), shares=1_000_000.0)
        self.assertTrue(any(f"표본 {MIN_SAMPLES}건 미만" in w for w in study.warnings))
        self.assertFalse(any(b.reliable for b in study.buckets if 0 < b.n < MIN_SAMPLES))

    def test_no_lookahead_last_rows_excluded(self):
        bars = self.study_bars(n=60)
        horizon = 5
        study = turnover_study(bars, shares=1_000_000.0, horizon=horizon)
        total = sum(b.n for b in study.buckets)
        self.assertLessEqual(total, len(bars["close"]) - horizon)

    def test_multiple_key_needs_no_shares(self):
        study = turnover_study(self.study_bars(), key="multiple", horizon=1)
        self.assertEqual(study.key, "multiple")
        self.assertGreater(sum(b.n for b in study.buckets), 0)

    def test_turnover_key_requires_shares(self):
        with self.assertRaises(ValueError):
            turnover_study(self.study_bars(), key="turnover")

    def test_bad_key_rejected(self):
        with self.assertRaises(ValueError):
            turnover_study(self.study_bars(), key="회전율")

    def test_pooled_adds_samples_and_lists_codes(self):
        bars = self.study_bars()
        single = turnover_study(bars, shares=1_000_000.0, horizon=1)
        pooled = pooled_turnover_study(
            {"A": bars, "B": bars},
            shares_by_code={"A": 1_000_000.0, "B": 1_000_000.0},
            horizon=1,
        )
        self.assertEqual(sum(b.n for b in pooled.buckets),
                         2 * sum(b.n for b in single.buckets))
        self.assertEqual(pooled.codes, ["A", "B"])

    def test_pooled_reports_skipped_codes(self):
        pooled = pooled_turnover_study(
            {"A": self.study_bars(), "B": self.study_bars()},
            shares_by_code={"A": 1_000_000.0},
            horizon=1,
        )
        self.assertTrue(any("건너뛴 종목" in w for w in pooled.warnings))

    def test_format_marks_thin_buckets(self):
        text = format_study(turnover_study(self.study_bars(n=60), shares=1_000_000.0))
        self.assertIn("!", text)
        self.assertIn("손바뀜률", text)


if __name__ == "__main__":
    unittest.main()
