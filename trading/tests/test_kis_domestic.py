"""국내주식 일봉 어댑터 테스트.

정렬, 중복 제거, 수정주가 미적용 탐지는 틀려도 계산이 정상 진행되고 숫자만 조용히
어긋나는 부분이라 값을 못 박아 검증한다.
"""

import unittest

from trading.backtest import build_panel
from trading.kis import (
    DOMESTIC_PRICE_LIMIT_PCT,
    bars_from_domestic_daily,
    check_domestic_bars,
)


def row(date, o, h, l, c, vol=1000, val=None):
    """KIS 국내주식 일봉 응답 한 행. 실제 응답처럼 값이 전부 문자열이다."""
    return {
        "stck_bsop_date": date,
        "stck_oprc": str(o),
        "stck_hgpr": str(h),
        "stck_lwpr": str(l),
        "stck_clpr": str(c),
        "acml_vol": str(vol),
        "acml_tr_pbmn": str(val if val is not None else c * vol),
    }


class TestBarsFromDomesticDaily(unittest.TestCase):
    def test_newest_first_response_is_reversed(self):
        # KIS는 최신 날짜부터 내려준다. 안 뒤집으면 모든 지표가 시간을 거꾸로 읽는다.
        rows = [
            row("20260103", 300, 310, 295, 305),
            row("20260102", 200, 210, 195, 205),
            row("20260101", 100, 110, 95, 105),
        ]
        bars = bars_from_domestic_daily(rows)

        self.assertEqual(bars["date"], ["20260101", "20260102", "20260103"])
        self.assertEqual(bars["close"], [105.0, 205.0, 305.0])
        self.assertEqual(bars["open"], [100.0, 200.0, 300.0])

    def test_duplicate_dates_across_pages_are_merged(self):
        # 100봉씩 나눠 받으면 구간 경계에서 같은 날이 중복된다.
        page1 = [row("20260103", 300, 310, 295, 305), row("20260102", 200, 210, 195, 205)]
        page2 = [row("20260102", 200, 210, 195, 205), row("20260101", 100, 110, 95, 105)]
        bars = bars_from_domestic_daily(page1 + page2)

        self.assertEqual(bars["date"], ["20260101", "20260102", "20260103"])
        self.assertEqual(len(bars["close"]), 3)

    def test_turnover_is_carried_through(self):
        bars = bars_from_domestic_daily([row("20260101", 100, 110, 95, 105, vol=50, val=5250)])
        self.assertEqual(bars["value"], [5250.0])
        self.assertEqual(bars["volume"], [50.0])

    def test_holiday_rows_are_skipped(self):
        rows = [
            row("20260101", 100, 110, 95, 105),
            {"stck_bsop_date": "20260102", "stck_oprc": "", "stck_hgpr": "",
             "stck_lwpr": "", "stck_clpr": ""},
            {"stck_bsop_date": "", "stck_oprc": "1", "stck_hgpr": "1",
             "stck_lwpr": "1", "stck_clpr": "1"},
        ]
        bars = bars_from_domestic_daily(rows)
        self.assertEqual(bars["date"], ["20260101"])

    def test_zero_close_is_skipped(self):
        bars = bars_from_domestic_daily([row("20260101", 0, 0, 0, 0)])
        self.assertEqual(bars["date"], [])

    def test_unknown_field_names_raise_with_actionable_message(self):
        # 빈 결과를 돌려주면 "조건에 맞는 종목이 없다"와 구분되지 않는다.
        with self.assertRaises(ValueError) as cm:
            bars_from_domestic_daily([{"date": "20260101", "open": "100", "close": "105"}])
        msg = str(cm.exception)
        self.assertIn("stck_bsop_date", msg)   # 기대한 필드
        self.assertIn("date", msg)             # 실제 받은 필드

    def test_empty_input_returns_empty_not_error(self):
        bars = bars_from_domestic_daily([])
        self.assertEqual(bars["date"], [])
        self.assertEqual(bars["close"], [])

    def test_output_feeds_build_panel(self):
        rows = [row(f"2026{(i // 30) + 1:02d}{(i % 30) + 1:02d}", 100 + i, 102 + i, 98 + i, 101 + i)
                for i in range(300)]
        panel = build_panel(bars_from_domestic_daily(rows))
        self.assertEqual(len(panel["close"]), 300)
        self.assertEqual(len(panel["value"]), 300)
        self.assertEqual(panel["date"][0], "20260101")


class TestCheckDomesticBars(unittest.TestCase):
    def _clean(self, n=300):
        rows = [row(f"2026{(i // 30) + 1:02d}{(i % 30) + 1:02d}",
                    100 + i * 0.1, 101 + i * 0.1, 99 + i * 0.1, 100.5 + i * 0.1)
                for i in range(n)]
        return bars_from_domestic_daily(rows)

    def test_clean_bars_produce_no_warnings(self):
        self.assertEqual(check_domestic_bars(self._clean()), [])

    def test_empty_bars_warn(self):
        out = check_domestic_bars({"close": [], "date": []})
        self.assertEqual(len(out), 1)
        self.assertIn("0건", out[0])

    def test_short_history_warns(self):
        out = check_domestic_bars(self._clean(n=100))
        self.assertTrue(any("250건 미만" in w for w in out))

    def test_unadjusted_split_is_detected(self):
        # 액면분할 5:1 -> 원주가로 받으면 하루 만에 -80%로 보인다.
        rows = [row("20260101", 100, 101, 99, 100), row("20260102", 20, 21, 19, 20)]
        out = check_domestic_bars(bars_from_domestic_daily(rows), min_bars=1)
        hit = [w for w in out if "가격제한폭" in w]
        self.assertEqual(len(hit), 1)
        self.assertIn("FID_ORG_ADJ_PRC", hit[0])
        self.assertIn("20260102", hit[0])

    def test_move_within_price_limit_is_not_flagged(self):
        # 상한가(+29.9%)는 정상이므로 경고하면 안 된다.
        limit = DOMESTIC_PRICE_LIMIT_PCT / 100
        rows = [row("20260101", 100, 101, 99, 100),
                row("20260102", 120, 130, 119, 100 * (1 + limit * 0.99))]
        out = check_domestic_bars(bars_from_domestic_daily(rows), min_bars=1)
        self.assertFalse(any("가격제한폭" in w for w in out))

    def test_broken_high_low_is_detected(self):
        bars = bars_from_domestic_daily([row("20260101", 100, 90, 110, 105)])
        out = check_domestic_bars(bars, min_bars=1)
        self.assertTrue(any("고가·저가" in w for w in out))

    def test_close_outside_range_is_detected(self):
        bars = bars_from_domestic_daily([row("20260101", 100, 110, 95, 999)])
        out = check_domestic_bars(bars, min_bars=1)
        self.assertTrue(any("고가·저가" in w for w in out))

    def test_zero_volume_is_detected(self):
        bars = bars_from_domestic_daily([row("20260101", 100, 110, 95, 105, vol=0, val=0)])
        out = check_domestic_bars(bars, min_bars=1)
        self.assertTrue(any("거래량이 0" in w for w in out))

    def test_out_of_order_dates_are_detected(self):
        bars = self._clean(n=5)
        bars["date"] = list(reversed(bars["date"]))
        out = check_domestic_bars(bars, min_bars=1)
        self.assertTrue(any("오름차순" in w for w in out))

    def test_duplicate_dates_are_detected(self):
        bars = self._clean(n=5)
        bars["date"][1] = bars["date"][0]
        out = check_domestic_bars(bars, min_bars=1)
        self.assertTrue(any("두 번 이상" in w for w in out))


if __name__ == "__main__":
    unittest.main()


class TestBarsFromDomesticIndex(unittest.TestCase):
    def _row(self, date, o, h, l, c):
        return {
            "stck_bsop_date": date,
            "bstp_nmix_oprc": str(o),
            "bstp_nmix_hgpr": str(h),
            "bstp_nmix_lwpr": str(l),
            "bstp_nmix_prpr": str(c),
            "acml_vol": "1000",
        }

    def test_index_fields_are_mapped_and_sorted(self):
        from trading.kis import bars_from_domestic_index
        rows = [
            self._row("20260103", 2510.0, 2520.0, 2500.0, 2515.0),
            self._row("20260102", 2490.0, 2505.0, 2480.0, 2500.0),
        ]
        bars = bars_from_domestic_index(rows)
        self.assertEqual(bars["date"], ["20260102", "20260103"])
        self.assertEqual(bars["close"], [2500.0, 2515.0])
        self.assertEqual(bars["open"], [2490.0, 2510.0])

    def test_stock_fields_rejected_with_message(self):
        from trading.kis import bars_from_domestic_index
        with self.assertRaises(ValueError) as cm:
            bars_from_domestic_index([{"stck_bsop_date": "20260101", "stck_clpr": "100"}])
        self.assertIn("bstp_nmix_prpr", str(cm.exception))

    def test_feeds_attach_index(self):
        from trading.backtest import attach_index, build_panel
        from trading.kis import bars_from_domestic_index
        idx = bars_from_domestic_index(
            [self._row(f"202601{d:02d}", 2500, 2510, 2490, 2500 + d) for d in range(1, 11)]
        )
        stock = {
            "date": idx["date"],
            "open": [100.0] * 10, "high": [101.0] * 10,
            "low": [99.0] * 10, "close": [100.0] * 10,
            "volume": [1.0] * 10, "value": [1.0] * 10,
        }
        panel = attach_index(build_panel(stock), idx)
        self.assertAlmostEqual(panel["rs_line"][0], 100.0 / 2501.0)
