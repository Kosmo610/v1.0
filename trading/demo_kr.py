"""국내 주도주 분석 파이프라인 동작 확인용 데모 — 합성 데이터, 네트워크 불필요.

`python3 -m trading.demo_kr`

스킬 `kr-leader`가 정한 순서(시장 → 섹터 → 대장주 → 끼 → 거래대금 → 자리) 그대로
한 번 돌려본다. 실제 분석에서는 여기 `build_*` 자리에 한국투자증권 MCP 응답이 들어간다.
시드를 고정해 실행할 때마다 같은 값이 나온다.
"""

from __future__ import annotations

import random

from trading import kis_kr, kr_intraday, kr_market, kr_sector, kr_stock

SEED = 610
TODAY = "20260311"


# ---------------------------------------------------------------------------
# 합성 응답 만들기 (실제로는 MCP 응답이 그대로 들어온다)
# ---------------------------------------------------------------------------

def build_investor_rows(n: int = 20) -> list[dict]:
    """시장별 투자자매매동향(일별) 응답 모양. 최근 며칠은 외국인·기관 순매수."""
    rng = random.Random(SEED)
    rows = []
    for i in range(n):
        buying = i >= n - 3
        frg = rng.uniform(200, 900) if buying else rng.uniform(-800, 400)
        org = rng.uniform(100, 600) if buying else rng.uniform(-600, 300)
        rows.append({
            "stck_bsop_date": f"2026{(i // 28) + 2:02d}{(i % 28) + 1:02d}",
            "frgn_ntby_tr_pbmn": f"{frg:.0f}",
            "orgn_ntby_tr_pbmn": f"{org:.0f}",
            "prsn_ntby_tr_pbmn": f"{-(frg + org):.0f}",
        })
    return rows


def build_index_bars(n: int = 60) -> dict[str, list]:
    rng = random.Random(SEED + 1)
    closes, dates = [], []
    p = 2600.0
    for i in range(n):
        p *= 1 + rng.gauss(0.0012, 0.006)
        closes.append(p)
        dates.append(f"2026{(i // 28) + 1:02d}{(i % 28) + 1:02d}")
    return {"date": dates, "close": closes}


def build_sector_rows() -> list[dict]:
    """업종 구분별전체시세 output2 모양."""
    raw = [
        ("0021", "전기전자", 3.4, 6_800_000),
        ("0027", "의약품", 2.9, 320_000),
        ("0024", "화학", 1.6, 2_900_000),
        ("0018", "운수장비", 0.4, 1_800_000),
        ("0022", "금융업", -0.3, 2_400_000),
        ("0013", "건설업", -1.2, 260_000),
    ]
    return [
        {"bstp_cls_code": c, "hts_kor_isnm": n, "bstp_nmix_prdy_ctrt": f"{chg}",
         "acml_tr_pbmn": f"{val}", "acml_vol": f"{val * 3}"}
        for c, n, chg, val in raw
    ]


def build_rank_rows() -> tuple[list[dict], list[dict]]:
    """거래량순위(거래금액순)와 체결강도 상위 응답 모양."""
    volume = [
        ("000660", "가나반도체", 5.9, 1_480_000_000_000, 128_000_000, 92_000),
        ("005930", "다라전자", 2.1, 980_000_000_000, 5_900_000_000, 72_000),
        ("042700", "마바소재", 11.4, 640_000_000_000, 71_000_000, 31_500),
        ("240810", "사아장비", 7.2, 210_000_000_000, 20_000_000, 24_000),
    ]
    power = {"000660": 141.2, "005930": 104.6, "042700": 168.9, "240810": 121.3}
    vol_rows = [
        {"mksc_shrn_iscd": c, "hts_kor_isnm": n, "prdy_ctrt": f"{chg}",
         "acml_tr_pbmn": f"{val}", "lstn_stcn": f"{sh}", "stck_prpr": f"{px}"}
        for c, n, chg, val, sh, px in volume
    ]
    pw_rows = [{"stck_shrn_iscd": c, "tday_rltv": f"{v}"} for c, v in power.items()]
    return vol_rows, pw_rows


def build_daily_bars(n: int = 120) -> dict[str, list]:
    """대장주 일봉. 이따금 크게 오르고 거래대금이 터지는 종목."""
    rng = random.Random(SEED + 2)
    rows = {"date": [], "open": [], "high": [], "low": [], "close": [],
            "volume": [], "value": []}
    p = 62_000.0
    for i in range(n):
        spike = i % 17 == 0
        chg = rng.uniform(0.05, 0.12) if spike else rng.gauss(0.002, 0.025)
        o = p * (1 + (0.03 if spike else rng.gauss(0, 0.008)))
        c = p * (1 + chg)
        rows["date"].append(f"2026{(i // 28) + 1:02d}{(i % 28) + 1:02d}")
        rows["open"].append(o)
        rows["high"].append(max(o, c) * (1 + abs(rng.gauss(0, 0.012))))
        rows["low"].append(min(o, c) * (1 - abs(rng.gauss(0, 0.012))))
        rows["close"].append(c)
        rows["volume"].append(rng.uniform(3e6, 9e6) * (4 if spike else 1))
        rows["value"].append(rows["volume"][-1] * c)
        p = c
    return rows


def build_minute_rows() -> list[dict]:
    """당일분봉 응답 모양 — 시초 급등 후 눌림. 최신순, 누적 거래대금."""
    prices = []
    p = 90_000.0
    prices.append((p, p * 1.002, p * 0.998, p))
    for _ in range(12):                       # 1차 파동
        nxt = p * 1.004
        prices.append((p, nxt * 1.001, p * 0.999, nxt))
        p = nxt
    for _ in range(8):                        # 눌림 (파동 폭의 약 절반)
        nxt = p * 0.997
        prices.append((p, p, nxt, nxt))
        p = nxt
    for _ in range(2):                        # 되돌림 끝에서 반등하는 두 봉
        nxt = p * 1.001
        prices.append((p, nxt, p * 0.9995, nxt))
        p = nxt

    rows, cum = [], 0.0
    for i, (o, h, l, c) in enumerate(prices):
        vol = 40_000 if i <= 12 else 12_000   # 눌림 구간은 거래량이 준다
        cum += vol * c
        m = 9 * 60 + i
        rows.append({
            "stck_bsop_date": TODAY,
            "stck_cntg_hour": f"{m // 60:02d}{m % 60:02d}00",
            "stck_oprc": f"{o:.0f}", "stck_hgpr": f"{h:.0f}",
            "stck_lwpr": f"{l:.0f}", "stck_prpr": f"{c:.0f}",
            "cntg_vol": f"{vol}", "acml_tr_pbmn": f"{cum:.0f}",
        })
    return list(reversed(rows))               # KIS는 최신순으로 준다


# ---------------------------------------------------------------------------
# 순서대로 한 번 돌리기
# ---------------------------------------------------------------------------

def main() -> None:
    print("\n※ 합성 데이터입니다. 실제 분석에서는 한국투자증권 MCP 응답이 이 자리에 들어갑니다.\n")

    # 1. 시장 환경
    flow = kr_market.flow_summary(kis_kr.investor_flow(build_investor_rows()))
    basis = kr_market.basis_view(kis_kr.index_futures_quote({
        "futs_prpr": "352.40", "bstp_nmix_prpr": "351.95", "basis": "0.45", "dprt": "0.08",
    }))
    nasdaq = kis_kr.overseas_futures_quote({
        "last_price": "21350", "prev_price": "21180",
        "proc_date": TODAY, "proc_time": "100500",
    })
    gate = kr_market.market_gate(asof=f"{TODAY} 10:05", flow=flow, basis=basis,
                                 nasdaq=nasdaq, index_bars=build_index_bars())
    print(kr_market.format_gate(gate))

    # 2. 주도섹터
    sectors = kis_kr.sectors_from_category_price(build_sector_rows())
    scored = kr_sector.rank_sectors(sectors, top_n=2)
    print()
    print(kr_sector.format_sectors(scored))

    # 3. 대장주
    vol_rows, pw_rows = build_rank_rows()
    stocks = kis_kr.merge_stock_rows(
        kis_kr.stocks_from_rank(vol_rows), kis_kr.stocks_from_rank(pw_rows)
    )
    for s in stocks:                                  # 시가총액 = 상장주식수 × 현재가
        if s["shares"] and s["price"]:
            s["market_cap"] = s["shares"] * s["price"]
    board = kr_sector.rank_leaders(stocks)
    print()
    print(kr_sector.format_leaderboard(board))

    # 4. 끼
    bars = build_daily_bars()
    print()
    print(kr_stock.format_personality(kr_stock.personality(bars, window=60),
                                      board.leader.name if board.leader else ""))

    # 5. 시가총액 대비 거래대금
    print()
    print(kr_stock.format_study(kr_stock.turnover_study(
        bars, shares=128_000_000, horizon=5, code=board.leader.code if board.leader else "",
    )))

    # 6. 자리 — 첫 눌림과 돌파
    minute = kis_kr.minute_bars_from_domestic(build_minute_rows(), drop_forming=True)
    problems = kis_kr.check_minute_bars(minute, expect_date=TODAY)
    print()
    print("분봉 점검:", "이상 없음" if not problems else problems)
    print()
    print(kr_intraday.format_pullback(kr_intraday.first_pullback(minute), "대장주"))
    levels = kr_intraday.breakout_levels(minute, prev_high=94_500, prev_close=89_800)
    stop = next((lv for lv in levels if "오프닝 레인지 저가" in lv.name), None)
    plan = kr_intraday.breakout_plan(minute, levels[0], stop_level=stop)
    print()
    print(kr_intraday.format_breakout(levels, plan))

    print()
    print("=" * 72)
    print("데이터 기준시각: 합성 데이터 (실제 분석 시 여기에 조회 시각을 명시할 것)")
    print("=" * 72 + "\n")


if __name__ == "__main__":
    main()
