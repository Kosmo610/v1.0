# 국내 주도섹터·주도주 분석 — 데이터 수집과 사용법

`.claude/skills/kr-leader/SKILL.md`(주식 에이전트 1번)이 분석 **순서**를 정한다면,
이 문서는 **무엇을 어떤 API로 받아 어디에 넣는지**를 정한다.

> **실행 위치: 로컬 PC의 Claude Code CLI.** Claude Code 웹(원격 컨테이너)은 아웃바운드가
> 막혀 있어 `openapi.koreainvestment.com`에 닿지 못한다. 계산 모듈과 테스트는 어디서나
> 돌아가지만, 시세 조회는 PC에서만 된다.

---

## 1. 필요한 API 한눈에

아래 경로와 TR ID는 공식 저장소 `koreainvestment/open-trading-api`(@ b4e6249)의
`examples_llm/`에서 확인한 것이다.

| 무엇에 쓰나 | API | 경로 | TR ID | 어댑터 |
|---|---|---|---|---|
| 업종 시세(주도섹터) | 국내업종 구분별전체시세 | `/uapi/domestic-stock/v1/quotations/inquire-index-category-price` | `FHPUP02140000` | `kis_kr.sectors_from_category_price` |
| 섹터 내 거래대금 순위 | 거래량순위 | `/uapi/domestic-stock/v1/quotations/volume-rank` | `FHPST01710000` | `kis_kr.stocks_from_rank` |
| 상승률 순위 | 등락률 순위 | `/uapi/domestic-stock/v1/ranking/fluctuation` | `FHPST01700000` | `kis_kr.stocks_from_rank` |
| 체결강도(힘) | 체결강도 상위 | `/uapi/domestic-stock/v1/ranking/volume-power` | `FHPST01680000` | `kis_kr.stocks_from_rank` |
| 시가총액 | 주식현재가 시세 | `/uapi/domestic-stock/v1/quotations/inquire-price` | `FHKST01010100` | `kis_kr.market_cap` |
| 시장 수급(일별) | 시장별 투자자매매동향(일별) | `/uapi/domestic-stock/v1/quotations/inquire-investor-daily-by-market` | `FHPTJ04040000` | `kis_kr.investor_flow` |
| 시장 수급(시간별) | 시장별 투자자매매동향(시간별) | `/uapi/domestic-stock/v1/quotations/inquire-investor-time-by-market` | `FHPTJ04030000` | `kis_kr.investor_flow` |
| 종목 수급 | 주식현재가 투자자 | `/uapi/domestic-stock/v1/quotations/inquire-investor` | `FHKST01010900` | `kis_kr.investor_flow` |
| 종목 수급(장중 추정) | 종목별 외인기관 추정가집계 | `/uapi/domestic-stock/v1/quotations/investor-trend-estimate` | `HHPTJ04160200` | — (주의: 아래 4절) |
| 프로그램(투자자별) | 프로그램매매 투자자매매동향(당일) | `/uapi/domestic-stock/v1/quotations/investor-program-trade-today` | `HHPPG046600C1` | `kis_kr.program_flow` |
| 프로그램(시간) | 프로그램매매 종합현황(시간) | `/uapi/domestic-stock/v1/quotations/comp-program-trade-today` | `FHPPG04600101` | `kis_kr.program_flow` |
| 프로그램(종목) | 종목별 프로그램매매추이 | `/uapi/domestic-stock/v1/quotations/program-trade-by-stock` | `FHPPG04650101` | `kis_kr.program_flow` |
| 코스피200 선물 | 선물옵션 시세 | `/uapi/domestic-futureoption/v1/quotations/inquire-price` | `FHMIF10000000` | `kis_kr.index_futures_quote` |
| 나스닥 선물 | 해외선물종목 현재가 | `/uapi/overseas-futureoption/v1/quotations/inquire-price` | `HHDFC55010000` | `kis_kr.overseas_futures_quote` |
| 코스피 지수 일봉 | 국내업종 기간별시세 | `/uapi/domestic-stock/v1/quotations/inquire-daily-indexchartprice` | `FHKUP03500100` | `kis.bars_from_domestic_index` |
| 종목 일봉 | 국내주식 기간별시세 | `/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice` | `FHKST03010100` | `kis.bars_from_domestic_daily` |
| 당일 분봉 | 주식당일분봉조회 | `/uapi/domestic-stock/v1/quotations/inquire-time-itemchartprice` | `FHKST03010200` | `kis_kr.minute_bars_from_domestic` |
| 과거 분봉 | 주식일별분봉조회 | `/uapi/domestic-stock/v1/quotations/inquire-time-dailychartprice` | `FHKST03010230` | `kis_kr.minute_bars_from_domestic` |

주요 입력값 메모:

- **거래량순위**에서 거래대금 기준은 `FID_BLNG_CLS_CODE="3"`(거래금액순)이다.
  `FID_INPUT_ISCD`에 `"0000"` 대신 **업종코드**를 넣으면 그 섹터 안에서만 순위가 나온다 —
  대장주 판정은 이렇게 뽑는다.
- **업종 구분별전체시세**는 `FID_COND_MRKT_DIV_CODE="U"`, `FID_INPUT_ISCD`는 코스피 `0001`
  / 코스닥 `1001` / 코스피200 `2001`, `FID_COND_SCR_DIV_CODE="20214"`,
  `FID_MRKT_CLS_CODE`는 K(거래소)·Q(코스닥)·K2(코스피200), `FID_BLNG_CLS_CODE="0"`(전업종).
- **종목 일봉**은 `FID_ORG_ADJ_PRC="0"`(수정주가)로 받는다. `"1"`(원주가)이면 액면분할일이
  가짜 급락으로 잡힌다.
- **분봉**은 당일 것만 30건씩(`inquire-time-itemchartprice`), 과거 것은 120건씩
  (`inquire-time-dailychartprice`, 서버 보관 최대 1년) 나눠 받아 합친다.
- **업종코드 목록**은 `idxcode.mst`(업종코드 마스터)에서 받는다. 공식 저장소
  `stocks_info/sector_code.py`가 내려받아 파싱하는 예제를 준다.

---

## 2. 하루 루틴

### 장 시작 전 (08:30~09:00)

1. 나스닥 선물 현재가 → `overseas_futures_quote()` — **기준시각을 확인한다.**
2. 코스피 지수 일봉(최근 250봉 이상) → `kis.bars_from_domestic_index()`
3. 전일 수급(시장별 투자자매매동향 일별, 최근 20일) → `investor_flow()`
4. `market_gate()`로 오늘 환경 한 장

### 장 시작 후 (09:00~09:30)

5. 업종 구분별전체시세 → `rank_sectors()` → 주도섹터 확인
6. 주도섹터의 업종코드로 거래량순위(거래금액순) + 체결강도 상위 →
   `merge_stock_rows()` → `rank_leaders()` → 대장주
7. 대장주 일봉 120봉 → `personality()` (끼), 현재가 → `market_cap()` (시가총액)

### 장중 (09:30~15:20)

8. 대장주 분봉 → `minute_bars_from_domestic(rows, drop_forming=True)` →
   `check_minute_bars()` → `first_pullback()` / `breakout_levels()`
9. 지수선물 현재가 → `basis_view()`, 프로그램 → `program_flow()`

### 장 마감 후

10. **오늘 업종 시세를 날짜와 함께 저장한다.** `leadership_history()`("최근에 자주 주도한
    섹터")의 입력인데, 업종 시세는 과거 일자를 한 번에 주지 않아서 매일 쌓아야 한다.

```python
import json, pathlib
day = {"date": "20260311", "sectors": sectors_from_category_price(rows)}
path = pathlib.Path("data/sectors") / f"{day['date']}.json"   # data/는 .gitignore 대상
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(day, ensure_ascii=False), encoding="utf-8")
```

읽을 때:

```python
days = []
for p in sorted(pathlib.Path("data/sectors").glob("*.json")):
    d = json.loads(p.read_text(encoding="utf-8"))
    days.append((d["date"], d["sectors"]))
records = leadership_history(days, top_n=3)     # 날짜 오름차순이어야 한다
```

---

## 3. 금액 단위 한 번 확인하기 (중요)

**KIS 문서는 "순매수 거래대금" 같은 필드의 단위를 밝히지 않는다.** 그래서 `kis_kr`은
단위를 원으로 단정하지 않고, 기본 분석은 부호와 상대 크기로만 한다. 절대 금액(억원)을
말하고 싶으면 PC에서 한 번만 확인해서 `amount_scale`을 고정하면 된다.

확인 방법 — **API가 주는 자료만으로 자기 검증이 된다.** 같은 응답에 순매수 **수량**과
순매수 **대금**이 같이 오므로, 수량 × 대략의 주가와 대금을 비교하면 자릿수가 드러난다:

```python
from trading.kis_kr import investor_flow

qty  = investor_flow(rows, basis="qty")[-1]     # 순매수 수량 (주)
amt  = investor_flow(rows, basis="value")[-1]   # 순매수 대금 (단위 미확정)
price = 70_000                                  # 그날 종가

approx_won = qty["foreign"] * price
print(approx_won / amt["foreign"])   # 1 근처 → 원 / 1e6 근처 → 백만원 / 1e8 근처 → 억원
```

나온 배수를 `investor_flow(rows, amount_scale=배수)`에 넣으면 그 뒤로는 원 단위가 된다.

시가총액은 자동으로 확인된다. `market_cap()`이 **상장주식수 × 현재가**로 직접 계산하고,
응답의 `hts_avls`와의 비율을 `reported_scale`로 같이 돌려준다. 비율이 1도 1e8도 아니면
경고가 뜬다.

---

## 4. 장중 수급을 믿는 범위 (공식 문서 근거)

종목별 외국인·기관을 장중에 주는 **종목별 외인기관 추정가집계**(`investor-trend-estimate`,
`HHPTJ04160200`)에 대한 공식 설명을 그대로 옮긴다:

> 증권사 직원이 장중에 집계/입력한 자료를 단순 누계한 수치로서, 입력시간은
> 외국인 09:30, 11:20, 13:20, 14:30 / 기관종합 10:00, 11:20, 13:20, 14:30이며,
> 사정에 따라 변동될 수 있습니다.

즉 **추정치이고 하루 네 번 갱신**이다. "지금 외국인이 사고 있다"를 분 단위 근거로 쓰면
안 된다. 시장 전체 수급(`inquire-investor-time-by-market`)은 시간별로 오지만, 이것도
종목 단위 판단의 근거는 못 된다.

---

## 5. 계산 모듈 지도

| 모듈 | 답하는 질문 | 주요 함수 |
|---|---|---|
| `trading/kr_market.py` | 오늘 매매해도 되는 날인가 | `flow_summary`, `basis_view`, `index_trend`, `market_gate` |
| `trading/kr_sector.py` | 주도섹터인가 / 자주 주도했나 / 대장주인가 | `rank_sectors`, `leadership_history`, `rank_leaders` |
| `trading/kr_stock.py` | 끼가 있나 / 거래대금이 얼마나 터졌나 | `personality`, `turnover_series`, `value_multiple`, `turnover_study` |
| `trading/kr_intraday.py` | 어디서 사나 (첫 눌림·돌파·종가) | `first_wave`, `first_pullback`, `breakout_levels`, `breakout_plan`, `closing_strength` |
| `trading/kis_kr.py` | 한투 응답 → 위 모듈의 입력 | 위 표의 어댑터들 |

검증: `python3 -m unittest discover -s trading/tests -t .`

---

## 6. "시총 대비 거래대금 얼마면 크게 오르나"에 대한 답

**모른다.** 그 기준선이 검증된 형태로 공개돼 있는지 확인된 바 없고, 이 리포에도 없다.
대신 직접 재는 경로가 있다:

```python
from trading.kis import bars_from_domestic_daily
from trading.kr_stock import pooled_turnover_study, format_study

# 후보군 20~30종목의 3년 일봉 + 상장주식수(inquire-price의 lstn_stcn)
study = pooled_turnover_study(bars_by_code, shares_by_code=shares, horizon=5)
print(format_study(study))
```

구간별로 **다음 날 갭 / 다음 날 고가까지 / 5일 뒤 종가 / 승률 / 표본 수**가 나온다.
읽을 때 지킬 것:

1. 표본 30건 미만 구간(`!` 표시)의 수치는 근거로 쓰지 않는다.
2. 후보군을 "오늘 거래대금 상위"로 뽑았으면 그 자체가 편향이다 (`batch.py`가 같은 문제를
   다루는 방식 참고). 결과를 그만큼 깎아서 읽는다.
3. '다음 날 고가까지'는 그 가격에 팔 수 있었다는 뜻이 아니다.
4. 구간 경계를 이리저리 바꿔가며 제일 좋아 보이는 구간을 고르지 않는다 — 과최적화다.

---

## 7. 아직 확인하지 못한 것

정직하게 남겨둔다. PC에서 직접 확인해야 한다.

- [ ] **순매수 거래대금의 단위** (위 3절의 방법으로 한 번 확인 후 `amount_scale` 고정)
- [ ] **시세 지연 여부** — 국내 주식 시세가 실시간인지 지연인지, 시세이용료가 있는지.
      지연이면 장중 진입 타이밍 판단에 쓰면 안 된다.
- [ ] **체결강도(`tday_rltv`)를 특정 종목 하나만 조회하는 방법.** 지금 아는 경로는
      체결강도 **상위** 순위 API라, 순위권 밖 종목은 값이 안 나올 수 있다.
- [ ] **호출 횟수 제한** — 섹터별 순위를 여러 번 돌리면 호출이 빠르게 늘어난다.
- [ ] **나스닥 선물 종목코드 표기** — 해외선물 종목코드 규칙(월물 표기)을 확인해야 한다.
- [ ] **거래 시간** — 정규장 09:00~15:30, 마감 동시호가 15:20~15:30을 전제로 썼다.
      변경 이력이 있으니 현재 기준은 KRX 공지로 확인할 것.

## 8. 이 도구가 하지 않는 것

- 매수/매도 추천. 계산과 서술만 한다.
- 검증되지 않은 기준선을 숫자로 제시하는 일. 모르면 모른다고 쓴다.
- 파라미터를 바꿔가며 제일 좋은 조합 찾기. 그건 검증이 아니라 과최적화다.
- 주문. 조회만 쓴다 (한투 MCP의 주문 툴은 켜지 말 것).
