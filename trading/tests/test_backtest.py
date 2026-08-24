"""backtest 모듈 테스트.

체결 규칙(미래 참조 금지, 갭, 봉 내 동시 도달, 비용)은 조용히 틀려도 결과가 그럴듯하게
나오는 부분이라 손으로 만든 봉으로 값을 못 박아 검증한다.
"""

import unittest

from trading.backtest import (
    KOREA_SELL_TAX_PCT,
    BacktestConfig,
    MIN_MEANINGFUL_TRADES,
    build_panel,
    format_report,
    random_baseline,
    range_reversal,
    run,
    trend_pullback,
)


def make_bars(rows):
    """(open, high, low, close) 튜플 목록을 패널 입력 형태로 바꾼다."""
    return {
        "date": [f"d{i:03d}" for i in range(len(rows))],
        "open": [r[0] for r in rows],
        "high": [r[1] for r in rows],
        "low": [r[2] for r in rows],
        "close": [r[3] for r in rows],
        "volume": [1000.0] * len(rows),
    }


def flat_panel(rows, atr_value=1.0):
    """지표 워밍업 없이 체결 규칙만 시험하기 위해 ATR을 직접 고정한 패널."""
    panel = build_panel(make_bars(rows))
    panel["atr"] = [atr_value] * len(rows)
    return panel


def signal_at(*indices):
    """지정한 봉에서만 진입 신호를 내는 함수."""
    wanted = set(indices)
    return lambda panel, i: i in wanted


NO_COST = dict(slippage_pct=0.0, commission_per_share=0.0)


class TestBuildPanel(unittest.TestCase):
    def test_all_series_share_length(self):
        rows = [(100 + i, 101 + i, 99 + i, 100.5 + i) for i in range(60)]
        panel = build_panel(make_bars(rows))
        for key, series in panel.items():
            self.assertEqual(len(series), 60, f"{key}의 길이가 어긋난다")

    def test_missing_key_rejected(self):
        with self.assertRaises(ValueError):
            build_panel({"open": [1.0], "high": [1.0], "low": [1.0]})

    def test_length_mismatch_rejected(self):
        with self.assertRaises(ValueError):
            build_panel({"open": [1.0, 2.0], "high": [1.0], "low": [1.0], "close": [1.0]})

    def test_too_short_rejected(self):
        with self.assertRaises(ValueError):
            build_panel({"open": [1.0], "high": [1.0], "low": [1.0], "close": [1.0]})

    def test_date_defaults_when_absent(self):
        rows = [(10.0, 11.0, 9.0, 10.0)] * 5
        bars = make_bars(rows)
        del bars["date"]
        self.assertEqual(len(build_panel(bars)["date"]), 5)


class TestEntryRules(unittest.TestCase):
    def test_entry_uses_next_bar_open(self):
        # 신호 봉(0)의 종가가 아니라 1번 봉 시가에 들어가야 한다.
        rows = [
            (100.0, 100.0, 100.0, 100.0),
            (105.0, 106.0, 104.0, 105.0),   # 여기 시가 105에 체결
            (105.0, 120.0, 105.0, 120.0),
            (120.0, 121.0, 119.0, 120.0),
        ]
        panel = flat_panel(rows)
        cfg = BacktestConfig(target_atr_mult=None, max_hold_bars=2, **NO_COST)
        result = run(panel, signal_at(0), cfg)

        self.assertEqual(len(result.trades), 1)
        t = result.trades[0]
        self.assertEqual(t.entry_index, 1)
        self.assertAlmostEqual(t.entry_price, 105.0)
        self.assertEqual(t.entry_date, "d001")

    def test_signal_on_last_bar_is_not_traded(self):
        # 체결할 다음 봉이 없으므로 신호가 있어도 트레이드가 생기면 안 된다.
        rows = [(100.0, 101.0, 99.0, 100.0)] * 4
        panel = flat_panel(rows)
        result = run(panel, signal_at(3), BacktestConfig(**NO_COST))
        self.assertEqual(len(result.trades), 0)

    def test_no_atr_skips_entry(self):
        rows = [(100.0, 101.0, 99.0, 100.0)] * 5
        panel = build_panel(make_bars(rows))
        panel["atr"] = [None] * 5  # 워밍업 구간을 흉내
        result = run(panel, signal_at(0), BacktestConfig(**NO_COST))
        self.assertEqual(len(result.trades), 0)
        self.assertEqual(result.skipped_no_atr, 1)

    def test_only_one_position_at_a_time(self):
        rows = [(100.0, 101.0, 99.0, 100.0)] * 12
        panel = flat_panel(rows)
        cfg = BacktestConfig(target_atr_mult=None, max_hold_bars=5, **NO_COST)
        result = run(panel, lambda p, i: True, cfg)

        for a, b in zip(result.trades, result.trades[1:]):
            self.assertLessEqual(a.exit_index, b.entry_index)
        self.assertGreater(result.skipped_in_position, 0)


class TestExitRules(unittest.TestCase):
    def test_stop_fills_at_stop_price(self):
        # ATR 1.0, 손절 2배 → 진입 100, 손절 98. 저가가 97.5까지 내려가면 98에 체결.
        rows = [
            (100.0, 100.0, 100.0, 100.0),
            (100.0, 100.5, 99.5, 100.0),
            (100.0, 100.0, 97.5, 98.0),
            (98.0, 99.0, 97.0, 98.0),
        ]
        panel = flat_panel(rows)
        cfg = BacktestConfig(stop_atr_mult=2.0, target_atr_mult=None, max_hold_bars=None, **NO_COST)
        t = run(panel, signal_at(0), cfg).trades[0]

        self.assertEqual(t.exit_reason, "stop")
        self.assertAlmostEqual(t.exit_price, 98.0)
        self.assertAlmostEqual(t.r_multiple, -1.0)

    def test_gap_below_stop_fills_at_open_not_stop(self):
        # 손절선 98인데 95에 열리면 실제 체결은 95다. 여기서 98로 처리하면
        # 하락 갭의 손실이 통째로 사라진다.
        rows = [
            (100.0, 100.0, 100.0, 100.0),
            (100.0, 100.5, 99.5, 100.0),
            (95.0, 96.0, 94.0, 95.0),
        ]
        panel = flat_panel(rows)
        cfg = BacktestConfig(stop_atr_mult=2.0, target_atr_mult=None, max_hold_bars=None, **NO_COST)
        t = run(panel, signal_at(0), cfg).trades[0]

        self.assertEqual(t.exit_reason, "gap_stop")
        self.assertAlmostEqual(t.exit_price, 95.0)
        self.assertLess(t.r_multiple, -1.0)  # 최초 리스크보다 크게 잃는다

    def test_target_fills_at_target_price(self):
        rows = [
            (100.0, 100.0, 100.0, 100.0),
            (100.0, 100.5, 99.5, 100.0),
            (100.0, 104.0, 100.0, 103.5),
        ]
        panel = flat_panel(rows)
        cfg = BacktestConfig(stop_atr_mult=2.0, target_atr_mult=3.0, max_hold_bars=None, **NO_COST)
        t = run(panel, signal_at(0), cfg).trades[0]

        self.assertEqual(t.exit_reason, "target")
        self.assertAlmostEqual(t.exit_price, 103.0)
        self.assertAlmostEqual(t.r_multiple, 1.5)  # +3ATR / 2ATR 리스크

    def test_gap_above_target_fills_at_open(self):
        rows = [
            (100.0, 100.0, 100.0, 100.0),
            (100.0, 100.5, 99.5, 100.0),
            (110.0, 111.0, 109.0, 110.0),
        ]
        panel = flat_panel(rows)
        cfg = BacktestConfig(stop_atr_mult=2.0, target_atr_mult=3.0, max_hold_bars=None, **NO_COST)
        t = run(panel, signal_at(0), cfg).trades[0]

        self.assertEqual(t.exit_reason, "gap_target")
        self.assertAlmostEqual(t.exit_price, 110.0)

    def test_same_bar_stop_and_target_resolves_to_stop(self):
        # 손절 98 / 익절 103을 한 봉이 모두 관통한다. 일봉으로는 순서를 알 수 없으므로
        # 보수적으로 손절 처리하고 그 사실을 기록해야 한다.
        rows = [
            (100.0, 100.0, 100.0, 100.0),
            (100.0, 100.5, 99.5, 100.0),
            (100.0, 105.0, 96.0, 101.0),
        ]
        panel = flat_panel(rows)
        cfg = BacktestConfig(stop_atr_mult=2.0, target_atr_mult=3.0, max_hold_bars=None, **NO_COST)
        result = run(panel, signal_at(0), cfg)
        t = result.trades[0]

        self.assertEqual(t.exit_reason, "stop")
        self.assertTrue(t.ambiguous)
        self.assertEqual(result.ambiguous_exits, 1)
        self.assertAlmostEqual(t.r_multiple, -1.0)

    def test_time_exit_at_close(self):
        rows = [(100.0, 100.5, 99.5, 100.0)] * 8
        panel = flat_panel(rows)
        cfg = BacktestConfig(stop_atr_mult=5.0, target_atr_mult=None, max_hold_bars=3, **NO_COST)
        t = run(panel, signal_at(0), cfg).trades[0]

        self.assertEqual(t.exit_reason, "time")
        self.assertEqual(t.bars_held, 3)
        self.assertAlmostEqual(t.exit_price, 100.0)

    def test_exit_signal_takes_priority_over_time(self):
        rows = [(100.0, 100.5, 99.5, 100.0)] * 8
        panel = flat_panel(rows)
        cfg = BacktestConfig(stop_atr_mult=5.0, target_atr_mult=None, max_hold_bars=6, **NO_COST)
        t = run(panel, signal_at(0), cfg, exit_signal=signal_at(3)).trades[0]

        self.assertEqual(t.exit_reason, "signal")
        self.assertEqual(t.exit_index, 3)

    def test_unclosed_position_marked_at_data_end(self):
        rows = [(100.0, 100.5, 99.5, 100.0)] * 5
        panel = flat_panel(rows)
        cfg = BacktestConfig(stop_atr_mult=5.0, target_atr_mult=None, max_hold_bars=None, **NO_COST)
        result = run(panel, signal_at(0), cfg)

        self.assertEqual(result.trades[0].exit_reason, "data_end")
        self.assertTrue(any("미청산" in w for w in result.warnings()))

    def test_trailing_stop_applies_from_next_bar(self):
        # 3번 봉에서 종가 110까지 올라 추적손절이 108로 올라가고, 4번 봉 저가 107에서
        # 걸린다. 같은 봉 안에서 갱신·체결을 동시에 하면 미래 참조다.
        rows = [
            (100.0, 100.0, 100.0, 100.0),
            (100.0, 100.5, 99.5, 100.0),
            (100.0, 106.0, 99.8, 105.0),
            (105.0, 110.5, 104.0, 110.0),
            (110.0, 110.5, 107.0, 108.5),
        ]
        panel = flat_panel(rows)
        cfg = BacktestConfig(
            stop_atr_mult=5.0, target_atr_mult=None, trail_atr_mult=2.0,
            max_hold_bars=None, **NO_COST,
        )
        t = run(panel, signal_at(0), cfg).trades[0]

        self.assertEqual(t.exit_reason, "trail")
        self.assertEqual(t.exit_index, 4)
        self.assertAlmostEqual(t.exit_price, 108.0)
        self.assertGreater(t.pnl, 0)

    def test_trailing_stop_never_moves_down(self):
        rows = [
            (100.0, 100.0, 100.0, 100.0),
            (100.0, 100.5, 99.5, 100.0),
            (100.0, 112.0, 99.9, 111.0),   # 추적손절 109로 상승
            (111.0, 111.5, 110.0, 110.2),  # 종가가 낮아져도 손절은 109 유지
            (110.0, 110.5, 108.5, 109.0),  # 109에서 체결
        ]
        panel = flat_panel(rows)
        cfg = BacktestConfig(
            stop_atr_mult=5.0, target_atr_mult=None, trail_atr_mult=2.0,
            max_hold_bars=None, **NO_COST,
        )
        t = run(panel, signal_at(0), cfg).trades[0]
        self.assertAlmostEqual(t.exit_price, 109.0)


class TestSizingAndCosts(unittest.TestCase):
    def test_shares_derived_from_risk_budget(self):
        # 자금 10,000 x 1% = 100 리스크, 주당 리스크 2.0 → 50주
        rows = [(100.0, 100.5, 99.5, 100.0)] * 6
        panel = flat_panel(rows)
        cfg = BacktestConfig(
            risk_pct=0.01, stop_atr_mult=2.0, target_atr_mult=None,
            max_hold_bars=3, initial_equity=10_000.0, **NO_COST,
        )
        t = run(panel, signal_at(0), cfg).trades[0]

        self.assertEqual(t.shares, 50)
        self.assertAlmostEqual(t.risk_per_share, 2.0)
        self.assertAlmostEqual(t.stop_price, 98.0)

    def test_trade_skipped_when_budget_below_one_share(self):
        rows = [(100.0, 100.5, 99.5, 100.0)] * 6
        panel = flat_panel(rows, atr_value=50.0)  # 주당 리스크 100
        cfg = BacktestConfig(risk_pct=0.01, initial_equity=1_000.0, **NO_COST)  # 예산 10
        result = run(panel, signal_at(0), cfg)

        self.assertEqual(len(result.trades), 0)
        self.assertEqual(result.skipped_no_size, 1)
        self.assertTrue(any("자금이 부족" in w for w in result.warnings()))

    def test_costs_reduce_pnl(self):
        rows = [
            (100.0, 100.0, 100.0, 100.0),
            (100.0, 100.5, 99.5, 100.0),
            (100.0, 104.0, 100.0, 103.5),
        ]
        base_cfg = dict(stop_atr_mult=2.0, target_atr_mult=3.0, max_hold_bars=None)
        free = run(flat_panel(rows), signal_at(0), BacktestConfig(**base_cfg, **NO_COST)).trades[0]
        costly = run(
            flat_panel(rows),
            signal_at(0),
            BacktestConfig(**base_cfg, slippage_pct=0.001, commission_per_share=0.01),
        ).trades[0]

        self.assertLess(costly.r_multiple, free.r_multiple)
        self.assertGreater(costly.entry_price, free.entry_price)  # 슬리피지만큼 불리하게 체결

    def test_invalid_config_rejected(self):
        with self.assertRaises(ValueError):
            BacktestConfig(risk_pct=0.0)
        with self.assertRaises(ValueError):
            BacktestConfig(risk_pct=1.5)
        with self.assertRaises(ValueError):
            BacktestConfig(stop_atr_mult=0.0)
        with self.assertRaises(ValueError):
            BacktestConfig(max_hold_bars=0)


class TestStats(unittest.TestCase):
    def _mixed_result(self):
        """익절 1건과 손절 1건이 번갈아 나오도록 만든 구간."""
        rows = [
            (100.0, 100.0, 100.0, 100.0),
            (100.0, 100.5, 99.5, 100.0),
            (100.0, 104.0, 100.0, 103.5),   # +1.5R 익절
            (103.0, 103.5, 102.5, 103.0),
            (103.0, 103.5, 100.5, 101.0),   # 손절 (진입 103, 손절 101)
            (101.0, 101.5, 100.5, 101.0),
        ]
        panel = flat_panel(rows)
        cfg = BacktestConfig(stop_atr_mult=2.0, target_atr_mult=3.0, max_hold_bars=None, **NO_COST)
        return run(panel, signal_at(0, 2), cfg)

    def test_win_rate_and_expectancy(self):
        s = self._mixed_result().stats()
        self.assertEqual(s["trades"], 2)
        self.assertEqual(s["wins"], 1)
        self.assertEqual(s["losses"], 1)
        self.assertAlmostEqual(s["win_rate"], 0.5)
        self.assertAlmostEqual(s["avg_win_r"], 1.5, places=4)
        self.assertAlmostEqual(s["avg_loss_r"], -1.0, places=4)
        self.assertAlmostEqual(s["expectancy_r"], 0.25, places=4)
        self.assertAlmostEqual(s["payoff_ratio"], 1.5, places=4)

    def test_equity_curve_matches_pnl(self):
        result = self._mixed_result()
        curve = result.equity_curve()
        self.assertEqual(len(curve), len(result.trades) + 1)
        self.assertAlmostEqual(curve[0], result.config.initial_equity)
        self.assertAlmostEqual(
            curve[-1], result.config.initial_equity + sum(t.pnl for t in result.trades)
        )
        self.assertAlmostEqual(result.final_equity, curve[-1])

    def test_empty_result_stats_are_safe(self):
        rows = [(100.0, 100.5, 99.5, 100.0)] * 5
        result = run(flat_panel(rows), lambda p, i: False, BacktestConfig(**NO_COST))
        s = result.stats()
        self.assertEqual(s["trades"], 0)
        self.assertIsNone(s["win_rate"])
        self.assertEqual(result.equity_curve(), [result.config.initial_equity])
        self.assertTrue(any("0건" in w for w in result.warnings()))

    def test_max_drawdown_and_streak(self):
        # 진입가 100 / 손절 98인데 저가가 매번 94까지 빠지므로 모든 트레이드가 손절이다.
        rows = [(100.0, 100.5, 94.0, 98.0)] * 12
        panel = flat_panel(rows)
        cfg = BacktestConfig(stop_atr_mult=2.0, target_atr_mult=None, max_hold_bars=None, **NO_COST)
        result = run(panel, lambda p, i: True, cfg)
        s = result.stats()

        self.assertGreater(s["max_consecutive_losses"], 1)
        self.assertGreater(s["max_drawdown_pct"], 0.0)
        self.assertLess(s["total_return_pct"], 0.0)

    def test_blocks_split_by_size(self):
        rows = [(100.0, 100.5, 94.0, 98.0)] * 14
        panel = flat_panel(rows)
        cfg = BacktestConfig(stop_atr_mult=2.0, target_atr_mult=None, max_hold_bars=None, **NO_COST)
        result = run(panel, lambda p, i: True, cfg)

        blocks = result.blocks(size=3)
        self.assertEqual(sum(b["trades"] for b in blocks), len(result.trades))
        self.assertEqual(blocks[0]["block"], 1)
        self.assertLessEqual(blocks[0]["trades"], 3)
        with self.assertRaises(ValueError):
            result.blocks(size=0)

    def test_small_sample_warning(self):
        result = self._mixed_result()
        self.assertLess(len(result.trades), MIN_MEANINGFUL_TRADES)
        self.assertTrue(any("표본" in w for w in result.warnings()))

    def test_ambiguous_exit_warning_when_frequent(self):
        # 손절 98과 익절 103을 매 봉이 모두 관통한다.
        rows = [(100.0, 106.0, 94.0, 100.0)] * 12
        panel = flat_panel(rows)
        cfg = BacktestConfig(stop_atr_mult=2.0, target_atr_mult=3.0, max_hold_bars=None, **NO_COST)
        result = run(panel, lambda p, i: True, cfg)

        self.assertGreater(result.ambiguous_exits, 0)
        self.assertTrue(any("순서를 알 수 없어" in w for w in result.warnings()))


class TestBuiltinSetups(unittest.TestCase):
    def _uptrend_panel(self, n=340):
        """20봉 주기로 14봉 상승 + 6봉 눌림. EMA200 워밍업 뒤에 눌림목 신호가 나온다."""
        rows = []
        price = 50.0
        for i in range(n):
            price *= 1.008 if i % 20 < 14 else 0.988
            rows.append((price * 0.999, price * 1.010, price * 0.990, price))
        return build_panel(make_bars(rows))

    def test_trend_pullback_fires_only_in_trend(self):
        panel = self._uptrend_panel()
        fired = [i for i in range(len(panel["close"])) if trend_pullback(panel, i)]
        self.assertTrue(fired, "상승 추세 구간에서 눌림목 신호가 하나도 없다")
        for i in fired:
            self.assertGreaterEqual(panel["adx"][i], 25.0)
            self.assertGreater(panel["ema_mid"][i], panel["ema_slow"][i])

    def test_setups_return_false_during_warmup(self):
        panel = self._uptrend_panel()
        self.assertFalse(trend_pullback(panel, 0))
        self.assertFalse(range_reversal(panel, 0))

    def test_range_reversal_requires_low_adx_and_oversold(self):
        panel = self._uptrend_panel()
        for i in range(len(panel["close"])):
            if range_reversal(panel, i):
                self.assertLess(panel["adx"][i], 20.0)
                self.assertLessEqual(panel["rsi"][i], 30.0)
                self.assertLessEqual(panel["bb_percent_b"][i], 0.05)

    def test_end_to_end_run_on_trend_panel(self):
        panel = self._uptrend_panel()
        result = run(panel, trend_pullback, BacktestConfig())
        self.assertGreater(result.signal_count, 0)
        for t in result.trades:
            self.assertGreater(t.entry_index, 0)
            self.assertGreaterEqual(t.exit_index, t.entry_index)
            self.assertIn(t.exit_reason, {
                "stop", "gap_stop", "target", "gap_target", "trail", "signal", "time", "data_end",
            })


class TestRandomBaseline(unittest.TestCase):
    def _panel_and_result(self):
        rows = [(100.0, 100.0, 100.0, 100.0)]
        for i in range(60):
            up = i % 3 == 0
            rows.append((100.0, 104.0 if up else 100.5, 99.0 if up else 97.0, 103.0 if up else 98.0))
            rows.append((100.0, 100.5, 99.5, 100.0))
        panel = flat_panel(rows)
        panel["close"] = [100.0] * len(rows)
        cfg = BacktestConfig(stop_atr_mult=2.0, target_atr_mult=3.0, max_hold_bars=None, **NO_COST)
        return panel, run(panel, lambda p, i: i % 2 == 0, cfg), cfg

    def test_baseline_is_deterministic_for_same_seed(self):
        panel, result, cfg = self._panel_and_result()
        a = random_baseline(panel, result, cfg, trials=20, seed=7)
        b = random_baseline(panel, result, cfg, trials=20, seed=7)
        self.assertEqual(a, b)

    def test_baseline_reports_percentile(self):
        panel, result, cfg = self._panel_and_result()
        out = random_baseline(panel, result, cfg, trials=20, seed=1)
        self.assertGreater(out["trials"], 0)
        self.assertGreaterEqual(out["percentile"], 0.0)
        self.assertLessEqual(out["percentile"], 100.0)
        self.assertAlmostEqual(out["setup_expectancy_r"], result.stats()["expectancy_r"])

    def test_baseline_handles_empty_result(self):
        rows = [(100.0, 100.5, 99.5, 100.0)] * 5
        panel = flat_panel(rows)
        empty = run(panel, lambda p, i: False, BacktestConfig(**NO_COST))
        out = random_baseline(panel, empty, trials=5)
        self.assertEqual(out["trials"], 0)
        self.assertIsNone(out["percentile"])


class TestReport(unittest.TestCase):
    def test_report_includes_warnings_and_metrics(self):
        rows = [
            (100.0, 100.0, 100.0, 100.0),
            (100.0, 100.5, 99.5, 100.0),
            (100.0, 104.0, 100.0, 103.5),
        ]
        panel = flat_panel(rows)
        cfg = BacktestConfig(stop_atr_mult=2.0, target_atr_mult=3.0, max_hold_bars=None, **NO_COST)
        result = run(panel, signal_at(0), cfg)
        text = format_report(result)

        self.assertIn("규칙 검증 결과", text)
        self.assertIn("승률", text)
        self.assertIn("표본", text)  # 표본 부족 경고
        self.assertIn("과최적화", text)

    def test_report_on_empty_result(self):
        rows = [(100.0, 100.5, 99.5, 100.0)] * 5
        result = run(flat_panel(rows), lambda p, i: False, BacktestConfig(**NO_COST))
        text = format_report(result)
        self.assertIn("0건", text)


if __name__ == "__main__":
    unittest.main()


class TestKoreanCosts(unittest.TestCase):
    """국내주식 비용 모델 — 비율 수수료와 매도세."""

    def _one_trade(self, **cost):
        # 진입 100, 익절 103(ATR 1.0, 손절 2배/익절 3배). 주식 수를 1주로 고정한다.
        rows = [
            (100.0, 100.0, 100.0, 100.0),
            (100.0, 100.5, 99.5, 100.0),
            (100.0, 104.0, 100.0, 103.5),
        ]
        panel = flat_panel(rows)
        cfg = BacktestConfig(
            stop_atr_mult=2.0, target_atr_mult=3.0, max_hold_bars=None,
            risk_pct=0.0002, initial_equity=10_000.0,  # 예산 2원 / 주당 리스크 2원 -> 1주
            slippage_pct=0.0, commission_per_share=0.0, **cost,
        )
        result = run(panel, signal_at(0), cfg)
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(result.trades[0].shares, 1)
        return result.trades[0]

    def test_no_cost_baseline(self):
        t = self._one_trade()
        self.assertAlmostEqual(t.pnl, 3.0)  # 103 - 100

    def test_sell_tax_applies_to_sale_amount_only(self):
        # 매도세 0.2%는 손익이 아니라 매도금액 103에 붙는다 -> 0.206원
        t = self._one_trade(sell_tax_pct=0.002)
        self.assertAlmostEqual(t.pnl, 3.0 - 103.0 * 0.002)

    def test_percent_commission_applies_to_both_sides(self):
        # 매수 100 + 매도 103 = 203에 0.1% -> 0.203원
        t = self._one_trade(commission_pct=0.001)
        self.assertAlmostEqual(t.pnl, 3.0 - 203.0 * 0.001)

    def test_costs_stack(self):
        t = self._one_trade(commission_pct=0.001, sell_tax_pct=0.002)
        self.assertAlmostEqual(t.pnl, 3.0 - 203.0 * 0.001 - 103.0 * 0.002)

    def test_sell_tax_is_paid_on_losing_trades_too(self):
        # 손절로 끝나도 매도세는 나간다. 세금은 이익이 아니라 매도금액에 붙기 때문이다.
        rows = [
            (100.0, 100.0, 100.0, 100.0),
            (100.0, 100.5, 99.5, 100.0),
            (100.0, 100.0, 97.5, 98.0),
        ]
        panel = flat_panel(rows)
        cfg = BacktestConfig(
            stop_atr_mult=2.0, target_atr_mult=None, max_hold_bars=None,
            risk_pct=0.0002, initial_equity=10_000.0,
            slippage_pct=0.0, commission_per_share=0.0, sell_tax_pct=0.002,
        )
        t = run(panel, signal_at(0), cfg).trades[0]
        self.assertEqual(t.exit_reason, "stop")
        self.assertAlmostEqual(t.pnl, -2.0 - 98.0 * 0.002)
        self.assertLess(t.r_multiple, -1.0)  # 최초 리스크보다 더 잃는다

    def test_round_trip_cost_is_reported(self):
        cfg = BacktestConfig(slippage_pct=0.0005, commission_pct=0.0, sell_tax_pct=0.002)
        self.assertAlmostEqual(cfg.round_trip_cost_pct, 0.30)

    def test_negative_cost_rejected(self):
        with self.assertRaises(ValueError):
            BacktestConfig(sell_tax_pct=-0.001)
        with self.assertRaises(ValueError):
            BacktestConfig(commission_pct=-0.001)
        with self.assertRaises(ValueError):
            BacktestConfig(slippage_pct=-0.001)

    def test_korea_preset_constant(self):
        self.assertAlmostEqual(KOREA_SELL_TAX_PCT, 0.0020)
