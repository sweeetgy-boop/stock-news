# -*- coding: utf-8 -*-
"""[연구 전용] "지지 구간" 규칙 — 2026-11-20 고정값.

운영 코드(점수·추천·발송)는 이 파일을 부르지 않는다. 입력은 종목 하나의
일별 수정주가(거래가 있었던 날만)와 시장 달력이다. DB 를 읽지 않는다.

규칙
----
기준 캔들 (월봉 · 주봉 각각, 완성된 캔들만)
    ① 양봉: 종가 > 시가
    ② 몸통(종가 − 시가)이 직전 12개 캔들 몸통(|종가 − 시가|) 평균의 2배 이상
    ③ 종가 > 직전 12개 캔들의 최고 종가
    직전 12개 = 그 종목에 실제로 있는 캔들 12개(거래가 없던 주·월은 캔들 없음).
구간   = 기준 캔들의 [시가, 종가]  (lo = 시가, hi = 종가)
알게 되는 날 = 그 주·월의 마지막 **시장** 거래일(종목이 그날 정지여도 같다)
진입   = 알게 된 날 뒤, 일별 종가가 lo ≤ 종가 < hi 로 처음 들어온 날 (구간당 1회)
이탈   = 알게 된 날 뒤, 일별 종가가 lo 아래로 처음 마감한 날. 그 구간은 종료.
         진입 없이 바로 이탈할 수 있다(갭 하락).
구간마다 따로 추적한다. 만료 기한은 없다.

미래 데이터 금지: 기준 캔들 판정은 그 캔들과 직전 12개만, 사건 판정은 그날
종가만 쓴다. `selfcheck_no_lookahead()` 가 '뒤를 잘라도 앞 결과가 같다'를 본다.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

LOOKBACK = 12            # 직전 캔들 수
BODY_MULT = 2.0          # 몸통 배수
BASES = ("W", "M")
BASE_LABEL = {"W": "주봉", "M": "월봉"}


@dataclass
class Zone:
    ticker: str
    base: str            # "W" / "M"
    lo: float
    hi: float
    first_i: int         # 기준 캔들 첫 거래일(그 종목)의 시장 달력 위치
    known_i: int         # 알게 되는 날(주·월 마지막 시장 거래일)의 달력 위치
    entry_i: int = -1    # 진입일 달력 위치 (-1 = 없음)
    exit_i: int = -1     # 이탈일 달력 위치 (-1 = 아직 살아 있음)
    body_ratio: float = float("nan")


def period_keys(cal_dates: np.ndarray, base: str) -> np.ndarray:
    """시장 달력 날짜(datetime64[D]) → 주·월 번호(정수, 단조 증가)."""
    d = cal_dates.astype("datetime64[D]")
    if base == "M":
        return d.astype("datetime64[M]").astype(np.int64)
    # 주: 월요일 시작. 1970-01-01 은 목요일 → +3 일 밀어 7 로 나눈다.
    return (d.astype(np.int64) + 3) // 7


def period_ends(pkey: np.ndarray, complete_last: bool = False) -> dict[int, int]:
    """{주·월 번호: 그 기간 마지막 시장 거래일의 달력 위치}. 완성된 기간만.

    달력의 마지막 기간은 끝났는지 알 수 없으므로 기본으로 뺀다.
    """
    last = {}
    for i, k in enumerate(pkey):
        last[int(k)] = i
    if not complete_last and len(pkey):
        last.pop(int(pkey[-1]), None)
    return last


def candles(idx: np.ndarray, o: np.ndarray, c: np.ndarray, pkey: np.ndarray):
    """종목의 거래일(달력 위치 idx)·시가·종가 → 기간별 캔들.

    반환: (기간 번호, 시가, 종가, 첫 거래일 달력 위치) 배열 4개.
    """
    if len(idx) == 0:
        e = np.array([], dtype=np.int64)
        return e, np.array([]), np.array([]), e
    k = pkey[idx]
    start = np.flatnonzero(np.r_[True, k[1:] != k[:-1]])
    end = np.r_[start[1:] - 1, len(k) - 1]
    return k[start], o[start], c[end], idx[start]


def base_candles(co: np.ndarray, cc: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """기준 캔들 여부(bool)와 몸통 배수. i 번째 판정은 i 와 i-12..i-1 만 쓴다."""
    n = len(co)
    flag = np.zeros(n, dtype=bool)
    ratio = np.full(n, np.nan)
    body = cc - co
    ab = np.abs(body)
    for i in range(LOOKBACK, n):
        if body[i] <= 0:
            continue
        m = ab[i - LOOKBACK:i].mean()
        if body[i] < BODY_MULT * m:
            continue
        if cc[i] <= cc[i - LOOKBACK:i].max():
            continue
        flag[i] = True
        ratio[i] = body[i] / m if m > 0 else np.inf
    return flag, ratio


def find_zones(ticker: str, idx: np.ndarray, o: np.ndarray, c: np.ndarray,
               pkeys: dict[str, np.ndarray], pends: dict[str, dict[int, int]]
               ) -> list[Zone]:
    """종목 하나의 전 구간(월봉·주봉)과 진입·이탈일.

    idx : 그 종목이 거래된 날의 시장 달력 위치(오름차순)
    o, c: 그날 시가·종가(수정주가)
    """
    out: list[Zone] = []
    for base in BASES:
        ends = pends[base]
        ck, co, cc, cfirst = candles(idx, o, c, pkeys[base])
        keep = np.array([int(k) in ends for k in ck], dtype=bool)   # 완성된 기간만
        ck, co, cc, cfirst = ck[keep], co[keep], cc[keep], cfirst[keep]
        flag, ratio = base_candles(co, cc)
        for i in np.flatnonzero(flag):
            z = Zone(ticker, base, float(co[i]), float(cc[i]), int(cfirst[i]),
                     int(ends[int(ck[i])]), body_ratio=float(ratio[i]))
            p = np.searchsorted(idx, z.known_i, side="right")       # 알게 된 날 뒤
            after = c[p:]
            below = np.flatnonzero(after < z.lo)
            stop = int(below[0]) if len(below) else len(after)
            inside = np.flatnonzero((after[:stop] >= z.lo) & (after[:stop] < z.hi))
            if len(inside):
                z.entry_i = int(idx[p + int(inside[0])])
            if len(below):
                z.exit_i = int(idx[p + stop])
            out.append(z)
    return out


def selfcheck_no_lookahead(ticker, idx, o, c, cal_dates, cuts=(0.4, 0.6, 0.8)) -> None:
    """달력을 중간에서 잘라 다시 계산해도, 자른 날까지의 구간·사건이 같아야 한다."""
    def run(n_cal):
        cd = cal_dates[:n_cal]
        pk = {b: period_keys(cd, b) for b in BASES}
        pe = {b: period_ends(pk[b]) for b in BASES}
        m = idx < n_cal
        return find_zones(ticker, idx[m], o[m], c[m], pk, pe)

    full = run(len(cal_dates))
    for f in cuts:
        n_cal = int(len(cal_dates) * f)
        part = run(n_cal)
        want = {(z.base, z.known_i, z.lo, z.hi):
                (z.entry_i if z.entry_i < n_cal else -1,
                 z.exit_i if z.exit_i < n_cal else -1)
                for z in full if z.known_i < n_cal}
        got = {(z.base, z.known_i, z.lo, z.hi): (z.entry_i, z.exit_i) for z in part}
        # 자른 달력의 마지막 기간은 '미완성'이라 빠진다 — 그 기간에 알게 된 구간만 예외.
        last_known = {b: max(period_ends(period_keys(cal_dates[:n_cal], b)).values(),
                             default=-1) for b in BASES}
        want = {k: v for k, v in want.items() if k[1] <= last_known[k[0]]}
        assert got == want, (ticker, f, set(got) ^ set(want))
