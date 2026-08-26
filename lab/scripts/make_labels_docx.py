# -*- coding: utf-8 -*-
"""CMSL 자산 라벨 Word - 5cm x 5cm 표 칸, A4에 4x5 배치 (수정 가능)"""
import json, sys
import docx
from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_ROW_HEIGHT_RULE, WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.section import WD_ORIENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

items = json.load(open(sys.argv[1], encoding="utf-8"))
OUT = sys.argv[2]

FONT   = "맑은 고딕"
COLS   = 4
BOX    = Cm(5)
LINES  = ["내부 관리번호", "시리얼 넘버"]

doc = Document()

# --- 페이지 설정: A4, 좌우 0.5cm (4 x 5cm = 20cm 정확히) ---
s = doc.sections[0]
s.orientation   = WD_ORIENT.PORTRAIT
s.page_width    = Cm(21)
s.page_height   = Cm(29.7)
s.left_margin   = Cm(0.5)
s.right_margin  = Cm(0.5)
s.top_margin    = Cm(1.7)
s.bottom_margin = Cm(1.7)

# 기본 스타일 (한글 글꼴은 eastAsia까지 지정해야 적용된다)
normal = doc.styles["Normal"]
normal.font.name = FONT
normal.font.size = Pt(10)
normal.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
normal.paragraph_format.space_before = Pt(0)
normal.paragraph_format.space_after  = Pt(3)
normal.paragraph_format.line_spacing = 1.0

# CT_TblPrBase 자식 순서 (스키마가 강제한다 - 순서가 틀리면 Word가 파일을 열지 못한다)
TBLPR_ORDER = ["w:tblStyle", "w:tblpPr", "w:tblOverlap", "w:bidiVisual",
               "w:tblStyleRowBandSize", "w:tblStyleColBandSize", "w:tblW", "w:jc",
               "w:tblCellSpacing", "w:tblInd", "w:tblBorders", "w:shd", "w:tblLayout",
               "w:tblCellMar", "w:tblLook", "w:tblCaption", "w:tblDescription"]

def put_in_order(tblPr, elm, tag):
    """같은 태그가 이미 있으면 지우고, tag 다음에 와야 하는 요소들 앞에 끼워 넣는다."""
    for old in tblPr.findall(qn(tag)):        # autofit=False 가 tblLayout 을 미리 넣는다
        tblPr.remove(old)
    successors = TBLPR_ORDER[TBLPR_ORDER.index(tag) + 1:]
    tblPr.insert_element_before(elm, *successors)

def set_borders(table):
    tblPr = table._tbl.tblPr

    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{edge}")
        e.set(qn("w:val"), "single"); e.set(qn("w:sz"), "8")
        e.set(qn("w:space"), "0");    e.set(qn("w:color"), "000000")
        borders.append(e)
    put_in_order(tblPr, borders, "w:tblBorders")

    layout = OxmlElement("w:tblLayout"); layout.set(qn("w:type"), "fixed")
    put_in_order(tblPr, layout, "w:tblLayout")

    margins = OxmlElement("w:tblCellMar")
    for side, v in (("top", 113), ("left", 142), ("bottom", 113), ("right", 142)):
        m = OxmlElement(f"w:{side}")
        m.set(qn("w:w"), str(v)); m.set(qn("w:type"), "dxa")
        margins.append(m)
    put_in_order(tblPr, margins, "w:tblCellMar")

def run(p, text, size, bold=False, gray=False, underline=False):
    r = p.add_run(text)
    r.font.name = FONT
    r._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    r.font.size = Pt(size)
    r.bold = bold
    r.underline = underline
    if gray: r.font.color.rgb = RGBColor(0x47, 0x47, 0x47)
    return r

def fill(cell, it):
    """자산등록여부는 글자로 넣지 않고 관리번호 글꼴로 표현한다.
       O -> 볼드 / X -> 일반 / 모름 -> 일반 + 밑줄"""
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    cell.text = ""
    style = it["style"]
    first = True
    for lab, val in zip(LINES, (it["no"], it["ser"])):
        p = cell.paragraphs[0] if first else cell.add_paragraph()
        first = False
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.space_after = Pt(9)
        run(p, lab + ": ", 8, gray=True)
        if not val:
            # 손으로 적는 칸. 밑줄 서식만 준 공백은 뷰어에 따라 사라져 문자로 넣는다
            run(p, "_" * 13, 8.5, gray=True)
        elif lab == "내부 관리번호":
            run(p, val, 8.5, bold=(style == "bold"), underline=(style == "unknown"))
        else:
            run(p, val, 8.5)                   # 시리얼 넘버는 항상 일반체


rows = (len(items) + COLS - 1) // COLS
table = doc.add_table(rows=rows, cols=COLS)
table.alignment = WD_TABLE_ALIGNMENT.CENTER
table.autofit = False
set_borders(table)

for i, r in enumerate(table.rows):
    r.height = BOX
    r.height_rule = WD_ROW_HEIGHT_RULE.EXACTLY
    trPr = r._tr.get_or_add_trPr()
    trPr.append(OxmlElement("w:cantSplit"))
    for j, cell in enumerate(r.cells):
        cell.width = BOX
        k = i * COLS + j
        if k < len(items):
            fill(cell, items[k])
        else:
            cell.text = ""

for col in table.columns:
    col.width = BOX

# python-docx 기본 템플릿의 w:zoom 에 필수 속성이 빠져 있어 채운다
zoom = doc.settings.element.find(qn("w:zoom"))
if zoom is not None and zoom.get(qn("w:percent")) is None:
    zoom.set(qn("w:percent"), "100")

doc.save(OUT)
print(f"라벨 {len(items)}장 / 표 {rows}행 x {COLS}열 → {OUT}")
