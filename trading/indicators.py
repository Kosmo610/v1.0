"""기술적 지표 계산 — 순수 표준 라이브러리.

정렬 규칙: 모든 함수는 입력과 **같은 길이**의 리스트를 돌려주고, 워밍업 구간은 `None`으로
채운다. 따라서 `closes[i]`와 `rsi(closes)[i]`는 항상 같은 봉을 가리킨다. 이 규칙 덕분에
여러 지표를 인덱스로 바로 대조할 수 있고, 오프셋 착오로 신호가 한 봉 밀리는 사고를 막는다.

평활 방식은 Wilder(RSI/ATR/ADX)와 표준 EMA(MACD)를 지표별 관례대로 구분해서 쓴다. 둘을
섞으면 TradingView 등 일반적인 차트 툴과 값이 어긋난다.
"""

from __future__ import annotations

import math
from typing import Optional, Sequence

Series = list[Optional[float]]


def _check(values: Sequence[float], period: int, name: str = "period") -> None:
    if period < 1:
        raise ValueError(f"{name}는 1 이상이어야 합니다 (받은 값: {period})")
    if not values:
        raise ValueError("빈 시계열입니다")


def sma(values: Sequence[float], period: int) -> Series:
    """단순이동평균."""
    _check(values, period)
    out: Series = [None] * len(values)
    if len(values) < period:
        return out
    window = sum(values[:period])
    out[period - 1] = window / period
    for i in range(period, len(values)):
        window += values[i] - values[i - period]
        out[i] = window / period
    return out


def ema(values: Sequence[float], period: int) -> Series:
    """지수이동평균. 첫 값은 초기 `period`개의 SMA로 시드한다."""
    _check(values, period)
    out: Series = [None] * len(values)
    if len(values) < period:
        return out
    k = 2.0 / (period + 1)
    prev = sum(values[:period]) / period
    out[period - 1] = prev
    for i in range(period, len(values)):
        prev = values[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def wilder_smooth(values: Sequence[float], period: int) -> Series:
    """Wilder 평활 (RSI/ATR/ADX용). 첫 값은 초기 `period`개의 산술평균."""
    _check(values, period)
    out: Series = [None] * len(values)
    if len(values) < period:
        return out
    prev = sum(values[:period]) / period
    out[period - 1] = prev
    for i in range(period, len(values)):
        prev = (prev * (period - 1) + values[i]) / period
        out[i] = prev
    return out


def rsi(closes: Sequence[float], period: int = 14) -> Series:
    """상대강도지수 (Wilder). 첫 값은 인덱스 `period`에서 나온다."""
    _check(closes, period)
    out: Series = [None] * len(closes)
    if len(closes) <= period:
        return out

    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, len(closes))]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, len(closes))]

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    out[period] = _rsi_from(avg_gain, avg_loss)

    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        out[i + 1] = _rsi_from(avg_gain, avg_loss)
    return out


def _rsi_from(avg_gain: float, avg_loss: float) -> float:
    if avg_loss == 0:
        # 하락이 전혀 없는 구간. RS가 발산하므로 상한으로 고정한다.
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1 + rs)


def macd(
    closes: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9
) -> dict[str, Series]:
    """MACD. 반환: macd(=fast EMA - slow EMA), signal, histogram."""
    if fast >= slow:
        raise ValueError(f"fast({fast})는 slow({slow})보다 짧아야 합니다")
    fast_ema = ema(closes, fast)
    slow_ema = ema(closes, slow)

    line: Series = [
        None if f is None or s is None else f - s for f, s in zip(fast_ema, slow_ema)
    ]

    # 시그널선은 MACD선이 살아있는 구간에서만 EMA를 돌린다.
    start = next((i for i, v in enumerate(line) if v is not None), len(line))
    valid = [v for v in line[start:] if v is not None]
    sig_tail = ema(valid, signal) if valid else []
    sig: Series = [None] * len(line)
    for offset, v in enumerate(sig_tail):
        sig[start + offset] = v

    hist: Series = [
        None if m is None or s is None else m - s for m, s in zip(line, sig)
    ]
    return {"macd": line, "signal": sig, "histogram": hist}


def bollinger(
    closes: Sequence[float], period: int = 20, num_std: float = 2.0
) -> dict[str, Series]:
    """볼린저 밴드. 표준편차는 모집단 기준(ddof=0)으로, 일반 차트 툴 관례를 따른다."""
    _check(closes, period)
    mid = sma(closes, period)
    upper: Series = [None] * len(closes)
    lower: Series = [None] * len(closes)
    bandwidth: Series = [None] * len(closes)
    percent_b: Series = [None] * len(closes)

    for i in range(period - 1, len(closes)):
        m = mid[i]
        assert m is not None
        var = sum((closes[j] - m) ** 2 for j in range(i - period + 1, i + 1)) / period
        sd = math.sqrt(var)
        upper[i] = m + num_std * sd
        lower[i] = m - num_std * sd
        bandwidth[i] = (upper[i] - lower[i]) / m * 100 if m else None
        span = upper[i] - lower[i]
        percent_b[i] = (closes[i] - lower[i]) / span if span else None

    return {
        "upper": upper,
        "middle": mid,
        "lower": lower,
        "bandwidth": bandwidth,
        "percent_b": percent_b,
    }


def true_range(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float]
) -> list[float]:
    """True Range. 첫 봉은 직전 종가가 없으므로 고저폭으로 대체한다."""
    _require_ohlc(highs, lows, closes)
    tr = [highs[0] - lows[0]]
    for i in range(1, len(closes)):
        pc = closes[i - 1]
        tr.append(max(highs[i] - lows[i], abs(highs[i] - pc), abs(lows[i] - pc)))
    return tr


def atr(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
) -> Series:
    """Average True Range (Wilder). 변동성 기반 손절폭·포지션 사이징의 기준."""
    return wilder_smooth(true_range(highs, lows, closes), period)


def adx(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
) -> dict[str, Series]:
    """ADX / +DI / -DI (Wilder). 추세의 '강도'를 보며, 방향은 DI 교차로 읽는다."""
    _require_ohlc(highs, lows, closes)
    _check(closes, period)
    n = len(closes)
    out_adx: Series = [None] * n
    out_pdi: Series = [None] * n
    out_mdi: Series = [None] * n
    if n <= period:
        return {"adx": out_adx, "plus_di": out_pdi, "minus_di": out_mdi}

    plus_dm, minus_dm = [], []
    for i in range(1, n):
        up = highs[i] - highs[i - 1]
        down = lows[i - 1] - lows[i]
        plus_dm.append(up if (up > down and up > 0) else 0.0)
        minus_dm.append(down if (down > up and down > 0) else 0.0)

    tr = true_range(highs, lows, closes)[1:]  # DM과 인덱스를 맞춘다 (원본 인덱스 1부터)

    if len(tr) < period:
        return {"adx": out_adx, "plus_di": out_pdi, "minus_di": out_mdi}

    sm_tr = sum(tr[:period])
    sm_pdm = sum(plus_dm[:period])
    sm_mdm = sum(minus_dm[:period])

    dx_values: list[float] = []
    dx_index: list[int] = []

    def record(idx: int) -> None:
        pdi = 100 * sm_pdm / sm_tr if sm_tr else 0.0
        mdi = 100 * sm_mdm / sm_tr if sm_tr else 0.0
        out_pdi[idx] = pdi
        out_mdi[idx] = mdi
        denom = pdi + mdi
        dx_values.append(100 * abs(pdi - mdi) / denom if denom else 0.0)
        dx_index.append(idx)

    record(period)  # 원본 인덱스: DM은 1부터 시작하므로 period개 소비 후 index=period

    for j in range(period, len(tr)):
        sm_tr = sm_tr - sm_tr / period + tr[j]
        sm_pdm = sm_pdm - sm_pdm / period + plus_dm[j]
        sm_mdm = sm_mdm - sm_mdm / period + minus_dm[j]
        record(j + 1)

    smoothed_dx = wilder_smooth(dx_values, period)
    for pos, v in enumerate(smoothed_dx):
        if v is not None:
            out_adx[dx_index[pos]] = v

    return {"adx": out_adx, "plus_di": out_pdi, "minus_di": out_mdi}


def stochastic(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    k_period: int = 14,
    d_period: int = 3,
) -> dict[str, Series]:
    """스토캐스틱 %K / %D."""
    _require_ohlc(highs, lows, closes)
    _check(closes, k_period, "k_period")
    n = len(closes)
    k_line: Series = [None] * n
    for i in range(k_period - 1, n):
        hh = max(highs[i - k_period + 1 : i + 1])
        ll = min(lows[i - k_period + 1 : i + 1])
        span = hh - ll
        # 완전 무변동 구간에서는 중립값으로 둔다.
        k_line[i] = 100 * (closes[i] - ll) / span if span else 50.0

    start = next((i for i, v in enumerate(k_line) if v is not None), n)
    valid = [v for v in k_line[start:] if v is not None]
    d_tail = sma(valid, d_period) if valid else []
    d_line: Series = [None] * n
    for offset, v in enumerate(d_tail):
        d_line[start + offset] = v
    return {"k": k_line, "d": d_line}


def obv(closes: Sequence[float], volumes: Sequence[float]) -> list[float]:
    """On-Balance Volume. 가격이 오른 날 거래량을 더하고 내린 날 뺀다."""
    if len(closes) != len(volumes):
        raise ValueError("closes와 volumes의 길이가 다릅니다")
    out = [0.0]
    for i in range(1, len(closes)):
        if closes[i] > closes[i - 1]:
            out.append(out[-1] + volumes[i])
        elif closes[i] < closes[i - 1]:
            out.append(out[-1] - volumes[i])
        else:
            out.append(out[-1])
    return out


def vwap(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    volumes: Sequence[float],
) -> Series:
    """누적 VWAP. 세션(장중) 데이터에 쓰는 지표이므로 일봉에 적용하면 의미가 흐려진다."""
    _require_ohlc(highs, lows, closes)
    if len(volumes) != len(closes):
        raise ValueError("volumes의 길이가 가격 시계열과 다릅니다")
    out: Series = []
    cum_pv = 0.0
    cum_v = 0.0
    for h, l, c, v in zip(highs, lows, closes, volumes):
        typical = (h + l + c) / 3
        cum_pv += typical * v
        cum_v += v
        out.append(cum_pv / cum_v if cum_v else None)
    return out


def log_returns(closes: Sequence[float]) -> list[float]:
    """로그 수익률. 0 이하 가격은 정의되지 않으므로 거부한다."""
    if any(c <= 0 for c in closes):
        raise ValueError("가격에 0 이하 값이 있어 로그 수익률을 계산할 수 없습니다")
    return [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]


def realized_volatility(
    closes: Sequence[float], window: int = 20, periods_per_year: int = 252
) -> Series:
    """연율화 실현변동성(RV).

    옵션 분석의 핵심 비교축이다. IV가 RV보다 크게 높으면 프리미엄 매도가, 낮으면 매수가
    통계적으로 유리한 쪽이지만, 그 자체로 매매 신호는 아니다 — 이벤트(실적·FOMC) 유무를
    반드시 같이 봐야 한다.
    """
    if window < 2:
        raise ValueError("window는 2 이상이어야 합니다")
    rets = log_returns(closes)
    out: Series = [None] * len(closes)
    ann = math.sqrt(periods_per_year)
    for i in range(window - 1, len(rets)):
        chunk = rets[i - window + 1 : i + 1]
        mean = sum(chunk) / window
        var = sum((r - mean) ** 2 for r in chunk) / (window - 1)  # 표본 분산
        out[i + 1] = math.sqrt(var) * ann
    return out


def crossover(fast: Series, slow: Series) -> list[Optional[int]]:
    """교차 신호. 상향 돌파 +1, 하향 돌파 -1, 그 외 0, 비교 불가 구간은 None."""
    if len(fast) != len(slow):
        raise ValueError("두 시계열의 길이가 다릅니다")
    out: list[Optional[int]] = [None] * len(fast)
    for i in range(1, len(fast)):
        a, b = fast[i], slow[i]
        pa, pb = fast[i - 1], slow[i - 1]
        if None in (a, b, pa, pb):
            continue
        if pa <= pb and a > b:
            out[i] = 1
        elif pa >= pb and a < b:
            out[i] = -1
        else:
            out[i] = 0
    return out


def _require_ohlc(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float]
) -> None:
    if not (len(highs) == len(lows) == len(closes)):
        raise ValueError("highs/lows/closes의 길이가 서로 다릅니다")
    if not closes:
        raise ValueError("빈 시계열입니다")
