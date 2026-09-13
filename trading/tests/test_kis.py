"""KIS 어댑터 검증.

실제 API 응답은 받을 수 없으므로, 공식 저장소에서 확인한 필드명과 KIS 문서에 나온
소수점 예시를 기준으로 검증한다. 특히 조용히 틀리는 두 경로(소수점 스케일링, OI 부재로
인한 전량 필터링)를 집중적으로 막는다.
"""

import unittest

from trading.chains import Contract, enrich_chain, max_pain
from trading.kis import (
    apply_calc_decimal,
    bars_from_dailyprice,
    chain_from_kis,
    check_option_scaling,
    check_us_bars,
    contract_from_kis,
    enrich_kis_chain,
    parse_fostkcode_master,
    validate_master,
)
from trading.options import bs_price


class TestCalcDecimal(unittest.TestCase):
    def test_kis_documented_examples(self):
        """KIS 문서의 예시 그대로."""
        # 품목코드 OES 계산소수점 -2 → 시세 7525 수신 시 75.25
        self.assertAlmostEqual(apply_calc_decimal(7525, -2), 75.25, places=10)
        # 품목코드 O6E 계산소수점 -4 → 시세 54.0 수신 시 0.0054
        self.assertAlmostEqual(apply_calc_decimal(54.0, -4), 0.0054, places=10)

    def test_zero_is_passthrough(self):
        self.assertAlmostEqual(apply_calc_decimal(12.34, 0), 12.34, places=10)

    def test_accepts_string_input(self):
        # KIS는 숫자를 문자열로 준다
        self.assertAlmostEqual(apply_calc_decimal("7525", -2), 75.25, places=10)

    def test_strips_thousand_separator(self):
        self.assertAlmostEqual(apply_calc_decimal("1,250", -2), 12.50, places=10)

    def test_none_and_empty(self):
        self.assertIsNone(apply_calc_decimal(None, -2))
        self.assertIsNone(apply_calc_decimal("", -2))
        self.assertIsNone(apply_calc_decimal("N/A", -2))


class TestContractFromKis(unittest.TestCase):
    QUOTE = {
        "srs_cd": "AAPL C 200",
        "open_price": "500",
        "high_price": "560",
        "low_price": "490",
        "last_price": "525",
        "bid_price": "520",
        "ask_price": "530",
        "bid_qntt": "12",
        "ask_qntt": "8",
        "vol": "1430",
        "expr_date": "20260918",
        "remn_cnt": "33",
        "sttl_price": "515",
    }

    def test_scaling_applied_to_all_prices(self):
        c = contract_from_kis(self.QUOTE, strike=200.0, option_type="call", calc_desz=-2)
        self.assertAlmostEqual(c.bid, 5.20, places=10)
        self.assertAlmostEqual(c.ask, 5.30, places=10)
        self.assertAlmostEqual(c.last, 5.25, places=10)
        self.assertAlmostEqual(c.mid, 5.25, places=10)

    def test_reads_expiry_and_dte_from_response(self):
        c = contract_from_kis(self.QUOTE, strike=200.0, option_type="call", calc_desz=-2)
        self.assertEqual(c.expiry, "20260918")
        self.assertEqual(c.days_to_expiry, 33.0)

    def test_explicit_args_override_response(self):
        c = contract_from_kis(
            self.QUOTE, strike=200.0, option_type="put",
            calc_desz=-2, expiry="OVERRIDE", days_to_expiry=7,
        )
        self.assertEqual(c.expiry, "OVERRIDE")
        self.assertEqual(c.days_to_expiry, 7.0)

    def test_open_interest_is_always_zero(self):
        """KIS는 미결제약정을 주지 않는다 — 0이어야 하고, 이건 의도된 값이다."""
        c = contract_from_kis(self.QUOTE, strike=200.0, option_type="call", calc_desz=-2)
        self.assertEqual(c.open_interest, 0)

    def test_volume_parsed(self):
        c = contract_from_kis(self.QUOTE, strike=200.0, option_type="call", calc_desz=-2)
        self.assertEqual(c.volume, 1430)

    def test_rejects_bad_option_type(self):
        with self.assertRaises(ValueError):
            contract_from_kis(self.QUOTE, strike=200.0, option_type="C", calc_desz=-2)  # type: ignore[arg-type]

    def test_rejects_bad_strike(self):
        with self.assertRaises(ValueError):
            contract_from_kis(self.QUOTE, strike=0.0, option_type="call")

    def test_missing_dte_raises(self):
        with self.assertRaises(ValueError):
            contract_from_kis({"last_price": "500"}, strike=200.0, option_type="call")


class TestChainFromKis(unittest.TestCase):
    def _quotes(self):
        return [
            {"srs_cd": "A", "bid_price": "520", "ask_price": "530", "last_price": "525",
             "vol": "10", "remn_cnt": "30", "expr_date": "20260918"},
            {"srs_cd": "B", "bid_price": "310", "ask_price": "320", "last_price": "315",
             "vol": "20", "remn_cnt": "30", "expr_date": "20260918"},
        ]

    def _master(self):
        return {
            "A": {"strike": 200.0, "option_type": "call", "calc_desz": -2},
            "B": {"strike": 210.0, "option_type": "put", "calc_desz": -2},
        }

    def test_builds_chain(self):
        chain = chain_from_kis(self._quotes(), self._master())
        self.assertEqual(len(chain), 2)
        self.assertEqual(chain[0].strike, 200.0)
        self.assertEqual(chain[1].option_type, "put")
        self.assertAlmostEqual(chain[0].mid, 5.25, places=10)

    def test_unknown_code_raises_loudly(self):
        """마스터에 없는 종목을 조용히 건너뛰면 스큐가 왜곡된다."""
        master = self._master()
        del master["B"]
        with self.assertRaises(KeyError) as ctx:
            chain_from_kis(self._quotes(), master)
        self.assertIn("fostkcode", str(ctx.exception))

    def test_accepts_uppercase_key(self):
        quotes = [{"SRS_CD": "A", "bid_price": "520", "ask_price": "530",
                   "remn_cnt": "30"}]
        self.assertEqual(len(chain_from_kis(quotes, self._master())), 1)


class TestEnrichKisChain(unittest.TestCase):
    """OI가 0이어도 계약이 살아남아야 한다 — 이게 KIS 통합의 핵심 함정이다."""

    def _chain(self, spot=100.0):
        out = []
        for k in (90.0, 100.0, 110.0):
            for typ in ("call", "put"):
                px = bs_price(spot, k, 30 / 365, 0.04, 0.30, typ)
                out.append(
                    Contract(
                        strike=k, option_type=typ, days_to_expiry=30, expiry="20260918",
                        bid=px * 0.99, ask=px * 1.01, last=px,
                        volume=100, open_interest=0,  # KIS: OI 없음
                    )
                )
        return out

    def test_default_enrich_filters_everything_out(self):
        """기본 enrich_chain은 min_oi=10이라 KIS 데이터를 전부 버린다 (함정 재현)."""
        self.assertEqual(len(enrich_chain(self._chain(), 100.0, 0.04)), 0)

    def test_kis_wrapper_keeps_contracts(self):
        enriched = enrich_kis_chain(self._chain(), 100.0, 0.04)
        self.assertEqual(len(enriched), 6)

    def test_kis_wrapper_recovers_iv(self):
        for e in enrich_kis_chain(self._chain(), 100.0, 0.04):
            self.assertIsNotNone(e.iv)
            self.assertAlmostEqual(e.iv, 0.30, places=4)

    def test_spread_filter_still_works(self):
        chain = self._chain()
        chain[0].bid = 0.1
        chain[0].ask = 10.0  # 스프레드 과다
        self.assertEqual(len(enrich_kis_chain(chain, 100.0, 0.04)), 5)

    def test_max_pain_unavailable_with_kis_data(self):
        """OI가 없으므로 맥스페인은 계산 불가 — None이 나오는 게 정상이다."""
        self.assertIsNone(max_pain(self._chain()))


class TestBarsFromDailyPrice(unittest.TestCase):
    ROWS = [
        {"xymd": "20260814", "open": "103", "high": "106", "low": "102", "clos": "105", "tvol": "300"},
        {"xymd": "20260812", "open": "100", "high": "102", "low": "99", "clos": "101", "tvol": "100"},
        {"xymd": "20260813", "open": "101", "high": "104", "low": "100", "clos": "103", "tvol": "200"},
    ]

    def test_sorted_ascending_by_date(self):
        """KIS는 최신순으로 준다. 뒤집지 않으면 모든 지표가 시간을 거꾸로 읽는다."""
        bars = bars_from_dailyprice(self.ROWS)
        self.assertEqual(bars["date"], ["20260812", "20260813", "20260814"])
        self.assertEqual(bars["close"], [101.0, 103.0, 105.0])

    def test_all_series_aligned(self):
        bars = bars_from_dailyprice(self.ROWS)
        n = len(bars["date"])
        for key in ("open", "high", "low", "close", "volume"):
            self.assertEqual(len(bars[key]), n, key)

    def test_ohlc_mapped_correctly(self):
        bars = bars_from_dailyprice(self.ROWS)
        self.assertEqual(bars["open"], [100.0, 101.0, 103.0])
        self.assertEqual(bars["high"], [102.0, 104.0, 106.0])
        self.assertEqual(bars["low"], [99.0, 100.0, 102.0])

    def test_skips_incomplete_rows(self):
        rows = list(self.ROWS) + [{"xymd": "20260815", "open": "", "clos": ""}]
        self.assertEqual(len(bars_from_dailyprice(rows)["date"]), 3)

    def test_empty_input(self):
        self.assertEqual(bars_from_dailyprice([])["close"], [])


class TestScalingCheck(unittest.TestCase):
    def test_detects_missing_scaling(self):
        """스케일링을 빠뜨리면 옵션가가 기초자산가를 넘는다."""
        bad = [Contract(200.0, "call", 30, bid=520.0, ask=530.0)]
        warnings = check_option_scaling(bad, spot=210.0)
        self.assertTrue(any("sCalcDesz" in w for w in warnings), warnings)

    def test_detects_all_integer_prices(self):
        raw = [
            Contract(200.0, "call", 30, bid=3.0, ask=5.0),
            Contract(205.0, "call", 30, bid=2.0, ask=4.0),
            Contract(210.0, "call", 30, bid=1.0, ask=3.0),
        ]
        warnings = check_option_scaling(raw, spot=210.0)
        self.assertTrue(any("정수" in w for w in warnings), warnings)

    def test_clean_chain_has_no_warnings(self):
        good = [
            Contract(200.0, "call", 30, bid=5.20, ask=5.30),
            Contract(205.0, "call", 30, bid=3.15, ask=3.25),
            Contract(210.0, "call", 30, bid=1.85, ask=1.95),
        ]
        self.assertEqual(check_option_scaling(good, spot=210.0), [])

    def test_no_quotes_reported(self):
        self.assertIn("유효한 호가", check_option_scaling([Contract(200.0, "call", 30)], 210.0)[0])

    def test_rejects_bad_spot(self):
        with self.assertRaises(ValueError):
            check_option_scaling([], 0.0)


def make_master_line(
    srs_cd="AAPL260918C00200000",
    name="애플 콜 200",
    exch_cd="NASDAQ",
    mrkt_cd="AAPL",
    clas_cd="2",
    disp_desz="-2",
    calc_desz="-2",
    symbol="C",
    stk_prc="200.00",
    undr_instr="NAS",
    undr_asset="AAPL",
    year_mon="202609",
    atm_flg="A",
    near_flg="1",
) -> str:
    """해외주식옵션정보.h 레이아웃대로 마스터 한 줄을 합성한다.

    실제 .mst 파일을 받을 수 없으므로, 헤더 명세로 만든 줄을 파서가 되읽을 수 있는지로
    오프셋 자기일관성을 검증한다. 이것만으로 실제 파일에서 동작한다는 보장은 없다 —
    필드 폭이 헤더와 다르면 여기서도 통과하고 실전에서 깨진다.
    """
    head = (
        srs_cd.ljust(32)
        + "Y"          # sAutoOrdGnrlYN
        + "Y"          # sAutoOrdTwapYN
        + "N"          # sAutoOrdEcnmYN
        + "A0"         # sExchSubCd
        + " " * 45     # sFiller
    )
    assert len(head) == 82, len(head)

    tail = (
        exch_cd.ljust(10)
        + mrkt_cd.ljust(10)
        + clas_cd.ljust(3)
        + disp_desz.ljust(5)
        + calc_desz.ljust(5)
        + "0.01".ljust(14)      # tick_sz
        + "1.00".ljust(14)      # tick_val
        + "100".ljust(10)       # ctrt_sz
        + "10".ljust(4)         # disp_digit
        + "1".ljust(10)         # multiplier
        + symbol                # 1자
        + stk_prc.ljust(20)
        + undr_instr.ljust(10)
        + undr_asset.ljust(32)
        + "".ljust(32)          # refr_asset
        + "".ljust(19)          # inc_tick_prc
        + "".ljust(5)           # inc_tick_sz
        + year_mon.ljust(6)
        + atm_flg
        + near_flg
    )
    assert len(tail) == 212, len(tail)
    return head + name + tail


class TestMasterParser(unittest.TestCase):
    def test_offsets_are_self_consistent(self):
        master = parse_fostkcode_master([make_master_line()])
        self.assertEqual(len(master), 1)
        rec = master["AAPL260918C00200000"]
        self.assertEqual(rec["option_type"], "call")
        self.assertAlmostEqual(rec["strike"], 200.0, places=10)
        self.assertEqual(rec["calc_desz"], -2)
        self.assertEqual(rec["underlying"], "AAPL")
        self.assertEqual(rec["exchange"], "NAS")
        self.assertEqual(rec["year_mon"], "202609")

    def test_korean_name_of_varying_length(self):
        """한글 종목명 길이가 달라도 뒤쪽 필드가 밀리면 안 된다 (음수 오프셋의 존재 이유)."""
        for name in ("애플", "애플 콜 이백 이천이십육년 구월물", "A"):
            master = parse_fostkcode_master([make_master_line(name=name)])
            rec = next(iter(master.values()))
            self.assertAlmostEqual(rec["strike"], 200.0, places=10, msg=name)
            self.assertEqual(rec["underlying"], "AAPL", name)

    def test_put_parsed(self):
        line = make_master_line(srs_cd="AAPL260918P00200000", symbol="P")
        rec = next(iter(parse_fostkcode_master([line]).values()))
        self.assertEqual(rec["option_type"], "put")

    def test_underlying_filter(self):
        lines = [
            make_master_line(srs_cd="A1", undr_asset="AAPL"),
            make_master_line(srs_cd="T1", undr_asset="TSLA"),
        ]
        self.assertEqual(len(parse_fostkcode_master(lines, underlying="AAPL")), 1)
        self.assertEqual(len(parse_fostkcode_master(lines, underlying="tsla")), 1)
        self.assertEqual(len(parse_fostkcode_master(lines)), 2)

    def test_short_lines_skipped(self):
        self.assertEqual(parse_fostkcode_master(["too short", ""]), {})

    def test_bad_symbol_skipped(self):
        self.assertEqual(parse_fostkcode_master([make_master_line(symbol="X")]), {})

    def test_bad_strike_skipped(self):
        self.assertEqual(parse_fostkcode_master([make_master_line(stk_prc="0")]), {})

    def test_parsed_master_feeds_chain_builder(self):
        """파서 출력이 chain_from_kis()가 기대하는 형태와 실제로 맞물리는지."""
        master = parse_fostkcode_master([make_master_line(srs_cd="X1")])
        quotes = [{"srs_cd": "X1", "bid_price": "520", "ask_price": "530",
                   "last_price": "525", "vol": "10", "remn_cnt": "30"}]
        chain = chain_from_kis(quotes, master)
        self.assertEqual(chain[0].strike, 200.0)
        self.assertAlmostEqual(chain[0].mid, 5.25, places=10)  # calc_desz=-2 적용됨


class TestValidateMaster(unittest.TestCase):
    def _good_master(self):
        lines = [
            make_master_line(srs_cd="C1", symbol="C", stk_prc="195.00"),
            make_master_line(srs_cd="P1", symbol="P", stk_prc="205.00"),
        ]
        return parse_fostkcode_master(lines)

    def test_clean_master_passes(self):
        self.assertEqual(validate_master(self._good_master(), spot=200.0), [])

    def test_empty_master_flagged(self):
        self.assertIn("파싱된 종목이 없습니다", validate_master({})[0])

    def test_one_sided_flagged(self):
        only_calls = parse_fostkcode_master([make_master_line(srs_cd="C1", symbol="C")])
        self.assertTrue(any("한쪽이 0" in p for p in validate_master(only_calls)))

    def test_strikes_far_from_spot_flagged(self):
        problems = validate_master(self._good_master(), spot=5000.0)
        self.assertTrue(any("행사가가 하나도 없습니다" in p for p in problems))

    def test_garbage_ticker_flagged(self):
        bad = parse_fostkcode_master([
            make_master_line(srs_cd="C1", symbol="C", undr_asset="A@#$"),
            make_master_line(srs_cd="P1", symbol="P", undr_asset="A@#$"),
        ])
        self.assertTrue(any("이상한 값" in p for p in validate_master(bad)))


class TestEndToEnd(unittest.TestCase):
    """KIS 응답 → 어댑터 → IV 역산까지 한 번에."""

    def test_pipeline_recovers_known_iv(self):
        spot, true_iv, dte = 200.0, 0.35, 30.0
        quotes, master = [], {}
        for i, k in enumerate((180.0, 200.0, 220.0)):
            for typ in ("call", "put"):
                px = bs_price(spot, k, dte / 365, 0.04, true_iv, typ)
                code = f"S{i}{typ[0].upper()}"
                # KIS는 계산소수점 -2 종목이면 100배 정수로 준다
                quotes.append({
                    "srs_cd": code,
                    "bid_price": str(px * 0.995 * 100),
                    "ask_price": str(px * 1.005 * 100),
                    "last_price": str(px * 100),
                    "vol": "500",
                    "remn_cnt": str(dte),
                    "expr_date": "20260918",
                })
                master[code] = {"strike": k, "option_type": typ, "calc_desz": -2}

        chain = chain_from_kis(quotes, master)
        self.assertEqual(check_option_scaling(chain, spot), [])

        enriched = enrich_kis_chain(chain, spot, r=0.04)
        self.assertEqual(len(enriched), 6)
        for e in enriched:
            self.assertIsNotNone(e.iv, f"IV 역산 실패: K={e.contract.strike}")
            self.assertAlmostEqual(e.iv, true_iv, places=3)


class TestCheckUsBars(unittest.TestCase):
    """미국 일봉 무결성 검사. 국내판과 달리 가격제한폭이 아니라 분할을 잡아야 한다."""

    def _bars(self, closes, dates=None):
        dates = dates or [f"2026010{i}" if i < 10 else f"202601{i}" for i in range(1, len(closes) + 1)]
        return {
            "date": dates,
            "open": list(closes),
            "high": [c * 1.01 for c in closes],
            "low": [c * 0.99 for c in closes],
            "close": list(closes),
            "volume": [1000.0] * len(closes),
        }

    def test_clean_bars_pass(self):
        self.assertEqual(check_us_bars(self._bars([100.0] * 5), min_bars=5), [])

    def test_reverse_split_is_flagged_as_split_only(self):
        # 1대 10 역분할: 종가가 하루 만에 10배가 된다 (KORU 2025-02-07 사례).
        warns = check_us_bars(self._bars([10.0, 10.0, 100.0, 100.0]), min_bars=4)
        self.assertTrue(any("분할 말고는 설명되지 않는" in w for w in warns), warns)

    def test_forward_split_is_flagged_as_split_only(self):
        warns = check_us_bars(self._bars([100.0, 100.0, 10.0, 10.0]), min_bars=4)
        self.assertTrue(any("분할 말고는 설명되지 않는" in w for w in warns), warns)

    def test_half_day_is_ambiguous_not_decided(self):
        """-50%와 1대2 분할은 종가만으로 구분되지 않는다. 단정하지 않고 표시만 해야 한다."""
        warns = check_us_bars(self._bars([100.0, 100.0, 50.0, 50.0]), min_bars=4)
        self.assertTrue(any("가를 수 없다" in w for w in warns), warns)
        self.assertTrue(any("분할 비율에 가까움" in w for w in warns), warns)
        self.assertFalse(any("분할 말고는 설명되지 않는" in w for w in warns), warns)

    def test_normal_volatility_is_not_flagged(self):
        """미국주식에 30% 규칙을 적용하면 안 된다 — 35% 변동은 경고 대상이 아니다."""
        warns = check_us_bars(self._bars([100.0, 100.0, 65.0, 65.0]), min_bars=4)
        self.assertEqual(warns, [])

    def test_unsorted_and_duplicate_dates(self):
        bars = self._bars([100.0] * 3, dates=["20260103", "20260101", "20260101"])
        warns = check_us_bars(bars, min_bars=3)
        self.assertTrue(any("오름차순" in w for w in warns), warns)
        self.assertTrue(any("두 번 이상" in w for w in warns), warns)

    def test_empty_bars(self):
        self.assertEqual(len(check_us_bars({"close": [], "date": []})), 1)


if __name__ == "__main__":
    unittest.main()
