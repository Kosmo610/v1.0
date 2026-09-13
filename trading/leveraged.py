"""레버리지·양방향(롱/숏) 매매 검증기 — 순수 표준 라이브러리.

`backtest.py`는 **현물 계좌 기준**이라 롱만, 레버리지 없이 계산한다. 이 모듈은 전제가
다른 매매 — 증거금으로 배수 포지션을 잡고 숏도 같이 하는 매매(개별주 선물·CFD·신용) — 를
위한 것이다. 지표 계산(`build_panel`)과 성적 통계(`Result`)는 `backtest.py` 것을 그대로
쓰므로, 두 검증기의 숫자는 같은 뜻으로 읽을 수 있다.

배수가 붙으면 네 가지가 달라진다. 이 모듈이 따로 있는 이유다.

1. **수량을 리스크에서 역산할 수 없다.** 현물 검증기는 "한 번 틀렸을 때 계좌의 1%만
   잃도록" 수량을 정한다. 배수를 5배로 고정한다는 것은 반대로 **수량을 먼저 못 박는
   것**이라, 한 번에 잃는 금액은 손절폭이 멋대로 정한다. 손절폭이 주가의 10%면 계좌의
   50%다. 두 방식은 동시에 성립하지 않는다 — 이 모듈은 배수 고정 쪽을 계산하고,
   그 대가로 나오는 "한 번에 계좌의 몇 %"를 리포트 맨 위에 찍는다.
2. **강제청산이 생긴다.** 현물은 반토막이 나도 들고 버틸 수 있지만 증거금 거래는 그
   전에 잘린다. 손절선보다 청산선이 가까우면 그 트레이드의 결과는 손절가가 아니라
   청산가로 정해진다 — 되돌아올 자리였어도 이미 나간 뒤다.
3. **갭 한 방에 끝날 수 있다.** 배수 L에서 1/L 만큼의 역방향 갭이면 증거금이 전액
   사라진다. 5배면 20%다. 손절을 걸어놨든 아니든 갭에는 소용이 없다.
4. **보유비용이 붙는다.** 이자·대차수수료는 들고 있는 날수만큼 나가고, 배수만큼 커진다.

숏은 롱의 거울상으로 계산하지만 **위험은 대칭이 아니다.** 롱의 최대 손실은 주가 0까지고
숏은 상한이 없다. 이 모듈은 부호만 뒤집어 계산하므로, 그 비대칭은 계산이 아니라 읽는
사람이 감안해야 한다.

`backtest.py`가 막아둔 네 가지(미래 참조·봉 안 동시 도달·갭·비용)는 여기서도 같은 방식으로
막는다. 진입은 항상 다음 봉 시가, 손절 판단은 진입 시점 ATR, 동시 도달은 손절 우선이다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Optional

from .backtest import Result

LONG = "long"
SHORT = "short"

# 진입 신호는 backtest.Signal과 같다: (패널, 봉 인덱스) -> bool.
Signal = Callable[[dict[str, Any], int], bool]

# 청산 신호는 방향을 받는다. 같은 "확장된 자리"라도 롱과 숏은 반대쪽이기 때문이다.
ExitSignal = Callable[[dict[str, Any], int, str], bool]

EXIT_REASONS = {
    "stop": "손절",
    "gap_stop": "갭 손절",
    "liquidation": "강제청산",
    "gap_liquidation": "갭 강제청산",
    "target": "익절",
    "gap_target": "갭 익절",
    "trail": "추적손절",
    "signal": "청산신호",
    "time": "보유기간 만료",
    "data_end": "데이터 끝(미청산)",
}

# 한 번의 손실이 계좌에서 차지하는 비율이 이 값을 넘으면 리포트가 경고한다.
# 근거는 취향이 아니라 산수다: 계좌의 25%를 잃으면 본전까지 +33%가 필요하고,
# 50%면 +100%가 필요하다. 연속 손실을 견딜 수 있는 구간을 한참 벗어난다.
HEAVY_LOSS_PCT = 0.25


def _sign(direction: str) -> int:
    """롱 +1, 숏 -1. 모든 가격 비교를 이 부호 하나로 뒤집는다."""
    if direction == LONG:
        return 1
    if direction == SHORT:
        return -1
    raise ValueError(f"direction은 '{LONG}' 또는 '{SHORT}'여야 합니다 (받은 값: {direction!r})")


def _ready(*values: Optional[float]) -> bool:
    return all(v is not None for v in values)


# ---------------------------------------------------------------------------
# 설정
# ---------------------------------------------------------------------------


@dataclass
class LeverageConfig:
    """배수 고정 매매의 규칙. `BacktestConfig`와 달리 `risk_pct`가 없다 — 배수를 고정하면
    한 번에 거는 리스크는 내가 정하는 값이 아니라 손절폭에서 **나오는** 값이기 때문이다.

    기본값 중 비용·청산 관련 항목은 전부 0 또는 None, 즉 **"비용 없음 / 청산 없음"이라는
    가장 낙관적인 가정**이다. 상품(개별주 선물·CFD·신용융자)마다 실제 값이 달라서 아무
    숫자나 넣으면 조용히 틀린 결과가 나오므로, 모르는 값을 그럴듯하게 채우는 대신 0으로
    두고 `leverage_warnings()`가 "그 가정으로 계산했다"고 경고하게 했다.
    """

    leverage: float = 5.0
    capital_fraction: float = 1.0    # 한 번에 증거금으로 넣는 계좌 비율 (1.0 = 전액)
    stop_atr_mult: float = 2.0
    target_atr_mult: Optional[float] = 3.0
    trail_atr_mult: Optional[float] = None
    max_hold_bars: Optional[int] = 20
    initial_equity: float = 10_000.0
    slippage_pct: float = 0.0005     # 편도. 롱은 비싸게 사고 숏은 싸게 판다
    commission_pct: float = 0.0
    commission_per_share: float = 0.0
    sell_fee_pct: float = 0.0        # 매도 체결에만 붙는 비용(미국 규제수수료 등)
    financing_apr: float = 0.0       # 보유 중 연이자율. 명목금액(배수 포함) 기준
    short_borrow_apr: float = 0.0    # 숏에만 추가로 붙는 대차 연이자율
    # 유지증거금 / 개시증거금 비율. None이면 "계좌가 0이 될 때까지 안 잘린다"는
    # 가장 낙관적인 가정이다. 실제 값은 증권사 약관에서 확인해 넣어야 한다.
    maintenance_margin_ratio: Optional[float] = None

    def __post_init__(self) -> None:
        if self.leverage <= 0:
            raise ValueError(f"leverage는 0보다 커야 합니다 (받은 값: {self.leverage})")
        if not 0 < self.capital_fraction <= 1:
            raise ValueError("capital_fraction은 0 초과 1 이하여야 합니다")
        if self.stop_atr_mult <= 0:
            raise ValueError("stop_atr_mult는 0보다 커야 합니다")
        if self.max_hold_bars is not None and self.max_hold_bars < 1:
            raise ValueError("max_hold_bars는 1 이상이어야 합니다")
        if self.maintenance_margin_ratio is not None and not 0 <= self.maintenance_margin_ratio < 1:
            raise ValueError("maintenance_margin_ratio는 0 이상 1 미만이어야 합니다")
        for name in ("slippage_pct", "commission_pct", "commission_per_share",
                     "sell_fee_pct", "financing_apr", "short_borrow_apr"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name}는 0 이상이어야 합니다")

    @property
    def round_trip_cost_pct(self) -> float:
        """한 번 사고파는 데 드는 비용(체결금액 대비 %). 보유비용은 날수에 따라 달라져서
        여기 들어가지 않는다."""
        return (2 * self.slippage_pct + 2 * self.commission_pct + self.sell_fee_pct) * 100

    @property
    def wipeout_move_pct(self) -> float:
        """증거금이 전액 사라지는 역방향 변동폭(%). 배수의 역수다 — 5배면 20%."""
        return 100.0 / self.leverage

    @property
    def liquidation_move_pct(self) -> float:
        """강제청산까지의 역방향 변동폭(%). 유지증거금 기준을 안 넣었으면 전액 소진과 같다."""
        r = self.maintenance_margin_ratio or 0.0
        return (1.0 - r) * 100.0 / self.leverage

    def account_loss_pct(self, price_move_pct: float) -> float:
        """주가가 역방향으로 `price_move_pct`% 움직였을 때 계좌가 잃는 비율(%).

        배수 매매에서 가장 먼저 계산해야 할 값이다. 5배에서 주가 10% = 계좌 50%.
        """
        return price_move_pct * self.leverage * self.capital_fraction


# ---------------------------------------------------------------------------
# 진입·청산 신호 (추세 매매, 양방향)
# ---------------------------------------------------------------------------


def trend_pullback_long(panel: dict[str, Any], i: int, adx_min: float = 25.0) -> bool:
    """상승 추세의 눌림목. `backtest.trend_pullback()`과 같은 조건이다.

    정배열(중기선 > 장기선) 상태에서 단기선 아래로 눌렸지만 중기선은 지키는 자리.
    """
    a = panel["adx"][i]
    ef, em, es = panel["ema_fast"][i], panel["ema_mid"][i], panel["ema_slow"][i]
    if not _ready(a, ef, em, es):
        return False
    close = panel["close"][i]
    return a >= adx_min and em > es and close <= ef and close > em


def trend_bounce_short(panel: dict[str, Any], i: int, adx_min: float = 25.0) -> bool:
    """하락 추세의 반등. 눌림목을 위아래로 뒤집은 조건이다.

    역배열(중기선 < 장기선) 상태에서 단기선 위로 반등했지만 중기선은 못 넘는 자리.
    "눌림목에서 산다"의 거울상은 "반등에서 판다"이지 "신저가에서 판다"가 아니다 —
    이미 빠질 대로 빠진 자리에서 숏을 잡으면 손절선까지의 거리가 멀어져서, 배수 매매에서는
    그 한 번이 계좌를 정리한다.
    """
    a = panel["adx"][i]
    ef, em, es = panel["ema_fast"][i], panel["ema_mid"][i], panel["ema_slow"][i]
    if not _ready(a, ef, em, es):
        return False
    close = panel["close"][i]
    return a >= adx_min and em < es and close >= ef and close < em


def spike_exit(mult: float = 1.5) -> ExitSignal:
    """"슈팅 나오면 판다"를 기계가 판정할 수 있는 조건으로 바꾼 것.

    종가가 단기 이평(20일)에서 유리한 방향으로 `mult` x ATR 이상 벌어지면 청산한다.
    `checklist.EXTENDED_ATR`과 같은 기준이고 방향만 반대다 — 확장된 자리는 **사지 않고,
    이미 들고 있으면 판다.** 판단은 종가, 체결은 그 봉 종가로 계산한다.

    고정 익절(`target_atr_mult`)과 같이 쓰면 둘 중 먼저 닿는 쪽이 이긴다. 어느 쪽이
    실제로 일을 했는지는 리포트의 청산 사유에서 갈라 볼 수 있다.
    """
    if mult <= 0:
        raise ValueError("mult는 0보다 커야 합니다")

    def signal(panel: dict[str, Any], i: int, direction: str) -> bool:
        ef, a = panel["ema_fast"][i], panel["atr"][i]
        if not _ready(ef, a):
            return False
        return _sign(direction) * (panel["close"][i] - ef) >= mult * a

    return signal


# ---------------------------------------------------------------------------
# 체결 기록과 결과
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LevTrade:
    """체결 한 건. `backtest.Trade`에 방향·명목금액·청산 정보를 더한 것이다.

    `Result`의 통계 함수들이 읽는 속성(pnl, r_multiple, exit_reason, entry_date,
    exit_date, bars_held)을 같은 이름으로 갖고 있어서, 현물 검증기의 `Result`를 그대로
    재사용한다. 두 검증기의 승률·기대값이 같은 정의로 계산된다는 뜻이다.
    """

    direction: str
    entry_index: int
    entry_date: str
    entry_price: float
    exit_index: int
    exit_date: str
    exit_price: float
    shares: int
    notional: float            # 명목금액 = 수량 x 진입가 (배수가 곱해진 뒤의 크기)
    margin: float              # 실제로 묶인 증거금
    stop_price: float
    liquidation_price: float
    risk_per_share: float
    exit_reason: str
    pnl: float
    r_multiple: float
    # 진입 시점에 계좌에서 실제로 걸린 비율. 손절선과 청산선 중 **가까운 쪽**까지의
    # 거리로 계산한다 — 손절폭이 청산선보다 넓으면 걸린 돈은 손절폭이 아니라 증거금이다.
    account_risk_pct: float
    financing_cost: float
    days_held: int             # 이자 계산에 쓴 달력 일수
    bars_held: int
    ambiguous: bool = False
    liquidated: bool = False

    @property
    def is_win(self) -> bool:
        return self.pnl > 0


@dataclass
class LevResult(Result):
    """`backtest.Result`에 배수 매매 고유 정보를 더한 것.

    승률·기대값·최대낙폭·구간별 성적은 상속받은 그대로 쓴다. 다른 것은 "얼마나 위험하게
    벌었나"를 재는 항목들이다 — 배수 매매에서는 같은 기대값이라도 한 번에 거는 크기가
    다르면 전혀 다른 매매다.
    """

    liquidations: int = 0
    ruined_at: Optional[str] = None       # 계좌가 0 이하가 된 날짜 (없으면 None)
    skipped_conflict: int = 0             # 롱·숏 신호가 같은 봉에 겹쳐 건너뛴 수
    long_trades: int = 0
    short_trades: int = 0
    total_financing: float = 0.0

    def account_risk_stats(self) -> dict[str, Any]:
        """한 번의 진입이 계좌에서 차지한 리스크 분포. 배수 매매의 핵심 지표다."""
        risks = [t.account_risk_pct for t in self.trades]
        if not risks:
            return {"max": None, "avg": None, "over_heavy": 0}
        return {
            "max": max(risks),
            "avg": sum(risks) / len(risks),
            "over_heavy": sum(1 for r in risks if r >= HEAVY_LOSS_PCT),
        }

    def direction_stats(self) -> dict[str, dict[str, Any]]:
        """롱과 숏을 갈라서 본 성적. 한쪽이 다른 쪽 손실을 덮고 있는지 확인용."""
        out: dict[str, dict[str, Any]] = {}
        for d in (LONG, SHORT):
            sub = [t for t in self.trades if t.direction == d]
            if not sub:
                out[d] = {"trades": 0, "win_rate": None, "expectancy_r": None, "pnl": 0.0}
                continue
            wins = sum(1 for t in sub if t.pnl > 0)
            out[d] = {
                "trades": len(sub),
                "win_rate": wins / len(sub),
                "expectancy_r": sum(t.r_multiple for t in sub) / len(sub),
                "pnl": sum(t.pnl for t in sub),
            }
        return out

    def warnings(self) -> list[str]:
        return super().warnings() + leverage_warnings(self)


def leverage_warnings(result: "LevResult") -> list[str]:
    """배수 매매에서만 생기는 경고. 숫자보다 먼저 읽어야 하는 항목들이다."""
    cfg = result.config
    out: list[str] = []

    if result.ruined_at:
        final = result.equity_curve()[-1]
        out.append(
            f"{result.ruined_at}에 계좌가 0 이하가 됐다. 그 뒤 구간은 검증되지 않았고, "
            "이 성적표의 나머지 숫자는 의미가 없다."
        )
        if final < 0:
            out.append(
                f"손실이 원금을 {abs(final):,.0f} 넘겼다. 증거금 거래에서 원금을 넘는 손실은 "
                "사라지는 것이 아니라 빚으로 남는다 — 현물 검증기에는 없는 결과다."
            )
    if result.liquidations:
        out.append(
            f"강제청산으로 끝난 트레이드가 {result.liquidations}건이다. 손절선이 아니라 "
            "증거금이 먼저 바닥나 잘린 것이므로, 되돌아올 자리였어도 복구할 기회가 없었다."
        )
    if getattr(cfg, "maintenance_margin_ratio", None) is None:
        out.append(
            "유지증거금 기준을 넣지 않아 '계좌가 0이 될 때까지 안 잘린다'고 가정했다. "
            "실제로는 그 전에 반대매매되므로 실제 성적은 이 결과보다 나쁘다."
        )
    if getattr(cfg, "financing_apr", 0) == 0 and getattr(cfg, "short_borrow_apr", 0) == 0:
        out.append(
            "보유비용(이자·대차수수료)을 0으로 두고 계산했다. 증거금 거래는 들고 있는 "
            "날수만큼 비용이 나가고 그 크기는 배수만큼 커지므로, 실제 기대값은 더 낮다."
        )

    risk = result.account_risk_stats()
    if risk["max"] is not None:
        out.append(
            f"한 번의 손절이 계좌에서 차지한 비율: 평균 {risk['avg']:.1%}, 최대 {risk['max']:.1%}. "
            f"배수 {cfg.leverage:g}배에서는 주가가 {cfg.wipeout_move_pct:.0f}%만 역방향으로 "
            "움직여도 증거금이 전액 사라진다."
        )
        if risk["over_heavy"]:
            out.append(
                f"손절 한 번에 계좌의 {HEAVY_LOSS_PCT:.0%} 이상이 걸린 트레이드가 "
                f"{risk['over_heavy']}건이다. 이 크기에서는 연속 손실 2~3회가 곧 계좌 정리다."
            )

    s = result.stats()
    if s["expectancy_r"] is not None and s["expectancy_r"] > 0 and s["total_return_pct"] < 0:
        out.append(
            f"트레이드당 기대값은 {s['expectancy_r']:+.3f}R로 양수인데 누적수익률은 "
            f"{s['total_return_pct']:+.1f}%다. 한 번에 거는 크기가 커서 복리가 거꾸로 작동한 "
            "결과다 — 계좌의 절반을 잃으면 본전까지 +100%가 필요하기 때문에, 평균이 양수라도 "
            "순서에 따라 계좌가 줄어든다. 진입 조건을 고쳐서 해결되는 문제가 아니라 "
            "배수·투입비율을 줄여야 하는 문제다."
        )
    if s["max_consecutive_losses"] and risk["avg"]:
        # 평균 손실 크기로 최대 연속 손실을 그대로 맞았을 때 남는 계좌.
        survive = (1 - risk["avg"]) ** s["max_consecutive_losses"]
        out.append(
            f"최대 연속손실 {s['max_consecutive_losses']}회를 평균 크기로 그대로 맞으면 "
            f"계좌는 {survive:.0%}만 남는다 (복구에 +{(1 / survive - 1) * 100:.0f}% 필요)."
            if survive > 0 else "최대 연속손실을 그대로 맞으면 계좌가 남지 않는다."
        )
    return out


# ---------------------------------------------------------------------------
# 검증 실행
# ---------------------------------------------------------------------------


def run_leveraged(
    panel: dict[str, Any],
    entry_long: Optional[Signal] = None,
    entry_short: Optional[Signal] = None,
    config: Optional[LeverageConfig] = None,
    exit_signal: Optional[ExitSignal] = None,
) -> LevResult:
    """진입 조건을 전 구간에 적용한다. 동시에 한 포지션만 보유한다.

    `entry_long`/`entry_short` 중 최소 하나는 있어야 한다. 같은 봉에서 둘 다 참이면
    **어느 쪽도 잡지 않고** 건너뛴다(`skipped_conflict`). 어느 쪽을 우선할지는 규칙이
    정해야 할 문제이지 검증기가 임의로 정할 문제가 아니다.

    체결 전제는 현물 검증기와 같다: i번 봉 종가로 판단하고 **i+1번 봉 시가**에 들어간다.
    """
    if entry_long is None and entry_short is None:
        raise ValueError("entry_long 또는 entry_short 중 하나는 있어야 합니다")
    cfg = config or LeverageConfig()
    n = len(panel["close"])
    dates = panel["date"]

    trades: list[LevTrade] = []
    equity = cfg.initial_equity
    signal_count = skipped_no_size = skipped_no_atr = skipped_in_position = 0
    skipped_conflict = ambiguous_total = liquidations = 0
    ruined_at: Optional[str] = None

    i = 0
    while i < n - 1:  # 마지막 봉의 신호는 체결할 다음 봉이 없다
        want_long = bool(entry_long and entry_long(panel, i))
        want_short = bool(entry_short and entry_short(panel, i))
        if not (want_long or want_short):
            i += 1
            continue
        if want_long and want_short:
            skipped_conflict += 1
            i += 1
            continue

        signal_count += 1
        direction = LONG if want_long else SHORT
        sign = _sign(direction)

        # 손절폭은 판단 시점(i번 봉) ATR로 정한다. i+1번 봉 값을 쓰면 미래 참조다.
        a = panel["atr"][i]
        if a is None or a <= 0:
            skipped_no_atr += 1
            i += 1
            continue

        entry_index = i + 1
        entry_price = panel["open"][entry_index] * (1 + sign * cfg.slippage_pct)
        if entry_price <= 0:
            skipped_no_atr += 1
            i += 1
            continue

        # 배수 고정 사이징. 리스크가 아니라 명목금액이 수량을 정한다.
        margin = equity * cfg.capital_fraction
        shares = int(margin * cfg.leverage / entry_price)
        if shares < 1:
            skipped_no_size += 1
            i += 1
            continue

        stop = entry_price - sign * cfg.stop_atr_mult * a
        risk_per_share = abs(entry_price - stop)
        if risk_per_share <= 0:
            skipped_no_atr += 1
            i += 1
            continue
        target = entry_price + sign * cfg.target_atr_mult * a if cfg.target_atr_mult else None

        trade = _simulate(panel, cfg, direction, entry_index, entry_price, stop,
                          target, shares, risk_per_share, equity, exit_signal)
        trades.append(trade)
        equity += trade.pnl
        if trade.ambiguous:
            ambiguous_total += 1
        if trade.liquidated:
            liquidations += 1

        if equity <= 0:
            # 증거금이 남지 않았다. 이 뒤로는 매매 자체가 불가능하므로 검증을 멈춘다.
            ruined_at = trade.exit_date
            break

        entry_fn = entry_long if direction == LONG else entry_short
        if entry_fn is not None:
            skipped_in_position += sum(
                1 for j in range(entry_index, trade.exit_index) if entry_fn(panel, j)
            )
        i = trade.exit_index

    result = LevResult(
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
    result.liquidations = liquidations
    result.ruined_at = ruined_at
    result.skipped_conflict = skipped_conflict
    result.long_trades = sum(1 for t in trades if t.direction == LONG)
    result.short_trades = sum(1 for t in trades if t.direction == SHORT)
    result.total_financing = sum(t.financing_cost for t in trades)
    return result


def _liquidation_price(entry_price: float, sign: int, cfg: LeverageConfig) -> float:
    """증거금이 유지 기준 아래로 떨어지는 가격.

    개시증거금 M = 명목금액 / 배수이고, 평가손실이 (1 - 유지비율) x M 에 닿으면 잘린다.
    주당으로 정리하면 진입가에서 `(1 - 유지비율) / 배수` 비율만큼 역방향으로 간 자리다.
    유지비율을 안 넣었으면(None) 증거금이 전액 사라지는 자리, 즉 배수의 역수다.

    계좌의 나머지 돈이 자동으로 증거금에 보태지는지는 증권사마다 다르므로, 여기서는
    **보태지지 않는다**고 본다(보수적).
    """
    r = cfg.maintenance_margin_ratio or 0.0
    return entry_price * (1 - sign * (1 - r) / cfg.leverage)


def _calendar_days(d1: str, d2: str, fallback: int) -> int:
    """이자 계산용 보유 일수. 날짜가 YYYYMMDD면 달력 기준(주말 포함), 아니면 봉 수."""
    try:
        a = datetime.strptime(str(d1), "%Y%m%d")
        b = datetime.strptime(str(d2), "%Y%m%d")
    except ValueError:
        return fallback
    return max((b - a).days, 0)


def _simulate(
    panel: dict[str, Any],
    cfg: LeverageConfig,
    direction: str,
    entry_index: int,
    entry_price: float,
    stop: float,
    target: Optional[float],
    shares: int,
    risk_per_share: float,
    equity: float,
    exit_signal: Optional[ExitSignal],
) -> LevTrade:
    """진입 이후 봉을 하나씩 진행하며 청산 지점을 찾는다.

    손절선과 청산선 중 **진입가에 가까운 쪽이 먼저 닿는다.** 가격은 둘 사이를 건너뛰지
    못하기 때문이다. 손절폭이 청산선보다 넓게 잡혔다면 그 손절은 한 번도 쓰이지 않는다 —
    배수 매매에서 "손절 걸어놨으니 괜찮다"가 성립하지 않는 자리가 바로 여기다.
    """
    sign = _sign(direction)
    n = len(panel["close"])
    highs, lows, closes, opens = panel["high"], panel["low"], panel["close"], panel["open"]
    ambiguous = False
    initial_stop = stop
    margin = equity * cfg.capital_fraction
    liq = _liquidation_price(entry_price, sign, cfg)
    # 진입 시점에 실제로 걸린 폭: 손절선과 청산선 중 **가까운 쪽**이다.
    initial_guard = stop if sign * (stop - liq) >= 0 else liq

    exit_index = n - 1
    exit_price = closes[-1]
    reason = "data_end"
    liquidated = False

    for j in range(entry_index, n):
        # 손절선과 청산선 중 진입가에 가까운 쪽이 이 봉에서 유효한 방어선이다.
        # (추적손절로 손절선이 유리한 쪽으로 올라가면 그쪽이 먼저 닿는다.)
        stop_is_binding = sign * (stop - liq) >= 0
        guard = stop if stop_is_binding else liq

        # 갭 체결. 진입 봉은 이미 시가에 들어갔으므로 건너뛴다.
        if j > entry_index:
            o = opens[j]
            if sign * (o - guard) <= 0:
                exit_index, exit_price = j, o
                # 시가가 청산선까지 넘겨서 열렸으면 증거금은 이미 없다.
                liquidated = sign * (o - liq) <= 0
                reason = "gap_liquidation" if liquidated else "gap_stop"
                break
            if target is not None and sign * (o - target) >= 0:
                exit_index, exit_price, reason = j, o, "gap_target"
                break

        adverse = lows[j] if sign > 0 else highs[j]
        favorable = highs[j] if sign > 0 else lows[j]
        hit_guard = sign * (adverse - guard) <= 0
        hit_target = target is not None and sign * (favorable - target) >= 0

        if hit_guard and hit_target:
            # 일봉으로는 순서를 알 수 없다. 보수적으로 손실 쪽이 먼저였다고 본다.
            ambiguous = True
            hit_target = False
        if hit_guard:
            exit_index, exit_price = j, guard
            liquidated = not stop_is_binding
            if liquidated:
                reason = "liquidation"
            else:
                reason = "trail" if sign * (stop - initial_stop) > 0 else "stop"
            break
        if hit_target:
            exit_index, exit_price, reason = j, target, "target"
            break

        held = j - entry_index + 1
        if exit_signal is not None and exit_signal(panel, j, direction):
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
                moved = closes[j] - sign * cfg.trail_atr_mult * a
                stop = max(stop, moved) if sign > 0 else min(stop, moved)

    net_exit = exit_price * (1 - sign * cfg.slippage_pct)
    notional = shares * entry_price
    days = _calendar_days(
        str(panel["date"][entry_index]), str(panel["date"][exit_index]),
        exit_index - entry_index + 1,
    )
    apr = cfg.financing_apr + (cfg.short_borrow_apr if direction == SHORT else 0.0)
    financing = notional * apr * days / 365.0

    # 매도 체결에만 붙는 비용: 롱은 청산할 때, 숏은 진입할 때다.
    sell_value = shares * (net_exit if sign > 0 else entry_price)
    pnl = (
        shares * sign * (net_exit - entry_price)
        - 2 * shares * cfg.commission_per_share
        - shares * (entry_price + net_exit) * cfg.commission_pct
        - sell_value * cfg.sell_fee_pct
        - financing
    )
    return LevTrade(
        direction=direction,
        entry_index=entry_index,
        entry_date=str(panel["date"][entry_index]),
        entry_price=entry_price,
        exit_index=exit_index,
        exit_date=str(panel["date"][exit_index]),
        exit_price=exit_price,
        shares=shares,
        notional=notional,
        margin=margin,
        stop_price=initial_stop,
        liquidation_price=liq,
        risk_per_share=risk_per_share,
        exit_reason=reason,
        pnl=pnl,
        r_multiple=pnl / (shares * risk_per_share),
        account_risk_pct=shares * abs(entry_price - initial_guard) / equity if equity else 0.0,
        financing_cost=financing,
        days_held=days,
        bars_held=exit_index - entry_index + 1,
        ambiguous=ambiguous,
        liquidated=liquidated,
    )


# ---------------------------------------------------------------------------
# 위험 프로파일 — 매매를 시작하기 전에 먼저 보는 숫자
#
# 검증기는 "이 규칙으로 샀으면 어땠나"를 답하지만, 배수 매매에서는 그 전에 답해야 할
# 질문이 하나 더 있다: **"이 종목을 이 배수로 들고 있으면 하루에 계좌가 몇 % 움직이나,
# 그리고 과거에 한 방에 끝날 뻔한 날이 며칠이나 있었나."** 규칙의 기대값이 아무리 좋아도
# 그 전에 계좌가 없어지면 기대값은 실현되지 않는다.
# ---------------------------------------------------------------------------


def overnight_gaps(panel: dict[str, Any]) -> list[tuple[str, float]]:
    """(날짜, 전일 종가 대비 시가 변동률) 목록. 손절 주문이 소용없는 구간이다.

    장 마감 뒤에 나온 실적·뉴스는 다음 날 시가에 한 번에 반영된다. 손절선을 걸어놨어도
    그 아래에서 열리면 손절가가 아니라 시가에 체결된다 — 배수 매매에서 계좌가 한 번에
    사라지는 경로는 사실상 전부 여기다.
    """
    dates, opens, closes = panel["date"], panel["open"], panel["close"]
    return [
        (str(dates[i]), opens[i] / closes[i - 1] - 1)
        for i in range(1, len(closes))
        if closes[i - 1] > 0
    ]


def risk_profile(
    panel: dict[str, Any],
    config: Optional[LeverageConfig] = None,
    i: Optional[int] = None,
) -> dict[str, Any]:
    """이 종목을 이 배수로 들고 있을 때의 위험을 숫자로 정리한다.

    `i`(기본: 마지막 봉)의 ATR로 "지금"의 위험을, 전 구간 갭 기록으로 "과거에 실제로
    있었던 최악"을 같이 낸다. 둘 다 필요하다 — 지금 조용한 종목도 한 달 전에 한 방이
    있었으면 그 한 방이 다시 올 수 있다.
    """
    cfg = config or LeverageConfig()
    n = len(panel["close"])
    if i is None:
        i = n - 1
    if not 0 <= i < n:
        raise ValueError(f"i={i}가 범위(0~{n - 1}) 밖입니다")

    close = panel["close"][i]
    a = panel["atr"][i]
    atr_pct = (a / close) if (a and close) else None

    gaps = overnight_gaps(panel)
    wipeout = cfg.wipeout_move_pct / 100
    liq = cfg.liquidation_move_pct / 100
    downs = [(d, g) for d, g in gaps if g < 0]
    ups = [(d, g) for d, g in gaps if g > 0]

    out: dict[str, Any] = {
        "asof": str(panel["date"][i]),
        "close": close,
        "bars": n,
        "date_range": (str(panel["date"][0]), str(panel["date"][-1])),
        "leverage": cfg.leverage,
        "capital_fraction": cfg.capital_fraction,
        # 주가 변동률 -> 계좌 변동률로 바꾸는 배수. 증거금 비율까지 반영한 값이다.
        "account_multiplier": cfg.leverage * cfg.capital_fraction,
        "atr": a,
        "atr_pct": atr_pct,
        "wipeout_move_pct": cfg.wipeout_move_pct,
        "liquidation_move_pct": cfg.liquidation_move_pct,
        # 하루 평균 변동폭이 계좌에서 차지하는 비율. "가만히 있어도" 이만큼 흔들린다.
        "daily_account_swing_pct": (cfg.account_loss_pct(atr_pct * 100)) if atr_pct else None,
        "stop_move_pct": (atr_pct * cfg.stop_atr_mult * 100) if atr_pct else None,
        "account_loss_at_stop_pct": (
            cfg.account_loss_pct(atr_pct * cfg.stop_atr_mult * 100) if atr_pct else None
        ),
        "worst_down_gap": min(downs, key=lambda t: t[1]) if downs else None,
        "worst_up_gap": max(ups, key=lambda t: t[1]) if ups else None,
        # 그날 그 방향 포지션을 들고 있었다면 증거금이 전액 사라졌을 날.
        "down_gaps_over_wipeout": [d for d, g in downs if -g >= wipeout],
        "up_gaps_over_wipeout": [d for d, g in ups if g >= wipeout],
        "down_gaps_over_liquidation": [d for d, g in downs if -g >= liq],
        "up_gaps_over_liquidation": [d for d, g in ups if g >= liq],
    }
    if atr_pct and cfg.stop_atr_mult:
        # 손절선이 청산선보다 멀면 손절은 한 번도 쓰이지 않는다.
        out["stop_beyond_liquidation"] = out["stop_move_pct"] > cfg.liquidation_move_pct
    else:
        out["stop_beyond_liquidation"] = None
    return out


# ---------------------------------------------------------------------------
# 종목 간 상관관계
#
# 배수 매매에서 "여러 종목에 나눠 담았으니 분산됐다"는 가정은 측정하기 전에는 가정일
# 뿐이다. 같이 움직이는 종목 셋을 각각 5배로 들고 있으면 분산이 아니라 같은 베팅을
# 세 번 한 것이고, 나쁜 날에는 셋이 동시에 손절된다.
#
# 이 값은 추측할 필요가 없다 — 일봉만 있으면 계산된다.
# ---------------------------------------------------------------------------

# 이 이상이면 "따로 움직이는 종목"으로 보기 어렵다. 절대 기준이 아니라 읽는 눈금이다.
HIGH_CORRELATION = 0.80


def _returns_by_date(panel: dict[str, Any]) -> dict[str, float]:
    """날짜 -> 그날의 등락률. 종목마다 거래일이 달라도 맞출 수 있게 날짜를 키로 쓴다."""
    dates, closes = panel["date"], panel["close"]
    return {
        str(dates[i]): closes[i] / closes[i - 1] - 1
        for i in range(1, len(closes))
        if closes[i - 1] > 0
    }


def return_correlation(
    panel_a: dict[str, Any], panel_b: dict[str, Any], min_days: int = 60
) -> Optional[float]:
    """두 종목 일간 등락률의 상관계수. 겹치는 날이 `min_days` 미만이면 None.

    **순번이 아니라 날짜로 맞춘다.** 한쪽만 쉬는 날(미국 휴장일이 아닌 거래정지 등)이
    있으면 순번으로 맞춘 상관계수는 어긋난 날부터 조용히 틀린 값이 된다.
    """
    ra, rb = _returns_by_date(panel_a), _returns_by_date(panel_b)
    common = sorted(set(ra) & set(rb))
    n = len(common)
    if n < min_days:
        return None
    xs = [ra[d] for d in common]
    ys = [rb[d] for d in common]
    mx, my = sum(xs) / n, sum(ys) / n
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx <= 0 or vy <= 0:
        return None
    return cov / (vx ** 0.5 * vy ** 0.5)


def correlation_matrix(
    panels: dict[str, dict[str, Any]], min_days: int = 60
) -> dict[tuple[str, str], Optional[float]]:
    """후보 종목끼리의 상관계수. 키는 (종목A, 종목B)이고 A < B 순으로 한 번만 담는다."""
    names = sorted(panels)
    return {
        (a, b): return_correlation(panels[a], panels[b], min_days)
        for i, a in enumerate(names)
        for b in names[i + 1:]
    }


def format_correlation_matrix(
    panels: dict[str, dict[str, Any]], min_days: int = 60
) -> str:
    """상관계수 표. "나눠 담았으니 분산"이 성립하는지 확인하는 용도다."""
    names = sorted(panels)
    matrix = correlation_matrix(panels, min_days)
    width = max((len(n) for n in names), default=6) + 2
    lines = [
        "=" * (width + len(names) * 8),
        "종목 간 일간 등락률 상관계수",
        "=" * (width + len(names) * 8),
        "".ljust(width) + "".join(n.rjust(8) for n in names),
    ]
    for a in names:
        row = a.ljust(width)
        for b in names:
            if a == b:
                row += "1.00".rjust(8)
            else:
                v = matrix.get((a, b)) if (a, b) in matrix else matrix.get((b, a))
                row += (_fmt(v, "+.2f", "—")).rjust(8)
        lines.append(row)

    high = [(a, b, v) for (a, b), v in matrix.items() if v is not None and v >= HIGH_CORRELATION]
    lines.append("")
    if high:
        lines.append(f"상관계수 {HIGH_CORRELATION:.2f} 이상인 조합 {len(high)}쌍:")
        for a, b, v in sorted(high, key=lambda t: -t[2]):
            lines.append(f"  {a} - {b}   {v:+.2f}")
        lines += [
            "",
            "이 조합들을 동시에 들고 있는 것은 분산이 아니라 같은 베팅을 여러 번 하는 것에",
            "가깝다. 각각 5배면 나쁜 날에는 동시에 손절되고, 계좌에서 빠지는 비율은 더해진다.",
        ]
    else:
        lines.append(f"상관계수 {HIGH_CORRELATION:.2f} 이상인 조합은 없다.")
    lines.append("=" * (width + len(names) * 8))
    return "\n".join(lines)


def capital_fraction_for_risk(
    target_account_risk_pct: float, stop_move_pct: float, leverage: float
) -> float:
    """손절 한 번을 계좌의 `target_account_risk_pct`%로 묶으려면 증거금으로 계좌의 몇
    %(0~1)를 넣어야 하는가.

    배수를 고정한 채 위험을 줄이는 방법은 하나뿐이다 — **한 번에 넣는 증거금을 줄이는
    것.** 배수 5배 자체는 그대로 두고 계좌의 20%만 증거금으로 넣으면, 그 포지션의 크기는
    계좌 대비 1배가 된다. "5배로 거래한다"와 "계좌 전부를 5배로 건다"는 다른 말이고,
    이 함수가 그 차이를 숫자로 만든다.

    1을 넘는 값이 나오면 그 손절폭·배수 조합으로는 그 위험 수준을 만들 수 없다는 뜻이다.
    """
    if stop_move_pct <= 0 or leverage <= 0:
        raise ValueError("stop_move_pct와 leverage는 0보다 커야 합니다")
    if target_account_risk_pct <= 0:
        raise ValueError("target_account_risk_pct는 0보다 커야 합니다")
    return target_account_risk_pct / (stop_move_pct * leverage)


def _fmt(v: Optional[float], spec: str = ".2f", dash: str = "—") -> str:
    return dash if v is None else format(v, spec)


def format_risk_profile(profile: dict[str, Any]) -> str:
    """위험 프로파일을 사람이 읽는 형식으로. 결론이 아니라 근거를 남기는 것이 목적이다."""
    lev = profile["leverage"]
    mult = profile["account_multiplier"]
    lines = [
        "=" * 66,
        f"배수 매매 위험 프로파일   기준일 {profile['asof']}  종가 {profile['close']:,.2f}",
        "=" * 66,
        f"배수 {lev:g}배 / 검증 구간 {profile['date_range'][0]}~{profile['date_range'][1]} "
        f"({profile['bars']}봉)",
        "",
        "1. 지금 이 종목의 변동폭",
    ]
    if profile["atr_pct"] is None:
        lines.append("   변동폭(ATR) 워밍업 구간이라 계산 불가.")
    else:
        lines += [
            f"   하루 평균 변동폭   주가의 {profile['atr_pct'] * 100:.2f}%"
            f"  →  배수를 곱하면 계좌의 {profile['daily_account_swing_pct']:.1f}%",
            f"   손절폭            주가의 {profile['stop_move_pct']:.2f}%"
            f"  →  손절 한 번에 계좌의 {profile['account_loss_at_stop_pct']:.1f}%",
        ]
        if profile["stop_beyond_liquidation"]:
            lines.append(
                f"   ⚠ 손절폭({profile['stop_move_pct']:.1f}%)이 강제청산선"
                f"({profile['liquidation_move_pct']:.1f}%)보다 넓다. 손절은 한 번도 쓰이지 않고"
            )
            lines.append("     항상 청산이 먼저 닿는다 — '손절 걸어놨으니 괜찮다'가 성립하지 않는다.")

    lines += [
        "",
        "2. 한 방에 끝나는 선",
        f"   증거금 전액 소진    역방향 {profile['wipeout_move_pct']:.1f}%  (배수의 역수)",
        f"   강제청산           역방향 {profile['liquidation_move_pct']:.1f}%",
        "",
        "3. 과거에 실제로 있었던 갭 (장 마감 뒤 뉴스 — 손절 주문이 듣지 않는 구간)",
    ]
    for label, key, pos in (("최악의 하락 갭", "worst_down_gap", False),
                            ("최악의 상승 갭", "worst_up_gap", True)):
        g = profile[key]
        if g is None:
            lines.append(f"   {label}      기록 없음")
        else:
            side = "숏" if pos else "롱"
            lines.append(
                f"   {label}    {g[0]}  {g[1] * 100:+.1f}%"
                f"  →  {side} 포지션이었다면 계좌 {abs(g[1]) * 100 * mult:.0f}% 손실"
            )

    for label, key, side in (
        ("롱이 전액 소진됐을 날", "down_gaps_over_wipeout", "롱"),
        ("숏이 전액 소진됐을 날", "up_gaps_over_wipeout", "숏"),
    ):
        days = profile[key]
        shown = ", ".join(days[:5]) + (" …" if len(days) > 5 else "")
        lines.append(f"   {label}   {len(days)}일" + (f"  ({shown})" if days else ""))

    if profile["stop_move_pct"]:
        lines += ["", f"4. 배수를 {lev:g}배로 유지하면서 위험을 줄이는 유일한 방법 — 증거금 비율"]
        for target in (2.0, 5.0, 10.0):
            frac = capital_fraction_for_risk(target, profile["stop_move_pct"], lev)
            if frac > 1:
                lines.append(
                    f"   손절 한 번 = 계좌의 {target:.0f}%  →  이 손절폭·배수로는 불가능"
                )
            else:
                lines.append(
                    f"   손절 한 번 = 계좌의 {target:.0f}%  →  증거금으로 계좌의 "
                    f"{frac * 100:.1f}%만 넣을 것 (포지션 크기는 계좌의 {frac * lev * 100:.0f}%)"
                )

    lines += [
        "",
        "이 숫자들은 규칙의 성적과 무관하다. 기대값이 아무리 좋아도 그 전에 계좌가",
        "없어지면 기대값은 실현되지 않는다 — 배수를 정할 때 먼저 볼 것은 이쪽이다.",
        "=" * 66,
    ]
    return "\n".join(lines)


def format_leveraged_report(result: LevResult) -> str:
    """배수·양방향 검증 결과를 한 장으로. 경고를 숫자보다 위에 둔다."""
    s = result.stats()
    cfg = result.config
    risk = result.account_risk_stats()
    lines = [
        "=" * 66,
        "배수 매매 규칙 검증 결과",
        "=" * 66,
        f"검증 구간   {result.date_range[0]} ~ {result.date_range[1]}  ({result.bars_tested}봉)",
        f"배수        {cfg.leverage:g}배 (증거금 계좌의 {cfg.capital_fraction:.0%}) — "
        f"역방향 {cfg.wipeout_move_pct:.0f}%면 증거금 전액 소진",
        f"규칙        손절 {cfg.stop_atr_mult}xATR / "
        f"익절 {f'{cfg.target_atr_mult}xATR' if cfg.target_atr_mult else '없음'} / "
        f"추적손절 {f'{cfg.trail_atr_mult}xATR' if cfg.trail_atr_mult else '없음'} / "
        f"보유상한 {f'{cfg.max_hold_bars}봉' if cfg.max_hold_bars else '무제한'}",
        f"비용        왕복 {cfg.round_trip_cost_pct:.3f}% / "
        f"보유 연이자 {cfg.financing_apr:.2%}"
        + (f" (+숏 대차 {cfg.short_borrow_apr:.2%})" if cfg.short_borrow_apr else ""),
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
        f"  (롱 {result.long_trades} / 숏 {result.short_trades},"
        f" 보유중 제외 {result.skipped_in_position}, 방향충돌 {result.skipped_conflict},"
        f" 증거금부족 {result.skipped_no_size})",
        "",
        f"승률              {s['win_rate']:.1%}  ({s['wins']}승 {s['losses']}패)",
        f"트레이드당 기대값   {s['expectancy_r']:+.3f}R",
        f"  평균 이익/손실   {_fmt(s['avg_win_r'], '+.2f')}R / {_fmt(s['avg_loss_r'], '+.2f')}R"
        f"  (손익비 {_fmt(s['payoff_ratio'])})",
        f"수익팩터          {_fmt(s['profit_factor'])}",
        f"누적수익률        {s['total_return_pct']:+.1f}%   최대낙폭 {s['max_drawdown_pct']:.1f}%",
        f"최대 연속손실      {s['max_consecutive_losses']}회   평균 보유 {s['avg_bars_held']:.1f}봉",
        "",
        "한 번의 손절이 계좌에서 차지한 비율",
        f"  평균 {_fmt(risk['avg'], '.1%')}   최대 {_fmt(risk['max'], '.1%')}"
        f"   (계좌의 {HEAVY_LOSS_PCT:.0%} 이상이 걸린 트레이드 {risk['over_heavy']}건)",
        f"강제청산 {result.liquidations}건   보유비용 합계 {result.total_financing:,.0f}",
        "",
        "방향별 성적 (한쪽이 다른 쪽 손실을 덮고 있는지 확인)",
    ]
    by_direction = result.direction_stats()
    for d, label in ((LONG, "롱"), (SHORT, "숏")):
        ds = by_direction[d]
        if ds["trades"] == 0:
            lines.append(f"  {label}   체결 없음")
            continue
        lines.append(
            f"  {label}   {ds['trades']:>3}건  승률 {ds['win_rate']:.0%}  "
            f"기대값 {ds['expectancy_r']:+.3f}R  손익 {ds['pnl']:+,.0f}"
        )

    lines += ["", "청산 사유"]
    for reason, count in sorted(s["exit_reasons"].items(), key=lambda kv: -kv[1]):
        lines.append(f"  {EXIT_REASONS.get(reason, reason):<16} {count}건")

    lines += [
        "",
        "이 결과는 과거 한 구간의 기록이지 미래 수익의 근거가 아니다.",
        "배수는 기대값을 키우지 않는다 — 같은 기대값을 더 빠르게 실현하고, 같은 속도로 잃는다.",
        "=" * 66,
    ]
    return "\n".join(lines)
