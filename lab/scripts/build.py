# -*- coding: utf-8 -*-
"""CMSL 자산관리대장 v2.0 - 사용자 지정 구성"""
import os, sys
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.utils import get_column_letter
from openpyxl.comments import Comment
import data as D

FONT = "맑은 고딕"
NAVY = "1F3864"
HEADFILL  = PatternFill("solid", fgColor="D9E2F3")
INPUTFILL = PatternFill("solid", fgColor="FFF2CC")
BADFILL   = PatternFill("solid", fgColor="FCE4E4")
WARNFILL  = PatternFill("solid", fgColor="FFF7E0")
OKFILL    = PatternFill("solid", fgColor="E2EFDA")
BANDFILL  = PatternFill("solid", fgColor="F5F7FB")
TITLEFONT = Font(name=FONT, size=16, bold=True, color=NAVY)
SUBFONT   = Font(name=FONT, size=9, italic=True, color="808080")
HFONT     = Font(name=FONT, size=10, bold=True, color=NAVY)
BFONT     = Font(name=FONT, size=10)
BOLD      = Font(name=FONT, size=10, bold=True)
IDFONT    = Font(name=FONT, size=10, bold=True, color="1F3864")
thin = Side(style="thin", color="BFBFBF")
BOX = Border(left=thin, right=thin, top=thin, bottom=thin)
CEN = Alignment(horizontal="center", vertical="center")
LEF = Alignment(horizontal="left", vertical="center", wrap_text=True)
TOP = Alignment(horizontal="left", vertical="top", wrap_text=True)

wb = openpyxl.Workbook(); wb.remove(wb.active)

def sheet(name, title, subtitle):
    ws = wb.create_sheet(name)
    ws.sheet_view.showGridLines = False
    ws["A1"] = title; ws["A1"].font = TITLEFONT
    ws["A2"] = subtitle; ws["A2"].font = SUBFONT
    return ws

def header(ws, row, cols):
    for i,(h,w) in enumerate(cols, start=1):
        c = ws.cell(row=row, column=i, value=h)
        c.font = HFONT; c.fill = HEADFILL; c.alignment = CEN; c.border = BOX
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.row_dimensions[row].height = 32

def put(ws, row, values, aligns=None, band=False):
    for i,v in enumerate(values, start=1):
        c = ws.cell(row=row, column=i, value=v)
        c.font = BFONT; c.border = BOX
        c.alignment = aligns[i-1] if aligns and i-1 < len(aligns) else CEN
        if band: c.fill = BANDFILL
    ws.row_dimensions[row].height = 19

def mark(ws, row, col, state):
    f = {"고장":BADFILL, "확인필요":WARNFILL, "수리완료":OKFILL}.get(state)
    if f: ws.cell(row=row, column=col).fill = f

def seq(n): return f"{n:04d}"
def anum(b,c,n): return f"CMSL-{b}-{c}-{n:03d}"

STATE_DV = '"사용중,미사용(보관),고장,수리완료,확인필요,폐기"'
YN_DV    = '"O,X,확인필요"'

# =====================================================================
# 자산번호 부여 (v2.0 커밋본과 동일한 채번 순서 유지)
# =====================================================================
def specof(name):
    return D.SPEC.get(name, ("", "", "", ""))

PC_ROWS, MON_ROWS, NB_ROWS, PR_ROWS, WS_ROWS, UNUSED = [], [], [], [], [], []

# --- 기계관 ---
p = m = 0
for user, st, reg, note, mons in D.GIGYE_SETS:
    p += 1
    cpu, gpu, ram, sto = specof(user)
    PC_ROWS.append(dict(loc="기계관", user=user, dev="본체", no=anum("M","PC",p), ser="-",
                        reg=reg, cpu=cpu, gpu=gpu, ram=ram, sto=sto, st=st, note=note))
    for k,(ser, mreg, mnote) in enumerate(mons, start=1):
        m += 1
        PC_ROWS.append(dict(loc="기계관", user=user, dev=f"모니터 {k}", no=anum("M","MN",m), ser=ser,
                            reg=mreg, cpu="", gpu="", ram="", sto="", st=st if st!="고장" else "사용중",
                            note=mnote))
for ser, mreg, st, note in D.GIGYE_SPARE_MON:
    m += 1
    UNUSED.append(dict(kind="모니터", loc="기계관", dev="모니터", no=anum("M","MN",m), ser=ser,
                       qty=1, reg=mreg, st=st, note=note))
for k,(ser, reg, st, note) in enumerate(D.GIGYE_NB, start=1):
    NB_ROWS.append(dict(loc="기계관", kind="노트북", dev=f"노트북 {k}", no=anum("M","NB",k), ser=ser,
                        reg=reg, user="공용", st=st, note=note))
for k,w in enumerate(D.WS, start=1):
    WS_ROWS.append(dict(no=anum("M","WS",k), name=f"{w[0]} ({w[1]})", key=w[0], user=w[2] or "공용",
                        st=w[3], reg=w[4], dyna=w[5], abq=w[6], nas=w[7], vs=w[8], cat=w[9],
                        etc=w[10], note=w[11]))

# --- 연구동 ---
p = m = 0
for user, st, reg, note, mons in D.YEONGU_SETS:
    p += 1
    cpu, gpu, ram, sto = specof(user)
    PC_ROWS.append(dict(loc="연구동", user=user, dev="본체", no=anum("R","PC",p), ser="-",
                        reg=reg, cpu=cpu, gpu=gpu, ram=ram, sto=sto, st=st, note=note))
    for k,(ser, mreg, mnote) in enumerate(mons, start=1):
        m += 1
        PC_ROWS.append(dict(loc="연구동", user=user, dev=f"모니터 {k}", no=anum("R","MN",m), ser=ser,
                            reg=mreg, cpu="", gpu="", ram="", sto="", st="사용중", note=mnote))
for dev, ser, reg, st, note in D.YEONGU_SPARE:
    if dev == "본체":
        p += 1
        UNUSED.append(dict(kind="본체", loc="연구동", dev="본체", no=anum("R","PC",p), ser=ser or "-",
                           qty=1, reg=reg, st=st,
                           note=note + " / 사양 시트 0018(이전 김예은)·0019(이전 김솔미)와 불일치 - 실물 확인 필요"))
    else:
        m += 1
        UNUSED.append(dict(kind="모니터", loc="연구동", dev="모니터", no=anum("R","MN",m), ser=ser,
                           qty=1, reg=reg, st=st, note=note))
for k,(ser, reg, st, note) in enumerate(D.YEONGU_NB, start=1):
    NB_ROWS.append(dict(loc="연구동", kind="노트북", dev=f"노트북 {k}", no=anum("R","NB",k), ser=ser,
                        reg=reg, user="공용", st=st, note=note))
for dev, ser, reg, st, note in D.YEONGU_ETC:
    if dev == "모니터":
        m += 1
        NB_ROWS.append(dict(loc="연구동", kind="모니터(공용)", dev="공용 모니터", no=anum("R","MN",m),
                            ser=ser, reg=reg, user="공용", st=st, note=note))
    else:
        NB_ROWS.append(dict(loc="연구동", kind="프린터", dev="프린터", no=anum("R","PR",1), ser=ser or "-",
                            reg=reg, user="공용", st=st, note=note))
for k,(kind, model, qty, note) in enumerate(D.SPARE_PARTS, start=1):
    UNUSED.append(dict(kind="부품", loc="(보관)", dev=f"{kind} · {model}", no=anum("X","SP",k), ser="-",
                       qty=qty, reg="확인필요", st="확인필요", note=note))

# =====================================================================
# 개인 PC 관리대장
# =====================================================================
ws = sheet("개인 PC 관리대장", "개인 PC 관리대장",
           f"본체·모니터를 사용자별로 정리하고 CMSL 내부 관리번호와 사양을 함께 기재했습니다.  |  최종 수정: {D.TODAY}")
header(ws, 4, [("순번",7),("사용 공간",10),("사용자",14),("장비",11),("CMSL 내부 관리번호",20),
               ("시리얼 넘버",34),("자산등록여부",12),("CPU",30),("GPU",24),("RAM",9),
               ("저장공간",11),("상태",12),("특이사항",46)])
r = 5; n = 0; band = False; prev = None
for x in PC_ROWS:
    if x["user"] != prev:
        band = not band; prev = x["user"]
    n += 1
    put(ws, r, [seq(n), x["loc"], x["user"], x["dev"], x["no"], x["ser"], x["reg"],
                x["cpu"], x["gpu"], x["ram"], x["sto"], x["st"], x["note"]],
        aligns=[CEN,CEN,CEN,CEN,CEN,LEF,CEN,LEF,LEF,CEN,CEN,CEN,LEF], band=band)
    ws.cell(row=r, column=5).font = IDFONT
    if x["dev"] == "본체": ws.cell(row=r, column=3).font = BOLD
    mark(ws, r, 12, x["st"])
    r += 1
PC_FIRST, PC_LAST = 5, r-1
ws.freeze_panes = "E5"
ws.auto_filter.ref = f"A4:M{PC_LAST}"
dv1 = DataValidation(type="list", formula1=STATE_DV, allow_blank=True)
dv2 = DataValidation(type="list", formula1=YN_DV, allow_blank=True)
ws.add_data_validation(dv1); ws.add_data_validation(dv2)
dv1.add(f"L{PC_FIRST}:L{PC_LAST}"); dv2.add(f"G{PC_FIRST}:G{PC_LAST}")
ws.cell(row=4, column=9).comment = Comment(
    "v1.6에는 GPU 모델명 없이 VRAM 용량만 적혀 있어 그대로 옮겼습니다.\n실사 때 장치관리자에서 모델명을 확인해 채워 주세요.", "CMSL")
ws.cell(row=PC_LAST+2, column=1,
        value="※ 미배정 본체·모니터는 '미사용 (PC·모니터·부품)' 시트로 옮겼습니다. 공용 노트북·프린터는 '노트북·프린터 관리대장' 시트에 있습니다.").font = SUBFONT
ws.cell(row=PC_LAST+3, column=1,
        value="※ 사용자 이름은 병합하지 않고 행마다 반복 기재했습니다. 필터·집계가 정상 동작하도록 하기 위함입니다.").font = SUBFONT

# =====================================================================
# Workstation 관리대장
# =====================================================================
ws = sheet("Workstation 관리대장", "Workstation 관리대장",
           f"워크스테이션·서버의 사용자, 설치 소프트웨어, 라이선스 상태를 정리했습니다.  |  최종 수정: {D.TODAY}")
header(ws, 4, [("순번",7),("장비",26),("CMSL 내부 관리번호",20),("사용자",24),
               ("LS-DYNA",12),("ABAQUS",26),("NASTRAN / PATRAN",19),("VISUAL STUDIO",20),
               ("CATIA",34),("Etc.",32),("자산등록여부",12),("상태",13),
               ("라이선스 리스크",14),("비고",40)])
RISK = {
 "SVR": ("확인필요","설치 SW 목록 미기재 - 실사 필요"),
 "ANS1":("높음","ABAQUS 2020 비정품 / CATIA 설치본 출처 불명 → 정품·교육용 전환 검토"),
 "ANS2":("높음","ABAQUS 6.13 비정품이며 재설치 필요 → 정품 확보 후 설치"),
 "ANS3":("중간","ABAQUS 2024 정품이나 라이선스 만료 → 갱신 필요"),
 "ANS4":("중간","HyperWorks 2022 비정품 → 정품·교육용 전환 검토"),
 "ANS5":("높음","ABAQUS 6.13 비정품 → 정품 확보 후 재설치"),
 "ANS6":("높음","ABAQUS 2018 비정품 / CATIA 실행 불가 → 정품 전환 및 CATIA 복구"),
 "ANS7":("확인필요","장비 고장으로 SW 상태 확인 불가"),
 "ANS8":("낮음","가상환경만 구성 - 필요 SW 확정 후 정품 설치"),
 "ANS9":("낮음","가상환경만 구성 - 필요 SW 확정 후 정품 설치"),
}
r = 5; n = 0
for x in WS_ROWS:
    n += 1
    risk, act = RISK[x["key"]]
    note = " / ".join([t for t in (x["note"], act) if t])
    put(ws, r, [seq(n), x["name"], x["no"], x["user"], x["dyna"], x["abq"], x["nas"], x["vs"],
                x["cat"], x["etc"], x["reg"], x["st"], risk, note],
        aligns=[CEN,CEN,CEN,LEF,CEN,LEF,LEF,LEF,LEF,LEF,CEN,CEN,CEN,LEF])
    ws.row_dimensions[r].height = 42
    ws.cell(row=r, column=3).font = IDFONT
    mark(ws, r, 12, x["st"])
    if risk == "높음":
        c = ws.cell(row=r, column=13); c.fill = BADFILL; c.font = Font(name=FONT, size=10, bold=True, color="C00000")
    elif risk in ("중간","확인필요"):
        ws.cell(row=r, column=13).fill = WARNFILL
    r += 1
WS_FIRST, WS_LAST = 5, r-1
ws.freeze_panes = "D5"
ws.auto_filter.ref = f"A4:N{WS_LAST}"
dv3 = DataValidation(type="list", formula1=STATE_DV, allow_blank=True)
dv4 = DataValidation(type="list", formula1=YN_DV, allow_blank=True)
ws.add_data_validation(dv3); ws.add_data_validation(dv4)
dv3.add(f"L{WS_FIRST}:L{WS_LAST}"); dv4.add(f"K{WS_FIRST}:K{WS_LAST}")
ws.cell(row=WS_LAST+2, column=1,
        value="※ v1.6의 '크랙' 표기를 '비정품'으로 바꿔 적었습니다. 비정품 소프트웨어는 교내 감사·저작권 문제로 이어질 수 있어 정품 또는 교육용 라이선스 전환을 권장합니다."
       ).font = Font(name=FONT, size=10, bold=True, color="C00000")
ws.cell(row=WS_LAST+3, column=1,
        value="※ ABAQUS·CATIA·MATLAB 등은 대학 단위 교육용 라이선스가 제공되는 경우가 많습니다. 학과 전산 담당자에게 보유 라이선스를 먼저 확인해 보세요.").font = SUBFONT
ws.cell(row=WS_LAST+4, column=1,
        value="※ 워크스테이션 전체는 기계관에 있습니다.").font = SUBFONT

# =====================================================================
# 노트북·프린터 관리대장
# =====================================================================
ws = sheet("노트북·프린터 관리대장", "노트북 · 프린터 관리대장",
           f"공용으로 쓰는 노트북, 프린터, 공용 모니터를 정리했습니다.  |  최종 수정: {D.TODAY}")
header(ws, 4, [("순번",7),("사용 공간",10),("구분",14),("장비",14),("CMSL 내부 관리번호",20),
               ("시리얼 넘버",30),("자산등록여부",12),("사용자 / 보관 담당",18),("상태",12),("특이사항",50)])
r = 5; n = 0
for x in NB_ROWS:
    n += 1
    put(ws, r, [seq(n), x["loc"], x["kind"], x["dev"], x["no"], x["ser"], x["reg"],
                x["user"], x["st"], x["note"]],
        aligns=[CEN,CEN,CEN,CEN,CEN,LEF,CEN,CEN,CEN,LEF])
    ws.cell(row=r, column=5).font = IDFONT
    ws.cell(row=r, column=8).fill = INPUTFILL
    mark(ws, r, 9, x["st"])
    r += 1
NB_FIRST, NB_LAST = 5, r-1
ws.freeze_panes = "E5"
ws.auto_filter.ref = f"A4:J{NB_LAST}"
dv5 = DataValidation(type="list", formula1=STATE_DV, allow_blank=True)
dv6 = DataValidation(type="list", formula1=YN_DV, allow_blank=True)
ws.add_data_validation(dv5); ws.add_data_validation(dv6)
dv5.add(f"I{NB_FIRST}:I{NB_LAST}"); dv6.add(f"G{NB_FIRST}:G{NB_LAST}")
ws.cell(row=NB_LAST+2, column=1,
        value="※ 노란색 칸: 공용 장비를 빌려 갈 때 사용자 이름을 적고, 반납하면 '공용'으로 되돌립니다.").font = SUBFONT
ws.cell(row=NB_LAST+3, column=1,
        value="※ v1.6에서 노트북·프린터의 자산등록 여부는 공란이었습니다. 실사 때 확인해 O 또는 X로 채워 주세요.").font = SUBFONT

# =====================================================================
# 미사용 (PC·모니터·부품)
# =====================================================================
ws = sheet("미사용 (PC·모니터·부품)", "미사용 (PC · 모니터 · 부품)",
           f"배정되지 않은 본체·모니터와 보관 중인 예비 부품입니다.  |  최종 수정: {D.TODAY}")
header(ws, 4, [("순번",7),("구분",10),("보관 위치",12),("장비 / 모델 · 사양",46),
               ("CMSL 내부 관리번호",20),("시리얼 넘버",30),("수량",7),("자산등록여부",12),
               ("상태",12),("활용 계획 / 특이사항",52)])
r = 5; n = 0
for x in UNUSED:
    n += 1
    put(ws, r, [seq(n), x["kind"], x["loc"], x["dev"], x["no"], x["ser"], x["qty"],
                x["reg"], x["st"], x["note"]],
        aligns=[CEN,CEN,CEN,LEF,CEN,LEF,CEN,CEN,CEN,LEF])
    ws.row_dimensions[r].height = 26
    ws.cell(row=r, column=5).font = IDFONT
    ws.cell(row=r, column=3).fill = INPUTFILL
    mark(ws, r, 9, x["st"])
    r += 1
UN_FIRST, UN_LAST = 5, r-1
tl = ws.cell(row=r, column=4, value="합계 (수량)"); tl.font = BOLD; tl.alignment = CEN; tl.fill = HEADFILL; tl.border = BOX
tv = ws.cell(row=r, column=7, value=f"=SUM(G{UN_FIRST}:G{UN_LAST})")
tv.font = BOLD; tv.alignment = CEN; tv.fill = HEADFILL; tv.border = BOX
ws.freeze_panes = "E5"
ws.auto_filter.ref = f"A4:J{UN_LAST}"
dv7 = DataValidation(type="list", formula1='"미사용(보관),사용됨,불량,확인필요,폐기"', allow_blank=True)
dv8 = DataValidation(type="list", formula1=YN_DV, allow_blank=True)
ws.add_data_validation(dv7); ws.add_data_validation(dv8)
dv7.add(f"I{UN_FIRST}:I{UN_LAST}"); dv8.add(f"H{UN_FIRST}:H{UN_LAST}")
ws.cell(row=r+2, column=1,
        value="※ 1 TB 저장장치 2개는 '고장·수리 대장' 3번(임재형 본체 하드디스크 오류) 대응에 바로 쓸 수 있습니다.").font = BFONT
ws.cell(row=r+3, column=1,
        value="※ DDR3 RAM(PC3-12800U)과 i7-4770·Z97 메인보드는 현행 신규 PC와 호환되지 않습니다. 구형 PC 예비용으로만 유효하며, 활용처가 없으면 폐기를 검토하세요.").font = SUBFONT
ws.cell(row=r+4, column=1,
        value="※ 노란색 칸(보관 위치)은 실사 때 채워 주세요.").font = SUBFONT

# =====================================================================
# 현황 요약
# =====================================================================
SPC = "'개인 PC 관리대장'"
SWS = "'Workstation 관리대장'"
SNB = "'노트북·프린터 관리대장'"
SUN = "'미사용 (PC·모니터·부품)'"
pB=f"{SPC}!$B${PC_FIRST}:$B${PC_LAST}"; pC=f"{SPC}!$C${PC_FIRST}:$C${PC_LAST}"
pD=f"{SPC}!$D${PC_FIRST}:$D${PC_LAST}"; pG=f"{SPC}!$G${PC_FIRST}:$G${PC_LAST}"
pL=f"{SPC}!$L${PC_FIRST}:$L${PC_LAST}"
wK=f"{SWS}!$K${WS_FIRST}:$K${WS_LAST}"; wL=f"{SWS}!$L${WS_FIRST}:$L${WS_LAST}"
wC=f"{SWS}!$C${WS_FIRST}:$C${WS_LAST}"
nB=f"{SNB}!$B${NB_FIRST}:$B${NB_LAST}"; nC=f"{SNB}!$C${NB_FIRST}:$C${NB_LAST}"
nG=f"{SNB}!$G${NB_FIRST}:$G${NB_LAST}"; nI=f"{SNB}!$I${NB_FIRST}:$I${NB_LAST}"
uB=f"{SUN}!$B${UN_FIRST}:$B${UN_LAST}"; uG=f"{SUN}!$G${UN_FIRST}:$G${UN_LAST}"
uH=f"{SUN}!$H${UN_FIRST}:$H${UN_LAST}"; uI=f"{SUN}!$I${UN_FIRST}:$I${UN_LAST}"

ws = sheet("현황 요약", "현재 사용 현황 요약",
           "모든 숫자는 앞의 4개 관리대장을 자동 집계합니다. 대장을 고치면 이 시트도 함께 바뀝니다.")
ws.column_dimensions["A"].width = 3
for col, w in zip("BCDEFGHI", [22,13,13,13,16,13,13,15]):
    ws.column_dimensions[col].width = w

def btitle(row, text):
    ws.cell(row=row, column=2, value=text).font = Font(name=FONT, size=12, bold=True, color=NAVY)

def hrow(row, labels, start=2):
    for j,h in enumerate(labels):
        c = ws.cell(row=row, column=start+j, value=h)
        c.font = HFONT; c.fill = HEADFILL; c.alignment = CEN; c.border = BOX
    ws.row_dimensions[row].height = 28

def cell(row, col, val, font=None, fill=None, fmt=None, align=CEN):
    c = ws.cell(row=row, column=col, value=val)
    c.font = font or BFONT; c.alignment = align; c.border = BOX
    if fill: c.fill = fill
    if fmt: c.number_format = fmt
    return c

# 표 1 - 운용 중 장비
btitle(4, "▌ 운용 중 장비 (위치 · 종류별)")
hrow(5, ["구분","본체","모니터","노트북","워크스테이션","프린터","합계"])
for i,loc in enumerate(["기계관","연구동"]):
    rr = 6+i
    cell(rr, 2, loc, font=BOLD)
    cell(rr, 3, f'=COUNTIFS({pB},$B{rr},{pD},"본체")')
    cell(rr, 4, f'=COUNTIFS({pB},$B{rr},{pD},"모니터*")+COUNTIFS({nB},$B{rr},{nC},"모니터(공용)")')
    cell(rr, 5, f'=COUNTIFS({nB},$B{rr},{nC},"노트북")')
    cell(rr, 6, f'=IF($B{rr}="기계관",COUNTA({wC}),0)')
    cell(rr, 7, f'=COUNTIFS({nB},$B{rr},{nC},"프린터")')
    cell(rr, 8, f"=SUM(C{rr}:G{rr})", font=BOLD, fill=HEADFILL)
cell(8, 2, "합계", font=BOLD, fill=HEADFILL)
for j in range(6):
    cell(8, 3+j, f"=SUM({get_column_letter(3+j)}6:{get_column_letter(3+j)}7)", font=BOLD, fill=HEADFILL)

# 표 2 - 미사용 / 보관
btitle(10, "▌ 미사용 · 보관")
hrow(11, ["구분","항목 수","수량 합계","메모"])
UMEMO = {"본체":"재배정 또는 예비기 등록 검토","모니터":"재배정 또는 폐기 검토","부품":"수리 시 우선 활용"}
for i,k in enumerate(["본체","모니터","부품"]):
    rr = 12+i
    cell(rr, 2, k, font=BOLD)
    cell(rr, 3, f'=COUNTIF({uB},$B{rr})')
    cell(rr, 4, f'=SUMIF({uB},$B{rr},{uG})')
    cell(rr, 5, UMEMO[k], align=LEF)
cell(15, 2, "합계", font=BOLD, fill=HEADFILL)
cell(15, 3, "=SUM(C12:C14)", font=BOLD, fill=HEADFILL)
cell(15, 4, "=SUM(D12:D14)", font=BOLD, fill=HEADFILL)
cell(15, 5, "", fill=HEADFILL, align=LEF)

# 표 3 - 상태별
STATES = ["사용중","미사용(보관)","고장","수리완료","확인필요"]
SMEMO = {"사용중":"", "미사용(보관)":"재배정 또는 폐기 검토", "고장":"→ '고장·수리 대장'에서 조치",
         "수리완료":"재발 여부 관찰", "확인필요":"→ 실물 확인 후 상태 확정"}
btitle(17, "▌ 상태별 현황 (4개 대장 합산)")
hrow(18, ["상태","건수","비율","메모"])
for i,s in enumerate(STATES):
    rr = 19+i
    c = cell(rr, 2, s, font=BOLD)
    n = cell(rr, 3, f'=COUNTIF({pL},$B{rr})+COUNTIF({wL},$B{rr})+COUNTIF({nI},$B{rr})+COUNTIF({uI},$B{rr})')
    cell(rr, 4, f'=IFERROR(C{rr}/$C$24,0)', fmt="0.0%")
    cell(rr, 5, SMEMO[s], align=LEF)
    if s == "고장": c.fill = BADFILL; n.fill = BADFILL
    if s == "확인필요": c.fill = WARNFILL; n.fill = WARNFILL
cell(24, 2, "합계 (자산 건수)", font=BOLD, fill=HEADFILL)
cell(24, 3, "=SUM(C19:C23)", font=BOLD, fill=HEADFILL)
cell(24, 4, "=IFERROR(C24/$C$24,0)", font=BOLD, fill=HEADFILL, fmt="0.0%")
cell(24, 5, "부품은 8개 항목을 1건씩 계산", fill=HEADFILL, align=LEF)

# 표 4 - 자산등록
btitle(26, "▌ 학교 자산등록 현황 (4개 대장 합산)")
hrow(27, ["등록 여부","건수","비율","메모"])
RMEMO = [("O","등록 완료"),("X","미등록 → 일괄 등록 신청 대상"),("확인필요","대장에 미기재 → 실사 시 확인")]
for i,(k,memo) in enumerate(RMEMO):
    rr = 28+i
    cell(rr, 2, k, font=BOLD)
    cell(rr, 3, f'=COUNTIF({pG},$B{rr})+COUNTIF({wK},$B{rr})+COUNTIF({nG},$B{rr})+COUNTIF({uH},$B{rr})')
    cell(rr, 4, f'=IFERROR(C{rr}/SUM($C$28:$C$30),0)', fmt="0.0%")
    cell(rr, 5, memo, align=LEF)

# 표 5 - 개인별
users = []
for x in PC_ROWS:
    if x["dev"] == "본체" and x["user"] not in users:
        users.append(x["user"])
users = sorted(users)
uloc = {x["user"]: x["loc"] for x in PC_ROWS if x["dev"] == "본체"}
btitle(33, "▌ 개인별 보유 현황")
hrow(34, ["사용자","사용 공간","본체","모니터","합계"])
for i,u in enumerate(users):
    rr = 35+i
    cell(rr, 2, u, font=BOLD)
    cell(rr, 3, uloc.get(u, ""))
    cell(rr, 4, f'=COUNTIFS({pC},$B{rr},{pD},"본체")')
    cell(rr, 5, f'=COUNTIFS({pC},$B{rr},{pD},"모니터*")')
    cell(rr, 6, f"=SUM(D{rr}:E{rr})", font=BOLD, fill=HEADFILL)
URLAST = 35+len(users)-1
cell(URLAST+1, 2, "합계", font=BOLD, fill=HEADFILL)
cell(URLAST+1, 3, "", fill=HEADFILL)
for j in range(3):
    cell(URLAST+1, 4+j, f"=SUM({get_column_letter(4+j)}35:{get_column_letter(4+j)}{URLAST})",
         font=BOLD, fill=HEADFILL)
ws.cell(row=URLAST+3, column=2,
        value="※ 워크스테이션은 여러 명이 함께 쓰므로 위 표에서 제외했습니다. 공동 사용자는 'Workstation 관리대장' 시트를 보세요."
       ).font = SUBFONT
SUMTOTAL_CELL = "'현황 요약'!$C$24"

# =====================================================================
# 고장 · 수리 대장
# =====================================================================
ws = sheet("고장·수리 대장", "고장 증상 및 수리 계획",
           "v1.6 수리 이력과 현재 고장 상태를 모았습니다. 노란색 칸은 담당자가 채워 넣는 항목입니다.")
header(ws, 4, [("연번",6),("CMSL 내부 관리번호",20),("장비",22),("사용 공간",10),("발생일",12),
               ("증상 (관측된 현상)",40),("추정 원인",30),("조치 방안",52),
               ("필요 부품 / 예상 비용",30),("우선순위",10),("현재 상태",12),("담당",14),("완료일",12)])
REPAIRS = [
 (1,"CMSL-M-WS-004","ANS3 (구: Comp_Ans8)","기계관","2025-07-03",
  "정전 이후 시스템이 종료된 채 부팅되지 않음. BIOS 오류 표시.",
  "정전에 의한 BIOS 설정 손상 / CMOS 배터리 방전 가능성",
  "① CMOS 배터리 교체 후 BIOS 초기화(Clear CMOS) → ② BIOS 재플래싱 → ③ 부팅 순서·RAID 설정 복원 → ④ 복구 후 UPS 연결",
  "CMOS 배터리(CR2032) 1개 / 1만원 미만","상","미해결","",""),
 (2,"CMSL-M-WS-008","ANS7 (구: Workstation 3)","기계관","2025-07-03",
  "PC 부팅 불가. 무상 수리 시 CPU 접촉 오류로 진단됨.",
  "CPU 쿨러 압력 불균형에 의한 소켓 접촉 불량 / 소켓 핀 변형 가능성",
  "① CPU 탈거 후 소켓 핀 육안 검사 → ② 서멀 재도포·쿨러 균등 체결 → ③ 최소 부팅 테스트(CPU+RAM 1개) → ④ 핀 변형 시 메인보드 교체 견적",
  "서멀 컴파운드 / 메인보드 교체 시 별도 견적","상","미해결","",""),
 (3,"CMSL-R-PC-001","임재형 본체","연구동","2025-05-27",
  "하드디스크 오류. 부팅 지연 및 저장장치 인식 불안정.",
  "HDD 배드섹터 / 수명 도달",
  "① 2025.07 구매한 하드로 교체 완료 여부 확인 → ② 미교체 시 즉시 교체 → ③ 교체 전 데이터 백업 → ④ 구 디스크 SMART 로그 확인 후 폐기 판정",
  "구매 완료분 사용, 부족 시 미사용 시트의 1 TB 저장장치 2개 활용","상","확인필요","",""),
 (4,"CMSL-M-WS-003","ANS2 (구: Comp_Ans7)","기계관","-",
  "ABAQUS ver.6.13이 정상 실행되지 않아 재설치가 필요한 상태.",
  "설치 파일 손상 / 비정품 설치본의 라이선스 모듈 오류",
  "① 정품 또는 교육용 라이선스 확보 후 재설치 → ② 기존 비정품 설치본 완전 제거 → ③ 해석 예제로 검증",
  "라이선스 비용 확인 필요","중","미해결","",""),
 (5,"CMSL-M-WS-004","ANS3 ABAQUS 라이선스","기계관","-",
  "ABAQUS 2024(정품)의 라이선스 기간이 만료되어 사용 불가.",
  "연간 라이선스 갱신 누락",
  "① 라이선스 만료일 확인 → ② 갱신 예산 신청 → ③ 갱신 후 라이선스 서버 등록 → ④ 만료 30일 전 알림 캘린더 등록",
  "연간 라이선스 갱신 비용","중","미해결","",""),
 (6,"CMSL-M-WS-007","ANS6 (구: Workstation 2)","기계관","-",
  "CATIA V5-6R2025가 실행되지 않음(v1.6 표기: '안 들어가짐').",
  "라이선스 서버 미연결 / 설치 손상 / OS 호환성",
  "① 오류 메시지 원문 기록 → ② 라이선스 서버 접속 확인 → ③ 재설치 → ④ 동일 버전이 정상 동작하는 ANS5와 설정 비교",
  "-","중","미해결","",""),
 (7,"CMSL-R-PC-010","이유빈 선생님 본체","연구동","2025-05-15",
  "CPU 과열로 인한 성능 저하 및 다운.",
  "쿨러 먼지 누적 / 서멀 컴파운드 경화",
  "완료(신진호·이윤상·박동휘 수리). 재발 방지를 위해 연 1회 내부 청소·서멀 재도포를 정기 점검 항목에 포함.",
  "서멀 컴파운드","하","완료","신진호, 이윤상, 박동휘","2025-05-15"),
 (8,"CMSL-R-PR-001","공용 프린터","연구동","2025-06-10",
  "이물질에 의한 얼라이먼트 센서 오류.",
  "용지 분진·이물질 유입",
  "완료(무상 수리). 재발 방지를 위해 분기 1회 내부 청소 및 권장 용지 사용 안내문 부착.",
  "무상 수리","하","완료","","2025-06-10"),
 (9,"CMSL-M-MN-018","미배정 모니터 (이전 김동협 사용)","기계관","-",
  "v1.6에서 사용자는 '미사용'인데 사용 현황은 'O'로 적혀 있어 실사용 여부 불명.",
  "대장 기재 오류 또는 미기록 재배정",
  "① 실물 위치 확인 → ② 사용 중이면 사용자 지정, 아니면 보관품으로 전환 → ③ 상태값 확정",
  "-","중","확인필요","",""),
 (10,"CMSL-R-PC-012","미배정 본체 (이전 Raza 사용)","연구동","-",
  "v1.6에서 사용자는 '미사용'인데 사용 현황은 'O'. 사양 시트와 이전 사용자 이력도 불일치.",
  "퇴소자 장비 반납 처리 미완료",
  "① 실물 확인 및 전원 점검 → ② 데이터 백업·초기화 → ③ 신규 인원 배정 또는 예비기 등록 → ④ 사양 재측정 후 대장 갱신",
  "-","중","확인필요","",""),
]
r = 5
for row in REPAIRS:
    put(ws, r, list(row), aligns=[CEN,CEN,LEF,CEN,CEN,LEF,LEF,LEF,LEF,CEN,CEN,CEN,CEN])
    ws.row_dimensions[r].height = 58
    ws.cell(row=r, column=2).font = IDFONT
    f = {"미해결":BADFILL,"확인필요":WARNFILL,"완료":OKFILL}.get(row[10])
    if f: ws.cell(row=r, column=11).fill = f
    if row[9] == "상":
        c = ws.cell(row=r, column=10); c.fill = BADFILL
        c.font = Font(name=FONT, size=10, bold=True, color="C00000")
    for col in (12, 13):
        ws.cell(row=r, column=col).fill = INPUTFILL
    r += 1
RP_LAST = r-1
ws.freeze_panes = "C5"
dvA = DataValidation(type="list", formula1='"상,중,하"', allow_blank=True)
dvB = DataValidation(type="list", formula1='"미해결,진행중,확인필요,완료"', allow_blank=True)
ws.add_data_validation(dvA); ws.add_data_validation(dvB)
dvA.add(f"J5:J{RP_LAST+15}"); dvB.add(f"K5:K{RP_LAST+15}")
ws.cell(row=RP_LAST+2, column=1,
        value="※ 우선순위 '상' 3건(ANS3 · ANS7 · 임재형 본체)은 연구 진행에 직접 지장을 주므로 먼저 처리하는 것을 권장합니다."
       ).font = Font(name=FONT, size=10, bold=True, color="C00000")
ws.cell(row=RP_LAST+3, column=1,
        value="※ 증상은 v1.6 기록을 그대로 옮긴 것이고, '추정 원인'과 '조치 방안'은 그 증상으로부터 도출한 제안입니다. 실물 점검으로 확정하세요.").font = SUBFONT

# =====================================================================
# 이름표 스티커
# =====================================================================
ws = sheet("이름표 스티커", "연구실 내부 관리번호 · 이름표 스티커",
           "번호 생성 규칙과 부착 규칙을 정의하고, 관리대장을 참조해 라벨 문구를 자동 생성합니다.")
ws.column_dimensions["A"].width = 6
for col, w in zip("BCDEFGH", [21,26,26,26,11,11,14]):
    ws.column_dimensions[col].width = w

def nline(row, text, bold=False, color=None, size=10, col=2):
    c = ws.cell(row=row, column=col, value=text)
    c.font = Font(name=FONT, size=size, bold=bold, color=color or "000000")
    c.alignment = TOP

nline(4, "▌ CMSL 내부 관리번호 생성 규칙", bold=True, color=NAVY, size=12)
nline(5, "형식:  CMSL - [위치] - [분류] - [일련번호 3자리]        예)  CMSL-M-PC-001", bold=True)
nline(6, "· CMSL = 연구실 식별자(고정)   · 위치: M = 기계관, R = 연구동, X = 보관/미배치")
nline(7, "· 분류: PC = 본체 · MN = 모니터 · NB = 노트북 · WS = 워크스테이션/서버 · PR = 프린터 등 주변기기 · SP = 예비부품")
nline(8, "· 일련번호는 위치·분류 조합별로 001부터 부여합니다. 폐기해도 번호는 재사용하지 않고 결번으로 남깁니다.")
nline(9, "· 장비가 다른 건물로 옮겨져도 번호는 바꾸지 않고 대장의 '사용 공간'만 수정합니다(번호는 장비 고유 ID).")
nline(10, "· 미사용으로 빠지거나 다시 배정되어도 번호는 그대로 유지하고, 해당 장비 행만 시트 사이를 옮깁니다.")
nline(11, "· 신규 장비는 해당 위치·분류의 마지막 번호 다음 번호를 부여하고 대장 맨 아래에 행을 추가합니다.")

nline(13, "▌ 스티커 제작 · 부착 규칙", bold=True, color=NAVY, size=12)
nline(14, "· 라벨 규격: 가로 50 mm × 세로 20 mm 내외의 방수(유포지/PET) 라벨. A4 라벨지(예: 폼텍 3×8칸)에 레이저 출력.")
nline(15, "· 라벨 문구는 3행 구성: (1행) 관리번호를 가장 크게, (2행) 장비명, (3행) 사용 공간 / 사용자.")
nline(16, "· 부착 전 알코올 솜으로 표면 기름기를 닦고, 곡면·통풍구·방열판 위는 피합니다.")
nline(17, "· 부착 후 아래 표의 '출력'·'부착 확인' 칸에 O를 적고, 부착일을 기록합니다.")
nline(18, "· 아래 표는 관리대장을 참조하므로, 대장을 수정하면 라벨 문구도 자동으로 갱신됩니다.")

header(ws, 20, [("연번",6),("라벨 1행 (관리번호)",21),("라벨 2행 (장비)",26),
                ("라벨 3행 (사용 공간 / 사용자)",26),("부착 위치",26),("출력",11),("부착 확인",11),("부착일",14)])
POSMAP = {"본체":"본체 전면 하단 우측","모니터":"모니터 후면 하단(스탠드 옆)","노트북":"상판 우측 하단",
          "워크스테이션":"전면 도어 상단 우측","프린터":"전면 조작부 옆","부품":"부품 봉투·박스 겉면"}
LABELS = []
for i in range(PC_FIRST, PC_LAST+1):
    dev = PC_ROWS[i-PC_FIRST]["dev"]
    LABELS.append((f"={SPC}!E{i}", f"={SPC}!D{i}", f'={SPC}!B{i}&" / "&{SPC}!C{i}',
                   POSMAP["본체" if dev == "본체" else "모니터"]))
for i in range(WS_FIRST, WS_LAST+1):
    LABELS.append((f"={SWS}!C{i}", f"={SWS}!B{i}", f'="기계관 / "&{SWS}!D{i}', POSMAP["워크스테이션"]))
for i in range(NB_FIRST, NB_LAST+1):
    kind = NB_ROWS[i-NB_FIRST]["kind"]
    key = "노트북" if kind == "노트북" else ("프린터" if kind == "프린터" else "모니터")
    LABELS.append((f"={SNB}!E{i}", f"={SNB}!D{i}", f'={SNB}!B{i}&" / "&{SNB}!H{i}', POSMAP[key]))
for i in range(UN_FIRST, UN_LAST+1):
    kind = UNUSED[i-UN_FIRST]["kind"]
    LABELS.append((f"={SUN}!E{i}", f"={SUN}!D{i}", f'={SUN}!C{i}&" / 미배정·보관"', POSMAP[kind]))
r = 21
for k,(f1, f2, f3, pos) in enumerate(LABELS, start=1):
    put(ws, r, [k, f1, f2, f3, pos, "", ""], aligns=[CEN,CEN,LEF,LEF,LEF,CEN,CEN])
    ws.cell(row=r, column=2).font = Font(name=FONT, size=11, bold=True)
    for col in (6, 7, 8):
        c = ws.cell(row=r, column=col); c.fill = INPUTFILL; c.border = BOX; c.alignment = CEN; c.font = BFONT
    r += 1
LB_LAST = r-1
ws.freeze_panes = "A21"
dvC = DataValidation(type="list", formula1='"O,X"', allow_blank=True)
ws.add_data_validation(dvC); dvC.add(f"F21:G{LB_LAST}")
ws.cell(row=LB_LAST+2, column=2,
        value="※ 인쇄할 때는 B~D열만 복사해 라벨 서식에 붙여넣거나, 워드 편지병합(데이터 원본: 이 시트)으로 출력하면 됩니다.").font = SUBFONT

# =====================================================================
# 개선 방안
# =====================================================================
ws = sheet("개선 방안", "앞으로의 개선 방안",
           "v1.6에서 확인된 문제점과 개선안입니다. 담당·목표 시점은 논의 후 채워 넣으세요.")
header(ws, 4, [("연번",6),("영역",16),("현황 · 문제점",56),("개선 방안",60),
               ("기대 효과",34),("우선순위",10),("담당",14),("목표 시점",14),("진행 상태",12)])
IMP = [
 (1,"관리번호",
  "v1.6의 순번은 0037이 두 번 부여되고 0035·0036이 결번이며, 번호가 아예 없는 행도 있습니다. 순번이 행 위치에 종속되어 장비를 식별하지 못합니다.",
  "CMSL-[위치]-[분류]-[일련번호] 형식의 고유 관리번호를 부여했습니다('이름표 스티커' 시트 규칙). 번호는 장비에 영구 귀속되며 행 순서·시트 이동과 무관합니다.",
  "장비 1대를 번호 하나로 특정할 수 있어 수리·인수인계·실사 기록이 서로 연결됩니다.","상","","",""),
 (2,"이름표 스티커",
  "장비에 식별 표시가 없어 대장의 행과 실물을 맞추려면 시리얼넘버를 일일이 확인해야 합니다.",
  "관리번호·장비명·위치/사용자 3행 라벨을 제작해 전 장비에 부착하고, 출력·부착 여부와 부착일을 기록합니다.",
  "실사 시간이 크게 줄고, 반납·재배정 시 장비 혼동이 사라집니다.","상","","",""),
 (3,"대장 통합",
  "'개인 PC 사양'과 '개인 PC 관리대장'이 따로 관리되어 명단이 어긋납니다. 이유빈 선생님 본체는 사양이 등록되어 있지 않고, 미배정 본체의 이전 사용자 이력도 두 시트가 서로 다릅니다.",
  "사양 시트를 없애고 CPU·GPU·RAM·저장공간을 '개인 PC 관리대장'에 합쳤습니다. 같은 정보를 두 곳에 적을 일이 없어집니다.",
  "장비 정보가 한 행에 모여 불일치가 구조적으로 발생하지 않습니다.","상","","",""),
 (4,"상태 표기",
  "사용자는 '미사용'인데 사용 현황은 'O'로 적힌 행이 2건 있습니다(기계관 모니터 1대, 연구동 본체 1대). O/X 두 값만으로는 고장·보관·수리완료를 구분할 수 없습니다.",
  "상태값을 사용중 / 미사용(보관) / 고장 / 수리완료 / 확인필요 / 폐기 6종으로 표준화하고 드롭다운으로 입력을 제한했습니다. 불명확한 2건은 '확인필요'로 남겼습니다.",
  "현황 집계가 자동으로 맞아떨어지고, 조치가 필요한 장비가 바로 눈에 띕니다.","상","","",""),
 (5,"사양 기재",
  "GPU 항목에 모델명이 아닌 VRAM 용량만 적혀 있습니다(예: '128 MB'는 내장 그래픽으로 추정). 저장공간도 합산 용량만 있어 SSD/HDD 구성을 알 수 없습니다.",
  "GPU는 [모델명 + VRAM], 저장장치는 [SSD 용량 / HDD 용량]으로 나눠 기입합니다. 실사 때 장치관리자·dxdiag 화면을 근거로 채웁니다.",
  "해석 작업 배분과 업그레이드 우선순위를 근거를 갖고 판단할 수 있습니다.","중","","",""),
 (6,"학교 자산등록",
  "학교 자산등록이 'X'인 장비가 많고, 노트북·프린터는 등록 여부 자체가 공란입니다.",
  "미등록 장비 목록을 뽑아 학과에 일괄 등록을 신청하고, 신규 구매 시 등록 완료를 검수 조건에 포함합니다.",
  "감사 대응 부담이 줄고, 분실·도난 시 책임 소재가 명확해집니다.","중","","",""),
 (7,"SW 라이선스",
  "워크스테이션 다수에 비정품 ABAQUS·HyperWorks가 설치되어 있고, ANS3의 ABAQUS 2024는 라이선스가 만료되었습니다.",
  "① 학과·대학 단위 교육용 라이선스 보유 현황 확인 → ② 정품 전환 로드맵 수립 → ③ 만료일을 공유 캘린더에 등록해 30일 전 알림 → ④ 전환 완료 전까지 비정품 설치본의 신규 확산 금지.",
  "저작권 리스크를 줄이고, 라이선스 만료로 해석이 중단되는 일을 예방합니다.","상","","",""),
 (8,"정전 대비",
  "ANS3가 2025.07.03 정전으로 BIOS 오류를 일으켜 현재 부팅되지 않습니다. 장시간 해석 중 정전은 결과 손실로 직결됩니다.",
  "워크스테이션·서버에 UPS를 도입하고 정전 시 자동 안전 종료를 설정합니다. 해석 잡은 재시작(restart) 파일을 주기적으로 남기도록 합니다.",
  "정전으로 인한 하드웨어 손상과 해석 재수행 비용을 줄입니다.","상","","",""),
 (9,"데이터 백업",
  "임재형 본체의 하드디스크 오류(2025.05.27)처럼 개인 PC 저장장치가 고장 나면 연구 데이터가 사라질 위험이 있습니다.",
  "연구 데이터는 공용 서버(SVR) 또는 학교 클라우드에 주 1회 이상 백업하도록 규칙을 정하고, 백업 여부를 정기 점검 항목에 넣습니다.",
  "저장장치 고장이 연구 일정에 미치는 영향을 최소화합니다.","상","","",""),
 (10,"예비 부품 활용",
  "미사용 부품 8종을 보관 중이지만 고장 대응 절차와 연결되어 있지 않아, 부품이 있어도 새로 구매하게 될 수 있습니다.",
  "고장 접수 시 '미사용 (PC·모니터·부품)' 시트를 먼저 확인하도록 절차에 명시하고, 부품을 쓰면 해당 행의 상태를 '사용됨'으로 바꿉니다.",
  "수리 비용과 대기 시간을 줄입니다.","중","","",""),
 (11,"정기 실사",
  "대장이 수시 갱신에만 의존해 실물과 기록의 차이가 쌓입니다.",
  "반기 1회(3월·9월) 전수 실사를 실시하고, 실사 때 상태·자산등록·라벨 부착 여부를 함께 점검합니다.",
  "기록과 실물의 차이가 반년 이상 방치되지 않습니다.","중","","",""),
 (12,"인수인계",
  "졸업·전출자의 장비 이력이 특이사항란에 '이전 OO 사용' 형태로 흩어져 있어 반납·재배정 경로를 추적하기 어렵습니다.",
  "인수인계 시 사용자를 갱신하고, 이전 사용자는 특이사항에 [YYYY-MM 이전 사용자: 성명] 형식으로 통일해 기록합니다. 반납 시 데이터 백업·초기화를 체크리스트로 확인합니다.",
  "장비 행방이 항상 추적 가능해지고, 초기화 누락으로 인한 데이터 유출을 막습니다.","중","","",""),
 (13,"공용 장비 대여",
  "공용 노트북 5대의 대여 기록이 없어 지금 누가 쓰고 있는지 알 수 없습니다.",
  "빌려 갈 때 '노트북·프린터 관리대장'의 사용자 칸에 이름을 적고 반납하면 '공용'으로 되돌립니다. 대여가 잦아지면 별도 대여 시트를 추가합니다.",
  "공용 장비 소재가 항상 파악되고 분실을 예방합니다.","하","","",""),
 (14,"파일 관리",
  "파일명에 버전(v1.6)을 붙여 수동 관리하고 있어 사본이 여러 개 돌아다닐 수 있습니다.",
  "공유 드라이브에 원본 1개만 두고 링크로 공유하며, 변경 이력은 '안내' 시트의 개정 이력에 한 줄씩 남깁니다.",
  "누가 어떤 버전을 보고 있는지 혼선이 사라집니다.","하","","",""),
]
r = 5
for row in IMP:
    put(ws, r, list(row), aligns=[CEN,CEN,LEF,LEF,LEF,CEN,CEN,CEN,CEN])
    ws.row_dimensions[r].height = 62
    if row[5] == "상":
        c = ws.cell(row=r, column=6); c.fill = BADFILL
        c.font = Font(name=FONT, size=10, bold=True, color="C00000")
    for col in (7, 8, 9):
        ws.cell(row=r, column=col).fill = INPUTFILL
    r += 1
IM_FIRST, IM_LAST = 5, r-1
ws.freeze_panes = "A5"
dvD = DataValidation(type="list", formula1='"상,중,하"', allow_blank=True)
dvE = DataValidation(type="list", formula1='"미착수,진행중,완료,보류"', allow_blank=True)
ws.add_data_validation(dvD); ws.add_data_validation(dvE)
dvD.add(f"F{IM_FIRST}:F{IM_LAST}"); dvE.add(f"I{IM_FIRST}:I{IM_LAST}")

# =====================================================================
# 안내 (표지)
# =====================================================================
ws = sheet("안내", "CMSL 연구실 자산관리대장 v2.0",
           f"CMSL PC 관리대장 v1.6을 재정리한 문서입니다.  |  최종 수정: {D.TODAY}")
ws.column_dimensions["A"].width = 4
for col, w in zip("BCDEFGHIJKLM", [24,26,40,16,14,12,12,12,12,14,16,30]):
    ws.column_dimensions[col].width = w

def gline(row, text, bold=False, color=None, size=10, col=2):
    c = ws.cell(row=row, column=col, value=text)
    c.font = Font(name=FONT, size=size, bold=bold, color=color or "000000")
    c.alignment = TOP

gline(4, "▌ 시트 구성", bold=True, color=NAVY, size=12)
for j,h in enumerate(["시트","내용","이렇게 쓰세요"]):
    c = ws.cell(row=5, column=2+j, value=h)
    c.font = HFONT; c.fill = HEADFILL; c.alignment = CEN; c.border = BOX
GUIDE = [
 ("개인 PC 관리대장","개인에게 배정된 본체·모니터와 사양","사용자·장비가 바뀌면 여기를 고칩니다."),
 ("Workstation 관리대장","워크스테이션·서버의 사용자와 설치 SW","SW 설치·라이선스 갱신 시 갱신합니다."),
 ("노트북·프린터 관리대장","공용 노트북·프린터·공용 모니터","빌려 갈 때 사용자 칸에 이름을 적습니다."),
 ("미사용 (PC·모니터·부품)","미배정 본체·모니터와 예비 부품","수리 전에 여기부터 확인합니다."),
 ("현황 요약","위 4개 대장의 자동 집계","숫자는 전부 수식입니다. 직접 고치지 마세요."),
 ("고장·수리 대장","고장 증상·추정 원인·조치 방안","고장이 나면 행을 추가하고 완료 시 상태를 바꿉니다."),
 ("이름표 스티커","관리번호 규칙과 라벨 문구 자동 생성","B~D열을 라벨 서식으로 출력합니다."),
 ("개선 방안","확인된 문제점과 개선안 14건","담당·목표 시점을 정해 채우고 진행 상태를 갱신합니다."),
]
r = 6
for g in GUIDE:
    for j,v in enumerate(g):
        c = ws.cell(row=r, column=2+j, value=v)
        c.font = BOLD if j == 0 else BFONT
        c.alignment = CEN if j == 0 else LEF
        c.border = BOX
    ws.row_dimensions[r].height = 20
    r += 1

gline(16, "▌ 범례 · 입력 규칙", bold=True, color=NAVY, size=12)
LEG = [("노란색 칸", INPUTFILL, "실사·점검 때 직접 채워 넣는 입력란입니다(담당 · 목표 시점 · 보관 위치 · 대여자 · 라벨 부착 등)."),
       ("빨간색 칸", BADFILL,  "고장 상태 또는 우선순위 '상'. 먼저 처리해야 할 항목입니다."),
       ("주황색 칸", WARNFILL, "기록이 서로 어긋나 실물 확인이 필요한 항목입니다."),
       ("초록색 칸", OKFILL,   "수리가 완료된 항목입니다.")]
for i,(lab, fill, desc) in enumerate(LEG):
    rr = 17+i
    c = ws.cell(row=rr, column=2, value=lab); c.fill = fill; c.font = BOLD; c.alignment = CEN; c.border = BOX
    gline(rr, desc, col=3)
gline(21, "· 상태·우선순위·O/X 칸은 드롭다운으로 값이 제한됩니다. 목록에 없는 값을 넣으면 집계가 어긋납니다.")
gline(22, "· '현황 요약' 시트 전체와 '이름표 스티커' 시트 B~D열에는 수식이 들어 있으니 직접 입력하지 마세요.")
gline(23, "· 사용자 이름은 셀을 병합하지 않고 행마다 반복 기재했습니다. 필터와 집계가 정상 동작하도록 하기 위함입니다.")

gline(25, "▌ 신규 장비 등록 예시 ('개인 PC 관리대장' 맨 아래에 이 형식으로 추가하세요)", bold=True, color=NAVY, size=12)
EXH = ["순번","사용 공간","사용자","장비","CMSL 내부 관리번호","시리얼 넘버","자산등록여부",
       "CPU","GPU","RAM","저장공간","상태","특이사항"]
for j,h in enumerate(EXH):
    c = ws.cell(row=26, column=2+j, value=h)
    c.font = HFONT; c.fill = HEADFILL; c.alignment = CEN; c.border = BOX
EXV = ["0078","연구동","홍길동","본체","CMSL-R-PC-013","-","O",
       "AMD Ryzen 7 9700X 8-core","GeForce RTX 4060 (VRAM 8 GB)","64 GB","SSD 1 TB + HDD 2 TB",
       "사용중","2026-09-01 신규 구매 / 학교 자산등록 완료"]
for j,v in enumerate(EXV):
    c = ws.cell(row=27, column=2+j, value=v)
    c.font = BFONT; c.alignment = LEF if j in (7,8,10,12) else CEN
    c.border = BOX; c.fill = PatternFill("solid", fgColor="F2F2F2")
ws.row_dimensions[27].height = 30
gline(28, "※ 위 행은 형식을 보여 주는 예시입니다. 실제 장비가 아니므로 대장에 옮기지 말고 형식만 참고하세요.", size=9)
ws.cell(row=28, column=2).font = SUBFONT

gline(30, "▌ 한눈에 보기", bold=True, color=NAVY, size=12)
SUMROWS = [
 ("전체 자산 건수", "='현황 요약'!$C$24"),
 ("운용 중 장비", "='현황 요약'!$H$8"),
 ("사용 중", "='현황 요약'!$C$19"),
 ("고장", "='현황 요약'!$C$21"),
 ("실물 확인 필요", "='현황 요약'!$C$23"),
 ("학교 자산 미등록", "='현황 요약'!$C$29"),
 ("미사용·보관 수량", "='현황 요약'!$D$15"),
 ("개선 과제 (우선순위 '상')", f"=COUNTIF('개선 방안'!$F${IM_FIRST}:$F${IM_LAST},\"상\")"),
]
for i,(lab, f) in enumerate(SUMROWS):
    rr = 31+i
    c = ws.cell(row=rr, column=2, value=lab)
    c.font = BOLD; c.alignment = LEF; c.border = BOX; c.fill = HEADFILL
    n = ws.cell(row=rr, column=3, value=f)
    n.font = Font(name=FONT, size=11, bold=True, color=NAVY); n.alignment = CEN; n.border = BOX

gline(41, "▌ 개정 이력", bold=True, color=NAVY, size=12)
for j,h in enumerate(["버전","일자","변경 내용","작성"]):
    c = ws.cell(row=42, column=2+j, value=h)
    c.font = HFONT; c.fill = HEADFILL; c.alignment = CEN; c.border = BOX
HIST = [
 ("v1.6","2026-02-23 / 2026-08-24",
  "기존 4개 시트(개인 PC 사양 · 개인 PC 관리대장 · Workstation 관리대장 · 미사용 부품)",""),
 ("v2.0", D.TODAY,
  "CMSL 내부 관리번호 부여, 사양을 개인 PC 관리대장에 통합, 노트북·프린터 대장 분리, 미사용(PC·모니터·부품) 통합, 현황 요약 자동 집계, 고장·수리 대장 신설, 이름표 스티커 시트 신설, 개선 방안 14건 정리",""),
]
for i,h in enumerate(HIST):
    rr = 43+i
    for j,v in enumerate(h):
        c = ws.cell(row=rr, column=2+j, value=v)
        c.font = BFONT; c.alignment = CEN if j in (0,1,3) else LEF; c.border = BOX
        if j == 3: c.fill = INPUTFILL
    ws.row_dimensions[rr].height = 40

gline(46, "▌ 데이터 출처 및 작성 원칙", bold=True, color=NAVY, size=12)
gline(47, "· 장비 목록 · 시리얼넘버 · 사양 · 수리 이력 · 자산등록 여부는 모두 'CMSL PC 관리대장 v1.6'의 기재 내용을 그대로 옮긴 것입니다.")
gline(48, "· CMSL 내부 관리번호, 상태 구분, 라벨 규칙, 추정 원인, 조치 방안, 개선 방안은 v1.6에 없던 항목으로 이번에 새로 작성했습니다.")
gline(49, "· v1.6에서 서로 어긋나는 기록(예: 사용자는 '미사용'인데 사용 현황은 'O')은 임의로 정하지 않고 '확인필요'로 남겼습니다.")
gline(50, "· 담당자 이름과 목표 시점은 임의로 채우지 않았습니다(노란색 빈칸). 논의 후 기입하세요.")

wb.calculation.fullCalcOnLoad = True
wb.move_sheet("안내", offset=-(len(wb.sheetnames)-1))
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out.xlsx")
if len(sys.argv) > 1: OUT = sys.argv[1]
wb.save(OUT)
print("saved:", OUT)
print("sheets:", wb.sheetnames)
print(f"개인PC {PC_FIRST}-{PC_LAST} ({PC_LAST-PC_FIRST+1}행) / WS {WS_FIRST}-{WS_LAST} / NB {NB_FIRST}-{NB_LAST} / 미사용 {UN_FIRST}-{UN_LAST} / 라벨 {len(LABELS)}")
