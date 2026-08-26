# -*- coding: utf-8 -*-
"""대장에서 라벨 데이터 추출.

- 시리얼 넘버: '확인필요'/빈칸은 빈 값으로 (라벨에서 손으로 적는 칸이 된다)
- 자산등록여부: 라벨에 글자로는 넣지 않고 관리번호 글꼴로 표현한다
    O          -> 볼드
    X          -> 일반
    그 외/빈칸 -> 일반 + 밑줄 (등록 여부 모름)
"""
import json, re, sys
from collections import Counter, defaultdict
import openpyxl

CFG = [("개인 PC 관리대장",        4, 5,    6),
       ("Workstation 관리대장",    4, None, 11),
       ("노트북,프린터 관리대장",   4, 5,    6),
       ("미사용(PC,모니터,부품)",   4, 5,    7)]
UNKNOWN = {"확인필요", "확인 필요", "-", "", "none"}

def txt(v):
    return "" if v is None else str(v).strip()

def serial(v):
    s = txt(v)
    return "" if s.lower() in {"확인필요", "확인 필요", "", "none"} else s

def reg_style(v):
    s = txt(v)
    if s == "O": return "bold"
    if s == "X": return "plain"
    return "unknown"

wb = openpyxl.load_workbook(sys.argv[1])
items, src = [], []
for name, nc, sc, rc in CFG:
    ws = wb[name]
    for r in range(5, ws.max_row + 1):
        no = txt(ws.cell(row=r, column=nc).value)
        if not no.startswith("CMSL-"): continue
        items.append({"no": no,
                      "ser": serial(ws.cell(row=r, column=sc).value) if sc else "",
                      "style": reg_style(ws.cell(row=r, column=rc).value)})
        src.append((name, r))

ORDER = {"PC":0, "MN":1, "NB":2, "WS":3, "PR":4, "SP":5}
def key(it):
    p = it["no"].split("-")
    return (ORDER.get(p[1], 9), int(p[2]) if len(p) > 2 and p[2].isdigit() else 0)
pairs = sorted(zip(items, src), key=lambda z: key(z[0]))
items = [p[0] for p in pairs]; src = [p[1] for p in pairs]

# --- 점검: 형식 / 중복 / 결번 ---
PAT = re.compile(r"CMSL-(PC|MN|NB|WS|PR|SP)-\d{2}$")
problems = []
for it, s in zip(items, src):
    if not PAT.fullmatch(it["no"]):
        problems.append(f"형식 이상: {it['no']!r}  ({s[0]} {s[1]}행)")
for n, c in Counter(i["no"] for i in items).items():
    if c > 1:
        where = ", ".join(f"{a} {b}행" for i, (a, b) in zip(items, src) if i["no"] == n)
        problems.append(f"중복: {n} x{c}  ({where})")
by = defaultdict(list)
for i in items:
    m = re.fullmatch(r"CMSL-(\w+)-(\d+)", i["no"])
    if m: by[m.group(1)].append(int(m.group(2)))
for k, v in sorted(by.items()):
    miss = [x for x in range(1, max(v) + 1) if x not in v]
    if miss: problems.append(f"결번: {k} {miss}")

json.dump(items, open("labels.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"라벨 {len(items)}장 |", dict(Counter(i['no'].split('-')[1] for i in items)))
print("글꼴:", dict(Counter(i["style"] for i in items)))
print("시리얼 빈칸:", sum(1 for i in items if not i["ser"]))
if problems:
    print("\n[!] 대장 점검 결과")
    for p in problems: print("   -", p)
else:
    print("대장 점검: 이상 없음")
