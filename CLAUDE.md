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
`.claude/skills/us-swing-trade/`는 **UMAT/CMC 연구와 무관한 별도 작업**이다. 주식 차트분석·
옵션분석·매매규칙 검증용 계산 라이브러리이며 위의 연구 규칙(Abaqus, 파라미터 피팅 등)이
적용되지 않는다. 서로 의존하지 않으므로 한쪽 작업이 다른 쪽에
영향을 주지 않는다.

- 순수 표준 라이브러리로 작성한다 (numpy/scipy 의존성 없음). 로컬 PC에서 clone 즉시 동작해야 한다.
- 시세 조회는 MCP 커넥터가 담당하고, `trading/`은 계산만 한다. 이 패키지에 네트워크 호출을 넣지 않는다.
- 계산 로직 수정 시 `python3 -m unittest discover -s trading/tests -t .`를 반드시 통과시킨다.
- 주 데이터 소스는 **한국투자증권 MCP**다. 셋업은 [`docs/trading/kis-setup.md`](docs/trading/kis-setup.md),
  어댑터는 `trading/kis.py`. 대안인 Alpha Vantage는 [`docs/trading/setup.md`](docs/trading/setup.md) 참고.
- 한투 경로는 **로컬 PC의 Claude Code CLI에서만 동작**한다. 원격 컨테이너는 증권사 API 호스트가 차단돼 있다.
- 매매 규칙의 과거 성적을 말하려면 반드시 `trading/backtest.py`를 실제로 돌린 결과여야 한다.
  사용법과 해석 순서는 [`docs/trading/backtest.md`](docs/trading/backtest.md) 참고.
  파라미터를 바꿔가며 최고 성적을 고르는 탐색은 하지 않는다(과최적화).

매매 방식은 시장별로 **두 갈래**이고 규칙이 서로 다르다. 섞어 쓰지 않는다.

| | 국내 주식 | 미국 주식·ETF |
|---|---|---|
| 방식 | 눌림 매매 (예약 주문) | 급락 후 3~10일 반등 스윙 / 장중 단타 |
| 결정 기록 | [`docs/trading/strategy-choice.md`](docs/trading/strategy-choice.md) | [`docs/trading/us-swing.md`](docs/trading/us-swing.md) |
| 진입 조건 | `backtest.trend_pullback_rs()` | `swing.deep_drop_bounce()` |
| 진입 점검표 | `checklist.entry_checklist()` | `swing.bounce_checklist()` |
| 스킬 | `market-analysis` | `us-swing-trade` |

- 레버리지 상품(SOXL·GDXU 등)은 **"지수의 3배"가 아니라 "하루 등락의 3배"**다. 보유 일수가
  늘면 명목 배수와 실제 수익률이 벌어지므로 `trading/leveraged.py`로 먼저 계산한다.
  "무조건 녹는다"는 틀린 설명이다 — 한 방향으로 밀면 배수보다 더 번다.
- 분봉 계산은 `trading/intraday.py`를 쓴다. 세션(하루) 경계를 모르는 함수를 분봉에 쓰면
  밤사이 갭이 장중 이동으로 섞여 조용히 틀린 값이 나온다.
