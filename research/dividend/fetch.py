# -*- coding: utf-8 -*-
"""[연구 전용] B3 고배당 조사 — DART 자료 받기. 받는 규칙은 측정 전에 고정한다(2026-11-20).

대상 회사  = 2019-01 ~ 2026-11 의 판정일(매월 첫 거래일) 중 한 번이라도 "운영 배제 통과 근사"
            (base.py)를 통과한 종목. 가격만으로 정하므로 배당 결과와 무관하다.
단계(순서 고정 · 호출 수는 dart_calls.txt 에 누적 · 상한 8,000 · 020 이면 전부 멈춤)
 1) list   list.json  pblntf_detail_ty=A001(사업보고서) · 2018-01-01 ~ 2026-11-20 을 분기 창으로 ·
           100건씩 · 회사 구분(corp_cls) 조건 없음(상장폐지 회사 포함). → (회사, 결산 연월)별
           **가장 이른 접수일**(정정·첨부추가 포함해 그 결산기 이름이 처음 나온 날).
 2) fnltt  fnlttMultiAcnt.json  사업연도 2017~2025 각각(그해 보고서의 당기 값만 쓴다) · 100사씩.
           영업이익 = 연결(CFS) 우선, 없으면 별도(OFS). 계정이 없으면 "모름"(조건 불통과).
 3) alot   alotMatter.json(reprt_code=11011). 보고서 한 건에 당기·전기·전전기 3개 연도가 있으므로
           사업연도 2016·2019·2022·2025 보고서로 2014~2025 를 덮는다. 받는 건:
           (가) 선정용 — 종목이 통과한 판정일 t 마다, t 전날까지 접수된 최신 사업보고서의 사업연도 L 을
                list 결과로 구하고(12월 결산 = 그 해, 그 밖 = 결산 연도 − 1), L·L−1·L−2 가 들어 있는
                보고서(2019·2022·2025)를 받는다.
           (나) 2016 보고서(2014~2016)는 (가)에서 2016 이하 연도가 필요한 종목 중 **2019 보고서의
                2017 사업연도 주당 현금배당금이 0보다 큰 종목만** 받는다. 2017 이 무배당이면 2019-01 ~
                2020-03 판정에서 "3개 연도 연속 배당"이 이미 깨지고, 조건 없는 순위·받은 배당에는
                2016 이전 값이 쓰이지 않으므로 결과가 달라지지 않는 생략이다.
           (다) 보충 — 받은 배당 계산용. 처음 통과한 뒤의 보고서 중 (가)에 없던 것(통과하지 못한
                기간의 보고서)을 종목코드 순으로, 누적 7,950건이 될 때까지만 받는다.
                못 받은 종목·연도의 배당은 0원으로 계산되고 건수를 한계에 적는다.
 저장  data/research/dividend/dart_raw.db (sqlite). 이어받기 가능(받은 (회사, 연도)는 다시 안 받음).

[실제 진행 2026-11-20] (가) 6,252건 · (나) 849건을 받은 뒤, (다) 보충은 시작 직후(3건) 멈추고 받지 않았다.
 남은 호출은 fetch2.py 의 (라)(마)에 썼다(이유는 그 머리말). (가)의 '12월 결산이 아니면 결산 연도 − 1' 은
 실제 응답과 달랐다(bsns_year = 결산일이 속한 해) → fetch2.py (라)에서 보정.

사용: fetch.py list | fnltt | alot | plan   (plan = 호출 없이 (가) 건수만 계산)
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import base as B  # noqa: E402
import dart as D  # noqa: E402

RAW = B.OUT / "dart_raw.db"
REPORTS = (2019, 2022, 2025)
SUPP_CAP = 7950
FN_YEARS = tuple(range(2017, 2026))


def db():
    con = sqlite3.connect(RAW)
    con.executescript("""
    create table if not exists filings(corp_code text, stock_code text, report_nm text, rcept_no text primary key, rcept_dt text);
    create table if not exists list_done(win text primary key, pages int, total int);
    create table if not exists opinc(corp_code text, bsns_year int, fs_div text, amount text, thstrm_dt text, rcept_no text,
        primary key(corp_code,bsns_year,fs_div));
    create table if not exists fn_done(bsns_year int, chunk int, n int, primary key(bsns_year,chunk));
    create table if not exists alot(corp_code text, bsns_year int, status text, stlm_dt text, rcept_no text, rows text, why text,
        primary key(corp_code,bsns_year));
    """)
    return con


def corp_map() -> pd.Series:
    c = pd.read_csv(B.OUT / "corp_codes.csv", dtype=str)
    c = c.sort_values("modify_date").drop_duplicates("ticker", keep="last")
    return c.set_index("ticker")["corp_code"]


def targets():
    E = pd.read_pickle(B.OUT / "elig.pkl")
    cm = corp_map()
    tk = [t for t in E.columns[E.any()] if t in cm.index]
    return E, cm, tk


def step_list():
    con = db()
    wins = []
    for y in range(2018, 2027):
        for a, b in (("0101", "0331"), ("0401", "0630"), ("0701", "0930"), ("1001", "1231")):
            if f"{y}{a}" <= "20261120":
                wins.append((f"{y}{a}", min(f"{y}{b}", "20261120")))
    for a, b in wins:
        if con.execute("select 1 from list_done where win=?", (a,)).fetchone():
            continue
        page, tot = 1, 1
        while page <= tot:
            r = D.dart_api("list.json", bgn_de=a, end_de=b, pblntf_detail_ty="A001", page_no=page, page_count=100)
            tot = int(r.get("total_page") or 0)
            for x in r.get("list", []):
                con.execute("insert or replace into filings values(?,?,?,?,?)",
                            (x["corp_code"], x.get("stock_code", ""), x["report_nm"], x["rcept_no"], x["rcept_dt"]))
            page += 1
        con.execute("insert or replace into list_done values(?,?,?)", (a, tot, int(r.get("total_count") or 0)))
        con.commit()
        print(a, b, "pages", tot, "calls", D.calls(), flush=True)


PER = re.compile(r"사업보고서\s*\((\d{4})\.(\d{2})\)")


def first_filings(con) -> pd.DataFrame:
    """(corp_code, 결산 연월) → 가장 이른 접수일. fy = 사업연도(12월 결산 = 그 해, 그 밖 = 결산 연도 − 1)."""
    f = pd.read_sql_query("select corp_code,report_nm,rcept_dt from filings", con)
    m = f["report_nm"].str.extract(PER)
    f = f[m[0].notna()].assign(py=m[0].astype(float), pm=m[1].astype(float))
    f["py"] = f["py"].astype(int)
    f["pm"] = f["pm"].astype(int)
    g = f.groupby(["corp_code", "py", "pm"], as_index=False)["rcept_dt"].min()
    g["fy"] = g["py"].where(g["pm"] == 12, g["py"] - 1)
    g["rcept_d"] = g["rcept_dt"].str.slice(0, 4) + "-" + g["rcept_dt"].str.slice(4, 6) + "-" + g["rcept_dt"].str.slice(6, 8)
    return g


def report_of(fy: int) -> int:
    for r in (2016, 2019, 2022, 2025):
        if r - 2 <= fy <= r:
            return r
    return 0


def plan(con):
    """(가) 선정용 필요 보고서. {ticker: set(보고서 연도)}, 2016 후보 집합, (다) 보충 후보."""
    E, cm, tk = targets()
    ff = first_filings(con)
    by = {c: g.sort_values("rcept_d")[["rcept_d", "fy"]].values.tolist() for c, g in ff.groupby("corp_code")}
    need, need16, supp = {}, set(), {}
    dates = list(E.index)
    for t in tk:
        fl = by.get(cm[t], [])
        s = set()
        el = E[t].values
        first_t = None
        for i, d1 in enumerate(dates):
            if not el[i]:
                continue
            if first_t is None:
                first_t = d1
            fys = [fy for rd, fy in fl if rd < d1]
            # 2018 이전 접수분은 list 창 밖 → 2019-01 판정에서 최신 = 2017 로 본다(없으면)
            L = max(fys) if fys else (2017 if d1 < "2019-04-01" else None)
            if L is None:
                continue
            L = max(L, 2017)
            for fy in (L, L - 1, L - 2):
                r = report_of(fy)
                if r == 2016:
                    need16.add(t)
                elif r:
                    s.add(r)
        need[t] = s
        if first_t:
            fy0 = int(first_t[:4]) - 2
            supp[t] = {r for r in REPORTS if r >= fy0 and r not in s}
    return need, need16, supp, cm


def num(x):
    if x is None:
        return None
    s = str(x).replace(",", "").replace(" ", "").strip()
    if s in ("", "-", "–", "—", "해당사항없음", "N/A"):
        return None
    neg = s.startswith("(") or s.startswith("△") or s.startswith("-")
    s = re.sub(r"[^0-9.]", "", s)
    if s in ("", "."):
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


def get_alot(con, corp: str, year: int, why: str) -> bool:
    if con.execute("select 1 from alot where corp_code=? and bsns_year=?", (corp, year)).fetchone():
        return False
    r = D.dart_api("alotMatter.json", corp_code=corp, bsns_year=str(year), reprt_code="11011")
    rows = r.get("list", [])
    keep = [{k: x.get(k) for k in ("se", "stock_knd", "thstrm", "frmtrm", "lwfr")} for x in rows]
    con.execute("insert or replace into alot values(?,?,?,?,?,?,?)",
                (corp, year, r.get("status"), rows[0].get("stlm_dt") if rows else None,
                 rows[0].get("rcept_no") if rows else None, json.dumps(keep, ensure_ascii=False), why))
    return True


def dps17_positive(con, corp: str) -> bool:
    row = con.execute("select rows from alot where corp_code=? and bsns_year=2019 and status='000'", (corp,)).fetchone()
    if not row:
        return False
    for x in json.loads(row[0]):
        if (x["se"] or "").replace(" ", "").startswith("주당현금배당금") and "우선" not in (x["stock_knd"] or ""):
            v = num(x["lwfr"])
            if v and v > 0:
                return True
    return False


def step_alot():
    con = db()
    need, need16, supp, cm = plan(con)
    n = 0

    def run(jobs, why, cap=D.LIMIT):
        nonlocal n
        for t, y in jobs:
            if D.calls() >= cap:
                print("상한", cap, "에서 멈춤", why, flush=True)
                return False
            if get_alot(con, cm[t], y, why):
                n += 1
                if n % 50 == 0:
                    con.commit()
                if n % 500 == 0:
                    print(time.strftime("%H:%M:%S"), why, "받음", n, "calls", D.calls(), flush=True)
        con.commit()
        return True

    for y in REPORTS:
        if not run([(t, y) for t in sorted(need) if y in need[t]], "sel"):
            return
    j16 = [(t, 2016) for t in sorted(need16) if dps17_positive(con, cm[t])]
    print("2016 보고서 대상", len(j16), "/ 후보", len(need16), flush=True)
    if not run(j16, "sel16"):
        return
    js = [(t, y) for t in sorted(supp) for y in sorted(supp[t])]
    print("보충 후보", len(js), flush=True)
    run(js, "supp", cap=SUPP_CAP)
    left = sum(1 for t, y in js if not con.execute("select 1 from alot where corp_code=? and bsns_year=?", (cm[t], y)).fetchone())
    print("보충 못 받음", left, "calls", D.calls(), flush=True)


def step_fnltt():
    con = db()
    _, cm, tk = targets()
    corps = sorted({cm[t] for t in tk})
    for y in FN_YEARS:
        for k in range(0, len(corps), 100):
            if con.execute("select 1 from fn_done where bsns_year=? and chunk=?", (y, k)).fetchone():
                continue
            r = D.dart_api("fnlttMultiAcnt.json", corp_code=",".join(corps[k:k + 100]), bsns_year=str(y), reprt_code="11011")
            m = 0
            for x in r.get("list", []):
                if (x.get("account_nm") or "").replace(" ", "") == "영업이익":
                    con.execute("insert or replace into opinc values(?,?,?,?,?,?)",
                                (x["corp_code"], y, x.get("fs_div"), x.get("thstrm_amount"), x.get("thstrm_dt"), x.get("rcept_no")))
                    m += 1
            con.execute("insert or replace into fn_done values(?,?,?)", (y, k, m))
            con.commit()
        print("fnltt", y, "calls", D.calls(), flush=True)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "plan":
        need, need16, supp, cm = plan(db())
        print({y: sum(1 for s in need.values() if y in s) for y in REPORTS}, "2016 후보", len(need16),
              "보충 후보", sum(len(s) for s in supp.values()), "대상", len(need))
        sys.exit(0)
    D.load_key()
    t0 = time.time()
    try:
        {"list": step_list, "fnltt": step_fnltt, "alot": step_alot}[cmd]()
    except D.Stop as e:
        print("멈춤:", e, flush=True)
        sys.exit(2)
    print("끝", cmd, "걸린 초", round(time.time() - t0), "calls", D.calls(), flush=True)
