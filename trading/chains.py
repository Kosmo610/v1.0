"""옵션체인 분석 — 스큐, 기간구조, 맥스페인, 감마 노출.

MCP 커넥터가 돌려준 체인을 `Contract` 리스트로 정규화한 뒤 이 모듈에 넘긴다. 벤더마다
필드 이름이 다르므로 `from_dict()`가 흔한 별칭들을 흡수한다.

유동성 필터를 반드시 먼저 걸어야 한다. 미국 체인에는 호가만 걸려 있고 실제로는 체결이
불가능한 행사가가 대량으로 섞여 있는데, 이걸 그대로 넣으면 스큐 곡선과 맥스페인이 모두
왜곡된다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Optional, Sequence

from .options import Greeks, OptionType, greeks, implied_volatility


@dataclass
class Contract:
    """옵션 한 종목. 가격은 달러/주 단위(계약당 100주는 분석 시점에 곱한다)."""

    strike: float
    option_type: OptionType
    days_to_expiry: float
    expiry: str = ""
    bid: Optional[float] = None
    ask: Optional[float] = None
    last: Optional[float] = None
    volume: int = 0
    open_interest: int = 0
    vendor_iv: Optional[float] = None  # 벤더가 준 IV (검증용, 계산은 자체 수행)

    @property
    def mid(self) -> Optional[float]:
        """중간가. 양쪽 호가가 살아있을 때만 유효하고, 없으면 최종체결가로 대체한다."""
        if self.bid is not None and self.ask is not None and self.bid > 0 and self.ask > 0:
            return (self.bid + self.ask) / 2
        return self.last if self.last and self.last > 0 else None

    @property
    def spread_pct(self) -> Optional[float]:
        """중간가 대비 호가 스프레드 비율(%). 유동성의 1차 지표."""
        m = self.mid
        if m is None or self.bid is None or self.ask is None or m <= 0:
            return None
        return (self.ask - self.bid) / m * 100

    def is_liquid(self, max_spread_pct: float = 15.0, min_oi: int = 10) -> bool:
        """실제로 체결 가능한 행사가인지 판단.

        기본값은 대형주 기준이다. 스프레드가 중간가의 15%를 넘으면 진입·청산만으로
        기대수익이 사라지는 구간이라 분석에 넣을 가치가 없다.
        """
        sp = self.spread_pct
        return sp is not None and sp <= max_spread_pct and self.open_interest >= min_oi

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Contract":
        """벤더 응답 dict를 흡수한다. 필드명이 제각각이라 별칭을 폭넓게 받는다."""
        def pick(*names: str) -> Any:
            for n in names:
                if n in raw and raw[n] is not None:
                    return raw[n]
            return None

        raw_type = str(pick("option_type", "type", "contract_type", "side") or "").lower()
        if raw_type.startswith("c"):
            opt_type: OptionType = "call"
        elif raw_type.startswith("p"):
            opt_type = "put"
        else:
            raise ValueError(f"옵션 타입을 알 수 없습니다: {raw_type!r}")

        strike = pick("strike", "strike_price", "strikePrice")
        dte = pick("days_to_expiry", "dte", "daysToExpiration")
        if strike is None or dte is None:
            raise ValueError("strike와 days_to_expiry는 필수입니다")

        return cls(
            strike=float(strike),
            option_type=opt_type,
            days_to_expiry=float(dte),
            expiry=str(pick("expiry", "expiration", "expiration_date") or ""),
            bid=_opt_float(pick("bid")),
            ask=_opt_float(pick("ask")),
            last=_opt_float(pick("last", "last_price", "mark", "close")),
            volume=int(pick("volume") or 0),
            open_interest=int(pick("open_interest", "openInterest", "oi") or 0),
            vendor_iv=_opt_float(pick("implied_volatility", "iv", "impliedVolatility")),
        )


@dataclass
class Enriched:
    """계약 + 자체 계산한 IV/그릭스. `iv`가 None이면 역산 실패(무차익 범위 밖 등)."""

    contract: Contract
    iv: Optional[float] = None
    greeks: Optional[Greeks] = None
    notes: list[str] = field(default_factory=list)


def enrich_chain(
    contracts: Iterable[Contract],
    spot: float,
    r: float = 0.04,
    q: float = 0.0,
    liquid_only: bool = True,
    max_spread_pct: float = 15.0,
    min_oi: int = 10,
) -> list[Enriched]:
    """체인 전체의 IV와 그릭스를 계산한다.

    벤더 IV를 그대로 믿지 않고 중간가에서 직접 역산한다. 벤더마다 금리·배당 가정과 기준
    시각이 달라 값이 갈리기 때문이다. 차이가 크면 `notes`에 기록해 둔다.
    """
    if spot <= 0:
        raise ValueError("기초자산 가격은 양수여야 합니다")

    out: list[Enriched] = []
    for c in contracts:
        if liquid_only and not c.is_liquid(max_spread_pct, min_oi):
            continue
        e = Enriched(contract=c)
        price = c.mid
        if price is None:
            e.notes.append("유효한 호가 없음")
            out.append(e)
            continue

        t = c.days_to_expiry / 365.0
        iv = implied_volatility(price, spot, c.strike, t, r, c.option_type, q)
        if iv is None:
            e.notes.append("IV 역산 실패 (무차익 범위 밖이거나 만기 도달)")
        else:
            e.iv = iv
            e.greeks = greeks(spot, c.strike, t, r, iv, c.option_type, q)
            if c.vendor_iv is not None and abs(iv - c.vendor_iv) > 0.05:
                e.notes.append(
                    f"벤더 IV({c.vendor_iv:.1%})와 {abs(iv - c.vendor_iv):.1%}p 차이 — "
                    "금리/배당 가정 또는 기준시각 불일치 의심"
                )
        out.append(e)
    return out


def atm_strike(strikes: Sequence[float], spot: float) -> Optional[float]:
    """현재가에 가장 가까운 행사가."""
    return min(strikes, key=lambda k: abs(k - spot)) if strikes else None


def _single_expiry(
    enriched: Sequence[Enriched], expiry: Optional[str], func: str
) -> list[Enriched]:
    """단일 만기로 좁힌다. 만기가 섞이면 스큐 지표가 무의미해지므로 조용히 넘기지 않는다.

    서로 다른 만기의 IV를 빼면 스큐가 아니라 기간구조가 섞인 값이 나온다. 숫자는 그럴듯하게
    출력되지만 아무 의미가 없어서 눈으로는 못 잡는다 — 그래서 여기서 명시적으로 막는다.
    """
    if expiry is not None:
        return [e for e in enriched if e.contract.expiry == expiry]
    found = {e.contract.expiry for e in enriched}
    if len(found) > 1:
        raise ValueError(
            f"{func}()에 만기가 {len(found)}개 섞여 있습니다 {sorted(found)}. "
            "만기가 다른 IV를 비교하면 스큐가 아니라 기간구조가 섞입니다. "
            "expiry 인자로 하나를 지정하세요 (만기 간 비교는 term_structure()를 쓰세요)."
        )
    return list(enriched)


def iv_smile(
    enriched: Sequence[Enriched], expiry: Optional[str] = None
) -> dict[str, list[tuple[float, float]]]:
    """단일 만기의 IV 스마일. 콜/풋 각각 (행사가, IV) 쌍을 행사가 오름차순으로 돌려준다."""
    smile: dict[str, list[tuple[float, float]]] = {"call": [], "put": []}
    for e in _single_expiry(enriched, expiry, "iv_smile"):
        if e.iv is None:
            continue
        smile[e.contract.option_type].append((e.contract.strike, e.iv))
    for side in smile:
        smile[side].sort(key=lambda p: p[0])
    return smile


def risk_reversal_25d(
    enriched: Sequence[Enriched], expiry: Optional[str] = None
) -> Optional[dict[str, float]]:
    """25델타 리스크리버설 = IV(25d 풋) - IV(25d 콜). **단일 만기 기준이다.**

    주식 옵션에서는 하방 헤지 수요 때문에 보통 양수다. 이 값이 평소보다 크게 벌어지면
    시장이 하방 리스크를 강하게 가격에 반영하고 있다는 뜻이다. 절대 수치보다 **같은
    종목의 과거 대비 변화**를 봐야 의미가 있다.

    만기가 섞인 입력에 `expiry`를 지정하지 않으면 `ValueError`를 낸다.

    행사가 간격이 넓거나 만기가 짧으면 25델타에 가까운 계약이 아예 없을 수 있다. 그래도
    가장 가까운 것을 고르므로, 반환값의 `delta_gap`(0.25로부터의 최대 편차)을 확인해야
    한다. 이 값이 0.05를 넘으면 "25델타 스큐"라고 부르기 어렵다.
    """
    pool = _single_expiry(enriched, expiry, "risk_reversal_25d")
    puts = [e for e in pool if e.contract.option_type == "put" and e.greeks and e.iv]
    calls = [e for e in pool if e.contract.option_type == "call" and e.greeks and e.iv]
    if not puts or not calls:
        return None

    put_25 = min(puts, key=lambda e: abs(abs(e.greeks.delta) - 0.25))
    call_25 = min(calls, key=lambda e: abs(e.greeks.delta - 0.25))

    delta_gap = max(
        abs(abs(put_25.greeks.delta) - 0.25), abs(call_25.greeks.delta - 0.25)
    )
    return {
        "risk_reversal": put_25.iv - call_25.iv,
        "put_iv": put_25.iv,
        "put_strike": put_25.contract.strike,
        "put_delta": put_25.greeks.delta,
        "call_iv": call_25.iv,
        "call_strike": call_25.contract.strike,
        "call_delta": call_25.greeks.delta,
        "delta_gap": delta_gap,
    }


def term_structure(enriched: Sequence[Enriched], spot: float) -> list[dict[str, float]]:
    """만기별 ATM IV. 만기까지 남은 일수 순으로 정렬한다.

    보통은 우상향(콘탱고)이다. 근월물 IV가 원월물보다 높은 역전(백워데이션)은 임박한
    이벤트나 급락 국면의 신호이며, 캘린더 스프레드 판단의 출발점이 된다.
    """
    by_expiry: dict[str, list[Enriched]] = {}
    for e in enriched:
        if e.iv is not None:
            by_expiry.setdefault(e.contract.expiry, []).append(e)

    rows: list[dict[str, float]] = []
    for expiry, group in by_expiry.items():
        near = min(group, key=lambda e: abs(e.contract.strike - spot))
        # ATM 근처 콜·풋의 IV를 평균 내 한쪽 다리의 호가 왜곡을 줄인다.
        atm_k = near.contract.strike
        at_atm = [e.iv for e in group if e.contract.strike == atm_k and e.iv is not None]
        rows.append(
            {
                "expiry": expiry,
                "days_to_expiry": near.contract.days_to_expiry,
                "atm_strike": atm_k,
                "atm_iv": sum(at_atm) / len(at_atm),
                "num_contracts": len(group),
            }
        )
    rows.sort(key=lambda r: r["days_to_expiry"])
    return rows


def max_pain(contracts: Sequence[Contract], expiry: Optional[str] = None) -> Optional[dict]:
    """맥스페인 — 만기 시 옵션 보유자 전체의 내재가치 합이 최소가 되는 행사가.

    "만기에 이 가격으로 끌린다"는 통념이 따라붙지만 **인과관계의 근거는 약하다**. 미결제
    약정이 어디에 쌓여 있는지 보여주는 참고 지표로만 쓰고, 단독 매매 근거로 삼지 않는다.
    미결제약정은 하루 지연 데이터인 경우가 많다는 점도 감안해야 한다.
    """
    pool = [c for c in contracts if expiry is None or c.expiry == expiry]
    pool = [c for c in pool if c.open_interest > 0]
    if not pool:
        return None

    strikes = sorted({c.strike for c in pool})
    results = []
    for candidate in strikes:
        total = 0.0
        for c in pool:
            if c.option_type == "call":
                total += max(candidate - c.strike, 0.0) * c.open_interest
            else:
                total += max(c.strike - candidate, 0.0) * c.open_interest
        results.append((candidate, total * 100))  # 계약당 100주

    best = min(results, key=lambda p: p[1])
    return {
        "max_pain_strike": best[0],
        "total_value_at_strike": best[1],
        "profile": results,
    }


def put_call_ratio(contracts: Sequence[Contract], expiry: Optional[str] = None) -> dict:
    """풋콜비율 (거래량 기준 / 미결제약정 기준).

    거래량 기준은 당일 심리를, 미결제약정 기준은 누적 포지션을 나타낸다. 1.0을 크게
    넘으면 통상 방어적 심리로 읽지만, 역발상 지표로 해석되는 경우도 많아 방향을 단정할 수 없다.
    """
    pool = [c for c in contracts if expiry is None or c.expiry == expiry]
    call_vol = sum(c.volume for c in pool if c.option_type == "call")
    put_vol = sum(c.volume for c in pool if c.option_type == "put")
    call_oi = sum(c.open_interest for c in pool if c.option_type == "call")
    put_oi = sum(c.open_interest for c in pool if c.option_type == "put")
    return {
        "volume_ratio": put_vol / call_vol if call_vol else None,
        "oi_ratio": put_oi / call_oi if call_oi else None,
        "call_volume": call_vol,
        "put_volume": put_vol,
        "call_oi": call_oi,
        "put_oi": put_oi,
    }


def open_interest_walls(
    contracts: Sequence[Contract], top_n: int = 5, expiry: Optional[str] = None
) -> dict[str, list[tuple[float, int]]]:
    """미결제약정이 가장 두꺼운 행사가들. 저항/지지 후보로 참고한다."""
    pool = [c for c in contracts if expiry is None or c.expiry == expiry]
    out: dict[str, list[tuple[float, int]]] = {}
    for side in ("call", "put"):
        agg: dict[float, int] = {}
        for c in pool:
            if c.option_type == side:
                agg[c.strike] = agg.get(c.strike, 0) + c.open_interest
        out[side] = sorted(agg.items(), key=lambda p: -p[1])[:top_n]
    return out


def gamma_exposure(enriched: Sequence[Enriched], spot: float) -> dict:
    """딜러 감마 노출(GEX) 추정 — 1% 변동당 달러 감마.

    **큰 가정이 하나 깔려 있다**: 딜러가 콜을 롱, 풋을 숏으로 보유한다는 통상적 관례를
    쓴다. 실제 딜러 포지션은 공개되지 않으므로 이 부호는 추정일 뿐이다.

    양(+)의 총 GEX는 딜러 헤지가 변동성을 억제하는 방향(가격 안정)으로, 음(-)은 증폭하는
    방향(추세 가속)으로 작용한다고 해석하는 것이 일반적이다. 어디까지나 정황 지표다.
    """
    if spot <= 0:
        raise ValueError("기초자산 가격은 양수여야 합니다")

    by_strike: dict[float, float] = {}
    total = 0.0
    for e in enriched:
        if e.greeks is None:
            continue
        c = e.contract
        sign = 1.0 if c.option_type == "call" else -1.0
        gex = sign * e.greeks.gamma * c.open_interest * 100 * spot * spot * 0.01
        by_strike[c.strike] = by_strike.get(c.strike, 0.0) + gex
        total += gex

    return {
        "total_gex": total,
        "by_strike": sorted(by_strike.items()),
        "regime": "positive" if total > 0 else "negative",
    }


def _opt_float(v: Any) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None
