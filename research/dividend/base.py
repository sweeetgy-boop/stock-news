# -*- coding: utf-8 -*-
"""[연구 전용] B3 고배당 조사 — 가격 재료와 "운영 배제 통과" 근사(가격으로 재현되는 것만).

rebound.py 의 판정용 범위 ⓐ·ⓒ 와 같은 식(ⓑ 거래대금 하위 30% 는 운영 배제 규칙이 아니므로 넣지 않는다):
  ⓐ 이름·코드 배제(스팩·리츠·ETN·우선주) — prices_adj.db 를 받을 때 이미 적용
  ⓒ 시가총액 1,000억 미만(그날 수정종가 × 최근 상장주식수 = 근사. 주식 수 모르면 빼지 않음)
     상장 252봉 미만(자기 봉 수. 단 자료가 2018-01-02 부터라, 첫 봉이 2018-01-02 인 종목은
       그 전부터 상장된 것으로 보고 통과시킨다)
     거래정지 흔적(최근 120일(달력) 시장 거래일 중 그 종목 봉이 없는 날 3일 이상)
     동전주(최근 30봉 종가가 모두 1,000원 미만 — 수정주가라 근사)
  + 판정일(매월 첫 거래일)에 그 종목 봉이 있어야 한다.
재현하지 못하는 것: 관리종목 · 투자주의환기 · 감사의견 · 자본잠식 · 대규모 증자 · 재진입 금지.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "data" / "research" / "prices_adj.db"
SHARES = ROOT / "data" / "research" / "shares_20261120.csv"
SNAP = ROOT / "data" / "research" / "snap" / "quant_20261120.db"
OUT = ROOT / "data" / "research" / "dividend"
DB_START = "2018-01-02"
MIN_CAP = 1_000e8
MIN_BARS = 252
HALT_DAYS = 120
HALT_MISSING = 3
PENNY_PRICE = 1_000.0
PENNY_DAYS = 30
FIRST_MONTH = "2019-01"


def load_prices():
    with closing(sqlite3.connect(f"file:{SRC}?mode=ro", uri=True)) as con:
        px = pd.read_sql_query("select ticker,d,o,h,l,c from prices", con)
        meta = pd.read_sql_query("select ticker,name,market,status,delisted,first_d,last_d from meta", con)
        kospi = pd.read_sql_query("select d,c from idx where name='KOSPI' order by d", con)
    C = px.pivot(index="d", columns="ticker", values="c").sort_index()
    O = px.pivot(index="d", columns="ticker", values="o").reindex(C.index)
    H = px.pivot(index="d", columns="ticker", values="h").reindex(C.index)
    return C, O, H, meta.set_index("ticker"), kospi.set_index("d")["c"]


def load_shares() -> pd.Series:
    s = pd.read_csv(SHARES, dtype={"ticker": str}).set_index("ticker")["shares"]
    return s


def load_sector() -> pd.Series:
    with closing(sqlite3.connect(f"file:{SNAP}?immutable=1", uri=True)) as con:
        t = pd.read_sql_query("select ticker,sector from tickers", con)
    return t.set_index("ticker")["sector"]


def month_dates(days: pd.Index, first_month: str = FIRST_MONTH):
    """[(월, 판정일 = 그달 첫 거래일, 매수일 = 그 다음 거래일)]. 다음 거래일이 없으면 그달은 없다."""
    ds = pd.Series(days, index=days)
    ym = ds.str.slice(0, 7)
    firsts = ds.groupby(ym).first()
    out = []
    pos = {d: i for i, d in enumerate(days)}
    for m, d1 in firsts.items():
        if m < first_month:
            continue
        i = pos[d1]
        if i + 1 < len(days):
            out.append((m, d1, days[i + 1]))
    return out


def eligible_matrix(C: pd.DataFrame, shares: pd.Series, dates) -> pd.DataFrame:
    """판정일 × 종목 → 운영 배제(가격 재현분) 통과 여부."""
    days = C.index
    has = C.notna()
    nbar = has.cumsum()
    first_i = np.where(has.any().values, has.values.argmax(axis=0), len(days))
    censored = has.iloc[0].values
    dts = pd.to_datetime(days).values
    sh = shares.reindex(C.columns).values
    hv = has.values
    cv = C.values
    out = {}
    for d1 in dates:
        i = days.get_loc(d1)
        c = cv[i]
        ok = ~np.isnan(c)
        cap = c * sh
        ok &= ~(cap < MIN_CAP)                       # 주식 수 모르면(NaN) 빼지 않는다
        ok &= (nbar.values[i] >= MIN_BARS) | censored
        lo = dts[i] - np.timedelta64(HALT_DAYS, "D")
        j = int(np.searchsorted(dts, lo, side="left"))
        idx = np.arange(j, i + 1)[:, None]
        miss = ((~hv[j:i + 1]) & (idx >= first_i[None, :])).sum(axis=0)   # 첫 봉 이후의 빈 날만
        ok &= ~(miss >= HALT_MISSING)
        # 동전주: 자기 봉 기준 최근 30봉 종가가 모두 1,000원 미만
        blk = cv[max(0, i - 400):i + 1]
        pen = np.zeros(len(c), bool)
        for k in np.where(ok & (c < PENNY_PRICE))[0]:
            col = blk[:, k]
            col = col[~np.isnan(col)]
            pen[k] = len(col) >= PENNY_DAYS and col[-PENNY_DAYS:].max() < PENNY_PRICE
        out[d1] = ok & ~pen
    return pd.DataFrame(out, index=C.columns).T


if __name__ == "__main__":
    C, O, H, meta, kospi = load_prices()
    md = month_dates(C.index)
    print(len(md), md[0], md[-1])
    E = eligible_matrix(C, load_shares(), [d1 for _, d1, _ in md])
    print("달별 통과 수", E.sum(axis=1).describe().to_dict())
    ever = E.any()
    print("한 번이라도 통과", int(ever.sum()), "/", C.shape[1])
    sh = load_shares()
    print("주식 수 없는 종목", int(sh.reindex(C.columns).isna().sum()))
    E.to_pickle(OUT / "elig.pkl")
