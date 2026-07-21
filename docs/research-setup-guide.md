# Claude Code 연구 활용 가이드 (UMAT / CMC 열충격 해석 + 논문 작성)

> 항상 적용되어야 할 핵심 규칙은 [`CLAUDE.md`](../CLAUDE.md)에 있습니다. 이 문서는 개념 설명과 참고자료입니다.

---

## 1. Claude Code 기능 구분 (개념 정리)

| 기능 | 역할 | 언제 쓰나 |
|---|---|---|
| **CLAUDE.md** | 항상 켜진 배경지식 (매 세션 자동 로드) | 팀 컨벤션, 단위계, 항상 지켜야 할 규칙 |
| **스킬(Skill)** | 필요할 때만 꺼내는 지식/워크플로우 | "UMAT 작성 규칙", "논문 LaTeX 스타일" 등 상황별 지식 |
| **서브에이전트(Subagent)** | 독립된 컨텍스트로 파견하는 조교 | 논문 여러 편 요약, 코드 리뷰 등 컨텍스트 오염 없이 처리할 작업 |
| **MCP** | 외부 서비스 연결 통로 | Google Drive, 데이터베이스 등 외부 데이터 접근 |
| **훅(Hook)** | 무조건 실행되는 자동화 | 파일 저장 시 문법 검사 등 100% 강제해야 하는 작업 |
| **플러그인(Plugin)** | 위 기능들을 묶은 설치 단위 | Superpowers 등 세트로 배포되는 워크플로우 |

---

## 2. Superpowers 플러그인

- 설치: `/plugin marketplace add obra/superpowers-marketplace` → `/plugin install superpowers@superpowers-marketplace`
- 핵심: `/brainstorming`으로 구현 전 요구사항을 소크라테스식으로 다듬고, 계획 승인 후 구현 → TDD 사이클 → 코드리뷰 에이전트로 이어지는 워크플로우
- **UMAT 적용 시 주의**: red-green-refactor TDD는 빠른 자동 테스트 전제. Abaqus 실행 검증에는 그대로 안 맞으므로,
  단일 적분점 드라이버(Python으로 UMAT 직접 호출)를 먼저 만들어야 우회 활용 가능.
- 논문 작성 자체에는 직접적 도움 적음 (소프트웨어 개발 방법론이라 개요 잡기 정도로만 응용 가능).

---

## 3. 연구에 참고할 만한 GitHub 저장소

**UMAT/Abaqus 코드**
- ammarkh95/ABAQUS_PDALAC — 복합재 파손기준 서브루틴 (도메인 가장 근접)
- CMMAi/ABAQUS_UMAT — UMAT 작성법 학습용 공식 예제
- jgomezc1/ABAQUS-US, davidmorinNTNU/ABAQUS_subroutines — UMAT/UEL 예제 모음
- haiiliin/abqpy — Abaqus/Python 스크립팅 (전후처리 자동화)

**논문 작성**
- guanyingc/latex_paper_writing_tips — LaTeX 논문 작성 실전 팁
- garrettj403/SciencePlots — 논문용 matplotlib 스타일 (pip install로 바로 사용)
- writing-resources/awesome-scientific-writing — 과학 글쓰기 자료 큐레이션

> clone까지 필요한 건 코드 구조 참고용(ABAQUS_PDALAC, ABAQUS_UMAT) 정도이고,
> LaTeX/논문 팁류는 README만 읽고 체크리스트로 메모하는 게 컨텍스트 관리에 유리함.

---

## 4. 루프 엔지니어링(Loop Engineering)

**개념**: 사람이 매 턴 지시하는 대신, 목표·종료조건만 정의하면 에이전트가
발견→계획→실행→검증→반복 사이클을 스스로 도는 것.

**Claude Code 기능**
- `/goal <조건>` — 조건 충족까지 자동 반복 (비대화형 `-p`에서도 동작)
- `/loop` — 일정 간격으로 반복 실행 (폴링용)
- Stop 훅 — 스크립트 기반 결정론적 게이트 (AI 판정보다 확실함)

**핵심 원칙**: 조건은 반드시 "Claude 자신의 출력으로 증명 가능한 형태"여야 함.
("물리적으로 타당할 때까지" ❌ / "테스트 통과·컴파일 성공·오차 임계값 이하" ✅)

### 논문 재현 검증(파라미터 피팅)에 적용할 때 주의점

적합함: 파라미터 조정 → Abaqus 실행 → 기준값과 비교 → 반복, 이 자체는 루프 구조와 잘 맞음.

**함정 3가지**
1. 논문 그래프 수치(기준값)를 뽑는 디지타이징 단계는 사람이 먼저 끝내둬야 함 — 루프가 대신 증명 못 함
2. **가장 위험한 함정**: 오차만 줄이면 통과 처리되므로, 물리적으로 말이 안 되는 파라미터 조합으로도
   수치만 맞춰버릴 수 있음 → 루프 통과 후 **파라미터의 물리적 타당성은 반드시 별도 검토**
3. Abaqus 실행 비용(시간·라이선스) 때문에 무인 반복 횟수 제한 필요

**추천 워크플로우**
1. 논문 수치를 CSV로 기준 데이터화 (사람이 먼저)
2. 오차 계산 스크립트 작성 (계산값 vs 기준값 → RMSE/% 오차 출력)
3. `/goal`은 "그 스크립트 출력이 임계값 이하일 때"로 걸기 (Abaqus 자체를 조건으로 걸지 않음)
4. 파라미터 탐색 범위는 처음부터 물리적으로 타당한 구간으로 제한
5. 통과 후 서브에이전트로 "이 파라미터가 CMC 재료거동상 타당한지" 별도 검토

---

## 5. 시작 체크리스트

- [ ] `npm install -g @anthropic-ai/claude-code` 설치
- [ ] 기존 UMAT 프로젝트 폴더에서 `/init` 실행 → CLAUDE.md 초안 생성
- [ ] 이 문서 내용 중 항상 적용될 규칙만 CLAUDE.md에 남기기
- [ ] 필요 시 Superpowers 설치 (새 손상모델 설계 브레인스토밍용)
- [ ] 반복 참고할 논문/LaTeX 규칙은 `.claude/skills/`에 커스텀 스킬로 등록
- [ ] 파라미터 피팅 자동화가 필요해지면 오차계산 스크립트 + `/goal` 조합으로 시작
