"""장중(분봉) 단타 보조 계산 — 순수 표준 라이브러리.

일봉 도구를 분봉에 그대로 쓰면 조용히 틀리는 지점이 있다. **밤사이 갭이 봉과 봉 사이의
이동으로 섞이는 것**이다. 전날 마지막 봉과 오늘 첫 봉 사이에는 16시간이 있는데, 계산은
그것을 5분 간격과 똑같이 취급한다. 그러면:

- 변동폭(ATR)에 갭이 들어가 실제 장중 변동보다 크게 나오고, 그 값으로 손절폭을 잡으면
  당일 청산 매매에서 손절이 지나치게 헐거워진다
- 이동평균·상대강도지수가 전날 자료를 끌고 와서 장 시작 직후 값이 어제에 물든다
- 누적 거래량 지표(VWAP 포함)가 어제 것과 이어져서 의미가 사라진다

그래서 이 모듈의 모든 함수는 **세션(하루) 경계를 알고 계산한다.** 세션 구분이 없는 자료는
받지 않는다.

**이 모듈이 하지 않는 것:** 장중 규칙의 성적을 검증하지 않는다. `backtest.run()`에 분봉을
넣으면 기계적으로 돌아가기는 하지만, 그 결과는 "봉 종가로 판단하고 다음 봉 시가에 체결"
이라는 전제에서만 유효하다. 특정 가격에 닿는 순간 사는 돌파 매매는 봉 단위 자료로 체결가를
알 수 없으므로 이 도구로 검증할 수 없다 (`docs/trading/strategy-choice.md` 3절과 같은 이유).
"""

from __future__ import annotations

from typing import Any, Optional, Sequence

from .backtest import build_panel

Series = list[Optional[float]]

__all__ = [
    "build_intraday_panel",
    "check_intraday_bars",
    "opening_range",
    "relative_volume",
    "session_bounds",
    "session_close_exit",
    "session_gaps",
    "session_vwap",
    "sessions_from_datetime",
]


def sessions_from_datetime(values: Sequence[Any], date_len: int = 8) -> list[str]:
    """시각 문자열 목록에서 세션(날짜) 키를 뽑는다.

    `"20260913093000"` 같은 값의 앞 `date_len`글자를 세션 키로 쓴다. 구분자가 있는
    `"2026-09-13 09:30:00"` 형식이면 `date_len=10`으로 준다.

    세션 키를 직접 만들어 `bars["session"]`에 넣어도 된다. 이 함수는 편의용이다.
    """
    if date_len < 1:
        raise ValueError("date_len은 1 이상이어야 합니다")
    out = [str(v)[:date_len] for v in values]
    if any(not s for s in out):
        raise ValueError("빈 시각 값이 있습니다")
    return out


def _sessions(bars: dict[str, Any]) -> list[str]:
    s = bars.get("session")
    if not s:
        raise ValueError(
            "bars에 'session'이 없습니다. sessions_from_datetime()으로 만들어 넣으세요 — "
            "세션 경계를 모르면 밤사이 갭이 장중 이동으로 섞여 조용히 틀린 값이 나옵니다."
        )
    if len(s) != len(bars["close"]):
        raise ValueError("session의 길이가 가격 시계열과 다릅니다")
    return [str(v) for v in s]


def session_bounds(bars: dict[str, Any]) -> list[tuple[int, int]]:
    """세션마다 `(시작 인덱스, 끝 인덱스)` 목록. 끝 인덱스는 포함이다.

    세션 키가 **연속해서** 같은 구간을 하나로 묶는다. 날짜가 뒤섞여 있으면 같은 날짜가
    여러 구간으로 쪼개지므로, 넣기 전에 시간순으로 정렬되어 있어야 한다.
    """
    sess = _sessions(bars)
    out: list[tuple[int, int]] = []
    start = 0
    for i in range(1, len(sess)):
        if sess[i] != sess[i - 1]:
            out.append((start, i - 1))
            start = i
    out.append((start, len(sess) - 1))
    return out


def session_vwap(bars: dict[str, Any]) -> Series:
    """세션마다 0에서 다시 시작하는 거래량가중평균가(VWAP).

    `indicators.vwap()`은 전 구간을 누적하므로 여러 날의 분봉에 쓰면 어제 거래량이 오늘
    값을 눌러버린다. 장중 단타에서 보는 VWAP은 **그날 장 시작부터의 평균 체결가**이므로
    이 함수를 써야 한다.

    거래량이 0인 봉만 있는 구간에서는 `None`이다 (평균을 정의할 수 없다).
    """
    bounds = session_bounds(bars)
    highs, lows, closes = bars["high"], bars["low"], bars["close"]
    volumes = bars.get("volume")
    if not volumes or len(volumes) != len(closes):
        raise ValueError("volume이 없거나 길이가 가격 시계열과 다릅니다")

    out: Series = [None] * len(closes)
    for start, end in bounds:
        cum_pv = cum_v = 0.0
        for i in range(start, end + 1):
            typical = (highs[i] + lows[i] + closes[i]) / 3
            cum_pv += typical * volumes[i]
            cum_v += volumes[i]
            out[i] = cum_pv / cum_v if cum_v > 0 else None
    return out


def opening_range(bars: dict[str, Any], bars_count: int = 6) -> dict[str, Series]:
    """세션 시작 `bars_count`개 봉의 고가·저가(장 시작 구간, opening range).

    돌려주는 `high`/`low`는 입력과 **같은 길이**다. 구간이 완성되기 전(세션의 처음
    `bars_count`개 봉)은 `None`이고, 완성된 뒤부터 그 세션 끝까지 같은 값이 들어간다.

    **`None` 구간에서 돌파 판단을 하면 안 된다.** 아직 만들어지는 중인 범위와 비교하는
    것이라 "돌파"가 아니다. 5분봉이면 `bars_count=6`이 장 시작 30분이다.
    """
    if bars_count < 1:
        raise ValueError("bars_count는 1 이상이어야 합니다")
    highs, lows = bars["high"], bars["low"]
    out_h: Series = [None] * len(highs)
    out_l: Series = [None] * len(lows)
    for start, end in session_bounds(bars):
        last = min(start + bars_count - 1, end)
        if last - start + 1 < bars_count:
            continue  # 봉이 모자란 세션(장 단축 등)은 범위를 만들지 않는다
        hi = max(highs[start : last + 1])
        lo = min(lows[start : last + 1])
        for i in range(last + 1, end + 1):
            out_h[i], out_l[i] = hi, lo
    return {"high": out_h, "low": out_l}


def relative_volume(bars: dict[str, Any], lookback_sessions: int = 5) -> Series:
    """"지금 시각까지의 거래량이 평소의 몇 배인가".

    같은 세션 안에서 **같은 순번의 봉까지** 누적한 거래량을, 직전 `lookback_sessions`개
    세션의 같은 순번 누적 거래량 평균으로 나눈다. 장 시작 30분의 거래량을 하루 평균과
    비교하면 언제나 작게 나오므로, 비교 대상은 반드시 "같은 시각"이어야 한다.

    1보다 크면 평소보다 활발한 것이다. 비교할 과거 세션이 없는 구간은 `None`이다.

    **세션마다 봉 개수가 같아야 의미가 있다.** 단축 거래일이 섞여 있으면 순번이 다른
    시각을 가리키게 되므로, `check_intraday_bars()`로 먼저 확인할 것.
    """
    if lookback_sessions < 1:
        raise ValueError("lookback_sessions는 1 이상이어야 합니다")
    volumes = bars.get("volume")
    closes = bars["close"]
    if not volumes or len(volumes) != len(closes):
        raise ValueError("volume이 없거나 길이가 가격 시계열과 다릅니다")

    bounds = session_bounds(bars)
    # 세션별 누적 거래량 (순번 -> 누적값)
    cumulative: list[list[float]] = []
    for start, end in bounds:
        run = 0.0
        chunk = []
        for i in range(start, end + 1):
            run += volumes[i]
            chunk.append(run)
        cumulative.append(chunk)

    out: Series = [None] * len(closes)
    for s, (start, end) in enumerate(bounds):
        past = cumulative[max(0, s - lookback_sessions) : s]
        if not past:
            continue
        for pos in range(end - start + 1):
            refs = [c[pos] for c in past if pos < len(c) and c[pos] > 0]
            if not refs:
                continue
            avg = sum(refs) / len(refs)
            out[start + pos] = cumulative[s][pos] / avg
    return out


def session_gaps(bars: dict[str, Any]) -> list[dict[str, Any]]:
    """세션마다 "전 세션 종가 대비 시가가 얼마나 벌어져 열었나".

    각 항목: `session`, `start`(인덱스), `prev_close`, `open`, `gap_pct`.
    첫 세션은 비교 대상이 없어 제외한다.

    현물 당일 청산 매매에서 이 값이 중요한 이유는, **갭이 큰 날은 손절 주문이 갭을
    건너뛴다**는 점이다. 전날 들고 잤다면 손절은 없던 것이 된다.
    """
    sess = _sessions(bars)
    bounds = session_bounds(bars)
    opens, closes = bars["open"], bars["close"]
    out = []
    for s in range(1, len(bounds)):
        start, _ = bounds[s]
        _, prev_end = bounds[s - 1]
        prev_close = closes[prev_end]
        if prev_close <= 0:
            continue
        out.append({
            "session": sess[start],
            "start": start,
            "prev_close": prev_close,
            "open": opens[start],
            "gap_pct": opens[start] / prev_close - 1,
        })
    return out


def session_close_exit(panel: dict[str, Any]):
    """세션의 **마지막 봉**에서 참이 되는 청산 신호. `backtest.run(exit_signal=...)`에 넣는다.

    현물 당일 청산 매매의 "무조건 장 마감 전에 정리한다"를 규칙으로 못 박는 장치다. 이걸
    안 걸면 검증기가 밤을 넘겨 들고 있는 것으로 계산하는데, 그건 다른 매매다 — 손절이
    갭을 건너뛰는 위험이 통째로 빠진 결과가 된다.

    `run()`은 청산 신호를 **그 봉 종가**에 체결한다. 실제로는 마감 직전 몇 분에 팔게 되므로
    체결가가 다를 수 있고, 그만큼 슬리피지 가정을 넉넉히 둘 것.
    """
    last_indices = {end for _, end in session_bounds(panel)}
    return lambda p, i, _last=last_indices: i in _last


def build_intraday_panel(bars: dict[str, Any], **panel_kwargs: Any) -> dict[str, Any]:
    """분봉용 계산 패널. `backtest.build_panel()` 결과에 세션 관련 키를 덧붙인다.

    추가되는 키: `session`, `session_vwap`, `or_high`, `or_low`, `rel_volume`.

    `opening_range`의 봉 수와 `relative_volume`의 세션 수는 `or_bars`/`rvol_sessions`로
    바꾼다. 나머지 인자는 `build_panel()`로 그대로 넘어간다.

    **주의:** `build_panel()`이 만드는 이동평균·ATR·상대강도지수는 세션 경계를 모른다.
    장 시작 직후 값에는 전날 자료가 섞여 있고 ATR에는 밤사이 갭이 들어간다. 그 상태로
    손절폭을 잡으면 실제 장중 변동보다 넓게 잡힌다 — 감안하고 쓸 것.
    """
    or_bars = panel_kwargs.pop("or_bars", 6)
    rvol_sessions = panel_kwargs.pop("rvol_sessions", 5)

    sess = _sessions(bars)
    # build_panel은 'date'를 본다. 분봉의 자연스러운 키는 시각이므로 없으면 옮겨 준다.
    if not bars.get("date") and bars.get("datetime"):
        bars = dict(bars, date=[str(v) for v in bars["datetime"]])
    panel = build_panel(bars, **panel_kwargs)
    panel["session"] = sess
    panel["session_vwap"] = session_vwap(bars)
    orange = opening_range(bars, or_bars)
    panel["or_high"], panel["or_low"] = orange["high"], orange["low"]
    panel["rel_volume"] = relative_volume(bars, rvol_sessions)
    return panel


def check_intraday_bars(bars: dict[str, Any], min_sessions: int = 10) -> list[str]:
    """분봉 자료가 장중 계산에 쓸 만한 상태인지 확인한다. 빈 목록이 나와야 정상이다.

    여기서 걸리는 것들은 그냥 두면 계산이 정상적으로 진행되고 숫자도 그럴듯하게 나오는데
    결론만 틀린다 — `kis.check_domestic_bars()`와 같은 역할의 안전망이다.
    """
    out: list[str] = []
    closes = bars.get("close") or []
    if not closes:
        return ["분봉이 0건이다. 응답이 비었거나 필드명이 다르다."]

    try:
        bounds = session_bounds(bars)
    except ValueError as e:
        return [str(e)]

    if len(bounds) < min_sessions:
        out.append(
            f"세션이 {len(bounds)}일치로 {min_sessions}일 미만이다. 거래량 비교"
            "(relative_volume)의 기준이 되는 과거 세션이 모자라 값이 불안정하다."
        )

    lengths = [end - start + 1 for start, end in bounds]
    if lengths and max(lengths) != min(lengths):
        out.append(
            f"세션마다 봉 개수가 다르다 (최소 {min(lengths)}, 최대 {max(lengths)}). "
            "단축 거래일이나 결측 구간이 섞여 있으면 '같은 순번 = 같은 시각'이 깨져서 "
            "relative_volume과 opening_range가 다른 시각을 비교하게 된다."
        )

    volumes = bars.get("volume") or []
    if len(volumes) != len(closes):
        out.append("volume의 길이가 가격 시계열과 다르다. VWAP·거래량 비교를 쓸 수 없다.")
    elif not any(v > 0 for v in volumes):
        out.append("거래량이 전부 0이다. VWAP과 거래량 비교는 의미 없는 값이 된다.")

    gaps = session_gaps(bars)
    big = [g for g in gaps if abs(g["gap_pct"]) >= 0.03]
    if big:
        worst = max(big, key=lambda g: abs(g["gap_pct"]))
        out.append(
            f"전 세션 종가 대비 3% 이상 벌어져 시작한 날이 {len(big)}일 있다 "
            f"(최대 {worst['gap_pct']:+.1%}, {worst['session']}). 이 갭은 ATR에 장중 "
            "변동처럼 섞여 들어가므로, 당일 청산 매매의 손절폭이 실제보다 넓게 잡힌다."
        )
    return out
