# -*- coding: utf-8 -*-
"""[연구 전용] B3 — DART 추가 받기(측정 전에 고정 · 2026-11-20). fetch.py 의 (가)(나) 뒤에 한 번 돈다.

fetch.py 를 돌리다 확인한 두 가지 때문에 (다) 보충 대신 아래 둘에 남은 호출을 쓴다(누적 7,950 에서 멈춤).
 (라) 12월 결산이 아닌 회사(대상 42사): alotMatter 의 bsns_year 는 **결산일이 속한 해**였다(3월 결산의
      2019 = 2019-03 결산). fetch.py (가)는 '결산 연도 − 1' 로 계획해서 한 해씩 어긋났으므로, 올바른 대응으로
      다시 계산해 빠진 보고서(2019·2022·2025, 그리고 2026년에 끝난 사업연도는 bsns_year=2026)를 받는다.
 (마) fnlttMultiAcnt(주요계정)에 영업이익이 없는 회사(주로 금융업): 배당을 한 연도(주당 현금배당금 > 0 ·
      2017 사업연도 이후)에 영업이익이 비어 있는 대상 회사를 종목코드 순으로, 그 연도가 들어 있는 보고서
      (2019·2022·2025)마다 fnlttSinglAcntAll(연결 CFS, 자료 없으면 별도 OFS)을 받는다. 손익계산서(IS·CIS)에서
      계정 ID 가 dart_OperatingIncomeLoss 이거나 계정 이름이 '영업이익'·'영업손익'으로 시작하는 첫 줄의
      당기·전기·전전기 값. 못 받은 회사·연도는 b3.py 가 (연결)당기순이익 부호로 대신한다.
 (다) 보충(통과하지 못한 기간의 배당 보고서)은 받지 않는다 → 그 연도 배당은 SEIBro 금액으로 계산된다.
사용: fetch2.py plan | run
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dart as D  # noqa: E402
import fetch as F  # noqa: E402

CAP = 7950
REPS = (2019, 2022, 2025)


def plan_nondec(con):
    E, cm, tk = F.targets()
    ff = F.first_filings(con)
    by = {c: g.sort_values("rcept_d")[["rcept_d", "py", "pm"]].values.tolist() for c, g in ff.groupby("corp_code")}
    jobs = []
    for t in sorted(tk):
        fl = [x for x in by.get(cm[t], [])]
        if not fl or all(pm == 12 for _, _, pm in fl):
            continue
        need = set()
        for d1 in E.index[E[t].values]:
            ys = [py for rd, py, pm in fl if rd < d1]
            if not ys:
                continue
            L = max(ys)
            for y in (L, L - 1, L - 2):
                if y >= 2026:
                    need.add(2026)
                else:
                    r = F.report_of(y)
                    if r in REPS:
                        need.add(r)
        for y in sorted(need):
            if not con.execute("select 1 from alot where corp_code=? and bsns_year=?", (cm[t], y)).fetchone():
                jobs.append((t, y))
    return jobs, cm


def plan_opinc():
    import b3 as M
    w, _ = M.load_world()
    E, cm, tk = F.targets()
    jobs = []
    for t in sorted(tk):
        ys = {int(pe[:4]) for pe, r in w.fy.get(t, {}).items()
              if pe >= "2017" and r["dps"] and r["dps"] > 0 and r.get("opsrc") not in ("주요계정", "전체재무제표")}
        for r in sorted({F.report_of(y) for y in ys} & set(REPS)):
            jobs.append((t, r))
    return jobs, cm


def pick_op(rows):
    for x in rows:
        if x.get("sj_div") not in ("IS", "CIS"):
            continue
        nm = re.sub(r"^[\sⅠ-Ⅻ0-9IVX.()]+", "", (x.get("account_nm") or "")).replace(" ", "")
        if x.get("account_id") == "dart_OperatingIncomeLoss" or nm.startswith("영업이익") or nm.startswith("영업손익"):
            return x
    return None


def run():
    con = F.db()
    con.execute("create table if not exists opinc_all(corp_code text, bsns_year int, fs_div text, thstrm text, frmtrm text, "
                "bfefrmtrm text, account_nm text, status text, primary key(corp_code,bsns_year))")
    jobs, cm = plan_nondec(con)
    print("(라) 대상", len(jobs), flush=True)
    for t, y in jobs:
        if D.calls() >= CAP:
            break
        F.get_alot(con, cm[t], y, "nondec")
    con.commit()
    jobs, cm = plan_opinc()
    print("(마) 대상", len(jobs), "calls", D.calls(), flush=True)
    done = 0
    for t, y in jobs:
        if con.execute("select 1 from opinc_all where corp_code=? and bsns_year=?", (cm[t], y)).fetchone():
            continue
        row, st, fs_used = None, None, None
        for fs in ("CFS", "OFS"):
            if D.calls() >= CAP:
                break
            r = D.dart_api("fnlttSinglAcntAll.json", corp_code=cm[t], bsns_year=str(y), reprt_code="11011", fs_div=fs)
            st, fs_used = r.get("status"), fs
            row = pick_op(r.get("list", []))
            if row or st == "000":
                break
        if st is None:
            print("상한에서 멈춤", flush=True)
            break
        con.execute("insert or replace into opinc_all values(?,?,?,?,?,?,?,?)",
                    (cm[t], y, fs_used, row and row.get("thstrm_amount"), row and row.get("frmtrm_amount"),
                     row and row.get("bfefrmtrm_amount"), row and row.get("account_nm"), "000" if row else (st or "")))
        done += 1
        if done % 20 == 0:
            con.commit()
    con.commit()
    left = sum(1 for t, y in jobs if not con.execute("select 1 from opinc_all where corp_code=? and bsns_year=?", (cm[t], y)).fetchone())
    print("(마) 받음", done, "· 못 받음", left, "calls", D.calls(), flush=True)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "plan":
        con = F.db()
        j1, _ = plan_nondec(con)
        j2, _ = plan_opinc()
        print("(라)", len(j1), "(마)", len(j2), "회사", len({t for t, _ in j2}))
        sys.exit(0)
    D.load_key()
    t0 = time.time()
    try:
        run()
    except D.Stop as e:
        print("멈춤:", e, flush=True)
        sys.exit(2)
    print("끝 걸린 초", round(time.time() - t0), "calls", D.calls(), flush=True)
