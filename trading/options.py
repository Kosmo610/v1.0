"""옵션 가격·그릭스·내재변동성 — Black-Scholes-Merton, 순수 표준 라이브러리.

부호와 단위 규약(이걸 틀리면 숫자가 그럴듯해 보여도 전부 어긋난다):

- 변동성 `sigma`, 금리 `r`, 배당수익률 `q`는 **연율 소수**다 (20% → 0.20).
- 만기 `t`는 **연 단위**다 (30일 → 30/365).
- `vega`, `theta`, `rho`는 수학적 정의 그대로 **연/1.0 단위**로 돌려준다. 트레이더가 흔히
  보는 "1%당 베가", "하루당 세타"는 `scaled_greeks()`로 변환해서 쓴다. 두 단위를 섞어
  쓰는 것이 이 영역에서 가장 흔한 실수다.
- `theta`는 시간이 흐를수록 잃는 값이므로 롱 포지션에서 보통 **음수**다.

미국식 조기행사 프리미엄은 반영하지 않는다. 배당 없는 미국식 콜은 유럽식과 같은 값이라
문제없지만, 배당주 콜과 깊은 ITM 풋은 이 모델이 과소평가한다는 점을 감안해야 한다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal, Optional

OptionType = Literal["call", "put"]

_SQRT_2PI = math.sqrt(2 * math.pi)

# IV 탐색 구간. 연 500% 변동성을 넘는 호가는 정상 시장에서 나오지 않는다.
_IV_LO = 1e-6
_IV_HI = 5.0


def norm_cdf(x: float) -> float:
    """표준정규 누적분포."""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def norm_pdf(x: float) -> float:
    """표준정규 확률밀도."""
    return math.exp(-0.5 * x * x) / _SQRT_2PI


def _validate(s: float, k: float, t: float, sigma: float) -> None:
    if s <= 0:
        raise ValueError(f"기초자산 가격은 양수여야 합니다 (받은 값: {s})")
    if k <= 0:
        raise ValueError(f"행사가는 양수여야 합니다 (받은 값: {k})")
    if t < 0:
        raise ValueError(f"만기는 음수일 수 없습니다 (받은 값: {t})")
    if sigma < 0:
        raise ValueError(f"변동성은 음수일 수 없습니다 (받은 값: {sigma})")


def d1_d2(
    s: float, k: float, t: float, r: float, sigma: float, q: float = 0.0
) -> tuple[float, float]:
    """BSM의 d1, d2. `t*sigma`가 0이면 정의되지 않으므로 호출 전에 걸러야 한다."""
    vol_t = sigma * math.sqrt(t)
    d1 = (math.log(s / k) + (r - q + 0.5 * sigma * sigma) * t) / vol_t
    return d1, d1 - vol_t


def _degenerate_price(
    s: float, k: float, t: float, r: float, q: float, option_type: OptionType
) -> float:
    """만기 도달 또는 변동성 0 — 확정된 현금흐름의 현재가치."""
    forward = s * math.exp(-q * t)
    strike_pv = k * math.exp(-r * t)
    if option_type == "call":
        return max(forward - strike_pv, 0.0)
    return max(strike_pv - forward, 0.0)


def bs_price(
    s: float,
    k: float,
    t: float,
    r: float,
    sigma: float,
    option_type: OptionType = "call",
    q: float = 0.0,
) -> float:
    """유럽식 옵션 이론가."""
    _validate(s, k, t, sigma)
    if option_type not in ("call", "put"):
        raise ValueError(f"option_type은 'call' 또는 'put'이어야 합니다 (받은 값: {option_type!r})")
    if t == 0 or sigma == 0:
        return _degenerate_price(s, k, t, r, q, option_type)

    d1, d2 = d1_d2(s, k, t, r, sigma, q)
    disc_s = s * math.exp(-q * t)
    disc_k = k * math.exp(-r * t)
    if option_type == "call":
        return disc_s * norm_cdf(d1) - disc_k * norm_cdf(d2)
    return disc_k * norm_cdf(-d2) - disc_s * norm_cdf(-d1)


@dataclass(frozen=True)
class Greeks:
    """수학적 정의 그대로의 그릭스 (연/1.0 단위). 표시용 변환은 `scaled_greeks()`."""

    price: float
    delta: float
    gamma: float
    vega: float
    theta: float
    rho: float
    vanna: float
    volga: float


def greeks(
    s: float,
    k: float,
    t: float,
    r: float,
    sigma: float,
    option_type: OptionType = "call",
    q: float = 0.0,
) -> Greeks:
    """전체 그릭스.

    vanna(= ∂delta/∂sigma)와 volga(= ∂vega/∂sigma)는 스큐가 가파른 종목에서 헤지 오차를
    설명해준다. 스큐가 큰데 vanna가 크면 기초자산이 움직일 때 델타가 예상보다 크게 틀어진다.
    """
    _validate(s, k, t, sigma)
    price = bs_price(s, k, t, r, sigma, option_type, q)

    if t == 0 or sigma == 0:
        # 만기 시점에는 델타가 계단함수가 되고 나머지 그릭스는 정의되지 않는다(0으로 둔다).
        itm = (s > k) if option_type == "call" else (s < k)
        delta = (1.0 if option_type == "call" else -1.0) if itm else 0.0
        return Greeks(price, delta, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    d1, d2 = d1_d2(s, k, t, r, sigma, q)
    sqrt_t = math.sqrt(t)
    disc_q = math.exp(-q * t)
    disc_r = math.exp(-r * t)
    pdf_d1 = norm_pdf(d1)

    gamma = disc_q * pdf_d1 / (s * sigma * sqrt_t)
    vega = s * disc_q * pdf_d1 * sqrt_t
    vanna = -disc_q * pdf_d1 * d2 / sigma
    volga = vega * d1 * d2 / sigma

    common_theta = -s * disc_q * pdf_d1 * sigma / (2 * sqrt_t)
    if option_type == "call":
        delta = disc_q * norm_cdf(d1)
        theta = common_theta - r * k * disc_r * norm_cdf(d2) + q * s * disc_q * norm_cdf(d1)
        rho = k * t * disc_r * norm_cdf(d2)
    else:
        delta = disc_q * (norm_cdf(d1) - 1.0)
        theta = common_theta + r * k * disc_r * norm_cdf(-d2) - q * s * disc_q * norm_cdf(-d1)
        rho = -k * t * disc_r * norm_cdf(-d2)

    return Greeks(price, delta, gamma, vega, theta, rho, vanna, volga)


def scaled_greeks(g: Greeks, days_per_year: int = 365) -> dict[str, float]:
    """트레이더 관례 단위로 변환.

    - `vega_per_1pct`: 변동성 1%p 상승 시 가격 변화
    - `theta_per_day`: 하루 경과 시 가격 변화 (롱이면 보통 음수)
    - `rho_per_1pct`: 금리 1%p 상승 시 가격 변화
    """
    return {
        "price": g.price,
        "delta": g.delta,
        "gamma": g.gamma,
        "vega_per_1pct": g.vega / 100.0,
        "theta_per_day": g.theta / days_per_year,
        "rho_per_1pct": g.rho / 100.0,
        "vanna": g.vanna,
        "volga": g.volga,
    }


def price_bounds(
    s: float, k: float, t: float, r: float, option_type: OptionType, q: float = 0.0
) -> tuple[float, float]:
    """무차익 가격 상·하한. 시장가가 이 밖이면 IV는 존재하지 않는다."""
    disc_s = s * math.exp(-q * t)
    disc_k = k * math.exp(-r * t)
    if option_type == "call":
        return max(disc_s - disc_k, 0.0), disc_s
    return max(disc_k - disc_s, 0.0), disc_k


def implied_volatility(
    market_price: float,
    s: float,
    k: float,
    t: float,
    r: float,
    option_type: OptionType = "call",
    q: float = 0.0,
    tol: float = 1e-8,
    max_iter: int = 100,
) -> Optional[float]:
    """시장가에서 내재변동성을 역산한다.

    이분법으로 구간을 항상 유지한 채 뉴턴 스텝을 시도하는 혼합 방식이다. 순수 뉴턴은 깊은
    OTM에서 베가가 0에 가까워지며 발산하는데, 실전 체인에는 그런 행사가가 늘 섞여 있다.

    `tol`은 **가격이 아니라 sigma 구간 폭**의 허용치다. 가격 오차로 수렴을 판정하면
    베가가 작은 구간에서 sigma 오차가 크게 남는다 — 가격 오차 1e-8이 sigma 오차 1e-3에
    대응하는 일이 실제로 생긴다.

    해가 없으면 `None`을 돌려준다. 만기 도달, 무차익 범위 밖의 호가(유동성 없는 행사가의
    허수 호가에서 흔하다), 탐색 상한 초과가 그런 경우다. **`None`을 0이나 임의값으로
    대체하면 안 된다** — 스큐 곡선이 조용히 왜곡된다.
    """
    _validate(s, k, t, 0.0)
    if market_price <= 0 or t <= 0:
        return None

    price_eps = 1e-10
    lo_bound, hi_bound = price_bounds(s, k, t, r, option_type, q)
    # 경계에 딱 붙은 호가는 각각 sigma→0, sigma→∞의 극한이라 유한한 해가 없다.
    if market_price <= lo_bound + price_eps or market_price >= hi_bound - price_eps:
        return None

    lo, hi = _IV_LO, _IV_HI
    if bs_price(s, k, t, r, hi, option_type, q) < market_price:
        return None  # 탐색 상한(500%)으로도 시장가에 못 미친다

    sigma = 0.25  # 미국 대형주 IV의 통상적 출발점
    for _ in range(max_iter):
        diff = bs_price(s, k, t, r, sigma, option_type, q) - market_price
        if diff == 0:
            return sigma

        # 가격은 sigma에 대해 단조증가하므로 이 갱신이 구간 불변식을 유지한다.
        if diff > 0:
            hi = sigma
        else:
            lo = sigma
        if hi - lo < tol:
            return 0.5 * (lo + hi)

        v = greeks(s, k, t, r, sigma, option_type, q).vega
        step = sigma - diff / v if v > 1e-12 else None
        # 뉴턴 스텝이 구간을 벗어나면 신뢰할 수 없으므로 이분법으로 되돌린다.
        sigma = step if step is not None and lo < step < hi else 0.5 * (lo + hi)

    return 0.5 * (lo + hi)


def put_call_parity_gap(
    call_price: float,
    put_price: float,
    s: float,
    k: float,
    t: float,
    r: float,
    q: float = 0.0,
) -> float:
    """풋콜패리티 잔차: (C - P) - (Se^{-qT} - Ke^{-rT}).

    0에서 크게 벗어나면 데이터가 의심스럽다는 신호다 — 체결 시각이 어긋난 호가를 섞었거나,
    배당·금리 가정이 틀렸거나, 한쪽 다리가 유동성 없는 허수 호가인 경우다. 차익거래
    기회라고 결론짓기 전에 **데이터부터 의심하는 것이 맞다.**
    """
    return (call_price - put_price) - (s * math.exp(-q * t) - k * math.exp(-r * t))


def year_fraction(days: float, basis: int = 365) -> float:
    """일수 → 연 단위. 옵션 만기는 달력일 기준(365)이 관례다."""
    if days < 0:
        raise ValueError("만기까지 남은 일수는 음수일 수 없습니다")
    return days / basis


def expected_move(s: float, sigma: float, t: float, num_std: float = 1.0) -> float:
    """변동성이 함의하는 만기까지의 예상 변동폭 (±달러).

    1 표준편차 기준이므로 만기에 이 범위 안에 머물 확률은 약 68%다. 이 값은 로그정규
    분포를 전제로 하며, 실적 발표처럼 점프가 예상되는 구간에서는 실제 분포가 훨씬
    두꺼운 꼬리를 갖는다.
    """
    if t < 0:
        raise ValueError("만기는 음수일 수 없습니다")
    return s * sigma * math.sqrt(t) * num_std


def straddle_implied_move(
    call_price: float, put_price: float, s: float
) -> dict[str, float]:
    """ATM 스트래들 가격이 함의하는 예상 변동폭.

    실적 발표 전 "시장이 몇 % 움직인다고 보고 있는가"를 읽는 가장 직접적인 방법이다.
    ATM에 가장 가까운 행사가의 콜·풋 합계를 쓴다.
    """
    if s <= 0:
        raise ValueError("기초자산 가격은 양수여야 합니다")
    total = call_price + put_price
    return {
        "move_dollars": total,
        "move_percent": total / s * 100,
        "upper": s + total,
        "lower": s - total,
    }
