# -*- coding: utf-8 -*-
"""CMSL 자산 라벨 PDF - 5cm x 5cm 정사각 박스, A4에 4x5 배치

자산등록여부는 글자로 넣지 않고 관리번호 글꼴로 표현한다.
  O -> 볼드 / X -> 일반 / 모름 -> 일반 + 밑줄
볼드는 관리번호에만 적용하고 시리얼 넘버는 항상 일반체다.
"""
import json, sys
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

FDIR = "/usr/share/fonts/truetype/nanum"
pdfmetrics.registerFont(TTFont("Nanum",  f"{FDIR}/NanumGothic.ttf"))
pdfmetrics.registerFont(TTFont("NanumB", f"{FDIR}/NanumGothicBold.ttf"))

items = json.load(open(sys.argv[1], encoding="utf-8"))
OUT = sys.argv[2]

PW, PH = A4
BOX = 50 * mm
COLS, ROWS = 4, 5
MX = (PW - BOX * COLS) / 2
MY = (PH - BOX * ROWS) / 2
PAD = 4.5 * mm
CW = BOX - PAD * 2

BASE, MINS = 10.5, 7.0
STEPS = lambda hi, lo: [hi - i * 0.25 for i in range(int((hi - lo) / 0.25) + 1)]

def fit(label, value, vfont):
    head = label + ": "
    for s in STEPS(BASE, MINS):
        if pdfmetrics.stringWidth(head, "Nanum", s) + \
           pdfmetrics.stringWidth(value, vfont, s) <= CW:
            return s, [(head, value)]
    s = MINS
    for t in STEPS(BASE, 5.0):
        if pdfmetrics.stringWidth(value, vfont, t) <= CW:
            s = t; break
    return s, [(label + ":", ""), ("", value)]

def draw(c, x, y, it):
    c.setLineWidth(0.7); c.setStrokeColorRGB(0, 0, 0)
    c.rect(x, y, BOX, BOX)

    style   = it["style"]                       # bold / plain / unknown
    nofont  = "NanumB" if style == "bold" else "Nanum"
    noline  = style == "unknown"                # 등록 여부 모름 -> 밑줄

    rows = []
    for lab, val, vf in (("내부 관리번호", it["no"], nofont),
                         ("시리얼 넘버",   it["ser"], "Nanum")):   # 시리얼은 항상 일반체
        size, parts = fit(lab, val, vf)
        for head, v in parts:
            rows.append((size, head, v, vf, noline and lab == "내부 관리번호"))
        rows.append(None)
    rows.pop()

    LH = lambda s: s * 1.55
    GAP = 4.0 * mm
    total = sum(GAP if r is None else LH(r[0]) for r in rows)
    ty = y + BOX / 2 + total / 2
    tx = x + PAD
    for r in rows:
        if r is None:
            ty -= GAP; continue
        size, head, val, vfont, ul = r
        ty -= LH(size)
        bx = tx
        if head:
            c.setFont("Nanum", size); c.setFillColorRGB(0.28, 0.28, 0.28)
            c.drawString(bx, ty, head)
            bx += pdfmetrics.stringWidth(head, "Nanum", size)
        if val:
            c.setFont(vfont, size); c.setFillColorRGB(0, 0, 0)
            c.drawString(bx, ty, val)
            if ul:                                       # 관리번호 밑줄
                w = pdfmetrics.stringWidth(val, vfont, size)
                c.setLineWidth(0.6)
                c.line(bx, ty - size * 0.22, bx + w, ty - size * 0.22)
                c.setLineWidth(0.7)
        elif head.endswith(": "):                        # 시리얼 손으로 적는 칸
            c.setStrokeColorRGB(0.72, 0.72, 0.72); c.setLineWidth(0.4)
            c.line(bx + 1, ty - 1.6, x + BOX - PAD, ty - 1.6)
            c.setStrokeColorRGB(0, 0, 0); c.setLineWidth(0.7)

c = canvas.Canvas(OUT, pagesize=A4)
c.setTitle("CMSL 자산 라벨")
per = COLS * ROWS
for i, it in enumerate(items):
    if i and i % per == 0: c.showPage()
    k = i % per
    x = MX + (k % COLS) * BOX
    y = PH - MY - (k // COLS + 1) * BOX
    draw(c, x, y, it)
c.showPage(); c.save()
print(f"라벨 {len(items)}장 / {(len(items)+per-1)//per}쪽 → {OUT}")
