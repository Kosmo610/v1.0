"""swing 모듈 테스트.

되돌림 매매는 "떨어지는 칼날"과 "과매도 반등"이 진입 시점에 구분되지 않는 것이 약점이라,
그걸 막는 장치(확인봉·200일선·손익비)가 실제로 막고 있는지를 항목마다 확인한다.
"""

import unittest

from trading.backtest import run
from trading.swing import (
    bounce_checklist,
    bounce_reward,
    deep_drop_bounce,
    drop_from_high,
    short_swing_config,
    stopped_falling,
)


def panel(n=30, **overrides):
    """지표를 직접 고정한 패널. 워밍업 없이 규칙만 시험하기 위한 것이다."""
    base = {
        "date": [f"d{i:03d}" for i in range(n)],
        "open": [100.0] * n,
        "high": [101.0] * n,
        "low": [99.0] * n,
        "close": [100.0] * n,
        "volume": [1000.0] * n,
        "value": [0.0] * n,
        "atr": [5.0] * n,
        "rsi": [30.0] * n,
        "ema_fast": [115.0] * n,
        "ema_mid": [105.0] * n,
        "ema_slow": [90.0] * n,
    }
    for key, value in overrides.items():
        base[key] = list(value) if isinstance(value, (list, tuple)) else [value] * n
    return base


def bounce_panel(n=30):
    """급락 후 확인봉이 선 자리. i = n-1에서 deep_drop_bounce가 성립한다."""
    p = panel(n)
    p["high"][n - 18] = 120.0          # 최근 20봉 안에 들어오는 고가
    p["open"][n - 1] = 97.0            # 마지막 봉: 양봉 + 전일 종가 위 (확인봉)
    p["high"][n - 1] = 103.0
    p["low"][n - 1] = 96.0
    p["close"][n - 1] = 101.0
    return p


class TestDropFromHigh(unittest.TestCase):
    def test_measures_pct_and_atr(self):
        p = bounce_panel()
        d = drop_from_high(p, 29, lookback=20)
        self.assertAlmostEqual(d["high"], 120.0, places=10)
        self.assertAlmostEqual(d["pct"], 19 / 120, places=10)
        self.assertAlmostEqual(d["atr"], 19 / 5, places=10)

    def test_none_when_window_too_short(self):
        p = bounce_panel()
        self.assertIsNone(drop_from_high(p, 5, lookback=20))

    def test_none_without_atr(self):
        p = bounce_panel()
        p["atr"][29] = None
        self.assertIsNone(drop_from_high(p, 29, lookback=20))

    def test_validation(self):
        with self.assertRaises(ValueError):
            drop_from_high(panel(), 29, lookback=0)


class TestStoppedFalling(unittest.TestCase):
    def setUp(self):
        # 전일: 종가 98, 고가 105 / 당일: 시가 97, 고가 103, 종가 101
        self.p = {
            "open": [100.0, 97.0],
            "high": [105.0, 103.0],
            "low": [95.0, 96.0],
            "close": [98.0, 101.0],
        }

    def test_up_close_passes(self):
        self.assertTrue(stopped_falling(self.p, 1, "up_close"))

    def test_reclaim_prev_high_is_stricter(self):
        """같은 봉이라도 전일 고가(105)를 넘지 못하면 강한 확인은 불성립이다."""
        self.assertFalse(stopped_falling(self.p, 1, "reclaim_prev_high"))

    def test_down_bar_fails(self):
        self.p["close"][1] = 96.0
        self.assertFalse(stopped_falling(self.p, 1, "up_close"))

    def test_up_bar_below_prev_close_fails(self):
        """양봉이어도 전일 종가를 못 넘으면 아직 내려가는 중이다."""
        self.p["open"][1] = 90.0
        self.p["close"][1] = 95.0
        self.assertFalse(stopped_falling(self.p, 1, "up_close"))

    def test_none_mode_always_true(self):
        self.p["close"][1] = 90.0
        self.assertTrue(stopped_falling(self.p, 1, "none"))

    def test_first_bar_cannot_confirm(self):
        self.assertFalse(stopped_falling(self.p, 0, "up_close"))

    def test_unknown_mode_rejected(self):
        with self.assertRaises(ValueError):
            stopped_falling(self.p, 1, "eyeball")


class TestBounceReward(unittest.TestCase):
    def test_r_multiple(self):
        p = panel(close=100.0, ema_fast=110.0, atr=5.0)
        rr = bounce_reward(p, 29, stop_atr_mult=2.0)
        self.assertAlmostEqual(rr["target"], 110.0, places=10)
        self.assertAlmostEqual(rr["risk"], 10.0, places=10)
        self.assertAlmostEqual(rr["reward"], 10.0, places=10)
        self.assertAlmostEqual(rr["r"], 1.0, places=10)

    def test_below_one_r_when_target_close(self):
        p = panel(close=100.0, ema_fast=105.0, atr=5.0)
        self.assertAlmostEqual(bounce_reward(p, 29)["r"], 0.5, places=10)

    def test_none_when_already_above_target(self):
        """20일선이 종가 아래면 '떨어진 뒤 반등'이 아니므로 이 방식으로 목표를 못 잡는다."""
        p = panel(close=120.0, ema_fast=110.0)
        self.assertIsNone(bounce_reward(p, 29))


class TestDeepDropBounce(unittest.TestCase):
    def test_fires_on_valid_setup(self):
        self.assertTrue(deep_drop_bounce(bounce_panel(), 29))

    def test_blocked_when_drop_too_small(self):
        p = bounce_panel()
        p["high"][12] = 105.0  # 낙폭이 ATR 1배 아래로 줄어든다
        self.assertFalse(deep_drop_bounce(p, 29))

    def test_blocked_when_not_oversold(self):
        p = bounce_panel()
        p["rsi"][29] = 55.0
        self.assertFalse(deep_drop_bounce(p, 29))

    def test_blocked_below_long_term_average(self):
        p = bounce_panel()
        p["ema_slow"][29] = 130.0
        self.assertFalse(deep_drop_bounce(p, 29))

    def test_allowed_below_long_term_average_when_asked(self):
        p = bounce_panel()
        p["ema_slow"][29] = 130.0
        self.assertTrue(deep_drop_bounce(p, 29, require_uptrend=False))

    def test_blocked_while_still_falling(self):
        p = bounce_panel()
        p["open"][29] = 103.0
        p["close"][29] = 97.0  # 음봉 + 전일 종가 아래
        self.assertFalse(deep_drop_bounce(p, 29))

    def test_confirm_none_takes_the_falling_bar(self):
        p = bounce_panel()
        p["open"][29] = 103.0
        p["close"][29] = 97.0
        self.assertTrue(deep_drop_bounce(p, 29, confirm="none"))

    def test_validation(self):
        with self.assertRaises(ValueError):
            deep_drop_bounce(bounce_panel(), 29, drop_atr=0)
        with self.assertRaises(ValueError):
            deep_drop_bounce(bounce_panel(), 29, rsi_max=0)


class TestShortSwingConfig(unittest.TestCase):
    def test_commission_is_required(self):
        """수수료를 기본값 0으로 두면 잊고 돌리게 되므로 필수 인자다."""
        with self.assertRaises(TypeError):
            short_swing_config()

    def test_defaults_match_short_horizon(self):
        cfg = short_swing_config(0.001)
        self.assertEqual(cfg.max_hold_bars, 10)
        self.assertIsNone(cfg.trail_atr_mult)
        self.assertAlmostEqual(cfg.round_trip_cost_pct, 0.30, places=10)

    def test_sell_side_fee_enters_round_trip(self):
        cfg = short_swing_config(0.0, sell_tax_pct=0.0001)
        self.assertAlmostEqual(cfg.round_trip_cost_pct, 0.11, places=10)

    def test_negative_commission_rejected(self):
        with self.assertRaises(ValueError):
            short_swing_config(-0.001)


class TestRunIntegration(unittest.TestCase):
    def test_time_exit_respects_ten_day_cap(self):
        """움직임이 없으면 손절·익절 어느 쪽도 안 닿고 10봉에서 시간 청산된다."""
        result = run(panel(40), lambda p, i: i == 5, short_swing_config(0.0))
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(result.trades[0].bars_held, 10)
        self.assertEqual(result.trades[0].exit_reason, "time")

    def test_signal_drives_the_backtester(self):
        p = bounce_panel(40)
        # 마지막 봉의 신호는 체결할 다음 봉이 없으므로, 신호 자리를 하나 앞으로 옮긴다.
        p["high"][22] = 120.0
        p["open"][38], p["high"][38], p["low"][38], p["close"][38] = 97.0, 103.0, 96.0, 101.0
        result = run(p, deep_drop_bounce, short_swing_config(0.0))
        self.assertEqual(result.signal_count, 1)
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(result.trades[0].entry_index, 39)


class TestBounceChecklist(unittest.TestCase):
    def status(self, result, key):
        return next(it.status for it in result.items if it.key == key)

    def test_valid_setup_passes_the_rule_items(self):
        r = bounce_checklist(bounce_panel(), account_equity=100_000,
                             leverage=1, earnings_in_hold=False)
        self.assertEqual(self.status(r, "drop"), "pass")
        self.assertEqual(self.status(r, "confirm"), "pass")
        self.assertEqual(self.status(r, "structure"), "pass")
        self.assertEqual(self.status(r, "reward"), "pass")
        self.assertEqual(self.status(r, "hold_risk"), "pass")
        self.assertEqual(self.status(r, "sizing"), "pass")
        self.assertTrue(r.all_pass)

    def test_unknown_inputs_are_not_treated_as_pass(self):
        """레버리지·실적 일정을 안 주면 '보류'다. 조용히 통과시키지 않는다."""
        r = bounce_checklist(bounce_panel(), account_equity=100_000)
        self.assertEqual(self.status(r, "hold_risk"), "unknown")
        self.assertFalse(r.all_pass)

    def test_earnings_inside_hold_window_blocks(self):
        r = bounce_checklist(bounce_panel(), account_equity=100_000,
                             leverage=1, earnings_in_hold=True)
        self.assertEqual(self.status(r, "hold_risk"), "fail")

    def test_below_long_term_average_fails_structure(self):
        p = bounce_panel()
        p["ema_slow"][29] = 130.0
        r = bounce_checklist(p, account_equity=100_000, leverage=1, earnings_in_hold=False)
        self.assertEqual(self.status(r, "structure"), "fail")

    def test_thin_reward_fails(self):
        p = bounce_panel()
        p["ema_fast"][29] = 105.0  # 20일선까지 4, 손절폭 10 -> 0.4R
        r = bounce_checklist(p, account_equity=100_000, leverage=1, earnings_in_hold=False)
        self.assertEqual(self.status(r, "reward"), "fail")

    def test_still_falling_fails_confirm(self):
        p = bounce_panel()
        p["open"][29], p["close"][29] = 103.0, 97.0
        r = bounce_checklist(p, account_equity=100_000, leverage=1, earnings_in_hold=False)
        self.assertEqual(self.status(r, "confirm"), "fail")

    def test_confirm_off_is_unknown_not_pass(self):
        r = bounce_checklist(bounce_panel(), account_equity=100_000, confirm="none",
                             leverage=1, earnings_in_hold=False)
        self.assertEqual(self.status(r, "confirm"), "unknown")

    def test_leverage_gap_is_measured(self):
        p = bounce_panel()
        p["close"] = [100.0 + (10.0 if i % 2 else 0.0) for i in range(30)]
        p["close"][29] = 101.0
        r = bounce_checklist(p, account_equity=100_000, leverage=3,
                             hold_days=5, earnings_in_hold=False)
        detail = next(it.detail for it in r.items if it.key == "hold_risk")
        self.assertIn("3배", detail)
        self.assertIn("중앙값", detail)

    def test_sizing_reports_order_share_of_turnover(self):
        r = bounce_checklist(bounce_panel(), account_equity=100_000,
                             leverage=1, earnings_in_hold=False)
        detail = next(it.detail for it in r.items if it.key == "sizing")
        self.assertIn("거래대금", detail)
        self.assertEqual(r.sizing["shares"], int(100_000 * 0.01 / 10.0))

    def test_sizing_target_uses_the_config_multiple(self):
        """점검표가 보여주는 익절가는 검증 설정(3xATR)과 같아야 한다."""
        r = bounce_checklist(bounce_panel(), account_equity=100_000,
                             leverage=1, earnings_in_hold=False)
        self.assertAlmostEqual(r.sizing["stop"], 101 - 2 * 5, places=10)
        self.assertAlmostEqual(r.sizing["target"], 101 + 3 * 5, places=10)

    def test_sizing_target_can_be_disabled(self):
        r = bounce_checklist(bounce_panel(), account_equity=100_000, target_atr_mult=None,
                             leverage=1, earnings_in_hold=False)
        self.assertIsNone(r.sizing["target"])

    def test_account_too_small_fails_sizing(self):
        r = bounce_checklist(bounce_panel(), account_equity=500,
                             leverage=1, earnings_in_hold=False)
        self.assertEqual(self.status(r, "sizing"), "fail")

    def test_validation(self):
        with self.assertRaises(ValueError):
            bounce_checklist(bounce_panel(), account_equity=0)
        with self.assertRaises(ValueError):
            bounce_checklist(bounce_panel(), account_equity=100_000, risk_pct=1.5)
        with self.assertRaises(ValueError):
            bounce_checklist(bounce_panel(), account_equity=100_000, hold_days=0)
        with self.assertRaises(ValueError):
            bounce_checklist(bounce_panel(), 99, account_equity=100_000)


if __name__ == "__main__":
    unittest.main()
