# -*- coding: utf-8 -*-
"""[연구 전용] "고점 대비 거리" 조사 (A1) — 2026-11-20 고정 조건. **한 번만 측정한다.**

데이터 · 기간(앞 2019-04-01~2021-11-19 · 뒤 2021-11-22~2026-11-19) · 판정용 범위 · 편입(다음
시장 거래일 시가) · 청산 규약 · 왕복 비용 1.0%p · 사건일 단위 부트스트랩(5,000회 · 시드
20261120) · 국면 · 연도 구간 · 종목별 첫 사건만(센 사건 뒤 20 시장 거래일 제외)은
research/pullback/pullback.py(= research/rebound/rebound.py 의 prepare)와 같다.
눌림목 사건 P 의 정의도 pullback.py 그대로(평균선 20·40·60, build 를 그대로 쓴다).

측정 규약 — 측정 전에 고정 (결과를 보고 바꾸지 않는다)
[거리] 낮은 정도 = 1 − 종가_t ÷ (직전 250봉(자기 봉 · 당일 제외) 고가의 최고값).
       rebound.py 의 C 조건과 같은 기준이다. 직전 250봉이 없으면 정의하지 않는다.
[구간] ① 0~15%   : 종가 × 100 ≥ 최고값 × 85   (정확히 15% 는 ①. 종가가 최고값보다 높아도 ①)
       ② 15~30%  : 최고값 × 70 ≤ 종가 × 100 < 최고값 × 85   (정확히 30% 는 ②)
       ③ 30~50%  : 최고값 × 50 ≤ 종가 × 100 < 최고값 × 70   (정확히 50% 는 ③)
       ④ 50% 초과 : 종가 × 100 < 최고값 × 50
[전 종목] 묶음 = '그날 판정용 범위 안이고 그 구간에 속함'. 종목별·구간별 첫 사건만.
       구간별 순수익률(20·60거래일) 평균 · 가운데 · 오른 비율 · −10% 닿은 비율,
       차이 = 사건 − 같은 날 범위 안 전 종목 평균, 95% 구간. 두 기간 · 국면별.
[P]    pullback.py 의 P 첫 사건(평균선별로 따로 센 것)을 사건일의 구간으로 나눈다.
       구간별 같은 표(전 종목 대비 차이 포함).
       차이 X = "①인 P" − "①이 아닌 P(②③④)":
           각 사건의 초과 수익(사건 − 같은 날 전 종목 평균)을 구해, ① 사건의 평균 − 나머지
           사건의 평균. 두 묶음의 사건일이 달라서 날짜 효과를 빼고 비교한다. 95% 구간은
           두 묶음의 사건일을 합쳐 날짜 단위로 다시 뽑는다. (참고: 초과가 아닌 순수익률
           그대로의 평균 차이도 적는다.)
       차이 Y = "①인 P" − 같은 날, ① 구간이고 그날 P(같은 평균선)가 아닌 범위 안 종목의 평균.
       국면별 · 뒤 기간 연도별(12개월 5구간).

판정 — 미리 고정. 칸 = 평균선(20·40·60) × 보유(20·60) = 6칸
  "15% 기준이 의미 있음": 두 기간 모두 X > 0 · 뒤 기간 X 의 95% 구간이 0 을 포함하지 않음 ·
      뒤 기간 5개 연도 중 4개 이상에서 X > 0 (한쪽 묶음이 없는 연도는 양수로 세지 않는다).
  Y 는 판정에 넣지 않는다(표로만 보고).

사용:  highdist.py --selftest   (구현 검사 · 가짜 데이터 예행. 성적을 보지 않는다)
       highdist.py              (측정 1회)
"""
from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pullback"))
import pullback as PB  # noqa: E402

RB, A, CF = PB.RB, PB.A, PB.CF
OUT = A.SRC.parent / "highdist"
BINS = ("① 0~15%", "② 15~30%", "③ 30~50%", "④ 50% 초과")
REGS = RB.REGS
LOOK = 250


def bin_of(c: np.ndarray, mh: np.ndarray) -> np.ndarray:
    """구간 번호 0~3, 정의되지 않으면 -1."""
    out = np.full(len(c), -1, dtype=np.int8)
    ok = np.isfinite(c) & np.isfinite(mh) & (mh > 0)
    x, m = c * 100.0, mh
    out[ok & (x >= m * 85.0)] = 0
    out[ok & (x < m * 85.0) & (x >= m * 70.0)] = 1
    out[ok & (x < m * 70.0) & (x >= m * 50.0)] = 2
    out[ok & (x < m * 50.0)] = 3
    return out


def bin_matrix(own, T: int, N: int) -> np.ndarray:
    B = np.full((T, N), -1, dtype=np.int8)
    for j in range(N):
        rows, _, h, _, c, _ = own[j]
        if len(rows) <= LOOK:
            continue
        mh = pd.Series(h).rolling(LOOK).max().shift(1).to_numpy()
        B[rows, j] = bin_of(c, mh)
    return B


def mean_diff(t1, x1, t2, x2, rng) -> dict:
    """평균(x1) − 평균(x2) 와 날짜 단위 부트스트랩 95% 구간."""
    ok1, ok2 = ~np.isnan(x1), ~np.isnan(x2)
    t1, x1, t2, x2 = t1[ok1], x1[ok1], t2[ok2], x2[ok2]
    out = {"n1": int(len(x1)), "n2": int(len(x2))}
    if not len(x1) or not len(x2):
        return out
    days = np.unique(np.r_[t1, t2])
    i1, i2 = np.searchsorted(days, t1), np.searchsorted(days, t2)
    D = len(days)
    s1, c1 = np.bincount(i1, weights=x1, minlength=D), np.bincount(i1, minlength=D).astype(float)
    s2, c2 = np.bincount(i2, weights=x2, minlength=D), np.bincount(i2, minlength=D).astype(float)
    ds = []
    for _ in range(0, A.N_BOOT, 500):
        w = rng.multinomial(D, np.full(D, 1.0 / D), size=500)
        with np.errstate(all="ignore"):
            ds.append((w @ s1) / (w @ c1) - (w @ s2) / (w @ c2))
    ds = np.concatenate(ds)
    lo, hi = np.nanpercentile(ds, [2.5, 97.5])
    out.update({"mean1": float(x1.mean()), "mean2": float(x2.mean()),
                "diff": float(x1.mean() - x2.mean()), "lo": float(lo), "hi": float(hi)})
    return out


def measure(cal, lab, PR, FE, BIN, periods, year_starts, rng) -> dict:
    Rn, touch = PR["Rn"], PR["touch"]
    U = PR["univ"][RB.PRIMARY_U]
    T, N = U.shape
    labarr = np.array([x or "국면 없음" for x in lab])
    pidx = []
    for name, d0, d1 in periods:
        i0 = next((i for i, d in enumerate(cal) if d >= d0), T)
        i1 = next((i for i, d in enumerate(cal) if d >= d1), T)
        pidx.append((name, i0, i1))
    t0, late = pidx[0][1], pidx[-1][0]
    yidx = [next((i for i, d in enumerate(cal) if d >= s), T) for s in year_starts] + [T]
    in_range = np.zeros(T, dtype=bool)
    in_range[t0:] = True
    with np.errstate(all="ignore"):
        bench = {h: np.nanmean(np.where(U, Rn[h], np.nan), axis=1) for h in A.HORIZONS}
    Ub = [U & (BIN == k) & in_range[:, None] for k in range(4)]

    t_all, t_p, t_x, t_y, t_yr, info = [], [], [], [], [], {"all_stock_days": {}, "p_first": {}}
    # ── 전 종목 ──
    for k in range(4):
        tt, jj = np.nonzero(RB.dedup(Ub[k], t0))
        reg = labarr[tt]
        for name, i0, i1 in pidx:
            info["all_stock_days"][f"{BINS[k]}·{name}"] = int(Ub[k][i0:i1].sum())
            pm = (tt >= i0) & (tt < i1)
            for h in A.HORIZONS:
                x, tc = Rn[h][tt, jj], touch[h][tt, jj]
                d = x - bench[h][tt]
                for r in REGS:
                    m = pm if r == "전체" else pm & (reg == r)
                    t_all.append({"bin": BINS[k], "period": name, "h": h, "regime": r, **RB.desc(x[m], tc[m]),
                                  **{f"d_{kk}": vv for kk, vv in CF.summarize(d[m], tt[m], rng).items()}})
    # ── P ──
    for n in PB.MAS:
        Pm = FE[n]["P"] & U & in_range[:, None]
        tp, jp = np.nonzero(RB.dedup(Pm, t0))
        bp = BIN[tp, jp]
        regp = labarr[tp]
        for name, i0, i1 in pidx:
            pm = (tp >= i0) & (tp < i1)
            info["p_first"][f"{n}일선·{name}"] = {BINS[k]: int((pm & (bp == k)).sum()) for k in range(4)}
            info["p_first"][f"{n}일선·{name}"]["정의 안 됨"] = int((pm & (bp < 0)).sum())
        for h in A.HORIZONS:
            Rh = Rn[h]
            x, tc = Rh[tp, jp], touch[h][tp, jp]
            ex = x - bench[h][tp]
            with np.errstate(all="ignore"):
                ctl1 = np.nanmean(np.where(Ub[0] & ~Pm, Rh, np.nan), axis=1)
            dy = x - ctl1[tp]
            g1, g2 = bp == 0, bp > 0
            for name, i0, i1 in pidx:
                pm = (tp >= i0) & (tp < i1)
                for r in REGS:
                    mr = pm if r == "전체" else pm & (regp == r)
                    for k in range(4):
                        m = mr & (bp == k)
                        t_p.append({"ma": n, "bin": BINS[k], "period": name, "h": h, "regime": r,
                                    **RB.desc(x[m], tc[m]),
                                    **{f"d_{kk}": vv for kk, vv in CF.summarize(ex[m], tp[m], rng).items()}})
                    a, b = mr & g1, mr & g2
                    xd = mean_diff(tp[a], ex[a], tp[b], ex[b], rng)
                    raw1, raw2 = x[a][~np.isnan(x[a])], x[b][~np.isnan(x[b])]
                    t_x.append({"ma": n, "period": name, "h": h, "regime": r, **xd,
                                "raw_diff": float(raw1.mean() - raw2.mean()) if len(raw1) and len(raw2) else None})
                    t_y.append({"ma": n, "period": name, "h": h, "regime": r,
                                **CF.summarize(dy[a], tp[a], rng)})
                if name == late:
                    for y in range(len(year_starts)):
                        my = (tp >= max(i0, yidx[y])) & (tp < yidx[y + 1])
                        e1, e2 = ex[my & g1], ex[my & g2]
                        e1, e2 = e1[~np.isnan(e1)], e2[~np.isnan(e2)]
                        yv = dy[my & g1]
                        yv = yv[~np.isnan(yv)]
                        t_yr.append({"ma": n, "h": h, "year": y + 1, "n1": int(len(e1)), "n2": int(len(e2)),
                                     "x": float(e1.mean() - e2.mean()) if len(e1) and len(e2) else None,
                                     "y": float(yv.mean()) if len(yv) else None})
    dx, dyr = pd.DataFrame(t_x), pd.DataFrame(t_yr)
    names = [p[0] for p in pidx]
    verdicts = []
    for n in PB.MAS:
        for h in A.HORIZONS:
            g = dx[(dx["ma"] == n) & (dx["h"] == h) & (dx["regime"] == "전체")].set_index("period")
            yy = dyr[(dyr["ma"] == n) & (dyr["h"] == h)]
            pos_y = int((yy["x"] > 0).sum())

            def pos_(nm):
                v = g.loc[nm].get("diff")
                return bool(v is not None and v == v and v > 0)
            c1 = all(pos_(nm) for nm in names)
            c2 = bool(pos_(late) and g.loc[late, "lo"] > 0)
            c3 = pos_y >= 4
            fails = [lbl for ok, lbl in ((c1, "두 기간 양수"), (c2, "뒤 기간 구간"), (c3, "연도 4/5")) if not ok]
            verdicts.append({"ma": n, "h": h, "pos_years": pos_y, "pass": c1 and c2 and c3, "fail": " · ".join(fails),
                             **{f"{nm}_{k}": g.loc[nm].get(k) for nm in names for k in ("diff", "lo", "hi", "n1", "n2")}})
    return {"all": t_all, "p": t_p, "x": t_x, "y": t_y, "years": t_yr, "verdict": verdicts, "info": info}


f = RB.f


def report(res: dict, periods) -> None:
    da, dp, dx, dy, dyr, vd = (pd.DataFrame(res[k]) for k in ("all", "p", "x", "y", "years", "verdict"))
    names = [p[0] for p in periods]
    print("\n[전 종목 · 구간별 첫 사건] 구간 기간 h 국면 | n 평균 가운데 오른% −10%닿음% | 전 종목 대비 차이 [구간] 날짜가중")
    for r in da.to_dict("records"):
        if r.get("n"):
            print(f"{r['bin']:<9} {r['period']} {r['h']:>2} {r['regime']:<3} | {r['n']:>6} {f(r['mean'])} {f(r['median'])} "
                  f"{f(r['up'], '.1f')} {f(r['touch10'], '.1f')} | {f(r.get('d_diff'))} [{f(r.get('d_lo'))},{f(r.get('d_hi'))}] "
                  f"{f(r.get('d_day_weighted'))}")
    print("\n[P · 구간별] 평균선 구간 기간 h 국면 | n 평균 가운데 오른% −10%닿음% | 전 종목 대비 차이 [구간]")
    for r in dp.to_dict("records"):
        if r.get("n"):
            print(f"{r['ma']}일선 {r['bin']:<9} {r['period']} {r['h']:>2} {r['regime']:<3} | {r['n']:>5} {f(r['mean'])} "
                  f"{f(r['median'])} {f(r['up'], '.1f')} {f(r['touch10'], '.1f')} | {f(r.get('d_diff'))} "
                  f"[{f(r.get('d_lo'))},{f(r.get('d_hi'))}]")
    print("\n[X] ①인 P − ①이 아닌 P (초과 수익 평균의 차이) — 평균선 기간 h 국면 | n① n그밖 | ① 초과 / 그밖 초과 "
          "| X [구간] | 참고: 순수익률 그대로의 차이")
    for r in dx.to_dict("records"):
        if r.get("n1") and r.get("n2"):
            print(f"{r['ma']}일선 {r['period']} {r['h']:>2} {r['regime']:<3} | {r['n1']:>5} {r['n2']:>5} | {f(r.get('mean1'))} / "
                  f"{f(r.get('mean2'))} | {f(r.get('diff'))} [{f(r.get('lo'))},{f(r.get('hi'))}] | {f(r.get('raw_diff'))}")
    print("\n[Y] ①인 P − 같은 날 ① 구간의 P 아닌 종목 — 평균선 기간 h 국면 | n Y [구간] 날짜가중")
    for r in dy.to_dict("records"):
        if r.get("n"):
            print(f"{r['ma']}일선 {r['period']} {r['h']:>2} {r['regime']:<3} | {r['n']:>5} {f(r.get('diff'))} "
                  f"[{f(r.get('lo'))},{f(r.get('hi'))}] {f(r.get('day_weighted'))}")
    print("\n[연도별 — 뒤 기간 1~5년차] 평균선 h | X (n① / n그밖) · Y")
    for n in PB.MAS:
        for h in A.HORIZONS:
            g = dyr[(dyr["ma"] == n) & (dyr["h"] == h)].sort_values("year")
            print(f"{n}일선 {h:>2} | " + " | ".join(f"{f(r['x'])} ({r['n1']}/{r['n2']}) · {f(r['y'])}" for r in g.to_dict("records")))
    print(f"\n[판정] 15% 기준이 의미 있음 — 측정 {len(vd)}칸 중 통과 {int(vd['pass'].sum())}칸")
    for r in vd.to_dict("records"):
        print(f"  {r['ma']}일선 · {r['h']}일 | "
              + " | ".join(f"{nm} X {f(r[f'{nm}_diff'])} [{f(r[f'{nm}_lo'])},{f(r[f'{nm}_hi'])}]" for nm in names)
              + f" | 양수 연도 {r['pos_years']}/5 | {'통과' if r['pass'] else '미통과(' + r['fail'] + ')'}")


def selftest() -> int:
    nan = np.nan
    mh = np.full(9, 1000.0)
    c = np.array([1200.0, 850.0, 849.9, 700.0, 699.9, 500.0, 499.9, nan, 900.0])
    mh[8] = nan
    assert list(bin_of(c, mh)) == [0, 0, 1, 1, 2, 2, 3, -1, -1]
    # 직전 250봉(당일 제외) 고가 최고값
    m = 300
    h = np.full(m, 100.0)
    h[10] = 200.0
    cc = np.full(m, 100.0)
    own = [(np.arange(m), cc, h, cc, cc, cc)]
    B = bin_matrix(own, m, 1)
    assert (B[:250, 0] == -1).all() and B[250, 0] == 2 and B[260, 0] == 2 and B[261, 0] == 0   # 10번 봉이 창에서 빠지면 ①
    h2 = h.copy()
    h2[299] = 1000.0                                          # 당일 고가는 보지 않는다
    assert bin_matrix([(np.arange(m), cc, h2, cc, cc, cc)], m, 1)[299, 0] == 0
    # 평균 차이
    r = mean_diff(np.array([1, 1, 2]), np.array([1.0, 3.0, nan]), np.array([2, 3]), np.array([0.0, 1.0]),
                  np.random.default_rng(0))
    assert r["n1"] == 2 and r["n2"] == 2 and abs(r["diff"] - 1.5) < 1e-12 and r["lo"] <= r["hi"]
    assert "diff" not in mean_diff(np.array([1]), np.array([nan]), np.array([2]), np.array([0.0]), np.random.default_rng(0))
    # 가짜 데이터 전체 예행
    cal, O, H, L, C, V, shares, lab = RB.synth()
    brk = np.zeros(C.shape, dtype=bool)
    PR = RB.prepare(cal, O, H, L, C, V, shares, brk)
    FE = PB.build(PR["own"], PR["pos"], *C.shape)
    BIN = bin_matrix(PR["own"], *C.shape)
    # rebound 의 C 조건과 같은 기준인지: C 만족 ⇔ 구간 ①②③
    F = PR["F"]
    assert ((BIN >= 0) == F["C_def"]).all() and ((BIN[F["C_def"]] <= 2) == F["C"][F["C_def"]]).all()
    periods = (("앞 기간", cal[320], cal[520]), ("뒤 기간", cal[520], "9999-12-31"))
    ys = tuple(cal[i] for i in (520, 575, 630, 685, 740))
    res = measure(cal, lab, PR, FE, BIN, periods, ys, np.random.default_rng(A.SEED))
    da = pd.DataFrame(res["all"])
    assert (da[(da["regime"] == "전체") & (da["bin"] == BINS[0])]["n"] > 0).all() and len(res["verdict"]) == 6
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        report(res, periods)
    print("구현 검사 통과 (구간 경계 · 직전 250봉 고가 · 평균 차이 · rebound C 조건과 일치 · 가짜 데이터 전체 예행)")
    return 0


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    px, meta, kospi, cal = RB.load()
    px, tick, M = RB.mats(px, cal)
    O, H, L, C, V = M["o"], M["h"], M["l"], M["c"], M["v"]
    T, N = C.shape
    lab, _ = A.regimes(C, cal, kospi)
    brk = A.break_days(px, T, N)[A.PRIMARY]
    sh = CF.shares_map(meta)
    shares = np.array([sh.get(t, np.nan) for t in tick])
    PR = RB.prepare(cal, O, H, L, C, V, shares, brk)
    FE = PB.build(PR["own"], PR["pos"], T, N)
    BIN = bin_matrix(PR["own"], T, N)
    res = measure(cal, lab, PR, FE, BIN, RB.PERIODS, RB.YEAR_STARTS, np.random.default_rng(A.SEED))
    for name in ("all", "p", "x", "y", "years", "verdict"):
        pd.DataFrame(res[name]).to_csv(OUT / f"{name}.csv", index=False)
    info = {**res["info"], "calendar": [cal[0], cal[-1]], "tickers": N, "cost": RB.COST,
            "periods": [list(p) for p in RB.PERIODS], "year_blocks": list(RB.YEAR_STARTS)}
    (OUT / "summary.json").write_text(json.dumps(info, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False, indent=1, default=float))
    report(res, RB.PERIODS)
    return 0


if __name__ == "__main__":
    raise SystemExit(selftest() if "--selftest" in sys.argv else main())
