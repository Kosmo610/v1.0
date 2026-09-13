# 한국투자증권(KIS) 연동 셋업 체크리스트

핸드폰으로 읽고 **PC에서 순서대로 따라 하는** 문서다. 각 단계마다 검증 방법을 붙여뒀으니
넘어가기 전에 확인하고 진행하면 된다.

> 이 경로는 **로컬 PC의 Claude Code CLI에서만 동작한다.** Claude Code 웹(원격 컨테이너)은
> 아웃바운드 네트워크가 막혀 있어 `openapi.koreainvestment.com`에 닿지 못한다. 확인 완료.

---

## 최소 경로 · 국내주식 검증과 진입 점검표만 쓸 때

미국 옵션 분석 없이 **일봉 기반 검증(`backtest`/`batch`)과 진입 점검표(`checklist`)만**
쓰려면 아래 4단계와 5단계의 옵션 부분, 그리고 **4단계(종목마스터)를 전부 건너뛰어도 된다.**
마스터 파일은 옵션의 행사가·콜풋 정보용이라 주식 일봉에는 필요 없다.

필요한 것: 1단계(API 키) → 2단계(리포 클론) → 3단계(MCP 연결) → 끝.

시세 조회용 증권사(한투)와 실제 매매용 증권사는 달라도 된다. 조회는 한투 API로,
매매는 쓰던 증권사에서 하면 된다.

국내 **주도섹터·대장주 데이트레이딩**에 필요한 API와 수집 순서는 따로 정리해 두었다:
[`docs/trading/kr-leader.md`](kr-leader.md) (스킬 `kr-leader` = 주식 에이전트 1번).

첫 실행 프롬프트 예시 (v1.0 폴더에서 Claude Code를 열고):

- 국내 검증: "docs/trading/backtest.md의 '후보군 일괄 검증' 절 순서대로 — 거래대금 상위
  30개, 종목별 3년 일봉 + 코스피 지수, 기본 눌림목과 trend_pullback_rs 두 개를 나란히
  run_batch로 돌려서 리포트"
- 진입 점검표: "SOXX 일봉 300개랑 비교용 미국 지수 받아서 entry_checklist 돌려줘.
  계좌는 ○○원" (미국 종목의 비교 지수는 반드시 미국 지수)
- 국내 주도주: "Ag 1로 오늘 코스피 주도섹터랑 대장주 뽑아줘" (스킬 `kr-leader`)

---

## 0. 준비물

- [ ] 한국투자증권 계좌 (해외주식·해외선물옵션 거래 가능하도록 개설/신청)
- [ ] PC (Windows/macOS/Linux)
- [ ] Docker Desktop — 한투 공식 MCP 서버가 Docker+SSE를 권장한다
- [ ] Claude Code CLI

미국 옵션을 다루려면 **해외선물옵션 계좌**가 별도로 필요할 수 있다. 계좌 개설 시 확인할 것.

---

## 1단계 · API 키 발급

- [ ] <https://apiportal.koreainvestment.com> 접속 → KIS Developers 신청
- [ ] `APP Key` / `APP Secret` 발급
- [ ] **모의투자 계좌로 먼저 신청** — 실계좌 키로 시작하면 실수로 주문이 나갈 수 있다

발급받은 키는 **절대 리포에 커밋하지 않는다.** 환경변수나 `.gitignore`에 포함된 로컬
설정파일로만 관리한다. 이 리포의 `.gitignore`에는 아직 키 파일 패턴이 없으니, 설정파일을
만들 때 함께 추가할 것.

---

## 2단계 · 계산 패키지 준비

```bash
git clone https://github.com/Kosmo610/v1.0
cd v1.0
git checkout claude/korean-stock-agent-1-k16hny   # 국내 주도주(kr-*) 모듈까지 있는 브랜치
python3 -m unittest discover -s trading/tests -t .
```

검증기·일괄검증·점검표만 필요하면 `claude/stock-trading-strategy-yven84`도 된다
(국내 주도섹터·대장주 모듈은 위 브랜치에만 있다).

- [ ] 테스트가 전부 통과하는지 확인 (의존성 설치 불필요 — 순수 표준 라이브러리)
- [ ] `python3 -m trading.demo` 로 미국 파이프라인 확인 (합성 데이터, 네트워크 불필요)
- [ ] `python3 -m trading.demo_kr` 로 국내 주도주 파이프라인 확인

---

## 3단계 · 한투 공식 MCP 서버 연결

공식 저장소에 MCP 서버가 들어 있다.

```bash
git clone https://github.com/koreainvestment/open-trading-api
```

- [ ] `MCP/Kis Trading MCP/Readme.md` 의 Docker + SSE 절차를 따른다
- [ ] `MCP/MCP AI 도구 연결 방법.md` 에 Claude 연결 방법이 있다
- [ ] 연결 후 Claude Code에서 툴이 로드되는지 확인

제공 API는 166개다 (국내주식 74 / 해외주식 34 / 국내선물옵션 20 / 해외선물옵션 19 /
국내채권 14 / ETF·ETN 2 / ELW 1).

> ⚠️ 공식 Readme의 경고를 그대로 옮긴다: **MCP 내용을 완전히 숙지한 뒤 사용할 것.**
> 주문 기능이 포함된 서버다. 처음에는 조회만 쓰고, 주문 툴은 켜지 말 것.

---

## 4단계 · 종목마스터 확보 (여기가 진짜 관문)

미국 주식 옵션의 **행사가와 콜/풋 구분은 시세 API가 주지 않는다.** 종목마스터파일에서
와야 한다.

- [ ] `fostkcode.mst` (해외주식옵션 종목마스터) 다운로드
  - KIS 포럼 > FAQ > 종목정보 다운로드(해외) > **해외주식옵션**
  - 또는 `trading.kis.FOSTKCODE_MASTER_URL` 시도 (다른 마스터의 URL 패턴에서 유추한
    주소라 **검증되지 않았다**. 404면 포럼에서 직접 받을 것)
- [ ] 파싱 및 검증:

```python
from trading.kis import parse_fostkcode_master, validate_master

with open("fostkcode.mst", encoding="cp949") as f:      # 반드시 cp949
    master = parse_fostkcode_master(f, underlying="AAPL")

print(len(master), "건")
print(validate_master(master, spot=현재_AAPL_가격))       # [] 여야 정상
```

- [ ] `validate_master()`가 빈 리스트를 반환하는지 확인
- [ ] **몇 건을 눈으로 대조** — 행사가와 티커가 상식적인지

> **이 파서는 실제 마스터 파일로 검증하지 못했다.** 레이아웃은 공식 저장소의
> `해외주식옵션정보.h` 헤더에서, 자르는 방식은 공식 파서 `overseas_future_code.py`의
> 관례(cp949 줄 단위 + 한글명 뒤는 음수 오프셋)에서 가져왔다. 필드 폭이 헤더와 다르면
> 오프셋이 밀린다. 처음 돌릴 때 반드시 육안 확인할 것.
>
> 어긋나면 `trading/kis.py`의 `_TAIL_LEN`(212)과 `_slice_master_line()` 오프셋을 조정하면 된다.

---

## 5단계 · 첫 조회 — 반드시 이 순서로

### 5-1. 미국 주식 일봉

`해외주식 기간별시세`(`dailyprice`) 호출 후:

```python
from trading.kis import bars_from_dailyprice

bars = bars_from_dailyprice(응답_rows)
print(bars["date"][0], "→", bars["date"][-1])   # 오름차순이어야 한다
```

- [ ] 날짜가 **오래된 것 → 최신** 순인지 확인. KIS는 보통 최신순으로 주므로 어댑터가
      뒤집는다. 이게 틀리면 RSI 과매수/과매도가 반대로, MACD 부호가 반대로 나온다.

### 5-2. 옵션 시세 — 스케일링 확인이 최우선

```python
from trading.kis import chain_from_kis, check_option_scaling, enrich_kis_chain

chain = chain_from_kis(시세_응답_리스트, master)
print(check_option_scaling(chain, spot=현재가))   # [] 여야 정상
```

- [ ] 경고가 비어 있는지 확인. **여기서 안 걸러지면 이후 IV·그릭스가 전부 쓰레기가 된다.**

해외옵션 시세는 소수점이 적용되지 않은 정수로 온다. 마스터의 `sCalcDesz`를 곱해야 실제
가격이다 (계산소수점 -2인 종목에서 7525를 받으면 실제로는 75.25). 어댑터가 자동으로
적용하지만, 마스터 파싱이 어긋나면 `calc_desz`가 틀려서 조용히 100배 틀린 값이 들어간다.

### 5-3. IV 역산

```python
enriched = enrich_kis_chain(chain, spot=현재가, r=0.04)
for e in enriched[:5]:
    print(e.contract.strike, e.contract.option_type, e.iv, e.notes)
```

- [ ] IV가 상식적인 범위(대형주 15~80% 정도)인지 확인
- [ ] `notes`가 비어 있는지 확인

**반드시 `enrich_kis_chain()`을 쓸 것.** 일반 `enrich_chain()`은 기본 유동성 필터가
미결제약정 10건 이상을 요구하는데, KIS는 미결제약정을 주지 않아 0이므로 **모든 계약이
걸러져 빈 리스트가 나온다.**

---

## KIS로는 계산할 수 없는 것

`opt_price` 응답에 **미결제약정(open interest) 필드가 없다.** 확인한 응답 필드는 시가·고가·
저가·현재가·거래량·호가·호가잔량·만기일·잔존일수·정산가뿐이다. `tot_ask_qntt`(총매도잔량)는
호가 잔량이지 미결제약정이 아니다.

따라서 다음은 **KIS 데이터만으로는 불가능**하다:

| 지표 | 상태 |
|---|---|
| 맥스페인 (`max_pain`) | ❌ OI 필요 |
| 감마노출 (`gamma_exposure`) | ❌ OI 필요 |
| 풋콜비율 — 미결제약정 기준 | ❌ OI 필요 |
| 풋콜비율 — 거래량 기준 | ✅ 가능 |
| IV 스마일 / 25델타 스큐 | ✅ 가능 |
| 기간구조 | ✅ 가능 |
| 그릭스 전체 | ✅ 가능 (직접 역산) |
| 예상 변동폭 (스트래들) | ✅ 가능 |
| 차트 지표 전체 | ✅ 가능 |

핵심 분석(IV vs 실현변동성, 스큐, 기간구조, 그릭스)은 전부 가능하다. 잃는 건 정황 지표
세 개뿐이고, 그중 GEX는 어차피 검증 불가능한 가정 위에 서 있던 지표다.

OI가 꼭 필요하면 Alpha Vantage Premium을 **보조로만** 붙이는 방법이 있다. 다만 두 소스의
기준시각이 다르므로 섞을 때 주의해야 한다.

---

## 아직 확인하지 못한 것

정직하게 남겨둔다. PC에서 직접 확인해야 한다.

- [ ] **미국 주식옵션 시세의 지연 여부와 시세이용료** — 실시간인지 지연인지, 유료인지
      확인 필요. 지연이면 장중 타이밍 판단에 쓰면 안 된다.
- [ ] **`FOSTKCODE_MASTER_URL`이 실제로 유효한지** (유추한 주소)
- [ ] **마스터 파서가 실제 파일에서 동작하는지** (합성 데이터로만 검증)
- [ ] 옵션 체인 조회 시 **호출 횟수 제한(rate limit)에 걸리는지** — 종목별로 조회해야
      하므로 행사가가 많으면 호출이 급증한다

---

## 참고 · 거래 시간

미국(나스닥/뉴욕) 정규장은 한국시간 **22:30 ~ 05:00**이다. 서머타임 여부에 따라 한 시간
움직인다. 장 마감 후에는 호가가 비어 있어 IV 역산이 실패할 수 있는데, 이건 데이터 문제가
아니라 정상이다.

---

## 요약 · 왜 한투인가

| | 한투 | Alpha Vantage |
|---|---|---|
| 비용 | 계좌만 있으면 무료 | 옵션 $49.99/월~, 실시간 $99.99/월~ |
| 미국 개별주식 옵션 | ✅ (AAPL·TSLA 등, 월물·주물) | ✅ (Premium) |
| 그릭스·IV | ❌ 미제공 → 직접 역산 | ✅ 제공 |
| 미결제약정 | ❌ 미제공 | ✅ 제공 |
| 체인 일괄 조회 | ❌ 종목별 조회 | ✅ 한 번에 |
| 국내주식 | ✅ | ❌ |
| 실행 위치 | 로컬 PC 필수 | Claude Code 웹에서도 가능 |

그릭스를 안 준다는 건 이 리포에서는 단점이 아니다. `trading/options.py`가 중간가에서
직접 역산하고, 그 결과는 143건의 테스트로 검증돼 있다. 오히려 벤더마다 다른 금리·배당
가정에 휘둘리지 않는다는 장점이 있다.
