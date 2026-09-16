"""intraday 모듈 테스트.

세션 경계를 놓치면 밤사이 갭이 장중 이동으로 섞여서 값이 조용히 틀린다. 그래서 "세션마다
0에서 다시 시작하는가"를 모든 함수에서 값으로 확인한다.
"""

import unittest

from trading.intraday import (
    build_intraday_panel,
    check_intraday_bars,
    opening_range,
    relative_volume,
    session_bounds,
    session_close_exit,
    session_gaps,
    session_vwap,
    sessions_from_datetime,
)

# (세션, 시가, 고가, 저가, 종가, 거래량) — 3세션 x 4봉
ROWS = [
    ("20260910", 99.0, 102.0, 98.0, 100.0, 100.0),
    ("20260910", 100.0, 104.0, 100.0, 102.0, 100.0),
    ("20260910", 102.0, 106.0, 102.0, 104.0, 200.0),
    ("20260910", 104.0, 108.0, 104.0, 106.0, 200.0),
    ("20260911", 106.0, 108.0, 104.0, 106.0, 100.0),
    ("20260911", 106.0, 108.0, 104.0, 106.0, 100.0),
    ("20260911", 106.0, 108.0, 104.0, 106.0, 200.0),
    ("20260911", 106.0, 108.0, 104.0, 106.0, 200.0),
    ("20260912", 106.0, 112.0, 104.0, 110.0, 200.0),
    ("20260912", 106.0, 112.0, 104.0, 110.0, 200.0),
    ("20260912", 106.0, 112.0, 104.0, 110.0, 400.0),
    ("20260912", 106.0, 112.0, 104.0, 110.0, 400.0),
]


def bars(rows=ROWS):
    return {
        "datetime": [f"{r[0]}0930{i:02d}" for i, r in enumerate(rows)],
        "session": [r[0] for r in rows],
        "open": [r[1] for r in rows],
        "high": [r[2] for r in rows],
        "low": [r[3] for r in rows],
        "close": [r[4] for r in rows],
        "volume": [r[5] for r in rows],
    }


class TestSessionsFromDatetime(unittest.TestCase):
    def test_compact_format(self):
        out = sessions_from_datetime(["20260910093000", "20260910093500"])
        self.assertEqual(out, ["20260910", "20260910"])

    def test_separated_format(self):
        out = sessions_from_datetime(["2026-09-10 09:30:00"], date_len=10)
        self.assertEqual(out, ["2026-09-10"])

    def test_validation(self):
        with self.assertRaises(ValueError):
            sessions_from_datetime(["20260910"], date_len=0)
        with self.assertRaises(ValueError):
            sessions_from_datetime([""])


class TestSessionBounds(unittest.TestCase):
    def test_splits_by_session(self):
        self.assertEqual(session_bounds(bars()), [(0, 3), (4, 7), (8, 11)])

    def test_missing_session_key_rejected(self):
        b = bars()
        del b["session"]
        with self.assertRaises(ValueError):
            session_bounds(b)

    def test_length_mismatch_rejected(self):
        b = bars()
        b["session"] = b["session"][:5]
        with self.assertRaises(ValueError):
            session_bounds(b)


class TestSessionVwap(unittest.TestCase):
    def test_hand_computed_first_session(self):
        out = session_vwap(bars())
        self.assertEqual(len(out), 12)
        self.assertAlmostEqual(out[0], 100.0, places=10)                 # 10000/100
        self.assertAlmostEqual(out[1], 101.0, places=10)                 # 20200/200
        self.assertAlmostEqual(out[2], 102.5, places=10)                 # 41000/400
        self.assertAlmostEqual(out[3], 62200 / 600, places=10)

    def test_resets_each_session(self):
        """두 번째 세션의 첫 값은 그 봉의 대표가격 그대로여야 한다 (어제와 안 섞인다)."""
        out = session_vwap(bars())
        self.assertAlmostEqual(out[4], (108 + 104 + 106) / 3, places=10)
        self.assertAlmostEqual(out[8], (112 + 104 + 110) / 3, places=10)

    def test_zero_volume_session_is_none(self):
        b = bars()
        b["volume"] = [0.0] * 12
        self.assertTrue(all(v is None for v in session_vwap(b)))

    def test_missing_volume_rejected(self):
        b = bars()
        del b["volume"]
        with self.assertRaises(ValueError):
            session_vwap(b)


class TestOpeningRange(unittest.TestCase):
    def test_none_until_range_completes(self):
        out = opening_range(bars(), bars_count=2)
        self.assertEqual(len(out["high"]), 12)
        self.assertIsNone(out["high"][0])
        self.assertIsNone(out["high"][1])
        self.assertAlmostEqual(out["high"][2], 104.0, places=10)
        self.assertAlmostEqual(out["low"][2], 98.0, places=10)
        self.assertAlmostEqual(out["high"][3], 104.0, places=10)

    def test_each_session_has_its_own_range(self):
        out = opening_range(bars(), bars_count=2)
        self.assertAlmostEqual(out["high"][6], 108.0, places=10)
        self.assertAlmostEqual(out["low"][6], 104.0, places=10)

    def test_short_session_gets_no_range(self):
        """봉이 모자란 세션은 범위를 만들지 않는다 — 절반짜리 범위로 돌파를 재면 안 된다."""
        out = opening_range(bars(ROWS[:9]), bars_count=4)
        self.assertIsNone(out["high"][8])

    def test_validation(self):
        with self.assertRaises(ValueError):
            opening_range(bars(), bars_count=0)


class TestRelativeVolume(unittest.TestCase):
    def test_first_session_has_no_reference(self):
        out = relative_volume(bars())
        self.assertEqual(out[:4], [None, None, None, None])

    def test_compares_same_position_in_session(self):
        """3세션 첫 봉(200)은 앞선 두 세션의 첫 봉 평균(100)의 2배다."""
        out = relative_volume(bars())
        self.assertAlmostEqual(out[4], 1.0, places=10)   # 100 / 100
        self.assertAlmostEqual(out[8], 2.0, places=10)   # 200 / 100
        self.assertAlmostEqual(out[9], 2.0, places=10)   # 400 / 200
        self.assertAlmostEqual(out[10], 800 / 400, places=10)   # 누적 800 vs 앞선 두 세션 400

    def test_alignment(self):
        self.assertEqual(len(relative_volume(bars())), 12)

    def test_validation(self):
        with self.assertRaises(ValueError):
            relative_volume(bars(), lookback_sessions=0)


class TestSessionGaps(unittest.TestCase):
    def test_skips_first_session(self):
        gaps = session_gaps(bars())
        self.assertEqual([g["session"] for g in gaps], ["20260911", "20260912"])

    def test_gap_pct(self):
        gaps = session_gaps(bars())
        self.assertAlmostEqual(gaps[0]["prev_close"], 106.0, places=10)
        self.assertAlmostEqual(gaps[0]["gap_pct"], 0.0, places=10)
        self.assertAlmostEqual(gaps[1]["gap_pct"], 0.0, places=10)

    def test_detects_real_gap(self):
        rows = [list(r) for r in ROWS]
        for i in range(8, 12):
            rows[i][1] = 115.0
        gaps = session_gaps(bars([tuple(r) for r in rows]))
        self.assertAlmostEqual(gaps[1]["gap_pct"], 115 / 106 - 1, places=10)


class TestSessionCloseExit(unittest.TestCase):
    def test_fires_only_on_last_bar_of_session(self):
        panel = bars()
        exit_signal = session_close_exit(panel)
        fired = [i for i in range(12) if exit_signal(panel, i)]
        self.assertEqual(fired, [3, 7, 11])


class TestBuildIntradayPanel(unittest.TestCase):
    def test_adds_session_keys_with_matching_length(self):
        panel = build_intraday_panel(bars(), or_bars=2, rvol_sessions=2)
        for key in ("session", "session_vwap", "or_high", "or_low", "rel_volume"):
            self.assertIn(key, panel)
            self.assertEqual(len(panel[key]), 12, f"{key}의 길이가 어긋난다")

    def test_every_series_shares_length(self):
        panel = build_intraday_panel(bars(), or_bars=2)
        for key, series in panel.items():
            self.assertEqual(len(series), 12, f"{key}의 길이가 어긋난다")

    def test_date_falls_back_to_datetime(self):
        panel = build_intraday_panel(bars(), or_bars=2)
        self.assertEqual(panel["date"][0], bars()["datetime"][0])

    def test_missing_session_rejected(self):
        b = bars()
        del b["session"]
        with self.assertRaises(ValueError):
            build_intraday_panel(b)


class TestCheckIntradayBars(unittest.TestCase):
    def test_clean_bars_pass(self):
        self.assertEqual(check_intraday_bars(bars(), min_sessions=3), [])

    def test_too_few_sessions(self):
        out = check_intraday_bars(bars(), min_sessions=10)
        self.assertTrue(any("세션이 3일치" in w for w in out))

    def test_uneven_session_lengths(self):
        out = check_intraday_bars(bars(ROWS[:11]), min_sessions=3)
        self.assertTrue(any("봉 개수가 다르다" in w for w in out))

    def test_overnight_gap_flagged(self):
        rows = [list(r) for r in ROWS]
        for i in range(8, 12):
            rows[i][1] = 115.0
        out = check_intraday_bars(bars([tuple(r) for r in rows]), min_sessions=3)
        self.assertTrue(any("벌어져 시작한 날" in w for w in out))

    def test_zero_volume_flagged(self):
        b = bars()
        b["volume"] = [0.0] * 12
        out = check_intraday_bars(b, min_sessions=3)
        self.assertTrue(any("거래량이 전부 0" in w for w in out))

    def test_empty_bars(self):
        out = check_intraday_bars({"close": [], "session": []})
        self.assertEqual(len(out), 1)

    def test_missing_session_reported_not_raised(self):
        b = bars()
        del b["session"]
        out = check_intraday_bars(b)
        self.assertTrue(any("session" in w for w in out))


if __name__ == "__main__":
    unittest.main()
