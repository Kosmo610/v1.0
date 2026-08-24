"""batch 모듈 테스트 — 여러 종목 일괄 검증.

유동성 조건의 시점 판단, 하한가 접촉 감지, 합산 통계는 틀려도 그럴듯한 숫자가 나오는
부분이라 손으로 만든 봉으로 값을 못 박는다.
"""

import unittest
from datetime import datetime, timedelta

from trading.backtest import BacktestConfig
from trading.batch import (
    StockResult,
    format_batch_report,
    limit_down_touches,
    pooled_random_baseline,
    pooled_stats,
    run_batch,
    with_min_value,
)


def make_bars(rows, start="20240102", values=None):
    """(open, high, low, close) 목록 -> bars. 날짜는 실제 형식(YYYYMMDD)으로 만든다."""
    d0 = datetime.strptime(start, "%Y%m%d")
    dates = [(d0 + timedelta(days=i)).strftime("%Y%m%d") for i in range(len(rows))]
    return {
        "date": dates,
        "open": [float(r[0]) for r in rows],
        "high": [float(r[1]) for r in rows],
        "low": [float(r[2]) for r in rows],
        "close": [float(r[3]) for r in rows],
        "volume": [1000.0] * len(rows),
        "value": list(values) if values is not None else [1e10] * len(rows),
    }


def flat_rows(n, price=100.0, span=0.5):
    return [(price, price + span, price - span, price)] * n


def signal_at(*indices):
    wanted = set(indices)
    return lambda panel, i: i in wanted


NO_COST = dict(slippage_pct=0.0, commission_per_share=0.0)


class TestWithMinValue(unittest.TestCase):
    def _panel(self, values):
        from trading.backtest import build_panel
        return build_panel(make_bars(flat_rows(len(values)), values=values))

    def test_blocks_when_recent_value_below_threshold(self):
        panel = self._panel([1e8] * 30)  # 평균 1억 < 문턱 10억
        entry = with_min_value(lambda p, i: True, min_value=1e9, window=20)
        self.assertFalse(entry(panel, 25))

    def test_passes_when_liquid(self):
        panel = self._panel([2e9] * 30)
        entry = with_min_value(lambda p, i: True, min_value=1e9, window=20)
        self.assertTrue(entry(panel, 25))

    def test_point_in_time_not_global(self):
        # 앞 20일은 저유동성, 뒤 20일은 고유동성. 같은 종목이라도 시점따라 갈려야 한다.
        panel = self._panel([1e8] * 20 + [5e9] * 20)
        entry = with_min_value(lambda p, i: True, min_value=1e9, window=20)
        self.assertFalse(entry(panel, 19))   # 그 시점 평균 1억
        self.assertTrue(entry(panel, 39))    # 그 시점 평균 50억

    def test_warmup_blocked(self):
        panel = self._panel([5e9] * 30)
        entry = with_min_value(lambda p, i: True, min_value=1e9, window=20)
        self.assertFalse(entry(panel, 5))   # 20일치가 아직 없다

    def test_invalid_args_rejected(self):
        with self.assertRaises(ValueError):
            with_min_value(lambda p, i: True, min_value=-1)
        with self.assertRaises(ValueError):
            with_min_value(lambda p, i: True, min_value=0, window=0)


class TestLimitDownTouches(unittest.TestCase):
    def test_detects_limit_down_low(self):
        rows = [(100, 101, 99, 100), (95, 96, 70.0, 75)]  # 저가 -30%
        touches = limit_down_touches(make_bars(rows))
        self.assertEqual(len(touches), 1)

    def test_tolerance_catches_near_limit(self):
        rows = [(100, 101, 99, 100), (95, 96, 70.4, 75)]  # -29.6% (허용오차 안)
        self.assertEqual(len(limit_down_touches(make_bars(rows))), 1)

    def test_normal_down_day_not_flagged(self):
        rows = [(100, 101, 99, 100), (95, 96, 85.0, 90)]  # -15%
        self.assertEqual(limit_down_touches(make_bars(rows)), [])

    def test_first_bar_never_flagged(self):
        rows = [(100, 101, 50, 60)]  # 전일 종가가 없다
        self.assertEqual(limit_down_touches(make_bars(rows)), [])


class TestRunBatch(unittest.TestCase):
    def _crash_stock(self):
        """진입 후 하한가 급락으로 손절되는 종목."""
        rows = flat_rows(16) + [
            (100.0, 100.5, 99.5, 100.0),   # 16: 신호 봉
            (100.0, 100.5, 99.5, 100.0),   # 17: 진입 (시가 100)
            (72.0, 73.0, 69.5, 70.0),      # 18: 하한가 접촉 (-30.5% 저가), 갭 손절
            (70.0, 71.0, 69.0, 70.0),
        ]
        return make_bars(rows)

    def _quiet_stock(self):
        rows = flat_rows(20) + [
            (100.0, 100.5, 99.5, 100.0),
            (100.0, 104.5, 99.9, 104.0),   # 위로 움직여 익절 여지
            (104.0, 105.0, 103.0, 104.0),
        ]
        return make_bars(rows)

    def _cfg(self):
        return BacktestConfig(stop_atr_mult=2.0, target_atr_mult=3.0,
                              max_hold_bars=None, **NO_COST)

    def test_runs_every_stock_and_flags_limit_down_stop(self):
        results = run_batch(
            {"CRASH": self._crash_stock(), "QUIET": self._quiet_stock()},
            entry=signal_at(16), config=self._cfg(),
        )
        by = {sr.code: sr for sr in results}
        self.assertEqual(len(results), 2)
        crash = by["CRASH"]
        self.assertEqual(len(crash.trades), 1)
        self.assertIn(crash.trades[0].exit_reason, ("stop", "gap_stop"))
        self.assertEqual(crash.limit_down_days, 1)
        self.assertEqual(crash.stops_near_limit_down, 1)
        self.assertEqual(by["QUIET"].stops_near_limit_down, 0)

    def test_stock_without_value_is_excluded_when_filter_requested(self):
        bars = self._quiet_stock()
        bars["value"] = [0.0] * len(bars["close"])
        results = run_batch({"NOVAL": bars}, entry=signal_at(16),
                            config=self._cfg(), min_value=1e9)
        self.assertIsNone(results[0].result)
        self.assertTrue(any("유동성 조건" in w for w in results[0].warnings))

    def test_min_value_zero_keeps_stock_without_value(self):
        bars = self._quiet_stock()
        bars["value"] = [0.0] * len(bars["close"])
        results = run_batch({"NOVAL": bars}, entry=signal_at(16), config=self._cfg())
        self.assertIsNotNone(results[0].result)

    def test_too_short_stock_marked_untestable(self):
        bars = make_bars(flat_rows(1))
        results = run_batch({"SHORT": bars}, entry=signal_at(0), config=self._cfg())
        self.assertIsNone(results[0].result)
        self.assertTrue(any("검증 불가" in w for w in results[0].warnings))

    def test_check_bars_warnings_flow_through(self):
        results = run_batch(
            {"Q": self._quiet_stock()}, entry=signal_at(16), config=self._cfg(),
            check_bars=lambda bars: ["임의 경고"],
        )
        self.assertIn("임의 경고", results[0].warnings)
        self.assertIsNotNone(results[0].result)  # 경고가 있어도 검증은 진행


class TestPooledStats(unittest.TestCase):
    def _results(self):
        crash = make_bars(
            flat_rows(16) + [
                (100.0, 100.5, 99.5, 100.0),
                (100.0, 100.5, 99.5, 100.0),
                (72.0, 73.0, 69.5, 70.0),
                (70.0, 71.0, 69.0, 70.0),
            ]
        )
        quiet = make_bars(
            flat_rows(20) + [
                (100.0, 100.5, 99.5, 100.0),
                (100.0, 104.5, 99.9, 104.0),
                (104.0, 105.0, 103.0, 104.0),
            ],
            start="20240601",
        )
        cfg = BacktestConfig(stop_atr_mult=2.0, target_atr_mult=3.0,
                             max_hold_bars=None, **NO_COST)
        return run_batch({"A": crash, "B": quiet},
                         entry=signal_at(16 if True else 0), config=cfg), cfg

    def test_totals_match_per_stock_sums(self):
        results, _ = self._results()
        pooled = pooled_stats(results)
        self.assertEqual(pooled["trades"], sum(len(sr.trades) for sr in results))
        self.assertEqual(pooled["stocks"], 2)
        self.assertEqual(pooled["stops_near_limit_down"],
                         sum(sr.stops_near_limit_down for sr in results))

    def test_expectancy_pools_r_multiples(self):
        results, _ = self._results()
        pooled = pooled_stats(results)
        rs = [t.r_multiple for sr in results for t in sr.trades]
        self.assertAlmostEqual(pooled["expectancy_r"], sum(rs) / len(rs))

    def test_trades_per_year_from_real_dates(self):
        results, _ = self._results()
        pooled = pooled_stats(results)
        self.assertIsNotNone(pooled["trades_per_year"])
        self.assertGreater(pooled["trades_per_year"], 0)

    def test_empty_results_safe(self):
        pooled = pooled_stats([StockResult(code="X", result=None)])
        self.assertEqual(pooled["trades"], 0)
        self.assertIsNone(pooled["win_rate"])


class TestPooledBaseline(unittest.TestCase):
    def _setup(self):
        # 신호가 여럿 나오도록 반복 패턴을 길게 만든다.
        rows = []
        for k in range(25):
            rows += [(100.0, 100.5, 99.5, 100.0),
                     (100.0, 104.5 if k % 2 else 100.5, 99.0, 103.0 if k % 2 else 99.5)]
        bars = {"A": make_bars(rows), "B": make_bars(rows, start="20240601")}
        cfg = BacktestConfig(stop_atr_mult=2.0, target_atr_mult=3.0,
                             max_hold_bars=5, **NO_COST)
        entry = lambda p, i: i % 2 == 0 and i >= 14
        results = run_batch(bars, entry=entry, config=cfg)
        return bars, results, cfg

    def test_deterministic_for_same_seed(self):
        bars, results, cfg = self._setup()
        a = pooled_random_baseline(bars, results, cfg, trials=10, seed=7)
        b = pooled_random_baseline(bars, results, cfg, trials=10, seed=7)
        self.assertEqual(a, b)

    def test_percentile_within_bounds(self):
        bars, results, cfg = self._setup()
        out = pooled_random_baseline(bars, results, cfg, trials=10, seed=1)
        self.assertGreater(out["trials"], 0)
        self.assertGreaterEqual(out["percentile"], 0.0)
        self.assertLessEqual(out["percentile"], 100.0)

    def test_empty_batch_safe(self):
        out = pooled_random_baseline({}, [], trials=5)
        self.assertEqual(out["trials"], 0)
        self.assertIsNone(out["percentile"])


class TestBatchReport(unittest.TestCase):
    def test_report_contains_bias_warning_and_table(self):
        rows = flat_rows(20) + [
            (100.0, 100.5, 99.5, 100.0),
            (100.0, 104.5, 99.9, 104.0),
            (104.0, 105.0, 103.0, 104.0),
        ]
        cfg = BacktestConfig(stop_atr_mult=2.0, target_atr_mult=3.0,
                             max_hold_bars=None, **NO_COST)
        results = run_batch({"005930": make_bars(rows)}, entry=signal_at(20), config=cfg)
        text = format_batch_report(results, config=cfg)

        self.assertIn("선택 편향", text)
        self.assertIn("005930", text)
        self.assertIn("하한가", text)
        self.assertIn("과최적화", text)
        self.assertIn("왕복", text)

    def test_untestable_stock_shown_with_reason(self):
        results = [StockResult(code="BAD", result=None, warnings=["검증 불가: 이유"])]
        text = format_batch_report(results)
        self.assertIn("BAD", text)
        self.assertIn("검증 불가", text)


if __name__ == "__main__":
    unittest.main()
