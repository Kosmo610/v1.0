"""옵션체인 분석 검증.

이론가로 합성 체인을 만들고 IV를 되짚어 원래 값이 복원되는지 확인한다. 실제 벤더 데이터로는
정답을 모르므로 회귀 검증이 불가능하다.
"""

import unittest

from trading.chains import (
    Contract,
    atm_strike,
    enrich_chain,
    gamma_exposure,
    iv_smile,
    max_pain,
    open_interest_walls,
    put_call_ratio,
    risk_reversal_25d,
    term_structure,
)
from trading.options import bs_price

SPOT = 100.0
RATE = 0.045


def make_contract(
    strike: float,
    option_type: str,
    dte: float,
    iv: float,
    *,
    expiry: str = "2026-09-18",
    oi: int = 500,
    volume: int = 100,
    spread: float = 0.02,
    vendor_iv=None,
) -> Contract:
    """이론가 기준으로 좁은 호가를 붙인 계약을 만든다 (중간가 = 이론가)."""
    px = bs_price(SPOT, strike, dte / 365, RATE, iv, option_type)
    return Contract(
        strike=strike,
        option_type=option_type,  # type: ignore[arg-type]
        days_to_expiry=dte,
        expiry=expiry,
        bid=px * (1 - spread / 2),
        ask=px * (1 + spread / 2),
        last=px,
        volume=volume,
        open_interest=oi,
        vendor_iv=vendor_iv,
    )


class TestContract(unittest.TestCase):
    def test_mid_from_bid_ask(self):
        c = Contract(100, "call", 30, bid=4.0, ask=6.0)
        self.assertAlmostEqual(c.mid, 5.0, places=12)

    def test_mid_falls_back_to_last(self):
        c = Contract(100, "call", 30, bid=0, ask=0, last=4.2)
        self.assertAlmostEqual(c.mid, 4.2, places=12)

    def test_mid_none_when_no_data(self):
        self.assertIsNone(Contract(100, "call", 30).mid)
        self.assertIsNone(Contract(100, "call", 30, bid=0, ask=0, last=0).mid)

    def test_spread_pct(self):
        c = Contract(100, "call", 30, bid=4.0, ask=6.0)
        self.assertAlmostEqual(c.spread_pct, 40.0, places=12)

    def test_liquidity_filter_rejects_wide_spread(self):
        wide = Contract(100, "call", 30, bid=1.0, ask=9.0, open_interest=1000)
        self.assertFalse(wide.is_liquid())

    def test_liquidity_filter_rejects_thin_oi(self):
        thin = Contract(100, "call", 30, bid=4.9, ask=5.1, open_interest=1)
        self.assertFalse(thin.is_liquid())

    def test_liquidity_filter_accepts_good_contract(self):
        good = Contract(100, "call", 30, bid=4.9, ask=5.1, open_interest=500)
        self.assertTrue(good.is_liquid())


class TestFromDict(unittest.TestCase):
    def test_common_aliases(self):
        c = Contract.from_dict(
            {
                "strikePrice": "105",
                "contract_type": "CALL",
                "daysToExpiration": 21,
                "expiration_date": "2026-09-18",
                "bid": "2.10",
                "ask": "2.20",
                "openInterest": "1500",
                "volume": "300",
                "impliedVolatility": "0.28",
            }
        )
        self.assertEqual(c.strike, 105.0)
        self.assertEqual(c.option_type, "call")
        self.assertEqual(c.days_to_expiry, 21.0)
        self.assertEqual(c.open_interest, 1500)
        self.assertAlmostEqual(c.vendor_iv, 0.28, places=12)

    def test_put_alias(self):
        c = Contract.from_dict({"strike": 90, "type": "P", "dte": 7})
        self.assertEqual(c.option_type, "put")

    def test_rejects_unknown_type(self):
        with self.assertRaises(ValueError):
            Contract.from_dict({"strike": 90, "type": "swap", "dte": 7})

    def test_requires_strike_and_dte(self):
        with self.assertRaises(ValueError):
            Contract.from_dict({"type": "call"})

    def test_garbage_numeric_becomes_none(self):
        c = Contract.from_dict({"strike": 90, "type": "call", "dte": 7, "bid": "N/A"})
        self.assertIsNone(c.bid)


class TestEnrichChain(unittest.TestCase):
    def test_recovers_known_iv(self):
        true_iv = 0.32
        contracts = [
            make_contract(k, t, 30, true_iv)
            for k in (85, 95, 100, 105, 115)
            for t in ("call", "put")
        ]
        enriched = enrich_chain(contracts, SPOT, RATE)
        self.assertEqual(len(enriched), 10)
        for e in enriched:
            self.assertIsNotNone(e.iv, f"IV 역산 실패: {e.contract.strike} {e.contract.option_type}")
            self.assertAlmostEqual(e.iv, true_iv, places=4)
            self.assertIsNotNone(e.greeks)

    def test_liquidity_filter_drops_contracts(self):
        good = make_contract(100, "call", 30, 0.3)
        bad = make_contract(100, "put", 30, 0.3, oi=0, spread=0.9)
        enriched = enrich_chain([good, bad], SPOT, RATE, liquid_only=True)
        self.assertEqual(len(enriched), 1)
        self.assertEqual(enriched[0].contract.option_type, "call")

    def test_liquid_only_false_keeps_everything(self):
        good = make_contract(100, "call", 30, 0.3)
        bad = make_contract(100, "put", 30, 0.3, oi=0, spread=0.9)
        self.assertEqual(len(enrich_chain([good, bad], SPOT, RATE, liquid_only=False)), 2)

    def test_flags_vendor_iv_mismatch(self):
        c = make_contract(100, "call", 30, 0.30, vendor_iv=0.50)
        e = enrich_chain([c], SPOT, RATE)[0]
        self.assertTrue(any("벤더 IV" in n for n in e.notes), e.notes)

    def test_no_note_when_vendor_iv_agrees(self):
        c = make_contract(100, "call", 30, 0.30, vendor_iv=0.30)
        e = enrich_chain([c], SPOT, RATE)[0]
        self.assertEqual(e.notes, [])

    def test_missing_quote_is_recorded(self):
        c = Contract(100, "call", 30, bid=None, ask=None, last=None, open_interest=500)
        e = enrich_chain([c], SPOT, RATE, liquid_only=False)[0]
        self.assertIsNone(e.iv)
        self.assertTrue(any("호가" in n for n in e.notes))

    def test_rejects_bad_spot(self):
        with self.assertRaises(ValueError):
            enrich_chain([], -1.0)


class TestSmileAndSkew(unittest.TestCase):
    def _skewed_chain(self):
        """OTM 풋의 IV가 높은 전형적인 주식 스큐를 만든다."""
        contracts = []
        for k in range(70, 131, 5):
            iv = 0.30 + max(0.0, (100 - k)) * 0.002  # 행사가가 낮을수록 IV 상승
            contracts.append(make_contract(k, "call", 45, iv))
            contracts.append(make_contract(k, "put", 45, iv))
        return contracts

    def test_smile_sorted_by_strike(self):
        enriched = enrich_chain(self._skewed_chain(), SPOT, RATE)
        smile = iv_smile(enriched)
        for side in ("call", "put"):
            strikes = [k for k, _ in smile[side]]
            self.assertEqual(strikes, sorted(strikes))
            self.assertTrue(strikes)

    def test_smile_reproduces_input_skew(self):
        enriched = enrich_chain(self._skewed_chain(), SPOT, RATE)
        puts = dict(iv_smile(enriched)["put"])
        self.assertGreater(puts[80], puts[100])  # 저행사가 IV가 더 높아야 한다

    def test_risk_reversal_positive_for_equity_skew(self):
        enriched = enrich_chain(self._skewed_chain(), SPOT, RATE)
        rr = risk_reversal_25d(enriched)
        self.assertIsNotNone(rr)
        self.assertGreater(rr["risk_reversal"], 0)

    def test_risk_reversal_picks_near_25_delta(self):
        enriched = enrich_chain(self._skewed_chain(), SPOT, RATE)
        rr = risk_reversal_25d(enriched)
        self.assertLess(abs(abs(rr["put_delta"]) - 0.25), 0.15)
        self.assertLess(abs(rr["call_delta"] - 0.25), 0.15)

    def test_delta_gap_reported(self):
        enriched = enrich_chain(self._skewed_chain(), SPOT, RATE)
        rr = risk_reversal_25d(enriched)
        expected = max(abs(abs(rr["put_delta"]) - 0.25), abs(rr["call_delta"] - 0.25))
        self.assertAlmostEqual(rr["delta_gap"], expected, places=12)

    def test_delta_gap_large_on_coarse_strike_grid(self):
        """행사가 간격이 넓고 만기가 짧으면 25델타 근처 계약이 없다 — 그걸 알려줘야 한다."""
        coarse = [
            make_contract(k, t, 5, 0.30)
            for k in (60, 100, 140)
            for t in ("call", "put")
        ]
        rr = risk_reversal_25d(enrich_chain(coarse, SPOT, RATE, liquid_only=False))
        self.assertGreater(rr["delta_gap"], 0.05)

    def test_risk_reversal_none_without_both_sides(self):
        calls = [make_contract(100, "call", 45, 0.3)]
        self.assertIsNone(risk_reversal_25d(enrich_chain(calls, SPOT, RATE)))

    def _two_expiry_chain(self):
        """만기별로 IV 수준이 다른 체인. 섞으면 스큐가 아니라 기간구조가 나온다."""
        near = [
            make_contract(k, t, 7, 0.60, expiry="NEAR")
            for k in range(80, 121, 5)
            for t in ("call", "put")
        ]
        far = [
            make_contract(k, t, 90, 0.25, expiry="FAR")
            for k in range(80, 121, 5)
            for t in ("call", "put")
        ]
        return enrich_chain(near + far, SPOT, RATE)

    def test_risk_reversal_rejects_mixed_expiries(self):
        with self.assertRaises(ValueError) as ctx:
            risk_reversal_25d(self._two_expiry_chain())
        self.assertIn("만기", str(ctx.exception))

    def test_risk_reversal_accepts_explicit_expiry(self):
        rr = risk_reversal_25d(self._two_expiry_chain(), expiry="NEAR")
        self.assertIsNotNone(rr)
        # 평평한 스큐로 만들었으므로 근월물 IV 수준(60%) 근처에서 잡혀야 한다
        self.assertAlmostEqual(rr["put_iv"], 0.60, places=2)
        self.assertAlmostEqual(rr["call_iv"], 0.60, places=2)

    def test_smile_rejects_mixed_expiries(self):
        with self.assertRaises(ValueError):
            iv_smile(self._two_expiry_chain())

    def test_smile_accepts_explicit_expiry(self):
        smile = iv_smile(self._two_expiry_chain(), expiry="FAR")
        self.assertTrue(smile["call"])
        for _, iv in smile["call"]:
            self.assertAlmostEqual(iv, 0.25, places=3)

    def test_single_expiry_chain_needs_no_argument(self):
        # 만기가 하나뿐이면 인자 없이도 동작해야 한다
        one = enrich_chain(
            [make_contract(k, t, 45, 0.3) for k in (90, 100, 110) for t in ("call", "put")],
            SPOT,
            RATE,
        )
        self.assertIsNotNone(risk_reversal_25d(one))
        self.assertTrue(iv_smile(one)["call"])

    def test_flat_skew_gives_near_zero_risk_reversal(self):
        flat = [
            make_contract(k, t, 45, 0.30)
            for k in range(70, 131, 5)
            for t in ("call", "put")
        ]
        rr = risk_reversal_25d(enrich_chain(flat, SPOT, RATE))
        self.assertLess(abs(rr["risk_reversal"]), 0.01)


class TestTermStructure(unittest.TestCase):
    def _two_expiries(self):
        near = [
            make_contract(k, t, 7, 0.45, expiry="2026-08-21")
            for k in (95, 100, 105)
            for t in ("call", "put")
        ]
        far = [
            make_contract(k, t, 60, 0.28, expiry="2026-10-16")
            for k in (95, 100, 105)
            for t in ("call", "put")
        ]
        return near + far

    def test_sorted_by_dte(self):
        rows = term_structure(enrich_chain(self._two_expiries(), SPOT, RATE), SPOT)
        self.assertEqual([r["days_to_expiry"] for r in rows], [7.0, 60.0])

    def test_recovers_input_ivs(self):
        rows = term_structure(enrich_chain(self._two_expiries(), SPOT, RATE), SPOT)
        self.assertAlmostEqual(rows[0]["atm_iv"], 0.45, places=3)
        self.assertAlmostEqual(rows[1]["atm_iv"], 0.28, places=3)

    def test_detects_backwardation(self):
        rows = term_structure(enrich_chain(self._two_expiries(), SPOT, RATE), SPOT)
        self.assertGreater(rows[0]["atm_iv"], rows[1]["atm_iv"])

    def test_atm_strike_selected(self):
        rows = term_structure(enrich_chain(self._two_expiries(), SPOT, RATE), SPOT)
        self.assertEqual(rows[0]["atm_strike"], 100.0)


class TestMaxPain(unittest.TestCase):
    def _chain(self):
        return [
            Contract(90, "call", 30, open_interest=10),
            Contract(100, "call", 30, open_interest=100),
            Contract(120, "call", 30, open_interest=50),
            Contract(100, "put", 30, open_interest=100),
            Contract(80, "put", 30, open_interest=50),
        ]

    def test_hand_computed_minimum(self):
        """행사가 100에서 콜 K=90의 내재가치 10*10만 남는다 → 10 * 10 * 100주 = 10,000달러."""
        r = max_pain(self._chain())
        self.assertEqual(r["max_pain_strike"], 100.0)
        self.assertAlmostEqual(r["total_value_at_strike"], 10000.0, places=6)

    def test_profile_covers_all_strikes(self):
        r = max_pain(self._chain())
        self.assertEqual([k for k, _ in r["profile"]], [80.0, 90.0, 100.0, 120.0])

    def test_ignores_zero_open_interest(self):
        chain = self._chain() + [Contract(500, "call", 30, open_interest=0)]
        self.assertEqual(max_pain(chain)["max_pain_strike"], 100.0)

    def test_none_for_empty_chain(self):
        self.assertIsNone(max_pain([]))
        self.assertIsNone(max_pain([Contract(100, "call", 30, open_interest=0)]))


class TestPutCallRatio(unittest.TestCase):
    def test_known_ratios(self):
        chain = [
            Contract(100, "call", 30, volume=200, open_interest=1000),
            Contract(100, "put", 30, volume=300, open_interest=2000),
        ]
        r = put_call_ratio(chain)
        self.assertAlmostEqual(r["volume_ratio"], 1.5, places=12)
        self.assertAlmostEqual(r["oi_ratio"], 2.0, places=12)

    def test_none_when_no_calls(self):
        r = put_call_ratio([Contract(100, "put", 30, volume=10, open_interest=10)])
        self.assertIsNone(r["volume_ratio"])
        self.assertIsNone(r["oi_ratio"])

    def test_expiry_filter(self):
        chain = [
            Contract(100, "call", 7, expiry="A", volume=100),
            Contract(100, "put", 7, expiry="A", volume=100),
            Contract(100, "put", 30, expiry="B", volume=900),
        ]
        self.assertAlmostEqual(put_call_ratio(chain, expiry="A")["volume_ratio"], 1.0)


class TestOIWalls(unittest.TestCase):
    def test_ranked_descending(self):
        chain = [
            Contract(100, "call", 30, open_interest=500),
            Contract(110, "call", 30, open_interest=900),
            Contract(120, "call", 30, open_interest=100),
            Contract(90, "put", 30, open_interest=700),
        ]
        walls = open_interest_walls(chain, top_n=2)
        self.assertEqual(walls["call"], [(110.0, 900), (100.0, 500)])
        self.assertEqual(walls["put"], [(90.0, 700)])

    def test_aggregates_duplicate_strikes(self):
        chain = [
            Contract(100, "call", 7, expiry="A", open_interest=300),
            Contract(100, "call", 30, expiry="B", open_interest=400),
        ]
        self.assertEqual(open_interest_walls(chain)["call"], [(100.0, 700)])


class TestGammaExposure(unittest.TestCase):
    def test_calls_only_is_positive(self):
        calls = [make_contract(k, "call", 30, 0.3) for k in (95, 100, 105)]
        gex = gamma_exposure(enrich_chain(calls, SPOT, RATE), SPOT)
        self.assertGreater(gex["total_gex"], 0)
        self.assertEqual(gex["regime"], "positive")

    def test_puts_only_is_negative(self):
        puts = [make_contract(k, "put", 30, 0.3) for k in (95, 100, 105)]
        gex = gamma_exposure(enrich_chain(puts, SPOT, RATE), SPOT)
        self.assertLess(gex["total_gex"], 0)
        self.assertEqual(gex["regime"], "negative")

    def test_symmetric_chain_cancels(self):
        chain = [
            make_contract(k, t, 30, 0.3, oi=500)
            for k in (95, 100, 105)
            for t in ("call", "put")
        ]
        gex = gamma_exposure(enrich_chain(chain, SPOT, RATE), SPOT)
        # 콜·풋의 감마가 같으므로 동일 미결제약정이면 상쇄된다
        self.assertAlmostEqual(gex["total_gex"], 0.0, places=6)

    def test_by_strike_sorted(self):
        chain = [make_contract(k, "call", 30, 0.3) for k in (105, 95, 100)]
        gex = gamma_exposure(enrich_chain(chain, SPOT, RATE), SPOT)
        strikes = [k for k, _ in gex["by_strike"]]
        self.assertEqual(strikes, sorted(strikes))

    def test_rejects_bad_spot(self):
        with self.assertRaises(ValueError):
            gamma_exposure([], 0.0)


class TestATMStrike(unittest.TestCase):
    def test_nearest(self):
        self.assertEqual(atm_strike([90, 95, 100, 105], 101.0), 100.0)
        self.assertEqual(atm_strike([90, 95, 100, 105], 104.0), 105.0)

    def test_empty(self):
        self.assertIsNone(atm_strike([], 100.0))


if __name__ == "__main__":
    unittest.main()
