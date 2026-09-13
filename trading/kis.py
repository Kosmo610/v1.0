"""한국투자증권(KIS) OpenAPI 응답 → `trading` 자료구조 어댑터.

이 모듈도 네트워크를 타지 않는다. KIS MCP 서버나 사용자 스크립트가 받아온 dict/list를
받아 변환만 한다.

두 시장을 다룬다:
- **해외주식·해외옵션** — 아래 함정 두 가지를 반드시 읽을 것
- **국내주식 일봉** — `bars_from_domestic_daily()` / `check_domestic_bars()`
  (파일 아래쪽 "국내주식 일봉" 절)

KIS를 쓸 때 반드시 알아야 할 두 가지 (둘 다 조용히 틀린 값을 만든다):

1. **해외옵션 시세는 소수점이 적용되지 않은 정수로 온다.** 종목마스터파일의 `sCalcDesz`
   (계산 소수점)를 곱해야 실제 가격이 된다. 예: 계산소수점 -2인 종목에서 7525를 받으면
   실제로는 75.25다. 이걸 빠뜨리면 가격이 100배로 들어가고, 거기서 역산한 IV와 그릭스는
   전부 무의미해진다. 그런데 숫자 자체는 정상적으로 출력되므로 눈으로는 안 잡힌다.

2. **KIS 해외옵션 시세에는 미결제약정(open interest)이 없다.** 응답 필드는 시가/고가/저가/
   현재가/거래량/호가/호가잔량뿐이다. `tot_ask_qntt`(총매도잔량)는 호가 잔량이지 미결제약정이
   아니다. 따라서 맥스페인·감마노출(GEX)·미결제약정 기반 풋콜비율은 **KIS 데이터로 계산할 수
   없다.** `enrich_kis_chain()`이 기본 유동성 필터(`min_oi=10`)를 우회하는 이유이기도 하다 —
   그냥 `enrich_chain()`에 넣으면 OI가 0이라 모든 계약이 걸러진다.

검증한 응답 필드 (koreainvestment/open-trading-api @ b093e42):
- 해외옵션 현재가 `opt_price`: open_price, high_price, low_price, last_price, vol,
  bid_price, ask_price, bid_qntt, ask_qntt, expr_date, remn_cnt, sttl_price
- 해외주식 기간별시세 `dailyprice`: xymd, open, high, low, clos, tvol, zdiv
- 해외주식옵션 마스터 `fostkcode.mst`: sSymbol(C/P), sStkPrc(행사가), sUndrAsset(티커),
  sCalcDesz(계산 소수점), sClasCd(품목구분: 2=주식옵션 월물, 5=주식옵션 주물)
"""

from __future__ import annotations

from typing import Any, Iterable, Optional, Sequence

from .chains import Contract, Enriched, enrich_chain
from .options import OptionType

# KIS 해외옵션은 미결제약정을 제공하지 않는다. 이 상수에 의존하는 지표는 쓸 수 없다.
OI_UNAVAILABLE_METRICS = ("max_pain", "gamma_exposure", "put_call_ratio(oi_ratio)")

# 종목마스터 다운로드 URL. 공식 저장소의 다른 마스터(ffcode.mst)가 쓰는 패턴에서
# 유추한 것이라 **검증되지 않았다.** 404가 나면 KIS 포럼 > FAQ > 종목정보 다운로드(해외)
# > 해외주식옵션 에서 직접 받아야 한다.
FOSTKCODE_MASTER_URL = "https://new.real.download.dws.co.kr/common/master/fostkcode.mst.zip"

# fostkcode.mst 레이아웃 (해외주식옵션정보.h 기준).
# 앞부분은 시작 오프셋으로, 종목한글명 뒤부터는 **끝에서부터의 음수 오프셋**으로 자른다.
# cp949에서 한글 한 글자가 2바이트라 파이썬 문자열 길이가 헤더의 바이트 폭과 어긋나기
# 때문이다. 공식 파서(overseas_future_code.py)도 같은 방식을 쓴다.
_TAIL_LEN = 212  # 거래소코드부터 근월물여부까지의 합계


def _slice_master_line(row: str) -> dict[str, str]:
    """fostkcode.mst 한 줄을 필드로 자른다."""
    return {
        "srs_cd": row[0:32].strip(),           # 종목코드 (UNIQ-KEY)
        "series_kr_nm": row[82:-_TAIL_LEN].strip(),  # 종목한글명 (가변 길이)
        "exch_cd": row[-212:-202].strip(),     # 거래소코드
        "mrkt_cd": row[-202:-192].strip(),     # 품목코드
        "clas_cd": row[-192:-189].strip(),     # 품목종류 2=주식옵션(M) 5=주식옵션(W)
        "disp_desz": row[-189:-184].strip(),   # 출력 소수점
        "calc_desz": row[-184:-179].strip(),   # 계산 소수점  ★ 가격 스케일링에 필수
        "tick_sz": row[-179:-165].strip(),
        "tick_val": row[-165:-151].strip(),
        "ctrt_sz": row[-151:-141].strip(),     # 계약크기
        "disp_digit": row[-141:-137].strip(),
        "multiplier": row[-137:-127].strip(),
        "symbol": row[-127:-126].strip(),      # C / P            ★ 콜풋 구분
        "stk_prc": row[-126:-106].strip(),     # Strike Price     ★ 행사가
        "undr_instr": row[-106:-96].strip(),   # 거래소 NAS/NYS/AMS
        "undr_asset": row[-96:-64].strip(),    # Ticker (AAPL, TSLA) ★ 기초자산
        "refr_asset": row[-64:-32].strip(),
        "inc_tick_prc": row[-32:-13].strip(),
        "inc_tick_sz": row[-13:-8].strip(),
        "year_mon": row[-8:-2].strip(),        # 년월
        "atm_flg": row[-2:-1].strip(),         # A:ATM I:ITM O:OTM
        "near_flg": row[-1:].strip(),          # 0:원월물 1:근월물
    }


def parse_fostkcode_master(
    lines: Iterable[str], underlying: Optional[str] = None
) -> dict[str, dict[str, Any]]:
    """`fostkcode.mst`(해외주식옵션 종목마스터)를 `chain_from_kis()`용 dict로 파싱한다.

    파일은 cp949 인코딩이므로 이렇게 연다:

        with open("fostkcode.mst", encoding="cp949") as f:
            master = parse_fostkcode_master(f, underlying="AAPL")

    `underlying`을 주면 해당 티커의 계약만 남긴다. 마스터에는 전 종목이 들어 있어
    필터 없이 쓰면 수만 건이 된다.

    **주의: 이 파서는 실제 마스터 파일로 검증하지 못했다.** 레이아웃은 공식 저장소의
    `해외주식옵션정보.h` 헤더에서, 자르는 방식은 공식 파서 `overseas_future_code.py`의
    관례에서 가져왔다. 처음 돌릴 때 반드시 `validate_master()`로 확인하고, 몇 건을 눈으로
    대조해 보라 (행사가와 티커가 말이 되는지).
    """
    master: dict[str, dict[str, Any]] = {}
    for raw in lines:
        row = raw.rstrip("\n").rstrip("\r")
        if len(row) <= 82 + _TAIL_LEN:
            continue  # 길이가 모자라면 레이아웃이 안 맞는 줄이다

        f = _slice_master_line(row)
        if underlying is not None and f["undr_asset"].upper() != underlying.upper():
            continue

        strike = _to_float(f["stk_prc"])
        calc_desz = _to_float(f["calc_desz"])
        sym = f["symbol"].upper()
        if strike is None or strike <= 0 or sym not in ("C", "P"):
            continue  # 파싱이 어긋난 줄은 조용히 버리되, validate_master()가 비율을 알려준다

        master[f["srs_cd"]] = {
            "strike": strike,
            "option_type": "call" if sym == "C" else "put",
            "calc_desz": int(calc_desz) if calc_desz is not None else 0,
            "underlying": f["undr_asset"],
            "exchange": f["undr_instr"],
            "year_mon": f["year_mon"],
            "class_code": f["clas_cd"],
            "name": f["series_kr_nm"],
        }
    return master


def validate_master(
    master: dict[str, dict[str, Any]], spot: Optional[float] = None
) -> list[str]:
    """파싱 결과가 그럴듯한지 검사한다. 파서가 어긋났을 때를 잡기 위한 안전망이다.

    오프셋이 밀리면 행사가 자리에서 엉뚱한 숫자를 읽어오는데, 그래도 float 변환은
    성공하므로 값만 봐서는 알기 어렵다. 그래서 분포로 판단한다.
    """
    problems: list[str] = []
    if not master:
        return ["파싱된 종목이 없습니다. 인코딩(cp949)과 파일이 맞는지 확인하세요."]

    strikes = [m["strike"] for m in master.values()]
    calls = sum(1 for m in master.values() if m["option_type"] == "call")
    puts = len(master) - calls

    if calls == 0 or puts == 0:
        problems.append(
            f"콜 {calls}건 / 풋 {puts}건 — 한쪽이 0입니다. symbol 필드 오프셋이 어긋났을 수 있습니다."
        )

    tickers = {m["underlying"] for m in master.values()}
    if any(not t.replace(".", "").isalnum() for t in tickers if t):
        problems.append(
            f"기초자산 티커에 이상한 값이 섞여 있습니다: {sorted(tickers)[:5]}. "
            "undr_asset 오프셋을 확인하세요."
        )

    if spot is not None and spot > 0:
        near = [k for k in strikes if 0.5 * spot <= k <= 2.0 * spot]
        if not near:
            problems.append(
                f"현재가({spot:.2f}) 부근에 행사가가 하나도 없습니다 "
                f"(행사가 범위: {min(strikes):.2f}~{max(strikes):.2f}). "
                "stk_prc 오프셋이 어긋났거나 계산 소수점 적용이 필요한 값일 수 있습니다."
            )

    return problems


def apply_calc_decimal(raw: Any, calc_desz: int) -> Optional[float]:
    """종목마스터의 `sCalcDesz`(계산 소수점)를 적용해 실제 가격으로 되돌린다.

    KIS 문서 예시 그대로: 계산소수점 -2인 종목에서 7525를 받으면 75.25,
    계산소수점 -4인 종목에서 54.0을 받으면 0.0054다. 즉 `raw * 10**calc_desz`.

    `calc_desz=0`이면 그대로 통과한다. 마스터파일을 아직 못 받았을 때의 기본값이지만,
    **실제 옵션 종목에서 0을 그대로 쓰면 거의 항상 틀린다.**
    """
    v = _to_float(raw)
    return None if v is None else v * (10.0 ** calc_desz)


def contract_from_kis(
    quote: dict[str, Any],
    *,
    strike: float,
    option_type: OptionType,
    calc_desz: int = 0,
    expiry: Optional[str] = None,
    days_to_expiry: Optional[float] = None,
) -> Contract:
    """`opt_price` 응답 한 건을 `Contract`로 변환한다.

    행사가와 콜/풋 구분은 시세 응답에 없다 — 종목마스터파일(`fostkcode.mst`)에서 와야 하므로
    호출자가 인자로 넘긴다. 만기(`expr_date`)와 잔존일수(`remn_cnt`)는 응답에 있으므로
    인자를 생략하면 응답에서 읽는다.

    `open_interest`는 항상 0이다. KIS가 주지 않는다 (모듈 docstring 참고).
    """
    if option_type not in ("call", "put"):
        raise ValueError(f"option_type은 'call' 또는 'put'이어야 합니다 (받은 값: {option_type!r})")
    if strike <= 0:
        raise ValueError(f"행사가는 양수여야 합니다 (받은 값: {strike})")

    dte = days_to_expiry if days_to_expiry is not None else _to_float(quote.get("remn_cnt"))
    if dte is None:
        raise ValueError("잔존일수를 알 수 없습니다 (remn_cnt 없음, days_to_expiry 미지정)")

    return Contract(
        strike=strike,
        option_type=option_type,
        days_to_expiry=float(dte),
        expiry=str(expiry if expiry is not None else quote.get("expr_date", "")),
        bid=apply_calc_decimal(quote.get("bid_price"), calc_desz),
        ask=apply_calc_decimal(quote.get("ask_price"), calc_desz),
        last=apply_calc_decimal(quote.get("last_price"), calc_desz),
        volume=int(_to_float(quote.get("vol")) or 0),
        open_interest=0,  # KIS 미제공
    )


def chain_from_kis(
    quotes: Iterable[dict[str, Any]],
    master: dict[str, dict[str, Any]],
) -> list[Contract]:
    """여러 종목의 시세를 체인으로 묶는다.

    `master`는 종목코드 → 마스터정보 dict다. 각 항목에 `strike`, `option_type`,
    `calc_desz`가 있어야 한다. `fostkcode.mst`를 파싱해 만든 것을 넘기면 된다.
    마스터에 없는 종목코드는 조용히 건너뛰지 않고 `KeyError`를 낸다 — 행사가를 모르면
    그 계약은 분석에 넣을 수 없고, 빠뜨린 채 진행하면 스큐가 왜곡된다.
    """
    out: list[Contract] = []
    for q in quotes:
        code = str(q.get("srs_cd") or q.get("SRS_CD") or "")
        if code not in master:
            raise KeyError(
                f"종목코드 {code!r}가 마스터에 없습니다. fostkcode.mst에서 행사가·콜풋 구분·"
                "계산소수점을 먼저 확보하세요."
            )
        m = master[code]
        out.append(
            contract_from_kis(
                q,
                strike=float(m["strike"]),
                option_type=m["option_type"],
                calc_desz=int(m.get("calc_desz", 0)),
                expiry=m.get("expiry"),
            )
        )
    return out


def enrich_kis_chain(
    contracts: Sequence[Contract],
    spot: float,
    r: float = 0.04,
    q: float = 0.0,
    max_spread_pct: float = 15.0,
) -> list[Enriched]:
    """KIS 체인 전용 `enrich_chain` 래퍼.

    `min_oi=0`을 강제한다. KIS는 미결제약정을 주지 않으므로 기본값(`min_oi=10`)을 쓰면
    **모든 계약이 걸러져 빈 리스트가 나온다.** 유동성 판단은 호가 스프레드로만 한다.
    """
    return enrich_chain(
        contracts,
        spot,
        r=r,
        q=q,
        liquid_only=True,
        max_spread_pct=max_spread_pct,
        min_oi=0,
    )


def bars_from_dailyprice(rows: Iterable[dict[str, Any]]) -> dict[str, list[float]]:
    """해외주식 `dailyprice` 응답을 OHLCV로 변환한다.

    KIS는 보통 최신 일자부터 내림차순으로 주므로 **날짜 오름차순으로 재정렬**한다. 이걸
    빠뜨리면 모든 지표가 시간을 거꾸로 읽어 완전히 뒤집힌 값을 낸다 — RSI는 과매수/과매도가
    반대로, MACD는 부호가 반대로 나온다.
    """
    parsed = []
    for row in rows:
        date = str(row.get("xymd", ""))
        o, h, l, c = (
            _to_float(row.get("open")),
            _to_float(row.get("high")),
            _to_float(row.get("low")),
            _to_float(row.get("clos")),
        )
        if None in (o, h, l, c):
            continue  # 휴장일 등 빈 행
        parsed.append((date, o, h, l, c, _to_float(row.get("tvol")) or 0.0))

    parsed.sort(key=lambda t: t[0])
    return {
        "date": [t[0] for t in parsed],
        "open": [t[1] for t in parsed],
        "high": [t[2] for t in parsed],
        "low": [t[3] for t in parsed],
        "close": [t[4] for t in parsed],
        "volume": [t[5] for t in parsed],
    }


# 미국주식에는 하루 가격제한폭이 없다. 그래서 국내용 30% 검사를 그대로 쓸 수 없고,
# 분할·역분할로 생긴 가짜 급등락은 "흔한 분할 비율에 가까운가"로 걸러야 한다.
# 실제 사례: KORU(Direxion Daily MSCI South Korea Bull 3X)는 2025-02-07 종가 뒤
# 1대 10 역분할을 했다. 수정 전 자료를 그대로 쓰면 그날 +900% 봉이 생기고, 그 자리에서
# 숏이 전부 청산된 것처럼 계산된다.
_COMMON_SPLIT_RATIOS = (2, 3, 4, 5, 6, 7, 8, 10, 15, 20)

# 분할 비율로 인정할 오차. 배당락 등으로 정확히 정수배가 아닐 수 있다.
_SPLIT_TOLERANCE = 0.03

# 이 이상 움직인 날은 사람이 한 번 봐야 한다. 3배 ETF는 기초지수가 13%만 빠져도 40%가
# 날아가므로 "이상값"이 아니라 "실제로 있었던 날"일 수 있다.
_US_BIG_MOVE = 0.40

# 이 배수를 넘으면 분할 말고는 설명이 안 된다. 3배 ETF조차 하루에 5배가 되려면 기초지수가
# 130% 넘게 올라야 하기 때문이다. 반대로 1/5 이하도 마찬가지다.
_SPLIT_ONLY_RATIO = 5.0


def check_us_bars(bars: dict[str, list], min_bars: int = 250) -> list[str]:
    """미국주식 일봉이 검증에 쓸 만한 상태인지 확인한다. `check_domestic_bars()`의 미국판.

    국내판과 다른 점은 두 가지다:

    1. **가격제한폭 검사를 하지 않는다.** 미국에는 하루 제한폭이 없어서, 30% 넘는 변동이
       곧 자료 오류를 뜻하지 않는다. 특히 3배 레버리지 ETF는 정상적으로도 그만큼 움직인다.
    2. **대신 분할·역분할을 따로 잡는다.** 하루 변동이 흔한 분할 비율(2·3·10배 등)에
       가까우면 수정주가가 아닐 가능성을 경고한다.

    빈 리스트가 나와야 정상이다. 경고가 있어도 계산은 진행되므로, 판단은 읽는 사람이 한다.
    """
    out: list[str] = []
    closes = bars.get("close") or []
    dates = bars.get("date") or []
    highs, lows, opens = bars.get("high") or [], bars.get("low") or [], bars.get("open") or []
    volumes = bars.get("volume") or []
    n = len(closes)

    if n == 0:
        return ["일봉이 0건이다. 응답이 비었거나 필드명이 다르다."]
    if n < min_bars:
        out.append(
            f"일봉이 {n}건으로 {min_bars}건 미만이다. 200일 평균 계산에 앞부분이 다 쓰여서 "
            "신호가 나올 구간이 거의 남지 않는다. 날짜 구간을 나눠 더 받을 것."
        )
    if len(set(dates)) != len(dates):
        out.append("같은 날짜가 두 번 이상 들어 있다. 페이지를 합칠 때 중복 제거가 안 됐다.")
    if dates != sorted(dates):
        out.append("날짜가 오름차순이 아니다. 이대로 계산하면 모든 지표가 시간을 거꾸로 읽는다.")

    # 하루 변동이 큰 날은 "분할이냐 실제 급등락이냐"를 종가만으로는 가를 수 없다.
    # -50%와 1대2 분할은 자료상 완전히 같은 모습이다. 그래서 **판정하지 않고 표시만 한다** —
    # 어느 쪽인지는 사람이 분할 공시로 확인해야 한다.
    suspects, split_only = [], []
    for i in range(1, n):
        if closes[i - 1] <= 0:
            continue
        ratio = closes[i] / closes[i - 1]
        if abs(ratio - 1) <= _US_BIG_MOVE:
            continue
        near_split = any(
            abs(ratio - r) <= r * _SPLIT_TOLERANCE
            or abs(ratio - 1 / r) <= (1 / r) * _SPLIT_TOLERANCE
            for r in _COMMON_SPLIT_RATIOS
        )
        label = f"{dates[i]}({(ratio - 1) * 100:+.0f}%"
        label += ", 분할 비율에 가까움)" if near_split else ")"
        suspects.append(label)
        if ratio >= _SPLIT_ONLY_RATIO or ratio <= 1 / _SPLIT_ONLY_RATIO:
            split_only.append(f"{dates[i]}({ratio:.2f}배)")

    if suspects:
        out.append(
            f"하루 {_US_BIG_MOVE:.0%}를 넘는 변동이 {len(suspects)}일 있다 "
            f"(예: {', '.join(suspects[:3])}). 미국에는 가격제한폭이 없고 3배 ETF는 "
            "정상적으로도 이만큼 움직이므로, 이것만으로는 분할인지 실제 급등락인지 가를 수 "
            "없다. 분할 공시로 확인할 것 — 수정 전 자료면 그날 가짜 급등락이 생기고 그 "
            "자리에서 손절·청산된 것처럼 계산되고, 실제 급등락이면 배수 매매에서 그날 계좌가 "
            "어떻게 됐을지를 먼저 봐야 한다."
        )
    if split_only:
        out.append(
            f"분할 말고는 설명되지 않는 변동이 {len(split_only)}일 있다 "
            f"(예: {', '.join(split_only[:3])}). 수정주가로 다시 받아야 한다."
        )

    broken = [
        dates[i]
        for i in range(n)
        if highs[i] < lows[i]
        or not (lows[i] <= closes[i] <= highs[i])
        or not (lows[i] <= opens[i] <= highs[i])
    ]
    if broken:
        out.append(
            f"고가·저가 범위가 맞지 않는 날이 {len(broken)}일 있다 "
            f"(예: {', '.join(str(d) for d in broken[:3])}). 필드가 서로 뒤바뀌었을 수 있다."
        )

    halted = [dates[i] for i in range(n) if volumes[i] <= 0]
    if halted:
        out.append(
            f"거래량이 0인 날이 {len(halted)}일 있다 (예: {', '.join(str(d) for d in halted[:3])}). "
            "거래정지 구간이면 그 기간에는 실제로 사고팔 수 없었다."
        )
    return out


def check_option_scaling(
    contracts: Sequence[Contract], spot: float
) -> list[str]:
    """소수점 스케일링이 잘못됐는지 휴리스틱으로 검사한다.

    `sCalcDesz`를 안 곱했거나 잘못 곱했을 때를 잡기 위한 안전망이다. 스케일이 틀리면
    가격이 100배·10000배로 들어가는데, 그 상태로도 계산은 정상 진행되고 IV만 조용히
    말도 안 되는 값이 된다.

    잡아내는 조건:
    - 옵션 가격이 기초자산 가격보다 크다 (콜은 절대 불가능, 풋도 행사가를 넘을 수 없다)
    - 모든 가격이 정수다 (스케일링을 아예 안 걸친 raw 값의 전형적인 모습)

    경고 문자열 리스트를 돌려준다. 비어 있으면 명백한 이상은 없다는 뜻이지, 스케일이
    맞다는 증명은 아니다.
    """
    if spot <= 0:
        raise ValueError("기초자산 가격은 양수여야 합니다")

    warnings: list[str] = []
    mids = [(c, c.mid) for c in contracts]
    priced = [(c, m) for c, m in mids if m is not None]
    if not priced:
        return ["유효한 호가가 있는 계약이 없습니다"]

    too_expensive = [c for c, m in priced if m > spot]
    if too_expensive:
        worst = max(too_expensive, key=lambda c: c.mid or 0)
        warnings.append(
            f"옵션 {len(too_expensive)}건의 가격이 기초자산({spot:.2f})보다 큽니다 "
            f"(최대 {worst.mid:.2f}, K={worst.strike}). "
            "sCalcDesz(계산 소수점) 적용을 빠뜨렸을 가능성이 높습니다."
        )

    if all(float(m).is_integer() for _, m in priced) and len(priced) >= 3:
        warnings.append(
            "모든 옵션 가격이 정수입니다. 스케일링 전 raw 값일 수 있습니다 "
            "(정상적인 옵션 호가는 보통 소수점을 갖습니다)."
        )

    return warnings


def _to_float(v: Any) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# 국내주식 일봉
#
# 검증한 응답 필드 (koreainvestment/open-trading-api @ b093e42):
# - 국내주식기간별시세 `inquire-daily-itemchartprice` output2, 그리고
#   국내주식 일자별 `inquire-daily-price` — 두 응답 모두 필드명이 같다:
#   stck_bsop_date(영업일자), stck_oprc(시가), stck_hgpr(고가), stck_lwpr(저가),
#   stck_clpr(종가), acml_vol(누적 거래량), acml_tr_pbmn(누적 거래대금)
# ---------------------------------------------------------------------------

# 국내주식 하루 가격제한폭(%). 정상 거래로는 이보다 큰 일간 변동이 나올 수 없으므로,
# 초과하면 수정주가 미적용(액면분할·병합)을 의심하는 기준으로 쓴다.
DOMESTIC_PRICE_LIMIT_PCT = 30.0

# 기간별시세는 한 번에 최대 100봉만 준다. 3년치(약 750봉)를 받으려면 날짜 구간을
# 바꿔가며 여러 번 호출하고, 그 결과를 전부 이 함수에 넘긴다(겹치는 날짜는 알아서 걸러진다).
DOMESTIC_MAX_ROWS_PER_CALL = 100

# 요청 파라미터 FID_ORG_ADJ_PRC 는 반드시 "0"(수정주가)이어야 한다. "1"(원주가)로 받으면
# 액면분할일이 가짜 급락으로 잡혀서, 그 자리에서 손절이 체결된 것처럼 계산된다.
DOMESTIC_ADJUSTED_PRICE_PARAM = "0"

_DOMESTIC_FIELDS = {
    "date": "stck_bsop_date",
    "open": "stck_oprc",
    "high": "stck_hgpr",
    "low": "stck_lwpr",
    "close": "stck_clpr",
    "volume": "acml_vol",
    "value": "acml_tr_pbmn",
}

# 업종 지수 일봉 `inquire-daily-indexchartprice` output2. 종가 자리가 "현재가(prpr)"다.
# 코스피 종합은 업종코드 "0001", 코스닥 종합은 "1001" (시장구분 "U").
# 업종코드 전체 목록은 KIS 포탈 FAQ의 업종코드 파일에서 확인한다.
_INDEX_FIELDS = {
    "date": "stck_bsop_date",
    "open": "bstp_nmix_oprc",
    "high": "bstp_nmix_hgpr",
    "low": "bstp_nmix_lwpr",
    "close": "bstp_nmix_prpr",
    "volume": "acml_vol",
    "value": "acml_tr_pbmn",
}


def bars_from_domestic_index(rows: Iterable[dict[str, Any]]) -> dict[str, list]:
    """업종 지수(코스피 0001 / 코스닥 1001) 일봉 응답을 bars로 변환한다.

    종목·지수 상대강도 계산(`backtest.attach_index()`)의 입력이다. 정렬·중복 제거·빈 행
    처리 규칙은 `bars_from_domestic_daily()`와 같다. 지수에는 가격제한폭이 없으므로
    `check_domestic_bars()`의 30% 검사는 지수 bars에 쓰지 않는다.
    """
    return _bars_from_rows(rows, _INDEX_FIELDS, "업종 지수 일봉")


def bars_from_domestic_daily(rows: Iterable[dict[str, Any]]) -> dict[str, list]:
    """국내주식 일봉 응답을 `backtest.build_panel()`이 받는 형태로 변환한다.

    해외주식용 `bars_from_dailyprice()`의 국내판이다. 하는 일은 세 가지뿐이고,
    셋 다 빠뜨리면 조용히 틀린 값을 만든다:

    1. **날짜 오름차순으로 재정렬한다.** 응답은 최신 날짜부터 내려온다. 안 뒤집으면 모든
       지표가 시간을 거꾸로 읽어 완전히 반대 신호를 낸다.
    2. **여러 번 호출한 결과를 합치고 겹치는 날짜를 제거한다.** 한 번에 100봉까지만
       주므로 3년치는 여러 번 나눠 받아야 하고, 구간 경계에서 같은 날이 중복된다.
    3. **거래대금(`value`)까지 넘긴다.** 유동성 조건에 쓰려면 거래량이 아니라 거래대금이
       필요하다 — 주가가 싼 종목은 거래량만 크고 실제로는 사고팔기 어렵다.

    받은 rows에 알아볼 수 있는 필드가 하나도 없으면 빈 결과를 돌려주지 않고
    `ValueError`를 낸다. 빈 결과를 돌려주면 "조건에 맞는 종목이 없다"와 구분되지 않는다.
    """
    return _bars_from_rows(rows, _DOMESTIC_FIELDS, "국내주식 일봉")


def _bars_from_rows(
    rows: Iterable[dict[str, Any]], fields: dict[str, str], label: str
) -> dict[str, list]:
    parsed: dict[str, tuple] = {}
    seen_keys: set[str] = set()

    for row in rows:
        seen_keys.update(row.keys())
        date = str(row.get(fields["date"], "")).strip()
        o = _to_float(row.get(fields["open"]))
        h = _to_float(row.get(fields["high"]))
        l = _to_float(row.get(fields["low"]))
        c = _to_float(row.get(fields["close"]))
        if not date or None in (o, h, l, c) or c <= 0:
            continue  # 휴장일 등 빈 행
        # 같은 날짜가 여러 페이지에 걸쳐 오면 나중 것으로 덮어쓴다(값은 동일하다).
        parsed[date] = (
            o, h, l, c,
            _to_float(row.get(fields["volume"])) or 0.0,
            _to_float(row.get(fields["value"])) or 0.0,
        )

    # 필드명 자체가 다를 때만 막는다. 필드는 맞는데 값이 비어 있는 경우(전 구간 휴장,
    # 조회 구간에 상장 전)는 정상적인 빈 결과이므로 오류가 아니다.
    # 판정 기준은 **가격 필드**다. 날짜 필드(stck_bsop_date)는 종목·지수 응답이 공유하므로
    # 그것만 보고 통과시키면 종목 응답을 지수 변환기에 넣는 실수를 못 잡는다.
    price_fields = {fields["open"], fields["high"], fields["low"], fields["close"]}
    if seen_keys and not seen_keys & price_fields:
        raise ValueError(
            f"{label}으로 해석할 수 있는 필드가 없습니다. "
            f"기대한 필드: {sorted(fields.values())} / "
            f"받은 필드: {sorted(seen_keys)}"
        )

    dates = sorted(parsed)
    return {
        "date": dates,
        "open": [parsed[d][0] for d in dates],
        "high": [parsed[d][1] for d in dates],
        "low": [parsed[d][2] for d in dates],
        "close": [parsed[d][3] for d in dates],
        "volume": [parsed[d][4] for d in dates],
        "value": [parsed[d][5] for d in dates],
    }


def check_domestic_bars(bars: dict[str, list], min_bars: int = 250) -> list[str]:
    """국내주식 일봉이 검증에 쓸 만한 상태인지 확인한다.

    `check_option_scaling()`과 같은 역할의 안전망이다. 여기서 걸리는 문제들은 그대로 두면
    계산이 정상적으로 진행되고 숫자도 그럴듯하게 나오는데 결론만 틀린다.

    빈 리스트가 나와야 정상이다.
    """
    out: list[str] = []
    closes = bars.get("close") or []
    dates = bars.get("date") or []
    highs, lows, opens = bars.get("high") or [], bars.get("low") or [], bars.get("open") or []
    volumes = bars.get("volume") or []
    n = len(closes)

    if n == 0:
        return ["일봉이 0건이다. 응답이 비었거나 필드명이 다르다."]
    if n < min_bars:
        out.append(
            f"일봉이 {n}건으로 {min_bars}건 미만이다. 200일 평균 계산에 앞부분이 다 쓰여서 "
            "신호가 나올 구간이 거의 남지 않는다. 날짜 구간을 나눠 더 받을 것."
        )

    if len(set(dates)) != len(dates):
        out.append("같은 날짜가 두 번 이상 들어 있다. 페이지를 합칠 때 중복 제거가 안 됐다.")
    if dates != sorted(dates):
        out.append("날짜가 오름차순이 아니다. 이대로 계산하면 모든 지표가 시간을 거꾸로 읽는다.")

    # 가격제한폭을 넘는 일간 변동 = 수정주가 미적용(액면분할·병합) 신호.
    limit = DOMESTIC_PRICE_LIMIT_PCT / 100
    jumps = [
        dates[i]
        for i in range(1, n)
        if closes[i - 1] > 0 and abs(closes[i] / closes[i - 1] - 1) > limit * 1.05
    ]
    if jumps:
        out.append(
            f"하루 가격제한폭({DOMESTIC_PRICE_LIMIT_PCT:.0f}%)을 넘는 변동이 "
            f"{len(jumps)}일 있다 (예: {', '.join(jumps[:3])}). "
            "요청할 때 FID_ORG_ADJ_PRC를 '0'(수정주가)으로 줬는지 확인할 것 — "
            "'1'(원주가)이면 액면분할일이 가짜 급락으로 잡혀 그 자리에서 손절된 것처럼 계산된다. "
            "신규상장 첫날이나 정리매매 종목이면 정상일 수도 있다."
        )

    broken = [
        dates[i]
        for i in range(n)
        if highs[i] < lows[i]
        or not (lows[i] <= closes[i] <= highs[i])
        or not (lows[i] <= opens[i] <= highs[i])
    ]
    if broken:
        out.append(
            f"고가·저가 범위가 맞지 않는 날이 {len(broken)}일 있다 "
            f"(예: {', '.join(broken[:3])}). 필드가 서로 뒤바뀌었을 수 있다."
        )

    halted = [dates[i] for i in range(n) if volumes[i] <= 0]
    if halted:
        out.append(
            f"거래량이 0인 날이 {len(halted)}일 있다 (예: {', '.join(halted[:3])}). "
            "거래정지 구간이면 그 기간에는 실제로 사고팔 수 없었다."
        )

    return out
