# -*- coding: utf-8 -*-
"""[연구 전용] 지지 구간 조사용 일별 수정주가 적재.

운영 DB(data/quant.db)와 무관한 **별도 파일**에 쓴다:
    data/research/prices_adj.db   (git 무시 대상)

출처: 네이버 금융 차트(fchart.stock.naver.com/sise.nhn) 수정주가(분할·병합·증자
반영, 현금배당 미반영). FinanceDataReader.DataReader(종목코드)가 쓰는 주소와
같다. 키가 필요 없다. 종목당 요청 1건.
  ※ FinanceDataReader 를 그대로 4개 스레드로 돌렸더니 300건 안쪽에서 응답이
    멈췄다(요청에 타임아웃이 없어 그대로 매달림 · 2026-11-20). 그래서 같은
    주소를 직접, **한 줄로 · 타임아웃 · 간격을 두고** 받는다.

종목 범위(운영 종목 마스터와 같은 배제 규칙을 이름·코드로 적용):
    상장      fdr.StockListing('KRX')            KOSPI · KOSDAQ(GLOBAL 포함)
    상장폐지  fdr.StockListing('KRX-DELISTING')  측정 창 시작 이후 폐지된 주권·보통주
    공통 배제 스팩·리츠·ETN 등 이름 키워드(universe.EXCLUDE_KEYWORDS) · 우선주(코드 끝자리 ≠ 0)

거래정지일(시가 0 · 거래량 0, 종가만 이월)은 행을 넣지 않는다.
이미 받은 종목은 건너뛴다(다시 실행하면 이어 받는다).

사용: venv/bin/python -I research/support_zone/fetch_prices.py [--start 2018-01-01] [--end 2026-11-19]
"""
from __future__ import annotations

import argparse
import re
import sqlite3
import sys
import time
import warnings
from contextlib import closing
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

OUT = ROOT / "data" / "research" / "prices_adj.db"
DELIST_SINCE = "2021-11-01"       # 측정 창(최근 5년) 시작 직전부터
SCHEMA = """
CREATE TABLE IF NOT EXISTS prices (
  ticker TEXT NOT NULL, d TEXT NOT NULL,
  o REAL, h REAL, l REAL, c REAL, v REAL,
  PRIMARY KEY (ticker, d)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS meta (
  ticker TEXT PRIMARY KEY, name TEXT, market TEXT,
  status TEXT,             -- listed / delisted
  delisted TEXT, reason TEXT,
  rows INTEGER, first_d TEXT, last_d TEXT, fetched TEXT, error TEXT
);
CREATE TABLE IF NOT EXISTS idx (
  name TEXT NOT NULL, d TEXT NOT NULL, c REAL, PRIMARY KEY (name, d)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS info (k TEXT PRIMARY KEY, v TEXT);
"""


def universe() -> pd.DataFrame:
    import FinanceDataReader as fdr
    from stocknews.universe import MARKETS_WANTED, _is_common_share, is_tradable_name

    cur = fdr.StockListing("KRX")
    cur = cur[cur["Market"].isin(MARKETS_WANTED)].copy()
    cur["market"] = cur["Market"].map(MARKETS_WANTED)
    a = pd.DataFrame({"ticker": cur["Code"].astype(str), "name": cur["Name"],
                      "market": cur["market"], "status": "listed",
                      "delisted": None, "reason": None})
    de = fdr.StockListing("KRX-DELISTING")
    de["DelistingDate"] = pd.to_datetime(de["DelistingDate"], errors="coerce")
    de = de[(de["DelistingDate"] >= DELIST_SINCE) & (de["SecuGroup"] == "주권")
            & (de["Kind"] == "보통주") & de["Market"].isin(["KOSPI", "KOSDAQ"])]
    b = pd.DataFrame({"ticker": de["Symbol"].astype(str), "name": de["Name"],
                      "market": de["Market"], "status": "delisted",
                      "delisted": de["DelistingDate"].dt.strftime("%Y-%m-%d"),
                      "reason": de["Reason"]})
    b = b.sort_values("delisted").drop_duplicates("ticker", keep="last")
    # 같은 코드가 지금도 상장돼 있으면(이전상장 등) 상장 쪽을 쓴다.
    b = b[~b["ticker"].isin(set(a["ticker"]))]
    u = pd.concat([a, b], ignore_index=True)
    n0 = len(u)
    keep = u["name"].map(is_tradable_name) & u["ticker"].map(_is_common_share)
    u = u[keep].reset_index(drop=True)
    print(f"종목 범위: 상장 {int((u.status == 'listed').sum())} · 상장폐지 "
          f"{int((u.status == 'delisted').sum())} (배제 {n0 - len(u)}: 스팩·리츠·우선주 등)",
          flush=True)
    return u


URL = "https://fchart.stock.naver.com/sise.nhn"
ITEM = re.compile(r'<item data="(.*?)" />')
_SES = None


def fetch_one(code: str, start: str, end: str, count: int, pause: float):
    """(code, rows | None, error). rows = 거래가 있었던 날만."""
    global _SES
    import requests
    if _SES is None:
        _SES = requests.Session()
        _SES.headers["User-Agent"] = "Mozilla/5.0 (research; daily-bars)"
    last = None
    for k in range(4):
        try:
            r = _SES.get(URL, params={"symbol": code, "timeframe": "day",
                                      "count": count, "requestType": 0},
                         timeout=(5, 20))
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            break
        except Exception as exc:  # noqa: BLE001
            last = f"{type(exc).__name__}: {exc}"[:150]
            _SES = None
            time.sleep(15 * (k + 1))        # 막히면 넉넉히 쉰다
            import requests as _r
            _SES = _r.Session()
            _SES.headers["User-Agent"] = "Mozilla/5.0 (research; daily-bars)"
    else:
        return code, None, last
    time.sleep(pause)
    s0, e0 = start.replace("-", ""), end.replace("-", "")
    rows = []
    for item in ITEM.findall(r.text):
        f = item.split("|")
        if len(f) < 6 or not (s0 <= f[0] <= e0):
            continue
        try:
            o, h, lo, c, v = (float(x) for x in f[1:6])
        except ValueError:
            continue
        if v > 0 and o > 0 and c > 0:
            rows.append((code, f"{f[0][:4]}-{f[0][4:6]}-{f[0][6:]}", o, h, lo, c, v))
    rows.sort(key=lambda x: x[1])
    return code, rows, None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2018-01-01")
    ap.add_argument("--end", default="2026-11-19")
    ap.add_argument("--pause", type=float, default=0.12, help="요청 사이 간격(초)")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    u = universe()
    if a.limit:
        u = u.head(a.limit)
    with closing(sqlite3.connect(OUT)) as con:
        con.executescript(SCHEMA)
        done = {r[0] for r in con.execute("SELECT ticker FROM meta WHERE error IS NULL")}
        todo = u[~u["ticker"].isin(done)]
        print(f"받을 종목 {len(todo)} (이미 받음 {len(done)}) · {a.start} ~ {a.end}", flush=True)
        info = {r.ticker: r for r in u.itertuples()}
        t0 = time.time()
        n = bad = 0
        from datetime import date
        count = int((date.fromisoformat(a.end) - date.fromisoformat(a.start)).days * 0.72) + 60
        for code in list(todo["ticker"]):
            code, rows, err = fetch_one(code, a.start, a.end, count, a.pause)
            r = info[code]
            n += 1
            if err is not None:
                bad += 1
            else:
                con.executemany("INSERT OR REPLACE INTO prices VALUES (?,?,?,?,?,?,?)", rows)
            con.execute(
                "INSERT OR REPLACE INTO meta VALUES (?,?,?,?,?,?,?,?,?,datetime('now','localtime'),?)",
                (code, r.name, r.market, r.status, r.delisted, r.reason,
                 len(rows or []), rows[0][1] if rows else None,
                 rows[-1][1] if rows else None, err))
            if n % 100 == 0:
                con.commit()
                print(f"  {n}/{len(todo)} · 실패 {bad} · {time.time() - t0:.0f}s", flush=True)
            if bad >= 5 and bad > n * 0.2:
                print("실패가 많아 멈춥니다 (다시 실행하면 이어 받습니다)", flush=True)
                break
        con.commit()
        import FinanceDataReader as fdr
        for name, sym in (("KOSPI", "KS11"), ("KOSDAQ", "KQ11")):
            s = fdr.DataReader(sym, "2016-01-01", a.end)["Close"].dropna()
            con.executemany("INSERT OR REPLACE INTO idx VALUES (?,?,?)",
                            [(name, d.strftime("%Y-%m-%d"), float(c)) for d, c in s.items()])
        con.executemany("INSERT OR REPLACE INTO info VALUES (?,?)",
                        [("start", a.start), ("end", a.end),
                         ("source", "fchart.stock.naver.com sise.nhn (네이버 수정주가 · 일봉)"),
                         ("delist_since", DELIST_SINCE)])
        con.commit()
        tot = con.execute("SELECT COUNT(*), COUNT(DISTINCT ticker), MIN(d), MAX(d) FROM prices").fetchone()
        print(f"완료: 시세 {tot[0]:,}행 · {tot[1]}종목 · {tot[2]} ~ {tot[3]} · 실패 {bad} · "
              f"{time.time() - t0:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
