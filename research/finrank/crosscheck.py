# -*- coding: utf-8 -*-
"""[연구 전용] 일괄 파일에서 뽑은 값과 Open DART API 값 대조(소수 호출) + API 호출 시간 재기.

fnlttMultiAcnt(지금 목록 30종목 · 2026 3분기 / 2025 사업) 2건, fnlttSinglAcntAll 3건, stockTotqySttus 3건.
성적은 보지 않는다. 키·주소는 찍지 않는다.
"""
from __future__ import annotations
import csv, json, sqlite3, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import dartfin as D

def num(s):
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return None

def main():
    D.load_key()
    cm = {r["stock_code"]: r["corp_code"] for r in csv.DictReader((D.OUT / "corp_codes.csv").open()) if r["stock_code"]}
    cur = json.loads((D.OUT / "current_top30.json").read_text())
    tks = [it["ticker"] for it in cur["items"]]
    con = sqlite3.connect(f"file:{D.OUT / 'fin.db'}?mode=ro", uri=True)
    times = {}
    def call(path, **kw):
        t = time.time(); d = D.dart_api(path, **kw); times.setdefault(path, []).append(time.time() - t); return d
    api = {}
    for year, code in (("2026", "11014"), ("2025", "11011")):
        d = call("fnlttMultiAcnt.json", corp_code=",".join(cm[t] for t in tks), bsns_year=year, reprt_code=code)
        for r in d.get("list", []) or []:
            api[(r["stock_code"], year, r["fs_div"], r["account_nm"])] = r
    bad = 0; n = 0
    for it in cur["items"]:
        tk, fs = it["ticker"], it["fs"]
        row = con.execute("SELECT ca, cl, tl, oi_cum, oi_prev FROM stmt WHERE ticker=? AND pend=? AND fs=?", (tk, it["period_end"], fs)).fetchone()
        a = lambda nm, f="thstrm_amount": num((api.get((tk, "2026", fs, nm)) or {}).get(f, ""))
        fy = num((api.get((tk, "2025", fs, "영업이익")) or {}).get("thstrm_amount", ""))
        cum, prev = a("영업이익", "thstrm_add_amount"), a("영업이익", "frmtrm_add_amount")
        ttm_api = None if None in (cum, fy, prev) else cum + fy - prev
        pairs = [("유동자산", row[0], a("유동자산")), ("유동부채", row[1], a("유동부채")), ("부채총계", row[2], a("부채총계")),
                 ("TTM", it["ttm_op_income"], ttm_api)]
        for nm, mine, theirs in pairs:
            n += 1
            if theirs is None or mine is None or abs(mine - theirs) > 1e-6 * max(1.0, abs(theirs)):
                bad += 1
                print("  다름", it["name"], tk, fs, nm, mine, theirs)
    print(f"주요계정 대조: {n}칸 중 다름 {bad}칸")
    for tk in ("005930", "006360", "124500"):
        d = call("fnlttSinglAcntAll.json", corp_code=cm[tk], bsns_year="2026", reprt_code="11014", fs_div="CFS")
        rows = [r for r in d.get("list", []) or [] if r.get("sj_div") == "BS"]
        g = lambda aid: next((num(r["thstrm_amount"]) for r in rows if r.get("account_id") == aid), None)
        mine = con.execute("SELECT ppe, cash, debt, nd FROM stmt WHERE ticker=? AND pend='2026-09-30' AND fs='CFS'", (tk,)).fetchone()
        debt_names = [(r["account_nm"], r["thstrm_amount"]) for r in rows if any(k in r["account_nm"] for k in ("차입", "사채", "금융부채"))]
        print(tk, "전체 재무제표 행", len(d.get("list", []) or []), "유형자산", g("ifrs-full_PropertyPlantAndEquipment"), mine[0],
              "현금", g("ifrs-full_CashAndCashEquivalents"), mine[1], "내 차입금", mine[2], mine[3], debt_names)
    for tk, y in (("005930", "2019"), ("124500", "2021"), ("124500", "2025")):
        d = call("stockTotqySttus.json", corp_code=cm[tk], bsns_year=y, reprt_code="11011")
        for r in d.get("list", []) or []:
            if r.get("se") in ("보통주", "합계"):
                print(tk, y, r.get("se"), "발행주식총수", r.get("istc_totqy"), "유통주식수", r.get("distb_stock_co"), "기준", r.get("stlm_dt"))
    print({k: (len(v), round(sum(v) / len(v), 2)) for k, v in times.items()}, "누적 호출", D.calls())

if __name__ == "__main__":
    try:
        main()
    except D.Stop as e:
        print("STOP:", e); sys.exit(2)
