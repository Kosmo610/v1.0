"""레버리지 상품(SOXL·GDXU 등)의 복리 효과 계산 — 순수 표준 라이브러리.

**이 모듈이 존재하는 이유.** SOXL 같은 상품은 "반도체 지수의 3배"가 아니라 **"반도체 지수
하루 등락의 3배"**다. 하루치를 3배로 맞추고 매일 다시 맞추기 때문에, 이틀 이상 들고 있으면
구간 수익률은 지수 구간 수익률의 3배가 **아니게 된다.** 이 차이는 보유 일수와 흔들림의
크기에 따라 커지므로, 3~10일 보유를 전제하는 매매에서는 진입 전에 반드시 계산해야 한다.

**"레버리지는 오래 들면 무조건 녹는다"는 틀린 말이다.** 한 방향으로 꾸준히 오르면 복리가
유리하게 작동해서 3배보다 **더** 번다. 불리해지는 건 오르내리며 제자리로 오는 구간이다.
그래서 이 모듈의 중심 함수 이름은 `decay`(감쇠)가 아니라 `compounding_gap`(복리 차이)이고,
부호는 양수·음수 둘 다 나온다. 방향을 미리 단정하지 않기 위해서다.

숫자로 확인해보면 바로 보인다 (3배, 비용 0 가정):

| 기초지수 경로 | 기초 구간수익 | 명목 3배 | 실제 일일리셋 |
|---|---|---|---|
| +10% 뒤 원위치(-9.09%) | 0.00% | 0.00% | **-5.45%** |
| +10% 두 번 | +21.00% | +63.00% | **+69.00%** |

**이 모듈이 계산하지 않는 것:**

- 실제 상품의 보수(운용보수·차입비용)는 `daily_cost_pct`로 직접 넣어야 한다. 기본값 0은
  "비용 없는 이상적인 펀드"이고, 실제 상품은 이보다 나쁘다. 상품별 보수율은 발행사
  페이지에서 확인해서 넣을 것 — 이 모듈은 숫자를 모른다.
- 추적오차(펀드가 목표 배수를 못 맞추는 정도)는 `tracking_check()`로 **사후 측정**만 한다.
  예측하지 않는다.
- **GDXU는 ETF가 아니라 ETN(발행사가 갚기로 한 증권)으로 알려져 있다.** ETN이면 발행사
  신용위험과 조기상환 조항이 붙는데 이 모듈은 그걸 모델링하지 않는다. 매매 전에 발행사
  공식 페이지에서 직접 확인할 것.
"""

from __future__ import annotations

import math
from typing import Optional, Sequence

Series = list[Optional[float]]

# 연간 거래일 수. 변동성을 연율에서 일별로 바꿀 때 쓴다.
TRADING_DAYS = 252


def _check_leverage(leverage: float) -> None:
    if leverage == 0:
        raise ValueError("leverage는 0이 될 수 없습니다")


def _check_closes(closes: Sequence[float]) -> None:
    if len(closes) < 2:
        raise ValueError("종가가 2개 미만이라 계산할 수 없습니다")
    if any(c <= 0 for c in closes):
        raise ValueError("종가에 0 이하 값이 있습니다")


def daily_reset_path(
    closes: Sequence[float],
    leverage: float,
    *,
    daily_cost_pct: float = 0.0,
    start_value: float = 1.0,
) -> list[float]:
    """기초지수 종가로 "매일 배수를 다시 맞추는 이상적인 상품"의 가치 경로를 만든다.

    계산은 하루씩 이것만 반복한다::

        가치[t] = 가치[t-1] * (1 + 배수 * 기초하루등락[t] - 하루비용)

    입력과 **같은 길이**를 돌려주고 첫 값은 `start_value`다. 따라서 `closes[i]`와
    `daily_reset_path(closes, 3)[i]`는 항상 같은 날을 가리킨다.

    **하루에 배수의 역수만큼 떨어지면 가치가 0이 된다.** 3배 상품은 기초가 하루 -33.34%면
    이론상 전액 손실이다. 실제 상품에는 이런 날을 위한 조기 리셋 조항이 있을 수 있지만
    이 모듈은 모르므로, 0 아래로는 내려가지 않게 막고 그 뒤로는 0을 유지한다. 결과가
    0으로 붙어 있으면 그건 계산 오류가 아니라 "그 경로에서는 상품이 없어진다"는 뜻이다.
    """
    _check_leverage(leverage)
    _check_closes(closes)
    if daily_cost_pct < 0:
        raise ValueError("daily_cost_pct는 0 이상이어야 합니다")
    if start_value <= 0:
        raise ValueError("start_value는 0보다 커야 합니다")

    out = [start_value]
    value = start_value
    for i in range(1, len(closes)):
        if value <= 0:
            out.append(0.0)
            continue
        r = closes[i] / closes[i - 1] - 1
        value *= 1 + leverage * r - daily_cost_pct
        value = max(value, 0.0)
        out.append(value)
    return out


def compounding_gap(
    closes: Sequence[float],
    leverage: float,
    *,
    daily_cost_pct: float = 0.0,
) -> dict[str, float]:
    """구간 전체에 대해 "명목 배수"와 "실제 일일리셋"이 얼마나 다른지 계산한다.

    돌려주는 값:

    - `underlying_return` — 기초지수의 구간 수익률
    - `nominal_return` — 그 수익률에 배수만 곱한 값. 사람들이 머릿속으로 기대하는 값이다
    - `actual_return` — 매일 리셋했을 때의 실제 구간 수익률
    - `gap` — `actual_return - nominal_return`. **음수면 기대보다 덜 벌거나 더 잃은 것**,
      양수면 기대보다 더 번 것이다
    - `days` — 계산에 쓴 거래일 수 (봉 수 - 1)

    `gap`의 부호가 방향을 말해준다: 흔들리며 제자리로 오면 음수, 한 방향으로 밀면 양수다.
    """
    path = daily_reset_path(closes, leverage, daily_cost_pct=daily_cost_pct)
    underlying = closes[-1] / closes[0] - 1
    actual = path[-1] / path[0] - 1
    nominal = leverage * underlying
    return {
        "underlying_return": underlying,
        "nominal_return": nominal,
        "actual_return": actual,
        "gap": actual - nominal,
        "days": float(len(closes) - 1),
    }


def rolling_gap(
    closes: Sequence[float],
    leverage: float,
    window: int,
    *,
    daily_cost_pct: float = 0.0,
) -> Series:
    """"이 종목을 `window`일 들고 있었으면 배수 차이가 얼마였나"를 시계열로.

    `i`번 값은 `i - window`일부터 `i`일까지 보유했을 때의 `gap`이다. 워밍업 구간은 `None`
    이라 다른 지표와 같은 인덱스로 대조할 수 있다.

    쓰는 법: 보유 예정 일수(예: 5일)를 `window`에 넣고 최근 값들을 보면, **지금 국면에서
    그 기간 보유가 배수를 얼마나 깎아먹는지**가 과거 실측으로 나온다. 연율 변동성으로
    추정하는 `drag_estimate()`보다 이쪽이 가정이 적다.
    """
    if window < 1:
        raise ValueError("window는 1 이상이어야 합니다")
    _check_closes(closes)
    out: Series = [None] * len(closes)
    for i in range(window, len(closes)):
        out[i] = compounding_gap(
            closes[i - window : i + 1], leverage, daily_cost_pct=daily_cost_pct
        )["gap"]
    return out


def drag_estimate(
    sigma_annual: float,
    leverage: float,
    days: float,
    trading_days: int = TRADING_DAYS,
) -> dict[str, float]:
    """흔들림만으로 생기는 배수 손실을 닫힌식으로 추정한다.

    기초자산이 기하 브라운 운동을 따르고 배수를 **연속적으로** 다시 맞춘다고 두면,
    로그 수익률 사이에 다음 항등식이 성립한다 (Itô 보조정리로 바로 나온다)::

        log(상품) = 배수 * log(기초) - (배수^2 - 배수)/2 * 변동성^2 * 기간

    뒤의 항이 "흔들림 때문에 깎이는 몫"이고 이 함수가 계산하는 값이다. 3배면 계수가
    (9-3)/2 = 3이라 **연율 변동성의 제곱에 3을 곱한 만큼**이 1년치 손실이 된다.

    돌려주는 값:

    - `drag_log` — 위 식의 뒤 항 (로그 단위)
    - `drag_pct` — 같은 값을 손실률로 바꾼 것 (`1 - exp(-drag_log)`)
    - `annual_drag_pct` — 같은 변동성이 1년 이어질 때의 값. 감각용 비교치

    **가정 세 가지를 기억할 것.** (1) 변동성이 그 기간 내내 일정하다, (2) 배수를 연속적으로
    맞춘다(실제는 하루 한 번), (3) 비용이 0이다. 셋 다 실제와 다르므로 이 값은 **크기의
    자릿수를 보는 용도**다. 실측이 필요하면 `rolling_gap()`을 쓸 것.
    """
    _check_leverage(leverage)
    if sigma_annual < 0:
        raise ValueError("sigma_annual은 0 이상이어야 합니다")
    if days < 0:
        raise ValueError("days는 0 이상이어야 합니다")
    if trading_days < 1:
        raise ValueError("trading_days는 1 이상이어야 합니다")

    coeff = (leverage**2 - leverage) / 2
    years = days / trading_days
    drag_log = coeff * sigma_annual**2 * years
    annual_log = coeff * sigma_annual**2
    return {
        "drag_log": drag_log,
        "drag_pct": 1 - math.exp(-drag_log),
        "annual_drag_pct": 1 - math.exp(-annual_log),
    }


def days_until_drag(
    sigma_annual: float,
    leverage: float,
    drag_pct: float,
    trading_days: int = TRADING_DAYS,
) -> Optional[float]:
    """"배수 손실이 `drag_pct`에 닿기까지 며칠인가"를 역산한다.

    `drag_estimate()`를 거꾸로 푼 것이라 가정도 똑같다. 보유 일수 상한을 정할 때
    **근거 있는 숫자 하나**를 얻기 위한 함수다 — "레버리지는 오래 들면 안 된다"를
    "이 변동성에서 2% 깎이는 데 N일"로 바꾼다.

    배수가 1이거나(레버리지 없음) 변동성이 0이면 손실이 생기지 않으므로 `None`이다.
    """
    _check_leverage(leverage)
    if not 0 < drag_pct < 1:
        raise ValueError(f"drag_pct는 0과 1 사이여야 합니다 (받은 값: {drag_pct})")
    coeff = (leverage**2 - leverage) / 2
    if coeff <= 0 or sigma_annual <= 0:
        return None
    drag_log = -math.log(1 - drag_pct)
    return drag_log / (coeff * sigma_annual**2) * trading_days


def tracking_check(
    fund_closes: Sequence[float],
    underlying_closes: Sequence[float],
    leverage: float,
    *,
    daily_cost_pct: float = 0.0,
    tolerance_pct: float = 0.02,
) -> list[str]:
    """실제 상품 종가가 "이상적인 일일리셋"에서 얼마나 벌어졌는지 사후 점검한다.

    두 시계열은 **같은 날짜로 맞춰서** 넣어야 한다 (길이가 다르면 오류). 벌어지는 원인은
    여러 가지다 — 보수, 차입비용, 리밸런싱 체결 비용, 기초지수를 잘못 골랐을 가능성.
    이 함수는 원인을 가르지 않고 **크기만** 알려준다.

    경고 문자열 목록을 돌려주고, 비어 있으면 허용 오차 안이라는 뜻이다.

    가장 흔한 용도는 **기초지수를 제대로 골랐는지 확인**하는 것이다. 차이가 크면 보수
    탓이기 전에 지수가 틀렸을 가능성부터 의심할 것.
    """
    _check_leverage(leverage)
    if len(fund_closes) != len(underlying_closes):
        raise ValueError(
            f"두 시계열의 길이가 다릅니다 (상품 {len(fund_closes)}, 기초 {len(underlying_closes)}). "
            "날짜로 맞춘 뒤에 넣어야 합니다 — 순번으로 맞추면 조용히 틀린 값이 나옵니다."
        )
    if tolerance_pct < 0:
        raise ValueError("tolerance_pct는 0 이상이어야 합니다")
    _check_closes(fund_closes)

    ideal = daily_reset_path(
        underlying_closes, leverage, daily_cost_pct=daily_cost_pct,
        start_value=fund_closes[0],
    )
    out: list[str] = []

    # 1. 구간 끝에서의 누적 차이
    if ideal[-1] > 0:
        diff = fund_closes[-1] / ideal[-1] - 1
        if abs(diff) > tolerance_pct:
            out.append(
                f"구간 끝 기준 실제 상품이 이상적 일일리셋보다 {diff:+.2%} 벌어져 있다. "
                f"(허용 {tolerance_pct:.1%}) 보수·차입비용 탓일 수도 있지만, 먼저 "
                "기초지수를 제대로 골랐는지 확인할 것."
            )

    # 2. 하루 등락의 배수가 실제로 맞는지. 여기가 크게 어긋나면 배수 자체가 틀린 것이다.
    worst = 0.0
    worst_at = -1
    for i in range(1, len(fund_closes)):
        u = underlying_closes[i] / underlying_closes[i - 1] - 1
        f = fund_closes[i] / fund_closes[i - 1] - 1
        err = abs(f - leverage * u)
        if err > worst:
            worst, worst_at = err, i
    if worst > tolerance_pct:
        out.append(
            f"하루 등락이 배수와 가장 크게 어긋난 날의 오차가 {worst:.2%}다 "
            f"(인덱스 {worst_at}). 배수나 기초지수가 틀렸거나, 그날 거래정지·분배락 등 "
            "특이사항이 있었던 것이다."
        )
    return out


def format_leverage_note(
    closes: Sequence[float],
    leverage: float,
    hold_days: int,
    *,
    sigma_annual: Optional[float] = None,
    daily_cost_pct: float = 0.0,
) -> str:
    """진입 전에 읽을 한 문단. 실측(rolling_gap)과 추정(drag_estimate)을 같이 보여준다.

    `sigma_annual`을 안 주면 추정 줄은 생략한다 — 없는 값을 지어내지 않는다.
    """
    if hold_days < 1:
        raise ValueError("hold_days는 1 이상이어야 합니다")

    lines = [f"레버리지 {leverage:g}배 / 보유 예정 {hold_days}일"]

    if len(closes) > hold_days:
        gaps = [g for g in rolling_gap(closes, leverage, hold_days,
                                       daily_cost_pct=daily_cost_pct) if g is not None]
        if gaps:
            ordered = sorted(gaps)
            mid = len(ordered) // 2
            median = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2
            lines.append(
                f"  실측: 이 자료 구간에서 {hold_days}일 보유 시 명목 배수 대비 "
                f"중앙값 {median:+.2%} (최악 {ordered[0]:+.2%}, 최선 {ordered[-1]:+.2%})"
            )
    else:
        lines.append(f"  실측: 봉이 {hold_days + 1}개 미만이라 계산 불가")

    if sigma_annual is not None:
        est = drag_estimate(sigma_annual, leverage, hold_days)
        lines.append(
            f"  추정: 연율 변동성 {sigma_annual:.0%} 가정 시 {hold_days}일에 "
            f"{est['drag_pct']:.2%} (1년이면 {est['annual_drag_pct']:.1%})"
        )
        lines.append("        ※ 변동성 일정·연속 리셋·비용 0 가정이다. 자릿수만 볼 것.")

    lines.append(
        "  이 차이는 방향이 맞아도 발생한다. 오르내리며 제자리면 손해, "
        "한 방향으로 밀면 이득이다."
    )
    return "\n".join(lines)
