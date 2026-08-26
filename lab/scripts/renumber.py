# -*- coding: utf-8 -*-
"""CMSL 내부 관리번호 전면 재부여.

분류별로 01부터 순차 부여한다. 순서는 시트 순서를 따르고,
시트 안에서는 행 순서를 따른다:
  개인 PC 관리대장 → Workstation → 노트북·프린터 → 미사용
"""
import re, sys
from collections import Counter, defaultdict
import openpyxl

SRC, OUT = sys.argv[1], sys.argv[2]

# (시트명, 관리번호 열, 분류를 정하는 열, 그 열의 값 → 분류코드)
SHEETS = [
    ("개인 PC 관리대장",       4, 3, lambda v: "PC" if v.startswith("본체") else "MN"),
    ("Workstation 관리대장",   4, 2, lambda v: "WS"),
    ("노트북,프린터 관리대장",  4, 3, lambda v: "NB" if v.startswith("노트북")
                                        else ("PR" if v.startswith("프린터") else "MN")),
    ("미사용(PC,모니터,부품)",  4, 2, lambda v: {"본체":"PC", "모니터":"MN", "부품":"SP"}[v]),
]

wb = openpyxl.load_workbook(SRC)
count = Counter()
changes, rows = [], []

for name, nc, dc, classify in SHEETS:
    ws = wb[name]
    for r in range(5, ws.max_row + 1):
        cell = ws.cell(row=r, column=nc)
        old = "" if cell.value is None else str(cell.value).strip()
        if not old.startswith("CMSL-"): continue
        kind = classify(str(ws.cell(row=r, column=dc).value or "").strip())
        count[kind] += 1
        new = f"CMSL-{kind}-{count[kind]:02d}"
        cell.value = new
        rows.append((name, r, old, new))
        if old != new:
            changes.append((name, r, old, new))

wb.save(OUT)

# --- 검증 ---
nums = [x[3] for x in rows]
PAT = re.compile(r"CMSL-(PC|MN|NB|WS|PR|SP)-\d{2}$")
assert all(PAT.fullmatch(n) for n in nums), "형식 이상"
dup = [n for n, c in Counter(nums).items() if c > 1]
assert not dup, f"중복: {dup}"
by = defaultdict(list)
for n in nums:
    k, i = n.split("-")[1], int(n.split("-")[2])
    by[k].append(i)
for k, v in by.items():
    assert sorted(v) == list(range(1, len(v) + 1)), f"{k} 연속 아님: {sorted(v)}"

print(f"총 {len(rows)}건 재부여 → {OUT}")
for k in ("PC", "MN", "NB", "WS", "PR", "SP"):
    print(f"  {k}: 01 ~ {count[k]:02d}  ({count[k]}건)")
print("검증: 형식·중복·결번 이상 없음")
print(f"\n번호가 바뀐 항목 {len(changes)}건")
for name, r, old, new in changes:
    print(f"  {old:14} → {new:14}  ({name} {r}행)")
