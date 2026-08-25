# -*- coding: utf-8 -*-
"""대장에서 라벨 데이터 추출 (확인필요 → 빈칸)"""
import json, sys
import openpyxl

CFG = [("개인 PC 관리대장",        4, 5,    6),
       ("Workstation 관리대장",    4, None, 11),
       ("노트북,프린터 관리대장",   4, 5,    6),
       ("미사용(PC,모니터,부품)",   4, 5,    7)]
BLANK = {"확인필요", "확인 필요", "none", ""}

def norm(v):
    if v is None: return ""
    s = str(v).strip()
    return "" if s.lower() in BLANK else s

wb = openpyxl.load_workbook(sys.argv[1])
items = []
for name, nc, sc, rc in CFG:
    ws = wb[name]
    for r in range(5, ws.max_row + 1):
        no = norm(ws.cell(row=r, column=nc).value)
        if not no.startswith("CMSL-"): continue
        items.append({
            "no":  no,
            "ser": norm(ws.cell(row=r, column=sc).value) if sc else "-",
            "reg": norm(ws.cell(row=r, column=rc).value),
        })

ORDER = {"PC":0, "MN":1, "NB":2, "WS":3, "PR":4, "SP":5}
items.sort(key=lambda i: (ORDER.get(i["no"].split("-")[1], 9), int(i["no"].split("-")[2])))
assert len(set(i["no"] for i in items)) == len(items), "관리번호 중복"

json.dump(items, open("labels.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
from collections import Counter
print("총", len(items), "장 |", dict(Counter(i["no"].split("-")[1] for i in items)))
print("빈칸 항목:", sum(1 for i in items if not i["reg"]), "(자산등록여부)",
                  sum(1 for i in items if not i["ser"]), "(시리얼)")
print("가장 긴 시리얼:", max(items, key=lambda i: len(i["ser"]))["ser"])
