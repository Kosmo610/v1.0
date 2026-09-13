"""국내 KIS 어댑터 테스트.

조용히 틀리는 변환(정렬, 누적값 차분, 없는 자료를 0으로 채우기)을 값으로 못 박는다.
"""

import unittest

from trading.kis_kr import (
    check_minute_bars,
    index_futures_quote,
    investor_flow,
    market_cap,
    merge_stock_rows,
    minute_bars_from_domestic,
    overseas_futures_quote,
    program_flow,
    sectors_from_category_price,
    stocks_from_rank,
)


class TestInvestorFlow(unittest.TestCase):
    def rows(self):
        # 응답은 최신순으로 온다.
        return [
            {"stck_bsop_date": "20260311", "prsn_ntby_tr_pbmn": "-1,000",
             "frgn_ntby_tr_pbmn": "700", "orgn_ntby_tr_pbmn": "300"},
            {"stck_bsop_date": "20260310", "prsn_ntby_tr_pbmn": "500",
             "frgn_ntby_tr_pbmn": "-200", "orgn_ntby_tr_pbmn": "-300"},
        ]

    def test_sorted_ascending_and_comma_parsed(self):
        out = investor_flow(self.rows())
        self.assertEqual([r["date"] for r in out], ["20260310", "20260311"])
        self.assertEqual(out[-1]["individual"], -1000.0)
        self.assertEqual(out[-1]["foreign"], 700.0)

    def test_duplicate_dates_collapse(self):
        rows = self.rows() + [self.rows()[0]]
        self.assertEqual(len(investor_flow(rows)), 2)

    def test_qty_basis_reads_different_fields(self):
        rows = [{"stck_bsop_date": "20260311", "prsn_ntby_qty": "10",
                 "frgn_ntby_qty": "20", "orgn_ntby_qty": "30"}]
        out = investor_flow(rows, basis="qty")
        self.assertEqual(out[0]["institution"], 30.0)
        self.assertEqual(out[0]["basis"], "qty")

    def test_amount_scale_applies(self):
        out = investor_flow(self.rows(), amount_scale=1e6)
        self.assertEqual(out[-1]["foreign"], 700e6)

    def test_unknown_fields_raise(self):
        with self.assertRaises(ValueError):
            investor_flow([{"완전히": "다른", "필드": "이름"}])

    def test_rows_without_date_keep_order(self):
        rows = [{"bsop_hour": "0930", "prsn_ntby_tr_pbmn": "1"},
                {"bsop_hour": "0940", "prsn_ntby_tr_pbmn": "2"}]
        out = investor_flow(rows)
        self.assertEqual([r["time"] for r in out], ["0930", "0940"])

    def test_bad_basis_rejected(self):
        with self.assertRaises(ValueError):
            investor_flow(self.rows(), basis="amount")


class TestProgramFlow(unittest.TestCase):
    def test_index_program_sums_arbitrage_and_non_arbitrage(self):
        rows = [{"bsop_hour": "1520", "arbt_smtn_ntby_tr_pbmn": "100",
                 "nabt_smtn_ntby_tr_pbmn": "-300"}]
        out = program_flow(rows)
        self.assertEqual(out[0]["arbitrage"], 100.0)
        self.assertEqual(out[0]["non_arbitrage"], -300.0)
        self.assertEqual(out[0]["total"], -200.0)

    def test_stock_program_has_total_only(self):
        rows = [{"bsop_hour": "1520", "whol_smtn_ntby_tr_pbmn": "4200"}]
        out = program_flow(rows)
        self.assertIsNone(out[0]["arbitrage"])
        self.assertEqual(out[0]["total"], 4200.0)

    def test_investor_level_response(self):
        rows = [{"invr_cls_name": "외국인", "arbt_ntby_amt": "120",
                 "nabt_ntby_amt": "-800", "all_ntby_amt": "-680"}]
        out = program_flow(rows)
        self.assertEqual(out[0]["investor"], "외국인")
        self.assertEqual(out[0]["non_arbitrage"], -800.0)
        self.assertEqual(out[0]["total"], -680.0)

    def test_unknown_fields_raise(self):
        with self.assertRaises(ValueError):
            program_flow([{"foo": 1}])


class TestSectorsAndRanks(unittest.TestCase):
    def test_sector_rows(self):
        rows = [{"bstp_cls_code": "0021", "hts_kor_isnm": "전기전자",
                 "bstp_nmix_prdy_ctrt": "2.13", "acml_tr_pbmn": "1200000",
                 "acml_tr_pbmn_rlim": "31.5", "ascn_issu_cnt": "70"}]
        out = sectors_from_category_price(rows)
        self.assertEqual(out[0]["name"], "전기전자")
        self.assertAlmostEqual(out[0]["change_pct"], 2.13)
        self.assertAlmostEqual(out[0]["value_share"], 31.5)

    def test_missing_power_stays_none_not_zero(self):
        rows = [{"mksc_shrn_iscd": "005930", "hts_kor_isnm": "삼성전자",
                 "prdy_ctrt": "1.5", "acml_tr_pbmn": "900"}]
        out = stocks_from_rank(rows)
        self.assertIsNone(out[0]["volume_power"])
        self.assertEqual(out[0]["value"], 900.0)

    def test_merge_fills_none_but_does_not_overwrite(self):
        a = stocks_from_rank([{"mksc_shrn_iscd": "005930", "acml_tr_pbmn": "900"}])
        b = stocks_from_rank([{"stck_shrn_iscd": "005930", "tday_rltv": "132.5",
                               "acml_tr_pbmn": "111"}])
        merged = merge_stock_rows(a, b)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["volume_power"], 132.5)
        self.assertEqual(merged[0]["value"], 900.0)   # 먼저 받은 값 유지


class TestMarketCap(unittest.TestCase):
    def test_computed_from_shares_and_price(self):
        row = {"stck_prpr": "70000", "lstn_stcn": "5000000000",
               "hts_avls": "3500000", "acml_tr_pbmn": "1200000000000"}
        out = market_cap(row)
        self.assertEqual(out["market_cap"], 70000 * 5_000_000_000)
        # 3,500,000억 = 350조 → 계산값과 1억 배 차이
        self.assertAlmostEqual(out["reported_scale"], 1e8, delta=1e6)
        self.assertEqual(out["warnings"], [])

    def test_mismatched_scale_warns(self):
        row = {"stck_prpr": "1000", "lstn_stcn": "1000", "hts_avls": "7"}
        out = market_cap(row)
        self.assertTrue(out["warnings"])

    def test_missing_inputs_warn(self):
        out = market_cap({"hts_avls": "100"})
        self.assertIsNone(out["market_cap"])
        self.assertTrue(out["warnings"])


class TestMinuteBars(unittest.TestCase):
    def rows(self):
        # 최신순 + 누적 거래대금
        return [
            {"stck_bsop_date": "20260311", "stck_cntg_hour": "090200", "stck_oprc": "102",
             "stck_hgpr": "104", "stck_lwpr": "101", "stck_prpr": "103",
             "cntg_vol": "300", "acml_tr_pbmn": "3000"},
            {"stck_bsop_date": "20260311", "stck_cntg_hour": "090100", "stck_oprc": "100",
             "stck_hgpr": "103", "stck_lwpr": "100", "stck_prpr": "102",
             "cntg_vol": "200", "acml_tr_pbmn": "1200"},
        ]

    def test_sorted_and_decumulated(self):
        bars = minute_bars_from_domestic(self.rows())
        self.assertEqual(bars["time"], ["090100", "090200"])
        self.assertEqual(bars["cum_value"], [1200.0, 3000.0])
        self.assertEqual(bars["value"], [1200.0, 1800.0])

    def test_drop_forming_removes_last_bar(self):
        bars = minute_bars_from_domestic(self.rows(), drop_forming=True)
        self.assertEqual(bars["time"], ["090100"])

    def test_new_day_restarts_cumulative(self):
        rows = self.rows() + [
            {"stck_bsop_date": "20260312", "stck_cntg_hour": "090100", "stck_oprc": "103",
             "stck_hgpr": "105", "stck_lwpr": "103", "stck_prpr": "104",
             "cntg_vol": "100", "acml_tr_pbmn": "500"},
        ]
        bars = minute_bars_from_domestic(rows)
        self.assertEqual(bars["value"][-1], 500.0)

    def test_per_bar_values_pass_through(self):
        rows = [
            {"stck_bsop_date": "d", "stck_cntg_hour": "0901", "stck_oprc": "1",
             "stck_hgpr": "2", "stck_lwpr": "1", "stck_prpr": "2",
             "cntg_vol": "1", "acml_tr_pbmn": "500"},
            {"stck_bsop_date": "d", "stck_cntg_hour": "0902", "stck_oprc": "2",
             "stck_hgpr": "3", "stck_lwpr": "2", "stck_prpr": "3",
             "cntg_vol": "1", "acml_tr_pbmn": "100"},
        ]
        bars = minute_bars_from_domestic(rows)
        self.assertEqual(bars["value"], [500.0, 100.0])   # 단조 증가가 아니면 그대로

    def test_unknown_fields_raise(self):
        with self.assertRaises(ValueError):
            minute_bars_from_domestic([{"xymd": "20260311", "clos": "1"}])

    def test_check_catches_mixed_dates(self):
        rows = self.rows() + [
            {"stck_bsop_date": "20260310", "stck_cntg_hour": "150000", "stck_oprc": "99",
             "stck_hgpr": "99", "stck_lwpr": "98", "stck_prpr": "99",
             "cntg_vol": "10", "acml_tr_pbmn": "10"},
        ]
        bars = minute_bars_from_domestic(rows)
        problems = check_minute_bars(bars, expect_date="20260311")
        self.assertTrue(any("20260310" in p for p in problems))

    def test_check_clean_bars(self):
        self.assertEqual(check_minute_bars(minute_bars_from_domestic(self.rows())), [])

    def test_check_empty(self):
        self.assertTrue(check_minute_bars({"close": []}))


class TestFutures(unittest.TestCase):
    def test_domestic_uses_reported_basis(self):
        q = index_futures_quote({"futs_prpr": "350.10", "bstp_nmix_prpr": "349.80",
                                 "basis": "0.30", "dprt": "0.12",
                                 "hts_otst_stpl_qty": "410000"})
        self.assertAlmostEqual(q["basis"], 0.30)
        self.assertAlmostEqual(q["disparity"], 0.12)

    def test_domestic_computes_basis_when_missing(self):
        q = index_futures_quote({"futs_prpr": "350.10", "bstp_nmix_prpr": "349.80"})
        self.assertAlmostEqual(q["basis"], 0.30, places=6)

    def test_overseas_change_pct_computed(self):
        q = overseas_futures_quote({"last_price": "20200", "prev_price": "20000",
                                    "proc_date": "20260311", "proc_time": "103000"})
        self.assertAlmostEqual(q["change_pct"], 1.0)
        self.assertEqual(q["asof_time"], "103000")

    def test_overseas_uses_reported_rate(self):
        q = overseas_futures_quote({"last_price": "1", "prev_price": "2",
                                    "prev_diff_rate": "-0.55"})
        self.assertAlmostEqual(q["change_pct"], -0.55)


if __name__ == "__main__":
    unittest.main()
