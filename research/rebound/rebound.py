# -*- coding: utf-8 -*-
"""[연구 전용] "반등 종목 찾기" 조사 — 2026-11-20 고정 조건. **한 번만 측정한다.**

운영 코드(점수·추천·발송)는 이 파일을 부르지 않는다. 운영 DB 도 읽지 않는다.
데이터  data/research/prices_adj.db (네이버 수정주가 · 2018-01-02 ~ 2026-11-19 ·
        상장 2,563 + 2021-11 이후 상장폐지 155종목).
기간    사건일 기준 앞 2019-04-01 ~ 2021-11-19 · 뒤 2021-11-22 ~ 2026-11-19. 따로 잰다.

측정 규약 — 측정 전에 고정 (결과를 보고 바꾸지 않는다)
[범위] 판정용 범위 = 아래를 모두 통과한 종목·날
   ⓐ 이름·코드 배제(스팩·리츠·ETN·우선주) — 데이터를 받을 때 이미 적용
   ⓑ 거래대금: 그 종목의 최근 20거래(자기 봉) 평균 거래대금(수정종가 × 거래량)이
      그날 단면(ⓐ 범위 전체) 하위 30% 가 아님. 20봉 미만은 뺀다 (지난 조사와 같은 식)
   ⓒ 운영 배제 규칙 중 가격으로 재현되는 것 (screener.check_exclusion · flags.scan_local_flags)
      · 시가총액 1,000억 미만 — 그날 수정종가 × 최근 상장주식수(근사). 주식 수를 모르면
        운영과 같이 빼지 않는다
      · 상장 252봉 미만(자기 봉 수)
      · 거래정지 흔적 — 최근 120일(달력) 시장 거래일 중 그 종목 봉이 없는 날 3일 이상
      · 동전주 — 최근 30봉 종가가 모두 1,000원 미만(수정주가라 근사)
      재현하지 못하는 것: 관리종목 · 투자주의환기 · 감사의견 · 자본잠식 · 대규모 증자 ·
      재진입 금지 (과거 시점 기록 없음)
   참고 범위 = ⓐ + ⓑ 만 (지난 조사의 '거래대금 필터'와 같은 범위). 판정에 쓰지 않는다.
[수익률] 사건일 t 의 다음 시장 거래일 시가 편입(그날 거래가 없으면 편입 불가 → 제외) ·
   편입일을 1일째로 센 h(20·60)번째 시장 거래일 종가 청산 · 그날 정지면 그 뒤 첫 거래
   종가(없으면 마지막 거래 종가) · 정지 뒤 급등(+30.6% 초과) 불연속을 지나는 수익률은
   제외 · 왕복 비용 1.0%p 차감(사건·전 종목·대조 전부 같은 비용).
[낙폭] 직전 60거래일 수익률 = 종가_t ÷ (t−60 시장 거래일 이전 마지막 거래 종가) − 1.
   매일 범위 안 종목을 이 값으로 10분위(1분위 = 가장 낮음 = "낙폭 종목").
[사건] 어떤 묶음(분위 · 조건 만족 · 조건 불만족)이든 '종목이 그날 그 묶음에 속함'이 사건.
   종목별 첫 사건만: 센 사건 뒤 20 시장 거래일 동안 같은 종목의 같은 묶음 사건은 세지
   않는다(20·60일 보유 모두 20거래일). 세기는 2019-04-01 부터 이어서 한다.
[국면] 사건일의 확정 국면(운영 regime.classify/confirm 식을 연구 데이터로 다시 계산).
[신뢰구간] 사건일 단위 부트스트랩 5,000회(시드 20261120), 95%.
[−10% 닿음] 편입일~t+h 사이 저가가 편입가 × 0.90 이하인 날이 있음.

[1] 기본 효과
   분위별(및 전 종목) 첫 사건의 순수익률 평균 · 가운데 · 오른 비율 · 하위 10% 값 ·
   −10% 닿은 비율. 국면별로도.
   차이 = 1분위 사건의 순수익률 − 같은 날 범위 안 전 종목의 평균 순수익률.
[2] 조건 시험 — 네 가지만. 낙폭 종목(1분위) 안에서.
   A 반등 시작  종가_t > 5봉 전 종가 이고 종가_t > 최근 20봉(당일 포함) 종가 평균
   B 거래량    최근 5봉(당일 포함) 평균 거래량 ≥ 그 앞 60봉 평균 거래량 × 2
   C 덜 과열   종가_t ≥ 직전 250봉(당일 제외) 고가의 최고값 × 0.5
   D 매집 점수  0.55 × 청산밴드 진입도(0~3) + 0.45 × 피보 되돌림 깊이(0~4).
               운영 식 그대로: 피보 = fibonacci.evaluate_fib 의 depth(최근 252봉),
               밴드 = liquidation.evaluate_liquidation 의 band, P0 = 매물대 POC(최근 120봉 ·
               40구간) — 운영 일일 스캔도 신용·수급 자료 없이 이 방법을 쓴다.
               신용잔고율 항목(credit_heat)은 과거 자료가 없어 뺀다. 레벨 터치·고점
               신선도·반등 조짐·투매 확증·숏커버·겹침 보너스도 지시에 없으므로 뺀다.
               그날 낙폭 종목 안에서 상위 30% = 위에서 ⌈0.3n⌉ 번째 점수 이상(동점 포함).
   봉은 그 종목의 자기 봉. 값이 정의되지 않는 종목·날(봉 부족)은 어느 쪽에도 넣지 않는다.
   D 는 252봉 이상일 때만 정의한다.
   만족 사건 = 그날 낙폭 종목이고 조건을 만족(종목별 첫 사건만).
   차이(판정용) = 만족 사건의 순수익률 − 같은 날 '낙폭 종목이고 조건 불만족'인 종목
                  전부의 평균 순수익률. 그날 불만족 종목이 없으면 그 사건은 차이에서 뺀다.
   참고로 불만족 쪽 첫 사건의 평균과 단순 평균 차이도 적는다.
   국면별 · 연도별(뒤 기간을 12개월씩 5구간: 2021-11-22~ … 2025-11-22~) 부호.
[3] 손절 방식 — 판정용 범위의 낙폭 종목 첫 사건
   손절 없음 / 편입가 × 0.90 / 편입가 − 2 × ATR14(사건일까지의 봉 · 운영 exits.atr 식).
   (가) 장중 손절: 편입일부터 청산일까지 저가가 손절선 이하이면 손절선에 청산,
        시가가 이미 손절선 이하이면 그 시가에 청산.
   (나) 종가 손절(운영 방식): 종가가 손절선 이하이면 다음 거래일 시가에 청산.
   평균 · 가운데 · 오른 비율 · 최대 손실(가장 나쁜 한 건) · 손절된 비율. 비용 1.0%p.
   판정은 없다(비교만).

판정 — 미리 고정 (판정용 범위)
  기본 효과 "확인" (보유 20·60 = 2칸): 두 기간 모두 1분위 − 전 종목 차이 > 0 이고
      두 기간 모두 95% 구간이 0 을 포함하지 않는다.
  조건 "유효" (4조건 × 보유 2 = 8칸): 두 기간 모두 차이 > 0 · 뒤 기간 95% 구간이 0 을
      포함하지 않는다 · 뒤 기간 5개 연도 중 4개 이상에서 차이가 양수.
  측정한 칸 = 10. 참고 범위의 같은 칸은 따로 적고 판정에 넣지 않는다.

사용:  rebound.py --selftest   (구현 검사 · 가짜 데이터 전체 예행 · 운영 식과 대조. 성적을 보지 않는다)
       rebound.py              (측정 1회)
"""
from __future__ import annotations

import json
import math
import sqlite3
import sys
import warnings
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE.parent / "support_zone"))
import analyze as A  # noqa: E402
import confirm as CF  # noqa: E402

from stocknews.config import DEFAULT as CFG  # noqa: E402

OUT = A.SRC.parent / "rebound"
PERIODS = (("앞 기간", "2019-04-01", "2021-11-20"), ("뒤 기간", "2021-11-20", "9999-12-31"))
YEAR_STARTS = CF.YEAR_STARTS
COST = 1.0
GAP = 20
N_DEC = 10
MIN_CAP = 1_000e8
MIN_BARS = 252
HALT_DAYS = 120
HALT_MISSING = 3
PENNY_PRICE = 1_000.0
PENNY_DAYS = 30
TOP_SHARE = 0.30
W_BAND, W_FIB = 0.55, 0.45
ATR_N, ATR_MULT = 14, 2.0
REGS = ("전체", "상승", "중립", "하락")
PRIMARY_U, REF_U = "판정용", "참고"
CONDS = ("A 반등 시작", "B 거래량", "C 덜 과열", "D 매집 점수")


# ───────────────────────── 재료 ─────────────────────────
def load():
    with closing(sqlite3.connect(f"file:{A.SRC}?mode=ro", uri=True)) as con:
        px = pd.read_sql_query("SELECT ticker, d, o, h, l, c, v FROM prices ORDER BY ticker, d", con)
        meta = pd.read_sql_query("SELECT * FROM meta", con)
        idx = pd.read_sql_query("SELECT name, d, c FROM idx ORDER BY d", con)
    kospi = idx[idx["name"] == "KOSPI"].set_index("d")["c"]
    cnt = px.groupby("d")["ticker"].size()
    cal = sorted(set(cnt[cnt >= 500].index) & set(kospi.index))
    return px, meta, kospi, cal


def mats(px, cal):
    pos = {d: i for i, d in enumerate(cal)}
    px = px[px["d"].isin(pos)].copy()
    px["i"] = px["d"].map(pos).astype(np.int32)
    tick = sorted(px["ticker"].unique())
    col = {t: j for j, t in enumerate(tick)}
    px["j"] = px["ticker"].map(col).astype(np.int32)
    T, N = len(cal), len(tick)
    M = {}
    for k in ("o", "h", "l", "c", "v"):
        m = np.full((T, N), np.nan)
        m[px["i"].values, px["j"].values] = px[k].values
        M[k] = m
    return px, tick, M


def own_features(O, H, L, C, V):
    """자기 봉 기준 조건·배제 재료. (T×N 배열 dict, 종목별 자기 봉 목록, 자기 봉 위치)."""
    T, N = C.shape
    F = {k: np.zeros((T, N), dtype=bool) for k in
         ("A_def", "A", "B_def", "B", "C_def", "C", "penny")}
    F["atr"] = np.full((T, N), np.nan)
    F["nb"] = np.zeros((T, N), dtype=np.int32)
    pos = np.full((T, N), -1, dtype=np.int32)
    own = []
    for j in range(N):
        rows = np.flatnonzero(~np.isnan(C[:, j]))
        m = len(rows)
        o, h, l, c, v = O[rows, j], H[rows, j], L[rows, j], C[rows, j], V[rows, j]
        own.append((rows, o, h, l, c, v))
        if not m:
            continue
        pos[rows, j] = np.arange(m)
        F["nb"][rows, j] = np.arange(1, m + 1)
        cs = np.r_[0.0, np.cumsum(c)]
        vs = np.r_[0.0, np.cumsum(np.nan_to_num(v))]
        if m >= 20:                                          # A: i >= 19
            ii = np.arange(19, m)
            sum20 = cs[ii + 1] - cs[ii - 19]
            a = (c[ii] > c[ii - 5]) & (c[ii] * 20.0 > sum20)
            F["A_def"][rows[ii], j] = True
            F["A"][rows[ii], j] = a
        if m >= 65:                                          # B: i >= 64
            ii = np.arange(64, m)
            s5 = vs[ii + 1] - vs[ii - 4]
            s60 = vs[ii - 4] - vs[ii - 64]
            ok = s60 > 0
            F["B_def"][rows[ii], j] = ok
            F["B"][rows[ii], j] = ok & (s5 * 6.0 >= s60)     # s5/5 >= 2 × s60/60
        if m >= 251:                                         # C: i >= 250
            mh = pd.Series(h).rolling(250).max().shift(1).to_numpy()
            ii = np.arange(250, m)
            F["C_def"][rows[ii], j] = True
            F["C"][rows[ii], j] = c[ii] * 2.0 >= mh[ii]
        if m >= PENNY_DAYS:
            mx = pd.Series(c).rolling(PENNY_DAYS).max().to_numpy()
            ii = np.arange(PENNY_DAYS - 1, m)
            F["penny"][rows[ii], j] = mx[ii] < PENNY_PRICE
        if m >= ATR_N + 2:                                   # exits.atr: len >= window + 2
            pc = np.r_[np.nan, c[:-1]]
            tr = np.fmax(h - l, np.fmax(np.abs(h - pc), np.abs(l - pc)))
            at = pd.Series(tr).rolling(ATR_N).mean().to_numpy()
            ii = np.arange(ATR_N + 1, m)
            F["atr"][rows[ii], j] = at[ii]
    return F, own, pos


def halt_flag(C: np.ndarray, cal: list[str]) -> np.ndarray:
    """최근 120일(달력) 시장 거래일 중 그 종목 봉이 없는 날이 3일 이상 (첫 거래일 이후만)."""
    T, N = C.shape
    traded = ~np.isnan(C)
    cum = np.vstack([np.zeros((1, N), dtype=np.int32), np.cumsum(traded, axis=0, dtype=np.int32)])
    first = np.where(traded.any(axis=0), traded.argmax(axis=0), T)
    dt = pd.to_datetime(pd.Series(cal))
    w = np.searchsorted(dt.to_numpy(), (dt - pd.Timedelta(days=HALT_DAYS)).to_numpy(), side="left")
    out = np.zeros((T, N), dtype=bool)
    cols = np.arange(N)
    for t in range(T):
        a = np.maximum(w[t], first)
        win = t - a + 1
        bars = cum[t + 1] - cum[np.minimum(a, T), cols]
        out[t] = (win > 0) & ((win - bars) >= HALT_MISSING)
    return out


def d_points(h: np.ndarray, l: np.ndarray, c: np.ndarray, v: np.ndarray) -> tuple[float, float]:
    """(피보 되돌림 깊이 0~4, 청산밴드 진입도 0~3) — 그날까지의 자기 봉. 운영 식과 같다."""
    fc, cc = CFG.fib, CFG.credit
    depth = 0.0
    if len(c) >= 60:
        hh, ll = h[-fc.lookback:], l[-fc.lookback:]
        p = int(np.argmax(hh))
        high = float(hh[p])
        low = float(ll[:p + 1].min()) if p >= fc.min_pre_bars else float(ll.min())
        swing = high - low
        if swing > 0:
            ratio = (high - float(c[-1])) / swing
            depth = (2.0 if ratio > 1.0 else 4.0 if ratio >= 0.786 else 3.5 if ratio >= 0.618
                     else 2.5 if ratio >= 0.5 else 1.5 if ratio >= 0.382 else 0.0)
    band = 0.0
    n = min(len(c), 120)
    if n >= 30:
        price = (h[-n:] + l[-n:] + c[-n:]) / 3.0
        lo, hi = float(price.min()), float(price.max())
        if np.isfinite(lo) and np.isfinite(hi) and hi > lo:
            edges = np.linspace(lo, hi, 41)
            ix = np.clip(np.digitize(price, edges) - 1, 0, 39)
            agg = np.zeros(40)
            np.add.at(agg, ix, v[-n:])
            if agg.sum() > 0:
                k = int(agg.argmax())
                p0 = float((edges[k] + edges[k + 1]) / 2.0)
                b_hi = p0 * cc.maint_ratio * cc.loan_ratio_hi
                b_lo = p0 * cc.maint_ratio * cc.loan_ratio_lo
                span = b_hi - b_lo
                r = (float(c[-1]) - b_lo) / span if span > 0 else float("nan")
                band = (0.0 if (not np.isfinite(r)) or r > 1.0 else 1.5 if r >= 0.65
                        else 3.0 if r >= 0.25 else 2.0 if r >= 0.0 else 1.0)
    return depth, band


def d_score_matrix(need: np.ndarray, own, pos, nb) -> np.ndarray:
    """need 가 참이고 252봉 이상인 종목·날의 D 점수. 나머지는 NaN."""
    S = np.full(need.shape, np.nan)
    tt, jj = np.nonzero(need & (nb >= MIN_BARS))
    for t, j in zip(tt, jj):
        _, _, h, l, c, v = own[j]
        i = pos[t, j] + 1
        a = max(0, i - 420)
        dp, bd = d_points(h[a:i], l[a:i], c[a:i], v[a:i])
        S[t, j] = W_BAND * bd + W_FIB * dp
    return S


def top_share(S: np.ndarray, members: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """날짜별로 members 안에서 점수 상위 30%(동점 포함). (만족, 정의됨)."""
    sat = np.zeros(S.shape, dtype=bool)
    dfn = members & ~np.isnan(S)
    for t in range(S.shape[0]):
        cols = np.flatnonzero(dfn[t])
        n = len(cols)
        if not n:
            continue
        s = S[t, cols]
        k = int(math.ceil(TOP_SHARE * n))
        thr = np.sort(s)[::-1][k - 1]
        sat[t, cols] = s >= thr - 1e-12
    return sat, dfn


def dedup(mask: np.ndarray, t0: int, gap: int = GAP) -> np.ndarray:
    """종목별 첫 사건만: 센 사건 뒤 gap 거래일 동안은 세지 않는다. t0 부터 센다."""
    kept = np.zeros(mask.shape, dtype=bool)
    for j in np.flatnonzero(mask[t0:].any(axis=0)):
        last = -10 ** 9
        for t in np.flatnonzero(mask[t0:, j]) + t0:
            if t - last > gap:
                kept[t, j] = True
                last = t
    return kept


def stop_exit(o, l, c, stop: float, mode: str) -> tuple[float, bool]:
    """편입일~청산일의 거래 봉(o,l,c) 에서 손절을 적용한 청산가와 손절 여부."""
    n = len(c)
    if mode == "장중":
        for k in range(n):
            if k > 0 and o[k] <= stop:
                return float(o[k]), True
            if l[k] <= stop:
                return float(stop), True
        return float(c[-1]), False
    for k in range(n - 1):                                   # 종가 손절 → 다음 거래일 시가
        if c[k] <= stop:
            return float(o[k + 1]), True
    return float(c[-1]), False


def desc(x: np.ndarray, touch: np.ndarray | None = None) -> dict:
    ok = ~np.isnan(x)
    v = x[ok]
    if not len(v):
        return {"n": 0}
    out = {"n": int(len(v)), "mean": float(v.mean()), "median": float(np.median(v)),
           "up": float((v > 0).mean() * 100), "p10": float(np.percentile(v, 10))}
    if touch is not None:
        out["touch10"] = float(np.nanmean(touch[ok]) * 100)
    return out


# ───────────────────────── 측정 ─────────────────────────
def prepare(cal, O, H, L, C, V, shares, brk):
    T, N = C.shape
    R, _ = A.forward_returns(O, C, brk)
    Rn = {h: R[h] + A.COST - COST for h in A.HORIZONS}       # 왕복 1.0%p
    ent = np.full((T, N), np.nan)
    ent[:T - 1] = O[1:]
    touch = {}
    for h in A.HORIZONS:
        rm = pd.DataFrame(L).rolling(h, min_periods=1).min().to_numpy()
        ml = np.full((T, N), np.nan)
        ml[:T - h] = rm[h:]
        tc = (ml * 10.0 <= ent * 9.0).astype(float)
        tc[np.isnan(Rn[h])] = np.nan
        touch[h] = tc
    F, own, pos = own_features(O, H, L, C, V)
    LIQ = CF.liquid_mask(C, V)
    cap = C * shares[None, :]
    cap_bad = np.isfinite(cap) & (cap < MIN_CAP)
    halt = halt_flag(C, cal)
    U1 = LIQ & ~cap_bad & (F["nb"] >= MIN_BARS) & ~halt & ~F["penny"]
    excl = {"거래대금 하위 30%·20봉 미만": int((~np.isnan(C) & ~LIQ).sum()),
            "시가총액 1,000억 미만": int((LIQ & cap_bad).sum()),
            "상장 252봉 미만": int((LIQ & (F["nb"] < MIN_BARS)).sum()),
            "거래정지 흔적": int((LIQ & halt).sum()), "동전주": int((LIQ & F["penny"]).sum())}
    return {"Rn": Rn, "touch": touch, "F": F, "own": own, "pos": pos, "P60": CF.prior_return(C),
            "univ": {PRIMARY_U: U1, REF_U: LIQ}, "excl": excl, "ent": ent}


def measure(cal, O, H, L, C, V, lab, P, periods, year_starts, rng) -> dict:
    T, N = C.shape
    Rn, touch, F, own, pos = P["Rn"], P["touch"], P["F"], P["own"], P["pos"]
    labarr = np.array([x or "국면 없음" for x in lab])
    pidx = []
    for name, d0, d1 in periods:
        i0 = next((i for i, d in enumerate(cal) if d >= d0), T)
        i1 = next((i for i, d in enumerate(cal) if d >= d1), T)
        pidx.append((name, i0, i1))
    t0 = pidx[0][1]
    late = pidx[-1][0]
    yidx = [next((i for i, d in enumerate(cal) if d >= s), T) for s in year_starts] + [T]
    in_range = np.zeros(T, dtype=bool)
    in_range[t0:] = True

    dec, bench, bottom = {}, {}, {}
    for u, U in P["univ"].items():
        dec[u] = CF.row_bins(P["P60"], N_DEC, U)
        bottom[u] = (dec[u] == 0) & in_range[:, None]
        with np.errstate(all="ignore"):
            bench[u] = {h: np.nanmean(np.where(U, Rn[h], np.nan), axis=1) for h in A.HORIZONS}
    need = np.zeros((T, N), dtype=bool)
    for u in P["univ"]:
        need |= bottom[u]
    S = d_score_matrix(need, own, pos, F["nb"])

    t1, t1d, t2, t2y, t3, info = [], [], [], [], [], {"universe_size": {}, "cond_share": {}}
    kept_bottom = {}
    for u, U in P["univ"].items():
        for name, i0, i1 in pidx:
            info["universe_size"][f"{u}·{name}"] = {
                "days": int(i1 - i0), "per_day": float(U[i0:i1].sum(axis=1).mean()) if i1 > i0 else 0.0,
                "bottom_per_day": float(bottom[u][i0:i1].sum(axis=1).mean()) if i1 > i0 else 0.0}
        # ── [1] 분위별 ──
        groups = [(f"{k + 1}분위", dec[u] == k) for k in range(N_DEC)] + [("전 종목", U)]
        for gname, mask in groups:
            kept = dedup(mask, t0)
            if gname == "1분위":
                kept_bottom[u] = kept
            tt, jj = np.nonzero(kept)
            for name, i0, i1 in pidx:
                sel = (tt >= i0) & (tt < i1)
                ts, js = tt[sel], jj[sel]
                reg = labarr[ts]
                for h in A.HORIZONS:
                    x, tc = Rn[h][ts, js], touch[h][ts, js]
                    for r in REGS:
                        m = np.ones(len(x), dtype=bool) if r == "전체" else (reg == r)
                        t1.append({"univ": u, "period": name, "h": h, "group": gname, "regime": r,
                                   **desc(x[m], tc[m])})
                        if gname == "1분위":
                            d = x[m] - bench[u][h][ts[m]]
                            ok = ~np.isnan(d)
                            t1d.append({"univ": u, "period": name, "h": h, "regime": r,
                                        **CF.summarize(d, ts[m], rng),
                                        "event_mean": float(np.nanmean(x[m][ok])) if ok.any() else None,
                                        "bench_mean": float(np.nanmean(bench[u][h][ts[m]][ok])) if ok.any() else None})
        # ── [2] 조건 ──
        d_sat, d_def = top_share(S, bottom[u])
        conds = {CONDS[0]: (F["A"], F["A_def"]), CONDS[1]: (F["B"], F["B_def"]),
                 CONDS[2]: (F["C"], F["C_def"]), CONDS[3]: (d_sat, d_def)}
        for cname, (sat, dfn) in conds.items():
            Sm = bottom[u] & dfn & sat
            Um = bottom[u] & dfn & ~sat
            for name, i0, i1 in pidx:
                a, b = int(Sm[i0:i1].sum()), int(Um[i0:i1].sum())
                info["cond_share"][f"{u}·{name}·{cname}"] = {
                    "sat_stock_days": a, "unsat_stock_days": b,
                    "share": float(a / (a + b)) if a + b else None}
            ts_, js_ = np.nonzero(dedup(Sm, t0))
            tu_, ju_ = np.nonzero(dedup(Um, t0))
            for h in A.HORIZONS:
                Rh = Rn[h]
                with np.errstate(all="ignore"):
                    ctl = np.nanmean(np.where(Um, Rh, np.nan), axis=1)
                xs_all, xu_all = Rh[ts_, js_], Rh[tu_, ju_]
                d_all = xs_all - ctl[ts_]
                for name, i0, i1 in pidx:
                    ps, pu = (ts_ >= i0) & (ts_ < i1), (tu_ >= i0) & (tu_ < i1)
                    for r in REGS:
                        ms = ps if r == "전체" else ps & (labarr[ts_] == r)
                        mu = pu if r == "전체" else pu & (labarr[tu_] == r)
                        xs, xu, d = xs_all[ms], xu_all[mu], d_all[ms]
                        ok = ~np.isnan(d)
                        st = CF.summarize(d, ts_[ms], rng)
                        t2.append({"univ": u, "period": name, "h": h, "cond": cname, "regime": r,
                                   "n_sat": int((~np.isnan(xs)).sum()), "n_unsat": int((~np.isnan(xu)).sum()),
                                   "sat_mean": float(np.nanmean(xs)) if (~np.isnan(xs)).any() else None,
                                   "unsat_mean": float(np.nanmean(xu)) if (~np.isnan(xu)).any() else None,
                                   "ctl_mean": float(np.nanmean(ctl[ts_[ms]][ok])) if ok.any() else None,
                                   **st})
                    if name == late:
                        for y in range(len(year_starts)):
                            my = (ts_ >= max(i0, yidx[y])) & (ts_ < yidx[y + 1])
                            dy = d_all[my]
                            oky = ~np.isnan(dy)
                            t2y.append({"univ": u, "h": h, "cond": cname, "year": y + 1,
                                        "n": int(oky.sum()),
                                        "diff": float(dy[oky].mean()) if oky.any() else None})

    # ── [3] 손절 (판정용 범위 · 낙폭 종목 첫 사건) ──
    tt, jj = np.nonzero(kept_bottom[PRIMARY_U])
    mism = 0
    rows3 = []
    for h in A.HORIZONS:
        for t, j in zip(tt, jj):
            base = Rn[h][t, j]
            if np.isnan(base):
                continue
            rows_j, o, _, l, c, _ = own[j]
            k0 = pos[t + 1, j]
            k1 = int(np.searchsorted(rows_j, t + h))
            if k1 >= len(rows_j):
                k1 = len(rows_j) - 1
            oo, ll_, cc = o[k0:k1 + 1], l[k0:k1 + 1], c[k0:k1 + 1]
            entry = float(oo[0])
            chk = (float(cc[-1]) / entry - 1.0) * 100.0 - COST
            if abs(chk - base) > 1e-6:
                mism += 1
            rec = {"t": int(t), "h": h, "없음": base}
            atr = F["atr"][t, j]
            for sname, stop in (("−10%", entry * 9.0 / 10.0),
                                ("2×ATR14", entry - ATR_MULT * atr if np.isfinite(atr) else np.nan)):
                for mode in ("장중", "종가"):
                    if not np.isfinite(stop):
                        rec[f"{sname}·{mode}"] = np.nan
                        rec[f"{sname}·{mode}·손절"] = np.nan
                        continue
                    px_, hit = stop_exit(oo, ll_, cc, stop, mode)
                    rec[f"{sname}·{mode}"] = (px_ / entry - 1.0) * 100.0 - COST
                    rec[f"{sname}·{mode}·손절"] = float(hit)
            rec["atr_pct"] = float(atr / entry * 100.0 * ATR_MULT) if np.isfinite(atr) else np.nan
            rows3.append(rec)
    e3 = pd.DataFrame(rows3)
    for name, i0, i1 in pidx:
        for h in A.HORIZONS:
            s = e3[(e3["t"] >= i0) & (e3["t"] < i1) & (e3["h"] == h)] if len(e3) else e3
            for var in ("없음", "−10%·장중", "2×ATR14·장중", "−10%·종가", "2×ATR14·종가"):
                x = s[var].to_numpy(dtype=float) if len(s) else np.array([])
                d_ = desc(x)
                row = {"period": name, "h": h, "variant": var, **d_}
                if d_["n"]:
                    row["worst"] = float(np.nanmin(x))
                    row["stopped"] = (float(np.nanmean(s[f"{var}·손절"]) * 100) if var != "없음" else None)
                    if var.startswith("2×ATR14"):
                        row["stop_width_median"] = float(np.nanmedian(s["atr_pct"]))
                t3.append(row)
    info["stop_baseline_mismatch"] = mism

    # ── 판정 ──
    verdicts = []
    d1 = pd.DataFrame(t1d)
    d2, d2y = pd.DataFrame(t2), pd.DataFrame(t2y)
    for u in P["univ"]:
        for h in A.HORIZONS:
            g = d1[(d1.univ == u) & (d1.h == h) & (d1.regime == "전체")].set_index("period")
            okp = [bool(g.loc[n, "n"] and g.loc[n, "diff"] > 0 and g.loc[n, "lo"] > 0) for n, _, _ in pidx]
            verdicts.append({"univ": u, "kind": "기본 효과", "cond": "1분위 − 전 종목", "h": h,
                             **{f"{n}_diff": g.loc[n, "diff"] for n, _, _ in pidx},
                             **{f"{n}_lo": g.loc[n, "lo"] for n, _, _ in pidx},
                             **{f"{n}_hi": g.loc[n, "hi"] for n, _, _ in pidx},
                             "pos_years": None, "pass": all(okp),
                             "fail": " · ".join(f"{n} 미달" for (n, _, _), o_ in zip(pidx, okp) if not o_)})
            for cname in CONDS:
                g = d2[(d2.univ == u) & (d2.h == h) & (d2.cond == cname) & (d2.regime == "전체")].set_index("period")
                yy = d2y[(d2y.univ == u) & (d2y.h == h) & (d2y.cond == cname)]
                pos_y = int((yy["diff"] > 0).sum())
                c_both = all(bool(g.loc[n, "n"] and g.loc[n, "diff"] > 0) for n, _, _ in pidx)
                c_ci = bool(g.loc[late, "n"] and g.loc[late, "lo"] > 0)
                c_y = pos_y >= 4
                fails = [nm for ok_, nm in ((c_both, "두 기간 양수"), (c_ci, "뒤 기간 구간"), (c_y, "연도 4/5")) if not ok_]
                verdicts.append({"univ": u, "kind": "조건", "cond": cname, "h": h,
                                 **{f"{n}_diff": g.loc[n, "diff"] for n, _, _ in pidx},
                                 **{f"{n}_lo": g.loc[n, "lo"] for n, _, _ in pidx},
                                 **{f"{n}_hi": g.loc[n, "hi"] for n, _, _ in pidx},
                                 "pos_years": pos_y, "pass": c_both and c_ci and c_y,
                                 "fail": " · ".join(fails)})
    return {"t1": t1, "t1d": t1d, "t2": t2, "t2y": t2y, "t3": t3, "verdict": verdicts, "info": info}


# ───────────────────────── 출력 ─────────────────────────
def f(v, s="+.2f"):
    return "-" if v is None or (isinstance(v, float) and np.isnan(v)) else format(v, s)


def report(res: dict, periods) -> None:
    t1, t1d, t2, t2y, t3, vd = (pd.DataFrame(res[k]) for k in ("t1", "t1d", "t2", "t2y", "t3", "verdict"))
    names = [p[0] for p in periods]
    for u in (PRIMARY_U, REF_U):
        print(f"\n════════ 범위: {u} ════════")
        print("[1] 분위별 첫 사건 (국면 전체) — 기간 h 묶음 | n 평균 가운데 오른% 하위10% −10%닿음%")
        for n_ in names:
            for h in A.HORIZONS:
                g = t1[(t1.univ == u) & (t1.period == n_) & (t1.h == h) & (t1.regime == "전체")]
                for r in g.itertuples():
                    if not r.n:
                        continue
                    print(f"{n_} {h:>2} {r.group:<5} | {r.n:>6} {f(r.mean)} {f(r.median)} {f(r.up, '.1f')} "
                          f"{f(r.p10)} {f(r.touch10, '.1f')}")
        print("[1] 국면별 평균 / 오른% / −10%닿음% (n) — 기간 h 묶음 | 상승 | 중립 | 하락")
        for n_ in names:
            for h in A.HORIZONS:
                g = t1[(t1.univ == u) & (t1.period == n_) & (t1.h == h)]
                for grp in g["group"].unique():
                    cells = []
                    for r_ in REGS[1:]:
                        q = g[(g["group"] == grp) & (g.regime == r_)]
                        q = q.iloc[0] if len(q) else None
                        cells.append("-" if q is None or not q["n"] else
                                     f"{f(q['mean'])} / {f(q['up'], '.1f')} / {f(q['touch10'], '.1f')} ({int(q['n'])})")
                    print(f"{n_} {h:>2} {grp:<5} | " + " | ".join(cells))
        print("[1] 1분위 − 전 종목 (같은 날) — 기간 h 국면 | n(사건일) 차이 [구간] 날짜가중 | 사건평균 전종목평균")
        for r in t1d[t1d.univ == u].itertuples():
            if not r.n:
                continue
            print(f"{r.period} {r.h:>2} {r.regime:<3} | {r.n:>6}({r.days}) {f(r.diff)} [{f(r.lo)},{f(r.hi)}] "
                  f"{f(r.day_weighted)} | {f(r.event_mean)} {f(r.bench_mean)}")
        print("[2] 조건 (낙폭 종목 안) — 조건 기간 h 국면 | n만족 n불만족 | 만족평균 같은날불만족평균 (불만족 첫사건평균) "
              "| 차이 [구간] 날짜가중")
        for r in t2[t2.univ == u].itertuples():
            if not r.n_sat:
                continue
            print(f"{r.cond} {r.period} {r.h:>2} {r.regime:<3} | {r.n_sat:>6} {r.n_unsat:>6} | {f(r.sat_mean)} "
                  f"{f(r.ctl_mean)} ({f(r.unsat_mean)}) | {f(getattr(r, 'diff', None))} "
                  f"[{f(getattr(r, 'lo', None))},{f(getattr(r, 'hi', None))}] {f(getattr(r, 'day_weighted', None))}")
        print("[2] 연도별 차이 (뒤 기간 1~5년차) — 조건 h | n 차이 …")
        for cname in CONDS:
            for h in A.HORIZONS:
                g = t2y[(t2y.univ == u) & (t2y.cond == cname) & (t2y.h == h)].sort_values("year")
                print(f"{cname} {h:>2} | " + " | ".join(f"{int(r.n):>5} {f(r.diff)}" for r in g.itertuples()))
        print("[판정]")
        g = vd[vd.univ == u]
        print(f"— 측정 {len(g)}칸 중 통과 {int(g['pass'].sum())}칸")
        for r in g.to_dict("records"):
            print(f"  {r['kind']} · {r['cond']} · {r['h']}일 | "
                  + " | ".join(f"{n_} {f(r[f'{n_}_diff'])} [{f(r[f'{n_}_lo'])},{f(r[f'{n_}_hi'])}]" for n_ in names)
                  + (f" | 양수 연도 {r['pos_years']}/5" if r["pos_years"] is not None else "")
                  + f" | {'통과' if r['pass'] else '미통과(' + r['fail'] + ')'}")
    print("\n[3] 손절 방식 (판정용 범위 · 낙폭 종목 첫 사건) — 기간 h 방식 | n 평균 가운데 오른% 최대손실 손절% (손절폭 가운데)")
    for r in t3.to_dict("records"):
        if not r.get("n"):
            continue
        print(f"{r['period']} {r['h']:>2} {r['variant']:<12} | {r['n']:>6} {f(r['mean'])} {f(r['median'])} "
              f"{f(r['up'], '.1f')} {f(r.get('worst'))} {f(r.get('stopped'), '.1f')} {f(r.get('stop_width_median'), '.1f')}")


# ───────────────────────── 구현 검사 (성적을 보지 않는다) ─────────────────────────
def synth(seed=7, T=820, N=320, drift=0.004):
    rng = np.random.default_rng(seed)
    cal = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2018-01-02", periods=T)]
    C = np.empty((T, N))
    C[0] = rng.uniform(3000, 80000, N)
    ret = rng.normal(0, 0.025, (T, N))
    for t in range(1, T):
        r = ret[t]
        if t - 1 >= 60:
            p = C[t - 1] / C[t - 61] - 1
            r = r + drift * (p <= np.quantile(p, 0.1))
        C[t] = C[t - 1] * (1 + r)
    O = np.vstack([C[:1], C[:-1]]) * (1 + rng.normal(0, 0.005, (T, N)))
    H = np.maximum(O, C) * (1 + np.abs(rng.normal(0, 0.01, (T, N))))
    L = np.minimum(O, C) * (1 - np.abs(rng.normal(0, 0.01, (T, N))))
    V = rng.lognormal(11, 1, (T, N)) * rng.lognormal(0, 1, N)[None, :]
    for j in rng.choice(N, 25, replace=False):
        a = int(rng.integers(100, T - 50))
        b = a + int(rng.integers(1, 15))
        for M in (O, H, L, C, V):
            M[a:b, j] = np.nan
    for j in rng.choice(N, 10, replace=False):
        a = int(rng.integers(400, T - 30))
        for M in (O, H, L, C, V):
            M[a:, j] = np.nan
    shares = rng.lognormal(16.5, 1.2, N)
    lab = list(rng.choice(["상승", "중립", "하락"], T))
    return cal, O, H, L, C, V, shares, lab


def selftest() -> int:
    nan = np.nan
    # 첫 사건만: 0 뒤 20일(1~20) 제외 → 21 은 센다
    m = np.zeros((60, 2), dtype=bool)
    m[[0, 5, 20, 21, 22, 45], 0] = True
    m[[3, 30], 1] = True
    k = dedup(m, 0)
    assert list(np.flatnonzero(k[:, 0])) == [0, 21, 45] and list(np.flatnonzero(k[:, 1])) == [3, 30]
    assert list(np.flatnonzero(dedup(m, 4)[:, 0])) == [5, 45]
    # 조건 A·B·C · ATR · 동전주
    T = 300
    c = np.full(T, 1000.0)
    c[-6:] = [900, 900, 900, 900, 900, 1001]                 # 5봉 전 900 < 1001, 20봉 평균 < 1001
    h_, l_, v = c + 10, c - 10, np.full(T, 100.0)
    v[-5:] = 200.0                                            # 5봉 평균 200 = 60봉 평균 100 × 2
    h_[100] = 2002.0                                          # 직전 250봉 최고 2002 → 1001 × 2 = 2002 (경계 = 만족)
    M = [x.reshape(-1, 1).copy() for x in (c, h_, l_, c, v)]
    F, own, pos = own_features(*M)
    assert F["A"][-1, 0] and F["A_def"][-1, 0] and not F["A"][-2, 0]
    assert F["B"][-1, 0] and not F["B"][-6, 0]
    assert F["C"][-1, 0] and F["C_def"][-1, 0] and not F["C_def"][249, 0] and F["C_def"][250, 0]
    M[1][100, 0] = 2003.0
    assert not own_features(*M)[0]["C"][-1, 0]
    v2 = v.copy()
    v2[-1] = 199.0
    M2 = [x.reshape(-1, 1).copy() for x in (c, h_, l_, c, v2)]
    assert not own_features(*M2)[0]["B"][-1, 0]
    assert F["nb"][251, 0] == 252 and pos[251, 0] == 251
    assert not F["penny"][:, 0].any()
    cp = np.full(40, 999.0).reshape(-1, 1)
    Fp = own_features(cp, cp, cp, cp, cp)[0]
    assert Fp["penny"][29, 0] and not Fp["penny"][28, 0]
    # ATR: 운영 exits.atr 와 같은 값
    from stocknews.exits import atr as ops_atr
    rng = np.random.default_rng(1)
    cc = 1000 + np.cumsum(rng.normal(0, 10, 60))
    hh, ll = cc + rng.uniform(1, 20, 60), cc - rng.uniform(1, 20, 60)
    Fa = own_features(*(x.reshape(-1, 1) for x in (cc, hh, ll, cc, np.ones(60))))[0]
    df = pd.DataFrame({"고가": hh, "저가": ll, "종가": cc})
    for i in (15, 30, 59):
        assert abs(Fa["atr"][i, 0] - ops_atr(df.iloc[:i + 1])) < 1e-9
    assert np.isnan(Fa["atr"][14, 0])
    # 거래정지 흔적: 120일 창에서 3일 이상 봉 없음
    cal = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2020-01-01", periods=200)]
    Ch = np.ones((200, 3))
    Ch[150:153, 0] = nan                                      # 3일 정지
    Ch[150:152, 1] = nan                                      # 2일 정지
    Ch[:120, 2] = nan                                         # 신규 상장(첫 거래일 전은 세지 않음)
    hf = halt_flag(Ch, cal)
    assert hf[153, 0] and hf[199, 0] and not hf[149, 0] and not hf[:, 1].any() and not hf[:, 2].any()
    Ch2 = np.ones((200, 1))
    Ch2[10:13, 0] = nan
    hf2 = halt_flag(Ch2, cal)
    assert hf2[13, 0] and hf2[95, 0] and not hf2[100, 0]      # 120일(달력) 지나면 풀린다
    # 상위 30% (동점 포함)
    S = np.array([[3.0, 3.0, 3.0, 3.0, 1.0, 1.0, 1.0, 1.0, 0.5, nan]])
    mem = np.ones_like(S, dtype=bool)
    sat, dfn = top_share(S, mem)
    assert list(sat[0]) == [True] * 4 + [False] * 6 and dfn[0, :9].all() and not dfn[0, 9]
    S2 = np.array([[5.0, 4.0, 3.0, 2.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0]])
    assert list(top_share(S2, np.ones_like(S2, dtype=bool))[0][0]) == [True] * 3 + [False] * 7
    # 손절: 편입가 100, 손절선 90
    o = np.array([100.0, 95.0, 85.0, 99.0])
    lo = np.array([96.0, 91.0, 80.0, 97.0])
    cl = np.array([97.0, 92.0, 88.0, 98.0])
    assert stop_exit(o, lo, cl, 90.0, "장중") == (85.0, True)          # 갭 하락 → 시가
    assert stop_exit(o, np.array([96.0, 90.0, 80.0, 97.0]), cl, 90.0, "장중") == (90.0, True)
    assert stop_exit(o, lo, cl, 90.0, "종가") == (99.0, True)          # 3일째 종가 88 → 다음 시가 99
    assert stop_exit(o[:2], lo[:2], cl[:2], 90.0, "종가") == (92.0, False)
    assert stop_exit(o[:2], lo[:2], cl[:2], 90.0, "장중") == (92.0, False)
    assert stop_exit(o[:1], np.array([89.0]), cl[:1], 90.0, "장중") == (90.0, True)   # 편입일 장중
    assert stop_exit(o, lo, np.array([97.0, 92.0, 95.0, 88.0]), 90.0, "종가") == (88.0, False)  # 청산일 종가는 그대로
    # D 점수: 운영 함수와 같은 값 (가짜 + 실제 가격 표본 · 수익률은 보지 않는다)
    from stocknews.cost_basis import estimate_cost_basis
    from stocknews.fibonacci import evaluate_fib
    from stocknews.liquidation import evaluate_liquidation

    def ops_points(o_, h2, l2, c2, v2_):
        d = pd.DataFrame({"시가": o_, "고가": h2, "저가": l2, "종가": c2, "거래량": v2_},
                         index=pd.bdate_range("2015-01-01", periods=len(c2)))
        fb = evaluate_fib(d, CFG.fib)
        dp = float(fb.breakdown["depth"]) if fb else 0.0
        try:
            p0, mth, conf = estimate_cost_basis(d, None, None, lookback=CFG.credit.lookback,
                                                credit_shift=CFG.credit.credit_shift)
            bd = float(evaluate_liquidation(d, p0, mth, conf, CFG.credit).breakdown["band"])
        except ValueError:
            bd = 0.0
        return dp, bd

    cal, O, H, L, C, V, shares, lab = synth()
    Fs, own_s, pos_s = own_features(O, H, L, C, V)
    rng = np.random.default_rng(3)
    n_chk = 0
    for _ in range(150):
        j = int(rng.integers(0, C.shape[1]))
        rows, o_, h2, l2, c2, v2_ = own_s[j]
        if len(rows) < 260:
            continue
        i = int(rng.integers(252, len(rows) + 1))
        a = max(0, i - 420)
        assert d_points(h2[a:i], l2[a:i], c2[a:i], v2_[a:i]) == ops_points(o_[a:i], h2[a:i], l2[a:i], c2[a:i], v2_[a:i])
        n_chk += 1
    n_real = 0
    if A.SRC.exists():
        with closing(sqlite3.connect(f"file:{A.SRC}?mode=ro", uri=True)) as con:
            tk = [r[0] for r in con.execute("SELECT ticker FROM meta WHERE rows >= 600 ORDER BY ticker")]
            combos = set()
            for t_ in rng.choice(tk, 60, replace=False):
                d = pd.read_sql_query("SELECT o, h, l, c, v FROM prices WHERE ticker=? ORDER BY d", con, params=(str(t_),))
                for i in rng.integers(252, len(d) + 1, 6):
                    a = max(0, int(i) - 420)
                    s = d.iloc[a:int(i)]
                    arr = [s[k].to_numpy(dtype=float) for k in ("o", "h", "l", "c", "v")]
                    mine = d_points(arr[1], arr[2], arr[3], arr[4])
                    assert mine == ops_points(*arr), (t_, int(i), mine, ops_points(*arr))
                    combos.add(mine)
                    n_real += 1
    # 가짜 데이터 전체 예행 (하위 10% 종목에 하루 +0.4% 를 심어 둠 → 1분위 차이가 양수로 나와야 한다)
    brk = np.zeros(C.shape, dtype=bool)
    P = prepare(cal, O, H, L, C, V, shares, brk)
    periods = (("앞 기간", cal[320], cal[520]), ("뒤 기간", cal[520], "9999-12-31"))
    ys = tuple(cal[i] for i in (520, 575, 630, 685, 740))
    res = measure(cal, O, H, L, C, V, lab, P, periods, ys, np.random.default_rng(A.SEED))
    assert res["info"]["stop_baseline_mismatch"] == 0
    d1 = pd.DataFrame(res["t1d"])
    g = d1[(d1.univ == REF_U) & (d1.h == 20) & (d1.regime == "전체")].set_index("period")
    assert g.loc["뒤 기간", "diff"] > 1.0 and g.loc["뒤 기간", "lo"] > 0, g
    t1 = pd.DataFrame(res["t1"])
    q = t1[(t1.univ == REF_U) & (t1.regime == "전체") & (t1.period == "뒤 기간") & (t1.h == 20)]
    assert len(q) == 11 and (q["n"] > 0).all()
    # 손절 없음 = 1분위 표와 같은 표본·평균
    t3 = pd.DataFrame(res["t3"])
    for pn in ("앞 기간", "뒤 기간"):
        for h in A.HORIZONS:
            a = t3[(t3.period == pn) & (t3.h == h) & (t3.variant == "없음")].iloc[0]
            b = t1[(t1.univ == PRIMARY_U) & (t1.period == pn) & (t1.h == h) & (t1.group == "1분위")
                   & (t1.regime == "전체")].iloc[0]
            assert a["n"] == b["n"] and abs(a["mean"] - b["mean"]) < 1e-9
            s10 = t3[(t3.period == pn) & (t3.h == h) & (t3.variant == "−10%·장중")].iloc[0]
            assert abs(s10["stopped"] - b["touch10"]) < 1e-9          # 장중 −10% 손절 비율 = −10% 닿은 비율
            assert s10["worst"] <= -11.0 + 1e-9 or s10["stopped"] == 0
    for v_ in res["info"]["cond_share"].values():
        assert v_["share"] is None or 0.0 <= v_["share"] <= 1.0
    assert len([v_ for v_ in res["verdict"] if v_["univ"] == PRIMARY_U]) == 10
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        report(res, periods)
    print(f"구현 검사 통과 (첫 사건만 · 조건 A/B/C · ATR · 거래정지·동전주 · 상위 30% · 손절 경로 · "
          f"D 점수 = 운영 식 {n_chk}+{n_real}건 일치(실제 표본에서 나온 조합 {len(combos) if n_real else 0}가지) · "
          f"가짜 데이터 전체 예행)")
    return 0


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    px, meta, kospi, cal = load()
    px, tick, M = mats(px, cal)
    O, H, L, C, V = M["o"], M["h"], M["l"], M["c"], M["v"]
    T, N = C.shape
    lab, _ = A.regimes(C, cal, kospi)
    brk = A.break_days(px, T, N)[A.PRIMARY]
    sh = CF.shares_map(meta)
    shares = np.array([sh.get(t, np.nan) for t in tick])
    P = prepare(cal, O, H, L, C, V, shares, brk)
    res = measure(cal, O, H, L, C, V, lab, P, PERIODS, YEAR_STARTS, np.random.default_rng(A.SEED))
    for name in ("t1", "t1d", "t2", "t2y", "t3", "verdict"):
        pd.DataFrame(res[name]).to_csv(OUT / f"{name}.csv", index=False)
    st = meta.set_index("ticker")["status"]
    info = {**res["info"], "calendar": [cal[0], cal[-1]], "tickers": N,
            "delisted_tickers": int((st.reindex(tick) == "delisted").sum()),
            "shares_known": int(np.isfinite(shares).sum()), "excluded_stock_days": P["excl"],
            "periods": [list(p) for p in PERIODS], "year_blocks": list(YEAR_STARTS), "cost": COST}
    (OUT / "summary.json").write_text(json.dumps(info, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False, indent=1, default=float))
    report(res, PERIODS)
    return 0


if __name__ == "__main__":
    raise SystemExit(selftest() if "--selftest" in sys.argv else main())
