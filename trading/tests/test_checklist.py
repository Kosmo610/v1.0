"""진입 점검표 테스트.

각 항목이 통과/탈락/보류를 정확히 가르는지, 특히 "보류를 통과로 취급하지 않는다"는
규칙과 수량 계산을 값으로 못 박는다.
"""

import unittest

from trading.backtest import attach_index, build_panel
from trading.checklist import entry_checklist, format_checklist


def make_bars(rows, dates=None):
    n = len(rows)
    return {
        "date": dates or [f"2024{(i // 28) + 1:02d}{(i % 28) + 1:02d}" for i in range(n)],
        "open": [float(r[0]) for r in rows],
        "high": [float(r[1]) for r in rows],
        "low": [float(r[2]) for r in rows],
        "close": [float(r[3]) for r in rows],
        "volume": [1000.0] * n,
        "value": [1e10] * n,
    }


def uptrend_panel(n=340, with_index="flat"):
    """상승-되돌림 주기 패널. with_index: None | 'flat'(종목이 이김) | 'strong'(지수가 이김)."""
    rows, price = [], 50.0
    for i in range(n):
        price *= 1.008 if i % 20 < 14 else 0.988
        rows.append((price * 0.999, price * 1.010, price * 0.990, price))
    panel = build_panel(make_bars(rows))
    if with_index == "flat":
        attach_index(panel, {"date": panel["date"], "close": [1000.0] * n})
    elif with_index == "strong":
        attach_index(panel, {"date": panel["date"],
                             "close": [1000.0 * (1.02 ** i) for i in range(n)]})
    return panel


def item(result, key):
    return next(it for it in result.items if it.key == key)


class TestChecklistStatuses(unittest.TestCase):
    def _pullback_bar(self, panel):
        """눌림 조건(종가 <= 20일 지수이평, > 50일)이 성립하는 마지막 인덱스."""
        for i in range(len(panel["close"]) - 1, 0, -1):
            ef, em = panel["ema_fast"][i], panel["ema_mid"][i]
            a = panel["adx"][i]
            if None in (ef, em, a):
                continue
            if a >= 25 and panel["close"][i] <= ef and panel["close"][i] > em:
                return i
        raise AssertionError("눌림 봉이 없다 — 합성 데이터 생성 확인 필요")

    def test_all_pass_at_pullback_in_uptrend(self):
        panel = uptrend_panel()
        i = self._pullback_bar(panel)
        r = entry_checklist(panel, i, account_equity=100_000_000)
        self.assertTrue(r.all_pass, [f"{it.key}:{it.status} {it.detail}" for it in r.items])
        self.assertGreaterEqual(r.sizing["shares"], 1)

    def test_missing_index_is_unknown_not_pass(self):
        panel = uptrend_panel(with_index=None)
        i = self._pullback_bar(panel)
        r = entry_checklist(panel, i, account_equity=100_000_000)
        rs = item(r, "rs")
        self.assertEqual(rs.status, "unknown")
        self.assertIn("attach_index", rs.detail)
        self.assertFalse(r.all_pass)  # 보류는 통과가 아니다

    def test_underperforming_index_fails_rs(self):
        panel = uptrend_panel(with_index="strong")
        i = self._pullback_bar(panel)
        r = entry_checklist(panel, i, account_equity=100_000_000)
        self.assertEqual(item(r, "rs").status, "fail")

    def test_no_trend_regime_fails_first_item(self):
        rows = [(100.0, 100.6, 99.4, 100.0 + (0.3 if i % 2 else -0.3)) for i in range(300)]
        panel = build_panel(make_bars(rows))
        attach_index(panel, {"date": panel["date"], "close": [1000.0] * 300})
        r = entry_checklist(panel, 290, account_equity=100_000_000)
        self.assertEqual(item(r, "trend").status, "fail")
        self.assertIn("대상이 아니다", item(r, "trend").detail)

    def test_downtrend_fails_direction(self):
        rows, price = [], 500.0
        for i in range(300):
            price *= 0.997
            rows.append((price * 1.001, price * 1.008, price * 0.992, price))
        panel = build_panel(make_bars(rows))
        attach_index(panel, {"date": panel["date"], "close": [1000.0] * 300})
        r = entry_checklist(panel, 290, account_equity=100_000_000)
        self.assertEqual(item(r, "direction").status, "fail")

    def test_extended_price_fails_location(self):
        panel = uptrend_panel()
        i = self._pullback_bar(panel)
        # 종가를 20일선에서 +3 ATR 위로 밀어 확장 자리를 만든다.
        panel["close"][i] = panel["ema_fast"][i] + 3.0 * panel["atr"][i]
        panel["high"][i] = max(panel["high"][i], panel["close"][i])
        r = entry_checklist(panel, i, account_equity=100_000_000)
        loc = item(r, "location")
        self.assertEqual(loc.status, "fail")
        self.assertIn("확장", loc.detail)

    def test_warmup_bar_is_unknown_everywhere(self):
        panel = uptrend_panel()
        r = entry_checklist(panel, 5, account_equity=100_000_000)
        for key in ("trend", "direction", "location", "sizing"):
            self.assertEqual(item(r, key).status, "unknown", key)


class TestSizing(unittest.TestCase):
    def _panel(self, close=100.0, atr=2.0):
        rows = [(close, close + 1, close - 1, close)] * 30
        panel = build_panel(make_bars(rows))
        panel["atr"] = [atr] * 30
        return panel

    def test_exact_share_count(self):
        # 계좌 1000만, 리스크 1% = 10만. 주당 리스크 = 2xATR = 4 -> 25,000주... close=100
        r = entry_checklist(self._panel(), 25, account_equity=10_000_000,
                            risk_pct=0.01, stop_atr_mult=2.0)
        self.assertAlmostEqual(r.sizing["stop"], 96.0)
        self.assertAlmostEqual(r.sizing["target"], 106.0)
        self.assertEqual(r.sizing["shares"], 25_000)
        self.assertAlmostEqual(r.sizing["max_loss"], 100_000.0)

    def test_account_too_small_fails(self):
        # 허용 손실 100원 < 주당 리스크 4 -> 0주... equity 10,000 * 0.01 = 100 -> 25주? no:
        # 100/4 = 25주. 더 작게: equity 300 -> 3/4 -> 0주
        r = entry_checklist(self._panel(), 25, account_equity=300.0, risk_pct=0.01)
        it = next(x for x in r.items if x.key == "sizing")
        self.assertEqual(it.status, "fail")
        self.assertIn("1주도", it.detail)

    def test_invalid_args_rejected(self):
        panel = self._panel()
        with self.assertRaises(ValueError):
            entry_checklist(panel, 25, account_equity=0)
        with self.assertRaises(ValueError):
            entry_checklist(panel, 25, account_equity=1e6, risk_pct=1.5)
        with self.assertRaises(ValueError):
            entry_checklist(panel, 999, account_equity=1e6)

    def test_default_i_is_last_bar(self):
        panel = self._panel()
        r = entry_checklist(panel, account_equity=1e6)
        self.assertEqual(r.asof, panel["date"][-1])


class TestFormat(unittest.TestCase):
    def test_report_contains_basis_and_disclaimer(self):
        panel = uptrend_panel()
        r = entry_checklist(panel, len(panel["close"]) - 1, account_equity=1e8)
        text = format_checklist(r)
        self.assertIn("기준일", text)
        self.assertIn("다음 거래일 시가", text)
        self.assertIn("낡은 것", text)
        for label in ("통과", "탈락", "보류"):
            pass  # 상태 라벨 중 최소 하나는 있어야 한다
        self.assertTrue(any(w in text for w in ("통과", "탈락", "보류")))

    def test_all_pass_message_is_not_a_buy_signal(self):
        panel = uptrend_panel()
        # 통과 봉을 찾아서
        for i in range(len(panel["close"]) - 1, 0, -1):
            r = entry_checklist(panel, i, account_equity=1e8)
            if r.all_pass:
                text = format_checklist(r)
                self.assertIn("'오른다'가 아니라", text)
                return
        self.skipTest("통과 봉 없음")

    def test_failure_message_marks_out_of_rule(self):
        rows = [(100.0, 100.6, 99.4, 100.0 + (0.3 if i % 2 else -0.3)) for i in range(300)]
        panel = build_panel(make_bars(rows))
        attach_index(panel, {"date": panel["date"], "close": [1000.0] * 300})
        text = format_checklist(entry_checklist(panel, 290, account_equity=1e8))
        self.assertIn("규칙 밖", text)


if __name__ == "__main__":
    unittest.main()
