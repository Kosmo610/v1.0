"""장중 첫 눌림·돌파 테스트.

되돌림 비율과 손절·목표가 뒤집히지 않는지, 그리고 '아직 파동 진행중'을 눌림으로
취급하지 않는지를 못 박는다.
"""

import unittest

from trading.kr_intraday import (
    FIB,
    Level,
    breakout_levels,
    breakout_plan,
    closing_strength,
    first_pullback,
    first_wave,
    format_breakout,
    format_pullback,
    session_vwap,
    volume_confirm,
)


def minute_bars(rows, start_min=9 * 60, date="20260311", values=None):
    """rows = [(open, high, low, close, volume), ...] — 1분 간격."""
    times = []
    for i in range(len(rows)):
        m = start_min + i
        times.append(f"{m // 60:02d}{m % 60:02d}00")
    bars = {
        "date": [date] * len(rows),
        "time": times,
        "open": [float(r[0]) for r in rows],
        "high": [float(r[1]) for r in rows],
        "low": [float(r[2]) for r in rows],
        "close": [float(r[3]) for r in rows],
        "volume": [float(r[4]) for r in rows],
    }
    if values is not None:
        bars["value"] = list(values)
    return bars


def rally_then_pullback(pullback_to=None, extra_bars=6):
    """100에서 110까지 오른 뒤 되돌리는 분봉. pullback_to는 되돌림 저가."""
    rows = [(100, 100.5, 99.5, 100, 500)]
    price = 100.0
    for _ in range(10):                       # 10봉 동안 100 → 110
        nxt = price + 1.0
        rows.append((price, nxt, price - 0.1, nxt, 2000))
        price = nxt
    if pullback_to is not None:
        step = (price - pullback_to) / extra_bars
        for i in range(extra_bars):
            nxt = price - step
            rows.append((price, price, nxt, nxt, 400))   # 되돌림 봉은 신고가를 만들지 않는다
            price = nxt
    return minute_bars(rows)


class TestFirstWave(unittest.TestCase):
    def test_finds_wave_and_confirms_on_retrace(self):
        w = first_wave(rally_then_pullback(pullback_to=105.0))
        self.assertIsNotNone(w)
        self.assertTrue(w.confirmed)
        self.assertAlmostEqual(w.high_price, 110.0, places=6)
        self.assertAlmostEqual(w.start_price, 99.5, places=6)
        self.assertGreater(w.gain_pct, 3.0)

    def test_unconfirmed_while_still_rising(self):
        w = first_wave(rally_then_pullback(pullback_to=None))
        self.assertIsNotNone(w)
        self.assertFalse(w.confirmed)

    def test_no_wave_when_only_falling(self):
        rows = [(100 - i, 100 - i + 0.2, 99 - i, 99.5 - i, 300) for i in range(15)]
        self.assertIsNone(first_wave(minute_bars(rows)))

    def test_min_gain_filters_small_moves(self):
        bars = rally_then_pullback(pullback_to=105.0)
        self.assertIsNone(first_wave(bars, min_gain_pct=50.0))

    def test_bad_params_rejected(self):
        bars = rally_then_pullback(pullback_to=105.0)
        with self.assertRaises(ValueError):
            first_wave(bars, min_gain_pct=0)
        with self.assertRaises(ValueError):
            first_wave(bars, retrace_trigger=1.5)

    def test_empty_bars_rejected(self):
        with self.assertRaises(ValueError):
            first_wave({"close": [], "high": [], "low": [], "volume": []})


class TestFirstPullback(unittest.TestCase):
    def test_levels_are_ordered(self):
        plan = first_pullback(rally_then_pullback(pullback_to=105.0))
        self.assertGreater(plan.levels["33%"], plan.levels["50%"])
        self.assertGreater(plan.levels["50%"], plan.levels["61.8%"])

    def test_retracement_math(self):
        plan = first_pullback(rally_then_pullback(pullback_to=105.0))
        w = plan.wave
        self.assertAlmostEqual(plan.levels["50%"], w.high_price - w.span * FIB["50%"])

    def test_entry_stop_target_are_consistent(self):
        plan = first_pullback(rally_then_pullback(pullback_to=105.0))
        lo, hi = plan.entry_zone
        self.assertLess(lo, hi)
        self.assertLess(plan.stop, lo)
        self.assertLess(plan.stop_wide, plan.stop)
        self.assertGreater(plan.targets[0], hi)
        self.assertGreater(plan.rr, 0)

    def test_unconfirmed_wave_is_flagged_not_traded(self):
        plan = first_pullback(rally_then_pullback(pullback_to=None))
        self.assertEqual(plan.status, "파동 진행중")
        self.assertTrue(any("고가가 확정되지" in n for n in plan.notes))

    def test_break_of_wave_start_is_failure(self):
        plan = first_pullback(rally_then_pullback(pullback_to=99.0))
        self.assertEqual(plan.status, "이탈")

    def test_dry_volume_noted(self):
        plan = first_pullback(rally_then_pullback(pullback_to=105.0))
        self.assertLess(plan.volume_ratio, 1.0)
        self.assertTrue(any("말랐다" in n for n in plan.notes))

    def test_shallow_pullback_not_yet_in_zone(self):
        # 되돌림 확인 기준을 20%로 낮추면, 파동은 끝났지만 아직 33% 진입 구간까지는
        # 안 내려온 상태가 만들어진다 (110 → 107.4는 파동 폭의 약 25%).
        plan = first_pullback(rally_then_pullback(pullback_to=107.4), retrace_trigger=0.2)
        self.assertEqual(plan.status, "눌림 진행")
        self.assertTrue(any("진입 구간(33~50%)까지 안 왔다" in n for n in plan.notes))

    def test_returns_none_without_wave(self):
        rows = [(100 - i, 100 - i + 0.2, 99 - i, 99.5 - i, 300) for i in range(15)]
        self.assertIsNone(first_pullback(minute_bars(rows)))
        self.assertIn("상승 파동이 없다", format_pullback(None))

    def test_format_contains_plan(self):
        text = format_pullback(first_pullback(rally_then_pullback(pullback_to=105.0)), "테스트")
        self.assertIn("진입 구간", text)
        self.assertIn("손익비", text)


class TestVwapAndVolume(unittest.TestCase):
    def test_vwap_uses_value_when_available(self):
        bars = minute_bars([(10, 10, 10, 10, 100), (20, 20, 20, 20, 100)],
                           values=[2000.0, 1000.0])
        # 누적 거래대금 3000 / 누적 거래량 200 = 15
        self.assertAlmostEqual(session_vwap(bars)[-1], 15.0)

    def test_vwap_falls_back_to_typical_price(self):
        bars = minute_bars([(10, 10, 10, 10, 100), (20, 20, 20, 20, 100)])
        self.assertAlmostEqual(session_vwap(bars)[-1], 15.0)

    def test_vwap_resets_on_new_day(self):
        bars = minute_bars([(10, 10, 10, 10, 100)], date="20260310")
        second = minute_bars([(20, 20, 20, 20, 100)], date="20260311")
        merged = {k: bars[k] + second[k] for k in bars}
        self.assertAlmostEqual(session_vwap(merged)[-1], 20.0)

    def test_volume_confirm_ratio(self):
        rows = [(10, 10, 10, 10, 100)] * 20 + [(10, 10, 10, 10, 300)]
        out = volume_confirm(minute_bars(rows), window=20, mult=2.0)
        self.assertAlmostEqual(out["ratio"], 3.0)
        self.assertTrue(out["ok"])

    def test_volume_confirm_needs_history(self):
        out = volume_confirm(minute_bars([(10, 10, 10, 10, 100)] * 3), window=20)
        self.assertIsNone(out["ratio"])
        self.assertFalse(out["ok"])


class TestBreakout(unittest.TestCase):
    def bars(self):
        rows = [(100, 102, 99, 101, 500)] * 30 + [(101, 103, 100, 102, 900)] * 10
        return minute_bars(rows)

    def test_opening_range_computed(self):
        levels = {lv.name: lv for lv in breakout_levels(self.bars(), opening_minutes=30)}
        self.assertAlmostEqual(levels["오프닝 레인지 고가(30분)"].price, 102.0)
        self.assertAlmostEqual(levels["오프닝 레인지 저가(30분)"].price, 99.0)

    def test_prev_day_levels_included(self):
        levels = {lv.name: lv for lv in
                  breakout_levels(self.bars(), prev_high=105.0, prev_close=98.0)}
        self.assertEqual(levels["전일 고가"].kind, "저항")
        self.assertEqual(levels["전일 종가"].kind, "지지")

    def test_resistance_sorted_first(self):
        levels = breakout_levels(self.bars(), prev_high=105.0, prev_close=98.0)
        self.assertEqual(levels[0].kind, "저항")

    def test_plan_entry_stop_target(self):
        bars = self.bars()
        levels = {lv.name: lv for lv in breakout_levels(bars, prev_high=105.0)}
        plan = breakout_plan(bars, levels["전일 고가"],
                             stop_level=levels["오프닝 레인지 저가(30분)"],
                             buffer_pct=0.3, target_r=(1.0, 2.0))
        self.assertAlmostEqual(plan.entry, 105.0 * 1.003)
        self.assertAlmostEqual(plan.stop, 99.0)
        risk = plan.entry - plan.stop
        self.assertAlmostEqual(plan.targets[1], plan.entry + 2 * risk)

    def test_plan_warns_when_already_above(self):
        bars = self.bars()
        level = Level("낮은 기준선", 50.0, "기준", None, "")
        plan = breakout_plan(bars, level)
        self.assertTrue(any("이미 기준선" in n for n in plan.notes))

    def test_plan_warns_on_weak_volume(self):
        rows = [(100, 102, 99, 101, 1000)] * 25
        bars = minute_bars(rows)
        plan = breakout_plan(bars, Level("전일 고가", 110.0, "저항", None, ""))
        self.assertFalse(plan.volume["ok"])
        self.assertTrue(any("거래량 확인 미충족" in n for n in plan.notes))

    def test_inverted_stop_is_rejected_in_notes(self):
        bars = self.bars()
        level = Level("기준", 100.0, "저항", None, "")
        stop = Level("잘못된 손절", 120.0, "지지", None, "")
        plan = breakout_plan(bars, level, stop_level=stop)
        self.assertEqual(plan.targets, [])
        self.assertTrue(any("뒤집혔다" in n for n in plan.notes))

    def test_negative_buffer_rejected(self):
        with self.assertRaises(ValueError):
            breakout_plan(self.bars(), Level("x", 1.0, "저항", None, ""), buffer_pct=-1)

    def test_format(self):
        bars = self.bars()
        levels = breakout_levels(bars, prev_high=105.0)
        text = format_breakout(levels, breakout_plan(bars, levels[0]))
        self.assertIn("돌파 기준선", text)


class TestClosingStrength(unittest.TestCase):
    def test_position_and_vwap(self):
        rows = [(100, 105, 95, 100, 100)] * 20 + [(100, 106, 99, 105, 200)] * 10
        out = closing_strength(minute_bars(rows), minutes=10)
        self.assertAlmostEqual(out["day_high"], 106.0)
        self.assertAlmostEqual(out["day_low"], 95.0)
        self.assertGreater(out["position"], 0.8)
        self.assertIsNotNone(out["above_vwap"])
        self.assertIn("동시호가", out["note"])

    def test_volume_ratio_compares_tail_to_rest(self):
        rows = [(100, 101, 99, 100, 100)] * 20 + [(100, 101, 99, 100, 400)] * 10
        # 구간 경계는 포함이다 (마지막 봉 시각 - minutes 이상). 9분으로 잡아야
        # 거래량 400짜리 10봉만 꼬리 구간에 들어간다.
        out = closing_strength(minute_bars(rows), minutes=9)
        self.assertAlmostEqual(out["volume_ratio"], 4.0)


if __name__ == "__main__":
    unittest.main()
