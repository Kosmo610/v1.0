# -*- coding: utf-8 -*-
"""CMSL 자산 라벨 PDF - 5cm x 5cm 정사각 박스, A4에 4x5 배치"""
import sys
import openpyxl
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

FDIR = "/usr/share/fonts/truetype/nanum"
pdfmetrics.registerFont(TTFont("Nanum",  f"{FDIR}/NanumGothic.ttf"))
pdfmetrics.registerFont(TTFont("NanumB", f"{FDIR}/NanumGothicBold.ttf"))

XLSX = sys.argv[1]
OUT  = sys.argv[2]

# 시트별 (관리번호열, 시리얼열, 자산등록열)
CFG = [("개인 PC 관리대장",        4, 5,    6),
       ("Workstation 관리대장",    4, None, 11),
       ("노트북,프린터 관리대장",   4, 5,    6),
       ("미사용(PC,모니터,부품)",   4, 5,    7)]

def norm(v):
    if v is None: return ""
    s = str(v).strip()
    return "" if s in ("", "None") else s

wb = openpyxl.load_workbook(XLSX)
items = []
for name, nc, sc, rc in CFG:
    ws = wb[name]
    for r in range(5, ws.max_row + 1):
        no = norm(ws.cell(row=r, column=nc).value)
        if not no.startswith("CMSL-"): continue
        ser = norm(ws.cell(row=r, column=sc).value) if sc else "-"
        reg = norm(ws.cell(row=r, column=rc).value)
        items.append((no, ser, reg))

# 관리번호 정렬: 분류(PC, MN, NB, WS, PR, SP) → 번호
ORDER = {"PC":0, "MN":1, "NB":2, "WS":3, "PR":4, "SP":5}
def key(it):
    p = it[0].split("-")
    return (ORDER.get(p[1], 9), int(p[2]))
items.sort(key=key)
assert len(set(i[0] for i in items)) == len(items), "관리번호 중복"

# --- 배치 ---
PW, PH = A4
BOX  = 50 * mm
COLS, ROWS = 4, 5
MX = (PW - BOX * COLS) / 2
MY = (PH - BOX * ROWS) / 2
PAD = 4.5 * mm
CW  = BOX - PAD * 2                      # 내용 폭

LINES = ["내부 관리번호", "시리얼 넘버", "자산등록여부"]
BASE, MINS = 10.0, 7.0                   # 기본 / 최소 글자 크기

def fit(label, value):
    """한 줄에 들어가는 글자 크기를 찾고, 안 되면 값을 다음 줄로 넘긴다."""
    head = label + ": "
    for s in [BASE - i * 0.25 for i in range(int((BASE - MINS) / 0.25) + 1)]:
        w = pdfmetrics.stringWidth(head, "Nanum", s) + \
            pdfmetrics.stringWidth(value, "NanumB", s)
        if w <= CW:
            return s, [(head, value)]
    # 줄바꿈: 레이블 한 줄, 값 한 줄 (값은 필요하면 더 줄임)
    s = MINS
    for t in [BASE - i * 0.25 for i in range(int((BASE - 5.0) / 0.25) + 1)]:
        if pdfmetrics.stringWidth(value, "NanumB", t) <= CW:
            s = t; break
    return s, [(label + ":", ""), ("", value)]

def draw(c, x, y, no, ser, reg):
    c.setLineWidth(0.7); c.setStrokeColorRGB(0, 0, 0)
    c.rect(x, y, BOX, BOX)

    blocks = [fit(LINES[0], no), fit(LINES[1], ser), fit(LINES[2], reg)]
    rows = []
    for size, parts in blocks:
        for head, val in parts:
            rows.append((size, head, val))
        rows.append(None)                # 항목 사이 간격
    rows.pop()

    LH  = lambda s: s * 1.55
    GAP = 3.2 * mm
    total = sum(GAP if r is None else LH(r[0]) for r in rows)
    ty = y + BOX / 2 + total / 2
    tx = x + PAD
    for r in rows:
        if r is None:
            ty -= GAP; continue
        size, head, val = r
        ty -= LH(size)
        bx = tx
        if head:
            c.setFont("Nanum", size); c.setFillColorRGB(0.28, 0.28, 0.28)
            c.drawString(bx, ty, head)
            bx += pdfmetrics.stringWidth(head, "Nanum", size)
        if val:
            c.setFont("NanumB", size); c.setFillColorRGB(0, 0, 0)
            c.drawString(bx, ty, val)

c = canvas.Canvas(OUT, pagesize=A4)
c.setTitle("CMSL 자산 라벨")
per = COLS * ROWS
for i, (no, ser, reg) in enumerate(items):
    if i and i % per == 0: c.showPage()
    k = i % per
    col, row = k % COLS, k // COLS
    x = MX + col * BOX
    y = PH - MY - (row + 1) * BOX
    draw(c, x, y, no, ser, reg)
c.showPage(); c.save()

pages = (len(items) + per - 1) // per
print(f"라벨 {len(items)}장 / {pages}쪽 → {OUT}")
from collections import Counter
print("분류별:", dict(Counter(i[0].split('-')[1] for i in items)))
