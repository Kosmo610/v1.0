"""미국 주식·옵션 분석 툴킷.

MCP 커넥터가 가져온 시세/옵션체인 데이터를 로컬에서 계산하는 순수 표준 라이브러리 모듈.
네트워크 호출은 이 패키지에 없다 — 데이터 조회는 MCP, 계산은 여기서 담당한다.
"""

__all__ = [
    "indicators",
    "options",
    "chains",
    "backtest",
    "batch",
    "checklist",
    # 미국 단기 스윙·장중 단타 (docs/trading/us-swing.md)
    "swing",
    "leveraged",
    "intraday",
]
