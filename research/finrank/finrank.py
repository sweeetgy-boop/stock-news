# -*- coding: utf-8 -*-
"""[연구 전용] B2 "재무 순위 — 그린블랫 방식" 조사 — 2026-11-20 고정 조건. **한 번만 측정한다.**

운영 코드(점수·추천·발송)는 이 파일을 부르지 않는다. 운영 DB 도 읽지 않는다(아침 사본만 immutable 로).
자료
  가격    data/research/prices_adj.db (네이버 수정주가 2018-01-02 ~ 2026-11-19 · 상장 2,563 +
          2021-11 이후 상장폐지 155종목 · 지수 KOSPI/KOSDAQ 종가)
  재무    data/research/finrank/fin.db — Open DART '재무정보 일괄다운로드'(분기별 전 상장사 XBRL
          재무제표 txt · 키 불필요)를 build_fin.py 로 뽑은 것. 추출 규칙은 build_fin.py 머리말.
  접수일  Open DART list.json(pblntf_ty=A) — (종목, 보고서 기간)별 가장 이른 접수일.
  주식 수 data/research/shares_20261120.csv (최근 상장주식수)
  지금 목록의 범위  data/research/snap/quant_20261120.db 의 최신 scans 날짜 종목

측정 규약 — 측정 전에 고정 (결과를 보고 바꾸지 않는다)
[재무 항목] 그날(판정일)까지 접수된(접수일 ≤ 판정일) 재무제표 가운데 결산기준일이 가장 늦은 것.
   · 접수일을 모르는 재무제표는 쓰지 않는다. 결산기준일이 판정일보다 200일 넘게 앞이면(묵은 것) 제외.
   · 연결(CFS) 우선. 연결로 아래 값을 계산할 수 없으면 같은 결산기준일의 별도(OFS).
   · 최근 4분기 영업이익 합(TTM)
       사업보고서면 당기 영업이익.
       분기·반기면 당기 누적 + 직전 사업연도 영업이익 − 전년 같은 기간 누적.
         직전 사업연도 = 결산기준일에서 3·6·9개월(1분기·반기·3분기) 앞 달이 결산기준일인 사업보고서
         (같은 연결/별도 · 접수일 ≤ 판정일). 전년 같은 기간 누적 = 그 보고서의 '전기 누적' 칸,
         비어 있으면 12개월 앞 결산기준일 보고서의 당기 누적. 하나라도 없으면 계산 불가(제외).
   · 순운전자본 = 유동자산 − 유동부채.  순유형자산 = 재무상태표의 유형자산(장부가 = 상각 후).
   · 순차입금 = 차입금 − 현금및현금성자산. 차입금 = 이름에 차입금·사채 등이 들어간 재무상태표 행의 합
     (build_fin.py 규칙 · **근사**: 리스부채·상환전환우선주 제외, 회사가 붙인 이름에 의존.
     그런 행이 없고 단기금융부채·장기금융부채처럼 '금융부채' 로 묶어 적은 회사는 그 합).
     현금 항목이 없으면 0, 차입금 행이 없으면 0.
   · 유동자산·유동부채·유형자산·영업이익 중 하나라도 없으면 제외.
[지표] 자본수익률 = TTM ÷ (순운전자본 + 순유형자산).  이익수익률 = TTM ÷ (시가총액 + 순차입금).
   시가총액 = 판정일 수정종가 × **최근 상장주식수(2026-11-20) — 근사**(과거 주식 수 미사용:
   분할·무상증자는 수정주가로 상쇄되지만 유상증자·전환·소각은 반영되지 않는다).
   분모(투하자본 또는 기업가치)가 0 이하이면 순위를 매길 수 없어 제외한다.
[대상] 판정일에 아래를 모두 통과
   ⓐ 이름·코드 배제(스팩·리츠·ETN·우선주) — 가격 자료를 받을 때 이미 적용
   ⓑ 운영 배제 규칙 중 가격으로 재현되는 것(research/rebound/rebound.py ⓒ 와 같은 식)
      · 시가총액 1,000억 미만 제외(위 근사 시가총액 · 주식 수를 모르면 제외)
      · 상장 252봉 미만(자기 봉 수) 제외 · 판정일에 거래가 없으면 제외
      · 거래정지 흔적 — 최근 120일(달력) 시장 거래일 중 그 종목 봉이 없는 날 3일 이상
      · 동전주 — 최근 30봉 종가가 모두 1,000원 미만
      · 거래대금 — 최근 20봉(자기 봉) 평균 거래대금(수정종가 × 거래량 · 근사)이 5억 원 미만이면 제외
        (운영 universe.liquidity_filter: 스캔 대상 선정에 쓰는 하한)
      재현하지 못하는 것: 관리종목·투자주의환기·감사의견·자본잠식·대규모 증자·재진입 금지.
      (지난 조사의 '거래대금 하위 30%' 는 운영 규칙이 아니라 넣지 않는다)
      **지금 목록**은 이 재현 대신 사본 DB 의 최신 scans 날짜에 있는 종목(운영이 실제로 통과시킨 것).
   ⓒ 금융·보험·증권·지주 제외 — 업종명(사본 DB tickers.sector, 없으면 DART 일괄 파일의 업종명)에
      '금융'·'보험'·'은행'·'신탁업'·'집합투자'·'회사 본부' 가 들어 있거나, 종목명에 '홀딩스'·'지주' 가
      들어 있거나 '홀딩' 으로 끝나면 제외. ('기타 금융업' = 지주회사·카드·벤처투자, '금융 지원
      서비스업' = 증권·결제대행. 업종은 **현재 분류를 과거에도 적용 — 근사**. DART 일괄 파일의
      금융기타·보험·은행·증권 서식으로 낸 회사는 재무 자료가 없어 자동으로 빠진다.)
   ⓓ TTM 영업이익 > 0 (그리고 위 [지표] 의 분모 조건).
[순위] 대상 안에서 자본수익률 높은 순 순위 + 이익수익률 높은 순 순위(동률은 같은 순위 = 최소 순위).
   합이 작은 순, 합이 같으면 이익수익률 순위가 앞선 쪽, 그다음 종목코드 순. 상위 30(대상이 30 미만이면 전부).
   "지표 하나씩": 자본수익률 순위만으로 상위 30 / 이익수익률 순위만으로 상위 30 (참고 · 판정 없음).
[과거 측정] 판정일 = 매월 첫 시장 거래일(2019-02 부터 — 252봉 조건 때문에 2019-01 은 대상이 없다).
   편입 = 다음 시장 거래일 시가(그날 거래가 없으면 편입 불가 → 그 종목은 빼고 나머지 동일 비중).
   청산 = 편입일을 1일째로 센 250번째 시장 거래일 종가. 그날 거래가 없으면 그 뒤 첫 거래 종가,
          그것도 없으면(상장폐지) 마지막 거래 종가.
   월 편입분 수익률 = 종목 수익률의 단순 평균 − 왕복 1.0%p.
   비교: ① 대상 전체 동일 비중(같은 날 대상 전 종목 · 같은 편입·청산 · 같은 비용 1.0%p)
         ② 코스피 ③ 코스닥 — 지수는 판정일 종가 → 청산일 종가(시가 자료 없음 · **근사** · 비용 없음).
   초과수익(판정용) = 상위 30 − ① 대상 전체 동일 비중.  ②③ 대비는 참고로 같은 표를 낸다.
   확정 = 250번째 거래일이 자료 끝(2026-11-19) 이전인 편입 달. 미확정 달은 자료 끝 종가로 평가해
          따로 표시하고 판정·요약에 넣지 않는다.
   월별 표 · 편입 연도별 평균 초과수익 · 초과수익이 양수인 달의 비율.
   가장 나빴던 12개월(판정용) = 확정된 월 편입분(250거래일 ≈ 12개월 보유) 초과수익의 최솟값.
   최대 낙폭 = 겹쳐 굴린 곡선(그날 보유 중인 월 편입분들의 일간 수익률 단순 평균 · 편입분 안은
          사서 그대로 보유 · 편입일과 청산일에 0.5%p 씩 비용 · 거래 없는 날은 직전 종가 ·
          미확정 편입분 포함 · 2026-11-19 까지)의 고점 대비 최대 하락. 대상 전체·지수도 같은 식.
          참고로 이 곡선의 250거래일 수익률 차이(상위 30 − 대상 전체)의 최솟값도 적는다. 판정에 안 쓴다.
판정 — 미리 고정 (확정된 달 · 초과수익 = 상위 30 − 대상 전체 동일 비중)
   ⑴ 월 편입분 초과수익의 평균 > 0 이고 가운데 값 > 0
   ⑵ 편입 연도별 평균 초과수익이 양수인 연도 ≥ 전체 연도의 2/3
   ⑶ 가장 나빴던 12개월 초과수익 ≥ −15%p
   셋 다 만족하면 "해볼 만함", 아니면 "기준 미달". 측정한 칸 = 1(두 순위 합). 지표 하나씩 2칸은 참고.
한계(미리 적어 둠): 보유 250거래일이 겹치므로 월 편입분은 서로 독립이 아니다 — 독립 기간 수 =
   (첫 편입 ~ 마지막 확정 청산 거래일 수) ÷ 250 을 결과와 함께 적는다. 2021-11 이전 상장폐지 종목은
   자료에 없다(생존 편향). 재무 수치는 정정 반영본, 주식 수·업종은 현재 값.

사용:  finrank.py --selftest   (구현 검사 · 가짜 자료 · 성적을 보지 않는다)
       finrank.py --current    (지금 목록 → data/research/finrank/current_top30.json)
       finrank.py --measure    (과거 측정 1회 → results.json · monthly.csv)
"""
from __future__ import annotations

import csv
import json
import math
import sqlite3
import sys
import time
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / "data" / "research"
OUT = DATA / "finrank"
PX_DB = DATA / "prices_adj.db"
FIN_DB = OUT / "fin.db"
SNAP_DB = DATA / "snap" / "quant_20261120.db"
SHARES = DATA / "shares_20261120.csv"

TOP_N = 30
HOLD = 250
COST = 0.01
MIN_CAP = 1_000e8
MIN_BARS = 252
HALT_DAYS, HALT_MISSING = 120, 3
PENNY_PRICE, PENNY_DAYS = 1_000.0, 30
MIN_AMT, AMT_DAYS = 5e8, 20
STALE_DAYS = 200
START_YM = "2019-02"
WORST_LIMIT = -0.15
SECTOR_KEYS = ("금융", "보험", "은행", "신탁업", "집합투자", "회사 본부")
NAME_KEYS = ("홀딩스", "지주")
KIND_MONTHS = {"1분기보고서": 3, "반기보고서": 6, "3분기보고서": 9}
ANNUAL = "사업보고서"


# ───────────────────────── 업종 ─────────────────────────
def is_fin_or_holding(sector: str | None, name: str | None) -> bool:
    s = sector or ""
    n = (name or "").strip()
    if any(k in s for k in SECTOR_KEYS):
        return True
    return any(k in n for k in NAME_KEYS) or n.endswith("홀딩")


# ───────────────────────── 재무 ─────────────────────────
def ym_shift(ym: str, months: int) -> str:
    y, m = int(ym[:4]), int(ym[5:7])
    k = y * 12 + (m - 1) + months
    return f"{k // 12:04d}-{k % 12 + 1:02d}"


def load_stmts(db: Path = FIN_DB) -> dict:
    """ticker → {(ym, fs): row}. row 에 rcept(가장 이른 접수일, 없으면 None)."""
    with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as con:
        st = pd.read_sql_query("SELECT * FROM stmt", con)
        fl = pd.read_sql_query("SELECT ticker, ym, rcept_dt FROM filing", con)
    return index_stmts(st, fl)


def index_stmts(st: pd.DataFrame, fl: pd.DataFrame) -> dict:
    rc = {(a, b): c for a, b, c in zip(fl["ticker"], fl["ym"], fl["rcept_dt"])}
    S: dict = {}
    for r in st.to_dict("records"):
        ym = r["pend"][:7]
        r["ym"] = ym
        r["rcept"] = rc.get((r["ticker"], ym))
        for k in ("ca", "cl", "tl", "ppe", "cash", "debt", "oi_cum", "oi_prev"):
            v = r.get(k)
            r[k] = None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)
        S.setdefault(r["ticker"], {})[(ym, r["fs"])] = r
    return S


def ttm_of(rows: dict, r: dict, asof: str):
    """그 재무제표 r 의 최근 4분기 영업이익 합. 계산 불가면 None."""
    if r["oi_cum"] is None:
        return None
    if r["kind"] == ANNUAL:
        return r["oi_cum"]
    m = KIND_MONTHS.get(r["kind"])
    if m is None:
        return None
    a = rows.get((ym_shift(r["ym"], -m), r["fs"]))
    if a is None or a["kind"] != ANNUAL or a["oi_cum"] is None or not a["rcept"] or a["rcept"] > asof:
        return None
    prev = r["oi_prev"]
    if prev is None:
        p = rows.get((ym_shift(r["ym"], -12), r["fs"]))
        if p is None or p["oi_cum"] is None or p["kind"] != r["kind"]:
            return None
        prev = p["oi_cum"]
    return r["oi_cum"] + a["oi_cum"] - prev


def fundamentals(S: dict, asof: str, tickers=None) -> tuple[dict, dict]:
    """판정일 asof 에 쓸 수 있는 종목별 재무 값. (ticker → dict, 제외 사유 건수)."""
    out, why = {}, {"재무 자료 없음": 0, "묵은 재무제표": 0, "항목 부족·TTM 계산 불가": 0}
    y, m, d = int(asof[:4]), int(asof[5:7]), int(asof[8:10])
    stale = (date(y, m, d) - timedelta(days=STALE_DAYS)).isoformat()
    for tk in (tickers if tickers is not None else S.keys()):
        rows = S.get(tk)
        if not rows:
            why["재무 자료 없음"] += 1
            continue
        avail = [r for r in rows.values() if r["rcept"] and r["rcept"] <= asof]
        if not avail:
            why["재무 자료 없음"] += 1
            continue
        pmax = max(r["pend"] for r in avail)
        if pmax < stale:
            why["묵은 재무제표"] += 1
            continue
        got = None
        for fs in ("CFS", "OFS"):
            r = next((x for x in avail if x["pend"] == pmax and x["fs"] == fs), None)
            if r is None or r["ca"] is None or r["cl"] is None or r["ppe"] is None:
                continue
            ttm = ttm_of(rows, r, asof)
            if ttm is None:
                continue
            got = {"ttm": ttm, "capital": r["ca"] - r["cl"] + r["ppe"],
                   "net_debt": (r["debt"] or 0.0) - (r["cash"] or 0.0),
                   "pend": r["pend"], "fs": fs, "rcept": r["rcept"], "kind": r["kind"], "sector": r["sector"]}
            break
        if got is None:
            why["항목 부족·TTM 계산 불가"] += 1
            continue
        out[tk] = got
    return out, why


def rank_table(rows: list[dict]) -> pd.DataFrame:
    """rows: ticker·ttm·capital·net_debt·mcap. ⓓ·분모 조건 적용 뒤 순위. 정렬된 표를 돌려준다."""
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df = df[df["ttm"] > 0].copy()
    df["ev"] = df["mcap"] + df["net_debt"]
    df = df[(df["capital"] > 0) & (df["ev"] > 0)].copy()
    df["roc"] = df["ttm"] / df["capital"]
    df["ey"] = df["ttm"] / df["ev"]
    df["roc_rank"] = df["roc"].rank(ascending=False, method="min").astype(int)
    df["ey_rank"] = df["ey"].rank(ascending=False, method="min").astype(int)
    df["sum_rank"] = df["roc_rank"] + df["ey_rank"]
    return df.sort_values(["sum_rank", "ey_rank", "ticker"]).reset_index(drop=True)


def pick(df: pd.DataFrame, how: str, n: int = TOP_N) -> list[str]:
    if df.empty:
        return []
    if how == "sum":
        d = df.sort_values(["sum_rank", "ey_rank", "ticker"])
    elif how == "roc":
        d = df.sort_values(["roc_rank", "ticker"])
    else:
        d = df.sort_values(["ey_rank", "ticker"])
    return list(d["ticker"].head(n))


# ───────────────────────── 가격 ─────────────────────────
def load_prices(db: Path = PX_DB):
    with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as con:
        px = pd.read_sql_query("SELECT ticker, d, o, h, l, c, v FROM prices ORDER BY ticker, d", con)
        meta = pd.read_sql_query("SELECT ticker, name, market, status FROM meta", con)
        idx = pd.read_sql_query("SELECT name, d, c FROM idx ORDER BY d", con)
    return px, meta, idx


def matrices(px: pd.DataFrame, idx: pd.DataFrame):
    kospi = idx[idx["name"] == "KOSPI"].set_index("d")["c"]
    kosdaq = idx[idx["name"] == "KOSDAQ"].set_index("d")["c"]
    cnt = px.groupby("d")["ticker"].size()
    thr = 500 if cnt.max() >= 1000 else 1
    cal = sorted(set(cnt[cnt >= thr].index) & set(kospi.index))
    pos = {d: i for i, d in enumerate(cal)}
    px = px[px["d"].isin(pos)]
    tick = sorted(px["ticker"].unique())
    col = {t: j for j, t in enumerate(tick)}
    ii = px["d"].map(pos).to_numpy(np.int64)
    jj = px["ticker"].map(col).to_numpy(np.int64)
    M = {}
    for k in ("o", "h", "c", "v"):
        m = np.full((len(cal), len(tick)), np.nan)
        m[ii, jj] = px[k].to_numpy(float)
        M[k] = m
    I = {"KOSPI": kospi.reindex(cal).to_numpy(float), "KOSDAQ": kosdaq.reindex(cal).to_numpy(float)}
    return cal, tick, M, I


def halt_flag(C: np.ndarray, cal: list[str]) -> np.ndarray:
    """최근 120일(달력) 시장 거래일 중 그 종목 봉이 없는 날이 3일 이상 (첫 거래일 이후만)."""
    T, N = C.shape
    traded = ~np.isnan(C)
    cum = np.vstack([np.zeros((1, N), dtype=np.int32), np.cumsum(traded, axis=0, dtype=np.int32)])
    first = np.where(traded.any(axis=0), traded.argmax(axis=0), T)
    dt = np.array(cal, dtype="datetime64[D]")
    w = np.searchsorted(dt, dt - np.timedelta64(HALT_DAYS, "D"), side="left")
    out = np.zeros((T, N), dtype=bool)
    cols = np.arange(N)
    for t in range(T):
        a = np.maximum(w[t], first)
        win = t - a + 1
        bars = cum[t + 1] - cum[np.minimum(a, T), cols]
        out[t] = (win > 0) & ((win - bars) >= HALT_MISSING)
    return out


def price_features(C: np.ndarray, cal: list[str], V: np.ndarray | None = None) -> dict:
    T, N = C.shape
    amt = np.full((T, N), np.nan)
    traded = ~np.isnan(C)
    nb = np.cumsum(traded, axis=0)
    # 동전주: 최근 30 자기 봉 종가가 모두 1,000원 미만 → 자기 봉 기준 '1,000원 이상' 누적으로 판정
    ok = np.where(traded, C >= PENNY_PRICE, False)
    cum_ok = np.cumsum(ok, axis=0)
    penny = np.zeros((T, N), dtype=bool)
    for j in range(N):
        idxs = np.flatnonzero(traded[:, j])
        if len(idxs) == 0:
            continue
        co = cum_ok[idxs, j]                       # 자기 봉 순서의 누적
        k = np.arange(len(idxs))
        lo = np.where(k >= PENNY_DAYS, co[np.maximum(k - PENNY_DAYS, 0)], 0)
        last = co - lo
        pen = (k + 1 >= PENNY_DAYS) & (last == 0)
        row = np.zeros(T, dtype=bool)
        row[idxs] = pen
        if V is not None:
            a = np.nan_to_num(C[idxs, j] * V[idxs, j])
            ca = np.concatenate([[0.0], np.cumsum(a)])
            lo2 = np.maximum(k + 1 - AMT_DAYS, 0)
            amt[idxs, j] = (ca[k + 1] - ca[lo2]) / (k + 1 - lo2)
        # 거래 없는 날은 직전 봉의 판정을 잇는다(어차피 그날은 대상이 아니다)
        penny[:, j] = row
    Cff = pd.DataFrame(C).ffill().to_numpy()
    Cbf = pd.DataFrame(C).bfill().to_numpy()
    return {"nb": nb, "penny": penny, "halt": halt_flag(C, cal), "Cff": Cff, "Cbf": Cbf,
            "amt": amt if V is not None else None}


def month_firsts(cal: list[str], start_ym: str = START_YM) -> list[int]:
    out, seen = [], set()
    for i, d in enumerate(cal):
        ym = d[:7]
        if ym not in seen:
            seen.add(ym)
            if ym >= start_ym:
                out.append(i)
    return out


def stock_returns(t: int, O, C, F) -> tuple[np.ndarray, bool, int]:
    """판정일 t 편입분의 종목별 총수익률(비용 전). 편입 불가는 NaN. (수익률, 확정 여부, 청산 index)."""
    T = C.shape[0]
    e = t + 1
    if e >= T:
        return np.full(C.shape[1], np.nan), False, T - 1
    x = t + HOLD
    done = x <= T - 1
    xi = min(x, T - 1)
    ent = O[e]
    px = C[xi].copy()
    if done:
        nb = F["Cbf"][xi]
        px = np.where(np.isnan(px), nb, px)
    px = np.where(np.isnan(px), F["Cff"][xi], px)
    r = px / ent - 1.0
    r[~np.isfinite(r)] = np.nan
    r[np.isnan(ent) | (ent <= 0)] = np.nan
    return r, done, xi


def cohort_curve(t: int, members: np.ndarray, O, F, T: int):
    """월 편입분의 일별 가치(편입가 = 1). (시작 index e, 끝 index, 값 배열)."""
    e = t + 1
    x = min(t + HOLD, T - 1)
    ent = O[e, members]
    okm = members[np.isfinite(ent) & (ent > 0)]
    if len(okm) == 0:
        return None
    v = np.nanmean(F["Cff"][e:x + 1][:, okm] / O[e, okm][None, :], axis=1)
    return e, x, v, (t + HOLD <= T - 1)


def composite(curves: list, T: int) -> np.ndarray:
    """겹쳐 굴린 곡선의 일간 수익률(보유 편입분 평균). 편입일·청산일에 0.5%p 씩 비용. 보유 없으면 NaN."""
    s = np.zeros(T); n = np.zeros(T)
    for cv in curves:
        if cv is None:
            continue
        e, x, v, done = cv
        r = np.empty(len(v))
        r[0] = v[0] - 1.0 - COST / 2
        r[1:] = v[1:] / v[:-1] - 1.0
        if done:
            r[-1] -= COST / 2
        s[e:x + 1] += r; n[e:x + 1] += 1
    return np.where(n > 0, s / np.maximum(n, 1), np.nan)


def mdd(ret: np.ndarray) -> float:
    r = ret[np.isfinite(ret)]
    if len(r) == 0:
        return float("nan")
    eq = np.cumprod(1.0 + r)
    peak = np.maximum.accumulate(np.concatenate([[1.0], eq]))[1:]
    return float((eq / peak - 1.0).min())


def mdd_level(level: np.ndarray) -> float:
    lv = level[np.isfinite(level)]
    return float((lv / np.maximum.accumulate(lv) - 1.0).min()) if len(lv) else float("nan")


# ───────────────────────── 측정 ─────────────────────────
def universe_rows(t: int, cal, tick, M, F, shares: dict, S: dict, sector_of, name_of) -> tuple[pd.DataFrame, dict]:
    C = M["c"]
    asof = cal[t]
    why = {"거래 없음·252봉 미만": 0, "거래정지 흔적": 0, "동전주": 0, "거래대금 5억 미만": 0, "주식 수 모름": 0,
           "시가총액 1,000억 미만": 0, "금융·보험·증권·지주": 0}
    cand = []
    for j, tk in enumerate(tick):
        c = C[t, j]
        if np.isnan(c):
            continue
        if F["nb"][t, j] < MIN_BARS:
            why["거래 없음·252봉 미만"] += 1; continue
        if F["halt"][t, j]:
            why["거래정지 흔적"] += 1; continue
        if F["penny"][t, j]:
            why["동전주"] += 1; continue
        if F["amt"] is not None and not (F["amt"][t, j] >= MIN_AMT):
            why["거래대금 5억 미만"] += 1; continue
        sh = shares.get(tk)
        if not sh or not np.isfinite(sh):
            why["주식 수 모름"] += 1; continue
        cap = c * sh
        if cap < MIN_CAP:
            why["시가총액 1,000억 미만"] += 1; continue
        cand.append((tk, cap))
    fund, w2 = fundamentals(S, asof, [tk for tk, _ in cand])
    why.update(w2)
    rows = []
    for tk, cap in cand:
        f = fund.get(tk)
        sec = sector_of(tk, f["sector"] if f else None)
        if is_fin_or_holding(sec, name_of(tk)):
            why["금융·보험·증권·지주"] += 1; continue
        if f is None:
            continue
        rows.append({"ticker": tk, "mcap": cap, **f})
    n_fin = len(rows)
    df = rank_table(rows)
    why["TTM 영업이익 ≤ 0"] = int(sum(1 for r in rows if r["ttm"] <= 0))
    why["분모 ≤ 0"] = n_fin - why["TTM 영업이익 ≤ 0"] - len(df)
    return df, why


def stats(x: np.ndarray) -> dict:
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    if len(x) == 0:
        return {"n": 0}
    return {"n": int(len(x)), "mean": float(x.mean()), "median": float(np.median(x)),
            "pos_share": float((x > 0).mean()), "min": float(x.min()), "max": float(x.max())}


def measure(cal, tick, M, I, shares, S, sector_of, name_of, start_ym=START_YM) -> dict:
    O, C = M["o"], M["c"]
    T = len(cal)
    F = price_features(C, cal, M.get("v"))
    col = {t: j for j, t in enumerate(tick)}
    months = []
    curves = {k: [] for k in ("sum", "roc", "ey", "univ")}
    for t in month_firsts(cal, start_ym):
        if t + 1 >= T:
            continue
        df, why = universe_rows(t, cal, tick, M, F, shares, S, sector_of, name_of)
        if df.empty:
            continue
        r, done, xi = stock_returns(t, O, C, F)
        uni = np.array([col[x] for x in df["ticker"]], dtype=int)
        rec = {"ym": cal[t][:7], "asof": cal[t], "entry": cal[t + 1], "exit": cal[xi], "done": bool(done),
               "universe_n": int(len(df)), "excl": why}
        ur = r[uni]
        rec["univ"] = float(np.nanmean(ur)) - COST if np.isfinite(ur).any() else None
        rec["univ_entered"] = int(np.isfinite(ur).sum())
        curves["univ"].append(cohort_curve(t, uni, O, F, T))
        for how in ("sum", "roc", "ey"):
            pk = pick(df, how)
            pj = np.array([col[x] for x in pk], dtype=int)
            pr = r[pj]
            rec[how] = float(np.nanmean(pr)) - COST if np.isfinite(pr).any() else None
            rec[how + "_n"] = int(np.isfinite(pr).sum())
            rec[how + "_picks"] = pk
            rec[how + "_best"] = float(np.nanmax(pr)) if np.isfinite(pr).any() else None
            rec[how + "_worst"] = float(np.nanmin(pr)) if np.isfinite(pr).any() else None
            curves[how].append(cohort_curve(t, pj, O, F, T))
        for nm in ("KOSPI", "KOSDAQ"):
            rec[nm] = float(I[nm][xi] / I[nm][t] - 1.0)
        months.append(rec)
    return summarize(months, curves, cal, I, T)


def summarize(months, curves, cal, I, T) -> dict:
    res = {"months": months}
    conf = [m for m in months if m["done"]]
    res["n_confirmed"] = len(conf)
    res["n_unconfirmed"] = len(months) - len(conf)
    if conf:
        pos = {d: i for i, d in enumerate(cal)}
        span = pos[conf[-1]["exit"]] - pos[conf[0]["entry"]] + 1
        res["span_days"] = int(span)
        res["independent_periods"] = round(span / HOLD, 2)
    comp = {k: composite(v, T) for k, v in curves.items()}
    first = next((i for i in range(T) if np.isfinite(comp["sum"][i])), None)
    res["curve"] = {}
    if first is not None:
        res["curve"]["start"] = cal[first]
        res["curve"]["end"] = cal[T - 1]
        for k in comp:
            res["curve"]["mdd_" + k] = mdd(comp[k][first:])
            res["curve"]["total_" + k] = float(np.prod(1.0 + np.nan_to_num(comp[k][first:])) - 1.0)
        for nm in ("KOSPI", "KOSDAQ"):
            res["curve"]["mdd_" + nm] = mdd_level(I[nm][first - 1:])
            res["curve"]["total_" + nm] = float(I[nm][T - 1] / I[nm][first - 1] - 1.0)
        for k in ("sum", "roc", "ey"):
            a = np.nan_to_num(comp[k][first:]); b = np.nan_to_num(comp["univ"][first:])
            la = np.concatenate([[0.0], np.cumsum(np.log1p(a))]); lb = np.concatenate([[0.0], np.cumsum(np.log1p(b))])
            if len(la) > HOLD:
                d = (np.exp(la[HOLD:] - la[:-HOLD]) - 1.0) - (np.exp(lb[HOLD:] - lb[:-HOLD]) - 1.0)
                res["curve"]["worst_rolling250_excess_" + k] = float(d.min())
                res["curve"]["worst_rolling250_end_" + k] = cal[first + HOLD - 1 + int(d.argmin())]
    res["summary"] = {}
    for how in ("sum", "roc", "ey"):
        blk = {}
        for bench in ("univ", "KOSPI", "KOSDAQ"):
            ex = np.array([m[how] - m[bench] for m in conf if m[how] is not None and m[bench] is not None])
            ys = sorted({m["ym"][:4] for m in conf})
            by = {}
            for y in ys:
                v = [m[how] - m[bench] for m in conf if m["ym"][:4] == y and m[how] is not None and m[bench] is not None]
                by[y] = {"n": len(v), "mean": float(np.mean(v)) if v else None}
            st = stats(ex)
            ypos = sum(1 for y in by.values() if y["mean"] is not None and y["mean"] > 0)
            st["years"] = by
            st["years_pos"] = ypos
            st["years_n"] = len(by)
            if st["n"]:
                wi = int(np.argmin(ex))
                cm = [m for m in conf if m[how] is not None and m[bench] is not None]
                st["worst_ym"] = cm[wi]["ym"]
                c1 = st["mean"] > 0 and st["median"] > 0
                c2 = ypos * 3 >= len(by) * 2
                c3 = st["min"] >= WORST_LIMIT
                st["crit"] = {"mean_median_pos": bool(c1), "years_two_thirds": bool(c2), "worst_ok": bool(c3)}
                st["verdict"] = "해볼 만함" if (c1 and c2 and c3) else "기준 미달"
            blk[bench] = st
        blk["abs"] = stats(np.array([m[how] for m in conf if m[how] is not None]))
        res["summary"][how] = blk
    res["summary"]["bench_abs"] = {b: stats(np.array([m[b] for m in conf if m[b] is not None]))
                                   for b in ("univ", "KOSPI", "KOSDAQ")}
    return res


# ───────────────────────── 실자료 준비 ─────────────────────────
def load_shares() -> dict:
    with SHARES.open() as f:
        return {r["ticker"]: float(r["shares"]) for r in csv.DictReader(f) if r["shares"]}


def snap_info():
    with closing(sqlite3.connect(f"file:{SNAP_DB}?immutable=1", uri=True)) as con:
        tk = pd.read_sql_query("SELECT ticker, name, market, sector FROM tickers", con)
        d = con.execute("SELECT max(d) FROM scans").fetchone()[0]
        sc = [r[0] for r in con.execute("SELECT ticker FROM scans WHERE d=?", (d,))]
    return tk, d, sc


def pct(v, s="+.1f"):
    return "–" if v is None or not np.isfinite(v) else format(v * 100, s)


# ───────────────────────── 지금 목록 ─────────────────────────
def current() -> int:
    px, meta, idx = load_prices()
    cal, tick, M, I = matrices(px, idx)
    S = load_stmts()
    shares = load_shares()
    tkinfo, scan_d, scan = snap_info()
    sec = dict(zip(tkinfo["ticker"], tkinfo["sector"]))
    nm = dict(zip(tkinfo["ticker"], tkinfo["name"]))
    nm2 = dict(zip(meta["ticker"], meta["name"]))
    t = len(cal) - 1
    asof = cal[t]
    col = {x: j for j, x in enumerate(tick)}
    why = {"scans 종목": len(scan), "가격 자료 없음": 0, "주식 수 모름": 0, "시가총액 1,000억 미만": 0,
           "금융·보험·증권·지주": 0}
    cand = []
    for tk in scan:
        j = col.get(tk)
        if j is None or np.isnan(M["c"][t, j]):
            why["가격 자료 없음"] += 1; continue
        if is_fin_or_holding(sec.get(tk), nm.get(tk) or nm2.get(tk)):
            why["금융·보험·증권·지주"] += 1; continue
        sh = shares.get(tk)
        if not sh:
            why["주식 수 모름"] += 1; continue
        cap = M["c"][t, j] * sh
        if cap < MIN_CAP:
            why["시가총액 1,000억 미만"] += 1; continue
        cand.append((tk, cap))
    fund, w2 = fundamentals(S, asof, [x for x, _ in cand])
    why.update(w2)
    rows = [{"ticker": tk, "mcap": cap, **fund[tk]} for tk, cap in cand if tk in fund]
    df = rank_table(rows)
    why["TTM 영업이익 ≤ 0"] = int(sum(1 for r in rows if r["ttm"] <= 0))
    why["분모 ≤ 0"] = len(rows) - why["TTM 영업이익 ≤ 0"] - len(df)
    H = M["h"]
    items = []
    for i, r in df.head(TOP_N).iterrows():
        j = col[r["ticker"]]
        hi = np.nanmax(H[max(0, t - HOLD + 1):t + 1, j])
        items.append({"rank": int(i) + 1, "ticker": r["ticker"], "name": nm.get(r["ticker"]) or nm2.get(r["ticker"]),
                      "roc": round(float(r["roc"]), 4), "roc_rank": int(r["roc_rank"]),
                      "ey": round(float(r["ey"]), 4), "ey_rank": int(r["ey_rank"]),
                      "mcap": float(round(r["mcap"])), "high_dist": round(float(M["c"][t, j] / hi - 1.0), 4),
                      "rcept_dt": r["rcept"], "fs": r["fs"], "period_end": r["pend"],
                      "ttm_op_income": float(r["ttm"]), "capital": float(r["capital"]), "net_debt": float(r["net_debt"])})
    out = {"asof": asof, "built_at": time.strftime("%Y-%m-%d %H:%M:%S KST"),
           "universe": f"사본 DB scans {scan_d} 종목 중 금융·보험·증권·지주 제외 · 시총 1,000억 이상 · TTM 영업이익 > 0",
           "approximations": [
               "재무 수치는 Open DART 일괄 재무제표 파일(2026-11-20 생성분 · 정정 반영본)에서 뽑음",
               "차입금 = 재무상태표에서 이름에 차입금·사채·차입부채·유동성장기부채가 든 행의 합(리스부채·상환전환우선주 제외). 그런 행이 없고 단기·장기금융부채로 묶어 적은 회사는 그 합 — 근사",
               "순유형자산 = 재무상태표의 유형자산 장부가, 순운전자본 = 유동자산 − 유동부채(현금·단기차입 조정 없음)",
               "시가총액 = 기준일 수정종가 × 최근 상장주식수(shares_20261120.csv · 보통주 기준)",
               "업종 제외는 업종명·종목명 규칙(기타 금융업·금융 지원 서비스업·보험·은행·신탁·회사 본부 / 이름에 홀딩스·지주)",
               "분모(순운전자본+유형자산, 시가총액+순차입금)가 0 이하인 종목은 순위에서 제외",
               "접수일 = 그 보고서 기간의 가장 이른 접수일(원본). 기준일까지 접수된 가장 최근 결산 재무제표 사용(연결 우선)",
               "고점 대비 거리 = 기준일 종가 ÷ 최근 250거래일 고가 최고값 − 1 (수정주가)"],
           "universe_n": int(len(df)), "excluded": why, "items": items}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "current_top30.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    df.assign(name=df["ticker"].map(lambda x: nm.get(x) or nm2.get(x))).to_csv(OUT / "current_all.csv", index=False)
    print(f"기준일 {asof} · 대상 {len(df)} · 제외 {why}")
    for it in items:
        print(f"{it['rank']:>2} {it['name']}({it['ticker']}) ROC {it['roc']*100:,.1f}% #{it['roc_rank']} · "
              f"EY {it['ey']*100:.1f}% #{it['ey_rank']} · 시총 {it['mcap']/1e8:,.0f}억 · 고점 {it['high_dist']*100:+.1f}% · "
              f"접수 {it['rcept_dt']} {it['fs']} {it['period_end']}")
    return 0


# ───────────────────────── 과거 측정 ─────────────────────────
def run_measure() -> int:
    flag = OUT / "MEASURED"
    if flag.exists():
        print("이미 측정함 — 다시 재지 않는다:", flag.read_text().strip())
        return 1
    t0 = time.time()
    px, meta, idx = load_prices()
    cal, tick, M, I = matrices(px, idx)
    S = load_stmts()
    shares = load_shares()
    tkinfo, _, _ = snap_info()
    sec = dict(zip(tkinfo["ticker"], tkinfo["sector"]))
    nm = dict(zip(meta["ticker"], meta["name"]))
    flag.write_text(time.strftime("%Y-%m-%d %H:%M:%S") + " 측정 시작\n")
    res = measure(cal, tick, M, I, shares, S, lambda tk, fb: sec.get(tk) or fb, lambda tk: nm.get(tk))
    res["names"] = {t: nm.get(t) for m in res["months"] for t in m["sum_picks"]}
    (OUT / "results.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    with (OUT / "monthly.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ym", "asof", "entry", "exit", "done", "universe_n", "top30", "roc_only", "ey_only", "univ_ew",
                    "KOSPI", "KOSDAQ", "excess_univ", "excess_kospi", "excess_kosdaq"])
        for m in res["months"]:
            w.writerow([m["ym"], m["asof"], m["entry"], m["exit"], int(m["done"]), m["universe_n"], m["sum"], m["roc"],
                        m["ey"], m["univ"], m["KOSPI"], m["KOSDAQ"], m["sum"] - m["univ"], m["sum"] - m["KOSPI"],
                        m["sum"] - m["KOSDAQ"]])
    report(res)
    print(f"({time.time()-t0:.0f}초)")
    return 0


def report(res: dict) -> None:
    print(f"확정 {res['n_confirmed']}달 · 미확정 {res['n_unconfirmed']}달 · 거래일 폭 {res.get('span_days')} · "
          f"독립 기간 ≈ {res.get('independent_periods')}")
    print("월별 (250거래일 순수익률 % · 초과 = 상위30 − 대상 전체)")
    print("달      대상  상위30  ROC만   EY만  대상전체  코스피  코스닥   초과  확정")
    for m in res["months"]:
        print(f"{m['ym']} {m['universe_n']:>5} {pct(m['sum']):>7} {pct(m['roc']):>6} {pct(m['ey']):>6} {pct(m['univ']):>8} "
              f"{pct(m['KOSPI']):>7} {pct(m['KOSDAQ']):>7} {pct(m['sum']-m['univ']):>6}  {'○' if m['done'] else '미확정'}")
    for how, lab in (("sum", "두 순위 합(판정)"), ("roc", "자본수익률만(참고)"), ("ey", "이익수익률만(참고)")):
        b = res["summary"][how]
        print(f"\n[{lab}] 절대 평균 {pct(b['abs'].get('mean'))} 가운데 {pct(b['abs'].get('median'))}")
        for bench in ("univ", "KOSPI", "KOSDAQ"):
            s = b[bench]
            if not s.get("n"):
                continue
            ys = " ".join(f"{y}:{pct(v['mean'])}({v['n']})" for y, v in s["years"].items())
            print(f"  대 {bench}: 평균 {pct(s['mean'])} 가운데 {pct(s['median'])} 양수 달 {s['pos_share']*100:.0f}% "
                  f"최악 {pct(s['min'])}({s['worst_ym']}) 연도 양수 {s['years_pos']}/{s['years_n']} → {s['verdict']} {s['crit']}")
            print(f"     연도별 {ys}")
    print("\n기준 절대:", {k: (pct(v.get('mean')), pct(v.get('median'))) for k, v in res["summary"]["bench_abs"].items()})
    print("곡선:", {k: (round(v, 4) if isinstance(v, float) else v) for k, v in res["curve"].items()})


# ───────────────────────── 구현 검사 ─────────────────────────
def selftest() -> int:
    sys.path.insert(0, str(HERE))
    import build_fin as B
    ok = True

    def chk(name, cond):
        nonlocal ok
        print(("  통과 " if cond else "  실패 ") + name)
        ok = ok and bool(cond)

    # 1) 업종 규칙
    chk("업종: 기타 금융업 제외", is_fin_or_holding("기타 금융업", "LG"))
    chk("업종: 금융 지원 서비스업 제외", is_fin_or_holding("금융 지원 서비스업", "키움증권"))
    chk("업종: 이름 홀딩스 제외", is_fin_or_holding("1차 철강 제조업", "POSCO홀딩스"))
    chk("업종: 이름 지주 제외", is_fin_or_holding("1차 철강 제조업", "세아베스틸지주"))
    chk("업종: 제조업 통과", not is_fin_or_holding("반도체 제조업", "삼성전자"))
    # 2) 재무 추출
    bs = B.parse_bs_rows([
        ("ifrs-full_Assets", "   자산총계", 1000.0),
        ("ifrs-full_CurrentAssets", "      유동자산", 400.0),
        ("ifrs-full_CashAndCashEquivalents", "         현금및현금성자산", 100.0),
        ("ifrs_PropertyPlantAndEquipment", "         유형자산", 300.0),
        ("ifrs-full_CurrentLiabilities", "      유동부채", 200.0),
        ("entity_x", "         차입금 및 사채", 90.0),
        ("ifrs-full_ShorttermBorrowings", "            단기차입금", 50.0),
        ("dart_BondsIssued", "            유동성사채", 40.0),
        ("entity_y", "         리스부채", 7.0),
        ("ifrs-full_Liabilities", "      부채총계", 500.0),
        ("ifrs-full_NoncurrentLiabilities", "      비유동부채", 300.0),
        ("dart_LongTermBorrowingsGross", "         장기차입금", 110.0),
        ("entity_z", "         사채할인발행차금", -3.0),
        ("entity_w", "         장기대여금(차입금담보)", 5.0)])
    chk("재무상태표 항목", (bs["ca"], bs["cl"], bs["tl"], bs["ppe"], bs["cash"]) == (400.0, 200.0, 500.0, 300.0, 100.0))
    chk("차입금: 상위 행만 세고 하위·리스·할인차금·대여 제외 (90+110)", bs["debt"] == 200.0 and bs["nd"] == 2)
    bs2 = B.parse_bs_rows([
        ("ifrs-full_CurrentLiabilities", "      유동 부채", 200.0),
        ("entity_a", "         단기금융부채", 70.0),
        ("entity_b", "         기타유동금융부채", 9.0),
        ("ifrs-full_NoncurrentLiabilities", "      비유동 부채", 300.0),
        ("entity_c", "         장기금융부채", 30.0)])
    chk("차입금 행이 없으면 '금융부채' 묶음(70+30) · 기타금융부채 제외 · 이름 공백 무시",
        bs2["debt"] == 100.0 and bs2["nd"] == -2 and bs2["cl"] == 200.0)
    chk("영업이익 코드(분기 누적·전년 누적)", B.parse_pl_rows([("ifrs_Revenue", "매출", [1, 2, 3, 4]),
        ("dart_OperatingIncomeLoss", "영업이익(손실)", [10.0, 30.0, 8.0, 20.0])], "3분기보고서") == (30.0, 20.0))
    chk("영업이익 이름 대체·1분기 3개월 칸", B.parse_pl_rows([("entity_a", "Ⅴ. 영업이익", [10.0, None, 8.0, None])],
        "1분기보고서") == (10.0, 8.0))
    chk("'영업손실' 이름은 쓰지 않음", B.parse_pl_rows([("entity_a", "영업손실", [10.0, 10.0, 8.0, 8.0])], "반기보고서") is None)
    chk("사업보고서 당기 칸", B.parse_pl_rows([("dart_OperatingIncomeLoss", "영업이익", [None, 77.0, None, None])],
        "사업보고서") == (77.0, None))
    # 3) TTM · 접수일
    def row(tk, pend, fs, kind, oi, prev=None, **kw):
        d = {"ticker": tk, "pend": pend, "fs": fs, "kind": kind, "fm": "12", "sector": "제조업", "ca": 400.0, "cl": 200.0,
             "tl": 500.0, "ppe": 300.0, "cash": 100.0, "debt": 200.0, "nd": 2, "oi_cum": oi, "oi_prev": prev, "src": "t"}
        d.update(kw)
        return d
    st = pd.DataFrame([
        row("A", "2022-12-31", "CFS", ANNUAL, 100.0),
        row("A", "2023-09-30", "CFS", "3분기보고서", 90.0, 60.0),
        row("A", "2023-12-31", "CFS", ANNUAL, 150.0),
        row("B", "2022-12-31", "OFS", ANNUAL, 40.0),
        row("B", "2023-09-30", "OFS", "3분기보고서", 10.0, None),
        row("B", "2022-09-30", "OFS", "3분기보고서", 35.0, None),
        row("C", "2023-09-30", "CFS", "3분기보고서", 90.0, 60.0),            # 사업보고서 없음
        row("D", "2022-12-31", "CFS", ANNUAL, 50.0),                          # 묵은 것만
        row("E", "2022-12-31", "CFS", ANNUAL, 100.0), row("E", "2022-12-31", "OFS", ANNUAL, 70.0),
        row("E", "2023-09-30", "CFS", "3분기보고서", 90.0, 60.0, ppe=None),   # 연결 항목 부족 → 별도
        row("E", "2023-09-30", "OFS", "3분기보고서", 50.0, 45.0)])
    fl = pd.DataFrame([("A", "2022-12", "2023-03-20"), ("A", "2023-09", "2023-11-14"), ("A", "2023-12", "2024-03-15"),
                       ("B", "2022-12", "2023-03-20"), ("B", "2023-09", "2023-11-14"), ("B", "2022-09", "2022-11-14"),
                       ("C", "2023-09", "2023-11-14"), ("D", "2022-12", "2023-03-20"),
                       ("E", "2022-12", "2023-03-20"), ("E", "2023-09", "2023-11-10")],
                      columns=["ticker", "ym", "rcept_dt"])
    S = index_stmts(st, fl)
    f1, w1 = fundamentals(S, "2023-11-13")
    chk("접수 전날에는 3분기 보고서를 쓰지 않음(A: 사업보고서 2022 → 100, 단 200일 넘어 묵음 처리)", "A" not in f1)
    f2, w2 = fundamentals(S, "2023-11-14")
    chk("접수일 당일부터 사용 · TTM = 90 + 100 − 60 = 130", abs(f2["A"]["ttm"] - 130.0) < 1e-9 and f2["A"]["rcept"] == "2023-11-14")
    chk("전년 누적 칸이 비면 전년 보고서의 누적 (10 + 40 − 35 = 15)", abs(f2["B"]["ttm"] - 15.0) < 1e-9 and f2["B"]["fs"] == "OFS")
    chk("직전 사업보고서 없으면 제외", "C" not in f2 and w2["항목 부족·TTM 계산 불가"] == 1)
    chk("묵은 재무제표 제외", "D" not in f2 and w2["묵은 재무제표"] == 1)
    chk("연결 항목 부족이면 별도 (50 + 70 − 45 = 75)", f2["E"]["fs"] == "OFS" and abs(f2["E"]["ttm"] - 75.0) < 1e-9)
    chk("투하자본 = 400 − 200 + 300, 순차입금 = 200 − 100", f2["A"]["capital"] == 500.0 and f2["A"]["net_debt"] == 100.0)
    f3, _ = fundamentals(S, "2024-03-15")
    chk("사업보고서 접수 뒤 TTM = 당기 150", f3["A"]["ttm"] == 150.0)
    # 4) 순위
    rt = rank_table([
        {"ticker": "A", "ttm": 100.0, "capital": 200.0, "net_debt": 0.0, "mcap": 1000.0},    # roc .5 ey .1
        {"ticker": "B", "ttm": 100.0, "capital": 1000.0, "net_debt": 0.0, "mcap": 400.0},    # roc .1 ey .25
        {"ticker": "C", "ttm": 100.0, "capital": 250.0, "net_debt": 100.0, "mcap": 400.0},   # roc .4 ey .2
        {"ticker": "D", "ttm": -5.0, "capital": 100.0, "net_debt": 0.0, "mcap": 100.0},
        {"ticker": "E", "ttm": 10.0, "capital": -1.0, "net_debt": 0.0, "mcap": 100.0},
        {"ticker": "F", "ttm": 10.0, "capital": 10.0, "net_debt": -500.0, "mcap": 100.0},
        {"ticker": "G", "ttm": 1.0, "capital": 1000.0, "net_debt": 0.0, "mcap": 1000.0}])
    chk("순위: 음수 이익·분모 0 이하 제외", sorted(rt["ticker"]) == ["A", "B", "C", "G"])
    chk("순위 합", dict(zip(rt["ticker"], rt["sum_rank"])) == {"C": 4, "A": 4, "B": 4, "G": 8})
    chk("순위 값", dict(zip(rt["ticker"], rt["roc_rank"])) == {"A": 1, "C": 2, "B": 3, "G": 4}
        and dict(zip(rt["ticker"], rt["ey_rank"])) == {"B": 1, "C": 2, "A": 3, "G": 4})
    rt2 = rt.sort_values(["sum_rank", "ey_rank", "ticker"])
    chk("동률 정렬: B(EY 1) → C(EY 2) → A(EY 3)", list(rt2["ticker"])[:3] == ["B", "C", "A"] and pick(rt, "sum", 2) == ["B", "C"])
    chk("지표 하나씩", pick(rt, "roc", 2) == ["A", "C"] and pick(rt, "ey", 2) == ["B", "C"])
    # 5) 가격·수익률 — 가짜 자료 전체 예행
    rng = np.random.default_rng(7)
    T, N = 700, 60
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2019-01-01", periods=T)]
    Cm = 5000.0 * np.exp(np.cumsum(rng.normal(0.0003, 0.02, (T, N)), axis=0))
    Om = np.vstack([Cm[:1], Cm[:-1]]) * (1 + rng.normal(0, 0.003, (T, N)))
    Cm[:, 0] = 5000.0; Om[:, 0] = 5000.0                 # 0번: 가격 고정
    Cm[:, 1] = np.linspace(5000, 10000, T); Om[:, 1] = Cm[:, 1]
    Cm[300:, 2] = np.nan; Om[300:, 2] = np.nan           # 2번: 300일째부터 상장폐지
    Cm[:, 3] = 500.0; Om[:, 3] = 500.0                   # 3번: 동전주
    Cm[250:260, 4] = np.nan; Om[250:260, 4] = np.nan     # 4번: 거래정지 흔적
    tick = [f"{i:06d}" for i in range(N)]
    Vm = np.full((T, N), 1e6)
    Vm[:, 7] = 10.0                                      # 7번: 거래대금 미달
    M = {"o": Om, "c": Cm, "h": np.maximum(Om, Cm), "v": Vm}
    I = {"KOSPI": np.linspace(2000, 2600, T), "KOSDAQ": np.linspace(700, 600, T)}
    F = price_features(Cm, days, Vm)
    chk("20봉 평균 거래대금", abs(F["amt"][100, 0] - 5000.0 * 1e6) < 1e-3 and F["amt"][100, 7] < MIN_AMT
        and abs(F["amt"][5, 0] - 5000.0 * 1e6) < 1e-3)
    chk("동전주 판정", F["penny"][100, 3] and not F["penny"][100, 0])
    chk("거래정지 흔적 판정(정지 뒤 120일 안)", F["halt"][262, 4] and not F["halt"][200, 4] and not F["halt"][400, 4])
    chk("봉 수", F["nb"][251, 0] == 252 and F["nb"][250, 0] == 251)
    t = 260
    r, done, xi = stock_returns(t, Om, Cm, F)
    chk("청산일 = 편입일 포함 250번째 거래일", xi == t + 250 and done)
    chk("고정가 종목 수익률 0", abs(r[0]) < 1e-12)
    chk("선형 종목 수익률 = 종가[t+250] ÷ 시가[t+1] − 1", abs(r[1] - (Cm[t + 250, 1] / Om[t + 1, 1] - 1)) < 1e-12)
    chk("상장폐지 종목은 마지막 거래 종가로 청산", abs(r[2] - (Cm[299, 2] / Om[t + 1, 2] - 1)) < 1e-12)
    r2, done2, _ = stock_returns(T - 100, Om, Cm, F)
    chk("미확정 편입분 표시", not done2 and np.isfinite(r2[0]))
    r3, _, _ = stock_returns(299, Om, Cm, F)
    chk("편입일에 거래 없으면 편입 불가", np.isnan(r3[2]))
    mf = month_firsts(days, "2019-02")
    chk("매월 첫 거래일", days[mf[0]] == "2019-02-01" and all(days[i][:7] != days[i - 1][:7] for i in mf))
    # 가짜 재무: 종목마다 사업보고서 2018·2019·2020, 접수일 다음 해 3-20
    recs, fls = [], []
    for i, tk in enumerate(tick):
        for y in (2018, 2019, 2020):
            recs.append(row(tk, f"{y}-12-31", "CFS", ANNUAL, 100.0 + i * (1 if y < 2020 else -1), ppe=300.0 + 10 * i))
            fls.append((tk, f"{y}-12", f"{y+1}-03-20"))
    S2 = index_stmts(pd.DataFrame(recs), pd.DataFrame(fls, columns=["ticker", "ym", "rcept_dt"]))
    shares = {tk: 1e8 for tk in tick}
    shares[tick[5]] = 1e6                                # 5번: 시총 미달
    res = measure(days, tick, M, I, shares, S2, lambda tk, fb: "기타 금융업" if tk == tick[6] else fb, lambda tk: "가" + tk)
    ms = res["months"]
    chk("측정 예행: 달 수와 확정 구분(사업보고서만 있으면 4~7월만 대상 — 묵은 재무제표 규칙)",
        [m["ym"] for m in ms] == ["2020-04", "2020-05", "2020-06", "2020-07", "2021-04", "2021-05", "2021-06", "2021-07"]
        and res["n_confirmed"] == 4 and res["n_unconfirmed"] == 4)
    first = ms[0]
    chk("첫 달은 252봉·재무 접수(2019-03-20) 뒤", first["asof"] >= "2020-01-01")
    allp = {p for m in ms for p in m["sum_picks"]}
    chk("배제 종목이 뽑히지 않음(동전주·시총 미달·금융·거래대금)", not ({tick[3], tick[5], tick[6], tick[7]} & allp)
        and first["excl"]["거래대금 5억 미만"] == 1)
    m0 = next(m for m in ms if m["asof"] > "2020-04-01" and m["done"])
    t0 = days.index(m0["asof"])
    rr, _, _ = stock_returns(t0, Om, Cm, F)
    colx = {x: j for j, x in enumerate(tick)}
    manual = np.nanmean([rr[colx[p]] for p in m0["sum_picks"]]) - COST
    chk("월 편입분 수익률 = 종목 평균 − 1.0%p", abs(manual - m0["sum"]) < 1e-12)
    chk("지수 수익률 = 판정일 종가 → 청산일 종가", abs(m0["KOSPI"] - (I["KOSPI"][t0 + 250] / I["KOSPI"][t0] - 1)) < 1e-12)
    # 미래 정보 차단: 판정일 뒤의 가격·재무를 바꿔도 뽑힌 종목이 같아야 한다
    Cm2, Om2 = Cm.copy(), Om.copy()
    Cm2[t0 + 1:] *= 3.0; Om2[t0 + 2:] *= 3.0
    recs2 = [dict(r_) for r_ in recs]
    for r_ in recs2:
        if r_["pend"] == "2020-12-31":
            r_["oi_cum"] = -999.0
    S3 = index_stmts(pd.DataFrame(recs2), pd.DataFrame(fls, columns=["ticker", "ym", "rcept_dt"]))
    F2 = price_features(Cm2, days, Vm)
    df_a, _ = universe_rows(t0, days, tick, {"o": Om, "c": Cm, "h": Cm}, F, shares, S2, lambda tk, fb: fb, lambda tk: tk)
    df_b, _ = universe_rows(t0, days, tick, {"o": Om2, "c": Cm2, "h": Cm2}, F2, shares, S3, lambda tk, fb: fb, lambda tk: tk)
    chk("미래 가격·미래 접수 재무를 바꿔도 그날 순위가 같음", pick(df_a, "sum") == pick(df_b, "sum") and len(df_a) == len(df_b))
    # 곡선·낙폭
    chk("최대 낙폭 계산", abs(mdd(np.array([0.1, -0.5, 0.2, 0.3])) + 0.5) < 1e-12)
    cv = cohort_curve(t0, np.array([0]), Om, F, T)
    cr = composite([cv], T)
    chk("곡선: 고정가 편입분은 편입일·청산일 비용만(합 −1.0%p)", abs(np.nansum(cr) + COST) < 1e-12)
    s = res["summary"]["sum"]["univ"]
    chk("요약·판정 필드", {"mean", "median", "pos_share", "min", "years", "verdict"} <= set(s))
    import contextlib, io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        report(res)
    chk("보고 출력·JSON 저장 형식", len(buf.getvalue()) > 200 and len(json.dumps(res, ensure_ascii=False)) > 200
        and all((m["sum"] - m["univ"]) == (m["sum"] - m["univ"]) for m in ms))
    print("구현 검사", "전부 통과" if ok else "실패 있음")
    return 0 if ok else 1


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    if "--current" in sys.argv:
        return current()
    if "--measure" in sys.argv:
        return run_measure()
    print(__doc__)
    return 64


if __name__ == "__main__":
    sys.exit(main())
