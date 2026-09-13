"""주식 분석 툴킷 — 미국 주식·옵션과 국내(코스피/코스닥) 주도주 매매.

MCP 커넥터가 가져온 시세/옵션체인 데이터를 로컬에서 계산하는 순수 표준 라이브러리 모듈.
네트워크 호출은 이 패키지에 없다 — 데이터 조회는 MCP, 계산은 여기서 담당한다.

국내 주도주 매매용 모듈은 `kr_`로 시작한다 (`kr_market`, `kr_sector`, `kr_stock`,
`kr_intraday`). 한투 국내 응답 어댑터는 `kis_kr`다.
"""

__all__ = [
    "indicators", "options", "chains", "backtest", "batch", "checklist",
    "kis", "kis_kr", "kr_market", "kr_sector", "kr_stock", "kr_intraday",
]
