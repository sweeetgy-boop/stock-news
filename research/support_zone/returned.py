# -*- coding: utf-8 -*-
"""[연구 전용] "돌아온 진입" 재검사 — 2026-11-20 고정 조건. **한 번만 측정한다.**

조건 (결과를 보고 바꾸지 않는다)
- 기준 캔들 · 구간: zones.py 그대로(월봉·주봉, 직전 12캔들, 몸통 2배, 최고 종가 돌파).
- 돌아온 진입: 그 구간이 살아 있는 동안(이탈 전),
    ① 기준 캔들 뒤 종가가 구간 상단 × 1.30 이상이었던 날이 **그날 전에** 있고
    ② 기준 캔들이 끝난 날(알게 된 날)로부터 120 시장 거래일 이상 지났고
    ③ 일별 종가가 하단 ≤ 종가 < 상단
  을 처음으로 모두 채운 날. 구간당 1회.
- 이탈: 종가가 하단 아래로 처음 마감한 날(zones.py 그대로). 단 돌아온 진입이
  있었던 구간의 이탈만 센다.

지시문에 없어 정한 해석(측정 전에 고정):
- "30% 이상 높은 적" = 종가 ≥ 상단 × 1.30 (고가가 아니라 종가).
- "120거래일" = 시장 달력으로 센다. 기준 = 기준 캔들의 마지막 시장 거래일.
- "처음으로 구간 안에 들어온 날" = ①② 를 채운 뒤 종가가 구간 안인 첫 날.
  ①을 채운 뒤 120일이 되기 전에 이미 구간 안으로 돌아와 머물러 있었다면
  120일째 날이 진입일이다(전날도 구간 안일 수 있다 — 건수를 따로 센다).
  예전 정의의 '급등 직후 진입'이 있었던 구간도 배제하지 않는다.

측정은 analyze.py 와 같다(다음 거래일 시가 편입 · 20/60거래일 · 왕복 0.5%p ·
전 종목 대비 차이 · 사건일 단위 부트스트랩 · 첫 사건만/전부 · 국면별 ·
가격 불연속은 '정지 뒤 급등만 제외').

판정: 두 기간(앞 2019-04-01~2021-11-19 · 뒤 2021-11-22~2026-11-19) 모두에서
차이의 부호가 같고 둘 다 95% 구간이 0 을 포함하지 않을 때만 "해당".

사용:  returned.py --selftest   (규칙 구현 검사만 · 성적을 보지 않는다)
       returned.py              (측정 1회)
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze as A  # noqa: E402
import zones as Z  # noqa: E402

RALLY = 1.30
MIN_AGE = 120
PERIODS = (("앞 기간", "2019-04-01", "2021-11-20"), ("뒤 기간", "2021-11-20", "9999-12-31"))
OUT = A.OUT / "returned"


def returned_entry(z: Z.Zone, idx: np.ndarray, c: np.ndarray) -> tuple[int, bool]:
    """(돌아온 진입일의 달력 위치 또는 -1, 전날 종가도 구간 안이었는가)."""
    p = int(np.searchsorted(idx, z.known_i, side="right"))
    after, aidx = c[p:], idx[p:]
    below = np.flatnonzero(after < z.lo)
    stop = int(below[0]) if len(below) else len(after)        # 이탈일 전까지만
    a, ai = after[:stop], aidx[:stop]
    if len(a) == 0:
        return -1, False
    # 정수 가격에서 '정확히 30%'가 부동소수 오차로 빠지지 않게 곱셈으로 비교한다
    hit = a * 100.0 >= z.hi * round(RALLY * 100)
    seen_before = np.r_[False, np.cumsum(hit)[:-1] > 0]        # 그날 **전에** 30% 위였던 적
    inside = (a >= z.lo) & (a < z.hi)
    ok = np.flatnonzero(seen_before & ((ai - z.known_i) >= MIN_AGE) & inside)
    if not len(ok):
        return -1, False
    j = int(ok[0])
    return int(ai[j]), bool(j > 0 and inside[j - 1])


def returned_zones(px: pd.DataFrame, tick, cal) -> tuple[list[Z.Zone], dict]:
    """전 종목 구간에 돌아온 진입을 붙인 사본. entry_i = 돌아온 진입(없으면 -1),
    exit_i = 돌아온 진입이 있었던 구간의 이탈만(아니면 -1)."""
    cal_dates = np.array(cal, dtype="datetime64[D]")
    pk = {b: Z.period_keys(cal_dates, b) for b in Z.BASES}
    pe = {b: Z.period_ends(pk[b]) for b in Z.BASES}
    out: list[Z.Zone] = []
    stat = {"zones": 0, "returned": 0, "prev_inside": 0, "had_old_entry": 0}
    for t, g in px.groupby("ticker", sort=True):
        idx = g["i"].to_numpy()
        o = g["o"].to_numpy(dtype=float)
        c = g["c"].to_numpy(dtype=float)
        for z in Z.find_zones(t, idx, o, c, pk, pe):
            stat["zones"] += 1
            e, prev = returned_entry(z, idx, c)
            z2 = copy.copy(z)
            old_entry = z.entry_i
            z2.entry_i = e
            z2.exit_i = z.exit_i if e >= 0 else -1
            if e >= 0:
                stat["returned"] += 1
                stat["prev_inside"] += int(prev)
                stat["had_old_entry"] += int(0 <= old_entry < e)
                assert z2.exit_i < 0 or z2.exit_i > e
            out.append(z2)
    return out, stat


# ───────────────────────── 구현 검사 (성적을 보지 않는다) ─────────────────────────
def selftest() -> int:
    def run(closes: dict[int, float], lo=100.0, hi=120.0, known=10):
        days = sorted(closes)
        idx = np.array(days)
        c = np.array([closes[d] for d in days], dtype=float)
        z = Z.Zone("T", "W", lo, hi, known - 4, known)
        return returned_entry(z, idx, c)

    def path(spec: list[tuple[int, int, float]]) -> dict[int, float]:
        out = {}
        for a, b, v in spec:
            for d in range(a, b + 1):
                out[d] = v
        return out

    # 1) 급등 직후 구간 안(예전 진입)만 있고 30% 위로 간 적 없음 → 없음
    assert run(path([(11, 400, 110.0)])) == (-1, False)
    # 2) 30% 위(156) → 300일째 구간 안 → 그날
    assert run(path([(11, 49, 130.0), (50, 60, 156.0), (61, 299, 130.0), (300, 320, 110.0)])) == (300, False)
    # 3) 155.9 까지만(30% 미달) → 없음
    assert run(path([(11, 49, 130.0), (50, 60, 155.9), (61, 299, 130.0), (300, 320, 110.0)])) == (-1, False)
    # 4) 30% 위 → 100일째(120일 전) 구간 안으로 와서 머묾 → 130일째(=알게 된 날+120)가 진입, 전날도 안
    assert run(path([(11, 49, 130.0), (50, 60, 160.0), (61, 99, 130.0), (100, 200, 110.0)])) == (130, True)
    # 5) 129일째까지만 안에 있다가 나감, 그 뒤 다시 안 → 다시 들어온 날
    assert run(path([(11, 49, 130.0), (50, 60, 160.0), (61, 99, 130.0), (100, 129, 110.0),
                     (130, 199, 125.0), (200, 210, 119.0)])) == (200, False)
    # 6) 이탈(99) 뒤에는 구간이 끝났으므로 없음
    assert run(path([(11, 49, 130.0), (50, 60, 160.0), (61, 79, 130.0), (80, 80, 99.0),
                     (81, 199, 130.0), (200, 210, 110.0)])) == (-1, False)
    # 7) 30% 위가 120일 뒤에 처음 → 그 뒤 구간 안으로 온 날
    assert run(path([(11, 200, 130.0), (201, 210, 170.0), (211, 299, 140.0), (300, 310, 100.0)])) == (300, False)
    # 8) 같은 날 30% 위이면서 구간 안일 수 없다. 30% 위 '다음 날' 바로 안 + 120일 지남 → 그날
    assert run(path([(11, 139, 130.0), (140, 140, 156.0), (141, 150, 119.99)])) == (141, False)
    # 9) 경계: 종가 = 상단은 밖, 종가 = 하단은 안
    assert run(path([(11, 49, 130.0), (50, 60, 160.0), (61, 199, 130.0), (200, 205, 120.0)])) == (-1, False)
    assert run(path([(11, 49, 130.0), (50, 60, 160.0), (61, 199, 130.0), (200, 205, 100.0)])) == (200, False)
    # 10) 거래정지로 날짜가 비어도 달력 위치로 120일을 센다 (129일째는 119일 경과 → 아직)
    assert run({**path([(11, 49, 130.0), (50, 60, 160.0)]), 129: 110.0, 131: 110.0}) == (131, True)
    print("규칙 구현 검사 10건 통과")

    # 미래 데이터 금지: 달력을 잘라 다시 계산해도 자른 날까지의 돌아온 진입이 같아야 한다
    px, meta, kospi, cal = A.load()
    px, tick, O, C = A.matrices(px, cal)
    rng = np.random.default_rng(A.SEED + 1)
    sample = set(rng.choice(tick, size=200, replace=False))
    sub = px[px["ticker"].isin(sample)]
    full, _ = returned_zones(sub, tick, cal)
    n_checked = 0
    for f in (0.45, 0.7, 0.9):
        n_cal = int(len(cal) * f)
        part, _ = returned_zones(sub[sub["i"] < n_cal], tick, cal[:n_cal])
        got = {(z.ticker, z.base, z.known_i, z.lo, z.hi): (z.entry_i, z.exit_i) for z in part}
        for z in full:
            k = (z.ticker, z.base, z.known_i, z.lo, z.hi)
            if k not in got:
                continue                                   # 자른 달력에서 아직 미완성 기간
            e = z.entry_i if 0 <= z.entry_i < n_cal else -1
            x = z.exit_i if (e >= 0 and 0 <= z.exit_i < n_cal) else -1
            assert got[k] == (e, x), (k, got[k], (e, x))
            n_checked += 1
    print(f"미래 데이터 검사 통과 — 200종목 · 3개 절단 · 구간 {n_checked:,}개 대조")
    return 0


# ───────────────────────── 측정 (1회) ─────────────────────────
def entry_to_exit(zs, cal, a: int, b: int) -> list[dict]:
    T = len(cal)
    out = []
    for base in Z.BASES:
        ent = [z for z in zs if z.base == base and a <= z.entry_i < b]
        if not ent:
            out.append({"base": Z.BASE_LABEL[base], "entries": 0})
            continue
        dur = np.array([z.exit_i - z.entry_i for z in ent if z.exit_i >= 0])
        row = {"base": Z.BASE_LABEL[base], "entries": len(ent), "exited": int(len(dur)),
               "exited_pct": 100.0 * len(dur) / len(ent),
               "dur_median": float(np.median(dur)) if len(dur) else None,
               "dur_p25": float(np.percentile(dur, 25)) if len(dur) else None,
               "dur_p75": float(np.percentile(dur, 75)) if len(dur) else None}
        for k in (20, 60, 120, 250):
            fol = [z for z in ent if z.entry_i + k <= T - 1]
            hit = sum(1 for z in fol if 0 <= z.exit_i <= z.entry_i + k)
            row[f"within{k}"] = 100.0 * hit / len(fol) if fol else None
            row[f"within{k}_n"] = len(fol)
        out.append(row)
    return out


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    px, meta, kospi, cal = A.load()
    px, tick, O, C = A.matrices(px, cal)
    T, N = C.shape
    lab, _ = A.regimes(C, cal, kospi)
    brk = A.break_days(px, T, N)
    RV, BV, FLAG = {}, {}, None
    for v in A.VARIANTS:
        RV[v], fl = A.forward_returns(O, C, brk[v])
        BV[v] = A.bench(RV[v])
        FLAG = FLAG or fl
    zs, stat = returned_zones(px, tick, cal)
    st = meta.set_index("ticker")["status"]
    ev_all = A.events_frame(zs, tick, cal, lab, RV, FLAG, BV, 0)
    ev_all["status"] = ev_all["ticker"].map(st)
    ev_all.to_csv(OUT / "events.csv", index=False)
    pd.DataFrame([{**z.__dict__, "known_d": cal[z.known_i], "first_d": cal[z.first_i],
                   "entry_d": cal[z.entry_i], "exit_d": cal[z.exit_i] if z.exit_i >= 0 else None}
                  for z in zs if z.entry_i >= 0]).to_csv(OUT / "zones_returned.csv", index=False)
    rows, summ = [], {"rule": {"rally": RALLY, "min_age": MIN_AGE}, "zones": stat, "periods": {}}
    for name, d0, d1 in PERIODS:
        a = next(i for i, d in enumerate(cal) if d >= d0)
        b = next((i for i, d in enumerate(cal) if d >= d1), T)
        ev = ev_all[(ev_all["t"] >= a) & (ev_all["t"] < b)]
        rng = np.random.default_rng(A.SEED)
        rr = A.tables(ev, name, rng)
        for r in rr:
            r["period"] = name
        rows += rr
        summ["periods"][name] = {
            "first": cal[a], "last": cal[b - 1], "days": b - a,
            "events": {f"{Z.BASE_LABEL[bs]}·{A.TYPE_LABEL[ty]}":
                       int(((ev["base"] == bs) & (ev["type"] == ty)).sum())
                       for bs in Z.BASES for ty in A.TYPES},
            "delisted_events": int((ev["status"] == "delisted").sum()),
            "regime_days": pd.Series([x or "국면 없음" for x in lab[a:b]]).value_counts().to_dict(),
            "entry_gap_median": {Z.BASE_LABEL[bs]: (float(ev[(ev["base"] == bs) & (ev["type"] == "entry")]
                                                          ["since_known"].median())
                                                    if ((ev["base"] == bs) & (ev["type"] == "entry")).any()
                                                    else None) for bs in Z.BASES},
            "entry_to_exit": entry_to_exit(zs, cal, a, b)}
    res = pd.DataFrame(rows)
    res.to_csv(OUT / "stats.csv", index=False)

    # 판정: 국면 '국면 없음' 은 측정 칸에서 뺀다(표본 0). 칸 = 기준×사건×보유×세는 법×국면
    key = ["base", "type", "h", "count", "regime"]
    p1 = res[res["period"] == PERIODS[0][0]].set_index(key)
    p2 = res[res["period"] == PERIODS[1][0]].set_index(key)
    cells = []
    for k in p1.index:
        if k[4] == "국면 없음":
            continue
        r1, r2 = p1.loc[k], p2.loc[k]

        def sig(r):
            if not (r["n"] > 0) or pd.isna(r.get("ci_lo")):
                return 0
            return 1 if r["ci_lo"] > 0 else (-1 if r["ci_hi"] < 0 else 0)
        s1, s2 = sig(r1), sig(r2)
        same_sign = bool(r1["n"] > 0 and r2["n"] > 0 and np.sign(r1["diff"]) == np.sign(r2["diff"])
                         and r1["diff"] != 0)
        hit = bool(same_sign and s1 != 0 and s1 == s2)
        cells.append({**dict(zip(key, k)),
                      "n1": int(r1["n"]), "diff1": r1.get("diff"), "lo1": r1.get("ci_lo"), "hi1": r1.get("ci_hi"),
                      "mean1": r1.get("mean"), "med1": r1.get("median"), "up1": r1.get("up"), "b1": r1.get("b_mean"),
                      "n2": int(r2["n"]), "diff2": r2.get("diff"), "lo2": r2.get("ci_lo"), "hi2": r2.get("ci_hi"),
                      "mean2": r2.get("mean"), "med2": r2.get("median"), "up2": r2.get("up"), "b2": r2.get("b_mean"),
                      "sig1": s1, "sig2": s2, "same_sign": same_sign,
                      "verdict": "해당" if hit else "미해당",
                      "direction": ("전 종목보다 높음" if s1 > 0 else "전 종목보다 낮음") if hit else ""})
    cd = pd.DataFrame(cells)
    cd.to_csv(OUT / "verdict_cells.csv", index=False)
    summ["verdict"] = {"cells": int(len(cd)), "hit": int((cd["verdict"] == "해당").sum()),
                       "cells_n_lt_100_either": int(((cd["n1"] < A.MIN_N) | (cd["n2"] < A.MIN_N)).sum()),
                       "sig_p1_only": int(((cd["sig1"] != 0) & (cd["sig2"] == 0)).sum()),
                       "sig_p2_only": int(((cd["sig1"] == 0) & (cd["sig2"] != 0)).sum()),
                       "sig_both_opposite": int(((cd["sig1"] != 0) & (cd["sig2"] != 0)
                                                 & (cd["sig1"] != cd["sig2"])).sum())}
    (OUT / "summary.json").write_text(json.dumps(summ, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summ, ensure_ascii=False, indent=1))

    def f(v, s="+.2f"):
        return "-" if v is None or pd.isna(v) else format(v, s)
    print("\n기준 사건 h 세는법 국면 | 앞: n 평균 가운데 오른% 전종목 차이 [CI] | 뒤: n 평균 가운데 오른% 전종목 차이 [CI] | 판정")
    for r in cd.itertuples():
        print(f"{r.base} {r.type} {r.h:>2} {r.count:<6} {r.regime:<3} | "
              f"{r.n1:>5} {f(r.mean1)} {f(r.med1)} {f(r.up1, '.1f')} {f(r.b1)} {f(r.diff1)} [{f(r.lo1)},{f(r.hi1)}] | "
              f"{r.n2:>5} {f(r.mean2)} {f(r.med2)} {f(r.up2, '.1f')} {f(r.b2)} {f(r.diff2)} [{f(r.lo2)},{f(r.hi2)}] | "
              f"{r.verdict} {r.direction}")
    return 0


if __name__ == "__main__":
    raise SystemExit(selftest() if "--selftest" in sys.argv else main())
