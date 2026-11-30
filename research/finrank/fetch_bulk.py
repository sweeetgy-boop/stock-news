# -*- coding: utf-8 -*-
"""[연구 전용] Open DART '재무정보 일괄다운로드'(키 불필요 · API 호출 수에 들지 않음) 받기.

https://opendart.fss.or.kr/disclosureinfo/fnltt/dwld/main.do 의 목록에서 재무상태표(BS)·
손익계산서(PL) zip 을 2017 사업보고서 ~ 2026 3분기까지 받아 data/research/finrank/bulk/ 에 둔다.
세션 쿠키 + Referer 가 있어야 받아진다. 요청 간격 1초, timeout 필수. 이미 받은 파일은 건너뛴다.
"""
from __future__ import annotations
import re, sys, time
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "research" / "finrank" / "bulk"
MAIN = "https://opendart.fss.or.kr/disclosureinfo/fnltt/dwld/main.do"
LIST = "https://opendart.fss.or.kr/disclosureinfo/fnltt/dwld/list.do"
DOWN = "https://opendart.fss.or.kr/cmm/downloadFnlttZip.do"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    s = requests.Session(); s.headers.update(UA)
    s.get(MAIN, timeout=(5, 30))
    html = s.post(LIST, timeout=(5, 30), headers={"X-Requested-With": "XMLHttpRequest", "Referer": MAIN}).text
    names = sorted(set(re.findall(r"'(\d{4}_[1-4]Q_(?:BS|PL)_\d{14}\.zip)'", html)))
    want = [n for n in names if (int(n[:4]) >= 2018 or n[:7] == "2017_4Q")]
    (OUT / "_index.txt").write_text("\n".join(want) + "\n")
    t0 = time.time(); got = 0
    for n in want:
        dst = OUT / n
        if dst.exists() and dst.stat().st_size > 10000:
            continue
        time.sleep(1.0)
        for attempt in range(3):
            try:
                r = s.get(DOWN, params={"fl_nm": n}, timeout=(5, 180), headers={"Referer": MAIN})
                if r.content[:2] == b"PK":
                    dst.write_bytes(r.content); got += 1
                    break
            except requests.RequestException:
                pass
            time.sleep(5.0 * (attempt + 1))
            s.get(MAIN, timeout=(5, 30))
        else:
            print("FAIL", n, flush=True)
    print(f"목록 {len(want)}개 · 새로 받음 {got}개 · {time.time()-t0:.0f}초", flush=True)


if __name__ == "__main__":
    main()
