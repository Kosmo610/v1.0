"""한국투자증권(KIS) **국내 시장** 응답 → 정규화 자료 어댑터.

`kis.py`가 해외주식·해외옵션과 국내 일봉을 다룬다면, 이 모듈은 국내 주도주 매매에 필요한
나머지(투자자별 수급, 프로그램 매매, 업종 시세, 순위, 분봉, 시가총액, 지수선물)를 다룬다.
여기도 네트워크를 타지 않는다 — MCP나 사용자 스크립트가 받아온 dict/list를 변환만 한다.

이 모듈이 내보내는 값은 전부 **평범한 dict**다. 계산 모듈(`kr_market`, `kr_sector`,
`kr_stock`, `kr_intraday`)이 그 dict를 받아 쓴다. 어댑터가 계산 모듈을 import하지 않으므로
순환 참조가 생기지 않는다.

검증한 응답 필드 (koreainvestment/open-trading-api @ b4e6249, `examples_llm/domestic_stock`의
각 `chk_*.py` COLUMN_MAPPING):

- 주식현재가 투자자 `inquire-investor`: stck_bsop_date, prsn_ntby_qty, frgn_ntby_qty,
  orgn_ntby_qty, prsn_ntby_tr_pbmn, frgn_ntby_tr_pbmn, orgn_ntby_tr_pbmn
- 시장별 투자자매매동향(일별) `inquire-investor-daily-by-market`: stck_bsop_date,
  bstp_nmix_prpr, frgn_ntby_qty/prsn_ntby_qty/orgn_ntby_qty, *_ntby_tr_pbmn
- 시장별 투자자매매동향(시간별) `inquire-investor-time-by-market`: 위와 같은 이름 + 매수/매도 분리
- 종목별 프로그램매매 `program-trade-by-stock`: bsop_hour, whol_smtn_ntby_qty,
  whol_smtn_ntby_tr_pbmn, whol_ntby_tr_pbmn_icdc
- 지수별 프로그램매매 `index-program-trade`: bstp_cls_code, bsop_hour,
  arbt_smtn_ntby_tr_pbmn(차익), nabt_smtn_ntby_tr_pbmn(비차익)
- 업종 구분별 전체시세 `inquire-index-category-price`: bstp_cls_code, hts_kor_isnm,
  bstp_nmix_prpr, bstp_nmix_prdy_ctrt, acml_vol, acml_tr_pbmn, acml_tr_pbmn_rlim,
  ascn_issu_cnt, down_issu_cnt
- 거래량순위 `volume-rank`: mksc_shrn_iscd, hts_kor_isnm, stck_prpr, prdy_ctrt, acml_vol,
  acml_tr_pbmn, lstn_stcn, vol_tnrt, tr_pbmn_tnrt
- 등락률순위 `fluctuation`: stck_shrn_iscd, prdy_ctrt, stck_hgpr, stck_lwpr,
  oprc_vrss_prpr_rate, cnnt_ascn_dynu
- 체결강도 상위 `volume-power`: stck_shrn_iscd, tday_rltv(당일 체결강도)
- 시가총액 상위 `market-cap`: mksc_shrn_iscd, lstn_stcn, stck_avls
- 주식현재가 시세 `inquire-price`: stck_prpr, lstn_stcn, hts_avls, acml_tr_pbmn,
  stck_mxpr, stck_llam, w52_hgpr, w52_lwpr
- 당일분봉 `inquire-time-itemchartprice` / 일별분봉 `inquire-time-dailychartprice` output2:
  stck_bsop_date, stck_cntg_hour, stck_oprc, stck_hgpr, stck_lwpr, stck_prpr, cntg_vol,
  acml_tr_pbmn
- 국내 지수선물 현재가 `domestic-futureoption inquire-price`: futs_prpr, futs_oprc,
  futs_hgpr, futs_lwpr, futs_prdy_clpr, futs_prdy_ctrt, acml_vol, basis, mrkt_basis,
  hts_thpr, dprt, hts_otst_stpl_qty, bstp_nmix_prpr(동시 조회되는 지수 현재가)
- 해외선물 현재가 `overseas-futureoption inquire-price`: last_price, prev_price,
  open_price, high_price, low_price, vol, exch_cd, sbsnsdate, proc_time

**단위에 대해 정직하게 남겨둔다.** 공식 예제 저장소는 필드의 한글 이름만 주고 단위를 적지
않는다. 그래서 이 모듈은 "순매수 거래대금"의 단위를 원으로 단정하지 않는다. 금액을 다루는
함수에는 `amount_scale`(기본 1.0)을 두었고, 기본 분석은 **부호와 상대 크기**(최근 N일 대비,
주체 간 비교)로만 판단하도록 설계했다. 절대 금액(억원)을 말해야 할 때는 PC에서 한 번
확인해 `amount_scale`을 고정하라 — 확인 방법은 `docs/trading/kr-leader.md`에 있다.
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

# 당일분봉(`inquire-time-itemchartprice`)은 한 번에 최대 30건, **당일 데이터만** 준다.
# 과거 일자 분봉은 일별분봉(`inquire-time-dailychartprice`)으로 받아야 하고 그쪽은 한 번에
# 120건, 서버 보관 기간은 최대 1년이다.
MINUTE_MAX_ROWS_TODAY = 30
MINUTE_MAX_ROWS_DAILY = 120

# 당일분봉 output2의 **첫 배열**은 함정이다. 그 분봉의 첫 체결이 나오기 전까지
# 이전 분봉의 체결량이 그 자리에 표시된다(공식 문서 명시). 즉 지금 만들어지는 중인 봉은
# 거래량이 남의 것이다. `minute_bars_from_domestic(drop_forming=True)`로 버릴 수 있다.
FORMING_BAR_WARNING = (
    "마지막 분봉은 아직 만들어지는 중일 수 있다. 첫 체결 전까지 이전 분봉의 체결량이 "
    "그 자리에 표시되므로, 그 봉의 거래량으로 눌림·돌파를 판정하면 안 된다."
)


def _f(v: Any) -> Optional[float]:
    """숫자 변환. 쉼표·공백·빈 문자열을 흡수하고 실패하면 None."""
    if v is None:
        return None
    s = str(v).strip().replace(",", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _f0(v: Any) -> float:
    x = _f(v)
    return 0.0 if x is None else x


def _pick(row: dict[str, Any], *names: str) -> Any:
    for n in names:
        if n in row:
            return row[n]
    return None


def _require_fields(seen: set[str], expected: Iterable[str], label: str) -> None:
    """필드명 자체가 다를 때만 막는다 (값이 비어 있는 정상적인 빈 응답과 구분하기 위해).

    `kis._bars_from_rows()`와 같은 규칙이다. 빈 결과를 돌려주면 "조건에 맞는 게 없다"와
    "응답 형식이 다르다"가 구분되지 않아서, 후자를 조용히 넘기게 된다.
    """
    exp = set(expected)
    if seen and not seen & exp:
        raise ValueError(
            f"{label}으로 해석할 수 있는 필드가 없습니다. "
            f"기대한 필드 중 하나: {sorted(exp)} / 받은 필드: {sorted(seen)}"
        )


# ---------------------------------------------------------------------------
# 1. 투자자별 수급 (개인 / 외국인 / 기관)
# ---------------------------------------------------------------------------

def investor_flow(
    rows: Iterable[dict[str, Any]],
    *,
    basis: str = "value",
    amount_scale: float = 1.0,
) -> list[dict[str, Any]]:
    """투자자별 매매동향 응답을 `[{date, individual, foreign, institution}, ...]`로 바꾼다.

    시장별(`inquire-investor-daily-by-market`)과 종목별(`inquire-investor`) 응답이 순매수
    필드 이름을 공유하므로 같은 함수로 처리한다.

    `basis="value"`면 순매수 **거래대금**(`*_ntby_tr_pbmn`), `"qty"`면 순매수 **수량**
    (`*_ntby_qty`)을 읽는다. 대금이 기본인 이유는, 수량은 주가가 싼 종목에서 부풀려져
    주체 간 비교가 왜곡되기 때문이다.

    날짜 오름차순으로 정렬하고 같은 날짜는 하나로 합친다 (일별 응답은 최신순으로 온다).
    날짜 필드가 없는 응답(시간별 동향)은 정렬하지 않고 받은 순서를 유지한다.
    """
    if basis not in ("value", "qty"):
        raise ValueError(f"basis는 'value' 또는 'qty'여야 합니다 (받은 값: {basis!r})")

    suffix = "ntby_tr_pbmn" if basis == "value" else "ntby_qty"
    keys = {
        "individual": f"prsn_{suffix}",
        "foreign": f"frgn_{suffix}",
        "institution": f"orgn_{suffix}",
    }

    seen: set[str] = set()
    dated: dict[str, dict[str, Any]] = {}
    undated: list[dict[str, Any]] = []

    for row in rows:
        seen.update(row.keys())
        rec = {
            "date": str(_pick(row, "stck_bsop_date") or "").strip(),
            "time": str(_pick(row, "bsop_hour", "stck_cntg_hour") or "").strip(),
            "basis": basis,
        }
        for out_key, field in keys.items():
            rec[out_key] = _f0(row.get(field)) * amount_scale
        if rec["date"]:
            dated[rec["date"]] = rec
        else:
            undated.append(rec)

    _require_fields(seen, keys.values(), "투자자별 매매동향")
    if dated:
        return [dated[d] for d in sorted(dated)]
    return undated


def program_flow(
    rows: Iterable[dict[str, Any]], *, amount_scale: float = 1.0
) -> list[dict[str, Any]]:
    """프로그램 매매 응답을 `[{date, time, arbitrage, non_arbitrage, total}, ...]`로 바꾼다.

    세 가지 응답을 모두 받는다 (필드 이름이 셋 다 다르다):

    - 프로그램매매 투자자매매동향(당일) `investor-program-trade-today` —
      `arbt_ntby_amt`(차익) / `nabt_ntby_amt`(비차익) / `all_ntby_amt`(전체).
      **한 줄이 투자자 구분 하나**(외국인·기관·개인…)이므로 `investor`가 채워진다.
      시간 흐름이 아니라 주체별 표라는 점에 주의할 것.
    - 프로그램매매 종합현황(시간/일별) `comp-program-trade-today` / `-daily`,
      종목별 프로그램매매 `program-trade-by-stock` — 전체 합계
      `whol_smtn_ntby_tr_pbmn`만 온다. 이때 `arbitrage`/`non_arbitrage`는 None이다.
    - 지수별 프로그램매매(실시간 `H0UPPGM0`) — `arbt_smtn_ntby_tr_pbmn` /
      `nabt_smtn_ntby_tr_pbmn`로 차익·비차익이 나뉘어 온다.

    **비차익이 더 중요하다**: 차익은 선물과의 가격차를 먹는 기계적 거래라 방향성이 약하고,
    비차익은 바스켓 매수/매도라 외국인·기관의 방향과 같이 움직이는 경우가 많다.

    합계가 따로 오지 않으면 차익+비차익으로 계산한다.
    """
    fields = (
        "arbt_smtn_ntby_tr_pbmn", "nabt_smtn_ntby_tr_pbmn",
        "arbt_ntby_amt", "nabt_ntby_amt", "all_ntby_amt",
        "whol_smtn_ntby_tr_pbmn", "total_ntby_tr_pbmn",
    )
    seen: set[str] = set()
    out: list[dict[str, Any]] = []

    for row in rows:
        seen.update(row.keys())
        arb = _f(_pick(row, "arbt_smtn_ntby_tr_pbmn", "arbt_ntby_amt"))
        nab = _f(_pick(row, "nabt_smtn_ntby_tr_pbmn", "nabt_ntby_amt"))
        tot = _f(_pick(row, "total_ntby_tr_pbmn", "whol_smtn_ntby_tr_pbmn", "all_ntby_amt"))
        if tot is None and (arb is not None or nab is not None):
            tot = (arb or 0.0) + (nab or 0.0)
        out.append({
            "date": str(_pick(row, "stck_bsop_date") or "").strip(),
            "time": str(_pick(row, "bsop_hour") or "").strip(),
            "investor": str(_pick(row, "invr_cls_name", "invr_cls_code") or "").strip(),
            "arbitrage": None if arb is None else arb * amount_scale,
            "non_arbitrage": None if nab is None else nab * amount_scale,
            "total": 0.0 if tot is None else tot * amount_scale,
        })

    _require_fields(seen, fields, "프로그램 매매")
    return out


# ---------------------------------------------------------------------------
# 2. 업종(섹터) 시세
# ---------------------------------------------------------------------------

def sectors_from_category_price(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """업종 구분별 전체시세(`inquire-index-category-price`) output2를 업종 목록으로 바꾼다.

    한 줄이 업종 하나다. 주도섹터 판정(`kr_sector.rank_sectors()`)의 입력이다.

    `value_share`(거래대금 비중, `acml_tr_pbmn_rlim`)는 응답이 직접 준다. 안 주면
    `rank_sectors()`가 전체 합으로 직접 계산하므로 None이어도 된다.
    """
    seen: set[str] = set()
    out: list[dict[str, Any]] = []

    for row in rows:
        seen.update(row.keys())
        code = str(_pick(row, "bstp_cls_code") or "").strip()
        if not code:
            continue
        out.append({
            "code": code,
            "name": str(_pick(row, "hts_kor_isnm") or "").strip(),
            "price": _f(row.get("bstp_nmix_prpr")),
            "change_pct": _f0(row.get("bstp_nmix_prdy_ctrt")),
            "volume": _f0(row.get("acml_vol")),
            "value": _f0(row.get("acml_tr_pbmn")),
            "value_share": _f(row.get("acml_tr_pbmn_rlim")),
            "advancers": _f(row.get("ascn_issu_cnt")),
            "decliners": _f(row.get("down_issu_cnt")),
            "limit_up": _f(row.get("uplm_issu_cnt")),
        })

    _require_fields(seen, ("bstp_cls_code", "bstp_nmix_prdy_ctrt", "acml_tr_pbmn"), "업종 시세")
    return out


# ---------------------------------------------------------------------------
# 3. 종목 순위 (거래대금 / 등락률 / 체결강도) → 대장주 판정 입력
# ---------------------------------------------------------------------------

_RANK_CODE_FIELDS = ("mksc_shrn_iscd", "stck_shrn_iscd", "stck_cntg_hour")


def stocks_from_rank(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """순위 응답(거래량순위·등락률순위·체결강도상위·시가총액상위) 한 종류를 정규화한다.

    세 응답이 종목코드 필드 이름만 다르고(`mksc_shrn_iscd` / `stck_shrn_iscd`) 나머지는
    겹치므로 하나로 처리한다. 없는 항목은 None이다 — **0으로 채우지 않는다.** 체결강도가
    없는 것과 체결강도가 0인 것은 완전히 다른 상태이고, 0으로 채우면 대장주 점수에서
    "힘이 없는 종목"으로 둔갑한다.
    """
    seen: set[str] = set()
    out: list[dict[str, Any]] = []

    for row in rows:
        seen.update(row.keys())
        code = str(_pick(row, "mksc_shrn_iscd", "stck_shrn_iscd") or "").strip()
        if not code:
            continue
        out.append({
            "code": code,
            "name": str(_pick(row, "hts_kor_isnm") or "").strip(),
            "price": _f(row.get("stck_prpr")),
            "change_pct": _f(row.get("prdy_ctrt")),
            "volume": _f(row.get("acml_vol")),
            "value": _f(row.get("acml_tr_pbmn")),
            "volume_power": _f(row.get("tday_rltv")),
            "shares": _f(row.get("lstn_stcn")),
            "market_cap_raw": _f(_pick(row, "stck_avls", "hts_avls")),
            "turnover_pct": _f(row.get("vol_tnrt")),
            "value_turnover_pct": _f(row.get("tr_pbmn_tnrt")),
            "up_days": _f(row.get("cnnt_ascn_dynu")),
            "high": _f(row.get("stck_hgpr")),
            "low": _f(row.get("stck_lwpr")),
            "open_to_now_pct": _f(row.get("oprc_vrss_prpr_rate")),
            "rank": _f(row.get("data_rank")),
        })

    _require_fields(seen, _RANK_CODE_FIELDS, "종목 순위")
    return out


def merge_stock_rows(*groups: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """여러 순위 응답을 종목코드로 합친다 (거래대금 순위 + 체결강도 상위 등).

    나중에 온 값이 앞의 None을 채우고, 이미 값이 있으면 **덮어쓰지 않는다.** 같은 항목을
    두 응답이 서로 다르게 주는 경우(조회 시각 차이) 먼저 받은 쪽을 기준시각으로 유지하는
    편이 리포트의 시각 표기와 어긋나지 않는다.
    """
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for group in groups:
        for row in group:
            code = str(row.get("code") or "").strip()
            if not code:
                continue
            if code not in merged:
                merged[code] = dict(row)
                order.append(code)
                continue
            base = merged[code]
            for k, v in row.items():
                if v is not None and base.get(k) is None:
                    base[k] = v
    return [merged[c] for c in order]


# ---------------------------------------------------------------------------
# 4. 시가총액 — 계산으로 확인 가능한 값만 믿는다
# ---------------------------------------------------------------------------

def market_cap(row: dict[str, Any]) -> dict[str, Any]:
    """현재가 응답에서 시가총액을 **원 단위로** 계산하고, 응답값과 대조한다.

    `lstn_stcn`(상장 주수) × `stck_prpr`(현재가)는 단위가 명확한 곱셈이라 원으로 나온다.
    반면 `hts_avls`는 KIS가 단위를 문서에 명시하지 않는다(억원으로 알려져 있으나 이
    저장소의 예제만으로는 확인되지 않는다). 그래서 **곱셈 결과를 정답으로 쓰고**,
    `hts_avls`와의 비율을 `reported_scale`로 같이 돌려준다.

    비율이 1e8 근처면 `hts_avls`가 억원 단위라는 뜻이다. 1 근처면 원 단위다. 둘 다
    아니면 `warnings`에 남는다 — 그때는 상장주식수가 우선주를 뺀 수치이거나, 현재가가
    다른 시각의 값일 수 있다.
    """
    price = _f(row.get("stck_prpr"))
    shares = _f(row.get("lstn_stcn"))
    reported = _f(_pick(row, "hts_avls", "stck_avls"))

    warnings: list[str] = []
    computed = None
    if price is not None and shares is not None and price > 0 and shares > 0:
        computed = price * shares
    else:
        warnings.append(
            "현재가 또는 상장주식수가 없어 시가총액을 계산할 수 없다 "
            "(stck_prpr / lstn_stcn 확인)."
        )

    scale = None
    if computed and reported:
        scale = computed / reported
        if not (0.5 <= scale <= 2.0 or 5e7 <= scale <= 2e8):
            warnings.append(
                f"계산한 시가총액({computed:,.0f}원)과 응답의 시가총액({reported:,.0f})의 "
                f"비율이 {scale:,.1f}배로 원(1배)도 억원(1억배)도 아니다. "
                "상장주식수에 우선주가 빠졌거나 기준시각이 다를 수 있다."
            )

    return {
        "market_cap": computed,          # 원 단위, 계산값
        "reported": reported,            # 응답값 (단위 미확정)
        "reported_scale": scale,         # 계산값 / 응답값
        "price": price,
        "shares": shares,
        "value": _f(row.get("acml_tr_pbmn")),   # 당일 누적 거래대금 (원)
        "upper_limit": _f(row.get("stck_mxpr")),
        "lower_limit": _f(row.get("stck_llam")),
        "w52_high": _f(row.get("w52_hgpr")),
        "w52_low": _f(row.get("w52_lwpr")),
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# 5. 분봉
# ---------------------------------------------------------------------------

def minute_bars_from_domestic(
    rows: Iterable[dict[str, Any]], *, drop_forming: bool = False
) -> dict[str, list]:
    """당일분봉/일별분봉 output2를 분봉 bars로 바꾼다.

    두 API(`inquire-time-itemchartprice`, `inquire-time-dailychartprice`)가 같은 필드
    이름을 쓰므로 한 함수로 처리한다.

    하는 일:

    1. **(날짜, 시각) 오름차순 정렬 + 중복 제거.** 응답은 최신순으로 오고, 한 번에
       30건(당일)/120건(일별)만 주므로 여러 번 나눠 받으면 경계에서 겹친다.
    2. **누적 거래대금을 봉별 거래대금으로 되돌린다.** `acml_tr_pbmn`은 그날 시작부터의
       누적이다. 단조 증가하면 차분해서 `value`(봉별)를 만들고 `cum_value`(누적)도 함께
       남긴다. 단조 증가가 아니면(=이미 봉별 값이면) 그대로 `value`로 쓴다.
    3. `drop_forming=True`면 마지막 봉을 버린다. 당일분봉의 첫 배열은 첫 체결 전까지
       이전 분봉의 체결량을 표시하므로(공식 문서), 만들어지는 중인 봉의 거래량은 남의
       것이다. 장중에 눌림·돌파를 판정할 때는 반드시 켜라.

    반환 키: date, time, open, high, low, close, volume, value, cum_value
    """
    seen: set[str] = set()
    parsed: dict[tuple[str, str], tuple] = {}

    for row in rows:
        seen.update(row.keys())
        date = str(row.get("stck_bsop_date", "")).strip()
        time_s = str(row.get("stck_cntg_hour", "")).strip()
        o, h, l = _f(row.get("stck_oprc")), _f(row.get("stck_hgpr")), _f(row.get("stck_lwpr"))
        c = _f(row.get("stck_prpr"))
        if not time_s or None in (o, h, l, c) or c <= 0:
            continue
        parsed[(date, time_s)] = (o, h, l, c, _f0(row.get("cntg_vol")), _f0(row.get("acml_tr_pbmn")))

    _require_fields(seen, ("stck_cntg_hour", "stck_oprc", "stck_hgpr", "stck_lwpr"), "국내 분봉")

    keys = sorted(parsed)
    if drop_forming and keys:
        keys = keys[:-1]

    out: dict[str, list] = {
        "date": [k[0] for k in keys],
        "time": [k[1] for k in keys],
        "open": [parsed[k][0] for k in keys],
        "high": [parsed[k][1] for k in keys],
        "low": [parsed[k][2] for k in keys],
        "close": [parsed[k][3] for k in keys],
        "volume": [parsed[k][4] for k in keys],
    }
    cum = [parsed[k][5] for k in keys]
    out["cum_value"] = cum
    out["value"] = _de_cumulate(cum, out["date"])
    return out


def _de_cumulate(cum: list[float], dates: list[str]) -> list[float]:
    """누적 거래대금을 봉별로 되돌린다. 날짜가 바뀌면 누적이 0부터 다시 시작한다.

    단조 증가가 아니면 이미 봉별 값이라고 보고 그대로 돌려준다.
    """
    if not cum:
        return []
    per_day_monotonic = all(
        cum[i] >= cum[i - 1] or dates[i] != dates[i - 1] for i in range(1, len(cum))
    )
    if not per_day_monotonic:
        return list(cum)

    out = [cum[0]]
    for i in range(1, len(cum)):
        if dates[i] != dates[i - 1]:
            out.append(cum[i])
        else:
            out.append(max(cum[i] - cum[i - 1], 0.0))
    return out


def check_minute_bars(bars: dict[str, list], expect_date: Optional[str] = None) -> list[str]:
    """분봉이 쓸 만한 상태인지 확인한다. 빈 리스트가 나와야 정상이다.

    여기서 걸리는 문제들은 그대로 두면 계산이 정상 진행되고 숫자도 그럴듯하게 나오는데
    결론만 틀린다 — `kis.check_domestic_bars()`와 같은 역할이다.
    """
    out: list[str] = []
    times = bars.get("time") or []
    dates = bars.get("date") or []
    highs, lows = bars.get("high") or [], bars.get("low") or []
    closes, opens = bars.get("close") or [], bars.get("open") or []
    n = len(closes)

    if n == 0:
        return ["분봉이 0건이다. 응답이 비었거나 필드명이 다르다."]

    keys = list(zip(dates, times))
    if len(set(keys)) != len(keys):
        out.append("같은 시각의 분봉이 두 번 이상 들어 있다. 페이지 합칠 때 중복 제거가 안 됐다.")
    if keys != sorted(keys):
        out.append("분봉이 시간 오름차순이 아니다. 이대로 계산하면 눌림과 돌파가 뒤바뀐다.")

    broken = [
        f"{dates[i]} {times[i]}"
        for i in range(n)
        if highs[i] < lows[i]
        or not (lows[i] <= closes[i] <= highs[i])
        or not (lows[i] <= opens[i] <= highs[i])
    ]
    if broken:
        out.append(f"고가·저가 범위가 맞지 않는 봉이 {len(broken)}건 있다 (예: {', '.join(broken[:3])}).")

    if expect_date is not None:
        others = sorted({d for d in dates if d and d != expect_date})
        if others:
            out.append(
                f"기대한 날짜({expect_date}) 외의 분봉이 섞여 있다: {', '.join(others[:3])}. "
                "당일 분석에 전일 분봉이 섞이면 시가·오프닝 레인지가 전부 어긋난다."
            )

    return out


# ---------------------------------------------------------------------------
# 6. 선물 — 코스피200 지수선물 / 해외선물(나스닥)
# ---------------------------------------------------------------------------

def index_futures_quote(row: dict[str, Any]) -> dict[str, Any]:
    """국내 지수선물 현재가 응답을 정규화한다.

    `basis`(베이시스 = 선물 - 현물)는 KIS가 직접 준다. `mrkt_basis`(시장 베이시스),
    `hts_thpr`(이론가), `dprt`(괴리율)도 같이 온다. 현물 지수(`bstp_nmix_prpr`)가 같은
    응답의 다른 output에 들어 있으면 `spot`으로 채워진다.

    베이시스를 직접 계산하지 않고 응답값을 그대로 쓰는 이유: 선물의 기준 지수가
    코스피200이고 코스피 종합지수가 아니라서, 엉뚱한 지수를 빼면 조용히 틀린 값이 된다.
    """
    futs = _f(row.get("futs_prpr"))
    spot = _f(row.get("bstp_nmix_prpr"))
    basis = _f(row.get("basis"))
    if basis is None and futs is not None and spot is not None:
        basis = futs - spot
    return {
        "futures": futs,
        "spot": spot,
        "basis": basis,
        "market_basis": _f(row.get("mrkt_basis")),
        "theoretical": _f(row.get("hts_thpr")),
        "disparity": _f(row.get("dprt")),
        "open_interest": _f(row.get("hts_otst_stpl_qty")),
        "oi_change": _f(row.get("otst_stpl_qty_icdc")),
        "change_pct": _f(row.get("futs_prdy_ctrt")),
        "prev_close": _f(row.get("futs_prdy_clpr")),
        "open": _f(row.get("futs_oprc")),
        "high": _f(row.get("futs_hgpr")),
        "low": _f(row.get("futs_lwpr")),
        "volume": _f(row.get("acml_vol")),
        "name": str(_pick(row, "hts_kor_isnm") or "").strip(),
    }


def overseas_futures_quote(row: dict[str, Any]) -> dict[str, Any]:
    """해외선물 현재가 응답을 정규화한다 (나스닥 선물 등).

    `prev_diff_rate`(전일대비율)를 주면 그대로 쓰고, 없으면 `last_price`/`prev_price`로
    계산한다. 부호 필드(`prev_diff_flag`)는 벤더 규약이 문서에 없어 **쓰지 않는다** —
    직접 계산한 부호가 더 안전하다.

    `proc_date`/`proc_time`(최종처리일시)을 같이 돌려준다. 나스닥 선물은 거의 24시간
    거래되므로, "언제 기준 값인가"를 모르면 코스피 장중 판단에 쓸 수 없다.
    """
    last = _f(row.get("last_price"))
    prev = _f(row.get("prev_price"))
    rate = _f(row.get("prev_diff_rate"))
    if rate is None and last is not None and prev not in (None, 0):
        rate = (last / prev - 1) * 100
    return {
        "last": last,
        "prev_close": prev,
        "change_pct": rate,
        "open": _f(row.get("open_price")),
        "high": _f(row.get("high_price")),
        "low": _f(row.get("low_price")),
        "volume": _f(row.get("vol")),
        "exchange": str(_pick(row, "exch_cd") or "").strip(),
        "asof_date": str(_pick(row, "proc_date", "sbsnsdate") or "").strip(),
        "asof_time": str(_pick(row, "proc_time") or "").strip(),
    }
