# -*- coding: utf-8 -*-
"""[연구 전용] "급등 후 되돌림" 신호 확인 조사 — 2026-11-20 고정 조건. **한 번만 측정한다.**

대상  returned.py 의 "돌아온 진입"과 그 구간의 "이탈" (주봉·월봉).
기간  뒤 기간(사건일 2021-11-22 ~ 2026-11-19)만 잰다.
칸    기준(주봉·월봉) × 사건(진입·이탈) × 보유(20·60거래일) = 8칸.
      세는 법은 **첫 사건만**(같은 종목·같은 기준·같은 종류에서 보유 기간이 겹치면
      뒤 사건을 뺀다)으로 판정한다. '전부'는 참고로 파일에만 남긴다.

측정 규약 — 측정 전에 고정 (결과를 보고 바꾸지 않는다)
[공통] 다음 시장 거래일 시가 편입 · 편입일을 1일째로 센 h번째 거래일 종가 청산 ·
       청산일 정지면 그 뒤 첫 거래 종가(없으면 마지막 거래 종가) · 정지 뒤 급등(+30.6%
       초과) 불연속을 지나는 수익률 제외 · 기본 왕복 비용 0.5%p.
[1] 국면(사건일의 확정 국면)별 순수익률 평균 · 가운데 · 오른 비율 · 하위 10% 값 ·
    최대 낙폭의 가운데 값 · −10% 닿은 비율.
      최대 낙폭 = 운영 추적(paper._mdd)과 같은 정의: 편입가를 첫 고점으로 두고 편입일~
                  청산일 **종가** 경로의 고점 대비 최대 하락(%).
      −10% 닿음 = 편입일~청산일 사이 **저가**가 편입가 × 0.90 이하인 날이 있음.
[2] 대조군 A(판정용): 같은 날, 직전 60거래일 수익률(종가_t ÷ 60거래일 전의 마지막 거래
      종가 − 1)이 같은 10분위인 종목 중 **그날 네 종류 사건 어느 것도 없는** 종목의
      같은 규약 순수익률 평균. 10분위는 그날 값이 있는 연구 범위 전 종목 단면으로 나눈다.
    대조군 B: 같은 방식으로 같은 날 같은 시가총액 3분위의 비사건 종목.
    A 의 차이를 사건 종목의 시가총액 3분위별로도 본다.
      시가총액 = 그날 수정주가 종가 × 최근 상장주식수(상장: KRX 현재값, 상장폐지: 폐지
                 당시 값). 과거 주식 수가 아니라서 증자·감자 이력이 있으면 어긋난다(근사).
    차이 = 사건 − 대조군. 95% 구간은 사건일 단위 부트스트랩 5,000회(시드 고정).
[3] 거래대금 필터: 사건일 기준 그 종목의 최근 20거래(자기 봉) 평균 거래대금(수정주가
      종가 × 거래량)이 그날 단면 하위 30% 이면 뺀다. 20봉 미만도 뺀다. 사건·전 종목
      평균·대조군 전부 남은 종목으로 다시 계산한다(10분위도 남은 종목 안에서).
    비용: 사건 쪽 왕복 비용만 0.5 / 1.0 / 1.5 %p 로 바꾼다. 전 종목 평균은 지금까지의
      표와 같이 0.5%p 차감 그대로 둔다 → 0.5 에서 지난번 차이와 같고, 비용이 0.5%p
      늘 때마다 차이가 0.5%p 준다. (엄격한 읽기 = 전 종목 쪽은 비용 0 — 도 같이 적는다.)
[4] 연도 = 기간 시작일부터 12개월씩 5개 구간(1년차 2021-11-22~ … 5년차 2025-11-22~).
    연도별 대조군 A 차이와 전 종목 대비 차이. 사건일 단위 동일 가중 평균 = 날짜별 평균
    차이를 다시 평균.

판정 (칸마다)
  ① [2] 대조군 A 대비 차이 > 0 이고 95% 구간이 0 을 포함하지 않는다
  ② [3] 거래대금 필터 + 사건 비용 1.0%p 에서 전 종목 대비 차이 > 0
  ③ [4] 5개 연도 중 4개 이상에서 대조군 A 대비 차이가 양수
  셋 다면 "통과", 아니면 "미통과(걸린 조건)".

사용:  confirm.py --selftest   (구현 검사만 · 성적을 보지 않는다)
       confirm.py              (측정 1회)
"""
from __future__ import annotations

import json
import sqlite3
import sys
import warnings
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze as A  # noqa: E402
import returned as RT  # noqa: E402
import zones as Z  # noqa: E402

OUT = A.OUT / "confirm"
SHARES = A.SRC.parent / "shares_20261120.csv"
P_START = "2021-11-20"
YEAR_STARTS = ("2021-11-22", "2022-11-22", "2023-11-22", "2024-11-22", "2025-11-22")
PRIOR = 60
N_DEC = 10
N_CAP = 3
LIQ_WIN = 20
LIQ_CUT = 0.30
COSTS = (0.5, 1.0, 1.5)
BASE_COST = A.COST
STOP = -10.0
KINDS = [(b, ty) for b in Z.BASES for ty in A.TYPES]


# ───────────────────────── 재료 ─────────────────────────
def load_full():
    with closing(sqlite3.connect(f"file:{A.SRC}?mode=ro", uri=True)) as con:
        px = pd.read_sql_query("SELECT ticker, d, o, l, c, v FROM prices ORDER BY ticker, d", con)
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
    for k in ("o", "l", "c", "v"):
        m = np.full((T, N), np.nan)
        m[px["i"].values, px["j"].values] = px[k].values
        M[k] = m
    return px, tick, M


def shares_map(meta: pd.DataFrame) -> dict[str, float]:
    """종목별 최근 상장주식수. 한 번 받아 파일로 남긴다(재현용)."""
    if SHARES.exists():
        s = pd.read_csv(SHARES, dtype={"ticker": str})
        return dict(zip(s["ticker"], s["shares"]))
    import FinanceDataReader as fdr
    k = fdr.StockListing("KRX")
    out = {str(c): float(n) for c, n in zip(k["Code"], k["Stocks"]) if n and n == n}
    de = pd.read_csv(A.SRC.parent / "delisting_since_2021-11.csv", dtype={"Symbol": str})
    de = de[de["SecuGroup"] == "주권"].sort_values("DelistingDate")
    for c, n in zip(de["Symbol"], de["ListingShares"]):
        if c not in out and n and n == n:
            out[c] = float(n)
    want = set(meta["ticker"])
    out = {t: n for t, n in out.items() if t in want and n > 0}
    pd.DataFrame({"ticker": list(out), "shares": list(out.values())}).to_csv(SHARES, index=False)
    return out


def prior_return(C: np.ndarray, n: int = PRIOR) -> np.ndarray:
    """P[t, j] = 종가_t ÷ (t−n 이전 마지막 거래 종가) − 1. 그날 거래가 없으면 NaN."""
    T = C.shape[0]
    Cf = pd.DataFrame(C).ffill().to_numpy()
    P = np.full(C.shape, np.nan)
    P[n:] = C[n:] / Cf[:T - n] - 1.0
    return P


def row_bins(X: np.ndarray, k: int, mask: np.ndarray | None = None) -> np.ndarray:
    """날짜별 단면 k분위(0 = 가장 낮음). 값이 없거나 mask 가 거짓이면 -1."""
    out = np.full(X.shape, -1, dtype=np.int8)
    for t in range(X.shape[0]):
        ok = ~np.isnan(X[t])
        if mask is not None:
            ok &= mask[t]
        n = int(ok.sum())
        if n < k:
            continue
        x = X[t, ok]
        r = pd.Series(x).rank(method="first").to_numpy()          # 1..n
        out[t, ok] = np.minimum(((r - 1) * k // n).astype(np.int8), k - 1)
    return out


def liquid_mask(C: np.ndarray, V: np.ndarray) -> np.ndarray:
    """liquid[t, j] = 그날 거래됐고, 최근 20거래 평균 거래대금이 그날 단면 하위 30% 가 아님."""
    T, N = C.shape
    avg = np.full((T, N), np.nan)
    amt = C * V
    for j in range(N):
        m = ~np.isnan(amt[:, j])
        v = amt[m, j]
        if len(v) < LIQ_WIN:
            continue
        cs = np.cumsum(v)
        w = (cs[LIQ_WIN - 1:] - np.r_[0.0, cs[:-LIQ_WIN]]) / LIQ_WIN
        avg[np.flatnonzero(m)[LIQ_WIN - 1:], j] = w
    out = np.zeros((T, N), dtype=bool)
    for t in range(T):
        ok = ~np.isnan(avg[t])
        n = int(ok.sum())
        if n == 0:
            continue
        r = pd.Series(avg[t, ok]).rank(method="first").to_numpy()   # 1..n
        out[t, ok] = r > np.floor(n * LIQ_CUT)                      # 하위 30% 를 뺀 나머지
    return out


def group_mean(R: np.ndarray, grp: np.ndarray, k: int, excl: np.ndarray,
               t0: int) -> np.ndarray:
    """G[t, g] = 그날 그 묶음에서 excl 이 아닌 종목의 R 평균. 없으면 NaN."""
    T = R.shape[0]
    G = np.full((T, k), np.nan)
    for t in range(t0, T):
        ok = (~np.isnan(R[t])) & (grp[t] >= 0) & (~excl[t])
        if not ok.any():
            continue
        g = grp[t, ok].astype(int)
        s = np.bincount(g, weights=R[t, ok], minlength=k)
        n = np.bincount(g, minlength=k)
        with np.errstate(invalid="ignore", divide="ignore"):
            G[t] = np.where(n > 0, s / n, np.nan)
    return G


def path_stats(C: np.ndarray, L: np.ndarray, t: int, j: int, h: int, entry: float
               ) -> tuple[float, bool]:
    """(최대 낙폭 %, −10% 닿음). 편입일 t+1 ~ 청산일 t+h."""
    c = C[t + 1:t + h + 1, j]
    c = c[np.isfinite(c) & (c > 0)]
    lo = L[t + 1:t + h + 1, j]
    lo = lo[np.isfinite(lo) & (lo > 0)]
    if not len(c):
        return float("nan"), False
    path = np.concatenate([[entry], c])
    peak = np.maximum.accumulate(path)
    mdd = float((path / peak - 1.0).min() * 100.0)
    touch = bool(len(lo) and (lo.min() * 100.0 <= entry * (100.0 + STOP)))
    return mdd, touch


def year_block(d: str) -> int:
    return sum(1 for s in YEAR_STARTS if d >= s)          # 1..5


# ───────────────────────── 구현 검사 (성적을 보지 않는다) ─────────────────────────
def selftest() -> int:
    nan = np.nan
    # 직전 수익률: 정지일은 그 전 마지막 거래 종가를 쓴다
    C = np.array([[100.0], [nan], [110.0], [121.0]])
    P = prior_return(C, 2)
    assert np.isnan(P[0, 0]) and np.isnan(P[1, 0]) and abs(P[2, 0] - 0.10) < 1e-12
    assert abs(P[3, 0] - 0.21) < 1e-12                    # t=3: 121 ÷ (t=1 이전 마지막 = 100)
    # 분위: 10개 값 → 0..9, mask 밖은 -1
    X = np.array([[5.0, 1.0, 9.0, 3.0, 7.0, 2.0, 8.0, 4.0, 6.0, 10.0, nan]])
    b = row_bins(X, 10)
    assert list(b[0]) == [4, 0, 8, 2, 6, 1, 7, 3, 5, 9, -1], list(b[0])
    assert list(row_bins(X, 3)[0][:10]) == [1, 0, 2, 0, 1, 0, 2, 0, 1, 2]   # 10개를 3분위로: 4·3·3
    m = np.ones_like(X, dtype=bool)
    m[0, 9] = False
    assert row_bins(X, 3, m)[0, 9] == -1
    # 묶음 평균: 사건 종목은 대조군에서 빠진다
    R = np.array([[1.0, 2.0, 3.0, 10.0, nan]])
    g = np.array([[0, 0, 1, 1, 1]], dtype=np.int8)
    ex = np.array([[False, True, False, False, False]])
    G = group_mean(R, g, 2, ex, 0)
    assert G[0, 0] == 1.0 and G[0, 1] == 6.5
    # 거래대금 하위 30%: 10종목 중 3종목이 빠진다, 20봉 미만도 빠진다
    T, N = 25, 11
    Cc = np.ones((T, N))
    Vv = np.tile(np.arange(1, N + 1, dtype=float), (T, 1))
    Vv[:10, 10] = nan
    Cc[:10, 10] = nan                                     # 11번째 종목은 15봉뿐
    lm = liquid_mask(Cc, Vv)
    assert not lm[18].any()                               # 19봉째까지는 전부 값 없음
    assert list(lm[24]) == [False] * 3 + [True] * 7 + [False], list(lm[24])
    # 경로: 편입가 100, 종가 105→95→99, 저가 최저 89.9 → 낙폭 −9.52%, −10% 닿음
    Cp = np.array([[nan], [105.0], [95.0], [99.0]])
    Lp = np.array([[nan], [101.0], [89.9], [96.0]])
    mdd, touch = path_stats(Cp, Lp, 0, 0, 3, 100.0)
    assert abs(mdd - (95.0 / 105.0 - 1) * 100) < 1e-9 and touch is True
    Lp[2, 0] = 90.0
    assert path_stats(Cp, Lp, 0, 0, 3, 100.0)[1] is True          # 정확히 −10% 는 닿음
    Lp[2, 0] = 90.01
    assert path_stats(Cp, Lp, 0, 0, 3, 100.0)[1] is False
    assert abs(path_stats(np.array([[nan], [90.0], [80.0]]), Lp[:3], 0, 0, 2, 100.0)[0] + 20.0) < 1e-9
    # 연도 구간
    assert [year_block(d) for d in ("2021-11-22", "2022-11-21", "2022-11-22", "2025-11-21",
                                    "2025-11-24", "2026-11-19")] == [1, 1, 2, 4, 5, 5]
    print("구현 검사 통과 (직전 수익률 · 분위 · 대조군 평균 · 거래대금 필터 · 경로 · 연도)")
    return 0


# ───────────────────────── 측정 (1회) ─────────────────────────
def summarize(x: np.ndarray, t: np.ndarray, rng) -> dict:
    ok = ~np.isnan(x)
    x, t = x[ok], t[ok]
    if not len(x):
        return {"n": 0}
    lo, hi = A.boot_ci(x, t, rng) if len(x) >= 2 else (np.nan, np.nan)
    day = pd.Series(x).groupby(t).mean()
    return {"n": int(len(x)), "days": int(len(day)), "diff": float(x.mean()),
            "lo": lo, "hi": hi, "day_weighted": float(day.mean())}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    px, meta, kospi, cal = load_full()
    px, tick, M = mats(px, cal)
    O, C, L, V = M["o"], M["c"], M["l"], M["v"]
    T, N = C.shape
    col = {t: j for j, t in enumerate(tick)}
    w0 = next(i for i, d in enumerate(cal) if d >= P_START)
    lab, _ = A.regimes(C, cal, kospi)
    brk = A.break_days(px, T, N)
    R, _ = A.forward_returns(O, C, brk[A.PRIMARY])          # 순수익률(비용 0.5 차감)
    zs, zstat = RT.returned_zones(px, tick, cal)

    # 사건 표 (뒤 기간)
    rows = []
    EVT = np.zeros((T, N), dtype=bool)
    for zi, z in enumerate(zs):
        for typ, t in (("entry", z.entry_i), ("exit", z.exit_i)):
            if t < 0:
                continue
            EVT[t, col[z.ticker]] = True
            if t >= w0:
                rows.append({"zone": zi, "ticker": z.ticker, "j": col[z.ticker], "base": z.base,
                             "type": typ, "t": t, "d": cal[t], "regime": lab[t] or "국면 없음",
                             "year": year_block(cal[t])})
    ev = pd.DataFrame(rows)

    shares = shares_map(meta)
    sh = np.array([shares.get(t, np.nan) for t in tick])
    CAP = C * sh[None, :]
    P60 = prior_return(C)
    LIQ = liquid_mask(C, V)

    def controls(univ: np.ndarray | None):
        dec = row_bins(P60, N_DEC, univ)
        cap = row_bins(CAP, N_CAP, univ)
        out = {}
        for h in A.HORIZONS:
            Rh = R[h] if univ is None else np.where(univ, R[h], np.nan)
            with np.errstate(all="ignore"):
                allm = np.nanmean(Rh, axis=1)
            out[h] = {"R": Rh, "all": allm, "dec": group_mean(Rh, dec, N_DEC, EVT, w0),
                      "cap": group_mean(Rh, cap, N_CAP, EVT, w0)}
        return dec, cap, out

    dec0, cap0, ctl0 = controls(None)
    decL, capL, ctlL = controls(LIQ)

    def attach(e: pd.DataFrame, dec, cap, ctl, sfx: str) -> pd.DataFrame:
        e = e.copy()
        tt, jj = e["t"].to_numpy(), e["j"].to_numpy()
        e[f"dec{sfx}"] = dec[tt, jj]
        e[f"cap{sfx}"] = cap[tt, jj]
        for h in A.HORIZONS:
            e[f"net{h}{sfx}"] = ctl[h]["R"][tt, jj]
            e[f"all{h}{sfx}"] = ctl[h]["all"][tt]
            d_, c_ = e[f"dec{sfx}"].to_numpy(), e[f"cap{sfx}"].to_numpy()
            e[f"cdec{h}{sfx}"] = np.where(d_ >= 0, ctl[h]["dec"][tt, np.maximum(d_, 0)], np.nan)
            e[f"ccap{h}{sfx}"] = np.where(c_ >= 0, ctl[h]["cap"][tt, np.maximum(c_, 0)], np.nan)
        return e

    ev = attach(ev, dec0, cap0, ctl0, "")
    ev["liquid"] = LIQ[ev["t"].to_numpy(), ev["j"].to_numpy()]
    ev = attach(ev, decL, capL, ctlL, "_L")
    for h in A.HORIZONS:
        md, tc = [], []
        for t, j, net in zip(ev["t"], ev["j"], ev[f"net{h}"]):
            if np.isnan(net):
                md.append(np.nan)
                tc.append(np.nan)
                continue
            m_, c_ = path_stats(C, L, int(t), int(j), h, float(O[t + 1, j]))
            md.append(m_)
            tc.append(float(c_))
        ev[f"mdd{h}"], ev[f"touch{h}"] = md, tc
    ev.to_csv(OUT / "events.csv", index=False)

    rng = np.random.default_rng(A.SEED)
    t1, t2, t3, t4, verdicts = [], [], [], [], []
    for cnt_name in ("첫 사건만", "전부"):
        for base, typ in KINDS:
            for h in A.HORIZONS:
                g = ev[(ev["base"] == base) & (ev["type"] == typ)]
                keep = A.first_only(g, h) if cnt_name == "첫 사건만" else pd.Series(True, index=g.index)
                e = g[keep]
                tag = {"count": cnt_name, "base": Z.BASE_LABEL[base], "type": A.TYPE_LABEL[typ], "h": h}
                x = e[f"net{h}"].to_numpy(dtype=float)
                # [1] 국면별 실제 손익
                for reg in ("전체", "상승", "중립", "하락"):
                    s = e if reg == "전체" else e[e["regime"] == reg]
                    v = s[f"net{h}"].dropna().to_numpy()
                    if not len(v):
                        t1.append({**tag, "regime": reg, "n": 0})
                        continue
                    ok = s[f"net{h}"].notna()
                    t1.append({**tag, "regime": reg, "n": int(len(v)), "mean": float(v.mean()),
                               "median": float(np.median(v)), "up": float((v > 0).mean() * 100),
                               "p10": float(np.percentile(v, 10)),
                               "mdd_median": float(np.nanmedian(s.loc[ok, f"mdd{h}"])),
                               "touch10": float(np.nanmean(s.loc[ok, f"touch{h}"]) * 100)})
                # [2] 대조군
                tt = e["t"].to_numpy()
                dA = (e[f"net{h}"] - e[f"cdec{h}"]).to_numpy(dtype=float)
                dB = (e[f"net{h}"] - e[f"ccap{h}"]).to_numpy(dtype=float)
                dAll = (e[f"net{h}"] - e[f"all{h}"]).to_numpy(dtype=float)
                sA, sB, sAll = summarize(dA, tt, rng), summarize(dB, tt, rng), summarize(dAll, tt, rng)
                okA = ~np.isnan(dA)
                t2.append({**tag, "split": "전체", "vs": "직전 60일 수익률 같은 10분위", **sA,
                           "event_mean": float(np.nanmean(x[okA])) if okA.any() else None,
                           "control_mean": float(np.nanmean(e[f"cdec{h}"].to_numpy()[okA])) if okA.any() else None,
                           "prior60_median": float(np.nanmedian(
                               P60[tt[okA], e["j"].to_numpy()[okA]]) * 100) if okA.any() else None})
                t2.append({**tag, "split": "전체", "vs": "시가총액 같은 3분위", **sB})
                t2.append({**tag, "split": "전체", "vs": "전 종목", **sAll})
                for k, nm in enumerate(("소형", "중형", "대형")):
                    mk = (e["cap"].to_numpy() == k)
                    t2.append({**tag, "split": f"시총 {nm}", "vs": "직전 60일 수익률 같은 10분위",
                               **summarize(dA[mk], tt[mk], rng)})
                # [3] 거래대금 필터 + 비용
                gl = g[g["liquid"]]
                keepL = A.first_only(gl, h) if cnt_name == "첫 사건만" else pd.Series(True, index=gl.index)
                el = gl[keepL]
                tl = el["t"].to_numpy()
                xl = el[f"net{h}_L"].to_numpy(dtype=float)
                dAllL = xl - el[f"all{h}_L"].to_numpy(dtype=float)
                dAL = xl - el[f"cdec{h}_L"].to_numpy(dtype=float)
                sAllL, sAL = summarize(dAllL, tl, rng), summarize(dAL, tl, rng)
                vl = xl[~np.isnan(xl)]
                row3 = {**tag, "n_before": int((~np.isnan(x)).sum()), "n_after": int(len(vl)),
                        "mean": float(vl.mean()) if len(vl) else None,
                        "median": float(np.median(vl)) if len(vl) else None,
                        "up": float((vl > 0).mean() * 100) if len(vl) else None,
                        "all_diff": sAllL.get("diff"), "all_lo": sAllL.get("lo"), "all_hi": sAllL.get("hi"),
                        "ctl_diff": sAL.get("diff"), "ctl_lo": sAL.get("lo"), "ctl_hi": sAL.get("hi")}
                for c in COSTS:
                    extra = c - BASE_COST
                    row3[f"all_diff_cost{c}"] = None if sAllL.get("diff") is None else sAllL["diff"] - extra
                    row3[f"all_diff_cost{c}_nofilter"] = None if sAll.get("diff") is None else sAll["diff"] - extra
                    # 엄격한 읽기: 전 종목 쪽은 비용 0 → 사건 쪽만 c 를 낸다
                    row3[f"strict_cost{c}"] = None if sAllL.get("diff") is None else sAllL["diff"] - c
                t3.append(row3)
                # [4] 연도별
                yrs = e["year"].to_numpy()
                ysign = []
                for y in range(1, 6):
                    my = yrs == y
                    a_, b_ = summarize(dA[my], tt[my], rng), summarize(dAll[my], tt[my], rng)
                    t4.append({**tag, "year": y, "n": a_.get("n", 0), "ctl_diff": a_.get("diff"),
                               "ctl_lo": a_.get("lo"), "ctl_hi": a_.get("hi"),
                               "ctl_day_weighted": a_.get("day_weighted"),
                               "all_diff": b_.get("diff"), "all_day_weighted": b_.get("day_weighted")})
                    ysign.append(None if not a_.get("n") else (a_["diff"] > 0))
                pos_years = sum(1 for s_ in ysign if s_ is True)
                c1 = bool(sA.get("n") and sA["diff"] > 0 and sA["lo"] > 0)
                c2 = bool(row3["all_diff_cost1.0"] is not None and row3["all_diff_cost1.0"] > 0)
                c3 = bool(pos_years >= 4)
                fails = [nm for ok_, nm in ((c1, "① 대조군 대비"), (c2, "② 거래대금 필터+비용 1.0%"),
                                             (c3, "③ 연도 일관성")) if not ok_]
                verdicts.append({**tag, "c1": c1, "c2": c2, "c3": c3, "pos_years": pos_years,
                                 "ctl_diff": sA.get("diff"), "ctl_lo": sA.get("lo"), "ctl_hi": sA.get("hi"),
                                 "ctl_day_weighted": sA.get("day_weighted"),
                                 "filter_cost1_all_diff": row3["all_diff_cost1.0"],
                                 "strict_cost1": row3["strict_cost1.0"],
                                 "verdict": "통과" if not fails else "미통과(" + " · ".join(fails) + ")"})
    for name, rows_ in (("t1_pnl", t1), ("t2_control", t2), ("t3_tradable", t3), ("t4_years", t4),
                        ("verdict", verdicts)):
        pd.DataFrame(rows_).to_csv(OUT / f"{name}.csv", index=False)

    info = {"period": [cal[w0], cal[-1]], "events": int(len(ev)),
            "by_kind": {f"{Z.BASE_LABEL[b]}·{A.TYPE_LABEL[ty]}": int(((ev.base == b) & (ev.type == ty)).sum())
                        for b, ty in KINDS},
            "liquid_share_of_events": float(ev["liquid"].mean()),
            "cap_known_share": float((ev["cap"] >= 0).mean()),
            "dec_known_share": float((ev["dec"] >= 0).mean()),
            "event_decile_dist": {int(k): float(v) for k, v in ev.loc[ev["dec"] >= 0, "dec"]
                                  .value_counts(normalize=True).sort_index().round(3).items()},
            "event_cap_dist": {int(k): float(v) for k, v in ev.loc[ev["cap"] >= 0, "cap"]
                               .value_counts(normalize=True).sort_index().round(3).items()},
            "shares_known": int(np.isfinite(sh).sum()), "tickers": N,
            "year_blocks": list(YEAR_STARTS)}
    (OUT / "summary.json").write_text(json.dumps(info, ensure_ascii=False, indent=1, default=float),
                                      encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False, indent=1, default=float))

    def f(v, s="+.2f"):
        return "-" if v is None or (isinstance(v, float) and np.isnan(v)) else format(v, s)
    P = lambda rows_: [r for r in rows_ if r["count"] == "첫 사건만"]       # noqa: E731
    print("\n[1] 실제 손익 (첫 사건만) — 기준 사건 h 국면 | n 평균 가운데 오른% 하위10% 낙폭가운데 −10%닿음%")
    for r in P(t1):
        if not r["n"]:
            continue
        print(f"{r['base']} {r['type']} {r['h']:>2} {r['regime']:<3} | {r['n']:>5} {f(r['mean'])} {f(r['median'])} "
              f"{f(r['up'], '.1f')} {f(r['p10'])} {f(r['mdd_median'])} {f(r['touch10'], '.1f')}")
    print("\n[2] 대조군 (첫 사건만) — 기준 사건 h 나눔 대조 | n 차이 [구간] 날짜가중 | 사건평균 대조평균 직전60일가운데")
    for r in P(t2):
        if not r.get("n"):
            print(f"{r['base']} {r['type']} {r['h']:>2} {r['split']:<6} {r['vs']} | n=0")
            continue
        print(f"{r['base']} {r['type']} {r['h']:>2} {r['split']:<6} {r['vs']:<18} | {r['n']:>5} {f(r['diff'])} "
              f"[{f(r['lo'])},{f(r['hi'])}] {f(r['day_weighted'])} | {f(r.get('event_mean'))} "
              f"{f(r.get('control_mean'))} {f(r.get('prior60_median'))}")
    print("\n[3] 거래대금 필터 (첫 사건만) — 기준 사건 h | n 전→후 평균 가운데 오른% | 전종목 차이 [구간] | 대조군 차이 [구간] "
          "| 비용 0.5/1.0/1.5 차이(필터) | (필터 없음) | 엄격 0.5/1.0/1.5")
    for r in P(t3):
        print(f"{r['base']} {r['type']} {r['h']:>2} | {r['n_before']}→{r['n_after']} {f(r['mean'])} {f(r['median'])} "
              f"{f(r['up'], '.1f')} | {f(r['all_diff'])} [{f(r['all_lo'])},{f(r['all_hi'])}] | {f(r['ctl_diff'])} "
              f"[{f(r['ctl_lo'])},{f(r['ctl_hi'])}] | " + " / ".join(f(r[f'all_diff_cost{c}']) for c in COSTS)
              + " | " + " / ".join(f(r[f'all_diff_cost{c}_nofilter']) for c in COSTS)
              + " | " + " / ".join(f(r[f'strict_cost{c}']) for c in COSTS))
    print("\n[4] 연도별 (첫 사건만) — 기준 사건 h | 1~5년차: n 대조군차이(날짜가중) / 전종목차이")
    for base, typ in KINDS:
        for h in A.HORIZONS:
            rr = [r for r in P(t4) if r["base"] == Z.BASE_LABEL[base] and r["type"] == A.TYPE_LABEL[typ] and r["h"] == h]
            print(f"{Z.BASE_LABEL[base]} {A.TYPE_LABEL[typ]} {h:>2} | " + " | ".join(
                f"{r['n']:>4} {f(r['ctl_diff'])}({f(r['ctl_day_weighted'])})/{f(r['all_diff'])}" for r in rr))
    print("\n[판정]")
    for cnt_name in ("첫 사건만", "전부"):
        vv = [v for v in verdicts if v["count"] == cnt_name]
        print(f"— {cnt_name}: 통과 {sum(v['verdict'] == '통과' for v in vv)} / {len(vv)}")
        for v in vv:
            print(f"  {v['base']} {v['type']} {v['h']:>2} | ① {f(v['ctl_diff'])} [{f(v['ctl_lo'])},{f(v['ctl_hi'])}] "
                  f"{'O' if v['c1'] else 'X'} | ② {f(v['filter_cost1_all_diff'])} {'O' if v['c2'] else 'X'} "
                  f"(엄격 {f(v['strict_cost1'])}) | ③ 양수 {v['pos_years']}/5 {'O' if v['c3'] else 'X'} | {v['verdict']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(selftest() if "--selftest" in sys.argv else main())
