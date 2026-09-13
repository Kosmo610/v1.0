"""주도섹터와 대장주 — 순수 표준 라이브러리.

국내 주도주 매매의 앞 두 단계를 계산한다.

1. **주도섹터인가** (`rank_sectors`) — 오른 업종이 아니라 **돈이 몰린 업종**을 찾는다.
   등락률만 높고 거래대금 비중이 낮으면 주도가 아니라 개별 종목 몇 개의 반등이다.
2. **최근에 자주 주도했는가** (`leadership_history`) — 오늘 1등인 섹터와, 한 달 내내
   순환하며 1등을 해온 섹터는 다른 것이다. 후자는 시장의 주도 테마이고, 전자는 하루짜리
   뉴스일 수 있다.
3. **그 섹터의 대장주인가** (`rank_leaders`) — 거래대금·상승률·체결강도 세 축으로 서열을
   매기고, 1등과 2등의 격차까지 본다. 격차가 작으면 대장이 아직 안 정해진 것이다.

**이 모듈이 하지 않는 것: 매수 판단.** 점수는 "무엇이 더 앞에 있나"를 재는 자이지,
"오른다"는 예측이 아니다. 순위가 높다고 사는 규칙이 돈을 벌었는지는 `backtest.py`로
따로 검증해야 한다.

가중치와 임계값은 전부 **관례적 출발점**이다. 국내 시장에서 널리 쓰이는 관점을 숫자로
옮긴 것일 뿐, 이 값들이 최적이라는 근거는 이 리포에 없다. 상수 이름에 `DEFAULT_`를 붙인
것은 전부 그런 값이다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

# 주도섹터로 볼 상위 몇 개까지인가. 관례적 값 — 코스피 업종 분류가 20여 개라
# 상위 3개 정도를 "오늘의 주도"로 보는 관행을 따랐다.
DEFAULT_TOP_N = 3

# 대장주 점수 가중치. 거래대금을 가장 크게 두는 이유는, 상승률은 시가총액이 작을수록
# 쉽게 커지지만 거래대금은 실제로 들어온 돈의 크기라서 작은 종목이 흉내내기 어렵기 때문이다.
# 체결강도는 매수 체결이 매도 체결보다 많았는지를 보는 보조 지표다.
DEFAULT_LEADER_WEIGHTS = {"value": 0.5, "change": 0.3, "power": 0.2}

# 1등 거래대금이 2등의 몇 배 이상이면 "대장이 정해졌다"고 볼 것인가. 관례적 값.
DEFAULT_LEADER_GAP = 1.5

# 최근 주도 빈도 분류 기준 (관례적 값).
PERSISTENT_FREQUENCY = 0.40   # 조회 기간의 40% 이상 상위권 → 지속 주도
ROTATING_FREQUENCY = 0.20     # 20% 이상 → 순환 주도


# ---------------------------------------------------------------------------
# 공통: 순위 매기기
# ---------------------------------------------------------------------------

def _ranks(values: Sequence[Optional[float]], reverse: bool = True) -> list[Optional[int]]:
    """경쟁 순위(1, 2, 2, 4). 값이 None이면 순위도 None이다.

    None을 꼴찌로 밀어넣지 않는 이유: 자료가 없는 것과 값이 나쁜 것은 다르고, 섞으면
    "체결강도 자료가 없는 종목"이 "힘이 없는 종목"으로 둔갑한다.
    """
    known = [(i, v) for i, v in enumerate(values) if v is not None]
    known.sort(key=lambda t: t[1], reverse=reverse)
    out: list[Optional[int]] = [None] * len(values)
    prev_val: Optional[float] = None
    prev_rank = 0
    for pos, (i, v) in enumerate(known, start=1):
        if prev_val is not None and v == prev_val:
            out[i] = prev_rank
        else:
            out[i] = pos
            prev_rank = pos
            prev_val = v
    return out


def _rank_score(rank: Optional[int], n: int) -> Optional[float]:
    """순위를 0~100 점수로. 1등이 100, 꼴찌가 0. 표본이 1개면 100."""
    if rank is None or n <= 0:
        return None
    if n == 1:
        return 100.0
    return 100.0 * (n - rank) / (n - 1)


# ---------------------------------------------------------------------------
# 1. 주도섹터
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SectorScore:
    code: str
    name: str
    change_pct: float
    value: float                      # 거래대금
    value_share: Optional[float]      # 전체 거래대금 대비 비중 (%)
    change_rank: Optional[int]
    value_rank: Optional[int]
    score: float                      # 0~100, 클수록 앞
    leading: bool                     # 등락률·거래대금 둘 다 상위 top_n
    note: str


def rank_sectors(
    sectors: Sequence[dict[str, Any]],
    *,
    top_n: int = DEFAULT_TOP_N,
    change_weight: float = 0.5,
) -> list[SectorScore]:
    """업종 목록을 주도력 순으로 정렬한다.

    입력은 `kis_kr.sectors_from_category_price()` 출력 (또는 같은 키를 가진 dict 목록):
    `code`, `name`, `change_pct`, `value`. `value_share`가 없으면 전체 합으로 계산한다.

    판정 규칙이 이 함수의 핵심이다: **등락률 상위이면서 동시에 거래대금 상위**여야
    `leading=True`다. 둘 중 하나만이면 note에 그 사실이 적힌다.

    - 올랐는데 거래대금이 없다 → 주도가 아니라 몇 종목의 반등. 대장주를 뽑아도
      다음 날 거래가 안 붙어 못 판다.
    - 거래대금은 큰데 안 올랐다 → 매물이 나오는 중일 수 있다. 주도의 끝물에서 자주 나온다.
    """
    if not 0.0 <= change_weight <= 1.0:
        raise ValueError(f"change_weight는 0~1이어야 합니다 (받은 값: {change_weight})")
    if top_n < 1:
        raise ValueError("top_n은 1 이상이어야 합니다")
    if not sectors:
        return []

    changes = [float(s.get("change_pct") or 0.0) for s in sectors]
    values = [float(s.get("value") or 0.0) for s in sectors]
    total_value = sum(values)

    shares: list[Optional[float]] = []
    for s, v in zip(sectors, values):
        given = s.get("value_share")
        if given is not None:
            shares.append(float(given))
        elif total_value > 0:
            shares.append(v / total_value * 100)
        else:
            shares.append(None)

    n = len(sectors)
    change_ranks = _ranks(changes)
    value_ranks = _ranks(values)

    out: list[SectorScore] = []
    for i, s in enumerate(sectors):
        cs = _rank_score(change_ranks[i], n) or 0.0
        vs = _rank_score(value_ranks[i], n) or 0.0
        score = change_weight * cs + (1 - change_weight) * vs

        up = change_ranks[i] is not None and change_ranks[i] <= top_n
        rich = value_ranks[i] is not None and value_ranks[i] <= top_n
        if up and rich:
            note = f"등락률 {change_ranks[i]}위 · 거래대금 {value_ranks[i]}위 — 돈이 몰리며 올랐다"
        elif up:
            note = (f"등락률 {change_ranks[i]}위지만 거래대금은 {value_ranks[i]}위 — "
                    "돈이 안 붙은 상승이다. 대장주를 사도 다음 날 거래가 없을 수 있다")
        elif rich:
            note = (f"거래대금 {value_ranks[i]}위인데 등락률은 {change_ranks[i]}위 — "
                    "거래는 터지는데 못 올랐다. 매물 소화 중이거나 주도의 끝물일 수 있다")
        else:
            note = f"등락률 {change_ranks[i]}위 · 거래대금 {value_ranks[i]}위 — 주도권 없음"

        out.append(SectorScore(
            code=str(s.get("code", "")),
            name=str(s.get("name", "")),
            change_pct=changes[i],
            value=values[i],
            value_share=shares[i],
            change_rank=change_ranks[i],
            value_rank=value_ranks[i],
            score=score,
            leading=up and rich,
            note=note,
        ))

    out.sort(key=lambda r: (-r.score, r.code))
    return out


# ---------------------------------------------------------------------------
# 2. 최근 주도 빈도
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class LeadershipRecord:
    code: str
    name: str
    days_leading: int          # 상위권에 든 날 수
    total_days: int
    frequency: float           # days_leading / total_days
    streak: int                # 최근 연속 상위권 일수 (마지막 날부터)
    last_date: Optional[str]   # 마지막으로 상위권에 든 날
    avg_rank: Optional[float]  # 상위권에 든 날들의 평균 순위
    pattern: str               # "지속 주도" | "순환 주도" | "일회성" | "주도 이력 없음"


def leadership_history(
    days: Sequence[tuple[str, Sequence[dict[str, Any]]]],
    *,
    top_n: int = DEFAULT_TOP_N,
    change_weight: float = 0.5,
) -> list[LeadershipRecord]:
    """날짜별 업종 시세에서 "최근에 자주 주도한 섹터"를 뽑는다.

    `days`는 `[(날짜, 업종목록), ...]`이고 날짜 오름차순이어야 한다. 업종목록은
    `rank_sectors()`와 같은 형식이다. 하루치를 여러 번 조회해 모아야 하는 자료라
    (KIS는 업종 시세를 과거 일자로 한 번에 주지 않는다) 사용자가 날짜별로 쌓아서 넘긴다.

    "상위권"은 `rank_sectors()`의 정렬 기준 상위 `top_n`이다 — 등락률만이 아니라 거래대금이
    섞인 점수 기준이라, 뉴스 한 줄에 잠깐 뜬 업종이 상위로 잡히는 일이 줄어든다.

    `pattern`은 빈도로 나눈 분류다. 기준값(40%/20%)은 관례적 출발점이지 검증된 값이 아니다.
    """
    if not days:
        return []
    dates = [d for d, _ in days]
    if dates != sorted(dates):
        raise ValueError("days는 날짜 오름차순이어야 합니다 (정렬이 어긋나면 streak가 무의미해집니다)")

    total = len(days)
    hits: dict[str, list[tuple[str, int]]] = {}   # code -> [(date, rank), ...]
    names: dict[str, str] = {}

    for date, sectors in days:
        scored = rank_sectors(sectors, top_n=top_n, change_weight=change_weight)
        for rank, row in enumerate(scored[:top_n], start=1):
            hits.setdefault(row.code, []).append((date, rank))
            names.setdefault(row.code, row.name)
        for row in scored:
            names.setdefault(row.code, row.name)

    out: list[LeadershipRecord] = []
    for code, entries in hits.items():
        hit_dates = {d for d, _ in entries}
        streak = 0
        for date in reversed(dates):
            if date in hit_dates:
                streak += 1
            else:
                break
        n_hit = len(entries)
        freq = n_hit / total
        if freq >= PERSISTENT_FREQUENCY:
            pattern = "지속 주도"
        elif freq >= ROTATING_FREQUENCY:
            pattern = "순환 주도"
        else:
            pattern = "일회성"

        out.append(LeadershipRecord(
            code=code,
            name=names.get(code, ""),
            days_leading=n_hit,
            total_days=total,
            frequency=freq,
            streak=streak,
            last_date=max(hit_dates),
            avg_rank=sum(r for _, r in entries) / n_hit,
            pattern=pattern,
        ))

    out.sort(key=lambda r: (-r.frequency, -r.streak, r.code))
    return out


# ---------------------------------------------------------------------------
# 3. 대장주
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class LeaderScore:
    code: str
    name: str
    value: Optional[float]           # 거래대금
    change_pct: Optional[float]
    volume_power: Optional[float]    # 체결강도
    market_cap: Optional[float]      # 원 단위
    turnover_pct: Optional[float]    # 거래대금 / 시가총액 × 100
    value_rank: Optional[int]
    change_rank: Optional[int]
    power_rank: Optional[int]
    score: float
    note: str


@dataclass
class LeaderBoard:
    rows: list[LeaderScore] = field(default_factory=list)
    components: list[str] = field(default_factory=list)   # 실제로 점수에 쓴 항목
    notes: list[str] = field(default_factory=list)

    @property
    def leader(self) -> Optional[LeaderScore]:
        return self.rows[0] if self.rows else None

    @property
    def value_leader(self) -> Optional[LeaderScore]:
        rows = [r for r in self.rows if r.value_rank == 1]
        return rows[0] if rows else None

    @property
    def change_leader(self) -> Optional[LeaderScore]:
        rows = [r for r in self.rows if r.change_rank == 1]
        return rows[0] if rows else None

    @property
    def contested(self) -> bool:
        """거래대금 1등과 등락률 1등이 다른 종목인가 — 대장이 안 정해진 상태."""
        v, c = self.value_leader, self.change_leader
        return bool(v and c and v.code != c.code)

    @property
    def value_gap(self) -> Optional[float]:
        """1등 거래대금이 2등의 몇 배인가. 종목이 하나뿐이면 None."""
        vals = sorted((r.value for r in self.rows if r.value), reverse=True)
        if len(vals) < 2 or vals[1] <= 0:
            return None
        return vals[0] / vals[1]


def rank_leaders(
    stocks: Sequence[dict[str, Any]],
    *,
    weights: Optional[dict[str, float]] = None,
    gap_threshold: float = DEFAULT_LEADER_GAP,
) -> LeaderBoard:
    """같은 섹터 안의 종목들을 대장주 순으로 정렬한다.

    입력은 `kis_kr.stocks_from_rank()` / `merge_stock_rows()` 출력: `code`, `name`,
    `value`(거래대금), `change_pct`, `volume_power`(체결강도), `market_cap`(원, 선택).

    **체결강도가 한 종목이라도 없으면 그 항목을 전원에서 뺀다.** 일부만 자료가 있으면
    점수가 서로 다른 잣대로 매겨져 비교 자체가 성립하지 않기 때문이다. 뺀 사실은
    `notes`와 `components`에 남는다 — 조용히 0으로 채우지 않는다.

    `market_cap`을 주면 `turnover_pct`(거래대금/시가총액)를 같이 계산한다. 시가총액 대비
    거래대금은 같은 섹터 안에서도 크기가 다른 종목들을 나란히 볼 수 있게 해준다.
    """
    w = dict(weights or DEFAULT_LEADER_WEIGHTS)
    if not stocks:
        return LeaderBoard(notes=["종목 목록이 비어 있다."])

    values = [s.get("value") for s in stocks]
    changes = [s.get("change_pct") for s in stocks]
    powers = [s.get("volume_power") for s in stocks]

    notes: list[str] = []
    use_power = all(p is not None for p in powers)
    if not use_power:
        missing = sum(1 for p in powers if p is None)
        notes.append(
            f"체결강도 자료가 없는 종목이 {missing}개 있어 체결강도를 점수에서 뺐다 "
            "(일부만 반영하면 종목마다 잣대가 달라진다). "
            "체결강도는 순위분석 > 체결강도 상위(volume-power)에서 받을 수 있다."
        )
        w.pop("power", None)
    if all(v is None for v in values):
        notes.append("거래대금 자료가 전혀 없다 — 대장주 판정의 핵심 축이 빠졌다.")
    total_w = sum(w.values())
    if total_w <= 0:
        raise ValueError("가중치 합이 0입니다")

    n = len(stocks)
    vr, cr, pr = _ranks(values), _ranks(changes), _ranks(powers)

    rows: list[LeaderScore] = []
    for i, s in enumerate(stocks):
        parts: list[tuple[float, float]] = []
        for key, rank in (("value", vr[i]), ("change", cr[i]), ("power", pr[i])):
            if key in w and rank is not None:
                sc = _rank_score(rank, n)
                if sc is not None:
                    parts.append((w[key], sc))
        score = sum(weight * sc for weight, sc in parts) / total_w if parts else 0.0

        cap = s.get("market_cap")
        val = values[i]
        turnover = (val / cap * 100) if (cap and val and cap > 0) else None

        bits = []
        if vr[i]:
            bits.append(f"거래대금 {vr[i]}위")
        if cr[i]:
            bits.append(f"등락률 {cr[i]}위")
        if use_power and pr[i]:
            bits.append(f"체결강도 {pr[i]}위")
        if turnover is not None:
            bits.append(f"시총 대비 거래대금 {turnover:.1f}%")

        rows.append(LeaderScore(
            code=str(s.get("code", "")),
            name=str(s.get("name", "")),
            value=val,
            change_pct=changes[i],
            volume_power=powers[i],
            market_cap=cap,
            turnover_pct=turnover,
            value_rank=vr[i],
            change_rank=cr[i],
            power_rank=pr[i],
            score=score,
            note=" · ".join(bits),
        ))

    rows.sort(key=lambda r: (-r.score, r.code))
    board = LeaderBoard(rows=rows, components=sorted(w.keys()), notes=notes)

    gap = board.value_gap
    if gap is not None and gap < gap_threshold:
        board.notes.append(
            f"1등 거래대금이 2등의 {gap:.2f}배로 {gap_threshold:.1f}배에 못 미친다 — "
            "대장이 아직 안 정해졌다. 이런 날은 둘 다 안 사거나, 다음 날 거래대금이 "
            "한쪽으로 쏠리는 것을 보고 정하는 편이 낫다."
        )
    if board.contested:
        board.notes.append(
            f"거래대금 1등({board.value_leader.name or board.value_leader.code})과 "
            f"등락률 1등({board.change_leader.name or board.change_leader.code})이 다르다. "
            "상승률만 큰 쪽은 시가총액이 작아서일 수 있으니 거래대금을 먼저 본다."
        )
    return board


# ---------------------------------------------------------------------------
# 출력
# ---------------------------------------------------------------------------

def _fmt_won(v: Optional[float]) -> str:
    """원 단위 금액을 억/조로 줄여 쓴다. 단위를 모르는 값(None)은 —."""
    if v is None:
        return "—"
    if abs(v) >= 1e12:
        return f"{v / 1e12:,.2f}조"
    if abs(v) >= 1e8:
        return f"{v / 1e8:,.0f}억"
    return f"{v:,.0f}"


def format_sectors(scores: Sequence[SectorScore], limit: int = 10) -> str:
    lines = ["=" * 72, "주도섹터 순위 (등락률 + 거래대금 종합)", "=" * 72]
    if not scores:
        return "\n".join(lines + ["자료 없음"])
    for i, s in enumerate(scores[:limit], start=1):
        mark = "★" if s.leading else " "
        share = f"{s.value_share:.1f}%" if s.value_share is not None else "—"
        lines.append(
            f"{mark}{i:2d}. {s.name or s.code:<14} {s.change_pct:+6.2f}%  "
            f"거래대금 {_fmt_won(s.value):>9} (비중 {share:>6})  점수 {s.score:5.1f}"
        )
        lines.append(f"      {s.note}")
    lines.append("")
    lines.append("★ = 등락률·거래대금 둘 다 상위권. 이것만 주도섹터로 본다.")
    lines.append("=" * 72)
    return "\n".join(lines)


def format_leadership(records: Sequence[LeadershipRecord], limit: int = 10) -> str:
    lines = ["=" * 72, "최근 주도 빈도 (상위권에 든 날 수)", "=" * 72]
    if not records:
        return "\n".join(lines + ["자료 없음"])
    total = records[0].total_days
    lines.append(f"조회 기간: {total}일")
    for r in records[:limit]:
        lines.append(
            f"  {r.name or r.code:<14} {r.days_leading:2d}/{total}일 "
            f"({r.frequency:5.0%})  최근 연속 {r.streak}일  평균 {r.avg_rank:.1f}위  "
            f"마지막 {r.last_date}  → {r.pattern}"
        )
    lines.append("")
    lines.append("지속 주도 = 기간의 40% 이상 / 순환 주도 = 20% 이상 (관례적 기준, 검증값 아님)")
    lines.append("'일회성'인데 오늘 1위면 뉴스 하루짜리일 수 있다 — 다음 날 거래대금을 확인할 것.")
    lines.append("=" * 72)
    return "\n".join(lines)


def format_leaderboard(board: LeaderBoard, limit: int = 10) -> str:
    lines = ["=" * 72, "대장주 서열", "=" * 72]
    if not board.rows:
        return "\n".join(lines + ["자료 없음"] + board.notes)
    lines.append("점수 항목: " + ", ".join(board.components))
    for i, r in enumerate(board.rows[:limit], start=1):
        chg = f"{r.change_pct:+6.2f}%" if r.change_pct is not None else "    —"
        pw = f"{r.volume_power:6.1f}" if r.volume_power is not None else "     —"
        lines.append(
            f" {i:2d}. {r.name or r.code:<14} {chg}  거래대금 {_fmt_won(r.value):>9}  "
            f"체결강도 {pw}  점수 {r.score:5.1f}"
        )
        if r.note:
            lines.append(f"      {r.note}")
    gap = board.value_gap
    if gap is not None:
        lines.append("")
        lines.append(f"1등 거래대금 / 2등 거래대금 = {gap:.2f}배")
    if board.notes:
        lines.append("")
        for note in board.notes:
            lines.append(f"※ {note}")
    lines.append("=" * 72)
    return "\n".join(lines)
