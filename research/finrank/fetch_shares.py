# -*- coding: utf-8 -*-
"""[연구 전용] 과거 발행주식 수 받기 — Open DART stockTotqySttus.json (회사 1 · 보고서 1 = 1건).

지금 목록의 대상(current_all.csv) 종목에 대해 최신 사업연도부터(인자로 준 연도 순서) 사업보고서(11011)
기준 주식 총수 현황의 '보통주' 행을 data/research/finrank/shares_hist.csv 에 쌓는다. 이어 받기 가능.
과거 측정에는 쓰지 않는다(측정은 최근 주식 수 근사로 이미 한 번 끝냈다) — 근사 오차를 숫자로 적기 위한 표본.
사용: fetch_shares.py 2025 2021
"""
from __future__ import annotations
import csv, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import dartfin as D

OUT = D.OUT / "shares_hist.csv"
COLS = ["ticker", "bsns_year", "stlm_dt", "se", "istc_totqy", "tesstk_co", "distb_stock_co", "status"]

def main():
    years = [a for a in sys.argv[1:] if a.isdigit()]
    D.load_key()
    cm = {r["stock_code"]: r["corp_code"] for r in csv.DictReader((D.OUT / "corp_codes.csv").open()) if r["stock_code"]}
    tks = [r["ticker"] for r in csv.DictReader((D.OUT / "current_all.csv").open(encoding="utf-8"))]
    done = set()
    if OUT.exists():
        done = {(r["ticker"], r["bsns_year"]) for r in csv.DictReader(OUT.open(encoding="utf-8"))}
    new = not OUT.exists()
    t0 = time.time(); c0 = D.calls()
    with OUT.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(COLS)
        for y in years:
            for i, tk in enumerate(tks):
                if (tk, y) in done or tk not in cm:
                    continue
                d = D.dart_api("stockTotqySttus.json", corp_code=cm[tk], bsns_year=y, reprt_code="11011")
                rows = [r for r in d.get("list", []) or [] if (r.get("se") or "").strip() == "보통주"]
                if rows:
                    r = rows[0]
                    w.writerow([tk, y, r.get("stlm_dt"), "보통주", r.get("istc_totqy"), r.get("tesstk_co"), r.get("distb_stock_co"), d.get("status")])
                else:
                    w.writerow([tk, y, "", "", "", "", "", d.get("status")])
                if i % 50 == 0:
                    f.flush(); print(y, i, "calls", D.calls(), flush=True)
    print(f"끝 · 호출 {D.calls()-c0}건 · {time.time()-t0:.0f}초", flush=True)

if __name__ == "__main__":
    try:
        main()
    except D.Stop as e:
        print("STOP:", e, flush=True); sys.exit(2)
