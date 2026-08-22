# 일봉 매매 규칙 검증기 (`trading/backtest.py`)

`indicators.py`가 "오늘 ADX가 몇인가"까지 계산한다면, 이 모듈은 **"그 조건에서 샀으면 어떻게
됐는가"**를 과거 전 구간에 기계적으로 적용해서 센다.

차트를 눈으로 넘겨보며 세는 방식으로는 셋업을 고를 수 없다. 이미 결과를 아는 상태로 보기
때문에 유리한 사례만 기억에 남고, 같은 조건에서 손실이 났던 구간은 "그때는 상황이 달랐다"로
넘어가게 된다. 규칙을 함수로 못 박고 전 구간에 똑같이 적용하는 단계가 필요한 이유다.

**현물 계좌 기준이라 매수(롱) 진입만 구현한다.**

## 쓰는 순서

```python
from trading.backtest import (
    BacktestConfig, build_panel, format_report, random_baseline, run, trend_pullback,
)
from trading.kis import bars_from_dailyprice

bars = bars_from_dailyprice(kis_response)      # 일봉 250봉 이상 (2~3년치)
panel = build_panel(bars)                       # 지표를 한 번만 계산해 붙인다

cfg = BacktestConfig(
    risk_pct=0.01,          # 트레이드당 계좌의 1%만 잃는다
    stop_atr_mult=2.0,      # 손절 = 진입가 - 2 x ATR
    target_atr_mult=3.0,    # 익절 = 진입가 + 3 x ATR (None이면 익절 없음)
    max_hold_bars=20,       # 20봉 지나면 종가 청산
)

result = run(panel, trend_pullback, cfg)
baseline = random_baseline(panel, result)       # 무작위 진입과 비교
print(format_report(result, baseline))
```

`build_panel()`은 EMA200을 포함하므로 **250봉 미만이면 신호가 거의 나오지 않는다.** 트레이드가
0건이면 규칙이 나쁜 게 아니라 데이터가 짧은 것일 수 있다.

## 진입 규칙 직접 쓰기

`(panel, i) -> bool` 함수면 무엇이든 된다. `panel`의 모든 시계열은 길이가 같고 워밍업 구간은
`None`이므로, 같은 `i`로 읽으면 항상 같은 봉을 가리킨다.

```python
def my_setup(panel, i):
    adx, rsi = panel["adx"][i], panel["rsi"][i]
    if adx is None or rsi is None:      # 워밍업 가드를 빠뜨리면 TypeError가 난다
        return False
    return adx >= 25 and rsi < 45 and panel["close"][i] > panel["ema_slow"][i]
```

**`i`보다 미래의 인덱스를 읽지 않는다.** 이것만 지키면 나머지 미래 참조는 모듈이 막는다.

내장 셋업 두 가지는 ADX로 국면을 나눈 것이고, market-analysis 스킬의 판단 순서와 같은 구조다:

| 함수 | 국면 | 진입 |
|---|---|---|
| `trend_pullback()` | ADX ≥ 25, EMA50 > EMA200 | 단기선까지 눌렸지만 중기선은 지키는 자리 |
| `range_reversal()` | ADX < 20 | %B ≤ 0.05, RSI ≤ 30인 밴드 하단 |

`panel` 키: `open/high/low/close/volume/date`, `ema_fast(20)/ema_mid(50)/ema_slow(200)`,
`atr`, `adx/plus_di/minus_di`, `bb_upper/middle/lower/percent_b/bandwidth`, `rsi`.

## 체결 규칙 — 백테스트가 거짓말하는 네 지점

이 네 가지는 틀려도 결과가 그럴듯하게 나오기 때문에 눈으로는 잡히지 않는다. 모듈이 구조적으로
막고 있고, `tests/test_backtest.py`가 값을 못 박아 검증한다.

1. **미래 참조** — `i`번 봉 종가로 판단한 신호는 **`i+1`번 봉 시가**에 체결된다. 손절폭에 쓰는
   ATR도 판단 시점인 `i`번 봉 값이다. 마지막 봉의 신호는 체결할 다음 봉이 없어 버려진다.
2. **봉 안에서 손절·익절 동시 도달** — 일봉으로는 순서를 알 수 없다. 보수적으로 손절로
   처리하고 그 건수를 `ambiguous_exits`에 센다. 이 비중이 10%를 넘으면 `warnings()`가 경고하며,
   **그때는 결과 전체를 신뢰하면 안 된다.**
3. **갭** — 시가가 이미 손절선을 넘겨 열리면 손절가가 아니라 그 시가에 체결된다(`gap_stop`).
   손절선을 지정가처럼 다루면 하락 갭의 손실이 통째로 사라진다.
4. **비용** — 슬리피지(편도 0.05%)와 수수료를 기본으로 뺀다. 0으로 두려면 명시해야 한다.

추적손절(`trail_atr_mult`)은 각 봉 종가로 갱신해 **다음 봉부터** 적용한다. 같은 봉 안에서 올린
손절가를 그 봉의 저가와 비교하면 그것도 미래 참조다.

## 결과 읽는 순서

**`warnings()`를 먼저 읽는다.** 비어 있지 않으면 아래 숫자들은 아직 의미가 없다.

그다음 보는 것:

- **트레이드당 기대값(R)** — 이게 중심 지표다. 승률이 아니다. 승률 40%도 평균 손익비가 2를
  넘으면 기대값은 양수다. 반대로 승률 70%짜리가 기대값 음수인 경우도 흔하다.
- **최대 연속손실** — 실제로 이 셋업을 굴릴 때 견뎌야 하는 구간이다. 여기서 손을 놓으면
  기대값이 양수여도 계좌는 마이너스로 끝난다.
- **N회 단위 구간 성적** — 전체 평균이 좋아도 한 구간에서만 벌었다면 그 셋업은 시장 국면
  하나에 얹혀 있었을 가능성이 크다.
- **무작위 진입 대비 백분위** — `random_baseline()`이 신호 빈도만 같게 맞춘 무작위 진입을
  같은 청산 규칙으로 돌린 분포다. 백분위가 50 근처면 **그 진입 조건은 아무 일도 하지 않는
  것이고**, 성적은 손절·익절 규칙이나 구간 상승 덕이다. 좋은 청산 규칙이 만든 성적을 진입
  실력으로 착각하는 것이 이 영역에서 가장 흔한 자기기만이다.

## 이 도구가 보장하지 않는 것

- 종목 하나의 과거 한 구간 기록일 뿐이고 미래 수익과는 무관하다.
- **파라미터를 바꿔가며 제일 좋은 조합을 고르면 검증이 아니라 과최적화다.** 손절 배수를
  1.5/2.0/2.5로 돌려보고 제일 좋은 걸 채택하는 순간, 그 숫자는 과거 노이즈에 맞춘 값이 된다.
  파라미터는 물리적 근거로 먼저 정하고, 검증은 그 하나로 한다.
- 상장폐지·합병으로 사라진 종목은 데이터에 없다(생존편향). 지금 거래되는 종목만 테스트하면
  결과가 실제보다 좋게 나온다.
- 배당·액면분할 조정 여부는 데이터 소스에 달려 있다. 조정되지 않은 시계열은 분할일에 가짜
  급락으로 잡힌다.
- 시간외 유동성, 주문 미체결, 거래정지는 모델에 없다.

## 검증

```bash
python3 -m unittest discover -s trading/tests -t .
```

동작 예시는 `python3 -m trading.demo` 맨 아래 절에서 볼 수 있다(합성 데이터, 네트워크 불필요).
