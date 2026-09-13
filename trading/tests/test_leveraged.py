"""leveraged 모듈 테스트.

배수·양방향 매매는 부호 하나만 틀려도 결과가 그럴듯하게 나오면서 반대 뜻이 된다.
숏의 손절이 위에 있는지, 청산선과 손절선 중 가까운 쪽이 먼저 닿는지, 추적손절이 같은 봉에
적용되지는 않는지 — 전부 손으로 만든 봉으로 값을 못 박아 확인한다.
"""

import unittest

from trading.backtest import build_panel
from trading.leveraged import (
    HEAVY_LOSS_PCT,
    LONG,
    SHORT,
    HIGH_CORRELATION,
    LeverageConfig,
    capital_fraction_for_risk,
    correlation_matrix,
    format_correlation_matrix,
    format_leveraged_report,
    format_risk_profile,
    overnight_gaps,
    return_correlation,
    risk_profile,
    run_leveraged,
    spike_exit,
    trend_bounce_short,
    trend_pullback_long,
)


def make_bars(rows, dates=None):
    return {
        "date": dates or [f"d{i:03d}" for i in range(len(rows))],
        "open": [r[0] for r in rows],
        "high": [r[1] for r in rows],
        "low": [r[2] for r in rows],
        "close": [r[3] for r in rows],
        "volume": [1000.0] * len(rows),
    }


def flat_panel(rows, atr_value=1.0, dates=None):
    """지표 워밍업 없이 체결 규칙만 시험하기 위해 ATR을 직접 고정한 패널."""
    panel = build_panel(make_bars(rows, dates))
    panel["atr"] = [atr_value] * len(rows)
    return panel


def signal_at(*indices):
    wanted = set(indices)
    return lambda panel, i: i in wanted


# 비용을 0으로 두고 체결 규칙만 본다. 비용은 별도 테스트에서 확인한다.
NO_COST = dict(slippage_pct=0.0, commission_pct=0.0, commission_per_share=0.0)


class TestConfig(unittest.TestCase):
    def test_wipeout_move_is_inverse_of_leverage(self):
        self.assertAlmostEqual(LeverageConfig(leverage=5.0).wipeout_move_pct, 20.0)
        self.assertAlmostEqual(LeverageConfig(leverage=2.0).wipeout_move_pct, 50.0)

    def test_liquidation_move_uses_maintenance_ratio(self):
        cfg = LeverageConfig(leverage=5.0, maintenance_margin_ratio=0.5)
        # 개시증거금의 절반이 남으면 잘린다 → 20%의 절반인 10%
        self.assertAlmostEqual(cfg.liquidation_move_pct, 10.0)

    def test_liquidation_defaults_to_full_wipeout(self):
        cfg = LeverageConfig(leverage=5.0)
        self.assertAlmostEqual(cfg.liquidation_move_pct, cfg.wipeout_move_pct)

    def test_account_loss_scales_with_leverage(self):
        cfg = LeverageConfig(leverage=5.0)
        self.assertAlmostEqual(cfg.account_loss_pct(10.0), 50.0)

    def test_rejects_bad_values(self):
        for kwargs in (
            {"leverage": 0},
            {"capital_fraction": 0},
            {"capital_fraction": 1.5},
            {"stop_atr_mult": 0},
            {"maintenance_margin_ratio": 1.0},
            {"financing_apr": -0.01},
        ):
            with self.assertRaises(ValueError, msg=f"{kwargs}를 통과시켰다"):
                LeverageConfig(**kwargs)


class TestSizing(unittest.TestCase):
    def test_shares_come_from_leverage_not_risk(self):
        """배수 고정 사이징: 수량 = 증거금 x 배수 / 가격. 손절폭은 수량에 관여하지 않는다."""
        rows = [(100, 101, 99, 100)] * 5
        panel = flat_panel(rows)
        cfg = LeverageConfig(leverage=5.0, initial_equity=10_000.0,
                             target_atr_mult=None, **NO_COST)
        r = run_leveraged(panel, entry_long=signal_at(0), config=cfg)
        t = r.trades[0]
        self.assertEqual(t.shares, 500)          # 10,000 x 5 / 100
        self.assertAlmostEqual(t.notional, 50_000.0)
        self.assertAlmostEqual(t.margin, 10_000.0)

    def test_account_risk_is_leverage_times_stop_width(self):
        """주가의 2%를 손절폭으로 잡아도 5배면 계좌의 10%가 걸린다."""
        rows = [(100, 101, 99, 100)] * 5
        panel = flat_panel(rows)          # ATR 1.0 = 주가의 1%, 손절 2배 = 2%
        cfg = LeverageConfig(leverage=5.0, stop_atr_mult=2.0, target_atr_mult=None, **NO_COST)
        r = run_leveraged(panel, entry_long=signal_at(0), config=cfg)
        self.assertAlmostEqual(r.trades[0].account_risk_pct, 0.10)

    def test_capital_fraction_reduces_position(self):
        rows = [(100, 101, 99, 100)] * 5
        panel = flat_panel(rows)
        cfg = LeverageConfig(leverage=5.0, capital_fraction=0.5, initial_equity=10_000.0,
                             target_atr_mult=None, **NO_COST)
        t = run_leveraged(panel, entry_long=signal_at(0), config=cfg).trades[0]
        self.assertEqual(t.shares, 250)
        self.assertAlmostEqual(t.account_risk_pct, 0.05)   # 계좌 전체 대비 절반


class TestLongMechanics(unittest.TestCase):
    def test_entry_is_next_bar_open(self):
        rows = [(100, 101, 99, 100), (105, 106, 104, 105), (105, 106, 104, 105)]
        panel = flat_panel(rows)
        cfg = LeverageConfig(target_atr_mult=None, **NO_COST)
        t = run_leveraged(panel, entry_long=signal_at(0), config=cfg).trades[0]
        self.assertEqual(t.entry_index, 1)
        self.assertAlmostEqual(t.entry_price, 105.0)   # 신호 봉 종가(100)가 아니다

    def test_stop_fill_and_r_multiple(self):
        rows = [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 97, 98)]
        panel = flat_panel(rows)
        cfg = LeverageConfig(leverage=5.0, stop_atr_mult=2.0, target_atr_mult=None,
                             initial_equity=10_000.0, **NO_COST)
        r = run_leveraged(panel, entry_long=signal_at(0), config=cfg)
        t = r.trades[0]
        self.assertEqual(t.exit_reason, "stop")
        self.assertAlmostEqual(t.exit_price, 98.0)
        self.assertAlmostEqual(t.pnl, -1000.0)         # 500주 x 2
        self.assertAlmostEqual(t.r_multiple, -1.0)
        self.assertAlmostEqual(r.equity_curve()[-1], 9000.0)


class TestShortMechanics(unittest.TestCase):
    """숏은 부호만 뒤집은 계산이다. 뒤집히는 자리를 전부 확인한다."""

    def test_stop_is_above_and_target_below(self):
        rows = [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 96, 97)]
        panel = flat_panel(rows)
        cfg = LeverageConfig(stop_atr_mult=2.0, target_atr_mult=3.0, **NO_COST)
        t = run_leveraged(panel, entry_short=signal_at(0), config=cfg).trades[0]
        self.assertEqual(t.direction, SHORT)
        self.assertAlmostEqual(t.stop_price, 102.0)     # 진입가 위
        self.assertEqual(t.exit_reason, "target")
        self.assertAlmostEqual(t.exit_price, 97.0)      # 진입가 아래
        self.assertAlmostEqual(t.pnl, 500 * 3.0)
        self.assertAlmostEqual(t.r_multiple, 1.5)

    def test_gap_up_fills_at_open_not_stop(self):
        """숏의 갭 손절은 위로 뚫린다. 손절가가 아니라 그 시가에 체결된다."""
        rows = [(100, 101, 99, 100), (100, 101, 99, 100), (105, 106, 104, 105)]
        panel = flat_panel(rows)
        cfg = LeverageConfig(leverage=5.0, stop_atr_mult=2.0, target_atr_mult=None,
                             initial_equity=10_000.0, **NO_COST)
        t = run_leveraged(panel, entry_short=signal_at(0), config=cfg).trades[0]
        self.assertEqual(t.exit_reason, "gap_stop")
        self.assertAlmostEqual(t.exit_price, 105.0)
        self.assertAlmostEqual(t.pnl, -2500.0)          # 주가 5% 갭 = 계좌 25%
        self.assertFalse(t.liquidated)

    def test_trailing_stop_moves_down_for_short(self):
        rows = [
            (100, 101, 99, 100),
            (100, 101, 94, 95),     # 진입 봉. 종가 95 → 추적손절 96으로 내려간다
            (95, 97, 94, 95),       # 다음 봉 고가 97 → 96에서 청산
        ]
        panel = flat_panel(rows)
        cfg = LeverageConfig(stop_atr_mult=2.0, target_atr_mult=None,
                             trail_atr_mult=1.0, **NO_COST)
        t = run_leveraged(panel, entry_short=signal_at(0), config=cfg).trades[0]
        self.assertEqual(t.exit_reason, "trail")
        self.assertAlmostEqual(t.exit_price, 96.0)
        self.assertGreater(t.pnl, 0)                    # 숏에서 추적손절은 이익 확정이다

    def test_slippage_hurts_both_legs(self):
        """숏은 싸게 팔고 비싸게 되산다. 슬리피지 부호가 반대여야 한다."""
        rows = [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100)]
        panel = flat_panel(rows)
        cfg = LeverageConfig(slippage_pct=0.01, stop_atr_mult=2.0, target_atr_mult=None,
                             max_hold_bars=1, commission_pct=0.0, commission_per_share=0.0)
        t = run_leveraged(panel, entry_short=signal_at(0), config=cfg).trades[0]
        self.assertAlmostEqual(t.entry_price, 99.0)     # 100 x (1 - 1%)
        self.assertLess(t.pnl, 0)                       # 제자리인데도 비용만큼 손실


class TestLiquidation(unittest.TestCase):
    def test_liquidation_binds_when_nearer_than_stop(self):
        """손절폭이 청산선보다 넓으면 손절은 한 번도 쓰이지 않는다."""
        rows = [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 89, 90)]
        panel = flat_panel(rows, atr_value=10.0)        # 손절 2xATR = 20 → 손절가 80
        cfg = LeverageConfig(leverage=5.0, stop_atr_mult=2.0, target_atr_mult=None,
                             maintenance_margin_ratio=0.5, initial_equity=10_000.0, **NO_COST)
        t = run_leveraged(panel, entry_long=signal_at(0), config=cfg).trades[0]
        self.assertAlmostEqual(t.stop_price, 80.0)
        self.assertAlmostEqual(t.liquidation_price, 90.0)
        self.assertEqual(t.exit_reason, "liquidation")
        self.assertTrue(t.liquidated)
        # 청산 손실은 개시증거금의 (1 - 유지비율)이다.
        self.assertAlmostEqual(t.pnl, -5000.0)
        self.assertAlmostEqual(t.account_risk_pct, 0.5)

    def test_stop_binds_when_nearer_than_liquidation(self):
        rows = [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 97, 98)]
        panel = flat_panel(rows)                        # 손절가 98, 청산가 90
        cfg = LeverageConfig(leverage=5.0, stop_atr_mult=2.0, target_atr_mult=None,
                             maintenance_margin_ratio=0.5, **NO_COST)
        t = run_leveraged(panel, entry_long=signal_at(0), config=cfg).trades[0]
        self.assertEqual(t.exit_reason, "stop")
        self.assertFalse(t.liquidated)

    def test_gap_beyond_liquidation_ruins_account(self):
        """5배에서 25% 역방향 갭이면 원금이 사라지고 빚이 남는다."""
        rows = [(100, 101, 99, 100), (100, 101, 99, 100), (125, 126, 124, 125)]
        panel = flat_panel(rows)
        cfg = LeverageConfig(leverage=5.0, stop_atr_mult=2.0, target_atr_mult=None,
                             initial_equity=10_000.0, **NO_COST)
        r = run_leveraged(panel, entry_short=signal_at(0), config=cfg)
        t = r.trades[0]
        self.assertEqual(t.exit_reason, "gap_liquidation")
        self.assertTrue(t.liquidated)
        self.assertAlmostEqual(t.pnl, -12_500.0)
        self.assertEqual(r.liquidations, 1)
        self.assertIsNotNone(r.ruined_at)
        self.assertLess(r.equity_curve()[-1], 0)
        joined = " ".join(r.warnings())
        self.assertIn("빚", joined)

    def test_run_stops_after_ruin(self):
        rows = [(100, 101, 99, 100), (100, 101, 99, 100), (50, 51, 49, 50)] + \
               [(50, 51, 49, 50)] * 5
        panel = flat_panel(rows)
        cfg = LeverageConfig(leverage=5.0, target_atr_mult=None,
                             initial_equity=10_000.0, **NO_COST)
        r = run_leveraged(panel, entry_long=signal_at(0, 3, 4, 5), config=cfg)
        self.assertEqual(len(r.trades), 1)              # 파산 뒤 신호는 체결되지 않는다


class TestAmbiguousAndCosts(unittest.TestCase):
    def test_same_bar_stop_and_target_counts_as_stop(self):
        rows = [(100, 101, 99, 100), (100, 101, 99, 100), (100, 104, 97, 100)]
        panel = flat_panel(rows)
        cfg = LeverageConfig(stop_atr_mult=2.0, target_atr_mult=3.0, **NO_COST)
        r = run_leveraged(panel, entry_long=signal_at(0), config=cfg)
        t = r.trades[0]
        self.assertEqual(t.exit_reason, "stop")
        self.assertTrue(t.ambiguous)
        self.assertEqual(r.ambiguous_exits, 1)

    def test_financing_uses_calendar_days(self):
        """이자는 거래일이 아니라 달력 날수로 붙는다. 주말도 비용이 나간다."""
        dates = ["20260101", "20260102", "20260112"]
        rows = [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100)]
        panel = flat_panel(rows, dates=dates)
        cfg = LeverageConfig(leverage=5.0, initial_equity=10_000.0, target_atr_mult=None,
                             max_hold_bars=2, financing_apr=0.073, **NO_COST)
        t = run_leveraged(panel, entry_long=signal_at(0), config=cfg).trades[0]
        self.assertEqual(t.days_held, 10)               # 0102 → 0112
        self.assertAlmostEqual(t.financing_cost, 50_000 * 0.073 * 10 / 365)
        self.assertAlmostEqual(t.pnl, -t.financing_cost)

    def test_short_pays_borrow_on_top(self):
        dates = ["20260101", "20260102", "20260112"]
        rows = [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100)]
        panel = flat_panel(rows, dates=dates)
        cfg = LeverageConfig(leverage=5.0, target_atr_mult=None, max_hold_bars=2,
                             financing_apr=0.073, short_borrow_apr=0.073, **NO_COST)
        t = run_leveraged(panel, entry_short=signal_at(0), config=cfg).trades[0]
        self.assertAlmostEqual(t.financing_cost, 50_000 * 0.146 * 10 / 365)

    def test_non_date_labels_fall_back_to_bar_count(self):
        rows = [(100, 101, 99, 100)] * 4
        panel = flat_panel(rows)                        # 날짜가 d000 형식
        cfg = LeverageConfig(target_atr_mult=None, max_hold_bars=2,
                             financing_apr=0.073, **NO_COST)
        t = run_leveraged(panel, entry_long=signal_at(0), config=cfg).trades[0]
        self.assertEqual(t.days_held, t.bars_held)


class TestNoLookahead(unittest.TestCase):
    def test_trailing_stop_applies_from_next_bar(self):
        """진입 봉 종가로 올린 손절선을 그 봉의 저가와 비교하면 미래 참조다."""
        rows = [
            (100, 101, 99, 100),
            (100, 111, 99, 110),    # 진입 봉. 저가 99는 갱신된 손절선(109)보다 낮다
            (108, 109, 107, 108),   # 여기서야 손절선 109가 적용된다
        ]
        panel = flat_panel(rows)
        cfg = LeverageConfig(stop_atr_mult=2.0, target_atr_mult=None,
                             trail_atr_mult=1.0, **NO_COST)
        t = run_leveraged(panel, entry_long=signal_at(0), config=cfg).trades[0]
        self.assertEqual(t.exit_index, 2)               # 진입 봉에서 잘리지 않았다
        self.assertAlmostEqual(t.exit_price, 108.0)     # 갭이라 손절가 109가 아닌 시가
        self.assertGreater(t.pnl, 0)

    def test_last_bar_signal_is_not_filled(self):
        rows = [(100, 101, 99, 100)] * 3
        panel = flat_panel(rows)
        r = run_leveraged(panel, entry_long=signal_at(2),
                          config=LeverageConfig(target_atr_mult=None, **NO_COST))
        self.assertEqual(len(r.trades), 0)


class TestSignals(unittest.TestCase):
    def _panel(self, adx, ef, em, es, close):
        return {
            "date": ["d0"], "open": [close], "high": [close], "low": [close],
            "close": [close], "adx": [adx], "ema_fast": [ef], "ema_mid": [em],
            "ema_slow": [es], "atr": [1.0],
        }

    def test_long_pullback_needs_uptrend_and_dip(self):
        p = self._panel(30, 105, 100, 95, 103)          # 정배열, 단기선 아래, 중기선 위
        self.assertTrue(trend_pullback_long(p, 0))
        self.assertFalse(trend_bounce_short(p, 0))

    def test_short_bounce_is_the_mirror(self):
        p = self._panel(30, 95, 100, 105, 97)           # 역배열, 단기선 위, 중기선 아래
        self.assertTrue(trend_bounce_short(p, 0))
        self.assertFalse(trend_pullback_long(p, 0))

    def test_no_trend_blocks_both(self):
        self.assertFalse(trend_pullback_long(self._panel(10, 105, 100, 95, 103), 0))
        self.assertFalse(trend_bounce_short(self._panel(10, 95, 100, 105, 97), 0))

    def test_warmup_none_blocks_both(self):
        p = self._panel(None, 105, 100, 95, 103)
        self.assertFalse(trend_pullback_long(p, 0))
        self.assertFalse(trend_bounce_short(p, 0))

    def test_spike_exit_is_direction_aware(self):
        up = self._panel(30, 100, 100, 100, 102)        # 단기선보다 2 x ATR 위
        exit_fn = spike_exit(1.5)
        self.assertTrue(exit_fn(up, 0, LONG))
        self.assertFalse(exit_fn(up, 0, SHORT))
        down = self._panel(30, 100, 100, 100, 98)
        self.assertTrue(exit_fn(down, 0, SHORT))
        self.assertFalse(exit_fn(down, 0, LONG))

    def test_spike_exit_closes_position(self):
        rows = [(100, 101, 99, 100), (100, 101, 99, 100), (100, 104, 99, 103.5)]
        panel = flat_panel(rows)
        panel["ema_fast"] = [100.0] * 3
        cfg = LeverageConfig(target_atr_mult=None, **NO_COST)
        t = run_leveraged(panel, entry_long=signal_at(0), config=cfg,
                          exit_signal=spike_exit(1.5)).trades[0]
        self.assertEqual(t.exit_reason, "signal")
        self.assertAlmostEqual(t.exit_price, 103.5)     # 판단도 체결도 그 봉 종가


class TestBothDirections(unittest.TestCase):
    def test_conflicting_signals_are_skipped(self):
        rows = [(100, 101, 99, 100)] * 4
        panel = flat_panel(rows)
        r = run_leveraged(panel, entry_long=signal_at(0), entry_short=signal_at(0),
                          config=LeverageConfig(target_atr_mult=None, **NO_COST))
        self.assertEqual(len(r.trades), 0)
        self.assertEqual(r.skipped_conflict, 1)

    def test_direction_stats_split(self):
        rows = [(100, 101, 99, 100)] * 3 + [(100, 101, 99, 100)] * 3
        panel = flat_panel(rows)
        cfg = LeverageConfig(target_atr_mult=None, max_hold_bars=1, **NO_COST)
        r = run_leveraged(panel, entry_long=signal_at(0), entry_short=signal_at(3), config=cfg)
        self.assertEqual(r.long_trades, 1)
        self.assertEqual(r.short_trades, 1)
        self.assertEqual(r.direction_stats()[LONG]["trades"], 1)
        self.assertEqual(r.direction_stats()[SHORT]["trades"], 1)

    def test_requires_at_least_one_entry(self):
        panel = flat_panel([(100, 101, 99, 100)] * 3)
        with self.assertRaises(ValueError):
            run_leveraged(panel)


class TestRiskProfile(unittest.TestCase):
    def test_overnight_gaps(self):
        rows = [(100, 101, 99, 100), (90, 91, 89, 90), (99, 100, 98, 99)]
        panel = flat_panel(rows)
        gaps = overnight_gaps(panel)
        self.assertEqual(len(gaps), 2)
        self.assertAlmostEqual(gaps[0][1], -0.10)       # 종가 100 → 시가 90
        self.assertAlmostEqual(gaps[1][1], 0.10)        # 종가 90 → 시가 99

    def test_daily_swing_multiplies_by_leverage(self):
        rows = [(100, 101, 99, 100)] * 5
        panel = flat_panel(rows, atr_value=5.0)         # 주가의 5%
        p = risk_profile(panel, LeverageConfig(leverage=5.0, stop_atr_mult=2.0))
        self.assertAlmostEqual(p["atr_pct"], 0.05)
        self.assertAlmostEqual(p["daily_account_swing_pct"], 25.0)
        self.assertAlmostEqual(p["stop_move_pct"], 10.0)
        self.assertAlmostEqual(p["account_loss_at_stop_pct"], 50.0)

    def test_capital_fraction_is_reflected_in_account_numbers(self):
        """증거금으로 계좌의 절반만 넣으면 계좌가 받는 충격도 절반이어야 한다."""
        rows = [(100, 101, 99, 100)] * 5
        panel = flat_panel(rows, atr_value=3.0)
        full = risk_profile(panel, LeverageConfig(leverage=3.0, stop_atr_mult=2.0))
        half = risk_profile(panel, LeverageConfig(leverage=3.0, stop_atr_mult=2.0,
                                                  capital_fraction=0.5))
        self.assertAlmostEqual(full["daily_account_swing_pct"], 9.0)
        self.assertAlmostEqual(half["daily_account_swing_pct"], 4.5)
        self.assertAlmostEqual(half["account_loss_at_stop_pct"],
                               full["account_loss_at_stop_pct"] / 2)

    def test_report_uses_the_actual_leverage(self):
        rows = [(100, 101, 99, 100)] * 5
        panel = flat_panel(rows, atr_value=3.0)
        text = format_risk_profile(risk_profile(panel, LeverageConfig(leverage=3.0)))
        self.assertIn("3배", text)
        self.assertNotIn("5배", text)

    def test_flags_stop_wider_than_liquidation(self):
        rows = [(100, 101, 99, 100)] * 5
        panel = flat_panel(rows, atr_value=5.0)         # 손절폭 10% > 청산선 10%가 되도록
        cfg = LeverageConfig(leverage=5.0, stop_atr_mult=3.0, maintenance_margin_ratio=0.5)
        p = risk_profile(panel, cfg)                    # 손절 15% vs 청산 10%
        self.assertTrue(p["stop_beyond_liquidation"])
        self.assertIn("손절", format_risk_profile(p))

    def test_counts_gaps_that_would_have_wiped_the_account(self):
        rows = [(100, 101, 99, 100), (75, 76, 74, 75), (100, 101, 99, 100)]
        panel = flat_panel(rows)
        p = risk_profile(panel, LeverageConfig(leverage=5.0))   # 전액 소진 = 20%
        self.assertEqual(len(p["down_gaps_over_wipeout"]), 1)   # -25% 갭
        self.assertEqual(len(p["up_gaps_over_wipeout"]), 1)     # +33% 갭
        self.assertAlmostEqual(p["worst_down_gap"][1], -0.25)


class TestCorrelation(unittest.TestCase):
    """'나눠 담았으니 분산'이 성립하는지는 가정이 아니라 계산으로 확인한다."""

    def _panel_from_closes(self, closes, dates=None):
        rows = [(c, c * 1.01, c * 0.99, c) for c in closes]
        return flat_panel(rows, dates=dates)

    def _dates(self, n, start=1):
        return [f"2026{(i // 28) + 1:02d}{(i % 28) + 1:02d}" for i in range(start, start + n)]

    def test_identical_moves_give_one(self):
        closes = [100 * (1.01 if i % 3 else 0.99) ** i for i in range(80)]
        a = self._panel_from_closes(closes, self._dates(80))
        b = self._panel_from_closes([c * 3 for c in closes], self._dates(80))
        self.assertAlmostEqual(return_correlation(a, b), 1.0, places=6)

    def test_opposite_moves_give_minus_one(self):
        ups = [1.02 if i % 2 else 0.98 for i in range(80)]
        ca, cb = [100.0], [100.0]
        for u in ups:
            ca.append(ca[-1] * u)
            cb.append(cb[-1] * (2 - u))
        a = self._panel_from_closes(ca, self._dates(81))
        b = self._panel_from_closes(cb, self._dates(81))
        r = return_correlation(a, b)
        self.assertLess(r, -0.99)

    def test_too_few_common_days_returns_none(self):
        a = self._panel_from_closes([100 + i for i in range(70)], self._dates(70))
        b = self._panel_from_closes([100 + i for i in range(70)], self._dates(70, start=200))
        self.assertIsNone(return_correlation(a, b))   # 겹치는 날이 없다

    def test_aligns_by_date_not_position(self):
        """시작일이 다르면 순번으로 맞출 수 없다. 날짜로 맞춰야 같은 날끼리 비교된다."""
        dates = self._dates(80)
        closes = [100.0]
        for i in range(79):
            closes.append(closes[-1] * (1.02 if i % 5 in (0, 2) else 0.985))
        a = self._panel_from_closes(closes, dates)
        # b는 같은 종목을 하루 늦게부터 받은 자료다. 순번으로 zip하면 한 칸씩 밀린다.
        b = self._panel_from_closes([c * 2 for c in closes[1:]], dates[1:])
        self.assertAlmostEqual(return_correlation(a, b, min_days=60), 1.0, places=6)

    def test_flat_series_has_no_correlation(self):
        a = self._panel_from_closes([100.0] * 80, self._dates(80))
        b = self._panel_from_closes([100.0] * 80, self._dates(80))
        self.assertIsNone(return_correlation(a, b))

    def test_matrix_and_report(self):
        closes = [100 * (1.01 if i % 3 else 0.99) ** i for i in range(80)]
        panels = {
            "MU": self._panel_from_closes(closes, self._dates(80)),
            "AMD": self._panel_from_closes([c * 2 for c in closes], self._dates(80)),
        }
        m = correlation_matrix(panels)
        self.assertEqual(list(m), [("AMD", "MU")])       # 한 쌍만, 이름 순
        self.assertGreaterEqual(m[("AMD", "MU")], HIGH_CORRELATION)
        text = format_correlation_matrix(panels)
        self.assertIn("분산이 아니라", text)


class TestCapitalFraction(unittest.TestCase):
    def test_fraction_makes_target_risk_come_true(self):
        """계산한 비율로 실제 검증을 돌리면 손절 한 번의 크기가 목표와 맞아야 한다."""
        frac = capital_fraction_for_risk(2.0, stop_move_pct=10.0, leverage=5.0)
        self.assertAlmostEqual(frac, 0.04)
        rows = [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 89, 90)]
        panel = flat_panel(rows, atr_value=5.0)         # 손절 2xATR = 주가의 10%
        cfg = LeverageConfig(leverage=5.0, stop_atr_mult=2.0, target_atr_mult=None,
                             capital_fraction=frac, initial_equity=100_000.0, **NO_COST)
        t = run_leveraged(panel, entry_long=signal_at(0), config=cfg).trades[0]
        self.assertAlmostEqual(t.account_risk_pct, 0.02, places=3)

    def test_impossible_target_returns_over_one(self):
        self.assertGreater(capital_fraction_for_risk(50.0, 5.0, 5.0), 1.0)

    def test_rejects_bad_inputs(self):
        with self.assertRaises(ValueError):
            capital_fraction_for_risk(2.0, 0.0, 5.0)
        with self.assertRaises(ValueError):
            capital_fraction_for_risk(0.0, 10.0, 5.0)


class TestReport(unittest.TestCase):
    def test_report_mentions_leverage_and_warnings(self):
        rows = [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 97, 98)]
        panel = flat_panel(rows)
        cfg = LeverageConfig(leverage=5.0, target_atr_mult=None, **NO_COST)
        r = run_leveraged(panel, entry_long=signal_at(0), config=cfg)
        text = format_leveraged_report(r)
        self.assertIn("5배", text)
        self.assertIn("경고", text)
        self.assertIn("보유비용", text)

    def test_warns_when_single_loss_is_heavy(self):
        rows = [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 80, 85)]
        panel = flat_panel(rows, atr_value=5.0)         # 손절폭 10% x 5배 = 계좌 50%
        cfg = LeverageConfig(leverage=5.0, target_atr_mult=None, **NO_COST)
        r = run_leveraged(panel, entry_long=signal_at(0), config=cfg)
        self.assertGreaterEqual(r.account_risk_stats()["max"], HEAVY_LOSS_PCT)
        self.assertTrue(any("연속 손실" in w for w in r.warnings()))

    def test_warns_when_positive_expectancy_still_loses_money(self):
        """기대값이 양수인데 계좌가 줄어드는 경우 — 배수 매매에서만 생기는 함정이다."""
        rows = [
            (100, 101, 99, 100),
            (100, 101, 89, 92),     # 1번: 진입 100 → 손절 90. 주가 -10%가 계좌 -50%다
            (92, 93, 91, 92),
            (90, 106, 89, 105),     # 2번: 진입 90 → 익절 105. +1.5R인데 계좌는 본전 아래
            (105, 106, 104, 105),
        ]
        panel = flat_panel(rows, atr_value=5.0)
        cfg = LeverageConfig(leverage=5.0, stop_atr_mult=2.0, target_atr_mult=3.0,
                             initial_equity=10_000.0, **NO_COST)
        r = run_leveraged(panel, entry_long=signal_at(0, 2), config=cfg)
        stats = r.stats()
        self.assertEqual(len(r.trades), 2)
        self.assertAlmostEqual(stats["expectancy_r"], 0.25)
        self.assertGreater(stats["expectancy_r"], 0)
        self.assertLess(stats["total_return_pct"], 0)
        self.assertTrue(any("복리가 거꾸로" in w for w in r.warnings()), r.warnings())

    def test_warns_about_optimistic_assumptions(self):
        rows = [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 97, 98)]
        panel = flat_panel(rows)
        r = run_leveraged(panel, entry_long=signal_at(0),
                          config=LeverageConfig(target_atr_mult=None, **NO_COST))
        joined = " ".join(r.warnings())
        self.assertIn("유지증거금", joined)
        self.assertIn("보유비용", joined)


if __name__ == "__main__":
    unittest.main()
