# -*- coding: utf-8 -*-
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.utils import get_column_letter
from openpyxl.comments import Comment
import data as D

FONT = "맑은 고딕"
NAVY   = "1F3864"
HEADFILL = PatternFill("solid", fgColor="D9E2F3")
TITLEFONT = Font(name=FONT, size=16, bold=True, color=NAVY)
SUBFONT   = Font(name=FONT, size=9, italic=True, color="808080")
HFONT     = Font(name=FONT, size=10, bold=True, color=NAVY)
BFONT     = Font(name=FONT, size=10)
BOLD      = Font(name=FONT, size=10, bold=True)
INPUTFILL = PatternFill("solid", fgColor="FFF2CC")   # 실사 시 채워 넣는 칸
BADFILL   = PatternFill("solid", fgColor="FCE4E4")   # 고장/이슈
WARNFILL  = PatternFill("solid", fgColor="FFF7E0")
OKFILL    = PatternFill("solid", fgColor="E2EFDA")
thin = Side(style="thin", color="BFBFBF")
BOX = Border(left=thin, right=thin, top=thin, bottom=thin)
C = Alignment(horizontal="center", vertical="center")
L = Alignment(horizontal="left", vertical="center", wrap_text=True)
LT = Alignment(horizontal="left", vertical="top", wrap_text=True)

wb = openpyxl.Workbook()
wb.remove(wb.active)

def sheet(name, title, subtitle=None):
    ws = wb.create_sheet(name)
    ws.sheet_view.showGridLines = False
    ws["A1"] = title; ws["A1"].font = TITLEFONT
    ws["A2"] = subtitle or f"CMSL 자산관리대장 v2.0  |  최종 수정: {D.TODAY}"
    ws["A2"].font = SUBFONT
    return ws

def header(ws, row, cols):
    for i, (h, w) in enumerate(cols, start=1):
        c = ws.cell(row=row, column=i, value=h)
        c.font = HFONT; c.fill = HEADFILL; c.alignment = C; c.border = BOX
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.row_dimensions[row].height = 30

def put(ws, row, values, aligns=None, fill=None):
    for i, v in enumerate(values, start=1):
        c = ws.cell(row=row, column=i, value=v)
        c.font = BFONT; c.border = BOX
        c.alignment = (aligns[i-1] if aligns and i-1 < len(aligns) else C)
        if fill: c.fill = fill
    ws.row_dimensions[row].height = 18

# =====================================================================
# 01. 자산 마스터  ── 내부 자산번호 부여
# =====================================================================
MASTER = []   # dict rows
def anum(bld, cat, n): return f"CMSL-{bld}-{cat}-{n:03d}"

def add(bld, cat, n, dev, user, state, serial, spec, reg, note, loc):
    MASTER.append(dict(no=anum(bld,cat,n), bld=loc, cat=CATNAME[cat], dev=dev, user=user,
                       state=state, serial=serial or "", spec=spec or "", reg=reg,
                       note=note or ""))

CATNAME = {"PC":"본체","MN":"모니터","NB":"노트북","WS":"워크스테이션/서버","PR":"프린터","SP":"예비부품"}

def specstr(name):
    s = D.SPEC.get(name)
    if not s: return ""
    return f"{s[0]} / RAM {s[2]} / 저장 {s[3]} / GPU {s[1]}"

# --- 기계관 ---
pc = mn = 0
for user, st, reg, note, mons in D.GIGYE_SETS:
    pc += 1
    add("M","PC",pc,"본체",user,st,"",specstr(user),reg,note,"기계관")
    for k,(ser,mreg,mnote) in enumerate(mons, start=1):
        mn += 1
        add("M","MN",mn,f"모니터 {k}",user,st,ser,"",mreg,mnote,"기계관")
for ser,mreg,st,note in D.GIGYE_SPARE_MON:
    mn += 1
    add("M","MN",mn,"모니터","(미배정)",st,ser,"",mreg,note,"기계관")
for k,(ser,reg,st,note) in enumerate(D.GIGYE_NB, start=1):
    add("M","NB",k,f"노트북 {k}","공용",st,ser,"",reg,note,"기계관")
for k,w in enumerate(D.WS, start=1):
    name,old,user,st,reg = w[0],w[1],w[2],w[3],w[4]
    add("M","WS",k,f"{name} ({old})",user or "공용",st,"","",reg,w[11],"기계관")

# --- 연구동 ---
pc = mn = 0
for user, st, reg, note, mons in D.YEONGU_SETS:
    pc += 1
    add("R","PC",pc,"본체",user,st,"",specstr(user),reg,note,"연구동")
    for k,(ser,mreg,mnote) in enumerate(mons, start=1):
        mn += 1
        add("R","MN",mn,f"모니터 {k}",user,st,ser,"",mreg,mnote,"연구동")
for dev,ser,reg,st,note in D.YEONGU_SPARE:
    if dev == "본체":
        pc += 1
        add("R","PC",pc,"본체","(미배정)",st,ser,"사양 시트 0018(이전 김예은)/0019(이전 김솔미)와 불일치 - 실물 확인 필요",reg,note,"연구동")
    else:
        mn += 1
        add("R","MN",mn,"모니터","(미배정)",st,ser,"",reg,note,"연구동")
for k,(ser,reg,st,note) in enumerate(D.YEONGU_NB, start=1):
    add("R","NB",k,f"노트북 {k}","공용",st,ser,"",reg,note,"연구동")
for dev,ser,reg,st,note in D.YEONGU_ETC:
    if dev == "모니터":
        mn += 1
        add("R","MN",mn,"모니터(공용)","공용",st,ser,"",reg,note,"연구동")
    else:
        add("R","PR",1,"프린터","공용",st,ser,"",reg,note,"연구동")
for k,(kind,model,qty,note) in enumerate(D.SPARE_PARTS, start=1):
    pass  # 예비부품은 별도 시트

ws = sheet("01.자산마스터", "01. 자산 마스터 대장",
           f"연구실 내부 자산번호 기준 통합 대장  |  총 {len(MASTER)}건  |  최종 수정: {D.TODAY}")
COLS = [("내부 자산번호",17),("위치",10),("분류",15),("장비명",20),("사용자",16),("상태",13),
        ("시리얼넘버",34),("주요 사양",46),("학교 자산등록",13),("라벨 부착",11),("최종 확인일",13),("비고",48)]
header(ws, 4, COLS)
r = 5
for m in MASTER:
    put(ws, r, [m["no"], m["bld"], m["cat"], m["dev"], m["user"], m["state"], m["serial"],
                m["spec"], m["reg"], "", "", m["note"]],
        aligns=[C,C,C,C,C,C,L,L,C,C,C,L])
    ws.cell(row=r, column=1).font = Font(name=FONT, size=10, bold=True)
    st = m["state"]
    if st == "고장":   ws.cell(row=r, column=6).fill = BADFILL
    elif st == "확인필요": ws.cell(row=r, column=6).fill = WARNFILL
    elif st == "수리완료": ws.cell(row=r, column=6).fill = OKFILL
    for col in (10, 11):
        ws.cell(row=r, column=col).fill = INPUTFILL
    r += 1
LAST = r - 1
ws.freeze_panes = "A5"
ws.auto_filter.ref = f"A4:L{LAST}"

dv_state = DataValidation(type="list", formula1='"사용중,미사용(보관),고장,수리완료,확인필요,폐기"', allow_blank=True)
dv_yn    = DataValidation(type="list", formula1='"O,X"', allow_blank=True)
ws.add_data_validation(dv_state); ws.add_data_validation(dv_yn)
dv_state.add(f"F5:F{LAST}"); dv_yn.add(f"I5:I{LAST}"); dv_yn.add(f"J5:J{LAST}")
ws.cell(row=4, column=10).comment = Comment(
    "실사 시 입력: 이름표 스티커를 실제로 부착했으면 O.\n노란색 칸은 모두 실사 때 채우는 입력란입니다.", "CMSL")

MASTER_REF = "'01.자산마스터'"

# =====================================================================
# 02. 사용 현황 (요약 대시보드)
# =====================================================================
ws = sheet("02.사용현황", "02. 현재 사용 현황 요약",
           "모든 수치는 '01.자산마스터' 시트를 자동 집계합니다. 마스터를 고치면 이 시트도 함께 바뀝니다.")
B = f"{MASTER_REF}!$B$5:$B${LAST}"   # 위치
Ccol = f"{MASTER_REF}!$C$5:$C${LAST}"  # 분류
F = f"{MASTER_REF}!$F$5:$F${LAST}"   # 상태
I = f"{MASTER_REF}!$I$5:$I${LAST}"   # 자산등록
E = f"{MASTER_REF}!$E$5:$E${LAST}"   # 사용자

ws.column_dimensions["A"].width = 3
for col, w in zip("BCDEFGHI", [20,12,12,12,20,12,12,14]):
    ws.column_dimensions[col].width = w

def block_title(row, text):
    c = ws.cell(row=row, column=2, value=text)
    c.font = Font(name=FONT, size=12, bold=True, color=NAVY)

CATS = ["본체","모니터","노트북","워크스테이션/서버","프린터"]
LOCS = ["기계관","연구동"]

# --- 표 1: 위치 x 분류 ---
block_title(4, "▌ 위치·장비 분류별 보유 수량")
hdr = ["구분"] + CATS + ["합계"]
for j,h in enumerate(hdr):
    c = ws.cell(row=5, column=2+j, value=h); c.font = HFONT; c.fill = HEADFILL; c.alignment = C; c.border = BOX
ws.row_dimensions[5].height = 30
for i,loc in enumerate(LOCS):
    rr = 6+i
    c = ws.cell(row=rr, column=2, value=loc); c.font = BOLD; c.alignment = C; c.border = BOX
    for j,cat in enumerate(CATS):
        cell = ws.cell(row=rr, column=3+j, value=f'=COUNTIFS({B},$B{rr},{Ccol},{get_column_letter(3+j)}$5)')
        cell.font = BFONT; cell.alignment = C; cell.border = BOX
    t = ws.cell(row=rr, column=3+len(CATS), value=f"=SUM(C{rr}:{get_column_letter(2+len(CATS))}{rr})")
    t.font = BOLD; t.alignment = C; t.border = BOX; t.fill = HEADFILL
rr = 6+len(LOCS)
c = ws.cell(row=rr, column=2, value="합계"); c.font = BOLD; c.alignment = C; c.border = BOX; c.fill = HEADFILL
for j in range(len(CATS)+1):
    cell = ws.cell(row=rr, column=3+j, value=f"=SUM({get_column_letter(3+j)}6:{get_column_letter(3+j)}{rr-1})")
    cell.font = BOLD; cell.alignment = C; cell.border = BOX; cell.fill = HEADFILL

# --- 표 2: 상태별 ---
STATES = ["사용중","미사용(보관)","고장","수리완료","확인필요"]
block_title(11, "▌ 상태별 현황")
for j,h in enumerate(["상태","수량","비율","메모"]):
    c = ws.cell(row=12, column=2+j, value=h); c.font = HFONT; c.fill = HEADFILL; c.alignment = C; c.border = BOX
MEMO = {"고장":"→ 03.고장수리 시트에서 조치","확인필요":"→ 실물 확인 후 상태 확정",
        "수리완료":"재발 여부 관찰","미사용(보관)":"재배정 또는 폐기 검토","사용중":""}
for i,s in enumerate(STATES):
    rr = 13+i
    c = ws.cell(row=rr, column=2, value=s); c.font = BFONT; c.alignment = C; c.border = BOX
    n = ws.cell(row=rr, column=3, value=f'=COUNTIF({F},$B{rr})'); n.font = BFONT; n.alignment = C; n.border = BOX
    p = ws.cell(row=rr, column=4, value=f'=IFERROR(C{rr}/$C${13+len(STATES)},0)')
    p.font = BFONT; p.alignment = C; p.border = BOX; p.number_format = "0.0%"
    m = ws.cell(row=rr, column=5, value=MEMO[s]); m.font = BFONT; m.alignment = L; m.border = BOX
    if s == "고장": c.fill = BADFILL; n.fill = BADFILL
    if s == "확인필요": c.fill = WARNFILL; n.fill = WARNFILL
rr = 13+len(STATES)
c = ws.cell(row=rr, column=2, value="합계"); c.font = BOLD; c.alignment = C; c.border = BOX; c.fill = HEADFILL
n = ws.cell(row=rr, column=3, value=f"=SUM(C13:C{rr-1})"); n.font = BOLD; n.alignment = C; n.border = BOX; n.fill = HEADFILL
p = ws.cell(row=rr, column=4, value=f"=IFERROR(C{rr}/$C${rr},0)"); p.font = BOLD; p.alignment = C; p.border = BOX; p.fill = HEADFILL; p.number_format="0.0%"
ws.cell(row=rr, column=5, value="전체 자산 건수").font = BFONT
ws.cell(row=rr, column=5).border = BOX; ws.cell(row=rr, column=5).alignment = L; ws.cell(row=rr,column=5).fill = HEADFILL

# --- 표 3: 학교 자산등록 ---
block_title(21, "▌ 학교 자산등록 현황")
for j,h in enumerate(["등록 여부","수량","비율","메모"]):
    c = ws.cell(row=22, column=2+j, value=h); c.font = HFONT; c.fill = HEADFILL; c.alignment = C; c.border = BOX
REG = [("O","등록 완료",""),("X","미등록","→ 일괄 등록 신청 대상"),("확인필요","대장에 미기재","→ 실사 시 확인")]
for i,(k,lab,memo) in enumerate(REG):
    rr = 23+i
    c = ws.cell(row=rr, column=2, value=k); c.font = BFONT; c.alignment = C; c.border = BOX
    n = ws.cell(row=rr, column=3, value=f'=COUNTIF({I},$B{rr})'); n.font = BFONT; n.alignment = C; n.border = BOX
    p = ws.cell(row=rr, column=4, value=f'=IFERROR(C{rr}/SUM($C$23:$C$25),0)')
    p.font = BFONT; p.alignment = C; p.border = BOX; p.number_format="0.0%"
    m = ws.cell(row=rr, column=5, value=f"{lab} {memo}"); m.font = BFONT; m.alignment = L; m.border = BOX

# --- 표 4: 사용자별 ---
users = []
for m in MASTER:
    u = m["user"]
    if u and u not in users and u not in ("공용","(미배정)"):
        users.append(u)
users = sorted(users)
block_title(28, "▌ 개인별 보유 현황 (본체·모니터)")
for j,h in enumerate(["사용자","위치","본체","모니터","합계"]):
    c = ws.cell(row=29, column=2+j, value=h); c.font = HFONT; c.fill = HEADFILL; c.alignment = C; c.border = BOX
userloc = {}
for m in MASTER:
    if m["cat"] == "본체" and m["user"] in users:
        userloc[m["user"]] = m["bld"]
for i,u in enumerate(users):
    rr = 30+i
    c = ws.cell(row=rr, column=2, value=u); c.font = BFONT; c.alignment = C; c.border = BOX
    c2 = ws.cell(row=rr, column=3, value=userloc.get(u,"")); c2.font = BFONT; c2.alignment = C; c2.border = BOX
    p1 = ws.cell(row=rr, column=4, value=f'=COUNTIFS({E},$B{rr},{Ccol},"본체")'); p1.font=BFONT; p1.alignment=C; p1.border=BOX
    p2 = ws.cell(row=rr, column=5, value=f'=COUNTIFS({E},$B{rr},{Ccol},"모니터")'); p2.font=BFONT; p2.alignment=C; p2.border=BOX
    p3 = ws.cell(row=rr, column=6, value=f"=SUM(D{rr}:E{rr})"); p3.font=BOLD; p3.alignment=C; p3.border=BOX; p3.fill=HEADFILL
ws.cell(row=30+len(users)+1, column=2,
        value="※ 공용 장비(노트북·워크스테이션·프린터)와 미배정 장비는 위 표에서 제외했습니다. 워크스테이션 공동 사용자는 '05.SW라이선스' 시트를 참고하세요."
       ).font = SUBFONT

# =====================================================================
# 03. 고장 / 수리 대장
# =====================================================================
ws = sheet("03.고장수리", "03. 고장 증상 및 수리 계획",
           "v1.6 수리 이력 + 현재 고장 상태를 통합했습니다. 노란색 칸은 담당자가 채워 넣는 항목입니다.")
COLS = [("연번",6),("내부 자산번호",17),("장비",22),("위치",10),("발생일",12),
        ("증상 (관측된 현상)",40),("추정 원인",30),("조치 방안",52),
        ("필요 부품 / 예상 비용",30),("우선순위",10),("현재 상태",13),("담당",12),("완료일",12)]
header(ws, 4, COLS)

REPAIRS = [
 # 연번, 자산번호, 장비, 위치, 발생일, 증상, 추정원인, 조치방안, 부품/비용, 우선순위, 상태, 담당, 완료일
 (1,"CMSL-M-WS-004","ANS3 (구: Comp_Ans8)","기계관","2025-07-03",
  "정전 이후 시스템이 종료된 채 부팅되지 않음. BIOS 오류 표시.",
  "정전에 의한 BIOS 설정 손상 / CMOS 배터리 방전 가능성",
  "① CMOS 배터리 교체 후 BIOS 초기화(Clear CMOS) → ② BIOS 재플래싱 → ③ 부팅 순서·RAID 설정 복원 → ④ 복구 후 UPS 연결 필수",
  "CMOS 배터리(CR2032) 1개 / 1만원 미만","상","미해결","","" ),
 (2,"CMSL-M-WS-008","ANS7 (구: Workstation 3)","기계관","2025-07-03",
  "PC 부팅 불가. 무상 수리 시 CPU 접촉 오류로 진단됨.",
  "CPU 쿨러 압력 불균형에 의한 소켓 접촉 불량 / 소켓 핀 변형 가능성",
  "① CPU 탈거 후 소켓 핀 육안 검사 → ② 서멀 재도포·쿨러 균등 체결 → ③ 최소 부팅 테스트(CPU+RAM 1개) → ④ 핀 변형 시 메인보드 교체 견적",
  "서멀 컴파운드 / 메인보드 교체 시 별도 견적","상","미해결","","" ),
 (3,"CMSL-R-PC-001","임재형 본체","연구동","2025-05-27",
  "하드디스크 오류. 부팅 지연 및 저장장치 인식 불안정.",
  "HDD 배드섹터 / 수명 도달",
  "① 2025.07 구매한 하드로 교체 완료 여부 확인 → ② 미교체 시 즉시 교체 → ③ 교체 전 데이터 백업 → ④ 구 디스크 SMART 로그 확인 후 폐기 판정",
  "구매 완료분 사용, 부족 시 '06.미사용부품'의 1 TB 저장장치 2개 활용 가능","상","확인필요","","" ),
 (4,"CMSL-M-WS-003","ANS2 (구: Comp_Ans7)","기계관","-",
  "ABAQUS ver.6.13이 정상 실행되지 않아 재설치가 필요한 상태.",
  "설치 파일 손상 / 비정품 설치본의 라이선스 모듈 오류",
  "① 정품 또는 교육용 라이선스 확보 후 재설치 → ② 기존 비정품 설치본 완전 제거 → ③ 해석 예제로 검증",
  "라이선스 비용 확인 필요","중","미해결","","" ),
 (5,"CMSL-M-WS-004","ANS3 ABAQUS 라이선스","기계관","-",
  "ABAQUS 2024(정품)의 라이선스 기간이 만료되어 사용 불가.",
  "연간 라이선스 갱신 누락",
  "① 라이선스 만료일 확인 → ② 갱신 예산 신청 → ③ 갱신 후 라이선스 서버 등록 → ④ 만료 30일 전 알림 캘린더 등록",
  "연간 라이선스 갱신 비용","중","미해결","","" ),
 (6,"CMSL-M-WS-007","ANS6 (구: Workstation 2)","기계관","-",
  "CATIA V5-6R2025가 실행되지 않음(\"안 들어가짐\").",
  "라이선스 서버 미연결 / 설치 손상 / OS 호환성",
  "① 오류 메시지 원문 기록 → ② 라이선스 서버 접속 확인 → ③ 재설치 → ④ 동일 버전이 정상 동작하는 ANS5와 설정 비교",
  "-","중","미해결","","" ),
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
  "대장상 사용자는 '미사용'이나 사용 현황은 'O'로 표기되어 실사용 여부 불명.",
  "대장 기재 오류 또는 미기록 재배정",
  "① 실물 위치 확인 → ② 사용 중이면 사용자 지정, 아니면 보관품으로 전환 → ③ 마스터 상태값 확정",
  "-","중","확인필요","","" ),
 (10,"CMSL-R-PC-012","미배정 본체 (이전 Raza 사용)","연구동","-",
  "대장상 사용자는 '미사용'이나 사용 현황은 'O'. 사양 시트와 이전 사용자 이력도 불일치.",
  "퇴소자 장비 반납 처리 미완료",
  "① 실물 확인 및 전원 점검 → ② 데이터 백업·초기화 → ③ 신규 인원 배정 또는 예비기로 등록 → ④ 사양 재측정 후 마스터 갱신",
  "-","중","확인필요","","" ),
]
r = 5
for row in REPAIRS:
    put(ws, r, list(row), aligns=[C,C,L,C,C,L,L,L,L,C,C,C,C])
    ws.row_dimensions[r].height = 58
    stt = row[10]
    fill = {"미해결":BADFILL,"확인필요":WARNFILL,"완료":OKFILL}.get(stt)
    if fill:
        ws.cell(row=r, column=11).fill = fill
    if row[9] == "상":
        ws.cell(row=r, column=10).fill = BADFILL
        ws.cell(row=r, column=10).font = Font(name=FONT, size=10, bold=True, color="C00000")
    for col in (12, 13):
        ws.cell(row=r, column=col).fill = INPUTFILL
    r += 1
RLAST = r-1
ws.freeze_panes = "A5"
dv_pri = DataValidation(type="list", formula1='"상,중,하"', allow_blank=True)
dv_rst = DataValidation(type="list", formula1='"미해결,진행중,확인필요,완료"', allow_blank=True)
ws.add_data_validation(dv_pri); ws.add_data_validation(dv_rst)
dv_pri.add(f"J5:J{RLAST+20}"); dv_rst.add(f"K5:K{RLAST+20}")

ws.cell(row=RLAST+2, column=2,
        value="※ 우선순위 '상' = 연구 진행에 직접 지장을 주는 장비. 위 3건(ANS3 · ANS7 · 임재형 본체)을 먼저 처리하는 것을 권장합니다."
       ).font = Font(name=FONT, size=10, bold=True, color="C00000")
ws.cell(row=RLAST+3, column=2,
        value="※ 증상·원인은 v1.6 대장의 기록을 근거로 정리했으며, '추정 원인'과 '조치 방안'은 기록된 증상으로부터 도출한 제안입니다. 실물 점검으로 확정하세요."
       ).font = SUBFONT

# =====================================================================
# 04. 이름표 스티커 (라벨 출력용)
# =====================================================================
ws = sheet("04.라벨출력", "04. 연구실 내부 번호 · 이름표 스티커",
           "번호 체계와 라벨 부착 규칙을 정의하고, '01.자산마스터'를 그대로 참조해 라벨 문구를 자동 생성합니다.")

def note_line(row, col, text, bold=False, color=None, size=10):
    c = ws.cell(row=row, column=col, value=text)
    c.font = Font(name=FONT, size=size, bold=bold, color=color or "000000")
    c.alignment = LT
    return c

ws.column_dimensions["A"].width = 6
for col, w in zip("BCDEFGHI", [19,16,19,26,26,24,11,11]):
    ws.column_dimensions[col].width = w

note_line(4, 2, "▌ 내부 자산번호 생성 규칙", bold=True, color=NAVY, size=12)
note_line(5, 2, "형식:  CMSL - [위치] - [분류] - [일련번호 3자리]        예)  CMSL-M-PC-001", bold=True)
note_line(6, 2, "· CMSL = 연구실 식별자(고정)   · 위치: M = 기계관, R = 연구동, X = 보관/미배치")
note_line(7, 2, "· 분류: PC = 본체 · MN = 모니터 · NB = 노트북 · WS = 워크스테이션/서버 · PR = 프린터 등 주변기기 · SP = 예비부품")
note_line(8, 2, "· 일련번호: 위치·분류 조합별로 001부터 순차 부여. 폐기해도 번호는 재사용하지 않고 결번으로 남깁니다.")
note_line(9, 2, "· 장비가 다른 건물로 이동하면 번호를 바꾸지 않고 마스터의 '위치'만 수정합니다(번호는 장비의 고유 ID).")
note_line(10, 2, "· 신규 장비는 해당 위치·분류의 마지막 번호 다음 번호를 부여하고, 마스터 맨 아래에 행을 추가합니다.")

note_line(12, 2, "▌ 스티커 제작 · 부착 규칙", bold=True, color=NAVY, size=12)
note_line(13, 2, "· 라벨 규격: 가로 50 mm × 세로 20 mm 내외의 방수(유포지/PET) 라벨. A4 라벨지(예: 폼텍 3×8칸)에 레이저 출력.")
note_line(14, 2, "· 라벨 문구는 3행 구성: (1행) 자산번호를 가장 크게, (2행) 분류·장비명, (3행) 위치 / 사용자.")
note_line(15, 2, "· 부착 전 알코올 솜으로 표면 기름기를 닦고, 곡면·통풍구·방열판 위는 피합니다.")
note_line(16, 2, "· 부착 후 '01.자산마스터'의 [라벨 부착] 칸에 O, [최종 확인일]에 부착일을 기록합니다.")
note_line(17, 2, "· 아래 표의 라벨 문구는 마스터를 참조하므로, 마스터를 수정하면 라벨도 자동으로 갱신됩니다.")

header(ws, 19, [("연번",6),("내부 자산번호",19),("분류",16),("라벨 1행 (번호)",19),
                ("라벨 2행 (장비)",26),("라벨 3행 (위치 / 사용자)",26),("부착 위치",24),
                ("출력",11),("부착 확인",11)])
POS = ('=IF(C{r}="본체","본체 전면 하단 우측",'
       'IF(C{r}="모니터","모니터 후면 하단(스탠드 옆)",'
       'IF(C{r}="노트북","상판 우측 하단",'
       'IF(C{r}="워크스테이션/서버","전면 도어 상단 우측",'
       'IF(C{r}="프린터","전면 조작부 옆","본체 전면 하단 우측"))))))')
r = 20
for i in range(len(MASTER)):
    src = 5 + i
    put(ws, r, [i+1,
                f"={MASTER_REF}!A{src}",
                f"={MASTER_REF}!C{src}",
                f"={MASTER_REF}!A{src}",
                f'={MASTER_REF}!C{src}&" "&{MASTER_REF}!D{src}',
                f'={MASTER_REF}!B{src}&" / "&{MASTER_REF}!E{src}',
                POS.format(r=r),
                "", ""],
        aligns=[C,C,C,C,L,L,L,C,C])
    ws.cell(row=r, column=4).font = Font(name=FONT, size=11, bold=True)
    for col in (8, 9):
        ws.cell(row=r, column=col).fill = INPUTFILL
    r += 1
LBLLAST = r-1
ws.freeze_panes = "A20"
dv_yn2 = DataValidation(type="list", formula1='"O,X"', allow_blank=True)
ws.add_data_validation(dv_yn2); dv_yn2.add(f"H20:I{LBLLAST}")
ws.cell(row=LBLLAST+2, column=2,
        value="※ 라벨 인쇄 시 D~F열만 복사해 라벨 서식으로 붙여넣거나, 워드 편지병합(데이터 원본: 이 시트)으로 출력하면 됩니다."
       ).font = SUBFONT

# =====================================================================
# 05. 워크스테이션 SW / 라이선스
# =====================================================================
ws = sheet("05.SW라이선스", "05. 워크스테이션 소프트웨어 · 라이선스 현황",
           "v1.6 'Workstation 관리대장'을 자산번호 기준으로 재정리했습니다.")
header(ws, 4, [("내부 자산번호",17),("장비",24),("공동 사용자",26),("LS-DYNA",12),("ABAQUS",28),
               ("NASTRAN / PATRAN",20),("VISUAL STUDIO",22),("CATIA",38),("기타",34),
               ("장비 상태",12),("라이선스 리스크",16),("조치 필요 사항",40)])
RISK = {
 "SVR":("확인필요","설치 SW 목록 미기재 - 실사 필요"),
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
r = 5
for k, w in enumerate(D.WS, start=1):
    name, old, user, st, reg = w[0], w[1], w[2], w[3], w[4]
    risk, act = RISK[name]
    put(ws, r, [anum("M","WS",k), f"{name} ({old})", user or "공용",
                w[5], w[6], w[7], w[8], w[9], w[10], st, risk, act],
        aligns=[C,C,L,C,L,L,L,L,L,C,C,L])
    ws.row_dimensions[r].height = 44
    if st == "고장":
        ws.cell(row=r, column=10).fill = BADFILL
    if risk == "높음":
        c = ws.cell(row=r, column=11); c.fill = BADFILL; c.font = Font(name=FONT, size=10, bold=True, color="C00000")
    elif risk in ("중간","확인필요"):
        ws.cell(row=r, column=11).fill = WARNFILL
    r += 1
ws.freeze_panes = "A5"
ws.cell(row=r+1, column=1,
        value="※ '크랙'으로 기재되어 있던 항목을 '비정품'으로 표기했습니다. 비정품 소프트웨어는 교내 감사·저작권 이슈로 이어질 수 있으므로 정품 또는 교육용 라이선스 전환을 권장합니다."
       ).font = Font(name=FONT, size=10, bold=True, color="C00000")
ws.cell(row=r+2, column=1,
        value="※ ABAQUS·CATIA·MATLAB 등은 대학 단위 교육용 라이선스가 제공되는 경우가 많습니다. 학과 전산 담당자에게 보유 라이선스를 먼저 문의하세요."
       ).font = SUBFONT

# =====================================================================
# 06. 미사용 부품
# =====================================================================
ws = sheet("06.미사용부품", "06. 미사용 부품 보관 현황",
           "고장 대응 시 먼저 확인할 예비 부품입니다. 보관 위치는 실사 시 기입하세요.")
header(ws, 4, [("내부 자산번호",17),("구분",22),("모델 / 사양",44),("수량",8),
               ("보관 위치",20),("상태",12),("활용 계획 / 비고",46)])
r = 5
for k,(kind, model, qty, note) in enumerate(D.SPARE_PARTS, start=1):
    put(ws, r, [anum("X","SP",k), kind, model, qty, "", "확인필요", note],
        aligns=[C,C,L,C,C,C,L])
    for col in (5, 6):
        ws.cell(row=r, column=col).fill = INPUTFILL
    r += 1
SPLAST = r-1
ws.cell(row=r, column=3, value="합계"); ws.cell(row=r, column=3).font = BOLD
ws.cell(row=r, column=3).alignment = C; ws.cell(row=r, column=3).fill = HEADFILL; ws.cell(row=r,column=3).border = BOX
t = ws.cell(row=r, column=4, value=f"=SUM(D5:D{SPLAST})")
t.font = BOLD; t.alignment = C; t.fill = HEADFILL; t.border = BOX
ws.freeze_panes = "A5"
dv_sp = DataValidation(type="list", formula1='"양호,불량,확인필요,사용됨"', allow_blank=True)
ws.add_data_validation(dv_sp); dv_sp.add(f"F5:F{SPLAST+10}")
ws.cell(row=r+2, column=1,
        value="※ 1 TB 저장장치 2개는 '03.고장수리' 3번(임재형 본체 하드디스크 오류) 대응에 바로 쓸 수 있습니다.").font = BFONT
ws.cell(row=r+3, column=1,
        value="※ DDR3 RAM(PC3-12800U)과 i7-4770·Z97 메인보드는 현행 신규 PC와 호환되지 않습니다. 구형 PC 예비용으로만 유효하며, 활용처가 없으면 폐기를 검토하세요.").font = SUBFONT

# =====================================================================
# 07. 개선 방안
# =====================================================================
ws = sheet("07.개선방안", "07. 앞으로의 개선 방안",
           "v1.6 대장에서 확인된 문제점과 개선안입니다. 담당·목표시점은 논의 후 채워 넣으세요.")
header(ws, 4, [("연번",6),("영역",16),("현황 · 문제점",56),("개선 방안",60),
               ("기대 효과",34),("우선순위",10),("담당",14),("목표 시점",14),("진행 상태",12)])

IMP = [
 (1,"자산 번호",
  "순번이 0037번으로 두 번 부여되고 0035·0036이 결번이며, 번호가 아예 없는 행도 있습니다. 순번이 행 위치에 종속되어 장비를 식별하지 못합니다.",
  "CMSL-[위치]-[분류]-[일련번호] 형식의 고유 자산번호를 부여합니다(04.라벨출력 시트 규칙). 번호는 장비에 영구 귀속되며 행 순서와 무관합니다.",
  "장비 1건을 번호 하나로 특정할 수 있어 수리·인수인계·실사 기록이 서로 연결됩니다.","상","","",""),
 (2,"이름표 스티커",
  "장비에 식별 표시가 없어 대장의 행과 실물을 대응시키려면 시리얼넘버를 일일이 확인해야 합니다.",
  "자산번호·장비명·위치/사용자 3행 라벨을 제작해 전 장비에 부착하고, 부착 여부와 확인일을 마스터에 기록합니다.",
  "실사 시간이 크게 줄고, 반납·재배정 시 장비 혼동이 사라집니다.","상","","",""),
 (3,"대장 통합",
  "'개인 PC 사양'과 '개인 PC 관리대장'이 별도로 관리되어 명단이 어긋납니다. 이유빈 선생님 본체는 사양이 등록되어 있지 않고, 미배정 본체의 이전 사용자 이력도 두 시트가 서로 다릅니다.",
  "'01.자산마스터'를 단일 원본으로 두고 사양·현황·라벨을 모두 여기서 파생시킵니다. 요약·라벨 시트는 마스터를 수식으로 참조하도록 구성했습니다.",
  "같은 정보를 두 곳에 적을 일이 없어져 불일치가 구조적으로 발생하지 않습니다.","상","","",""),
 (4,"상태 표기",
  "사용자는 '미사용'인데 사용 현황은 'O'로 적힌 행이 2건 있습니다(기계관 모니터 1대, 연구동 본체 1대). O/X 두 값만으로는 고장·보관·수리완료를 구분할 수 없습니다.",
  "상태값을 사용중 / 미사용(보관) / 고장 / 수리완료 / 확인필요 / 폐기 6종으로 표준화하고 드롭다운으로 입력을 제한했습니다. 불명확한 2건은 '확인필요'로 표시했습니다.",
  "현황 집계가 자동으로 맞아떨어지고, 조치가 필요한 장비가 바로 눈에 띕니다.","상","","",""),
 (5,"사양 기재",
  "GPU 항목에 모델명이 아닌 VRAM 용량만 적혀 있습니다(예: '128 MB'는 내장 그래픽으로 추정). 저장공간도 합산 용량만 있어 SSD/HDD 구성을 알 수 없습니다.",
  "GPU는 [모델명 + VRAM], 저장장치는 [SSD 용량 / HDD 용량]으로 나눠 기입합니다. 실사 시 dxdiag·장치관리자 화면을 근거로 채웁니다.",
  "해석 작업 배분과 업그레이드 우선순위를 근거를 갖고 판단할 수 있습니다.","중","","",""),
 (6,"학교 자산등록",
  "학교 자산등록이 'X'인 장비가 다수이며, 노트북·프린터 등은 등록 여부 자체가 비어 있습니다.",
  "미등록 장비 목록을 뽑아 학과에 일괄 등록을 신청하고, 신규 구매 시 등록 완료를 검수 조건에 포함합니다.",
  "감사 대응 부담이 줄고, 분실·도난 시 책임 소재가 명확해집니다.","중","","",""),
 (7,"SW 라이선스",
  "워크스테이션 다수에 비정품 ABAQUS·HyperWorks가 설치되어 있고, ANS3의 ABAQUS 2024는 라이선스가 만료되었습니다.",
  "① 학과·대학 단위 교육용 라이선스 보유 현황 확인 → ② 정품 전환 로드맵 수립 → ③ 만료일을 공유 캘린더에 등록해 30일 전 알림 → ④ 전환 완료 시까지 비정품 설치본은 신규 확산 금지.",
  "저작권 리스크를 줄이고, 라이선스 만료로 해석이 중단되는 일을 예방합니다.","상","","",""),
 (8,"정전 대비",
  "ANS3가 2025.07.03 정전으로 BIOS 오류를 일으켜 현재 부팅되지 않습니다. 장시간 해석 중 정전은 결과 손실로 직결됩니다.",
  "워크스테이션·서버에 UPS를 도입하고, 정전 시 자동 안전 종료 스크립트를 설정합니다. 해석 잡은 재시작(restart) 파일을 주기적으로 남기도록 합니다.",
  "정전으로 인한 하드웨어 손상과 해석 재수행 비용을 줄입니다.","상","","",""),
 (9,"데이터 백업",
  "임재형 본체의 하드디스크 오류(2025.05.27) 사례처럼 개인 PC 저장장치 고장 시 연구 데이터 손실 위험이 있습니다.",
  "연구 데이터는 공용 서버(SVR) 또는 학교 클라우드에 주 1회 이상 백업하도록 규칙을 정하고, 백업 여부를 정기 점검 항목에 넣습니다.",
  "저장장치 고장이 연구 일정에 미치는 영향을 최소화합니다.","상","","",""),
 (10,"예비 부품 활용",
  "미사용 부품 8종을 보관 중이지만 고장 대응 절차와 연결되어 있지 않아, 부품이 있어도 새로 구매하게 될 수 있습니다.",
  "고장 접수 시 '06.미사용부품' 시트를 먼저 확인하도록 절차에 명시하고, 부품을 사용하면 해당 행의 상태를 '사용됨'으로 바꿉니다.",
  "수리 비용과 대기 시간을 줄입니다.","중","","",""),
 (11,"정기 실사",
  "대장이 수시 갱신에만 의존해 실물과 기록의 차이가 누적됩니다.",
  "반기 1회(3월·9월) 전수 실사를 실시하고, 실사 시 마스터의 [최종 확인일]을 갱신합니다. 라벨 부착 여부도 이때 함께 점검합니다.",
  "기록과 실물의 차이가 반년 이상 방치되지 않습니다.","중","","",""),
 (12,"인수인계",
  "졸업·전출자의 장비 이력이 비고란에 '이전 OO 사용' 형태로 흩어져 있어 반납·재배정 경로를 추적하기 어렵습니다.",
  "인수인계 시 마스터의 사용자와 최종 확인일을 갱신하고, 이전 사용자는 비고에 [YYYY-MM 이전 사용자: 성명] 형식으로 통일해 기록합니다. 반납 시 데이터 백업·초기화를 체크리스트로 확인합니다.",
  "장비 행방이 항상 추적 가능해지고, 초기화 누락으로 인한 데이터 유출을 막습니다.","중","","",""),
 (13,"공용 장비 대여",
  "공용 노트북 5대의 대여 기록이 없어 현재 누가 쓰고 있는지 알 수 없습니다.",
  "공용 장비 대여 시 마스터의 [사용자]를 대여자 이름으로 바꾸고 반납 시 '공용'으로 되돌리는 규칙을 적용합니다. 대여가 잦으면 별도 대여 시트를 추가합니다.",
  "공용 장비 소재가 항상 파악되고 분실을 예방합니다.","하","","",""),
 (14,"파일 관리",
  "파일명에 버전(v1.6)을 붙여 수동 관리하고 있어 사본이 여러 개 돌아다닐 수 있습니다.",
  "공유 드라이브에 원본 1개만 두고 링크로 공유하며, 변경 이력은 '00.안내' 시트의 개정 이력에 한 줄씩 남깁니다.",
  "누가 어떤 버전을 보고 있는지 혼선이 사라집니다.","하","","",""),
]
r = 5
for row in IMP:
    put(ws, r, list(row), aligns=[C,C,L,L,L,C,C,C,C])
    ws.row_dimensions[r].height = 62
    if row[5] == "상":
        c = ws.cell(row=r, column=6); c.fill = BADFILL; c.font = Font(name=FONT, size=10, bold=True, color="C00000")
    for col in (7, 8, 9):
        ws.cell(row=r, column=col).fill = INPUTFILL
    r += 1
ILAST = r-1
ws.freeze_panes = "A5"
dv_p2 = DataValidation(type="list", formula1='"상,중,하"', allow_blank=True)
dv_s2 = DataValidation(type="list", formula1='"미착수,진행중,완료,보류"', allow_blank=True)
ws.add_data_validation(dv_p2); ws.add_data_validation(dv_s2)
dv_p2.add(f"F5:F{ILAST}"); dv_s2.add(f"I5:I{ILAST}")

# =====================================================================
# 00. 안내 (표지 / 사용법 / 범례)
# =====================================================================
ws = sheet("00.안내", "CMSL 연구실 자산관리대장 v2.0",
           f"CMSL PC 관리대장 v1.6을 재정리한 문서입니다.  |  최종 수정: {D.TODAY}")
ws.column_dimensions["A"].width = 4
for col, w in zip("BCDEFGHIJKL", [18,24,34,26,20,18,18,18,18,18]):
    ws.column_dimensions[col].width = w

def line(row, text, bold=False, color=None, size=10, col=2):
    c = ws.cell(row=row, column=col, value=text)
    c.font = Font(name=FONT, size=size, bold=bold, color=color or "000000")
    c.alignment = LT
    return c

line(4, "▌ 시트 구성", bold=True, color=NAVY, size=12)
for j,h in enumerate(["시트","내용","이렇게 쓰세요"]):
    c = ws.cell(row=5, column=2+j, value=h); c.font = HFONT; c.fill = HEADFILL; c.alignment = C; c.border = BOX
GUIDE = [
 ("01.자산마스터","연구실 모든 장비의 단일 원본 대장","장비가 늘거나 줄거나 사용자가 바뀌면 여기만 고칩니다."),
 ("02.사용현황","위치·분류·상태·사용자별 자동 집계","숫자는 모두 수식입니다. 직접 고치지 마세요."),
 ("03.고장수리","고장 증상·추정 원인·조치 방안·우선순위","고장이 접수되면 행을 추가하고, 완료되면 상태를 '완료'로."),
 ("04.라벨출력","자산번호 규칙과 라벨 문구 자동 생성","D~F열을 라벨 서식으로 출력해 스티커를 만듭니다."),
 ("05.SW라이선스","워크스테이션 설치 SW와 라이선스 리스크","정품 전환·갱신 진행 상황을 여기에 갱신합니다."),
 ("06.미사용부품","보관 중인 예비 부품","수리 전에 여기부터 확인합니다."),
 ("07.개선방안","확인된 문제점과 개선안 14건","담당·목표 시점을 정해 채우고 진행 상태를 갱신합니다."),
]
r = 6
for g in GUIDE:
    for j,v in enumerate(g):
        c = ws.cell(row=r, column=2+j, value=v)
        c.font = BOLD if j==0 else BFONT
        c.alignment = C if j==0 else L
        c.border = BOX
    ws.row_dimensions[r].height = 20
    r += 1

line(15, "▌ 범례 · 입력 규칙", bold=True, color=NAVY, size=12)
lg = ws.cell(row=16, column=2, value="노란색 칸"); lg.fill = INPUTFILL; lg.font = BOLD; lg.alignment = C; lg.border = BOX
line(16, "실사·점검 때 직접 채워 넣는 입력란입니다. (라벨 부착 · 최종 확인일 · 담당 · 목표 시점 · 보관 위치 등)", col=3)
lg = ws.cell(row=17, column=2, value="빨간색 칸"); lg.fill = BADFILL; lg.font = BOLD; lg.alignment = C; lg.border = BOX
line(17, "고장 상태 또는 우선순위 '상'. 먼저 처리해야 할 항목입니다.", col=3)
lg = ws.cell(row=18, column=2, value="주황색 칸"); lg.fill = WARNFILL; lg.font = BOLD; lg.alignment = C; lg.border = BOX
line(18, "기록이 서로 어긋나 실물 확인이 필요한 항목입니다.", col=3)
lg = ws.cell(row=19, column=2, value="초록색 칸"); lg.fill = OKFILL; lg.font = BOLD; lg.alignment = C; lg.border = BOX
line(19, "수리가 완료된 항목입니다.", col=3)
line(20, "· 상태·우선순위·O/X 칸은 드롭다운으로 값이 제한됩니다. 목록에 없는 값은 넣지 마세요(집계가 어긋납니다).", col=2)
line(21, "· 흰색 칸 중 수식이 들어 있는 셀(02.사용현황 전체, 04.라벨출력 B~G열)은 직접 입력하지 마세요.", col=2)

line(23, "▌ 신규 장비 등록 예시 (아래 형식 그대로 '01.자산마스터' 맨 아래에 추가하세요)", bold=True, color=NAVY, size=12)
EXH = ["내부 자산번호","위치","분류","장비명","사용자","상태","시리얼넘버","주요 사양","학교 자산등록","라벨 부착","최종 확인일","비고"]
for j,h in enumerate(EXH):
    c = ws.cell(row=24, column=2+j, value=h); c.font = HFONT; c.fill = HEADFILL; c.alignment = C; c.border = BOX
    ws.column_dimensions[get_column_letter(2+j)].width = max(ws.column_dimensions[get_column_letter(2+j)].width or 12, 16)
EXV = ["CMSL-R-PC-013","연구동","본체","본체","홍길동","사용중","-",
       "AMD Ryzen 7 9700X / RAM 64 GB / 저장 SSD 1 TB + HDD 2 TB / GPU RTX 4060 8 GB",
       "O","O","2026-09-01","2026-09-01 신규 구매 / 학교 자산등록 완료"]
for j,v in enumerate(EXV):
    c = ws.cell(row=25, column=2+j, value=v); c.font = BFONT; c.alignment = L if j in (6,7,11) else C; c.border = BOX
    c.fill = PatternFill("solid", fgColor="F2F2F2")
ws.row_dimensions[25].height = 32
line(26, "※ 위 행은 형식을 보여 주는 예시입니다. 실제 장비가 아니므로 마스터에는 옮기지 말고, 새 장비를 적을 때 형식만 참고하세요.", size=9)
ws.cell(row=26, column=2).font = SUBFONT

line(28, "▌ 한눈에 보기", bold=True, color=NAVY, size=12)
SUM_ROWS = [
 ("전체 자산 건수", "='02.사용현황'!$C$18"),
 ("사용 중", "='02.사용현황'!$C$13"),
 ("고장", "='02.사용현황'!$C$15"),
 ("실물 확인 필요", "='02.사용현황'!$C$17"),
 ("학교 자산 미등록", "='02.사용현황'!$C$24"),
 ("개선 과제 (우선순위 '상')", f"=COUNTIF('07.개선방안'!$F$5:$F${ILAST},\"상\")"),
]
for i,(lab, f) in enumerate(SUM_ROWS):
    rr = 29+i
    c = ws.cell(row=rr, column=2, value=lab); c.font = BOLD; c.alignment = L; c.border = BOX; c.fill = HEADFILL
    n = ws.cell(row=rr, column=3, value=f); n.font = Font(name=FONT, size=11, bold=True, color=NAVY)
    n.alignment = C; n.border = BOX

line(37, "▌ 개정 이력", bold=True, color=NAVY, size=12)
for j,h in enumerate(["버전","일자","변경 내용","작성"]):
    c = ws.cell(row=38, column=2+j, value=h); c.font = HFONT; c.fill = HEADFILL; c.alignment = C; c.border = BOX
HIST = [
 ("v1.6", "2026-02-23 / 2026-08-24", "기존 4개 시트(개인 PC 사양 · 개인 PC 관리대장 · Workstation 관리대장 · 미사용 부품)", ""),
 ("v2.0", D.TODAY,
  "내부 자산번호 체계 도입, 단일 자산마스터로 통합, 사용현황 자동 집계, 고장·수리 대장 신설, 라벨 출력 시트 신설, 개선 방안 14건 정리", ""),
]
for i,h in enumerate(HIST):
    rr = 39+i
    for j,v in enumerate(h):
        c = ws.cell(row=rr, column=2+j, value=v); c.font = BFONT
        c.alignment = C if j in (0,1,3) else L; c.border = BOX
        if j == 3: c.fill = INPUTFILL
    ws.row_dimensions[rr].height = 32

line(43, "▌ 데이터 출처 및 작성 원칙", bold=True, color=NAVY, size=12)
line(44, "· 장비 목록 · 시리얼넘버 · 사양 · 수리 이력 · 자산등록 여부는 모두 'CMSL PC 관리대장 v1.6' 파일의 기재 내용을 그대로 옮긴 것입니다.")
line(45, "· 내부 자산번호, 상태 구분, 라벨 규칙, 추정 원인, 조치 방안, 개선 방안은 v1.6에 없던 항목으로 이번에 새로 작성했습니다.")
line(46, "· v1.6에서 'A 사용자는 미사용인데 사용현황은 O'처럼 서로 어긋나는 기록은 임의로 정하지 않고 '확인필요'로 남겨 두었습니다.")
line(47, "· 담당자 이름과 목표 시점은 임의로 채우지 않았습니다(노란색 빈칸). 논의 후 기입하세요.")

wb.move_sheet("00.안내", offset=-(len(wb.sheetnames)-1))
import os
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "CMSL_자산관리대장_v2.0.xlsx")
wb.save(OUT)
print("saved:", OUT)
print("sheets:", wb.sheetnames)
print("master rows:", len(MASTER), "last row:", LAST)
