"""파이프라인 동작 확인용 데모 — 합성 데이터, 네트워크 불필요.

`python3 -m trading.demo`

실제 분석에서는 여기 나오는 `build_*` 함수 자리에 MCP 커넥터 응답이 들어간다. 데이터
소스만 바뀔 뿐 계산과 해석 순서는 동일하다. 시드를 고정해 실행할 때마다 같은 값이 나온다.
"""

from __future__ import annotations

import math
import random

from trading import backtest, chains, checklist, indicators, leveraged, options, swing

SEED = 42
SPOT = 100.0
RATE = 0.045


def build_ohlcv(n: int = 300) -> dict[str, list[float]]:
    """완만한 상승 추세 + 노이즈. 후반부에 변동성이 확대되도록 만든다."""
    rng = random.Random(SEED)
    opens, closes, highs, lows, volumes = [], [], [], [], []
    price = 80.0
    for i in range(n):
        drift = 0.0007
        vol = 0.012 if i < n * 0.7 else 0.028  # 후반 변동성 확대
        prev = price
        price *= math.exp(drift + rng.gauss(0, vol))
        span = price * vol * 1.5
        opens.append(prev * (1 + rng.gauss(0, vol * 0.3)))  # 갭을 포함한 시가
        closes.append(price)
        highs.append(max(opens[-1], price) + rng.uniform(0, span))
        lows.append(min(opens[-1], price) - rng.uniform(0, span))
        volumes.append(rng.uniform(8e5, 2.5e6))
    return {
        "date": [f"D{i:04d}" for i in range(n)],
        "open": opens,
        "close": closes,
        "high": highs,
        "low": lows,
        "volume": volumes,
    }


def build_trending_ohlcv(n: int = 700) -> dict[str, list[float]]:
    """눌림목 셋업이 실제로 발동하도록 상승-되돌림 주기를 넣은 시계열.

    `build_ohlcv()`의 임의보행에서는 추세 눌림목 신호가 거의 나오지 않아 리포트가
    비어 버린다. 검증 절차를 보여주려는 것이므로 신호가 나오는 데이터를 따로 만든다.
    **이 데이터가 유리하게 생겼다는 점 자체가 백테스트를 믿으면 안 되는 이유다** —
    셋업에 맞는 구간을 고르면 어떤 규칙이든 좋아 보인다.
    """
    rng = random.Random(SEED + 1)
    opens, closes, highs, lows, volumes = [], [], [], [], []
    price = 60.0
    for i in range(n):
        prev = price
        drift = 0.008 if i % 20 < 14 else -0.012  # 14봉 상승 후 6봉 되돌림
        price *= math.exp(drift + rng.gauss(0, 0.010))
        opens.append(prev * (1 + rng.gauss(0, 0.004)))
        closes.append(price)
        span = price * 0.012
        highs.append(max(opens[-1], price) + rng.uniform(0, span))
        lows.append(min(opens[-1], price) - rng.uniform(0, span))
        volumes.append(rng.uniform(8e5, 2.5e6))
    return {
        "date": [f"T{i:04d}" for i in range(n)],
        "open": opens,
        "close": closes,
        "high": highs,
        "low": lows,
        "volume": volumes,
    }


def build_dip_ohlcv(n: int = 700) -> dict[str, list[float]]:
    """급락 후 반등 셋업이 발동하도록, 상승 추세에 짧고 깊은 하락을 주기적으로 넣은 시계열.

    `build_trending_ohlcv()`의 되돌림은 완만해서 "하루 변동폭의 3배 이상 하락 + 과매도"를
    같이 만족하는 봉이 거의 없다. 여기서는 50봉마다 6봉짜리 급락을 넣는다.

    **셋업에 맞게 만든 데이터라는 점을 잊지 말 것.** 아래 리포트의 성적은 규칙의 우위가
    아니라 데이터를 그렇게 만든 결과다. 확인할 것은 숫자가 아니라 절차다 — 표본이 적으면
    적다고 경고가 붙는지, 무작위 진입과 비교되는지.
    """
    rng = random.Random(SEED + 2)
    opens, closes, highs, lows, volumes = [], [], [], [], []
    price = 50.0
    for i in range(n):
        prev = price
        in_drop = i % 50 >= 44          # 44봉 상승 뒤 6봉 급락
        drift = -0.040 if in_drop else 0.0070
        vol = 0.022 if in_drop else 0.011
        price *= math.exp(drift + rng.gauss(0, vol))
        opens.append(prev * (1 + rng.gauss(0, 0.004)))
        closes.append(price)
        span = price * vol
        highs.append(max(opens[-1], price) + rng.uniform(0, span))
        lows.append(min(opens[-1], price) - rng.uniform(0, span))
        volumes.append(rng.uniform(8e5, 2.5e6))
    return {
        "date": [f"S{i:04d}" for i in range(n)],
        "open": opens,
        "close": closes,
        "high": highs,
        "low": lows,
        "volume": volumes,
    }


def build_chain(spot: float) -> list[chains.Contract]:
    """전형적인 주식 스큐(저행사가 IV 상승) + 근월물 IV 역전."""
    out = []
    for dte, base_iv, expiry in ((10, 0.42, "2026-08-28"), (38, 0.31, "2026-09-25")):
        for k in range(int(spot * 0.75), int(spot * 1.3), 5):
            iv = base_iv + max(0.0, spot - k) / spot * 0.35
            for typ in ("call", "put"):
                px = options.bs_price(spot, k, dte / 365, RATE, iv, typ)
                if px < 0.02:
                    continue  # 실제 체인에도 호가가 안 서는 구간이 있다
                moneyness = abs(k - spot) / spot
                out.append(
                    chains.Contract(
                        strike=float(k),
                        option_type=typ,
                        days_to_expiry=float(dte),
                        expiry=expiry,
                        bid=px * 0.99,
                        ask=px * 1.01,
                        last=px,
                        volume=int(2000 * math.exp(-8 * moneyness)),
                        open_interest=int(9000 * math.exp(-5 * moneyness)) + 20,
                    )
                )
    return out


def _fmt(v, spec=".2f", dash="—"):
    return dash if v is None else format(v, spec)


def chart_section(bars: dict[str, list[float]]) -> float:
    c, h, l, v = bars["close"], bars["high"], bars["low"], bars["volume"]
    spot = c[-1]

    adx_out = indicators.adx(h, l, c, 14)
    bb = indicators.bollinger(c, 20)
    macd_out = indicators.macd(c)
    ema50, ema200 = indicators.ema(c, 50), indicators.ema(c, 200)
    cross = indicators.crossover(ema50, ema200)
    rv = indicators.realized_volatility(c, 20)

    adx_now = adx_out["adx"][-1]
    trending = adx_now is not None and adx_now >= 25

    print("=" * 62)
    print("차트 분석")
    print("=" * 62)
    print(f"현재가            {spot:.2f}   (52주 범위 {min(c[-252:]):.2f} ~ {max(c[-252:]):.2f})")
    print(f"ADX(14)           {_fmt(adx_now)}  →  {'추세 국면' if trending else '비추세 국면'}")
    print(f"  +DI / -DI       {_fmt(adx_out['plus_di'][-1])} / {_fmt(adx_out['minus_di'][-1])}")
    print(f"EMA 50 / 200      {_fmt(ema50[-1])} / {_fmt(ema200[-1])}")
    print(f"RSI(14)           {_fmt(indicators.rsi(c, 14)[-1])}")
    print(f"MACD / 시그널      {_fmt(macd_out['macd'][-1])} / {_fmt(macd_out['signal'][-1])}")
    print(f"볼린저 상/중/하    {_fmt(bb['upper'][-1])} / {_fmt(bb['middle'][-1])} / {_fmt(bb['lower'][-1])}")
    print(f"  %B / 밴드폭      {_fmt(bb['percent_b'][-1])} / {_fmt(bb['bandwidth'][-1])}%")
    print(f"ATR(14)           {_fmt(indicators.atr(h, l, c, 14)[-1])}")
    print(f"실현변동성(20일)   {_fmt(rv[-1], '.1%')}")

    recent_cross = next((i for i in range(len(cross) - 1, -1, -1) if cross[i] in (1, -1)), None)
    if recent_cross is not None:
        kind = "골든크로스" if cross[recent_cross] == 1 else "데드크로스"
        print(f"최근 EMA 교차      {kind} ({len(c) - 1 - recent_cross}봉 전)")

    # ADX 국면에 따라 어떤 지표를 신뢰할지 달라진다
    print()
    if trending:
        print("→ 추세 국면이므로 이동평균·MACD 신호의 신뢰도가 높다.")
        print("  RSI 과매수는 이 국면에서 매도 신호로 읽지 않는다.")
    else:
        print("→ 비추세 국면이므로 이동평균 교차 신호는 신뢰도가 낮다.")
        print("  RSI·스토캐스틱·볼린저 밴드의 평균회귀 관점으로 본다.")

    return spot


def options_section(spot: float, rv20: float) -> None:
    raw = build_chain(spot)
    enriched = chains.enrich_chain(raw, spot, RATE)
    dropped = len(raw) - len(enriched)
    failed = sum(1 for e in enriched if e.iv is None)

    print()
    print("=" * 62)
    print("옵션 분석")
    print("=" * 62)
    print(f"계약 수            수신 {len(raw)} / 유동성 통과 {len(enriched)} / IV 역산 실패 {failed}")
    if dropped:
        print(f"  └ 유동성 필터로 {dropped}건 제외 (스프레드 15% 초과 또는 미결제약정 부족)")

    ts = chains.term_structure(enriched, spot)
    near_expiry = ts[0]["expiry"] if ts else None
    atm_k = ts[0]["atm_strike"] if ts else None
    print("\n기간구조 (만기별 ATM IV)")
    for row in ts:
        print(f"  {row['expiry']}  D-{row['days_to_expiry']:>3.0f}  ATM {row['atm_strike']:>6.1f}  IV {row['atm_iv']:.1%}")
    if len(ts) >= 2:
        shape = "역전(백워데이션)" if ts[0]["atm_iv"] > ts[1]["atm_iv"] else "정상(콘탱고)"
        print(f"  → {shape}")
        if ts[0]["atm_iv"] > ts[1]["atm_iv"]:
            print("    근월물이 비싸다. 임박한 이벤트가 있는지 확인이 필요하다.")

    near_iv = ts[0]["atm_iv"] if ts else None
    if near_iv is not None:
        print(f"\nIV vs RV           ATM IV {near_iv:.1%}  vs  20일 RV {rv20:.1%}")
        ratio = near_iv / rv20 if rv20 else float("inf")
        print(f"  비율             {ratio:.2f}x")
        if ratio > 1.2:
            print("  → 프리미엄이 실현변동성 대비 비싼 상태.")
            print("    단, 만기 전 실적 발표가 있으면 이게 정상이다. 반드시 확인할 것.")
        elif ratio < 0.9:
            print("  → 프리미엄이 실현변동성 대비 싼 상태.")
        else:
            print("  → 대체로 균형.")

    # 스큐는 반드시 단일 만기 기준으로 본다 (근월물)
    rr = chains.risk_reversal_25d(enriched, expiry=near_expiry)
    if rr:
        print(f"\n25델타 리스크리버설 (근월 {near_expiry})  {rr['risk_reversal']:+.1%}")
        print(f"  풋  K={rr['put_strike']:>6.1f}  δ={rr['put_delta']:+.3f}  IV={rr['put_iv']:.1%}")
        print(f"  콜  K={rr['call_strike']:>6.1f}  δ={rr['call_delta']:+.3f}  IV={rr['call_iv']:.1%}")
        if rr["delta_gap"] > 0.05:
            print(f"  ⚠ 25델타에서 최대 {rr['delta_gap']:.3f} 벗어남 — 행사가 간격이 넓어")
            print("    엄밀한 25델타 스큐로 보기 어렵다. 참고값으로만 쓸 것.")
        print("  → 절대 수치보다 같은 종목의 과거 대비 변화를 봐야 의미가 있다.")

    # ATM 스트래들 예상 변동폭
    call = next((e for e in enriched if e.contract.expiry == near_expiry
                 and e.contract.strike == atm_k and e.contract.option_type == "call"), None)
    put = next((e for e in enriched if e.contract.expiry == near_expiry
                and e.contract.strike == atm_k and e.contract.option_type == "put"), None)
    if call and put and call.contract.mid and put.contract.mid:
        move = options.straddle_implied_move(call.contract.mid, put.contract.mid, spot)
        print(f"\n예상 변동폭 (근월 ATM 스트래들)")
        print(f"  ±{move['move_dollars']:.2f}  ({move['move_percent']:.1f}%)")
        print(f"  범위  {move['lower']:.2f} ~ {move['upper']:.2f}")

        g = options.scaled_greeks(call.greeks)
        print(f"\n근월 ATM 콜 그릭스 (K={atm_k:.0f}, IV={call.iv:.1%})")
        print(f"  가격 {g['price']:.2f}   델타 {g['delta']:+.3f}   감마 {g['gamma']:.4f}")
        print(f"  베가(1%p당) {g['vega_per_1pct']:+.3f}   세타(하루당) {g['theta_per_day']:+.3f}")

        gap = options.put_call_parity_gap(
            call.contract.mid, put.contract.mid, spot, atm_k,
            call.contract.days_to_expiry / 365, RATE,
        )
        status = "정상" if abs(gap) < 0.05 else "이상 — 데이터를 의심할 것"
        print(f"\n풋콜패리티 잔차     {gap:+.4f}  ({status})")

    mp = chains.max_pain(raw, expiry=near_expiry)
    pcr = chains.put_call_ratio(raw, expiry=near_expiry)
    gex = chains.gamma_exposure([e for e in enriched if e.contract.expiry == near_expiry], spot)
    print("\n참고 지표 (정황 지표 — 단독 매매 근거로 쓰지 않는다)")
    if mp:
        print(f"  맥스페인          {mp['max_pain_strike']:.1f}")
    print(f"  풋콜비율          거래량 {_fmt(pcr['volume_ratio'])} / 미결제약정 {_fmt(pcr['oi_ratio'])}")
    print(f"  감마노출(GEX)     {gex['total_gex']:+,.0f}  ({gex['regime']})")
    walls = chains.open_interest_walls(raw, top_n=3, expiry=near_expiry)
    print(f"  미결제약정 벽     콜 {[f'{k:.0f}' for k, _ in walls['call']]}"
          f"  풋 {[f'{k:.0f}' for k, _ in walls['put']]}")


def backtest_section() -> None:
    """진입 규칙을 과거 전 구간에 기계적으로 적용한 결과.

    합성 데이터라 성적 자체는 의미가 없다. 확인할 것은 절차다 — 경고가 위에 붙고,
    무작위 진입과 비교되고, 표본이 작으면 그렇다고 말하는지.

    위 차트 분석과 달리 여기서는 봉을 길게(700) 잡는다. EMA200 워밍업에 200봉을 쓰고
    나면 300봉짜리로는 신호가 나올 구간이 거의 남지 않아 트레이드가 0건이 된다 —
    규칙 검증에 최소 2~3년치 일봉이 필요한 이유다.
    """
    panel = backtest.build_panel(build_trending_ohlcv(700))
    result = backtest.run(panel, backtest.trend_pullback, backtest.BacktestConfig())
    baseline = backtest.random_baseline(panel, result, trials=50, seed=SEED)
    print()
    print(backtest.format_report(result, baseline, block_size=10))


def swing_section() -> None:
    """급락 후 짧은 반등(3~10일) 셋업 — 미국 현물 전용 경로.

    위 `backtest_section()`이 "오르는 흐름의 눌림"을 사는 규칙이라면 이쪽은 "많이 떨어진
    뒤 멈추는 자리"를 사는 규칙이다. 셋이 순서대로 나온다:

    1. 규칙 검증 (무작위 진입 비교 포함)
    2. 오늘자 진입 점검표 — 레버리지·실적 일정을 안 주면 '보류'로 남는다
    3. 레버리지 상품으로 같은 기간을 보유했을 때의 복리 차이
    """
    bars = build_dip_ohlcv(700)
    panel = backtest.build_panel(bars)

    # 수수료는 필수 인자다. 여기 0.0005는 예시 숫자이지 권장값이 아니다 —
    # 실제로는 증권사 거래내역에서 확인한 값을 넣어야 한다.
    config = swing.short_swing_config(0.0005)
    result = backtest.run(panel, swing.deep_drop_bounce, config)
    baseline = backtest.random_baseline(panel, result, trials=50, seed=SEED)
    print()
    print(backtest.format_report(result, baseline, block_size=10))

    print()
    print(checklist.format_checklist(
        swing.bounce_checklist(panel, account_equity=10_000.0)
    ))

    print()
    print("레버리지 상품으로 같은 기간을 들고 있었다면")
    print("-" * 66)
    rv = indicators.realized_volatility(bars["close"], 20)[-1]
    print(leveraged.format_leverage_note(bars["close"], 3, 5, sigma_annual=rv))


def main() -> None:
    print("\n※ 합성 데이터입니다. 실제 분석에서는 MCP 커넥터 응답이 이 자리에 들어갑니다.\n")
    bars = build_ohlcv()
    spot = chart_section(bars)
    rv20 = indicators.realized_volatility(bars["close"], 20)[-1]
    options_section(spot, rv20)
    backtest_section()
    swing_section()
    print("\n" + "=" * 62)
    print("데이터 기준시각: 합성 데이터 (실제 분석 시 여기에 벤더 기준시각을 명시할 것)")
    print("=" * 62 + "\n")


if __name__ == "__main__":
    main()
