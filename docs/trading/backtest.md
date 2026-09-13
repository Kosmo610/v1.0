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
from trading.kis import bars_from_domestic_daily, check_domestic_bars

bars = bars_from_domestic_daily(kis_rows)      # 국내주식. 해외는 bars_from_dailyprice()
for w in check_domestic_bars(bars):            # 숫자를 보기 전에 이걸 먼저 확인한다
    print("경고:", w)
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

`panel` 키: `open/high/low/close/volume/value/date`, `ema_fast(20)/ema_mid(50)/ema_slow(200)`,
`sma_5/10/20/60/120/240`(국내 차트 관례 단순이평), `atr`, `adx/plus_di/minus_di`,
`bb_upper/middle/lower/percent_b/bandwidth`, `rsi`. `attach_index()` 후에는
`index_close/rs_line/rs_ma`가 추가된다.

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

## 국내주식을 쓸 때 (`bars_from_domestic_daily`)

시세 조회는 `inquire-daily-itemchartprice`(기간별시세) 또는 `inquire-daily-price`(일자별)를
쓴다. 두 응답의 필드명은 같다. 넘기기 전에 세 가지를 지켜야 한다.

1. **요청의 `FID_ORG_ADJ_PRC`를 `"0"`(수정주가)으로 준다.** `"1"`(원주가)로 받으면 액면분할일이
   하루 −80% 같은 가짜 급락으로 잡히고, 검증기는 그 자리에서 손절이 체결된 것으로 계산한다.
   `check_domestic_bars()`가 하루 가격제한폭(30%)을 넘는 변동을 찾아 이걸 경고한다.
2. **한 번에 100봉까지만 온다.** 3년치(약 750봉)는 날짜 구간을 바꿔가며 여러 번 호출하고,
   받은 행을 **전부 한 번에** `bars_from_domestic_daily()`에 넘긴다. 구간 경계에서 겹치는
   날짜는 함수가 알아서 하나로 합친다.
3. **응답은 최신 날짜부터 온다.** 함수가 오름차순으로 재정렬한다. 직접 파싱해서 넘길 때
   이걸 빠뜨리면 모든 지표가 시간을 거꾸로 읽어 완전히 반대 신호를 낸다.

유동성 조건에는 거래량이 아니라 **거래대금**(`panel["value"]`)을 쓴다. 주가가 싼 종목은
거래량만 크고 실제로는 원하는 금액을 사고팔기 어렵다.

국내 시장 특유의 한계 두 가지는 검증 결과에 반영되지 않는다:

- **하루 하락 한도까지 밀리면 팔 사람이 없어 손절이 체결되지 않는다.** 검증기는 손절가에
  체결된 것으로 계산하므로, 실제 손실은 이보다 클 수 있다.
- **매도 시 세금**은 `sell_tax_pct`에 직접 넣어야 한다. 기본값은 0이다. 2026년 기준
  코스피·코스닥 모두 합계 0.20%이며 `KOREA_SELL_TAX_PCT` 상수로 들어 있다. 이 세금은
  손익이 아니라 **매도 금액 전체**에 붙으므로 손실 난 거래에서도 나간다.
  비율 수수료는 `commission_pct`(매수·매도 양쪽)를 쓴다.
  `cfg.round_trip_cost_pct`가 한 번 사고파는 총비용을 %로 알려준다.

## 지수 상대강도와 이평선 접점

**상대강도**는 "종목이 시장보다 강한가"다. 종목 종가 ÷ 지수 종가(`rs_line`)가 오르면 시장을
이기고 있는 것이다. **이평선 접점**은 "눌림이 어디서 멈추기 쉬운가"다 — 많은 참가자가 같은
선(20/60/120일선)을 보고 주문을 걸기 때문이다.

```python
from trading.backtest import attach_index, near_ma, outperforms_index, touched_mas, trend_pullback_rs
from trading.kis import bars_from_domestic_index

# 지수 일봉: inquire-daily-indexchartprice, 시장구분 "U",
# 업종코드 코스피 종합 "0001" / 코스닥 종합 "1001" (전체 목록은 KIS 포탈 FAQ 업종코드 파일)
index_bars = bars_from_domestic_index(index_rows)

panel = build_panel(bars)
attach_index(panel, index_bars)        # 날짜로 맞춰 rs_line/rs_ma를 붙인다

outperforms_index(panel, i, lookback=20)   # 최근 20일 종목 수익률 > 지수 수익률인가
near_ma(panel, i, 60, band_atr=0.5)        # i번 봉이 60일선 부근인가 (ATR 배수 기준)
touched_mas(panel, i)                      # 접점에 있는 선 목록 (기록용)

result = run(panel, trend_pullback_rs, cfg)   # 눌림 + 상대강도 + 이평 접점 결합 셋업
```

`trend_pullback_rs()`는 기본 눌림목에 두 조건을 더한 것이다: (1) 최근 20일 지수보다 강했고
(2) 눌린 자리가 20일선 또는 60일선 부근일 것. 접점 판정은 절대 %가 아니라 **ATR 배수**다 —
종목마다 하루 변동폭이 달라서, 같은 1%도 조용한 종목에는 멀고 급한 종목에는 가깝기 때문이다.

주의할 것:

- **지수는 날짜로 붙는다.** 순번으로 zip하면 거래정지 하루로 이후 전체가 어긋난다.
  `attach_index()`가 날짜 매칭을 하고, 절반도 안 겹치면(지수 코드·기간 오류) 오류를 낸다.
- **지수를 안 붙이고 `trend_pullback_rs`를 부르면 오류다.** 조건을 조용히 건너뛰면 검증
  결과가 다른 의미가 되기 때문에 일부러 막았다.
- **조건이 늘면 표본이 준다.** 30건 미만 경고가 뜨면 후보 종목이나 기간을 늘린다. 조건을
  하나씩 빼가며 성적이 좋은 조합을 고르는 것은 과최적화다 — 조건은 근거로 정하고, 검증은
  기본 눌림목 대(對) 확장판 **두 개를 나란히** 돌려 비교하는 데까지만 쓴다.
- 지수 bars에는 `check_domestic_bars()`를 쓰지 않는다 (지수에는 가격제한폭이 없다).

## 진입 점검표 (`trading/checklist.py`)

검증기가 과거를 재는 도구라면, 점검표는 **오늘의 진입 판단**을 재는 도구다. "이 종목 지금
롱 어때?" 류의 질문은 이걸로 답한다 — 감상이 아니라 다섯 항목의 통과/탈락/보류로.

```python
from trading.checklist import entry_checklist, format_checklist

panel = build_panel(bars)
attach_index(panel, index_bars)   # 안 붙이면 상대강도 항목이 '보류'로 나온다

r = entry_checklist(panel, account_equity=50_000_000)   # 기본: 마지막 봉 기준
print(format_checklist(r))
```

다섯 항목이 곧 판단 순서다: ① 추세가 있는가 ② 방향이 위인가 ③ 시장보다 강한가
④ 지금 자리가 좋은가(눌림+이평 접점 vs 확장된 추격 자리) ⑤ 손절·수량이 성립하는가.
④가 이 점검표의 존재 이유다 — 방향이 맞아도 확장된 자리에서 사면 손절까지 멀어서,
같은 판단으로도 손실 크기가 몇 배 차이 난다.

원칙:

- **보류는 통과가 아니다.** 지수를 안 붙였으면 상대강도 항목은 통과가 아니라 확인 불가고,
  전체 판정도 통과가 되지 않는다. 조건을 조용히 빼는 것을 구조로 막는다.
- **전부 통과 = "오른다"가 아니라 "규칙상 결격 없음"이다.** 점검표는 매수 추천이 아니라
  결격 사유 탐지기다. 탈락이 있는 진입은 규칙 밖의 매매이고, 그 결과는 검증과 무관하다.
- 판단은 마지막 봉 종가 기준, 체결은 다음 거래일 시가 — 검증기와 같은 전제라서 점검표를
  통과한 진입은 검증에서 잰 것과 같은 종류의 진입이다.
- 미국 종목이면 비교 지수도 미국 지수여야 한다. 기준일이 오늘이 아니면 리포트가 먼저
  경고한다.

## 후보군 일괄 검증 (`trading/batch.py`)

종목 하나의 성적은 그 종목의 사연에 좌우된다. 규칙을 평가하려면 후보군 전체(거래대금
상위 30개 이내)에 같은 규칙을 돌리고 표본을 모아야 한다. 로컬 PC에서의 순서:

1. **후보군 뽑기** — KIS `volume_rank`를 `FID_BLNG_CLS_CODE="3"`(거래금액순)으로 호출해
   상위 30개 종목코드(`mksc_shrn_iscd`)를 받는다.
2. **일봉 수집** — 종목마다 `inquire-daily-itemchartprice`로 3년치(100봉씩 나눠서)를 받아
   `bars_from_domestic_daily()`로 변환한다.
3. **일괄 실행**:

```python
from trading.batch import format_batch_report, pooled_random_baseline, run_batch
from trading.kis import check_domestic_bars

results = run_batch(
    bars_by_code,                 # {"005930": bars, ...}
    entry=trend_pullback,
    config=cfg,
    min_value=10_000_000_000,     # 진입 시점 20일 평균 거래대금 100억 미만이면 신호 무시
    check_bars=check_domestic_bars,
)
baseline = pooled_random_baseline(bars_by_code, results, cfg, min_value=10_000_000_000)
print(format_batch_report(results, baseline, cfg))
```

알아둘 것:

- **"지금의 상위 30개"로 과거를 검증하는 것 자체가 선택 편향이다.** 최근에 오른 종목이
  뽑히므로 성적이 실제보다 좋게 나온다. `min_value`가 진입 "시점"의 유동성을 확인해
  부분 보정하지만, 완전한 해결책은 없다 — 리포트가 이 경고를 머리에 박아 둔다.
- **하한가 접촉 손절을 따로 센다.** 손절로 끝난 트레이드 중 청산일 저가가 가격제한폭
  근처였던 건수(`stops_near_limit_down`)는 "검증기는 손절가 체결로 계산했지만 실제로는
  못 팔았을 수 있는" 트레이드다. 이 수가 크면 실제 손실은 검증보다 크다.
- 합산 통계는 **R 배수만** 모은다. 금액 손익은 종목별로 따로 계산된 것이라 합치면
  동시 보유를 무시한 왜곡이 된다. 합산 연속손실도 진입일 순서 근사치다.
- 무작위 비교(`pooled_random_baseline`)는 종목별이 아니라 **전 종목 합산**으로 한다.
  트레이드가 몇 건 안 되는 종목의 개별 백분위는 소음이기 때문이다. 무작위 쪽에도
  유동성 조건을 똑같이 건다.

## 배수·양방향 검증 (`trading/leveraged.py`)

**현물이 아니라 증거금 상품으로, 롱과 숏을 같이 하는 매매**는 이 검증기가 아니라
`leveraged.py`로 돌린다. `backtest.py`는 첫 줄에 적힌 대로 현물 롱 전용이라 배수와 숏을
계산하지 않는다. 왜 따로 있는지와 실제 규칙 기록은
[`us-futures-strategy.md`](us-futures-strategy.md)에 있다.

```python
from trading.backtest import build_panel
from trading.leveraged import (
    LeverageConfig, format_leveraged_report, format_risk_profile,
    risk_profile, run_leveraged, spike_exit,
    trend_bounce_short, trend_pullback_long,
)

panel = build_panel(bars)          # 패널 만드는 법은 위와 같다

# 1) 규칙을 돌리기 전에 위험부터 본다
cfg = LeverageConfig(
    leverage=5.0,
    capital_fraction=1.0,          # 한 번에 증거금으로 넣는 계좌 비율
    stop_atr_mult=2.0, target_atr_mult=3.0, max_hold_bars=20,
    maintenance_margin_ratio=0.5,  # 증권사 약관 값. 안 넣으면 낙관적으로 계산된다
    financing_apr=0.0,             # 보유 이자. 0이면 "비용 없음" 가정이다
)
print(format_risk_profile(risk_profile(panel, cfg)))

# 2) 롱과 숏을 같이 돌린다
result = run_leveraged(
    panel,
    entry_long=trend_pullback_long,     # 상승 추세의 눌림목
    entry_short=trend_bounce_short,     # 하락 추세의 반등 (눌림목의 거울상)
    config=cfg,
    exit_signal=spike_exit(1.5),        # "슈팅 나오면 판다"의 기계 판정판
)
print(format_leveraged_report(result))
```

읽는 순서는 현물과 같되, **배수 매매에서만 생기는 네 가지를 먼저 본다.**

1. **손절 한 번이 계좌에서 차지한 비율.** 배수를 고정하면 수량이 먼저 정해지므로 한 번에
   잃는 크기는 손절폭이 정한다. 계좌 손실 = 배수 x 주가 변동폭이다.
2. **강제청산 건수.** 손절선보다 청산선이 가까우면 손절은 한 번도 쓰이지 않는다.
   `risk_profile()`이 그 상태를 따로 경고한다.
3. **기대값이 양수인데 누적수익률이 음수인가.** 한 번에 거는 크기가 크면 복리가 거꾸로
   작동해서 평균이 이겨도 계좌가 줄어든다. 진입 조건으로 고칠 수 없는 문제다.
4. **방향별 성적.** 롱과 숏 중 한쪽이 다른 쪽 손실을 덮고 있으면, 그 성적은 규칙이 아니라
   그 구간의 시장 방향일 수 있다.

배수를 유지하면서 위험을 줄이는 방법은 하나뿐이다 — 증거금으로 넣는 비율을 줄이는 것.
`capital_fraction_for_risk(목표 계좌 리스크%, 손절폭%, 배수)`가 그 비율을 돌려준다.

여러 종목을 동시에 들고 있을 때 그게 분산인지 같은 베팅인지는
`format_correlation_matrix({"MU": panel_mu, "AMD": panel_amd, ...})`로 확인한다.
일간 등락률 상관계수를 날짜로 맞춰 계산한다.

미국 일봉의 무결성은 `kis.check_us_bars()`로 본다. 국내판과 달리 가격제한폭 검사를 하지
않고(미국에는 제한폭이 없다) 분할·역분할을 표시한다 — 다만 종가만으로는 분할과 실제
급락을 구분할 수 없으므로 표시된 날은 공시로 확인해야 한다.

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
