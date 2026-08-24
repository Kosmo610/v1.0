"""진입 점검표 — "이 종목, 지금, 이 규칙으로 사도 되는가"를 한 장으로.

`backtest.py`가 과거를 검증한다면, 이 모듈은 **오늘의 진입 판단**을 검증한다. 다섯 항목을
순서대로 찍는데, 이 순서 자체가 판단 순서다:

1. 추세가 있는가 — 없으면 눌림 매매의 대상이 아니다
2. 방향이 위인가 — 아래면 눌림이 아니라 하락의 시작일 수 있다
3. 시장보다 강한가 — 지수가 끌어올린 것뿐이면 지수를 사는 게 낫다
4. 지금 자리가 어디인가 — 방향이 맞아도 확장된 자리에서 사면 손절까지 멀다
5. 손절과 수량 — 여기까지 통과했을 때만 의미가 있는 계산

**이 점검표는 매수 추천이 아니다.** 결격 사유 탐지기다 — 전부 통과했다는 것은 "규칙상
결격이 없다"는 뜻이지 "오른다"는 뜻이 아니다. 반대로 하나라도 탈락이면, 그 진입은 규칙
밖의 매매다.

세 가지 상태를 쓴다: 통과(pass) / 탈락(fail) / 보류(unknown). 보류는 "자료가 없거나 애매해
판단 불가"다. 보류를 통과로 취급하지 않는 것이 이 모듈의 규칙이다 — 상대강도 자료를 안
붙였으면 그 항목은 통과가 아니라 확인 불가다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from .backtest import near_ma, outperforms_index, touched_mas

# 확장 판정 기준: 종가가 20일 지수이평보다 이만큼(ATR 배수) 위면 "추격 자리"다.
# 눌림 매매는 눌린 자리를 사는 것이므로, 이미 뻗어 있는 자리는 규칙 밖이다.
EXTENDED_ATR = 1.5

STATUS_LABEL = {"pass": "통과", "fail": "탈락", "unknown": "보류"}


@dataclass(frozen=True)
class CheckItem:
    key: str
    title: str
    status: str        # "pass" | "fail" | "unknown"
    detail: str


@dataclass
class ChecklistResult:
    asof: str                      # 판단 기준일 (마지막 봉의 날짜)
    close: float
    items: list[CheckItem] = field(default_factory=list)
    sizing: dict[str, Any] = field(default_factory=dict)

    @property
    def all_pass(self) -> bool:
        return all(it.status == "pass" for it in self.items)

    @property
    def failures(self) -> list[CheckItem]:
        return [it for it in self.items if it.status == "fail"]

    @property
    def unknowns(self) -> list[CheckItem]:
        return [it for it in self.items if it.status == "unknown"]


def entry_checklist(
    panel: dict[str, Any],
    i: Optional[int] = None,
    *,
    account_equity: float,
    risk_pct: float = 0.01,
    stop_atr_mult: float = 2.0,
    target_atr_mult: Optional[float] = 3.0,
    adx_min: float = 25.0,
    adx_no_trend: float = 20.0,
    rs_lookback: int = 20,
    support_mas: tuple = (20, 60),
    band_atr: float = 0.75,
) -> ChecklistResult:
    """패널의 `i`번 봉(기본: 마지막 봉) 기준으로 다섯 항목을 찍는다.

    판단은 이 봉의 **종가** 기준이고 실제 체결은 다음 날 시가다 — 검증기(`run()`)와 같은
    전제라서, 점검표를 통과한 진입은 검증에서 잰 것과 같은 종류의 진입이 된다.

    상대강도 항목은 `attach_index()`를 먼저 불렀을 때만 판정할 수 있다. 안 붙였으면
    보류로 표시된다 — 조용히 통과시키지 않는다.
    """
    if account_equity <= 0:
        raise ValueError("account_equity는 0보다 커야 합니다")
    if not 0 < risk_pct < 1:
        raise ValueError(f"risk_pct는 0과 1 사이여야 합니다 (받은 값: {risk_pct})")
    if stop_atr_mult <= 0:
        raise ValueError("stop_atr_mult는 0보다 커야 합니다")

    n = len(panel["close"])
    if i is None:
        i = n - 1
    if not 0 <= i < n:
        raise ValueError(f"i={i}가 범위(0~{n - 1}) 밖입니다")

    close = panel["close"][i]
    result = ChecklistResult(asof=str(panel["date"][i]), close=close)
    items = result.items

    # 1. 추세의 존재 ---------------------------------------------------------
    a = panel["adx"][i]
    if a is None:
        items.append(CheckItem("trend", "추세가 있는가", "unknown",
                               "추세 강도(ADX) 워밍업 구간이라 판단 불가. 일봉이 더 필요하다."))
    elif a >= adx_min:
        items.append(CheckItem("trend", "추세가 있는가", "pass",
                               f"추세 강도 {a:.1f} (기준 {adx_min:.0f} 이상)"))
    elif a < adx_no_trend:
        items.append(CheckItem("trend", "추세가 있는가", "fail",
                               f"추세 강도 {a:.1f} — 추세 없는 국면. 눌림 매매의 대상이 아니다."))
    else:
        items.append(CheckItem("trend", "추세가 있는가", "unknown",
                               f"추세 강도 {a:.1f} — 애매 구간({adx_no_trend:.0f}~{adx_min:.0f}). "
                               "추세가 서는 중인지 꺾이는 중인지 이 값만으로는 모른다."))

    # 2. 방향 ---------------------------------------------------------------
    em, es = panel["ema_mid"][i], panel["ema_slow"][i]
    if em is None or es is None:
        items.append(CheckItem("direction", "방향이 위인가", "unknown",
                               "장기 이평 워밍업 구간이라 판단 불가 (일봉 250개 이상 필요)."))
    elif em > es and close > es:
        items.append(CheckItem("direction", "방향이 위인가", "pass",
                               f"50일선 {em:,.0f} > 200일선 {es:,.0f}, 종가도 200일선 위"))
    else:
        why = "50일선이 200일선 아래" if em <= es else "종가가 200일선 아래"
        items.append(CheckItem("direction", "방향이 위인가", "fail",
                               f"{why} — 상승 구조가 아니다. 이 자리의 하락은 눌림이 아닐 수 있다."))

    # 3. 시장 대비 강도 -------------------------------------------------------
    if "rs_line" not in panel:
        items.append(CheckItem("rs", "시장보다 강한가", "unknown",
                               "지수 자료가 없다. attach_index()로 비교 지수를 붙여야 판정할 수 있다. "
                               "미국 종목이면 미국 지수와 비교할 것 (코스피와 비교하면 무의미하다)."))
    else:
        rs_now = panel["rs_line"][i]
        rs_past = panel["rs_line"][i - rs_lookback] if i >= rs_lookback else None
        if rs_now is None or rs_past is None:
            items.append(CheckItem("rs", "시장보다 강한가", "unknown",
                                   "상대강도 워밍업 구간이거나 지수 결측일이라 판단 불가."))
        elif outperforms_index(panel, i, rs_lookback):
            chg = (rs_now / rs_past - 1) * 100
            items.append(CheckItem("rs", "시장보다 강한가", "pass",
                                   f"최근 {rs_lookback}일 상대강도 {chg:+.1f}% — 지수보다 강했다"))
        else:
            chg = (rs_now / rs_past - 1) * 100
            items.append(CheckItem("rs", "시장보다 강한가", "fail",
                                   f"최근 {rs_lookback}일 상대강도 {chg:+.1f}% — 지수에 뒤진다. "
                                   "오른 것이 이 종목의 힘이 아니라 시장 덕일 수 있다."))

    # 4. 자리 ---------------------------------------------------------------
    ef, atr_v = panel["ema_fast"][i], panel["atr"][i]
    if ef is None or atr_v is None or atr_v <= 0:
        items.append(CheckItem("location", "지금 자리가 좋은가", "unknown",
                               "단기 이평 또는 변동폭 워밍업 구간이라 판단 불가."))
    else:
        ext = (close - ef) / atr_v  # 20일선에서 몇 ATR 위인가
        touches = touched_mas(panel, i, band_atr=band_atr)
        support_hit = [p for p in support_mas if near_ma(panel, i, p, band_atr)] \
            if all(f"sma_{p}" in panel for p in support_mas) else []
        pulled_back = em is not None and close <= ef and close > em

        if pulled_back and support_hit:
            items.append(CheckItem("location", "지금 자리가 좋은가", "pass",
                                   f"눌림 자리 + {'·'.join(str(p) for p in support_hit)}일선 접점 "
                                   f"(20일선 대비 {ext:+.1f} ATR). 손절선까지 가깝다."))
        elif ext > EXTENDED_ATR:
            items.append(CheckItem("location", "지금 자리가 좋은가", "fail",
                                   f"20일선보다 {ext:+.1f} ATR 위 — 확장된 자리(추격 매수). "
                                   "방향이 맞아도 여기서 사면 정상적인 되돌림에 손절당한다."))
        else:
            note = f"접점 이평선: {touches if touches else '없음'}"
            items.append(CheckItem("location", "지금 자리가 좋은가", "unknown",
                                   f"20일선 대비 {ext:+.1f} ATR, 눌림 조건 불충족. {note}. "
                                   "결격은 아니지만 규칙이 정의한 진입 자리도 아니다."))

    # 5. 손절과 수량 ----------------------------------------------------------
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
                                   f"주당 리스크 {risk_per_share:,.0f}인데 허용 손실이 "
                                   f"{account_equity * risk_pct:,.0f} — 1주도 살 수 없다. "
                                   "이 종목은 계좌 크기에 비해 비싸거나 변동이 크다."))
        else:
            items.append(CheckItem("sizing", "손절·수량이 성립하는가", "pass",
                                   f"손절 {stop:,.2f} (-{stop_atr_mult:.0f}xATR), {shares}주, "
                                   f"최대 손실 {shares * risk_per_share:,.0f} "
                                   f"(계좌의 {shares * risk_per_share / account_equity:.2%})"))

    return result


def format_checklist(result: ChecklistResult) -> str:
    """사람이 읽는 형식. 결론보다 근거가 먼저 보이게 한다."""
    lines = [
        "=" * 66,
        f"진입 점검표   기준일 {result.asof}  종가 {result.close:,.2f}",
        "=" * 66,
        "판단은 이 봉 종가 기준, 체결은 다음 거래일 시가다.",
        "기준일이 오늘이 아니면 이 점검표는 이미 낡은 것이다 — 먼저 확인할 것.",
        "",
    ]
    for it in result.items:
        lines.append(f"[{STATUS_LABEL[it.status]}] {it.title}")
        lines.append(f"       {it.detail}")

    s = result.sizing
    if s and s.get("shares", 0) >= 1:
        lines += [
            "",
            f"진입 가정 {s['assumed_entry']:,.2f} 기준:",
            f"  손절 {s['stop']:,.2f}"
            + (f"   익절 {s['target']:,.2f}" if s.get("target") else "")
            + f"   (하루 변동폭 {s['atr']:,.2f})",
            f"  수량 {s['shares']}주 = 투입 {s['position_value']:,.0f} (계좌의 {s['position_pct']:.1f}%)",
            f"  최대 손실 {s['max_loss']:,.0f}",
            "  ※ 실제 체결가가 다르면 손절가·수량을 체결가 기준으로 다시 계산할 것.",
        ]

    lines.append("")
    if result.all_pass:
        lines.append("→ 다섯 항목 모두 통과. 규칙상 결격 없음 — 이것은 '오른다'가 아니라")
        lines.append("  '이 진입은 검증한 규칙 안에 있다'는 뜻이다.")
    else:
        parts = []
        if result.failures:
            parts.append("탈락 " + ", ".join(it.title for it in result.failures))
        if result.unknowns:
            parts.append("보류 " + ", ".join(it.title for it in result.unknowns))
        lines.append(f"→ {' / '.join(parts)}.")
        if result.failures:
            lines.append("  탈락이 있는 진입은 규칙 밖의 매매다. 지금 사면 그 결과는 검증과 무관하다.")
        else:
            lines.append("  보류는 통과가 아니다. 자료를 채우거나 다음 신호를 기다릴 것.")
    lines.append("=" * 66)
    return "\n".join(lines)
