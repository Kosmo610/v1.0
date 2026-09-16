"""급락 후 짧은 반등(3~10일)을 노리는 미국 현물 셋업 — 순수 표준 라이브러리.

`backtest.trend_pullback()`이 "오르는 흐름의 잠깐 눌림"을 사는 규칙이라면, 이 모듈은
**"많이 떨어진 뒤 멈추는 자리"**를 사는 규칙이다. 둘은 겉보기에 비슷하지만 위험의 성격이
정반대다. `docs/trading/strategy-choice.md`가 국내 매매에서 이 계열을 뺀 이유가 그대로
여기에도 해당한다:

> 떨어지는 것이 "잠깐 과했던 것"인지 "진짜 망하는 중"인지 살 때는 구분되지 않는다.

그래서 이 모듈은 **되돌림 매매를 하되, 그 약점을 구조로 막는 쪽**으로 짰다:

1. **떨어지는 칼날을 안 잡는다.** 낙폭 조건만으로는 진입하지 않고, "하루라도 멈췄다"는
   확인봉을 요구한다 (`stopped_falling()`). 확인을 끄는 선택지는 있지만 기본값은 켜짐이다.
2. **큰 그림이 죽은 종목을 뺀다.** 200일선 아래의 급락은 "과매도"가 아니라 하락 추세의
   한 구간일 수 있다. 기본값은 200일선 위만 본다.
3. **먹을 게 손절폭보다 큰지 먼저 잰다.** 반등 매매는 목표가 "떨어지기 전 자리"로 정해져
   있어서, 진입 시점에 손익비를 계산할 수 있다 (`bounce_reward()`). 1R도 안 되면 규칙상
   진입 대상이 아니다.
4. **보유 구간의 위험을 따로 센다.** 레버리지 상품의 복리 차이(`leveraged.py`)와 보유
   구간에 낀 실적 발표일은 진입 시점에 이미 알 수 있는 위험이다.

**비용에 대하여.** 미국 주식 매도에는 규제기관 수수료(SEC 수수료, FINRA 거래활동비)가
붙고 요율이 바뀐다. 국내 증권사를 통하면 거기에 증권사 수수료와 **환전 스프레드**가
더해진다. 이 모듈은 그 숫자를 모르므로 `short_swing_config()`가 수수료를 **필수 인자**로
받는다. 기본값 0으로 조용히 넘어가면 검증 결과가 실제보다 좋게 나온다.
"""

from __future__ import annotations

from typing import Any, Optional, Sequence

from .backtest import BacktestConfig
from .checklist import CheckItem, ChecklistResult
from .leveraged import rolling_gap

__all__ = [
    "bounce_checklist",
    "bounce_reward",
    "deep_drop_bounce",
    "drop_from_high",
    "short_swing_config",
    "stopped_falling",
]

# 확인봉 방식. 기본은 "up_close"다.
CONFIRM_MODES = ("up_close", "reclaim_prev_high", "none")


def drop_from_high(
    panel: dict[str, Any], i: int, lookback: int = 20
) -> Optional[dict[str, float]]:
    """최근 고가에서 지금 종가까지 얼마나 떨어졌는지.

    비교 대상은 `i`번 봉을 포함해 `lookback`봉 전까지의 최고가다.

    돌려주는 값: `high`(그 구간 최고가), `pct`(하락률), `atr`(ATR 배수 낙폭).
    워밍업 구간이거나 봉이 모자라면 `None`이다.

    **낙폭을 퍼센트가 아니라 ATR 배수로도 재는 이유:** 같은 -10%도 하루 3%씩 움직이는
    종목에는 흔한 일이고 하루 1%씩 움직이는 종목에는 사건이다. "많이 떨어졌다"를 종목
    간에 비교하려면 그 종목의 평소 변동폭으로 나눠야 한다.
    """
    if lookback < 1:
        raise ValueError("lookback은 1 이상이어야 합니다")
    if i < lookback:
        return None  # 구간이 짧으면 "최근 고가"가 최고가라는 보장이 없다
    a = panel["atr"][i]
    if a is None or a <= 0:
        return None
    high = max(panel["high"][i - lookback : i + 1])
    close = panel["close"][i]
    if high <= 0:
        return None
    return {
        "high": high,
        "pct": (high - close) / high,
        "atr": (high - close) / a,
    }


def stopped_falling(panel: dict[str, Any], i: int, mode: str = "up_close") -> bool:
    """"하락이 일단 멈췄다"는 증거가 이 봉에 있는가.

    - `"up_close"` — 양봉(종가 > 시가)이면서 전일 종가보다 높게 끝났다. 하루치 반전 확인
    - `"reclaim_prev_high"` — 종가가 전일 **고가**보다 높다. 더 강한 확인이라 신호가 줄고
      진입가가 높아진다(손절폭까지 멀어진다)
    - `"none"` — 확인하지 않는다. 떨어지는 도중에 산다는 뜻이므로 무엇을 하는지 알고 쓸 것

    확인봉은 **공짜가 아니다.** 하루 기다리는 만큼 반등의 앞부분을 못 먹고 손절선까지
    거리가 멀어진다. 그 대가로 계속 떨어지는 종목을 거르는 것이다. 어느 쪽이 나은지는
    `backtest.run()`으로 두 설정을 나란히 재서 볼 것 — 좋은 쪽을 고르려는 게 아니라
    **무엇을 포기하는지 알고 하나를 정하기 위해서**다.
    """
    if mode not in CONFIRM_MODES:
        raise ValueError(f"mode는 {CONFIRM_MODES} 중 하나여야 합니다 (받은 값: {mode!r})")
    if mode == "none":
        return True
    if i < 1:
        return False
    close, open_ = panel["close"][i], panel["open"][i]
    if mode == "reclaim_prev_high":
        return close > panel["high"][i - 1]
    return close > open_ and close > panel["close"][i - 1]


def bounce_reward(
    panel: dict[str, Any], i: int, *, stop_atr_mult: float = 2.0
) -> Optional[dict[str, float]]:
    """되돌림 목표(20일 지수이평)까지의 거리를 손절폭 단위(R)로 잰다.

    반등 매매의 목표는 "떨어지기 전에 있던 자리"다. 그 대리 지표로 20일 지수이평을 쓴다 —
    급락하면 가격이 이 선 아래로 내려가고, 반등은 보통 이 선 부근에서 힘이 떨어진다.

    돌려주는 값: `target`(목표가), `reward`(목표까지 거리), `risk`(손절폭), `r`(둘의 비율).
    `r`이 1 미만이면 **성공해도 손절 한 번 값도 안 되는 자리**다.

    이 목표는 "여기까지 오른다"는 예측이 아니라 **"여기까지 와야 수지가 맞는다"는 기준선**
    이다. 20일선이 이미 종가보다 아래면(= 하락 후 반등이 아니라 그냥 상승 중) `None`이다.
    """
    if stop_atr_mult <= 0:
        raise ValueError("stop_atr_mult는 0보다 커야 합니다")
    a, ef = panel["atr"][i], panel["ema_fast"][i]
    if a is None or a <= 0 or ef is None:
        return None
    close = panel["close"][i]
    if ef <= close:
        return None
    risk = stop_atr_mult * a
    reward = ef - close
    return {"target": ef, "reward": reward, "risk": risk, "r": reward / risk}


def deep_drop_bounce(
    panel: dict[str, Any],
    i: int,
    *,
    lookback: int = 20,
    drop_atr: float = 3.0,
    rsi_max: float = 35.0,
    require_uptrend: bool = True,
    confirm: str = "up_close",
) -> bool:
    """급락 후 반등 진입 신호. `backtest.run()`에 그대로 넣을 수 있는 시그니처다.

    네 가지를 모두 만족해야 참이다:

    1. 최근 `lookback`봉 고가에서 `drop_atr` ATR 이상 떨어졌다
    2. 상대강도지수(RSI)가 `rsi_max` 이하다 — 낙폭 조건과 겹치지만 둘의 성격이 다르다.
       낙폭은 "고점 대비 거리", RSI는 "최근 하락의 밀도"다
    3. `require_uptrend`면 종가가 200일 지수이평 위다
    4. `confirm` 방식의 확인봉이 섰다

    **이 함수는 판단일 기준이고 체결은 다음 봉 시가다** (`run()`의 규칙). 실제 매매에서도
    "종가 보고 판단 → 다음 날 시가 주문"으로 해야 검증과 같은 것을 재게 된다.
    """
    if drop_atr <= 0:
        raise ValueError("drop_atr은 0보다 커야 합니다")
    if not 0 < rsi_max < 100:
        raise ValueError(f"rsi_max는 0과 100 사이여야 합니다 (받은 값: {rsi_max})")

    drop = drop_from_high(panel, i, lookback)
    if drop is None or drop["atr"] < drop_atr:
        return False

    r = panel["rsi"][i]
    if r is None or r > rsi_max:
        return False

    if require_uptrend:
        es = panel["ema_slow"][i]
        if es is None or panel["close"][i] <= es:
            return False

    return stopped_falling(panel, i, confirm)


def short_swing_config(
    commission_pct: float,
    *,
    risk_pct: float = 0.01,
    stop_atr_mult: float = 2.0,
    target_atr_mult: Optional[float] = 3.0,
    max_hold_bars: int = 10,
    slippage_pct: float = 0.0005,
    sell_tax_pct: float = 0.0,
    initial_equity: float = 10_000.0,
) -> BacktestConfig:
    """3~10일 보유를 전제한 검증 설정. **수수료는 반드시 직접 넣어야 한다.**

    `commission_pct`를 필수 인자로 둔 이유는 하나다. 기본값 0으로 두면 잊어버리고 돌리게
    되고, 그러면 짧은 보유·잦은 매매인 이 전략에서 결과가 실제보다 확실히 좋게 나온다.
    **모르면 0을 넣지 말고 증권사 거래내역에서 확인할 것.**

    각 인자에 무엇을 넣는가:

    - `commission_pct` — 증권사 매매 수수료(체결금액 대비, 매수·매도 양쪽에 적용).
      국내 증권사로 미국 주식을 사면 여기에 **환전 스프레드**도 사실상 포함해서 봐야 한다.
    - `sell_tax_pct` — 매도 금액에만 붙는 비용. 미국 주식은 규제기관 수수료(SEC 수수료,
      FINRA 거래활동비)가 여기 해당한다. **요율이 바뀌므로 현재 값을 확인해서 넣을 것.**
      이 모듈은 그 숫자를 모르고, 모르는 값을 기본값으로 넣지 않는다.
    - `max_hold_bars` — 기본 10일. "3~10일 반등을 먹는다"는 전제를 숫자로 못 박은 것이다.

    `risk_pct`·`stop_atr_mult`·`target_atr_mult`는 국내 눌림 매매와 같은 값으로 뒀다.
    비교 대상이 되려면 청산 규칙이 같아야 하기 때문이다. **성적이 나쁘다고 이 숫자를
    바꿔가며 좋은 조합을 찾기 시작하면 검증이 아니라 과최적화다.**
    """
    if commission_pct < 0:
        raise ValueError("commission_pct는 0 이상이어야 합니다")
    return BacktestConfig(
        risk_pct=risk_pct,
        stop_atr_mult=stop_atr_mult,
        target_atr_mult=target_atr_mult,
        trail_atr_mult=None,
        max_hold_bars=max_hold_bars,
        initial_equity=initial_equity,
        slippage_pct=slippage_pct,
        commission_pct=commission_pct,
        sell_tax_pct=sell_tax_pct,
    )


def bounce_checklist(
    panel: dict[str, Any],
    i: Optional[int] = None,
    *,
    account_equity: float,
    risk_pct: float = 0.01,
    stop_atr_mult: float = 2.0,
    target_atr_mult: Optional[float] = 3.0,
    lookback: int = 20,
    drop_atr: float = 3.0,
    confirm: str = "up_close",
    hold_days: int = 10,
    leverage: Optional[float] = None,
    earnings_in_hold: Optional[bool] = None,
) -> ChecklistResult:
    """급락 반등 진입을 여섯 항목으로 점검한다. `checklist.format_checklist()`로 출력한다.

    `checklist.entry_checklist()`(눌림 매매용)와 **다른 규칙**이다. 눌림 점검표를 급락
    반등에 쓰면 "추세가 있는가"·"확장된 자리인가"에서 구조적으로 탈락하므로, 판단이 아니라
    규칙 불일치로 막히게 된다.

    항목 순서가 곧 판단 순서다:

    1. 충분히 떨어졌나 — 아니면 이 규칙의 대상이 아니다
    2. 하락이 멈췄나 — 떨어지는 칼날을 거르는 유일한 장치다
    3. 큰 그림이 살아있나 — 200일선 아래면 과매도가 아니라 하락 추세일 수 있다
    4. 먹을 게 손절폭보다 큰가 — 성공해도 1R 미만이면 할 이유가 없다
    5. 보유 구간의 위험 — 레버리지 복리 차이, 보유 중 실적 발표
    6. 손절과 수량

    `target_atr_mult`는 `short_swing_config()`의 익절 배수와 **같은 값이어야 한다.** 점검표가
    보여주는 익절가와 검증기가 실제로 쓰는 익절가가 다르면, 통과한 진입과 검증한 진입이
    다른 매매가 된다.

    `leverage`와 `earnings_in_hold`는 **모르면 안 주면 된다.** 그 항목이 '보류'로 나오고,
    보류는 통과가 아니다 — 이 리포의 점검표는 모르는 것을 조용히 통과시키지 않는다.
    """
    if account_equity <= 0:
        raise ValueError("account_equity는 0보다 커야 합니다")
    if not 0 < risk_pct < 1:
        raise ValueError(f"risk_pct는 0과 1 사이여야 합니다 (받은 값: {risk_pct})")
    if stop_atr_mult <= 0:
        raise ValueError("stop_atr_mult는 0보다 커야 합니다")
    if hold_days < 1:
        raise ValueError("hold_days는 1 이상이어야 합니다")

    n = len(panel["close"])
    if i is None:
        i = n - 1
    if not 0 <= i < n:
        raise ValueError(f"i={i}가 범위(0~{n - 1}) 밖입니다")

    close = panel["close"][i]
    atr_v = panel["atr"][i]
    result = ChecklistResult(asof=str(panel["date"][i]), close=close)
    items = result.items

    # 1. 낙폭 -----------------------------------------------------------------
    drop = drop_from_high(panel, i, lookback)
    if drop is None:
        items.append(CheckItem("drop", "충분히 떨어졌나", "unknown",
                               f"봉이 {lookback + 1}개 미만이거나 변동폭(ATR) 워밍업 구간이라 판단 불가."))
    elif drop["atr"] >= drop_atr:
        items.append(CheckItem("drop", "충분히 떨어졌나", "pass",
                               f"최근 {lookback}일 고가 {drop['high']:,.2f} 대비 "
                               f"{drop['pct']:.1%} 하락 = 하루 변동폭의 {drop['atr']:.1f}배 "
                               f"(기준 {drop_atr:.1f}배 이상)"))
    else:
        items.append(CheckItem("drop", "충분히 떨어졌나", "fail",
                               f"고가 대비 {drop['pct']:.1%} 하락 = 하루 변동폭의 "
                               f"{drop['atr']:.1f}배뿐이다 (기준 {drop_atr:.1f}배). "
                               "이 종목 기준으로는 평범한 조정이라 반등 매매의 대상이 아니다."))

    # 2. 하락 정지 확인 --------------------------------------------------------
    if i < 1:
        items.append(CheckItem("confirm", "하락이 멈췄나", "unknown", "전일 봉이 없어 판단 불가."))
    elif confirm == "none":
        items.append(CheckItem("confirm", "하락이 멈췄나", "unknown",
                               "확인봉을 끄고 보는 중이다. 하락 도중 진입이므로 "
                               "'멈췄다'는 근거가 없다 — 통과로 취급하지 않는다."))
    elif stopped_falling(panel, i, confirm):
        prev = panel["close"][i - 1]
        items.append(CheckItem("confirm", "하락이 멈췄나", "pass",
                               f"확인봉 성립({confirm}): 종가 {close:,.2f}, "
                               f"시가 {panel['open'][i]:,.2f}, 전일 종가 {prev:,.2f}"))
    else:
        items.append(CheckItem("confirm", "하락이 멈췄나", "fail",
                               f"확인봉({confirm}) 불성립 — 아직 떨어지는 중이다. "
                               "여기서 사는 것은 규칙이 아니라 바닥 예측이다."))

    # 3. 큰 그림 --------------------------------------------------------------
    es, em = panel["ema_slow"][i], panel["ema_mid"][i]
    if es is None:
        items.append(CheckItem("structure", "큰 그림이 살아있나", "unknown",
                               "200일 지수이평 워밍업 구간이라 판단 불가 (일봉 250개 이상 필요)."))
    elif close > es:
        gap = (close / es - 1) * 100
        items.append(CheckItem("structure", "큰 그림이 살아있나", "pass",
                               f"종가가 200일선({es:,.2f})보다 {gap:+.1f}% 위 — "
                               "상승 구조 안에서의 급락이다."))
    else:
        below = "50일선도 200일선 아래" if (em is not None and em < es) else "50일선은 아직 위"
        items.append(CheckItem("structure", "큰 그림이 살아있나", "fail",
                               f"종가가 200일선({es:,.2f}) 아래다 ({below}). "
                               "이 하락은 과매도가 아니라 하락 추세의 한 구간일 수 있다 — "
                               "되돌림 매매가 가장 크게 물리는 자리가 여기다."))

    # 4. 손익비 --------------------------------------------------------------
    rr = bounce_reward(panel, i, stop_atr_mult=stop_atr_mult)
    if rr is None:
        items.append(CheckItem("reward", "먹을 게 손절폭보다 큰가", "unknown",
                               "20일 지수이평이 종가보다 아래이거나 워밍업 구간이다. "
                               "되돌림 목표를 이 방식으로 잡을 수 없다."))
    elif rr["r"] >= 1.0:
        items.append(CheckItem("reward", "먹을 게 손절폭보다 큰가", "pass",
                               f"20일선 {rr['target']:,.2f}까지 {rr['reward']:,.2f} = "
                               f"{rr['r']:.1f}R (손절폭 {rr['risk']:,.2f}). "
                               "20일선은 되돌림 여력을 재는 기준선이지 익절가가 아니다."))
    else:
        items.append(CheckItem("reward", "먹을 게 손절폭보다 큰가", "fail",
                               f"20일선까지 올라가도 {rr['r']:.1f}R뿐이다 — "
                               "성공해도 손절 한 번 값이 안 된다. 더 눌리거나 "
                               "손절폭이 좁아질 때까지 기다릴 것."))

    # 5. 보유 구간 위험 --------------------------------------------------------
    risks: list[str] = []
    blocked = False
    unknown_risk = False

    if leverage is None:
        unknown_risk = True
        risks.append("레버리지 배수를 안 줬다. 레버리지 상품이면 복리 차이를 계산해야 한다.")
    elif leverage == 1:
        risks.append("레버리지 없음 — 복리 차이 없음.")
    else:
        gaps = [g for g in rolling_gap(panel["close"], leverage, hold_days) if g is not None]
        if gaps:
            ordered = sorted(gaps)
            mid = len(ordered) // 2
            median = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2
            risks.append(
                f"{leverage:g}배 상품을 {hold_days}일 보유 시 명목 배수 대비 "
                f"중앙값 {median:+.2%} (최악 {ordered[0]:+.2%}). "
                "방향이 맞아도 이만큼은 따로 새는 몫이다."
            )
        else:
            unknown_risk = True
            risks.append(f"봉이 {hold_days + 1}개 미만이라 복리 차이를 실측할 수 없다.")

    if earnings_in_hold is None:
        unknown_risk = True
        risks.append("보유 구간의 실적 발표 여부를 안 줬다. 날짜를 확인해서 다시 볼 것.")
    elif earnings_in_hold:
        blocked = True
        risks.append(
            f"보유 예정 {hold_days}일 안에 실적 발표가 있다. 실적 갭은 손절 주문을 "
            "건너뛰므로 손실을 미리 정할 수 없다 — 이 전략의 전제가 깨진다."
        )
    else:
        risks.append(f"보유 예정 {hold_days}일 안에 실적 발표 없음.")

    status = "fail" if blocked else ("unknown" if unknown_risk else "pass")
    items.append(CheckItem("hold_risk", "보유 구간이 안전한가", status, " / ".join(risks)))

    # 6. 손절과 수량 ----------------------------------------------------------
    if atr_v is None or atr_v <= 0:
        items.append(CheckItem("sizing", "손절·수량이 성립하는가", "unknown",
                               "변동폭(ATR)이 없어 계산 불가."))
    else:
        stop = close - stop_atr_mult * atr_v
        risk_per_share = close - stop
        shares = int(account_equity * risk_pct / risk_per_share)
        target = close + target_atr_mult * atr_v if target_atr_mult else None
        result.sizing = {
            "assumed_entry": close,
            "stop": stop,
            "target": target,
            "atr": atr_v,
            "risk_per_share": risk_per_share,
            "shares": shares,
            "position_value": shares * close,
            "position_pct": shares * close / account_equity * 100,
            "max_loss": shares * risk_per_share,
        }
        if stop <= 0:
            items.append(CheckItem("sizing", "손절·수량이 성립하는가", "fail",
                                   "손절가가 0 이하다. 변동폭이 가격 대비 비정상적으로 크다 — 자료를 의심할 것."))
        elif shares < 1:
            items.append(CheckItem("sizing", "손절·수량이 성립하는가", "fail",
                                   f"주당 리스크 {risk_per_share:,.2f}인데 허용 손실이 "
                                   f"{account_equity * risk_pct:,.2f} — 1주도 살 수 없다."))
        else:
            detail = (f"손절 {stop:,.2f} (-{stop_atr_mult:g}xATR), {shares}주, "
                      f"최대 손실 {shares * risk_per_share:,.2f} "
                      f"(계좌의 {shares * risk_per_share / account_equity:.2%})")
            share = _order_share_of_volume(panel, i, shares)
            if share is not None:
                detail += f" / 내 주문은 하루 평균 거래대금의 {share:.4%}"
            items.append(CheckItem("sizing", "손절·수량이 성립하는가", "pass", detail))

    return result


def _order_share_of_volume(
    panel: dict[str, Any], i: int, shares: int, window: int = 20
) -> Optional[float]:
    """내 주문 금액이 최근 평균 하루 거래대금의 몇 배인지. 거래량 자료가 없으면 None.

    거래대금은 `value`가 있으면 그걸 쓰고, 없으면 종가 x 거래량으로 근사한다. 이 비율이
    눈에 띄게 크면 호가를 내가 밀게 되므로 슬리피지 가정을 올려야 한다.
    """
    if i + 1 < window:
        return None
    values = panel.get("value") or []
    if len(values) == len(panel["close"]) and any(v > 0 for v in values[i - window + 1 : i + 1]):
        avg = sum(values[i - window + 1 : i + 1]) / window
    else:
        vols = panel.get("volume") or []
        if len(vols) != len(panel["close"]) or not any(v > 0 for v in vols[i - window + 1 : i + 1]):
            return None
        avg = sum(panel["close"][j] * vols[j] for j in range(i - window + 1, i + 1)) / window
    return (shares * panel["close"][i]) / avg if avg > 0 else None
