# -*- coding: utf-8 -*-
"""사용자가 편집한 v2.0에 2026.08.24 재조사분(PC 3대, 모니터 6대)을 미사용 시트에 추가"""
import sys
from copy import copy
import openpyxl

SRC = "user_v2.xlsx"
OUT = sys.argv[1] if len(sys.argv) > 1 else "user_v2_updated.xlsx"
SURVEY = "2026.08.24 조사"

wb = openpyxl.load_workbook(SRC)
ws = wb["미사용(PC,모니터,부품)"]

FIRST = 5
LAST = ws.max_row

# 기존 데이터 읽기 (B~H)
rows = []
for r in range(FIRST, LAST + 1):
    rows.append([ws.cell(row=r, column=c).value for c in range(2, 9)])

# 스타일 템플릿 (기존 데이터 행에서 열별로 복사)
STYLE = {c: copy(ws.cell(row=FIRST, column=c)._style) for c in range(1, 9)}

# --- 신규 항목 ---
# [구분, 장비/모델, 관리번호, 시리얼, 수량, 자산등록여부, 특이사항]
NEW_PC = [
 ["본체", "본체", "CMSL-PC-20", None, 1, None,
  f"기계관 211호 / 이전 Joo 연구원 사용 / 정상 작동 확인 ({SURVEY})"],
 ["본체", "본체", "CMSL-PC-21", None, 1, None,
  f"연구동 309호 / 이전 김솔미 연구원 사용 / RAM 접촉 불량으로 부팅되지 않았던 것으로 확인, 현재 정상 작동 ({SURVEY})"],
 ["본체", "본체", "CMSL-PC-22", None, 1, None,
  f"연구동 309호 / 이전 Raza 연구원 사용 / 정상 작동 확인 ({SURVEY}) / CMSL-PC-19와 동일 장비인지 확인 필요"],
]
NEW_MN = [
 ["모니터", "모니터", "CMSL-MN-43", None, 1, None, f"기계관 225호 / 정상 작동 확인 ({SURVEY})"],
 ["모니터", "모니터", "CMSL-MN-44", None, 1, None, f"기계관 211호 / 정상 작동 확인 ({SURVEY})"],
 ["모니터", "모니터", "CMSL-MN-45", None, 1, None, f"기계관 211호 / 정상 작동 확인 ({SURVEY})"],
 ["모니터", "모니터", "CMSL-MN-46", None, 1, None, f"기계관 211호 / 정상 작동 확인 ({SURVEY})"],
 ["모니터", "모니터", "CMSL-MN-47", None, 1, None, f"연구동 309호 / 정상 작동 확인 ({SURVEY})"],
 ["모니터", "모니터", "CMSL-MN-48", None, 1, None, f"연구동 309호 / 정상 작동 확인 ({SURVEY})"],
]

pc  = [r for r in rows if r[0] == "본체"]  + NEW_PC
mon = [r for r in rows if r[0] == "모니터"] + NEW_MN
etc = [r for r in rows if r[0] not in ("본체", "모니터")]
merged = pc + mon + etc

# 기존 데이터 영역 비우기
for r in range(FIRST, LAST + 1):
    for c in range(1, 9):
        ws.cell(row=r, column=c).value = None

# 다시 쓰기 (순번 재부여)
r = FIRST
for i, data in enumerate(merged, start=1):
    ws.cell(row=r, column=1, value=f"{i:04d}")._style = STYLE[1]
    for j, v in enumerate(data):
        cell = ws.cell(row=r, column=2 + j)
        cell.value = v
        cell._style = STYLE[2 + j]
    r += 1
NEWLAST = r - 1

ws["A2"] = "최종 수정 일자: 2026-08-25"
wb.save(OUT)
print("saved:", OUT)
print(f"미사용 시트: {FIRST}~{NEWLAST}행 ({NEWLAST-FIRST+1}건)  [기존 {LAST-FIRST+1} + 신규 9]")
