# -*- coding: utf-8 -*-
"""[연구 전용] DART 일괄 재무제표(txt) → data/research/finrank/fin.db (stmt · filing).

추출 규칙 — 측정 전에 고정 (finrank.py 머리말 [재무 항목] 과 같다)
  대상 파일: 재무상태표(별도·연결), 손익계산서·포괄손익계산서(별도·연결). 금융기타·보험·은행·증권
            서식 파일은 읽지 않는다(그 업종은 대상에서 빠진다). 통화가 KRW 가 아닌 행은 버린다.
  항목코드는 접두사(ifrs-full_ · ifrs_ · dart_)를 떼고 비교한다. 이름은 공백을 모두 뺀 뒤 비교.
  유동자산   코드 CurrentAssets            (없으면 이름 = 유동자산)
  유동부채   코드 CurrentLiabilities       (없으면 이름 = 유동부채)
  부채총계   코드 Liabilities              (없으면 이름 = 부채총계)
  유형자산   코드 PropertyPlantAndEquipment(없으면 이름이 '유형자산' 으로 시작하는 첫 행)
  현금       코드 CashAndCashEquivalents   (없으면 이름이 '현금및현금성자산' 으로 시작하는 첫 행)
  영업이익   코드 OperatingIncomeLoss      (없으면 이름이 '영업이익' 으로 시작하거나 '영업손익' 으로
             시작하는 첫 행. '영업손실' 로만 적힌 행은 부호를 알 수 없어 쓰지 않는다)
             손익계산서 파일을 먼저 보고, 없으면 포괄손익계산서 파일.
             당기 누적 = 13번째 값 칸(분기·반기는 '누적', 사업보고서는 '당기').
             1분기보고서에서 누적 칸이 비면 3개월 칸. 전년 같은 기간 누적 = '전기 … 누적' 칸.
  차입금     재무상태표에서 이름에 '차입금'·'사채'·'차입부채'·'유동성장기부채' 중 하나가 들어 있고
             '자산'·'대여'·'미수'·'리스'·'할인'·'할증'·'이자'·'보증'·'충당'·'파생'·'옵션'·'평가'·
             '선급'·'조정'·'전환권'·'대가'·'채권' 이 들어 있지 않은 행의 합. 들여쓰기(계층)로 보아
             이미 센 행의 하위 행은 다시 세지 않는다.
             그런 행이 하나도 없는 회사는 차입금을 '금융부채' 로 묶어 적은 경우가 있어(예: 단기금융부채·
             장기금융부채), 이름이 정확히 단기금융부채·장기금융부채·유동금융부채·비유동금융부채·
             유동성금융부채·금융부채 인 행의 합을 쓴다(nd 를 음수로 기록 · '기타…금융부채' 는 넣지
             않는다). 그것도 없으면 0.
             (리스부채·상환전환우선주부채는 넣지 않는다. 금융부채 묶음에는 리스·파생이 섞일 수 있다 — 근사)
  같은 (종목·결산기준일·연결/별도)가 여러 파일에 있으면 먼저 읽은 것(최신 연도 파일부터 읽음).
접수일: filings.csv(list.json · pblntf_ty=A)에서 (종목코드, 보고서 기간 YYYY.MM) 의 **가장 이른**
  접수일(정정 포함 전부 중 최솟값 = 원본 접수일). 수치는 일괄 파일 생성 시점 기준이라
  그 뒤 정정이 반영돼 있을 수 있다(근사).
"""
from __future__ import annotations
import csv, re, sqlite3, sys, time, zipfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "research" / "finrank"
BULK = OUT / "bulk"
DB = OUT / "fin.db"

PREFIX = re.compile(r"^(ifrs-full_|ifrs_|dart_)")
DEBT_IN = ("차입금", "사채", "차입부채", "유동성장기부채")
DEBT_OUT = ("자산", "대여", "미수", "리스", "할인", "할증", "이자", "보증", "충당", "파생", "옵션", "평가",
            "선급", "조정", "전환권", "대가", "채권")
DEBT_TIER2 = ("단기금융부채", "장기금융부채", "유동금융부채", "비유동금융부채", "유동성금융부채", "금융부채")
BS_CODE = {"CurrentAssets": "ca", "CurrentLiabilities": "cl", "Liabilities": "tl",
           "PropertyPlantAndEquipment": "ppe", "CashAndCashEquivalents": "cash"}
BS_NAME_EQ = {"유동자산": "ca", "유동부채": "cl", "부채총계": "tl"}
BS_NAME_START = (("유형자산", "ppe"), ("현금및현금성자산", "cash"))
SKIP_FILE = ("금융기타", "보험", "은행", "증권")


def num(s: str):
    s = s.strip().replace(",", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def norm(name: str) -> str:
    return re.sub(r"\s+", "", name)


def is_debt(nm: str) -> bool:
    return any(k in nm for k in DEBT_IN) and not any(k in nm for k in DEBT_OUT)


def is_oi_name(nm: str) -> bool:
    nm = re.sub(r"^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩIVX0-9.\s]+", "", nm)
    return nm.startswith("영업이익") or nm.startswith("영업손익")


def parse_bs_rows(rows):
    """한 종목·한 결산일·한 구분의 재무상태표 행들(파일 순서) → dict. rows: (code, rawname, 당기값)."""
    out = {}
    fb = {}
    debt = 0.0; nd = 0
    debt2 = 0.0; nd2 = 0
    stack = []                       # (depth, 1차 일치, 2차 일치)
    for code, raw, v in rows:
        depth = len(raw) - len(raw.lstrip(" "))
        nm = norm(raw)
        while stack and stack[-1][0] >= depth:
            stack.pop()
        m = is_debt(nm)
        m2 = nm in DEBT_TIER2
        anc = any(x[1] for x in stack)
        anc2 = any(x[2] for x in stack)
        stack.append((depth, m or anc, m2 or anc2))
        if m and not anc and v is not None:
            debt += v; nd += 1
        if m2 and not anc2 and v is not None:
            debt2 += v; nd2 += 1
        key = BS_CODE.get(PREFIX.sub("", code))
        if key and key not in out and v is not None:
            out[key] = v
        k2 = BS_NAME_EQ.get(nm)
        if k2 and k2 not in fb and v is not None:
            fb[k2] = v
        for st, k3 in BS_NAME_START:
            if nm.startswith(st) and k3 not in fb and v is not None:
                fb[k3] = v
    for k, v in fb.items():
        out.setdefault(k, v)
    if nd == 0 and nd2 > 0:
        debt, nd = debt2, -nd2
    out["debt"] = debt; out["nd"] = nd
    return out


def parse_pl_rows(rows, kind):
    """rows: (code, rawname, [당기3개월, 당기누적, 전기3개월, 전기누적]) → (누적, 전년누적) 또는 None."""
    pick = None
    for code, raw, vals in rows:
        if PREFIX.sub("", code) == "OperatingIncomeLoss":
            pick = vals; break
    if pick is None:
        for code, raw, vals in rows:
            if is_oi_name(norm(raw)):
                pick = vals; break
    if pick is None:
        return None
    cur, prev = pick[1], pick[3]
    if kind == "1분기보고서":
        if cur is None:
            cur = pick[0]
        if prev is None:
            prev = pick[2]
    if cur is None:
        return None
    return cur, prev


def zname(n: str) -> str:
    try:
        return n.encode("cp437").decode("cp949")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return n


def read_txt(z, n):
    """(ticker, pend, fs, kind, fm, sector) 별 행 묶음을 파일 순서대로 낸다."""
    groups = defaultdict(list)
    order = []
    with z.open(n) as f:
        first = True
        for bline in f:
            line = bline.decode("cp949", "replace").rstrip("\r\n")
            if first:
                first = False
                continue
            p = line.split("\t")
            if len(p) < 13 or p[9] != "KRW":
                continue
            tk = p[1].strip("[]")
            fs = "CFS" if "연결" in p[0] else "OFS"
            key = (tk, p[7], fs, p[8], p[6], p[5])
            if key not in groups:
                order.append(key)
            groups[key].append((p[10], p[11], [num(x) for x in p[12:16]] + [None] * 4))
    return order, groups


def build():
    t0 = time.time()
    if DB.exists():
        DB.unlink()
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE stmt (ticker TEXT, pend TEXT, fs TEXT, kind TEXT, fm TEXT, sector TEXT,
        ca REAL, cl REAL, tl REAL, ppe REAL, cash REAL, debt REAL, nd INTEGER,
        oi_cum REAL, oi_prev REAL, src TEXT, PRIMARY KEY (ticker, pend, fs))""")
    con.execute("CREATE TABLE filing (ticker TEXT, ym TEXT, rcept_dt TEXT, n INTEGER, last_dt TEXT, PRIMARY KEY (ticker, ym))")
    bs = {}; pl = {}; meta = {}
    zips = sorted(BULK.glob("*.zip"), reverse=True)           # 최신 연도 파일부터
    for zp in zips:
        is_bs = "_BS_" in zp.name
        with zipfile.ZipFile(zp) as z:
            names = sorted(z.namelist(), key=zname)           # 02_손익계산서 가 03_포괄 보다 먼저
            for n in names:
                nm = zname(n)
                if any(s in nm for s in SKIP_FILE):
                    continue
                order, groups = read_txt(z, n)
                for key in order:
                    tk, pend, fs, kind, fm, sector = key
                    k = (tk, pend, fs)
                    meta.setdefault(k, (kind, fm, sector, zp.name[:7]))
                    if is_bs:
                        if k not in bs:
                            bs[k] = parse_bs_rows([(c, r, v[0]) for c, r, v in groups[key]])
                    else:
                        if k not in pl:
                            r = parse_pl_rows(groups[key], kind)
                            if r is not None:
                                pl[k] = r
        print(zp.name, len(bs), len(pl), f"{time.time()-t0:.0f}s", flush=True)
    rows = []
    for k in set(bs) | set(pl):
        b = bs.get(k, {}); p = pl.get(k)
        kind, fm, sector, src = meta[k]
        rows.append((k[0], k[1], k[2], kind, fm, sector, b.get("ca"), b.get("cl"), b.get("tl"), b.get("ppe"),
                     b.get("cash"), b.get("debt"), b.get("nd"), p[0] if p else None, p[1] if p else None, src))
    con.executemany("INSERT INTO stmt VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.commit()
    print("stmt", len(rows), flush=True)
    load_filings(con)
    con.close()


def load_filings(con):
    src = OUT / "filings.csv"
    if not src.exists():
        return
    con.execute("DELETE FROM filing")
    agg = {}
    pat = re.compile(r"(사업보고서|반기보고서|분기보고서)\s*\((\d{4})\.(\d{2})\)")
    with src.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            tk = (r["stock_code"] or "").strip()
            m = pat.search(r["report_nm"] or "")
            if not tk or not m:
                continue
            ym = f"{m.group(2)}-{m.group(3)}"
            dt = r["rcept_dt"] or ""
            if len(dt) != 8 or not dt.isdigit():
                continue
            dt = f"{dt[:4]}-{dt[4:6]}-{dt[6:8]}"
            a = agg.get((tk, ym))
            if a is None:
                agg[(tk, ym)] = [dt, 1, dt]
            else:
                a[0] = min(a[0], dt); a[1] += 1; a[2] = max(a[2], dt)
    con.executemany("INSERT INTO filing VALUES (?,?,?,?,?)", [(k[0], k[1], v[0], v[1], v[2]) for k, v in agg.items()])
    con.commit()
    print("filing", len(agg), flush=True)


if __name__ == "__main__":
    if "--filings-only" in sys.argv:
        c = sqlite3.connect(DB); load_filings(c); c.close()
    else:
        build()
