"""오늘 코스피에서 매매해도 되는 환경인가 — 수급·선물·나스닥 선물 점검.

종목을 고르기 전에 시장을 먼저 본다. 주도섹터의 대장주라도 시장이 밀리는 날에는
첫 눌림이 눌림으로 끝나지 않고 그대로 무너지기 때문이다.

세 가지를 본다:

1. **수급** (`flow_summary`) — 개인·외국인·기관, 그리고 프로그램. 누가 사고 누가 파는가.
2. **코스피 지수와 지수선물** (`basis_view`) — 선물이 현물보다 비싼가(콘탱고) 싼가
   (백워데이션). 베이시스는 프로그램 매매의 방향과 직접 연결된다.
3. **나스닥 선물** (`overnight_view`) — 코스피 장중에도 열려 있어서, 오전 갭과 장중
   방향 전환에 같이 움직이는 경우가 많다.

**세 가지 모두 "환경"이지 "신호"가 아니다.** 이 모듈은 오늘이 어떤 날인지 서술하고
탈락 사유를 표시할 뿐, 매수 신호를 만들지 않는다. 임계값은 전부 관례적 출발점이며
(`DEFAULT_` 상수), 이 값들이 성적을 냈다는 근거는 이 리포에 없다.

**장중 수급 자료에 대한 주의 (공식 문서 기준).** 종목별 외국인·기관 수급을 장중에 주는
API(`investor-trend-estimate`, 종목별 외인기관 추정가집계)는 **추정치**다. 공식 설명
그대로: "증권사 직원이 장중에 집계/입력한 자료를 단순 누계한 수치로서, 입력시간은
외국인 09:30, 11:20, 13:20, 14:30 / 기관종합 10:00, 11:20, 13:20, 14:30". 즉 하루 네 번
갱신되는 추정이고, 확정 수급은 장 마감 후에 나온다. 장중에 "외국인이 사고 있다"를
분 단위 근거로 쓰면 안 된다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

from .indicators import sma

# 나스닥 선물이 이 정도 움직이면 "방향이 있다"고 본다 (%). 관례적 값.
DEFAULT_NASDAQ_STRONG_PCT = 0.5

# 괴리율(선물 이론가 대비 실제가)이 이 정도를 넘으면 차익거래 유인이 커진다고 본다 (%).
# 관례적 값 — 실제 유인은 거래비용·차입금리에 따라 달라진다.
DEFAULT_DISPARITY_ALERT_PCT = 0.5

# 코스피 지수의 추세 판단에 쓰는 이동평균 기간.
DEFAULT_INDEX_MA = 20

STATUS_LABEL = {"good": "우호", "neutral": "중립", "bad": "비우호", "unknown": "보류"}


@dataclass(frozen=True)
class Item:
    """환경 점검 한 줄. `checklist.CheckItem`과 같은 세 가지 상태 + 보류를 쓴다."""
    key: str
    title: str
    status: str      # "good" | "neutral" | "bad" | "unknown"
    detail: str


# ---------------------------------------------------------------------------
# 1. 수급
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FlowSummary:
    date: str
    individual: float
    foreign: float
    institution: float
    program: Optional[float]
    foreign_streak: int        # 연속 순매수(+)/순매도(-) 일수
    institution_streak: int
    window_foreign: float      # 최근 window일 누적
    window_institution: float
    window_days: int
    driver: str                # 순매수 규모가 가장 큰 주체
    note: str

    @property
    def smart_money(self) -> float:
        """외국인 + 기관 합. 국내 시장에서 지수 방향과 가장 자주 같이 가는 조합."""
        return self.foreign + self.institution


def net_streak(days: Sequence[dict[str, Any]], who: str) -> int:
    """마지막 날부터 같은 부호가 이어진 일수. 순매수면 +, 순매도면 -, 0이면 0.

    `days`는 `kis_kr.investor_flow()` 출력(날짜 오름차순)이다.
    """
    if who not in ("individual", "foreign", "institution"):
        raise ValueError(f"who는 individual/foreign/institution 중 하나여야 합니다 (받은 값: {who!r})")
    if not days:
        return 0
    last = float(days[-1].get(who) or 0.0)
    if last == 0:
        return 0
    sign = 1 if last > 0 else -1
    count = 0
    for row in reversed(days):
        v = float(row.get(who) or 0.0)
        if (v > 0 and sign > 0) or (v < 0 and sign < 0):
            count += 1
        else:
            break
    return count * sign


def flow_summary(
    days: Sequence[dict[str, Any]],
    *,
    program: Optional[Sequence[dict[str, Any]]] = None,
    window: int = 5,
) -> FlowSummary:
    """투자자별 수급을 한 줄 요약으로 만든다.

    `days`: `kis_kr.investor_flow()` 출력 (날짜 오름차순, 마지막이 오늘).
    `program`: `kis_kr.program_flow()` 출력. **시간 흐름 응답**이어야 하고, 마지막 행의
    `total`을 오늘 프로그램 순매수로 쓴다. 투자자 구분별 표를 넘기면 마지막 행이 특정
    주체의 값이라 틀리므로 오류를 낸다.

    **금액의 절대 크기로 판단하지 않는다.** KIS가 순매수 대금의 단위를 문서에 밝히지 않아
    (`kis_kr` 모듈 설명 참고) 억원 단위 단정이 불가능하기 때문이다. 대신 부호, 주체 간
    상대 크기, 최근 며칠 대비만 본다 — 이 셋은 단위와 무관하게 성립한다.
    """
    if not days:
        raise ValueError("수급 자료가 비었습니다")
    if window < 1:
        raise ValueError("window는 1 이상이어야 합니다")

    today = days[-1]
    ind = float(today.get("individual") or 0.0)
    frg = float(today.get("foreign") or 0.0)
    org = float(today.get("institution") or 0.0)

    tail = days[-window:]
    w_frg = sum(float(r.get("foreign") or 0.0) for r in tail)
    w_org = sum(float(r.get("institution") or 0.0) for r in tail)

    prog = None
    if program:
        last = program[-1]
        if last.get("investor"):
            raise ValueError(
                "프로그램 자료가 투자자 구분별 표(investor-program-trade-today)로 보입니다. "
                "이 표는 시간 흐름이 아니라 주체별 한 줄씩이라 마지막 행을 '오늘 합계'로 "
                f"쓰면 틀립니다 (마지막 행: {last.get('investor')}). 시간/일별 응답"
                "(comp-program-trade-today / -daily)을 쓰거나, 원하는 주체의 행만 골라 "
                "넘기세요."
            )
        prog = float(last.get("total") or 0.0)

    pairs = {"개인": ind, "외국인": frg, "기관": org}
    driver = max(pairs, key=lambda k: abs(pairs[k]))

    smart = frg + org
    if frg > 0 and org > 0:
        note = "외국인·기관 동반 순매수 — 국내 시장에서 지수 상방과 가장 자주 같이 가는 조합이다"
    elif frg < 0 and org < 0:
        note = "외국인·기관 동반 순매도 — 개인이 받는 날이다. 눌림이 눌림으로 끝나지 않는 경우가 많다"
    elif smart > 0:
        note = ("외국인·기관 합은 순매수지만 한쪽은 팔고 있다 — 방향이 갈린 날이다. "
                "지수보다 개별 종목 수급을 먼저 볼 것")
    else:
        note = ("외국인·기관 합이 순매도다 — 개인 매수로 버티는 구조다. "
                "주도주라도 오후에 밀리는 경우가 잦다")

    return FlowSummary(
        date=str(today.get("date", "")),
        individual=ind,
        foreign=frg,
        institution=org,
        program=prog,
        foreign_streak=net_streak(days, "foreign"),
        institution_streak=net_streak(days, "institution"),
        window_foreign=w_frg,
        window_institution=w_org,
        window_days=len(tail),
        driver=driver,
        note=note,
    )


def flow_item(summary: FlowSummary) -> Item:
    """수급 요약을 환경 점검 한 줄로 바꾼다."""
    smart = summary.smart_money
    detail = (
        f"외국인 {_sign(summary.foreign)} (연속 {_streak_text(summary.foreign_streak)}), "
        f"기관 {_sign(summary.institution)} (연속 {_streak_text(summary.institution_streak)}), "
        f"개인 {_sign(summary.individual)}"
    )
    if summary.program is not None:
        detail += f", 프로그램 {_sign(summary.program)}"
    detail += f" — {summary.note}"

    if summary.foreign > 0 and summary.institution > 0:
        status = "good"
    elif summary.foreign < 0 and summary.institution < 0:
        status = "bad"
    elif smart == 0:
        status = "unknown"
    else:
        status = "neutral"
    return Item("flow", "수급(개인·외국인·기관·프로그램)", status, detail)


def _sign(v: float) -> str:
    if v > 0:
        return "순매수"
    if v < 0:
        return "순매도"
    return "보합"


def _streak_text(streak: int) -> str:
    if streak == 0:
        return "0일"
    return f"{abs(streak)}일 {'순매수' if streak > 0 else '순매도'}"


# ---------------------------------------------------------------------------
# 2. 코스피 지수와 지수선물
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BasisView:
    futures: Optional[float]
    spot: Optional[float]
    basis: Optional[float]
    disparity: Optional[float]     # 괴리율 (%)
    state: str                     # "콘탱고" | "백워데이션" | "판단 불가"
    note: str


def basis_view(
    quote: dict[str, Any], *, disparity_alert: float = DEFAULT_DISPARITY_ALERT_PCT
) -> BasisView:
    """지수선물 현재가에서 베이시스 상태를 읽는다.

    입력은 `kis_kr.index_futures_quote()` 출력이다.

    베이시스(선물 - 현물)가 중요한 이유는 프로그램 매매와 직접 연결되기 때문이다.
    선물이 비싸지면(콘탱고 확대) 선물을 팔고 현물을 사는 차익거래가 들어와 **현물 매수**로
    나타나고, 반대면 현물 매도로 나타난다. 즉 베이시스는 프로그램 수급의 방향 지표다.

    다만 이건 구조에 대한 설명이지 매매 신호가 아니다. 차익거래가 실제로 들어오는지는
    프로그램 매매 자료(`kis_kr.program_flow()`의 `arbitrage`)로 확인해야 한다.
    """
    basis = quote.get("basis")
    disparity = quote.get("disparity")
    futures, spot = quote.get("futures"), quote.get("spot")

    if basis is None:
        return BasisView(futures, spot, None, disparity, "판단 불가",
                         "베이시스가 없다. 선물 현재가 응답의 basis 필드를 확인할 것.")

    if basis > 0:
        state = "콘탱고"
        note = "선물이 현물보다 비싸다 — 차익거래 매수(현물 매수)가 들어올 여지가 있는 상태"
    elif basis < 0:
        state = "백워데이션"
        note = "선물이 현물보다 싸다 — 차익거래 매도(현물 매도) 압력이 생기는 상태"
    else:
        state = "동일"
        note = "선물과 현물이 같다"

    if disparity is not None and abs(disparity) >= disparity_alert:
        note += f". 괴리율 {disparity:+.2f}%로 {disparity_alert:.1f}% 기준을 넘었다 — 차익거래 유인이 큰 편"

    return BasisView(futures, spot, basis, disparity, state, note)


def basis_item(view: BasisView, program: Optional[Sequence[dict[str, Any]]] = None) -> Item:
    """베이시스를 환경 점검 한 줄로. 프로그램 자료가 있으면 실제 유입과 대조한다."""
    if view.basis is None:
        return Item("basis", "코스피 지수 vs 지수선물", "unknown", view.note)

    detail = f"선물 {view.futures:,.2f} / 현물 {view.spot:,.2f} (베이시스 {view.basis:+.2f}) — {view.note}" \
        if view.futures is not None and view.spot is not None \
        else f"베이시스 {view.basis:+.2f} — {view.note}"

    if program:
        arb = program[-1].get("arbitrage")
        nab = program[-1].get("non_arbitrage")
        if arb is not None:
            detail += f" / 실제 차익 프로그램은 {_sign(arb)}"
        if nab is not None:
            detail += f", 비차익은 {_sign(nab)}"
            detail += " (비차익이 바스켓 매매라 방향성은 이쪽이 크다)"

    status = "good" if view.basis > 0 else ("bad" if view.basis < 0 else "neutral")
    return Item("basis", "코스피 지수 vs 지수선물", status, detail)


def index_trend(bars: dict[str, list], *, period: int = DEFAULT_INDEX_MA) -> Item:
    """코스피 지수 일봉으로 추세를 한 줄 판정한다.

    `bars`는 `kis.bars_from_domestic_index()` 출력이다. 지수가 이동평균 위인지 아래인지만
    본다 — 데이트레이딩에서 지수 추세는 방향 자체보다 "역행 매매인가"를 가르는 데 쓴다.
    """
    closes = bars.get("close") or []
    if len(closes) < period + 1:
        return Item("index", "코스피 지수 추세", "unknown",
                    f"지수 일봉이 {len(closes)}건으로 {period}일 평균을 낼 수 없다.")
    line = sma(closes, period)
    ma = line[-1]
    close = closes[-1]
    prev = closes[-2]
    chg = (close / prev - 1) * 100 if prev else 0.0
    if ma is None:
        return Item("index", "코스피 지수 추세", "unknown", "이동평균 워밍업 구간이다.")

    if close > ma:
        status = "good" if chg >= 0 else "neutral"
        detail = (f"지수 {close:,.2f} ({chg:+.2f}%), {period}일선 {ma:,.2f} 위 — "
                  "추세 방향과 같은 매매다")
    else:
        status = "bad" if chg < 0 else "neutral"
        detail = (f"지수 {close:,.2f} ({chg:+.2f}%), {period}일선 {ma:,.2f} 아래 — "
                  "주도주를 사더라도 지수 역행 매매라는 점을 알고 할 것")
    return Item("index", "코스피 지수 추세", status, detail)


# ---------------------------------------------------------------------------
# 3. 나스닥 선물
# ---------------------------------------------------------------------------

def overnight_item(
    quote: dict[str, Any], *, strong_pct: float = DEFAULT_NASDAQ_STRONG_PCT
) -> Item:
    """나스닥 선물 현재가를 환경 점검 한 줄로.

    입력은 `kis_kr.overseas_futures_quote()` 출력이다.

    나스닥 선물은 코스피 장중에도 거래되므로, 전일 미국 정규장 종가보다 **지금 이 순간의
    선물 등락률**이 코스피 장중 방향과 더 자주 맞물린다. 그래서 기준시각을 반드시 같이
    본다 — 기준시각을 모르는 값은 어제 밤 값일 수 있고, 그러면 오전 갭은 설명해도
    지금의 방향은 설명하지 못한다.
    """
    chg = quote.get("change_pct")
    asof = " ".join(x for x in (quote.get("asof_date"), quote.get("asof_time")) if x)

    if chg is None:
        return Item("nasdaq", "나스닥 선물", "unknown",
                    "등락률을 계산할 수 없다 (last_price/prev_price 확인).")

    base = f"나스닥 선물 {chg:+.2f}%"
    base += f" (기준 {asof})" if asof else " (기준시각 불명 — 지금 값인지 확인 필요)"

    if chg >= strong_pct:
        return Item("nasdaq", "나스닥 선물", "good", base + " — 위험자산 선호 방향")
    if chg <= -strong_pct:
        return Item("nasdaq", "나스닥 선물", "bad",
                    base + " — 코스피 장중 하방 압력으로 작용하는 경우가 많다")
    return Item("nasdaq", "나스닥 선물", "neutral",
                base + f" — ±{strong_pct:.1f}% 안쪽이라 방향을 주지 못한다")


# ---------------------------------------------------------------------------
# 4. 종합
# ---------------------------------------------------------------------------

@dataclass
class MarketGate:
    asof: str
    items: list[Item] = field(default_factory=list)

    @property
    def bad(self) -> list[Item]:
        return [i for i in self.items if i.status == "bad"]

    @property
    def good(self) -> list[Item]:
        return [i for i in self.items if i.status == "good"]

    @property
    def unknown(self) -> list[Item]:
        return [i for i in self.items if i.status == "unknown"]

    @property
    def verdict(self) -> str:
        """세 단어 중 하나. **예측이 아니라 오늘 환경의 요약이다.**"""
        if len(self.bad) >= 2:
            return "비우호"
        if self.bad:
            return "주의"
        if len(self.good) >= 2 and not self.unknown:
            return "우호"
        return "중립"


def market_gate(
    *,
    asof: str,
    flow: Optional[FlowSummary] = None,
    basis: Optional[BasisView] = None,
    program: Optional[Sequence[dict[str, Any]]] = None,
    nasdaq: Optional[dict[str, Any]] = None,
    index_bars: Optional[dict[str, list]] = None,
) -> MarketGate:
    """오늘의 시장 환경을 한 장으로 모은다. 빠진 자료는 '보류'로 남는다.

    보류를 우호로 취급하지 않는 것이 이 함수의 규칙이다 — 나스닥 선물을 안 받았으면
    그 항목은 통과가 아니라 확인 불가다.
    """
    gate = MarketGate(asof=asof)

    gate.items.append(flow_item(flow) if flow else
                      Item("flow", "수급(개인·외국인·기관·프로그램)", "unknown",
                           "투자자별 매매동향 자료가 없다."))
    gate.items.append(basis_item(basis, program) if basis else
                      Item("basis", "코스피 지수 vs 지수선물", "unknown",
                           "지수선물 현재가 자료가 없다."))
    gate.items.append(overnight_item(nasdaq) if nasdaq else
                      Item("nasdaq", "나스닥 선물", "unknown", "나스닥 선물 자료가 없다."))
    gate.items.append(index_trend(index_bars) if index_bars else
                      Item("index", "코스피 지수 추세", "unknown", "코스피 지수 일봉이 없다."))
    return gate


def format_gate(gate: MarketGate) -> str:
    lines = [
        "=" * 72,
        f"시장 환경 점검   기준 {gate.asof}",
        "=" * 72,
    ]
    for it in gate.items:
        lines.append(f"[{STATUS_LABEL[it.status]}] {it.title}")
        lines.append(f"       {it.detail}")
    lines.append("")
    lines.append(f"→ 오늘 환경: {gate.verdict}")
    if gate.bad:
        lines.append("  비우호 항목: " + ", ".join(i.title for i in gate.bad))
    if gate.unknown:
        lines.append("  보류 항목(자료 없음): " + ", ".join(i.title for i in gate.unknown))
    lines.append("")
    lines.append("이 판정은 예측이 아니라 오늘 시장이 어떤 상태인지에 대한 서술이다.")
    lines.append("임계값은 관례적 출발점이며, 성적으로 검증된 값이 아니다.")
    lines.append("=" * 72)
    return "\n".join(lines)
