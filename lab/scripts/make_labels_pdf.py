# -*- coding: utf-8 -*-
"""CMSL 자산 라벨 PDF - 5cm x 5cm 정사각 박스, A4에 4x5 배치"""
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

LINES = ["내부 관리번호", "시리얼 넘버", "자산등록여부"]
BASE, MINS = 10.0, 7.0
STEPS = lambda hi, lo: [hi - i * 0.25 for i in range(int((hi - lo) / 0.25) + 1)]

def fit(label, value):
    """한 줄에 맞는 글자 크기를 찾고, 안 되면 값을 다음 줄로 내린다."""
    head = label + ": "
    for s in STEPS(BASE, MINS):
        w = pdfmetrics.stringWidth(head, "Nanum", s) + \
            pdfmetrics.stringWidth(value, "NanumB", s)
        if w <= CW:
            return s, [(head, value)]
    s = MINS
    for t in STEPS(BASE, 5.0):
        if pdfmetrics.stringWidth(value, "NanumB", t) <= CW:
            s = t; break
    return s, [(label + ":", ""), ("", value)]

def draw(c, x, y, it):
    c.setLineWidth(0.7); c.setStrokeColorRGB(0, 0, 0)
    c.rect(x, y, BOX, BOX)

    rows = []
    for lab, val in zip(LINES, (it["no"], it["ser"], it["reg"])):
        size, parts = fit(lab, val)
        for head, v in parts:
            rows.append((size, head, v))
        rows.append(None)
    rows.pop()

    LH = lambda s: s * 1.55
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
        elif head.endswith(": "):        # 값이 비었으면 손으로 적을 밑줄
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
