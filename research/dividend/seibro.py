# -*- coding: utf-8 -*-
"""[연구 전용] B3 — 배당 기준일·지급일 받기 (예탁결제원 증권정보포털 SEIBro "배당내역 전체검색").

DART alotMatter 에는 배당 기준일이 없다. SEIBro 는 권리(배당) 건별로 배정 기준일(RGT_STD_DT) ·
현금 지급 개시일(TH1_PAY_TERM_BEGIN_DT) · 주당 현금배당금(CASH_ALOC_AMT) · 종목코드 · 주식 종류 ·
결산월을 준다(분기·중간배당도 건별로 따로 나온다. 구분 이름은 모두 '현금배당'). 키 없음 · 개인정보 없음.
기준일 2017-12-01 ~ 2026-11-20 을 달 단위로 나눠 받는다(요청 간격 1초 · timeout).
저장  data/research/dividend/seibro.csv
"""
from __future__ import annotations

import csv
import re
import sys
import time
from pathlib import Path

import requests

OUT = Path(__file__).resolve().parents[2] / "data" / "research" / "dividend"
URL = "https://seibro.or.kr/websquare/engine/proworks/callServletService.jsp"
HEAD = {"User-Agent": "Mozilla/5.0", "Content-Type": "application/xml; charset=UTF-8", "Accept": "application/xml",
        "Referer": "https://seibro.or.kr/websquare/control.jsp?w2xPath=/IPORTAL/user/company/BIP_CNTS01041V.xml&menuNo=286"}
COLS = ("RGT_STD_DT", "TH1_PAY_TERM_BEGIN_DT", "SHOTN_ISIN", "KOR_SECN_NM", "LIST_TPNM", "RGT_RSN_DTAIL_SORT_NM",
        "SECN_DTAIL_KANM", "CASH_ALOC_AMT", "STK_ALOC_RATIO", "PVAL", "SETACC_MMDD", "ISSUCO_CUSTNO")
MAXROW = 6000


def query(a: str, b: str):
    body = (f'<reqParam action="divStatInfoPList" task="ksd.safe.bip.cnts.Company.process.EntrFnafInfoPTask">'
            f'<RGT_STD_DT_FROM value="{a}"/><RGT_STD_DT_TO value="{b}"/><ISSUCO_CUSTNO value=""/><KOR_SECN_NM value=""/>'
            f'<SECN_KACD value=""/><RGT_RSN_DTAIL_SORT_CD value=""/><LIST_TPCD value=""/><START_PAGE value="1"/>'
            f'<END_PAGE value="{MAXROW}"/><MENU_NO value="286"/><CMM_BTN_ABBR_NM value="allview,allview,print,hwp,word,pdf,searchIcon,seach,xls,link,link,wide,wide,top,"/>'
            f'<W2XPATH value="/IPORTAL/user/company/BIP_CNTS01041V.xml"/></reqParam>')
    for attempt in range(3):
        try:
            r = requests.post(URL, data=body.encode("utf-8"), headers=HEAD, timeout=(5, 90))
            t = r.content.decode("utf-8", "replace")
            if r.status_code == 200 and "<vector" in t:
                break
        except requests.RequestException:
            pass
        time.sleep(3 * (attempt + 1))
    else:
        raise RuntimeError(f"SEIBro 실패 {a}")
    rows = [dict(re.findall(r'<(\w+) value="([^"]*)"/>', m.group(1))) for m in re.finditer(r"<result>(.*?)</result>", t, re.S)]
    return rows


def months(a="201712", b="202611"):
    y, m = int(a[:4]), int(a[4:])
    while f"{y}{m:02d}" <= b:
        last = 31 if m in (1, 3, 5, 7, 8, 10, 12) else 30 if m != 2 else (29 if y % 4 == 0 else 28)
        yield f"{y}{m:02d}01", f"{y}{m:02d}{last}"
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


if __name__ == "__main__":
    out = OUT / "seibro.csv"
    n = 0
    t0 = time.time()
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        for a, b in months():
            rows = query(a, min(b, "20261120"))
            if len(rows) >= MAXROW:
                raise RuntimeError(f"행 수 상한 {a}")
            for r in rows:
                w.writerow([r.get(c, "") for c in COLS])
            n += len(rows)
            print(a, len(rows), flush=True)
            time.sleep(1.0)
    print("끝", n, "행", round(time.time() - t0), "초")
