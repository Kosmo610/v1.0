"""장중 자리 잡기 — 첫 눌림과 돌파 기준선.

데이트레이딩에서 "어디서 사는가"를 분봉으로 계산한다. 두 가지 방식을 다룬다.

1. **첫 눌림** (`first_wave` → `first_pullback`) — 강한 종목이 1차로 올라간 뒤 처음
   쉬는 자리를 찾는다. 파동의 시작가·고가에서 되돌림 비율을 재고, 거래량이 줄면서
   눌리는지(건강한 눌림) 늘면서 밀리는지(매물 출회)를 구분한다.

2. **돌파** (`breakout_levels` → `breakout_plan`) — 어디를 뚫으면 돌파인지 기준선을
   나열하고, 그 기준선으로 진입·손절·목표를 계산한다. 기준선 후보는 전일 고가, 장 시작
   30분(오프닝 레인지) 고가, 당일 고가, 시가, 전일 종가다.

**두 방식 다 "여기서 사면 오른다"고 말하지 않는다.** 자리와 손절폭, 그리고 손익비를
계산할 뿐이다. 그 자리가 실제로 돈이 됐는지는 과거 분봉으로 따로 검증해야 한다
(KIS 일별분봉 `inquire-time-dailychartprice`가 최대 1년치를 준다).

거래 시간 메모: 국내 정규장은 09:00~15:30이고 마감 동시호가는 15:20~15:30이다.
종가 베팅은 이 동시호가 구간의 판단이라 분봉만으로는 체결 결과를 알 수 없다 — 이 모듈의
`closing_strength()`는 "마감 전 상태"를 서술할 뿐 체결가를 예측하지 않는다.
(거래 시간은 변경 이력이 있으니 현재 기준은 KRX 공지로 확인할 것.)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

from .indicators import sma

# 1차 파동으로 인정할 최소 상승폭 (%). 관례적 값 — 국내 주도주의 시초 급등이 보통
# 3% 이상에서 시작한다는 관점을 옮긴 것이고, 검증된 값은 아니다.
DEFAULT_MIN_WAVE_PCT = 3.0

# 고가에서 이만큼 되돌리면 "눌림이 시작됐다"고 본다 (파동 폭 대비 비율).
DEFAULT_RETRACE_TRIGGER = 0.33

# 눌림 구간 거래량이 파동 구간 평균의 이 비율 이하면 "거래량이 마른 눌림"으로 본다.
DEFAULT_DRY_VOLUME_RATIO = 0.6

# 돌파 확인 버퍼 (%). 기준선에 정확히 닿는 것과 뚫는 것은 다르므로 조금 위를 진입으로 잡는다.
DEFAULT_BREAKOUT_BUFFER_PCT = 0.3

# 돌파할 때 그 분봉 거래량이 직전 평균의 몇 배여야 하는가. 관례적 값.
DEFAULT_BREAKOUT_VOLUME_MULT = 2.0

# 장 시작 후 몇 분을 오프닝 레인지로 볼 것인가.
DEFAULT_OPENING_MINUTES = 30

FIB = {"33%": 0.33, "50%": 0.50, "61.8%": 0.618}


# ---------------------------------------------------------------------------
# 공통
# ---------------------------------------------------------------------------

def _minutes(hhmmss: str) -> Optional[int]:
    """'093015' → 9*60+30. 형식이 다르면 None."""
    s = str(hhmmss).strip()
    if len(s) < 4 or not s[:4].isdigit():
        return None
    return int(s[:2]) * 60 + int(s[2:4])


def _need(bars: dict[str, list], *keys: str) -> None:
    n = len(bars.get("close") or [])
    if n == 0:
        raise ValueError("분봉이 비었습니다")
    for k in keys:
        if len(bars.get(k) or []) != n:
            raise ValueError(f"분봉의 '{k}' 길이가 close와 다릅니다")


def session_vwap(bars: dict[str, list]) -> list[Optional[float]]:
    """장중 누적 VWAP. 날짜가 바뀌면 다시 0부터 쌓는다.

    거래대금(`value`)이 있으면 **누적 거래대금 / 누적 거래량**으로 계산한다. 이게 진짜
    VWAP이다. 거래대금이 없을 때만 (고+저+종)/3 근사를 쓴다 — 근사는 큰 체결이 어느
    가격에 있었는지를 반영하지 못해 실제 평균 체결가와 어긋난다.
    """
    _need(bars, "high", "low", "volume")
    closes, highs, lows = bars["close"], bars["high"], bars["low"]
    vols = bars["volume"]
    values = bars.get("value")
    dates = bars.get("date") or [""] * len(closes)
    exact = bool(values) and len(values) == len(closes)

    out: list[Optional[float]] = []
    cum_pv = cum_v = 0.0
    prev_date = None
    for i in range(len(closes)):
        if dates[i] != prev_date:
            cum_pv = cum_v = 0.0
            prev_date = dates[i]
        pv = values[i] if exact else (highs[i] + lows[i] + closes[i]) / 3 * vols[i]
        cum_pv += pv or 0.0
        cum_v += vols[i]
        out.append(cum_pv / cum_v if cum_v > 0 else None)
    return out


def volume_confirm(
    bars: dict[str, list], i: Optional[int] = None, *, window: int = 20,
    mult: float = DEFAULT_BREAKOUT_VOLUME_MULT,
) -> dict[str, Any]:
    """`i`번 분봉의 거래량이 직전 `window`봉 평균의 몇 배인지.

    돌파에서 거래량 확인이 핵심인 이유: 거래량 없이 뚫린 자리는 곧바로 되밀리는 경우가
    많고, 그때 손절이 연달아 나온다. 다만 "거래량이 붙은 돌파가 더 낫다"는 것도 검증
    대상이지 전제가 아니다.
    """
    _need(bars, "volume")
    vols = bars["volume"]
    if i is None:
        i = len(vols) - 1
    if not 0 <= i < len(vols):
        raise ValueError(f"i={i}가 범위 밖입니다")
    if i < window:
        return {"ratio": None, "ok": False,
                "note": f"직전 {window}봉이 확보되지 않았다 (현재 {i}봉)."}
    past = vols[i - window:i]
    avg = sum(past) / window
    if avg <= 0:
        return {"ratio": None, "ok": False, "note": "직전 구간 거래량이 0이다."}
    ratio = vols[i] / avg
    return {
        "ratio": ratio,
        "ok": ratio >= mult,
        "note": f"직전 {window}봉 평균의 {ratio:.2f}배 (기준 {mult:.1f}배)",
    }


# ---------------------------------------------------------------------------
# 1. 첫 눌림
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Wave:
    start_i: int
    high_i: int
    start_price: float     # 파동 시작 저가
    high_price: float      # 파동 고가
    gain_pct: float
    bars: int
    avg_volume: float
    confirmed: bool        # 되돌림이 나와서 파동이 끝난 것이 확인됐는가

    @property
    def span(self) -> float:
        return self.high_price - self.start_price

    def retrace(self, ratio: float) -> float:
        """고가에서 파동 폭의 `ratio`만큼 되돌린 가격."""
        return self.high_price - self.span * ratio


def first_wave(
    bars: dict[str, list],
    *,
    min_gain_pct: float = DEFAULT_MIN_WAVE_PCT,
    retrace_trigger: float = DEFAULT_RETRACE_TRIGGER,
    start_index: int = 0,
) -> Optional[Wave]:
    """오늘의 **첫 상승 파동**을 찾는다.

    규칙 (전부 그 시점에 알 수 있는 정보만 쓴다):

    1. 저점을 따라가다가, 그 저점 대비 `min_gain_pct` 이상 올라간 고가가 나오면 파동 시작.
    2. 고가를 계속 갱신하는 동안은 파동이 진행 중.
    3. 고가에서 파동 폭의 `retrace_trigger`(기본 33%)만큼 되돌리면 파동이 끝난 것으로 보고
       그 고가를 파동의 고점으로 확정한다 (`confirmed=True`).

    아직 되돌림이 안 나왔으면 `confirmed=False`인 파동을 돌려준다 — **이때 눌림을 계산하면
    안 된다.** 아직 올라가는 중이라 고가가 확정되지 않았고, 되돌림 비율이 매 봉 바뀐다.

    파동 자체가 없으면(하루 종일 밀리기만 한 종목) None이다.
    """
    _need(bars, "high", "low", "volume")
    if min_gain_pct <= 0:
        raise ValueError("min_gain_pct는 0보다 커야 합니다")
    if not 0 < retrace_trigger < 1:
        raise ValueError("retrace_trigger는 0과 1 사이여야 합니다")

    highs, lows, vols = bars["high"], bars["low"], bars["volume"]
    n = len(highs)
    if start_index >= n:
        return None

    lo_i, lo = start_index, lows[start_index]
    hi_i: Optional[int] = None
    hi = 0.0

    for i in range(start_index, n):
        if hi_i is None:
            if lows[i] < lo:
                lo, lo_i = lows[i], i
            if lo > 0 and (highs[i] / lo - 1) * 100 >= min_gain_pct:
                hi, hi_i = highs[i], i
            continue

        if highs[i] > hi:
            hi, hi_i = highs[i], i
            continue

        span = hi - lo
        if span > 0 and (hi - lows[i]) / span >= retrace_trigger:
            return _make_wave(lo_i, hi_i, lo, hi, vols, confirmed=True)

    if hi_i is None:
        return None
    return _make_wave(lo_i, hi_i, lo, hi, vols, confirmed=False)


def _make_wave(lo_i, hi_i, lo, hi, vols, *, confirmed: bool) -> Wave:
    chunk = vols[lo_i:hi_i + 1] or [0.0]
    return Wave(
        start_i=lo_i,
        high_i=hi_i,
        start_price=lo,
        high_price=hi,
        gain_pct=(hi / lo - 1) * 100 if lo > 0 else 0.0,
        bars=hi_i - lo_i + 1,
        avg_volume=sum(chunk) / len(chunk),
        confirmed=confirmed,
    )


@dataclass
class PullbackPlan:
    wave: Wave
    levels: dict[str, float] = field(default_factory=dict)   # 되돌림 가격
    vwap: Optional[float] = None
    mas: dict[int, Optional[float]] = field(default_factory=dict)
    low_since_high: float = 0.0
    retraced: float = 0.0            # 현재 되돌림 비율 (0~1+)
    volume_ratio: Optional[float] = None
    status: str = ""
    entry_zone: tuple[float, float] = (0.0, 0.0)
    stop: float = 0.0
    stop_wide: float = 0.0
    targets: list[float] = field(default_factory=list)
    rr: Optional[float] = None
    notes: list[str] = field(default_factory=list)


def first_pullback(
    bars: dict[str, list],
    wave: Optional[Wave] = None,
    *,
    ma_periods: Sequence[int] = (5, 10, 20),
    dry_ratio: float = DEFAULT_DRY_VOLUME_RATIO,
    **wave_kwargs: Any,
) -> Optional[PullbackPlan]:
    """첫 눌림 자리를 계산한다. 파동이 없으면 None.

    돌려주는 것:

    - `levels` — 고가에서 33% / 50% / 61.8% 되돌린 가격. 첫 눌림 매수는 보통 33~50%
      구간에서 잡고, 61.8%를 깨면 눌림이 아니라 되돌림 실패로 본다.
    - `vwap`, `mas` — 그 자리에 겹치는 지지가 있는지. 되돌림 가격과 VWAP·분봉 이평이
      겹치면 근거가 하나 더 생기는 자리다.
    - `volume_ratio` — 눌림 구간 평균 거래량 / 파동 구간 평균 거래량. 1보다 작을수록
      거래량이 마르며 눌린 것이고, 1을 넘으면 매물이 나오는 중일 수 있다.
    - `entry_zone`, `stop`, `targets`, `rr` — 손익비까지 계산된 계획.

    `status`는 넷 중 하나다: 파동 진행중 / 눌림 진행 / 지지 확인 / 이탈.
    """
    w = wave or first_wave(bars, **wave_kwargs)
    if w is None:
        return None

    closes, lows, vols = bars["close"], bars["low"], bars["volume"]
    n = len(closes)
    plan = PullbackPlan(wave=w)

    plan.levels = {name: w.retrace(r) for name, r in FIB.items()}
    vw = session_vwap(bars)
    plan.vwap = vw[-1]
    for p in ma_periods:
        line = sma(closes, p) if n >= p else [None] * n
        plan.mas[p] = line[-1]

    after = range(w.high_i + 1, n)
    plan.low_since_high = min((lows[i] for i in after), default=w.high_price)
    plan.retraced = (w.high_price - plan.low_since_high) / w.span if w.span > 0 else 0.0

    if w.avg_volume > 0 and w.high_i + 1 < n:
        chunk = [vols[i] for i in after]
        plan.volume_ratio = (sum(chunk) / len(chunk)) / w.avg_volume

    # 진입 구간: 33%~50% 되돌림. 아래쪽이 낮은 가격이다.
    plan.entry_zone = (plan.levels["50%"], plan.levels["33%"])
    plan.stop = plan.levels["61.8%"]
    plan.stop_wide = w.start_price
    plan.targets = [w.high_price, w.high_price + w.span]

    mid = sum(plan.entry_zone) / 2
    risk = mid - plan.stop
    plan.rr = (plan.targets[0] - mid) / risk if risk > 0 else None

    if not w.confirmed:
        plan.status = "파동 진행중"
        plan.notes.append(
            "아직 되돌림이 안 나왔다. 고가가 확정되지 않았으므로 되돌림 가격은 매 봉 "
            "바뀐다 — 지금 계산한 진입 구간을 그대로 쓰면 안 된다."
        )
    elif plan.low_since_high <= w.start_price:
        plan.status = "이탈"
        plan.notes.append(
            f"파동 시작가({w.start_price:,.0f})까지 무너졌다. 첫 눌림이 아니라 상승분을 "
            "전부 반납한 것이므로 이 규칙의 대상이 아니다."
        )
    elif plan.retraced > FIB["61.8%"]:
        plan.status = "이탈"
        plan.notes.append(
            f"되돌림 {plan.retraced:.0%}로 61.8%를 넘었다. 눌림의 범위를 벗어났다."
        )
    elif plan.retraced >= FIB["33%"]:
        recovering = n >= 2 and closes[-1] > closes[-2]
        plan.status = "지지 확인" if recovering else "눌림 진행"
        if not recovering:
            plan.notes.append("되돌림 구간에 들어왔지만 아직 반등하는 봉이 없다.")
    else:
        plan.status = "눌림 진행"
        plan.notes.append(f"되돌림 {plan.retraced:.0%} — 아직 진입 구간(33~50%)까지 안 왔다.")

    if plan.volume_ratio is not None:
        if plan.volume_ratio <= dry_ratio:
            plan.notes.append(
                f"눌림 구간 거래량이 파동의 {plan.volume_ratio:.0%}로 말랐다 — "
                "파는 사람이 적은 눌림이다."
            )
        else:
            plan.notes.append(
                f"눌림 구간 거래량이 파동의 {plan.volume_ratio:.0%}다 — 거래량이 안 줄었다. "
                "매물이 나오는 중일 수 있다."
            )

    overlaps = []
    zone_lo, zone_hi = plan.entry_zone
    if plan.vwap is not None and zone_lo <= plan.vwap <= zone_hi:
        overlaps.append("VWAP")
    for p, v in plan.mas.items():
        if v is not None and zone_lo <= v <= zone_hi:
            overlaps.append(f"{p}분 이평")
    if overlaps:
        plan.notes.append("진입 구간에 겹치는 지지: " + ", ".join(overlaps))

    return plan


def format_pullback(plan: Optional[PullbackPlan], name: str = "") -> str:
    if plan is None:
        return "첫 눌림: 상승 파동이 없다 (오늘 이 종목은 이 규칙의 대상이 아니다)."
    w = plan.wave
    lines = [
        "=" * 72,
        f"첫 눌림 계획 {name}".rstrip(),
        "=" * 72,
        f"1차 파동  {w.start_price:,.0f} → {w.high_price:,.0f}  ({w.gain_pct:+.2f}%, {w.bars}봉)"
        + ("" if w.confirmed else "   ※ 아직 진행 중"),
        f"상태      {plan.status}   (현재 되돌림 {plan.retraced:.0%}, 저점 {plan.low_since_high:,.0f})",
        "",
        "되돌림 가격",
    ]
    for label in ("33%", "50%", "61.8%"):
        lines.append(f"  {label:>6}  {plan.levels[label]:,.0f}")
    lines.append("")
    lines.append(f"VWAP {plan.vwap:,.0f}" if plan.vwap else "VWAP —")
    lines.append("분봉 이평: " + ", ".join(
        f"{p}분 {v:,.0f}" if v is not None else f"{p}분 —" for p, v in plan.mas.items()
    ))
    lines += [
        "",
        f"진입 구간  {plan.entry_zone[0]:,.0f} ~ {plan.entry_zone[1]:,.0f}",
        f"손절       {plan.stop:,.0f} (61.8% 이탈)   / 넓게 잡으면 {plan.stop_wide:,.0f} (파동 시작)",
        f"목표       1차 {plan.targets[0]:,.0f} (파동 고가)   2차 {plan.targets[1]:,.0f} (파동 폭만큼 더)",
        f"손익비     {plan.rr:.2f} : 1" if plan.rr else "손익비     계산 불가",
    ]
    if plan.notes:
        lines.append("")
        for note in plan.notes:
            lines.append(f"※ {note}")
    lines.append("=" * 72)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 2. 돌파
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Level:
    name: str
    price: float
    kind: str                  # "저항" | "지지" | "기준"
    distance_pct: Optional[float]
    note: str


def breakout_levels(
    bars: dict[str, list],
    *,
    prev_high: Optional[float] = None,
    prev_close: Optional[float] = None,
    opening_minutes: int = DEFAULT_OPENING_MINUTES,
) -> list[Level]:
    """돌파 기준선 후보를 모은다. 현재가에서 가까운 저항 순으로 정렬한다.

    후보와 그 성격:

    - **전일 고가** — 어제 못 넘은 자리. 넘기면 어제 물린 물량이 풀리는 구간이 시작된다.
    - **오프닝 레인지 고가** — 장 시작 `opening_minutes`분의 고가. 국내 데이트레이딩에서
      가장 자주 쓰이는 돌파 기준선이다. 저가는 손절 기준으로 같이 돌려준다.
    - **당일 고가** — 지금까지의 최고가. 여기를 넘으면 장중 신고가다.
    - **시가** — 시가 위/아래는 그날 매수세와 매도세의 기준선 역할을 한다.
    - **전일 종가** — 갭으로 시작한 날 메우는 자리.

    가격만 계산한다. 어느 기준선을 쓸지는 사용자가 정한다 — 셋 다 통계로 비교한 적이
    없으므로 이 함수가 하나를 고를 근거가 없다.
    """
    _need(bars, "high", "low", "open")
    highs, lows, closes, opens = bars["high"], bars["low"], bars["close"], bars["open"]
    times = bars.get("time") or []
    now = closes[-1]

    def dist(p: float) -> Optional[float]:
        return (p / now - 1) * 100 if now > 0 else None

    out: list[Level] = []

    if prev_high is not None:
        out.append(Level("전일 고가", prev_high, "저항" if prev_high > now else "지지",
                         dist(prev_high), "어제 못 넘은 자리. 넘으면 어제 물량이 풀린다."))
    if prev_close is not None:
        out.append(Level("전일 종가", prev_close, "저항" if prev_close > now else "지지",
                         dist(prev_close), "갭으로 시작했다면 메우는 자리."))

    start = _minutes(times[0]) if times else None
    if start is not None:
        idx = [i for i, t in enumerate(times)
               if (_minutes(t) or 0) < start + opening_minutes]
        if idx:
            or_high = max(highs[i] for i in idx)
            or_low = min(lows[i] for i in idx)
            out.append(Level(f"오프닝 레인지 고가({opening_minutes}분)", or_high,
                             "저항" if or_high > now else "지지", dist(or_high),
                             "장 시작 구간의 고가. 국내 돌파매매에서 가장 흔한 기준선."))
            out.append(Level(f"오프닝 레인지 저가({opening_minutes}분)", or_low, "지지",
                             dist(or_low), "돌파가 실패했을 때의 손절 기준으로 쓴다."))

    day_high = max(highs)
    out.append(Level("당일 고가", day_high, "저항" if day_high > now else "기준",
                     dist(day_high), "넘으면 장중 신고가."))
    out.append(Level("시가", opens[0], "저항" if opens[0] > now else "지지",
                     dist(opens[0]), "시가 위/아래가 그날 매수·매도의 기준선이 된다."))

    out.sort(key=lambda lv: (lv.kind != "저항", abs(lv.distance_pct or 0)))
    return out


@dataclass
class BreakoutPlan:
    level: Level
    entry: float
    stop: float
    targets: list[float] = field(default_factory=list)
    rr: Optional[float] = None
    volume: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def breakout_plan(
    bars: dict[str, list],
    level: Level,
    *,
    buffer_pct: float = DEFAULT_BREAKOUT_BUFFER_PCT,
    stop_level: Optional[Level] = None,
    volume_window: int = 20,
    volume_mult: float = DEFAULT_BREAKOUT_VOLUME_MULT,
    target_r: Sequence[float] = (1.0, 2.0),
) -> BreakoutPlan:
    """기준선 하나로 진입·손절·목표를 계산한다.

    - 진입: 기준선 + `buffer_pct`%. 닿는 것과 뚫는 것은 다르므로 조금 위를 쓴다.
    - 손절: `stop_level`을 주면 그 가격(보통 오프닝 레인지 저가), 없으면 기준선 아래
      `buffer_pct`%. **기준선을 되돌려 내려오면 돌파가 실패한 것**이라는 전제다.
    - 목표: 손절까지의 거리(1R)의 배수로 잡는다. 저항까지의 거리가 아니라 **내가 감수한
      위험의 배수**로 목표를 잡아야 손익비 계산이 성립한다.
    - 거래량: 마지막 분봉이 직전 평균의 몇 배인지 같이 확인한다.
    """
    if buffer_pct < 0:
        raise ValueError("buffer_pct는 0 이상이어야 합니다")

    entry = level.price * (1 + buffer_pct / 100)
    stop = stop_level.price if stop_level else level.price * (1 - buffer_pct / 100)
    plan = BreakoutPlan(level=level, entry=entry, stop=stop)

    risk = entry - stop
    if risk > 0:
        plan.targets = [entry + risk * r for r in target_r]
        plan.rr = target_r[-1] if target_r else None
    else:
        plan.notes.append(
            "손절가가 진입가보다 높다 — 기준선과 손절 기준이 뒤집혔다. "
            "stop_level을 확인할 것."
        )

    plan.volume = volume_confirm(bars, window=volume_window, mult=volume_mult)
    if not plan.volume["ok"]:
        plan.notes.append(
            f"거래량 확인 미충족: {plan.volume['note'].rstrip('.')}. 거래량 없이 뚫린 "
            "자리는 되밀리는 경우가 많다."
        )

    now = bars["close"][-1]
    if now > level.price:
        plan.notes.append(
            f"현재가({now:,.0f})가 이미 기준선({level.price:,.0f}) 위다. "
            "돌파를 놓친 상태이므로 추격이 되는지 먼저 볼 것."
        )
    return plan


def format_breakout(levels: Sequence[Level], plan: Optional[BreakoutPlan] = None) -> str:
    lines = ["=" * 72, "돌파 기준선", "=" * 72]
    for lv in levels:
        d = f"{lv.distance_pct:+6.2f}%" if lv.distance_pct is not None else "     —"
        lines.append(f"  [{lv.kind}] {lv.name:<24} {lv.price:>12,.0f}  ({d})")
        lines.append(f"         {lv.note}")
    if plan:
        lines += [
            "",
            f"선택한 기준선: {plan.level.name} {plan.level.price:,.0f}",
            f"  진입 {plan.entry:,.0f}   손절 {plan.stop:,.0f}"
            + (f"   (1R = {plan.entry - plan.stop:,.0f})" if plan.entry > plan.stop else ""),
        ]
        if plan.targets:
            lines.append("  목표 " + " / ".join(f"{t:,.0f}" for t in plan.targets))
        lines.append(f"  거래량 {plan.volume.get('note', '—')}")
        for note in plan.notes:
            lines.append(f"  ※ {note}")
    lines.append("=" * 72)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 3. 종가 베팅 — 마감 전 상태 서술
# ---------------------------------------------------------------------------

def closing_strength(
    bars: dict[str, list], *, minutes: int = 30
) -> dict[str, Any]:
    """마감 전 `minutes`분 동안의 상태를 잰다. 종가 베팅 판단 전에 보는 자료다.

    재는 것: 당일 고가 대비 현재 위치, VWAP 위/아래, 마지막 구간 거래량 추이, 그 구간의
    고가·저가.

    **체결 결과를 예측하지 않는다.** 종가 베팅의 실제 체결은 15:20~15:30 마감 동시호가에서
    정해지고, 그 구간의 수급은 분봉에 나타나지 않는다. 이 함수는 "동시호가 직전까지
    이 종목이 어떤 상태였는가"만 말한다.
    """
    _need(bars, "high", "low", "volume")
    closes, highs, lows, vols = bars["close"], bars["high"], bars["low"], bars["volume"]
    times = bars.get("time") or []
    n = len(closes)

    tail_start = 0
    if times and _minutes(times[-1]) is not None:
        cut = (_minutes(times[-1]) or 0) - minutes
        tail_start = next((i for i, t in enumerate(times) if (_minutes(t) or 0) >= cut), 0)
    else:
        tail_start = max(0, n - minutes)

    tail = range(tail_start, n)
    day_high, day_low = max(highs), min(lows)
    now = closes[-1]
    span = day_high - day_low
    pos = (now - day_low) / span if span > 0 else None

    vw = session_vwap(bars)[-1]
    tail_vol = sum(vols[i] for i in tail)
    rest_vol = sum(vols[i] for i in range(0, tail_start)) or 0.0
    rest_bars = max(tail_start, 1)
    tail_bars = max(len(list(tail)), 1)

    return {
        "close": now,
        "day_high": day_high,
        "day_low": day_low,
        "position": pos,                    # 0=당일 저가, 1=당일 고가
        "vwap": vw,
        "above_vwap": None if vw is None else now >= vw,
        "tail_high": max(highs[i] for i in tail),
        "tail_low": min(lows[i] for i in tail),
        "volume_ratio": (tail_vol / tail_bars) / (rest_vol / rest_bars) if rest_vol else None,
        "minutes": minutes,
        "note": (
            "종가 베팅의 체결은 15:20~15:30 마감 동시호가에서 정해진다. 이 수치는 "
            "동시호가 직전까지의 상태이지 체결가 예측이 아니다."
        ),
    }
