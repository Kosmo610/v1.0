# 프로젝트 배경

UMAT/CMC(세라믹 복합재) 열충격 해석 및 관련 논문 작성 연구용 리포지토리.
Abaqus UMAT 서브루틴 개발, 파라미터 피팅을 통한 논문 재현 검증, 논문 작성을 다룬다.

# 항상 적용되는 규칙

- **TDD를 Abaqus 실행 검증에 그대로 적용하지 않는다.** red-green-refactor는 빠른 자동 테스트를 전제로 하므로,
  Abaqus 전체 실행 대신 단일 적분점 드라이버(Python에서 UMAT을 직접 호출하는 스크립트)로 먼저 검증한다.
- **자동 반복 루프(`/goal`, `/loop` 등)의 종료 조건은 반드시 Claude 자신의 출력으로 증명 가능한 형태여야 한다.**
  예: "오차 계산 스크립트 출력이 임계값 이하" (O) / "물리적으로 타당할 때까지" (X, 모호해서 검증 불가)
- **파라미터 피팅 루프에서 오차만으로 자동 통과시키지 않는다.** 수치 오차가 줄었다고 물리적으로 타당한 파라미터라는
  보장은 없으므로, 루프 통과 후 파라미터의 물리적 타당성(CMC 재료거동 관점)을 별도로 검토한다(서브에이전트 활용 가능).
- **논문 그래프에서 기준값을 뽑는 디지타이징 단계는 자동화 대상이 아니다.** 사람이 먼저 CSV로 기준 데이터화를
  끝내둔 뒤에 루프를 구성한다.
- **파라미터 탐색 범위는 처음부터 물리적으로 타당한 구간으로 제한**하고, Abaqus 실행 비용(시간·라이선스)을
  고려해 무인 반복 횟수에 제한을 둔다.

# 답변 방식

- **쉬운 단어로 바로 이해되게 쓴다.** 영어 약어(OHLCV, ADX, ATR, IV 등)를 그대로 쓰지 않고
  뜻을 풀어서 쓴다. 코드나 파일 안의 이름은 그대로 두되, 사용자에게 설명할 때는 풀어 쓴다.
- **설명은 번호로 나눈다.** "1. ~~ 2. ~~" 형태로 챕터를 나눠서 순서대로 읽히게 한다.

# 참고 문서

Claude Code 기능 구분(CLAUDE.md/스킬/서브에이전트/MCP/훅/플러그인), Superpowers 플러그인 활용법,
UMAT/Abaqus 및 논문 작성 참고 GitHub 저장소 목록, 시작 체크리스트는
[`docs/research-setup-guide.md`](docs/research-setup-guide.md)에 정리되어 있다.

# 별도 트랙: 주식·옵션 분석 (`trading/`)

`trading/` 패키지와 `docs/trading/`, `.claude/skills/market-analysis/`,
`.claude/skills/kr-leader/`는 **UMAT/CMC 연구와 무관한 별도 작업**이다. 위의 연구 규칙
(Abaqus, 파라미터 피팅 등)이 적용되지 않는다. 서로 의존하지 않으므로 한쪽 작업이 다른 쪽에
영향을 주지 않는다.

두 갈래가 있다:

- **미국 주식·옵션** — 차트분석과 옵션분석. 스킬 `market-analysis`,
  모듈 `indicators`/`options`/`chains`.
- **국내 주도주 매매** — 코스피·코스닥 주도섹터와 대장주, 데이트레이딩(첫 눌림·돌파·종가
  베팅). 스킬 `kr-leader`("주식 에이전트 1번"), 모듈 `kr_market`/`kr_sector`/`kr_stock`/
  `kr_intraday`, 어댑터 `kis_kr`. 사용법은
  [`docs/trading/kr-leader.md`](docs/trading/kr-leader.md).

- 순수 표준 라이브러리로 작성한다 (numpy/scipy 의존성 없음). 로컬 PC에서 clone 즉시 동작해야 한다.
- 시세 조회는 MCP 커넥터가 담당하고, `trading/`은 계산만 한다. 이 패키지에 네트워크 호출을 넣지 않는다.
- 계산 로직 수정 시 `python3 -m unittest discover -s trading/tests -t .`를 반드시 통과시킨다.
- 주 데이터 소스는 **한국투자증권 MCP**다. 셋업은 [`docs/trading/kis-setup.md`](docs/trading/kis-setup.md),
  어댑터는 `trading/kis.py`(해외·국내 일봉)와 `trading/kis_kr.py`(국내 수급·분봉·순위·선물).
  대안인 Alpha Vantage는 [`docs/trading/setup.md`](docs/trading/setup.md) 참고.
- **검증되지 않은 기준선을 숫자로 지어내지 않는다.** 예: "시총 ○○억이면 거래대금 ○○억"
  같은 임계값. 모르면 모른다고 답하고, `kr_stock.turnover_study()`처럼 사용자 자료로
  직접 재는 경로를 제시한다.
- 한투 경로는 **로컬 PC의 Claude Code CLI에서만 동작**한다. 원격 컨테이너는 증권사 API 호스트가 차단돼 있다.
- 매매 규칙의 과거 성적을 말하려면 반드시 `trading/backtest.py`를 실제로 돌린 결과여야 한다.
  사용법과 해석 순서는 [`docs/trading/backtest.md`](docs/trading/backtest.md) 참고.
  파라미터를 바꿔가며 최고 성적을 고르는 탐색은 하지 않는다(과최적화).
