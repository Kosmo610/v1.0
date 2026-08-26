# -*- coding: utf-8 -*-
"""CMSL 자산관리대장 - 4개 시트 구성"""
import os, sys
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
import data as D

FONT = "맑은 고딕"
NAVY = "1F3864"
HEADFILL = PatternFill("solid", fgColor="D9E2F3")
TITLEFONT = Font(name=FONT, size=15, bold=True, color=NAVY)
SUBFONT   = Font(name=FONT, size=9, color="808080")
HFONT     = Font(name=FONT, size=10, bold=True, color=NAVY)
BFONT     = Font(name=FONT, size=10)
IDFONT    = Font(name=FONT, size=10, bold=True, color=NAVY)
thin = Side(style="thin", color="BFBFBF")
BOX = Border(left=thin, right=thin, top=thin, bottom=thin)
CEN = Alignment(horizontal="center", vertical="center", wrap_text=True)

# --- 관리번호 채번: CMSL-<분류>-<2자리> ---
CNT = {"PC":0, "MN":0, "NB":0, "WS":0, "PR":0, "SP":0}
def nxt(cat):
    CNT[cat] += 1
    return f"CMSL-{cat}-{CNT[cat]:02d}"

wb = openpyxl.Workbook(); wb.remove(wb.active)

def sheet(name, title):
    ws = wb.create_sheet(name)
    ws.sheet_view.showGridLines = False
    ws["A1"] = title; ws["A1"].font = TITLEFONT
    ws["A2"] = f"최종 수정 일자: {D.TODAY}"; ws["A2"].font = SUBFONT
    return ws

def header(ws, cols, row=4):
    for i,(h,w) in enumerate(cols, start=1):
        c = ws.cell(row=row, column=i, value=h)
        c.font = HFONT; c.fill = HEADFILL; c.alignment = CEN; c.border = BOX
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.row_dimensions[row].height = 30

def put(ws, row, values, idcol=None):
    for i,v in enumerate(values, start=1):
        c = ws.cell(row=row, column=i, value=v)
        c.font = IDFONT if (idcol and i == idcol) else BFONT
        c.alignment = CEN; c.border = BOX

def seq(n): return f"{n:04d}"

# =====================================================================
# 1. 개인 PC 관리대장
# =====================================================================
ws = sheet("개인 PC 관리대장", "개인 PC 관리대장")
header(ws, [("순번",7),("사용자",14),("장비",11),("CMSL 내부 관리번호",19),("시리얼 넘버",34),
            ("자산등록여부",12),("CPU",29),("GPU",22),("RAM",9),("저장공간",11),("특이사항",50)])

NOTE_PC = {
 "임재형": "2025.05.27 하드디스크 오류 → 2025.07 하드 구매 / 교체 완료 여부 확인 필요",
 "이유빈 선생님": "2025.05.15 CPU 과열 → 신진호·이윤상·박동휘 수리 완료 / 사양 미확인",
 "박건호": "이전 김예지 사용 (본체 양도)",
 "이태혁": "이전 이유선 사용",
 "이현성": "이전 박동휘 사용",
 "김건호": "이전 신진호 사용",
}
def spec(name): return D.SPEC.get(name, ("", "", "", ""))

r = 5; n = 0
SETS = [(u, ms) for u, st, reg, note, ms in D.GIGYE_SETS] + \
       [(u, ms) for u, st, reg, note, ms in D.YEONGU_SETS]
REGS = {u: reg for u, st, reg, note, ms in D.GIGYE_SETS}
REGS.update({u: reg for u, st, reg, note, ms in D.YEONGU_SETS})

for user, mons in SETS:
    start = r
    cpu, gpu, ram, sto = spec(user)
    n += 1
    put(ws, r, [seq(n), user, "본체", nxt("PC"), "-", REGS[user], cpu, gpu, ram, sto,
                NOTE_PC.get(user, "-")], idcol=4)
    r += 1
    for k,(ser, mreg, mnote) in enumerate(mons, start=1):
        n += 1
        put(ws, r, [seq(n), None, f"모니터 {k}", nxt("MN"), ser, mreg, "", "", "", "",
                    mnote or "-"], idcol=4)
        r += 1
    if r - start > 1:
        ws.merge_cells(start_row=start, start_column=2, end_row=r-1, end_column=2)
    ws.cell(row=start, column=2).alignment = CEN
ws.freeze_panes = "A5"

# =====================================================================
# 2. Workstation 관리대장
# =====================================================================
ws = sheet("Workstation 관리대장", "Workstation 관리대장")
header(ws, [("순번",7),("장비",25),("사용자",24),("CMSL 내부 관리번호",19),
            ("LS-DYNA",12),("ABAQUS",26),("NASTRAN / PATRAN",18),("VISUAL STUDIO",20),
            ("CATIA",34),("Etc.",30),("자산등록여부",12),("비고",44)])
WSNOTE = {
 "SVR":  "사용 가능 / 설치 소프트웨어 미기재 - 확인 필요",
 "ANS1": "사용 가능",
 "ANS2": "사용 가능 / ABAQUS 6.13 재설치 필요",
 "ANS3": "고장 (시스템 종료) - 2025.07.03 정전으로 바이오스 오류, 무상 수리 이력 / ABAQUS 2024 라이선스 기간 만료",
 "ANS4": "사용 가능",
 "ANS5": "사용 가능",
 "ANS6": "사용 가능 / CATIA V5-6R2025 실행 불가",
 "ANS7": "고장 (PC 부팅 불가) - 2025.07.03 CPU 접촉 오류, 무상 수리 이력",
 "ANS8": "사용 가능",
 "ANS9": "사용 가능",
}
r = 5
for i,w in enumerate(D.WS, start=1):
    put(ws, r, [seq(i), f"{w[0]} ({w[1]})", w[2] or "공용", nxt("WS"),
                w[5], w[6], w[7], w[8], w[9], w[10], w[4], WSNOTE[w[0]]], idcol=4)
    r += 1
ws.freeze_panes = "A5"

# =====================================================================
# 3. 노트북 · 프린터 관리대장
# =====================================================================
ws = sheet("노트북,프린터 관리대장", "노트북 · 프린터 관리대장")
header(ws, [("순번",7),("사용자",14),("장비",16),("CMSL 내부 관리번호",19),
            ("시리얼 넘버",32),("자산등록여부",12),("특이사항",50)])
r = 5; n = 0
for k,(ser, reg, st, note) in enumerate(D.GIGYE_NB, start=1):
    n += 1
    put(ws, r, [seq(n), "공용", f"노트북 {n}", nxt("NB"), ser, reg, note or "-"], idcol=4)
    r += 1
for ser, reg, st, note in D.YEONGU_NB:
    n += 1
    put(ws, r, [seq(n), "공용", f"노트북 {n}", nxt("NB"), ser, reg or "확인필요", note or "-"], idcol=4)
    r += 1
for dev, ser, reg, st, note in D.YEONGU_ETC:
    n += 1
    if dev == "모니터":
        put(ws, r, [seq(n), "공용", "모니터 (공용)", nxt("MN"), ser, reg or "확인필요", note or "-"], idcol=4)
    else:
        put(ws, r, [seq(n), "공용", "프린터", nxt("PR"), ser or "-", reg or "확인필요",
                    "2025.06.10 이물질에 의한 얼라이먼트 센서 오류 → 무상 수리 완료"], idcol=4)
    r += 1
ws.merge_cells(start_row=5, start_column=2, end_row=r-1, end_column=2)
ws.cell(row=5, column=2).alignment = CEN
ws.freeze_panes = "A5"

# =====================================================================
# 4. 미사용 (PC, 모니터, 부품)
# =====================================================================
ws = sheet("미사용(PC,모니터,부품)", "미사용 (PC · 모니터 · 부품)")
header(ws, [("순번",7),("구분",11),("장비 / 모델 · 사양",42),("CMSL 내부 관리번호",19),
            ("시리얼 넘버",30),("수량",7),("자산등록여부",12),("특이사항",54)])
r = 5; n = 0
# 본체 → 모니터 → 부품 순으로 정렬
for dev, ser, reg, st, note in D.YEONGU_SPARE:
    if dev != "본체": continue
    n += 1
    put(ws, r, [seq(n), "본체", "본체", nxt("PC"), ser or "-", 1, reg,
                note + " / 사양 시트 0018(이전 김예은)·0019(이전 김솔미)와 불일치 - 실물 확인 필요"], idcol=4)
    r += 1
SPARE_MON = list(D.GIGYE_SPARE_MON) + [(ser, reg, st, note)
                                        for dev, ser, reg, st, note in D.YEONGU_SPARE if dev != "본체"]
for ser, reg, st, note in SPARE_MON:
    n += 1
    put(ws, r, [seq(n), "모니터", "모니터", nxt("MN"), ser, 1, reg, note or "-"], idcol=4)
    r += 1
for kind, model, qty, note in D.SPARE_PARTS:
    n += 1
    put(ws, r, [seq(n), "부품", f"{kind} · {model}", nxt("SP"), "-", qty, "확인필요", note or "-"], idcol=4)
    r += 1
ws.freeze_panes = "A5"

OUT = sys.argv[1] if len(sys.argv) > 1 else "out4.xlsx"
wb.save(OUT)
print("saved:", OUT)
print("sheets:", wb.sheetnames)
print("채번:", CNT)
