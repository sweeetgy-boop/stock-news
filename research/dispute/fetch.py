# -*- coding: utf-8 -*-
"""[연구 전용] 경영권 분쟁 후보 공시 수집 (2019-01-01 ~ 2026-11-19). 운영 DB 와 무관.

출처
  KIND 상세검색(kind.krx.co.kr · 제목 앞부분 검색 · 접수 시각 표시 · 상장폐지 법인 포함)
      "소송등의제기" · "공개매수신고서" · "의결권대리행사권유" — 연도별, 100건씩, 1.2초 간격
  Open DART 목록 API(list.json · 3개월 창)
      D004(공개매수) · D003(의결권대리행사권유) 전체, D001(대량보유) 분기별 건수,
      I001(수시공시) 2020-03 · 2023-03 두 달 전체(= KIND 와 대조용)
결과  data/research/dispute/raw_kind.csv · raw_dart.csv · counts.json
다시 실행하면 이미 받은 묶음은 건너뛴다.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dart  # noqa: E402

OUT = dart.OUT
END = "2026-11-19"
YEARS = range(2019, 2027)
KIND_URL = "https://kind.krx.co.kr/disclosure/details.do"
KIND_TITLES = ("소송등의제기", "공개매수신고서", "의결권대리행사권유")
ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)


def clean(x: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x)).strip()


def kind_page(s, title, fd, td, page):
    data = {"method": "searchDetailsSub", "currentPageSize": "100", "pageIndex": str(page), "orderMode": "1",
            "orderStat": "D", "forward": "details_sub", "searchCodeType": "", "repIsuSrtCd": "",
            "searchCorpName": "", "fromDate": fd, "toDate": td, "reportNm": title, "reportNmTemp": title}
    for attempt in range(3):
        try:
            r = s.post(KIND_URL, data=data, timeout=(5, 30))
            r.raise_for_status()
            break
        except requests.RequestException:
            time.sleep(3.0 * (attempt + 1))
    else:
        raise RuntimeError("KIND 요청 실패")
    t = r.text
    m = re.search(r"전체\s*<em>([\d,]+)</em>", t)
    total = int(m.group(1).replace(",", "")) if m else 0
    out = []
    for row in ROW.findall(t):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if len(tds) < 5:
            continue
        code = re.search(r"companysummary_open\('(\w+)'", tds[2])
        acpt = re.search(r"openDisclsViewer\('(\d+)'", tds[3])
        mk = re.search(r"alt='([^']+)'", tds[2])
        out.append({"query": title, "dt": clean(tds[1]), "market": mk.group(1) if mk else "",
                    "code5": code.group(1) if code else "", "name": clean(tds[2]),
                    "delisted": int("상장폐지" in tds[2]), "acptno": acpt.group(1) if acpt else "",
                    "title": clean(tds[3]), "submitter": clean(tds[4])})
    return total, out


def fetch_kind() -> pd.DataFrame:
    path = OUT / "raw_kind.csv"
    if path.exists():
        return pd.read_csv(path, dtype=str)
    s = requests.Session()
    s.headers.update({"User-Agent": "Mozilla/5.0",
                      "Referer": "https://kind.krx.co.kr/disclosure/details.do?method=searchDetailsMain"})
    rows, n_req = [], 0
    for title in KIND_TITLES:
        for y in YEARS:
            fd, td = f"{y}-01-01", min(f"{y}-12-31", END)
            page = 1
            while True:
                total, got = kind_page(s, title, fd, td, page)
                n_req += 1
                rows += got
                time.sleep(1.2)
                if page * 100 >= total or not got:
                    break
                page += 1
            print(f"KIND {title} {y}: {total}건", flush=True)
    df = pd.DataFrame(rows).drop_duplicates(subset=["acptno", "query"])
    df.to_csv(path, index=False)
    print(f"KIND 요청 {n_req}건 · 행 {len(df)}", flush=True)
    return df


def quarters():
    for y in YEARS:
        for a, b in (("0101", "0331"), ("0401", "0630"), ("0701", "0930"), ("1001", "1231")):
            bgn, end = f"{y}{a}", min(f"{y}{b}", END.replace("-", ""))
            if bgn <= END.replace("-", ""):
                yield bgn, end


def dart_all(tag: str, bgn: str, end: str, **kw) -> list[dict]:
    out, page = [], 1
    while True:
        d = dart.dart_list(bgn_de=bgn, end_de=end, page_no=page, page_count=100, **kw)
        for it in d.get("list") or []:
            out.append({"tag": tag, **{k: (it.get(k) or "").strip() for k in
                                       ("corp_code", "corp_name", "stock_code", "corp_cls", "report_nm",
                                        "rcept_no", "flr_nm", "rcept_dt", "rm")}})
        if page >= int(d.get("total_page") or 1):
            break
        page += 1
    return out


def fetch_dart() -> tuple[pd.DataFrame, dict]:
    path, cpath = OUT / "raw_dart.csv", OUT / "counts.json"
    if path.exists() and cpath.exists():
        return pd.read_csv(path, dtype=str), json.loads(cpath.read_text())
    assert dart.load_key()
    rows, counts = [], {"D001_total": {}, "D001_sample": {}}
    for bgn, end in quarters():
        rows += dart_all("D004", bgn, end, pblntf_detail_ty="D004")
        rows += dart_all("D003", bgn, end, pblntf_detail_ty="D003")
        d = dart.dart_list(bgn_de=bgn, end_de=end, pblntf_detail_ty="D001", page_no=1, page_count=100)
        counts["D001_total"][bgn] = int(d.get("total_count") or 0)
        print(f"DART {bgn}~{end}: 누적 행 {len(rows)} · D001 {counts['D001_total'][bgn]}건 · 호출 {dart.calls()}", flush=True)
    # 대량보유 서식 구분(일반/약식) 비율 표본: 2024-01-01 ~ 2024-03-31 전체
    d1 = dart_all("D001", "20240101", "20240331", pblntf_detail_ty="D001")
    nm = pd.Series([re.sub(r"^\[[^\]]+\]", "", r["report_nm"]) for r in d1])
    counts["D001_sample"] = {"window": "2024-01-01~2024-03-31", **nm.value_counts().to_dict()}
    # 수시공시 두 달 전체 — KIND 와 대조
    for bgn, end in (("20200301", "20200331"), ("20230301", "20230331")):
        got = dart_all("I001", bgn, end, pblntf_detail_ty="I001")
        counts[f"I001_{bgn}"] = len(got)
        rows += [r for r in got if "소송" in r["report_nm"]]
        print(f"DART I001 {bgn}~{end}: {len(got)}건 · 호출 {dart.calls()}", flush=True)
    # 대량보유 세부 API 에 보유 목적 항목이 있는지 (삼성전자 1건)
    m = dart.dart_api("majorstock.json", corp_code="00126380")
    counts["majorstock_fields"] = sorted((m.get("list") or [{}])[0].keys())
    df = pd.DataFrame(rows).drop_duplicates(subset=["rcept_no"])
    df.to_csv(path, index=False)
    counts["dart_calls"] = dart.calls()
    cpath.write_text(json.dumps(counts, ensure_ascii=False, indent=1))
    return df, counts


if __name__ == "__main__":
    k = fetch_kind()
    d, c = fetch_dart()
    print("KIND 행", len(k), "· DART 행", len(d), "· DART 호출", dart.calls())
