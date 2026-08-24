"""여러 종목 일괄 검증 — 순수 표준 라이브러리.

`backtest.py`가 종목 하나를 검증한다면, 이 모듈은 후보군(예: 거래대금 상위 30개) 전체에
같은 규칙을 돌리고 결과를 한 장으로 합친다. 종목 하나의 성적은 그 종목의 사연(한 번의
급등, 한 번의 악재)에 좌우되므로, 규칙 자체를 평가하려면 여러 종목에서 모은 표본이 필요하다.

**"오늘의 상위 30개"로 과거를 검증하는 것 자체가 편향이다.** 지금 거래대금 상위라는 건
최근에 많이 오르내렸다는 뜻이고, 그런 종목만 골라 과거를 돌리면 성적이 실제보다 좋게
나온다(오른 종목이 뽑히는 선택 편향). 이 모듈은 두 가지로 부분 보정한다:

1. `with_min_value()` — 진입 시점마다 "그 당시" 거래대금을 확인한다. 지금은 대형주라도
   3년 전 거래가 적던 시절의 신호는 버린다.
2. 리포트 머리에 이 편향을 명시한다. 완전한 해결은 각 시점의 상위 30개 명단(시점별
   구성)이 필요한데 그 자료는 구할 수 없으므로, 결과를 그만큼 깎아서 읽는 수밖에 없다.

여기에 더해 국내 시장 특유의 문제를 센다: **하한가 부근에서는 손절 주문이 체결되지 않는다.**
손절로 끝난 트레이드 중 청산일 저가가 가격제한폭 근처까지 내려간 건수를 따로 세서,
"검증기가 손절가 체결로 계산했지만 실제로는 못 팔았을 수 있는 트레이드"가 몇 건인지
보여준다.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from .backtest import BacktestConfig, Result, Signal, run

# 하루 가격제한폭. 2015-06-15부터 30%다 (그 전은 15% — 그 구간을 검증하려면 바꿔야 한다).
PRICE_LIMIT = 0.30

# 하한가 "접촉"으로 볼 여유. 호가 단위 반올림 때문에 정확히 -30.00%가 아닐 수 있다.
PRICE_LIMIT_TOLERANCE = 0.005


def with_min_value(entry: Signal, min_value: float, window: int = 20) -> Signal:
    """진입 조건에 "그 시점의 유동성" 확인을 덧붙인다.

    최근 `window`일 평균 거래대금이 `min_value` 미만이면 신호를 버린다. 지금 기준으로
    뽑은 후보군의 과거 저유동성 구간(지금은 대형주지만 그때는 아니던 시절)을 걸러내는
    부분 보정이다. `min_value` 단위는 원본 거래대금과 같다(KIS 국내주식은 원).
    """
    if min_value < 0:
        raise ValueError("min_value는 0 이상이어야 합니다")
    if window < 1:
        raise ValueError("window는 1 이상이어야 합니다")

    def wrapped(panel: dict[str, Any], i: int) -> bool:
        if i + 1 < window:
            return False
        vals = panel["value"][i - window + 1 : i + 1]
        if sum(vals) / window < min_value:
            return False
        return entry(panel, i)

    return wrapped


def limit_down_touches(bars: dict[str, list], limit: float = PRICE_LIMIT) -> list[str]:
    """저가가 하한가 근처까지 내려간 날짜 목록.

    전일 종가 대비 저가가 -(limit - 허용오차) 이하로 내려간 날이다. 이런 날 손절 주문은
    걸어놨어도 사는 사람이 없어 체결되지 않았을 수 있다.
    """
    dates, closes, lows = bars["date"], bars["close"], bars["low"]
    cut = 1 - (limit - PRICE_LIMIT_TOLERANCE)
    return [
        str(dates[i])
        for i in range(1, len(closes))
        if closes[i - 1] > 0 and lows[i] <= closes[i - 1] * cut
    ]


@dataclass
class StockResult:
    """종목 하나의 검증 결과와 국내 시장 보정 정보."""

    code: str
    result: Optional[Result]           # None이면 검증 불가 (사유는 warnings에)
    warnings: list[str] = field(default_factory=list)
    limit_down_days: int = 0           # 하한가 접촉일 수 (전 구간)
    stops_near_limit_down: int = 0     # 손절 체결일이 하한가 접촉일이던 트레이드 수

    @property
    def trades(self) -> list:
        return self.result.trades if self.result else []


def run_batch(
    bars_by_code: dict[str, dict[str, list]],
    entry: Signal,
    config: Optional[BacktestConfig] = None,
    min_value: float = 0.0,
    check_bars: Optional[Any] = None,
) -> list[StockResult]:
    """후보군 전체에 같은 규칙을 돌린다.

    `bars_by_code`: {"005930": bars, ...} — `kis.bars_from_domestic_daily()` 출력.
    `min_value` > 0이면 `with_min_value()`로 진입 조건을 감싼다. 이때 거래대금이 아예
    없는 종목(전부 0)은 유동성 조건을 판단할 수 없으므로 **조용히 통과시키지 않고**
    검증 불가로 표시한다.
    `check_bars`: 데이터 무결성 검사 함수(예: `kis.check_domestic_bars`). 경고는
    결과에 담기고, 검증 자체는 진행한다 — 판단은 리포트를 읽는 사람이 한다.
    """
    cfg = config or BacktestConfig()
    out: list[StockResult] = []

    for code, bars in bars_by_code.items():
        sr = StockResult(code=code, result=None)

        if check_bars is not None:
            sr.warnings.extend(check_bars(bars))

        eff_entry = entry
        if min_value > 0:
            values = bars.get("value") or []
            if not any(v > 0 for v in values):
                sr.warnings.append(
                    "거래대금이 없어 유동성 조건을 적용할 수 없다. 이 종목은 검증에서 제외했다 "
                    "— 조건을 조용히 빼고 돌리면 결과가 서로 비교 불가능해진다."
                )
                out.append(sr)
                continue
            eff_entry = with_min_value(entry, min_value)

        try:
            result = run(_ensure_panel(bars), eff_entry, cfg)
        except ValueError as e:
            sr.warnings.append(f"검증 불가: {e}")
            out.append(sr)
            continue

        sr.result = result
        touches = set(limit_down_touches(bars))
        sr.limit_down_days = len(touches)
        sr.stops_near_limit_down = sum(
            1
            for t in result.trades
            if t.exit_reason in ("stop", "gap_stop", "trail") and t.exit_date in touches
        )
        out.append(sr)

    return out


def _ensure_panel(bars: dict[str, Any]) -> dict[str, Any]:
    """bars를 받았으면 패널로 만들고, 이미 패널(지표 키 보유)이면 그대로 쓴다."""
    if "atr" in bars and "ema_slow" in bars:
        return bars
    from .backtest import build_panel

    return build_panel(bars)


def pooled_stats(results: list[StockResult]) -> dict[str, Any]:
    """전 종목의 트레이드를 하나로 모은 통계.

    금액 손익은 종목마다 따로 계산된 것이라 합치면 왜곡된다(동시 보유를 모른다).
    그래서 **R 배수만** 모은다. 연속손실도 진입일 순서로 늘어놓은 근사치다 — 실제로는
    여러 종목을 동시에 들고 있어 순서가 섞인다.
    """
    all_trades = sorted(
        (t for sr in results for t in sr.trades),
        key=lambda t: (t.entry_date, t.exit_date),
    )
    n = len(all_trades)
    base: dict[str, Any] = {
        "stocks": len(results),
        "stocks_tested": sum(1 for sr in results if sr.result is not None),
        "trades": n,
        "trades_per_year": None,
        "win_rate": None,
        "expectancy_r": None,
        "avg_win_r": None,
        "avg_loss_r": None,
        "payoff_ratio": None,
        "max_consecutive_losses": 0,
        "ambiguous_exits": sum(sr.result.ambiguous_exits for sr in results if sr.result),
        "limit_down_days": sum(sr.limit_down_days for sr in results),
        "stops_near_limit_down": sum(sr.stops_near_limit_down for sr in results),
    }
    if n == 0:
        return base

    wins = [t for t in all_trades if t.pnl > 0]
    losses = [t for t in all_trades if t.pnl < 0]
    base["win_rate"] = len(wins) / n
    base["expectancy_r"] = sum(t.r_multiple for t in all_trades) / n
    base["avg_win_r"] = sum(t.r_multiple for t in wins) / len(wins) if wins else None
    base["avg_loss_r"] = sum(t.r_multiple for t in losses) / len(losses) if losses else None
    if base["avg_win_r"] is not None and base["avg_loss_r"]:
        base["payoff_ratio"] = base["avg_win_r"] / abs(base["avg_loss_r"])

    streak = worst = 0
    for t in all_trades:
        streak = streak + 1 if t.pnl < 0 else 0
        worst = max(worst, streak)
    base["max_consecutive_losses"] = worst

    span = _span_years(results)
    if span:
        base["trades_per_year"] = n / span
    return base


def _span_years(results: list[StockResult]) -> Optional[float]:
    """검증 구간 길이(년). 날짜가 YYYYMMDD가 아니면(합성 데이터 등) None."""
    dates = []
    for sr in results:
        if sr.result and sr.result.date_range[0]:
            dates.extend(sr.result.date_range)
    parsed = []
    for d in dates:
        try:
            parsed.append(datetime.strptime(str(d), "%Y%m%d"))
        except ValueError:
            return None
    if len(parsed) < 2:
        return None
    days = (max(parsed) - min(parsed)).days
    return days / 365.25 if days > 0 else None


def pooled_random_baseline(
    bars_by_code: dict[str, dict[str, list]],
    results: list[StockResult],
    config: Optional[BacktestConfig] = None,
    min_value: float = 0.0,
    trials: int = 100,
    seed: int = 42,
) -> dict[str, Any]:
    """전 종목을 묶은 무작위 진입 비교.

    종목별로 따로 비교하면 트레이드가 몇 건 안 되는 종목의 백분위는 소음이다. 여기서는
    시행마다 **모든 종목**에 무작위 진입을 돌리고 R을 모아 하나의 기대값으로 만든 뒤,
    그 분포에서 셋업의 합산 기대값이 몇 번째인지 본다.

    무작위 쪽도 유동성 조건(`min_value`)을 똑같이 받는다. 셋업에만 조건을 걸면
    비교가 아니라 자화자찬이 된다.
    """
    tested = [sr for sr in results if sr.result is not None]
    setup = pooled_stats(results)
    if setup["trades"] == 0 or not tested:
        return {"trials": 0, "percentile": None, "note": "비교할 표본이 없다"}

    # 시행 반복 전에 종목별 준비물을 한 번만 계산한다.
    prep = []
    for sr in tested:
        bars = bars_by_code[sr.code]
        panel = _ensure_panel(bars)
        eligible = [i for i in range(len(panel["close"]) - 1) if panel["atr"][i] is not None]
        if not eligible or sr.result.signal_count == 0:
            continue
        rate = min(1.0, sr.result.signal_count / len(eligible))
        gate = with_min_value(lambda p, i: True, min_value) if min_value > 0 else None
        prep.append((panel, eligible, rate, gate, sr.result.config))

    if not prep:
        return {"trials": 0, "percentile": None, "note": "신호가 없어 비교할 수 없다"}

    cfg = config
    samples: list[float] = []
    for t in range(trials):
        rs: list[float] = []
        for k, (panel, eligible, rate, gate, stock_cfg) in enumerate(prep):
            rng = random.Random(seed + t * 1009 + k)
            fire = {i for i in eligible if rng.random() < rate}
            def rand_entry(p, i, _f=fire, _g=gate):
                if i not in _f:
                    return False
                return _g(p, i) if _g else True
            r = run(panel, rand_entry, cfg or stock_cfg)
            rs.extend(tt.r_multiple for tt in r.trades)
        if len(rs) >= 5:
            samples.append(sum(rs) / len(rs))

    if not samples:
        return {"trials": 0, "percentile": None, "note": "유효한 무작위 시행이 없었다"}

    samples.sort()
    below = sum(1 for v in samples if v < setup["expectancy_r"])
    mid = len(samples) // 2
    return {
        "trials": len(samples),
        "setup_expectancy_r": setup["expectancy_r"],
        "baseline_median_r": samples[mid] if len(samples) % 2 else (samples[mid - 1] + samples[mid]) / 2,
        "baseline_best_r": samples[-1],
        "baseline_worst_r": samples[0],
        "percentile": below / len(samples) * 100,
    }


def _fmt(v, spec=".2f", dash="—"):
    return dash if v is None else format(v, spec)


def format_batch_report(
    results: list[StockResult],
    baseline: Optional[dict[str, Any]] = None,
    config: Optional[BacktestConfig] = None,
) -> str:
    """후보군 전체를 한 장으로. 종목별 표 + 합산 + 무작위 비교 + 편향 경고."""
    pooled = pooled_stats(results)
    lines = [
        "=" * 74,
        "후보군 일괄 검증 결과",
        "=" * 74,
        f"종목 {pooled['stocks']}개 중 검증 {pooled['stocks_tested']}개 / "
        f"합산 트레이드 {pooled['trades']}건"
        + (f" (연 {pooled['trades_per_year']:.0f}건꼴)" if pooled["trades_per_year"] else ""),
    ]
    if config is not None:
        lines.append(
            f"비용 왕복 {config.round_trip_cost_pct:.3f}% — 합산 기대값이 이 언저리면 본전이다"
        )
    lines += [
        "",
        "⚠ 이 후보군은 '지금' 거래대금 상위로 뽑은 것이다. 최근에 오른 종목이 뽑히는",
        "  선택 편향이 있으므로, 아래 성적은 실제보다 좋게 나온 쪽으로 읽어야 한다.",
        "",
    ]

    if pooled["trades"]:
        lines += [
            f"합산 승률          {pooled['win_rate']:.1%}",
            f"합산 기대값        {pooled['expectancy_r']:+.3f}R "
            f"(이익 {_fmt(pooled['avg_win_r'], '+.2f')}R / 손실 {_fmt(pooled['avg_loss_r'], '+.2f')}R, "
            f"손익비 {_fmt(pooled['payoff_ratio'])})",
            f"최대 연속손실       {pooled['max_consecutive_losses']}회 "
            "(진입일 순서 근사 — 실제로는 동시 보유로 순서가 섞인다)",
            f"동시도달(손절 처리)  {pooled['ambiguous_exits']}건",
            "",
            f"하한가 접촉일       전 종목 합계 {pooled['limit_down_days']}일",
            f"  └ 그날 손절된 트레이드 {pooled['stops_near_limit_down']}건 "
            "— 실제로는 못 팔았을 수 있다. 이 수가 크면 손실이 검증보다 커진다.",
            "",
        ]

    lines.append(f"{'종목':<10}{'건수':>5}{'승률':>8}{'기대값':>10}{'연속손실':>8}{'하한가손절':>10}  경고")
    for sr in sorted(results, key=lambda s: s.code):
        if sr.result is None:
            lines.append(f"{sr.code:<10}{'—':>5}{'—':>8}{'—':>10}{'—':>8}{'—':>10}  {sr.warnings[0] if sr.warnings else ''}")
            continue
        s = sr.result.stats()
        warn = f"{len(sr.warnings)}건" if sr.warnings else ""
        lines.append(
            f"{sr.code:<10}{s['trades']:>5}"
            f"{_fmt(s['win_rate'], '.0%'):>8}"
            f"{_fmt(s['expectancy_r'], '+.3f'):>10}"
            f"{s['max_consecutive_losses']:>8}"
            f"{sr.stops_near_limit_down:>10}  {warn}"
        )

    warned = [sr for sr in results if sr.warnings]
    if warned:
        lines += ["", "종목별 경고 상세"]
        for sr in warned:
            for w in sr.warnings:
                lines.append(f"  [{sr.code}] {w}")

    if baseline and baseline.get("percentile") is not None:
        lines += [
            "",
            f"무작위 진입 대비 ({baseline['trials']}회 시행, 전 종목 합산, 유동성 조건 동일)",
            f"  셋업 {baseline['setup_expectancy_r']:+.3f}R  vs  "
            f"무작위 중앙값 {baseline['baseline_median_r']:+.3f}R "
            f"(범위 {baseline['baseline_worst_r']:+.3f} ~ {baseline['baseline_best_r']:+.3f})",
            f"  백분위 {baseline['percentile']:.0f}%",
        ]
        if baseline["percentile"] < 70:
            lines.append("  → 무작위와 구분되지 않는다. 진입 조건이 일을 하지 않았다.")
        elif baseline["percentile"] < 90:
            lines.append("  → 우위 단정 불가. 기간을 바꿔 다시 확인할 것.")
        else:
            lines.append("  → 진입 조건이 기여했을 여지가 있다. 선택 편향을 감안하고 읽을 것.")

    lines += [
        "",
        "합산 표본이 30건을 넘어도 이것은 한 후보군·한 구간의 기록이다.",
        "파라미터나 후보군을 바꿔가며 좋은 결과를 고르기 시작하면 검증이 아니라 과최적화다.",
        "=" * 74,
    ]
    return "\n".join(lines)
