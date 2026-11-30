# -*- coding: utf-8 -*-
"""[연구 전용] 정기공시(사업·반기·분기보고서) 접수일 받기 — Open DART list.json.

pblntf_ty=A, 종목 지정 없이 3개월 이내 창(여기서는 달 단위), 100건씩. 정정 포함 전부 받아
data/research/finrank/filings.csv 에 쌓는다(corp_code·stock_code·corp_cls·report_nm·rcept_no·rcept_dt).
달 단위 체크포인트(filings_done.txt)로 이어 받는다. 호출 수는 dartfin 이 센다.
사용: fetch_list.py [시작YYYYMM] [끝YYYYMM] [--newest-first]
"""
from __future__ import annotations
import calendar, csv, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import dartfin as D

OUT = D.OUT / "filings.csv"
DONE = D.OUT / "filings_done.txt"
COLS = ["corp_code", "stock_code", "corp_cls", "corp_name", "report_nm", "rcept_no", "rcept_dt"]


def months(a: str, b: str):
    y, m = int(a[:4]), int(a[4:])
    while f"{y}{m:02d}" <= b:
        yield y, m
        m += 1
        if m == 13:
            y, m = y + 1, 1


def main():
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    a = args[0] if args else "201801"
    b = args[1] if len(args) > 1 else "202611"
    ms = list(months(a, b))
    if "--newest-first" in sys.argv:
        ms.reverse()
    D.load_key()
    done = set(DONE.read_text().split()) if DONE.exists() else set()
    new = not OUT.exists()
    t0 = time.time(); c0 = D.calls()
    with OUT.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(COLS)
        for y, m in ms:
            tag = f"{y}{m:02d}"
            if tag in done:
                continue
            last = calendar.monthrange(y, m)[1]
            end = f"{y}{m:02d}{last:02d}"
            if end > "20261120":
                end = "20261120"
            rows = []; page = 1
            while True:
                d = D.dart_api("list.json", bgn_de=f"{y}{m:02d}01", end_de=end, pblntf_ty="A",
                               page_no=str(page), page_count="100")
                for r in d.get("list", []) or []:
                    rows.append([r.get(c, "") for c in COLS])
                tp = int(d.get("total_page", 1) or 1)
                if d.get("status") == "013" or page >= tp:
                    break
                page += 1
            w.writerows(rows); f.flush()
            with DONE.open("a") as g:
                g.write(tag + "\n")
            print(tag, len(rows), "calls", D.calls(), flush=True)
    print(f"끝 · 호출 {D.calls()-c0}건 · {time.time()-t0:.0f}초", flush=True)


if __name__ == "__main__":
    try:
        main()
    except D.Stop as e:
        print("STOP:", e, flush=True)
        sys.exit(2)
