"""종목의 성격 — "끼"와 시가총액 대비 거래대금.

두 가지를 다룬다.

1. **끼** (`personality`) — 이 종목이 평소에 얼마나 크게 움직이는가. 같은 주도주라도
   하루에 2% 움직이는 종목과 10% 움직이는 종목은 다른 매매 대상이다. 손절폭도, 기대
   수익도, 들어갈 수 있는 금액도 전부 달라진다.

2. **시가총액 대비 거래대금** (`turnover_study`) — "시총 얼마짜리에 거래대금이 얼마나
   터지면 크게 오르는가"에 대한 답.

두 번째에 대해 먼저 정직하게 밝힌다. **"시총 ○○억이면 거래대금 ○○억이 터져야 한다"는
숫자를 이 모듈은 알려주지 않는다.** 그런 기준선이 공개된 검증 자료로 존재하는지 확인된 바
없고, 있다고 말하는 순간 근거 없는 숫자를 근거처럼 쓰게 된다. 대신 이 모듈은 **당신의
후보군 자료로 그 숫자를 직접 재는 도구**를 준다:

- `turnover_series()` — 날마다 거래대금 / 시가총액 (손바뀜률)을 계산한다.
- `value_multiple()` — 오늘 거래대금이 평소(최근 N일 평균)의 몇 배인지 계산한다.
- `turnover_study()` — 손바뀜률(또는 배수) 구간별로 **그 다음에 실제로 무슨 일이
  있었는지**를 센다: 다음 날 시가 갭, 다음 날 고가까지의 여유, N일 뒤 종가 수익률.
- `pooled_turnover_study()` — 여러 종목을 합쳐서 표본을 늘린다. 종목 하나의 결과는 그
  종목의 사연이지 규칙이 아니다.

재고 나면 그 숫자는 "내 후보군에서 측정된 값"이 되고, 출처가 당신의 자료가 된다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median
from typing import Any, Optional, Sequence

# 끼 점수를 만들 때 쓰는 기준점. **이 값이 최적이라는 근거는 없다.** 점수를 0~100으로
# 눌러주기 위한 자(尺)일 뿐이고, 쓰임새는 후보 종목끼리의 비교다. 절대 평가가 아니다.
RANGE_REF_PCT = 6.0        # 일중 진폭(고가-저가)/전일종가 평균이 6%면 만점
BIG_UP_REF = 0.10          # 열흘에 한 번 +5% 이상이면 만점
CLOSE_HIGH_REF = 0.35      # 종가가 고가 부근에서 끝난 날이 35%면 만점
GAP_UP_REF = 0.10          # 열흘에 한 번 +2% 이상 갭상승이면 만점

KKI_WEIGHTS = {"range": 0.35, "big_up": 0.30, "close_high": 0.20, "gap_up": 0.15}

BIG_UP_PCT = 5.0           # "크게 오른 날"의 기준 (%)
LIMIT_UP_PCT = 29.0        # 상한가 근접 (국내 가격제한폭 30%)
GAP_UP_PCT = 2.0           # "갭 상승"의 기준 (%)
CLOSE_HIGH_RATIO = 0.75    # 종가가 당일 범위의 상위 25% 안에서 끝났는가

# 손바뀜률(거래대금/시가총액) 구간 경계 (%). 구간을 나누기 위한 임의 격자다.
DEFAULT_TURNOVER_BUCKETS = (0.5, 1.0, 3.0, 5.0, 10.0)

# 거래대금 배수(오늘/최근 평균) 구간 경계.
DEFAULT_MULTIPLE_BUCKETS = (1.0, 2.0, 3.0, 5.0, 10.0)

# 구간별 표본이 이보다 적으면 수치를 근거로 쓰지 않는다.
MIN_SAMPLES = 30


# ---------------------------------------------------------------------------
# 1. 끼
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Personality:
    days: int
    avg_range_pct: float       # 일중 진폭 평균 (%)
    max_range_pct: float
    big_up_days: int           # 종가 +5% 이상 상승일 수
    limit_up_days: int         # 상한가 근접일 수 (+29% 이상)
    gap_up_days: int           # 시가가 전일 종가 대비 +2% 이상
    close_high_days: int       # 종가가 당일 범위 상위 25%에서 끝난 날
    best_run_pct: float        # 연속 상승 구간의 최대 누적 상승률 (%)
    avg_value: Optional[float] # 평균 거래대금 (자료 있을 때)
    kki_score: float           # 0~100, 후보끼리 비교용

    @property
    def big_up_ratio(self) -> float:
        return self.big_up_days / self.days if self.days else 0.0

    @property
    def close_high_ratio(self) -> float:
        return self.close_high_days / self.days if self.days else 0.0

    @property
    def gap_up_ratio(self) -> float:
        return self.gap_up_days / self.days if self.days else 0.0


def personality(bars: dict[str, list], *, window: int = 60) -> Personality:
    """최근 `window`일의 움직임으로 종목의 성격을 잰다.

    `bars`는 `kis.bars_from_domestic_daily()` 출력이다. 계산하는 것은 전부 **측정값**이고,
    `kki_score`만 그 측정값들을 하나로 누른 요약이다.

    점수 구성 (가중치는 `KKI_WEIGHTS`):
    - 일중 진폭 평균 (35%) — 하루에 얼마나 흔들리는가. 데이트레이딩의 밥그릇 크기다.
    - +5% 이상 상승일 비율 (30%) — 크게 가는 날이 있는가.
    - 종가가 고가 부근에서 끝난 날 비율 (20%) — 올라가면 지키는가, 밀리는가.
    - 갭 상승 비율 (15%) — 장 시작부터 뜨는 날이 있는가.

    **점수 자체는 예측력이 없다.** 끼가 있는 종목은 잘 오르기도 하고 잘 빠지기도 한다.
    이 점수의 쓰임새는 "어느 종목이 내 손절폭과 맞는가"를 고르는 것이다.
    """
    if window < 2:
        raise ValueError("window는 2 이상이어야 합니다")

    closes = bars.get("close") or []
    if len(closes) < 2:
        raise ValueError("일봉이 2건 미만이라 성격을 잴 수 없습니다")

    highs, lows, opens = bars["high"], bars["low"], bars["open"]
    values = bars.get("value") or []

    start = max(1, len(closes) - window)
    idx = range(start, len(closes))
    n = len(idx)

    ranges, big_up, limit_up, gap_up, close_high = [], 0, 0, 0, 0
    for i in idx:
        prev = closes[i - 1]
        if prev <= 0:
            continue
        ranges.append((highs[i] - lows[i]) / prev * 100)
        chg = (closes[i] / prev - 1) * 100
        if chg >= BIG_UP_PCT:
            big_up += 1
        if chg >= LIMIT_UP_PCT:
            limit_up += 1
        if (opens[i] / prev - 1) * 100 >= GAP_UP_PCT:
            gap_up += 1
        span = highs[i] - lows[i]
        if span > 0 and (closes[i] - lows[i]) / span >= CLOSE_HIGH_RATIO:
            close_high += 1

    # 연속 상승 구간의 최대 누적 상승률.
    best_run, run_start = 0.0, None
    for i in idx:
        if closes[i] > closes[i - 1]:
            if run_start is None:
                run_start = i - 1
            gain = (closes[i] / closes[run_start] - 1) * 100
            best_run = max(best_run, gain)
        else:
            run_start = None

    avg_range = sum(ranges) / len(ranges) if ranges else 0.0
    avg_value = None
    if values and len(values) == len(closes):
        window_values = [values[i] for i in idx if values[i]]
        avg_value = sum(window_values) / len(window_values) if window_values else None

    def capped(x: float, ref: float) -> float:
        return min(x / ref, 1.0) if ref > 0 else 0.0

    score = 100.0 * (
        KKI_WEIGHTS["range"] * capped(avg_range, RANGE_REF_PCT)
        + KKI_WEIGHTS["big_up"] * capped(big_up / n if n else 0.0, BIG_UP_REF)
        + KKI_WEIGHTS["close_high"] * capped(close_high / n if n else 0.0, CLOSE_HIGH_REF)
        + KKI_WEIGHTS["gap_up"] * capped(gap_up / n if n else 0.0, GAP_UP_REF)
    )

    return Personality(
        days=n,
        avg_range_pct=avg_range,
        max_range_pct=max(ranges) if ranges else 0.0,
        big_up_days=big_up,
        limit_up_days=limit_up,
        gap_up_days=gap_up,
        close_high_days=close_high,
        best_run_pct=best_run,
        avg_value=avg_value,
        kki_score=score,
    )


def format_personality(p: Personality, name: str = "") -> str:
    lines = [
        "=" * 72,
        f"종목 성격(끼) {name}".rstrip(),
        "=" * 72,
        f"조회 구간: 최근 {p.days}일",
        f"  일중 진폭 평균   {p.avg_range_pct:5.2f}%  (최대 {p.max_range_pct:.2f}%)",
        f"  +{BIG_UP_PCT:.0f}% 이상 상승일   {p.big_up_days:3d}일 ({p.big_up_ratio:.0%})"
        + (f"  그중 상한가 근접 {p.limit_up_days}일" if p.limit_up_days else ""),
        f"  갭 상승(+{GAP_UP_PCT:.0f}% 이상) {p.gap_up_days:3d}일 ({p.gap_up_ratio:.0%})",
        f"  종가가 고가 부근  {p.close_high_days:3d}일 ({p.close_high_ratio:.0%})",
        f"  연속 상승 최대폭  {p.best_run_pct:5.2f}%",
    ]
    if p.avg_value:
        lines.append(f"  평균 거래대금     {p.avg_value / 1e8:,.0f}억")
    lines += [
        "",
        f"끼 점수 {p.kki_score:.1f} / 100",
        "이 점수는 후보 종목끼리 비교하라고 만든 자다. 절대 기준도 아니고 예측도 아니다 —",
        "끼가 큰 종목은 크게 오르기도 하고 크게 빠지기도 한다. 손절폭이 내 계좌에 맞는지",
        "고르는 데 쓸 것.",
        "=" * 72,
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 2. 시가총액 대비 거래대금
# ---------------------------------------------------------------------------

def turnover_series(
    bars: dict[str, list], shares: float
) -> list[Optional[float]]:
    """날마다 거래대금 / 시가총액 × 100 (손바뀜률, %).

    시가총액은 그날 종가 × `shares`(상장주식수)로 잡는다. **상장주식수를 기간 내내
    고정으로 본다** — 증자·감자·자사주 소각이 있었으면 그 구간은 틀린다. 3년 안에
    그런 일이 있었는지는 사용자가 알아야 한다.

    거래대금 자료(`bars["value"]`)가 없으면 전부 None이다.
    """
    if shares <= 0:
        raise ValueError("상장주식수는 0보다 커야 합니다")
    closes = bars.get("close") or []
    values = bars.get("value") or []
    if len(values) != len(closes):
        return [None] * len(closes)
    out: list[Optional[float]] = []
    for c, v in zip(closes, values):
        cap = c * shares
        out.append(v / cap * 100 if cap > 0 and v else None)
    return out


def value_multiple(bars: dict[str, list], *, window: int = 20) -> list[Optional[float]]:
    """오늘 거래대금이 직전 `window`일 평균의 몇 배인가.

    "거래대금이 터졌다"를 숫자로 만든 것이다. 손바뀜률과 달리 상장주식수가 필요 없고,
    같은 종목의 평소와 비교하므로 종목 간 크기 차이에 휘둘리지 않는다.

    평균에는 **당일을 넣지 않는다.** 당일을 포함하면 급증한 날 자신이 평균을 끌어올려
    배수가 작아진다.
    """
    if window < 1:
        raise ValueError("window는 1 이상이어야 합니다")
    values = bars.get("value") or []
    out: list[Optional[float]] = [None] * len(values)
    for i in range(window, len(values)):
        past = [v for v in values[i - window:i] if v]
        if len(past) < window or not values[i]:
            continue
        avg = sum(past) / window
        out[i] = values[i] / avg if avg > 0 else None
    return out


@dataclass(frozen=True)
class BucketStat:
    label: str
    n: int
    gap_median: Optional[float]        # 다음 날 시가 / 당일 종가 - 1 (%)
    next_high_median: Optional[float]  # 다음 날 고가 / 당일 종가 - 1 (%)
    fwd_median: Optional[float]        # horizon일 뒤 종가 수익률 (%)
    fwd_mean: Optional[float]
    win_rate: Optional[float]          # horizon일 뒤 종가가 더 높았던 비율

    @property
    def reliable(self) -> bool:
        return self.n >= MIN_SAMPLES


@dataclass
class TurnoverStudy:
    key: str                   # "turnover" | "multiple"
    horizon: int
    buckets: list[BucketStat] = field(default_factory=list)
    codes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def turnover_study(
    bars: dict[str, list],
    *,
    shares: Optional[float] = None,
    key: str = "turnover",
    horizon: int = 5,
    buckets: Optional[Sequence[float]] = None,
    code: str = "",
) -> TurnoverStudy:
    """거래대금이 터진 날 **다음에 실제로 무슨 일이 있었는지**를 구간별로 센다.

    `key="turnover"`면 손바뀜률(거래대금/시가총액, `shares` 필요), `"multiple"`이면
    거래대금 배수(오늘/최근 20일 평균)로 구간을 나눈다.

    각 구간에서 세 가지를 잰다. 판단 기준은 **그날 종가**이고, 그 시점에 이미 알 수 있는
    정보만 쓴다 (미래 참조 없음):

    - `gap_median` — 다음 날 시가까지 (종가 베팅으로 들고 갔을 때 받는 갭)
    - `next_high_median` — 다음 날 고가까지 (다음 날 장중에 팔 수 있었던 최대치.
      실제로 그 가격에 팔 수 있었다는 뜻은 아니다 — 고가는 하루에 한 번뿐이다)
    - `fwd_median` / `win_rate` — `horizon`일 뒤 종가 기준

    **한 종목의 결과를 규칙으로 읽지 말 것.** 그 종목의 지난 1~3년 사연일 뿐이다.
    여러 종목을 합치려면 `pooled_turnover_study()`를 쓴다.
    """
    if key not in ("turnover", "multiple"):
        raise ValueError(f"key는 'turnover' 또는 'multiple'이어야 합니다 (받은 값: {key!r})")
    if horizon < 1:
        raise ValueError("horizon은 1 이상이어야 합니다")

    edges = list(buckets or (DEFAULT_TURNOVER_BUCKETS if key == "turnover"
                             else DEFAULT_MULTIPLE_BUCKETS))
    if key == "turnover":
        if shares is None:
            raise ValueError("key='turnover'에는 상장주식수(shares)가 필요합니다")
        metric = turnover_series(bars, shares)
    else:
        metric = value_multiple(bars)

    samples = _collect(bars, metric, edges, horizon)
    study = TurnoverStudy(key=key, horizon=horizon, codes=[code] if code else [])
    study.buckets = _summarize(samples, edges, key)
    study.warnings = _study_warnings(study, single=True)
    return study


def pooled_turnover_study(
    bars_by_code: dict[str, dict[str, list]],
    *,
    shares_by_code: Optional[dict[str, float]] = None,
    key: str = "turnover",
    horizon: int = 5,
    buckets: Optional[Sequence[float]] = None,
) -> TurnoverStudy:
    """여러 종목을 합쳐서 같은 계산을 한다. 표본이 늘어야 구간별 수치가 의미를 갖는다.

    **후보군을 '오늘 거래대금 상위'로 뽑았다면 그 자체가 편향이다.** 지금 상위라는 건
    최근에 크게 움직였다는 뜻이고, 그런 종목만 모아 과거를 세면 결과가 실제보다 좋게
    나온다. `batch.py`가 같은 편향을 다루는 방식과 같은 문제이며, 완전한 해결은 시점별
    상위 명단이 필요한데 그 자료는 구하기 어렵다. 결과를 그만큼 깎아서 읽어야 한다.
    """
    edges = list(buckets or (DEFAULT_TURNOVER_BUCKETS if key == "turnover"
                             else DEFAULT_MULTIPLE_BUCKETS))
    pooled: list[tuple[int, float, float, float]] = []
    codes: list[str] = []
    skipped: list[str] = []

    for code, bars in bars_by_code.items():
        if key == "turnover":
            shares = (shares_by_code or {}).get(code)
            if not shares:
                skipped.append(code)
                continue
            metric = turnover_series(bars, shares)
        else:
            metric = value_multiple(bars)
        got = _collect(bars, metric, edges, horizon)
        if got:
            pooled.extend(got)
            codes.append(code)

    study = TurnoverStudy(key=key, horizon=horizon, codes=codes)
    study.buckets = _summarize(pooled, edges, key)
    study.warnings = _study_warnings(study, single=False)
    if skipped:
        study.warnings.append(
            f"상장주식수를 몰라서 건너뛴 종목 {len(skipped)}개: {', '.join(skipped[:5])}"
            + (" 외" if len(skipped) > 5 else "")
        )
    return study


def _collect(
    bars: dict[str, list], metric: Sequence[Optional[float]], edges: Sequence[float], horizon: int
) -> list[tuple[int, float, float, float]]:
    """(구간 인덱스, 갭%, 다음날 고가%, horizon 수익률%) 표본을 모은다."""
    closes = bars.get("close") or []
    highs, opens = bars.get("high") or [], bars.get("open") or []
    out: list[tuple[int, float, float, float]] = []
    for i in range(len(closes) - horizon):
        m = metric[i] if i < len(metric) else None
        if m is None:
            continue
        c = closes[i]
        if c <= 0 or i + 1 >= len(closes):
            continue
        b = _bucket_index(m, edges)
        out.append((
            b,
            (opens[i + 1] / c - 1) * 100,
            (highs[i + 1] / c - 1) * 100,
            (closes[i + horizon] / c - 1) * 100,
        ))
    return out


def _bucket_index(value: float, edges: Sequence[float]) -> int:
    for i, e in enumerate(edges):
        if value < e:
            return i
    return len(edges)


def _bucket_label(i: int, edges: Sequence[float], key: str) -> str:
    unit = "%" if key == "turnover" else "배"
    if i == 0:
        return f"~{edges[0]:g}{unit}"
    if i == len(edges):
        return f"{edges[-1]:g}{unit}~"
    return f"{edges[i - 1]:g}~{edges[i]:g}{unit}"


def _summarize(
    samples: Sequence[tuple[int, float, float, float]], edges: Sequence[float], key: str
) -> list[BucketStat]:
    out: list[BucketStat] = []
    for b in range(len(edges) + 1):
        rows = [s for s in samples if s[0] == b]
        n = len(rows)
        if n == 0:
            out.append(BucketStat(_bucket_label(b, edges, key), 0, None, None, None, None, None))
            continue
        gaps = [r[1] for r in rows]
        nh = [r[2] for r in rows]
        fwd = [r[3] for r in rows]
        out.append(BucketStat(
            label=_bucket_label(b, edges, key),
            n=n,
            gap_median=median(gaps),
            next_high_median=median(nh),
            fwd_median=median(fwd),
            fwd_mean=sum(fwd) / n,
            win_rate=sum(1 for v in fwd if v > 0) / n,
        ))
    return out


def _study_warnings(study: TurnoverStudy, *, single: bool) -> list[str]:
    out: list[str] = []
    thin = [b.label for b in study.buckets if 0 < b.n < MIN_SAMPLES]
    empty = [b.label for b in study.buckets if b.n == 0]
    if thin:
        out.append(
            f"표본 {MIN_SAMPLES}건 미만인 구간: {', '.join(thin)} — 이 구간의 수치는 "
            "근거로 쓰지 말 것."
        )
    if empty:
        out.append(f"표본이 아예 없는 구간: {', '.join(empty)}")
    if single:
        out.append(
            "종목 하나의 결과다. 그 종목의 사연(한 번의 급등, 한 번의 악재)이 그대로 "
            "숫자가 된다. 규칙으로 쓰려면 pooled_turnover_study()로 여러 종목을 합칠 것."
        )
    out.append(
        "다음 날 고가까지의 수익률은 '그 가격에 팔 수 있었다'는 뜻이 아니다. 고가는 "
        "하루에 한 번뿐이고, 그 자리에 매도 주문이 걸려 있었을 이유가 없다."
    )
    return out


def format_study(study: TurnoverStudy) -> str:
    key_name = "손바뀜률(거래대금/시가총액)" if study.key == "turnover" else "거래대금 배수(오늘/최근 20일 평균)"
    lines = [
        "=" * 78,
        f"{key_name} 구간별 그 다음 결과",
        "=" * 78,
    ]
    if study.codes:
        head = ", ".join(study.codes[:5]) + (" 외" if len(study.codes) > 5 else "")
        lines.append(f"대상 종목 {len(study.codes)}개: {head}")
    lines.append(f"기준일 종가에서 측정 / 보유 {study.horizon}일")
    lines.append("")
    lines.append(f"{'구간':>12} {'표본':>6} {'다음날 갭':>10} {'다음날 고가':>11} "
                 f"{'+' + str(study.horizon) + '일 중앙':>10} {'승률':>7}")
    for b in study.buckets:
        if b.n == 0:
            lines.append(f"{b.label:>12} {0:>6}          —           —          —       —")
            continue
        mark = " " if b.reliable else "!"
        lines.append(
            f"{b.label:>12} {b.n:>6}{mark}{b.gap_median:>9.2f}% {b.next_high_median:>10.2f}% "
            f"{b.fwd_median:>9.2f}% {b.win_rate:>6.0%}"
        )
    lines.append("")
    lines.append(f"! = 표본 {MIN_SAMPLES}건 미만")
    for w in study.warnings:
        lines.append(f"※ {w}")
    lines.append("=" * 78)
    return "\n".join(lines)
