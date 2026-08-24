"""일봉 매매 규칙 검증기 — 순수 표준 라이브러리.

`indicators.py`가 "오늘 ADX가 몇인가"까지 계산한다면, 이 모듈은 "그 조건에서 샀으면
어떻게 됐는가"를 과거 전 구간에 기계적으로 적용해서 센다. 차트를 눈으로 넘겨보며 세는
방식은 이미 결과를 아는 상태에서 유리한 사례만 기억하게 되므로, 규칙을 함수로 못 박고
같은 절차를 전부에 적용하는 단계가 필요하다.

**현물 계좌 기준이라 매수(롱) 진입만 구현한다.** 공매도·레버리지는 다루지 않는다.

백테스트가 조용히 거짓말하는 경로는 정해져 있고, 이 모듈은 그 네 가지를 구조적으로 막는다:

1. **미래 참조.** i번 봉 종가로 판단한 신호를 그 봉 종가에 체결하면 현실에서 불가능한
   매매가 된다. 진입은 항상 **i+1번 봉 시가**다. 손절폭 계산에 쓰는 ATR도 판단 시점인
   i번 봉 값을 쓴다.
2. **봉 안에서 손절·익절이 같이 닿는 경우.** 일봉만으로는 어느 쪽이 먼저인지 알 수 없다.
   보수적으로 손절 우선으로 처리하고, 그런 트레이드 수를 `ambiguous_exits`에 따로 센다.
   이 비중이 높으면 결과 자체를 신뢰하면 안 된다 (`warnings()`가 경고한다).
3. **갭.** 시가가 이미 손절선을 넘겨 열리면 손절가가 아니라 그 시가에 체결된다. 손절선을
   지정가처럼 취급하면 하락 갭의 손실이 통째로 사라진다.
4. **비용.** 수수료·슬리피지를 빼지 않으면 기대값이 실제보다 좋게 나온다. 기본값으로
   반영하며, 0으로 두려면 명시적으로 설정해야 한다.

**이 모듈이 보장하지 않는 것:** 종목 하나의 과거 한 구간에 규칙을 적용한 결과일 뿐이고
미래 수익과는 무관하다. 파라미터를 바꿔가며 제일 좋은 조합을 고르면 그건 검증이 아니라
과최적화다. 진입 조건이 실제로 기여하는지 보려면 `random_baseline()`으로 "무작위 진입 +
동일한 청산 규칙"과 비교해야 한다 — 좋은 손절·익절 규칙 덕에 나온 성적을 진입 실력으로
착각하는 것이 이 영역에서 가장 흔한 자기기만이다.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any, Callable, Optional, Sequence

from .indicators import adx, atr, bollinger, ema, rsi, sma

# 진입/청산 신호. (패널, 봉 인덱스) -> bool. 인덱스 i까지의 정보만 봐야 한다.
Signal = Callable[[dict[str, Any], int], bool]

# 청산 사유. 리포트에서만 한글로 옮긴다.
EXIT_REASONS = {
    "stop": "손절",
    "gap_stop": "갭 손절",
    "target": "익절",
    "gap_target": "갭 익절",
    "trail": "추적손절",
    "signal": "청산신호",
    "time": "보유기간 만료",
    "data_end": "데이터 끝(미청산)",
}

# 이 아래면 통계로 다루기 어렵다. 좋은 규칙도 5연패는 정상 범위라서, 표본이 작으면
# 승률·기대값 모두 우연의 산물일 가능성이 크다.
MIN_MEANINGFUL_TRADES = 30

# 국내주식 매도 시 세금(2026년 1월 양도분부터). 코스피는 증권거래세 0.05% + 농어촌특별세
# 0.15%, 코스닥은 증권거래세 0.20%(농특세 면제)로 **양쪽 다 합계 0.20%**다.
# 요율은 해마다 바뀌어왔으므로 쓰기 전에 현재 값을 확인할 것.
KOREA_SELL_TAX_PCT = 0.0020


def build_panel(
    bars: dict[str, Sequence[float]],
    *,
    fast: int = 20,
    mid: int = 50,
    slow: int = 200,
    atr_period: int = 14,
    adx_period: int = 14,
    bb_period: int = 20,
    rsi_period: int = 14,
    ma_periods: Sequence[int] = (5, 10, 20, 60, 120, 240),
) -> dict[str, Any]:
    """OHLCV에 지표를 한 번만 붙여 둔 계산 패널을 만든다.

    입력은 `kis.bars_from_dailyprice()` 출력 형태를 그대로 받는다. 모든 지표 시계열은
    입력과 같은 길이이고 워밍업 구간은 `None`이므로, 패널의 어떤 키를 같은 `i`로 읽어도
    항상 같은 봉을 가리킨다.

    `slow`(기본 200)만큼의 워밍업이 필요하므로 250봉 미만이면 신호가 거의 나오지 않는다.

    `ma_periods`는 국내 차트 관례의 단순이평 세트(5/10/20/60/120/240일선)로, `sma_{기간}`
    키로 들어간다. HTS에서 보는 선과 같은 값을 쓰기 위해 지수이평이 아니라 단순이평이다.
    240일선까지 쓰려면 일봉이 300봉 이상 필요하다.
    """
    for key in ("open", "high", "low", "close"):
        if key not in bars:
            raise ValueError(f"bars에 '{key}'가 없습니다")
    o, h, l, c = bars["open"], bars["high"], bars["low"], bars["close"]
    if not (len(o) == len(h) == len(l) == len(c)):
        raise ValueError("OHLC 시계열의 길이가 서로 다릅니다")
    if len(c) < 2:
        raise ValueError("봉이 2개 미만이라 검증할 수 없습니다")

    dmi = adx(h, l, c, adx_period)
    bb = bollinger(c, bb_period)
    return {
        "date": list(bars.get("date") or [str(i) for i in range(len(c))]),
        "open": list(o),
        "high": list(h),
        "low": list(l),
        "close": list(c),
        "volume": list(bars.get("volume") or [0.0] * len(c)),
        # 거래대금. 유동성 조건에는 거래량이 아니라 이걸 써야 한다 — 주가가 싼 종목은
        # 거래량만 크고 실제로는 원하는 금액을 사고팔기 어렵다. 없으면 0으로 채운다.
        "value": list(bars.get("value") or [0.0] * len(c)),
        "ema_fast": ema(c, fast),
        "ema_mid": ema(c, mid),
        "ema_slow": ema(c, slow),
        "atr": atr(h, l, c, atr_period),
        "adx": dmi["adx"],
        "plus_di": dmi["plus_di"],
        "minus_di": dmi["minus_di"],
        "bb_upper": bb["upper"],
        "bb_middle": bb["middle"],
        "bb_lower": bb["lower"],
        "bb_percent_b": bb["percent_b"],
        "bb_bandwidth": bb["bandwidth"],
        "rsi": rsi(c, rsi_period),
        # 국내 차트 관례의 단순이평 세트. near_ma()/touched_mas()가 이 키를 읽는다.
        **{f"sma_{p}": sma(c, p) for p in ma_periods},
    }


def _ready(*values: Optional[float]) -> bool:
    """워밍업 구간 가드. 하나라도 None이면 그 봉에서는 판단하지 않는다."""
    return all(v is not None for v in values)


# ---------------------------------------------------------------------------
# 기본 셋업 두 가지. ADX로 국면을 나누고 각 국면에 맞는 진입만 취한다
# (market-analysis 스킬의 판단 순서와 같은 구조다).
# 자기 규칙은 같은 시그니처의 함수로 직접 쓰면 된다.
# ---------------------------------------------------------------------------


def trend_pullback(panel: dict[str, Any], i: int, adx_min: float = 25.0) -> bool:
    """추세 눌림목: 상승 추세 안에서 중기 이동평균까지 되돌린 지점을 산다.

    추세 국면(ADX >= 25)에서만 유효하다. 이 국면에서는 RSI 과매수가 매도 신호가 아니므로
    되돌림 자체를 진입 근거로 쓴다.
    """
    a, ef, em, es = panel["adx"][i], panel["ema_fast"][i], panel["ema_mid"][i], panel["ema_slow"][i]
    if not _ready(a, ef, em, es):
        return False
    close = panel["close"][i]
    # 추세 존재 + 정배열 + 단기선 아래로 눌렸지만 중기선은 지키는 상태
    return a >= adx_min and em > es and close <= ef and close > em


def range_reversal(panel: dict[str, Any], i: int, adx_max: float = 20.0) -> bool:
    """횡보 밴드 반전: 추세가 없는 국면에서 밴드 하단 과매도를 산다.

    ADX가 20 아래여서 이동평균 교차 신호를 믿을 수 없는 구간에 쓴다.
    """
    a, pb, r = panel["adx"][i], panel["bb_percent_b"][i], panel["rsi"][i]
    if not _ready(a, pb, r):
        return False
    return a < adx_max and pb <= 0.05 and r <= 30.0


# ---------------------------------------------------------------------------
# 지수 상대강도와 이평선 접점.
#
# 상대강도(RS)는 "종목이 시장보다 강한가"다. 종목 종가 / 지수 종가 비율이 오르면 시장을
# 이기고 있는 것이다. 눌림 매매에서 이게 중요한 이유: 시장 전체가 끌어올린 종목은 시장이
# 꺾이면 같이 꺾이지만, 시장보다 강하게 오르던 종목의 눌림은 그 종목을 사 모으는 쪽이
# 있다는 뜻이라 되돌아올 확률 구조가 다르다.
#
# 이평선 접점은 "눌림이 어디서 멈추기 쉬운가"다. 많은 참가자가 같은 선(20/60/120일선)을
# 보고 주문을 걸기 때문에 그 부근이 실제 매물대처럼 작동한다. 아무 데서나 산 눌림과
# 주요 선 부근까지 눌린 자리를 구분해서 검증할 수 있어야 한다.
# ---------------------------------------------------------------------------


def attach_index(
    panel: dict[str, Any],
    index_bars: dict[str, Sequence],
    rs_ma_period: int = 20,
) -> dict[str, Any]:
    """패널에 지수를 **날짜로 맞춰** 붙이고 상대강도 시계열을 만든다.

    추가되는 키:
    - `index_close` — 같은 날짜의 지수 종가 (그날 지수 자료가 없으면 None)
    - `rs_line` — 종목 종가 / 지수 종가. 오르면 시장보다 강한 것
    - `rs_ma` — rs_line의 단순이평(기본 20일). rs_line이 이 위에 있으면 강세 지속

    **위치(순번)로 붙이지 않고 날짜로 붙인다.** 종목이 거래정지였던 날 등으로 두 시계열의
    길이가 다를 수 있는데, 순번으로 zip하면 어긋난 날부터 모든 상대강도가 조용히 틀린다.
    날짜가 절반도 안 맞으면 지수 코드가 틀렸거나 기간이 어긋난 것이므로 오류를 낸다.
    """
    if rs_ma_period < 1:
        raise ValueError("rs_ma_period는 1 이상이어야 합니다")
    idx_dates = [str(d) for d in (index_bars.get("date") or [])]
    idx_closes = index_bars.get("close") or []
    if len(idx_dates) != len(idx_closes) or not idx_dates:
        raise ValueError("지수 bars에 date/close가 없거나 길이가 다릅니다")
    by_date = {d: c for d, c in zip(idx_dates, idx_closes)}

    dates = [str(d) for d in panel["date"]]
    closes = panel["close"]
    index_close: list[Optional[float]] = [by_date.get(d) for d in dates]

    matched = sum(1 for v in index_close if v is not None)
    if matched < len(dates) * 0.5:
        raise ValueError(
            f"종목과 지수의 날짜가 {matched}/{len(dates)}일만 겹칩니다. "
            "지수 코드(코스피 0001/코스닥 1001)나 조회 기간이 어긋난 것입니다."
        )

    rs_line: list[Optional[float]] = [
        closes[i] / index_close[i] if index_close[i] else None for i in range(len(dates))
    ]

    # rs_line에 None(지수 결측일)이 섞일 수 있어 지표 함수 대신 None-인지 롤링 평균을 쓴다.
    rs_ma: list[Optional[float]] = [None] * len(dates)
    for i in range(rs_ma_period - 1, len(dates)):
        window = rs_line[i - rs_ma_period + 1 : i + 1]
        if all(v is not None for v in window):
            rs_ma[i] = sum(window) / rs_ma_period

    panel["index_close"] = index_close
    panel["rs_line"] = rs_line
    panel["rs_ma"] = rs_ma
    return panel


def _require_rs(panel: dict[str, Any]) -> None:
    if "rs_line" not in panel:
        raise ValueError(
            "상대강도 키가 없습니다. attach_index()로 지수를 먼저 붙여야 합니다 — "
            "조건을 조용히 건너뛰면 검증 결과가 다른 의미가 되므로 오류로 막습니다."
        )


def outperforms_index(panel: dict[str, Any], i: int, lookback: int = 20) -> bool:
    """최근 `lookback`일 동안 종목이 지수보다 강했는가.

    rs_line이 lookback일 전보다 높으면 참 — "그 기간 종목 수익률 > 지수 수익률"과 같은
    말이다. 자료가 없는 구간(워밍업·지수 결측)은 거짓으로 처리해 진입을 막는다.
    """
    _require_rs(panel)
    if lookback < 1:
        raise ValueError("lookback은 1 이상이어야 합니다")
    if i < lookback:
        return False
    now, past = panel["rs_line"][i], panel["rs_line"][i - lookback]
    return now is not None and past is not None and now > past


def near_ma(panel: dict[str, Any], i: int, period: int, band_atr: float = 0.5) -> bool:
    """i번 봉이 `period`일 단순이평 부근에 있는가.

    "부근"의 정의: 그 봉의 고가~저가 범위가 이평선을 관통했거나, 종가가 이평선에서
    ATR의 `band_atr`배 이내다. 절대 % 대신 ATR 배수를 쓰는 이유는 종목마다 하루
    변동폭이 달라서다 — 같은 1%도 조용한 종목에는 멀고 급한 종목에는 가깝다.
    """
    key = f"sma_{period}"
    if key not in panel:
        available = sorted(int(k[4:]) for k in panel if k.startswith("sma_"))
        raise ValueError(f"{period}일선이 패널에 없습니다. 있는 기간: {available}")
    ma, a = panel[key][i], panel["atr"][i]
    if ma is None or a is None:
        return False
    if panel["low"][i] <= ma <= panel["high"][i]:
        return True
    return abs(panel["close"][i] - ma) <= band_atr * a


def touched_mas(
    panel: dict[str, Any], i: int,
    periods: Optional[Sequence[int]] = None,
    band_atr: float = 0.5,
) -> list[int]:
    """i번 봉이 접점에 있는 이평선 기간 목록. 리포트·기록용."""
    if periods is None:
        periods = sorted(int(k[4:]) for k in panel if k.startswith("sma_"))
    return [p for p in periods if near_ma(panel, i, p, band_atr)]


def trend_pullback_rs(
    panel: dict[str, Any], i: int,
    adx_min: float = 25.0,
    rs_lookback: int = 20,
    support_mas: Sequence[int] = (20, 60),
    band_atr: float = 0.75,
) -> bool:
    """눌림 매매 확장판: 추세 눌림 + 시장 대비 강세 + 주요 이평선 접점.

    `trend_pullback()`에 두 조건을 더한다:
    1. 최근 `rs_lookback`일 동안 지수보다 강했을 것 (시장이 끌어올린 눌림 제외)
    2. 눌린 자리가 `support_mas` 중 한 선의 부근일 것 (아무 데서나의 눌림 제외)

    `attach_index()`를 먼저 호출하지 않으면 오류다. 조건이 늘어난 만큼 신호 수가 줄어드니,
    검증에서 표본 30건 미만 경고가 뜨면 후보 종목이나 기간을 늘려야 한다 — 조건을 하나씩
    빼가며 성적을 비교해 좋은 쪽을 고르는 것은 과최적화다.
    """
    _require_rs(panel)
    if not trend_pullback(panel, i, adx_min):
        return False
    if not outperforms_index(panel, i, rs_lookback):
        return False
    return any(near_ma(panel, i, p, band_atr) for p in support_mas)


@dataclass
class BacktestConfig:
    """진입 이후의 규칙. 진입 조건과 달리 이쪽은 모든 셋업이 공유한다.

    손절폭을 ATR 배수로 잡고 포지션 크기를 거기서 역산하기 때문에, 변동성이 큰 구간에서는
    자동으로 주식 수가 줄어든다. 한 트레이드의 손실을 계좌의 `risk_pct` 근처로 묶는 것이
    이 구조의 목적이다. 주식 수는 가격만으로 역산하므로 **실제 손실은 비용(수수료·세금·
    슬리피지)만큼 `risk_pct`를 조금 넘는다.** 갭 손절이면 더 넘는다.
    """

    risk_pct: float = 0.01           # 트레이드당 감수할 계좌 비율 (1% = 0.01)
    stop_atr_mult: float = 2.0       # 손절폭 = 진입가 - 배수 x ATR
    target_atr_mult: Optional[float] = 3.0   # 익절폭. None이면 익절 없음
    trail_atr_mult: Optional[float] = None   # 추적손절 배수. None이면 고정 손절
    max_hold_bars: Optional[int] = 20        # 보유기간 상한. None이면 무제한
    initial_equity: float = 10_000.0
    slippage_pct: float = 0.0005     # 진입·청산 각각에 적용 (편도 0.05%)
    commission_per_share: float = 0.0   # 주당 정액 수수료 (미국식)
    commission_pct: float = 0.0         # 체결금액 비율 수수료. 매수·매도 양쪽에 적용
    sell_tax_pct: float = 0.0           # 매도 금액에만 붙는 세금 (국내 증권거래세 등)

    def __post_init__(self) -> None:
        if not 0 < self.risk_pct < 1:
            raise ValueError(f"risk_pct는 0과 1 사이여야 합니다 (받은 값: {self.risk_pct})")
        if self.stop_atr_mult <= 0:
            raise ValueError("stop_atr_mult는 0보다 커야 합니다")
        if self.max_hold_bars is not None and self.max_hold_bars < 1:
            raise ValueError("max_hold_bars는 1 이상이어야 합니다")
        for name in ("slippage_pct", "commission_per_share", "commission_pct", "sell_tax_pct"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name}는 0 이상이어야 합니다")

    @property
    def round_trip_cost_pct(self) -> float:
        """한 번 사고파는 데 드는 총비용(체결금액 대비 %). 기대값과 비교할 기준선이다."""
        return (2 * self.slippage_pct + 2 * self.commission_pct + self.sell_tax_pct) * 100


@dataclass(frozen=True)
class Trade:
    """체결 한 건. 손익은 비용을 뺀 값이다."""

    entry_index: int
    entry_date: str
    entry_price: float
    exit_index: int
    exit_date: str
    exit_price: float
    shares: int
    stop_price: float          # 진입 시점의 최초 손절가 (추적손절로 올라가기 전)
    risk_per_share: float
    exit_reason: str
    pnl: float
    r_multiple: float          # 손익 / 최초 리스크. 셋업 비교의 공통 단위
    bars_held: int
    ambiguous: bool = False    # 같은 봉에서 손절·익절이 모두 닿아 손절로 처리한 건

    @property
    def is_win(self) -> bool:
        return self.pnl > 0


@dataclass
class Result:
    """검증 결과. 숫자만 보지 말고 `warnings()`를 함께 읽어야 한다."""

    trades: list[Trade]
    config: BacktestConfig
    bars_tested: int
    signal_count: int              # 진입 조건이 성립한 봉 수 (실제 체결과 다를 수 있다)
    skipped_no_size: int = 0       # 계좌 대비 손절폭이 커서 1주도 못 사는 경우
    skipped_no_atr: int = 0        # ATR 워밍업 구간
    skipped_in_position: int = 0   # 이미 보유 중이라 넘긴 신호
    ambiguous_exits: int = 0
    date_range: tuple[str, str] = ("", "")

    def equity_curve(self) -> list[float]:
        """청산된 트레이드 기준의 계좌 곡선. 첫 값은 초기 자금이다."""
        curve = [self.config.initial_equity]
        for t in self.trades:
            curve.append(curve[-1] + t.pnl)
        return curve

    @property
    def final_equity(self) -> float:
        return self.equity_curve()[-1]

    def stats(self) -> dict[str, Any]:
        """핵심 지표. 트레이드가 없으면 값들은 None이다."""
        n = len(self.trades)
        base = {
            "trades": n,
            "wins": 0,
            "losses": 0,
            "win_rate": None,
            "avg_r": None,
            "avg_win_r": None,
            "avg_loss_r": None,
            "expectancy_r": None,
            "payoff_ratio": None,
            "profit_factor": None,
            "total_return_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "max_consecutive_losses": 0,
            "avg_bars_held": None,
            "exit_reasons": {},
        }
        if n == 0:
            return base

        wins = [t for t in self.trades if t.pnl > 0]
        losses = [t for t in self.trades if t.pnl < 0]
        gross_win = sum(t.pnl for t in wins)
        gross_loss = -sum(t.pnl for t in losses)

        streak = worst_streak = 0
        for t in self.trades:
            streak = streak + 1 if t.pnl < 0 else 0
            worst_streak = max(worst_streak, streak)

        reasons: dict[str, int] = {}
        for t in self.trades:
            reasons[t.exit_reason] = reasons.get(t.exit_reason, 0) + 1

        curve = self.equity_curve()
        peak, max_dd = curve[0], 0.0
        for v in curve:
            peak = max(peak, v)
            if peak > 0:
                max_dd = max(max_dd, (peak - v) / peak)

        base.update(
            {
                "wins": len(wins),
                "losses": len(losses),
                "win_rate": len(wins) / n,
                # R 배수의 평균이 곧 트레이드당 기대값이다. 승률만으로는 판단할 수 없다 —
                # 승률 40%도 평균 손익비가 2를 넘으면 기대값은 양수다.
                "avg_r": sum(t.r_multiple for t in self.trades) / n,
                "avg_win_r": (sum(t.r_multiple for t in wins) / len(wins)) if wins else None,
                "avg_loss_r": (sum(t.r_multiple for t in losses) / len(losses)) if losses else None,
                "profit_factor": (gross_win / gross_loss) if gross_loss > 0 else None,
                "total_return_pct": (curve[-1] / curve[0] - 1) * 100,
                "max_drawdown_pct": max_dd * 100,
                "max_consecutive_losses": worst_streak,
                "avg_bars_held": sum(t.bars_held for t in self.trades) / n,
                "exit_reasons": reasons,
            }
        )
        base["expectancy_r"] = base["avg_r"]
        if base["avg_win_r"] is not None and base["avg_loss_r"]:
            base["payoff_ratio"] = base["avg_win_r"] / abs(base["avg_loss_r"])
        return base

    def blocks(self, size: int = MIN_MEANINGFUL_TRADES) -> list[dict[str, Any]]:
        """N회 단위 구간 성적.

        전체 평균이 좋아도 특정 구간에서만 벌었다면 그 셋업은 시장 국면 하나에 얹혀
        있었을 가능성이 크다. 구간별로 갈라 봐야 그게 보인다.
        """
        if size < 1:
            raise ValueError("size는 1 이상이어야 합니다")
        out = []
        for start in range(0, len(self.trades), size):
            chunk = self.trades[start : start + size]
            wins = sum(1 for t in chunk if t.pnl > 0)
            out.append(
                {
                    "block": start // size + 1,
                    "trades": len(chunk),
                    "from": chunk[0].entry_date,
                    "to": chunk[-1].exit_date,
                    "win_rate": wins / len(chunk),
                    "expectancy_r": sum(t.r_multiple for t in chunk) / len(chunk),
                    "pnl": sum(t.pnl for t in chunk),
                }
            )
        return out

    def warnings(self) -> list[str]:
        """결과를 믿어도 되는지에 대한 경고. 비어 있지 않으면 숫자보다 이걸 먼저 읽는다."""
        out: list[str] = []
        n = len(self.trades)
        s = self.stats()

        if self.skipped_no_size > 0:
            out.append(
                f"손절폭 대비 자금이 부족해 건너뛴 신호가 {self.skipped_no_size}건이다. "
                "실제로는 진입했을 수 있으므로 표본이 과소 집계됐다."
            )
        if n == 0:
            out.append("체결된 트레이드가 0건이다. 진입 조건이 너무 좁거나 워밍업 구간이 부족하다.")
            return out
        if n < MIN_MEANINGFUL_TRADES:
            out.append(
                f"표본이 {n}건으로 {MIN_MEANINGFUL_TRADES}건 미만이다. "
                "승률·기대값 모두 우연의 범위이므로 셋업 채택 근거로 쓸 수 없다."
            )
        if self.ambiguous_exits > 0 and self.ambiguous_exits / n > 0.10:
            out.append(
                f"같은 봉에서 손절·익절이 모두 닿은 트레이드가 {self.ambiguous_exits}건"
                f"({self.ambiguous_exits / n:.0%})이다. 일봉으로는 순서를 알 수 없어 손절로 "
                "처리했으므로, 실제 성적은 이 결과와 크게 다를 수 있다. 손절폭·익절폭을 넓히거나 "
                "더 짧은 봉 데이터로 재검증할 것."
            )
        if any(t.exit_reason == "data_end" for t in self.trades):
            out.append("데이터 끝에서 강제 청산된 미청산 포지션이 있다. 마지막 트레이드는 참고만 할 것.")
        if s["expectancy_r"] is not None and 0 < s["expectancy_r"] < 0.10:
            out.append(
                f"트레이드당 기대값이 {s['expectancy_r']:.3f}R로 비용에 잠식되기 쉬운 수준이다. "
                "수수료·슬리피지 가정을 조금만 올려도 음수로 뒤집히는지 확인할 것."
            )
        if self.skipped_in_position > n:
            out.append(
                f"보유 중이라 넘긴 신호가 {self.skipped_in_position}건으로 체결 수보다 많다. "
                "신호가 몰려 나오는 셋업이므로 동시 보유 규칙을 따로 정해야 한다."
            )
        return out


def run(
    panel: dict[str, Any],
    entry: Signal,
    config: Optional[BacktestConfig] = None,
    exit_signal: Optional[Signal] = None,
) -> Result:
    """진입 조건을 전 구간에 적용한다. 동시에 한 포지션만 보유한다.

    `entry(panel, i)`가 참이면 **i+1번 봉 시가**에 매수한다. `exit_signal`을 주면 손절·익절
    이전에 그 신호가 우선하며, 해당 봉 종가에 청산한다.
    """
    cfg = config or BacktestConfig()
    n = len(panel["close"])
    dates = panel["date"]

    trades: list[Trade] = []
    equity = cfg.initial_equity
    signal_count = skipped_no_size = skipped_no_atr = skipped_in_position = 0
    ambiguous_total = 0

    i = 0
    while i < n - 1:  # 마지막 봉의 신호는 체결할 다음 봉이 없다
        if not entry(panel, i):
            i += 1
            continue
        signal_count += 1

        # 손절폭은 판단 시점(i번 봉)의 ATR로 정한다. i+1번 봉 ATR을 쓰면 미래 참조다.
        a = panel["atr"][i]
        if a is None or a <= 0:
            skipped_no_atr += 1
            i += 1
            continue

        entry_index = i + 1
        entry_price = panel["open"][entry_index] * (1 + cfg.slippage_pct)
        stop = entry_price - cfg.stop_atr_mult * a
        risk_per_share = entry_price - stop
        if risk_per_share <= 0:
            skipped_no_atr += 1
            i += 1
            continue

        shares = int((equity * cfg.risk_pct) / risk_per_share)
        if shares < 1:
            skipped_no_size += 1
            i += 1
            continue

        target = entry_price + cfg.target_atr_mult * a if cfg.target_atr_mult else None
        trade = _simulate(panel, cfg, entry_index, entry_price, stop, target, shares, risk_per_share, exit_signal)
        trades.append(trade)
        equity += trade.pnl
        if trade.ambiguous:
            ambiguous_total += 1

        # 청산 봉에서 다시 신호가 나면 그 다음 봉에 재진입할 수 있다.
        skipped_in_position += sum(1 for j in range(entry_index, trade.exit_index) if entry(panel, j))
        i = trade.exit_index

    return Result(
        trades=trades,
        config=cfg,
        bars_tested=n,
        signal_count=signal_count,
        skipped_no_size=skipped_no_size,
        skipped_no_atr=skipped_no_atr,
        skipped_in_position=skipped_in_position,
        ambiguous_exits=ambiguous_total,
        date_range=(str(dates[0]), str(dates[-1])) if n else ("", ""),
    )


def _simulate(
    panel: dict[str, Any],
    cfg: BacktestConfig,
    entry_index: int,
    entry_price: float,
    stop: float,
    target: Optional[float],
    shares: int,
    risk_per_share: float,
    exit_signal: Optional[Signal],
) -> Trade:
    """진입 이후 봉을 하나씩 진행하며 청산 지점을 찾는다."""
    n = len(panel["close"])
    highs, lows, closes, opens = panel["high"], panel["low"], panel["close"], panel["open"]
    ambiguous = False
    initial_stop = stop

    exit_index = n - 1
    exit_price = closes[-1]
    reason = "data_end"

    for j in range(entry_index, n):
        # 갭 체결. 진입 봉은 이미 시가에 들어갔으므로 건너뛴다.
        if j > entry_index:
            o = opens[j]
            if o <= stop:
                exit_index, exit_price, reason = j, o, "gap_stop"
                break
            if target is not None and o >= target:
                exit_index, exit_price, reason = j, o, "gap_target"
                break

        hit_stop = lows[j] <= stop
        hit_target = target is not None and highs[j] >= target
        if hit_stop and hit_target:
            # 일봉으로는 순서를 알 수 없다. 보수적으로 손절이 먼저였다고 본다.
            ambiguous = True
            exit_index, exit_price, reason = j, stop, "stop"
            break
        if hit_stop:
            # 최초 손절가보다 위라면 추적손절이 끌어올린 자리에서 나간 것이다.
            exit_index, exit_price = j, stop
            reason = "trail" if stop > initial_stop else "stop"
            break
        if hit_target:
            exit_index, exit_price, reason = j, target, "target"
            break

        held = j - entry_index + 1
        if exit_signal is not None and exit_signal(panel, j):
            exit_index, exit_price, reason = j, closes[j], "signal"
            break
        if cfg.max_hold_bars is not None and held >= cfg.max_hold_bars:
            exit_index, exit_price, reason = j, closes[j], "time"
            break

        # 추적손절은 이 봉 종가로 갱신하고 **다음 봉부터** 적용한다. 같은 봉 안에서
        # 올린 손절가를 그 봉의 저가와 비교하면 미래 참조가 된다.
        if cfg.trail_atr_mult:
            a = panel["atr"][j]
            if a is not None:
                stop = max(stop, closes[j] - cfg.trail_atr_mult * a)

    # 매도 시 세금은 손익이 아니라 **매도 금액 전체**에 붙는다. 손실 난 거래에서도 나간다.
    net_exit = exit_price * (1 - cfg.slippage_pct)
    pnl = (
        shares * (net_exit - entry_price)
        - 2 * shares * cfg.commission_per_share
        - shares * (entry_price + net_exit) * cfg.commission_pct
        - shares * net_exit * cfg.sell_tax_pct
    )
    return Trade(
        entry_index=entry_index,
        entry_date=str(panel["date"][entry_index]),
        entry_price=entry_price,
        exit_index=exit_index,
        exit_date=str(panel["date"][exit_index]),
        exit_price=exit_price,
        shares=shares,
        stop_price=entry_price - risk_per_share,
        risk_per_share=risk_per_share,
        exit_reason=reason,
        pnl=pnl,
        r_multiple=pnl / (shares * risk_per_share),
        bars_held=exit_index - entry_index + 1,
        ambiguous=ambiguous,
    )


def random_baseline(
    panel: dict[str, Any],
    result: Result,
    config: Optional[BacktestConfig] = None,
    trials: int = 200,
    seed: int = 42,
) -> dict[str, Any]:
    """무작위 진입 + 동일한 청산 규칙으로 같은 횟수만큼 매매했을 때의 분포.

    셋업의 성적 중 얼마가 진입 조건 덕분이고 얼마가 청산 규칙·상승장 덕분인지 가른다.
    기대값이 무작위 분포의 중앙값 근처라면 그 진입 조건은 아무것도 하지 않는 것이다.

    반환의 `percentile`은 무작위 시행 중 몇 %가 셋업보다 나빴는지다. 90 이상이면 진입
    조건이 기여했다고 볼 여지가 있고, 50 근처면 없다.
    """
    cfg = config or result.config
    n = len(panel["close"])
    eligible = [i for i in range(n - 1) if panel["atr"][i] is not None]
    if not eligible or not result.trades:
        return {"trials": 0, "percentile": None, "note": "비교할 표본이 없다"}

    rate = min(1.0, result.signal_count / len(eligible)) if result.signal_count else 0.0
    if rate <= 0:
        return {"trials": 0, "percentile": None, "note": "셋업 신호가 없어 비교할 수 없다"}

    setup_r = result.stats()["expectancy_r"]
    samples: list[float] = []
    for t in range(trials):
        rng = random.Random(seed + t)
        # 신호 빈도만 맞춘 무작위 진입. 조건의 '내용'만 제거하고 매매 횟수는 비슷하게 둔다.
        fire = {i for i in eligible if rng.random() < rate}
        r = run(panel, lambda p, i, _f=fire: i in _f, cfg)
        if len(r.trades) >= 5:  # 표본이 너무 작은 시행은 분포를 왜곡한다
            samples.append(r.stats()["expectancy_r"])

    if not samples:
        return {"trials": 0, "percentile": None, "note": "유효한 무작위 시행이 없었다"}

    samples.sort()
    below = sum(1 for v in samples if v < setup_r)
    mid = len(samples) // 2
    return {
        "trials": len(samples),
        "setup_expectancy_r": setup_r,
        "baseline_mean_r": sum(samples) / len(samples),
        "baseline_median_r": samples[mid] if len(samples) % 2 else (samples[mid - 1] + samples[mid]) / 2,
        "baseline_best_r": samples[-1],
        "baseline_worst_r": samples[0],
        "percentile": below / len(samples) * 100,
    }


def _fmt(v: Optional[float], spec: str = ".2f", dash: str = "—") -> str:
    return dash if v is None else format(v, spec)


def format_report(
    result: Result,
    baseline: Optional[dict[str, Any]] = None,
    block_size: int = MIN_MEANINGFUL_TRADES,
) -> str:
    """사람이 읽는 형식으로 정리한다. 경고를 맨 뒤가 아니라 위쪽에 둔다."""
    s = result.stats()
    cfg = result.config
    lines = [
        "=" * 62,
        "규칙 검증 결과",
        "=" * 62,
        f"검증 구간         {result.date_range[0]} ~ {result.date_range[1]}  ({result.bars_tested}봉)",
        f"규칙              손절 {cfg.stop_atr_mult}xATR / "
        f"익절 {f'{cfg.target_atr_mult}xATR' if cfg.target_atr_mult else '없음'} / "
        f"추적손절 {f'{cfg.trail_atr_mult}xATR' if cfg.trail_atr_mult else '없음'} / "
        f"보유상한 {f'{cfg.max_hold_bars}봉' if cfg.max_hold_bars else '무제한'}",
        f"                  트레이드당 리스크 {cfg.risk_pct:.1%}",
        f"비용              슬리피지 편도 {cfg.slippage_pct:.3%} / "
        f"수수료 {cfg.commission_pct:.3%} / 매도세 {cfg.sell_tax_pct:.3%}"
        + (f" / 주당 {cfg.commission_per_share}" if cfg.commission_per_share else ""),
        f"                  왕복 {cfg.round_trip_cost_pct:.3f}% "
        "— 트레이드당 기대값이 이보다 작으면 비용이 다 먹는다",
        "",
    ]

    warns = result.warnings()
    if warns:
        lines.append("⚠ 경고 — 아래 숫자보다 먼저 읽을 것")
        lines.extend(f"  · {w}" for w in warns)
        lines.append("")

    if s["trades"] == 0:
        return "\n".join(lines)

    lines += [
        f"신호 {result.signal_count}건 중 체결 {s['trades']}건"
        f"  (보유중 제외 {result.skipped_in_position}, 자금부족 {result.skipped_no_size}, "
        f"워밍업 {result.skipped_no_atr})",
        "",
        f"승률              {s['win_rate']:.1%}  ({s['wins']}승 {s['losses']}패)",
        f"트레이드당 기대값   {s['expectancy_r']:+.3f}R",
        f"  평균 이익/손실   {_fmt(s['avg_win_r'], '+.2f')}R / {_fmt(s['avg_loss_r'], '+.2f')}R"
        f"  (손익비 {_fmt(s['payoff_ratio'])})",
        f"수익팩터          {_fmt(s['profit_factor'])}",
        f"누적수익률        {s['total_return_pct']:+.1f}%   최대낙폭 {s['max_drawdown_pct']:.1f}%",
        f"최대 연속손실      {s['max_consecutive_losses']}회   평균 보유 {s['avg_bars_held']:.1f}봉",
        "",
        "청산 사유",
    ]
    for reason, count in sorted(s["exit_reasons"].items(), key=lambda kv: -kv[1]):
        lines.append(f"  {EXIT_REASONS.get(reason, reason):<16} {count}건")

    blocks = result.blocks(block_size)
    if len(blocks) > 1:
        lines += ["", f"{block_size}회 단위 구간 성적 (한 구간에만 얹혀 있는지 확인)"]
        for b in blocks:
            lines.append(
                f"  #{b['block']}  {b['from']}~{b['to']}  {b['trades']:>3}건  "
                f"승률 {b['win_rate']:.0%}  기대값 {b['expectancy_r']:+.3f}R"
            )

    if baseline and baseline.get("percentile") is not None:
        lines += [
            "",
            f"무작위 진입 대비 ({baseline['trials']}회 시행, 청산 규칙 동일)",
            f"  셋업 {baseline['setup_expectancy_r']:+.3f}R  vs  "
            f"무작위 중앙값 {baseline['baseline_median_r']:+.3f}R "
            f"(범위 {baseline['baseline_worst_r']:+.3f} ~ {baseline['baseline_best_r']:+.3f})",
            f"  백분위 {baseline['percentile']:.0f}%",
        ]
        if baseline["percentile"] < 70:
            lines.append("  → 무작위 진입과 구분되지 않는다. 성적은 청산 규칙이나 구간 상승 덕이다.")
        elif baseline["percentile"] < 90:
            lines.append("  → 우위가 있다고 단정하기 어렵다. 다른 종목·기간에서 재확인할 것.")
        else:
            lines.append("  → 진입 조건이 기여했을 여지가 있다. 다만 한 종목·한 구간의 결과다.")

    lines += [
        "",
        "이 결과는 과거 한 구간의 기록이지 미래 수익의 근거가 아니다.",
        "파라미터를 바꿔가며 최고 성적을 고르는 순간 검증이 아니라 과최적화가 된다.",
        "=" * 62,
    ]
    return "\n".join(lines)
