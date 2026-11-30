# -*- coding: utf-8 -*-
"""[연구 전용] "평균선 눌림목" 조사 — 2026-11-20 고정 조건. **한 번만 측정한다.**

운영 코드(점수·추천·발송)는 이 파일을 부르지 않는다. 운영 DB 도 읽지 않는다.
데이터 · 기간(앞 2019-04-01~2021-11-19 · 뒤 2021-11-22~2026-11-19) · 판정용 범위 ·
편입(다음 시장 거래일 시가) · 청산 규약 · 왕복 비용 1.0%p · 사건일 단위 부트스트랩(5,000회 ·
시드 20261120) · 국면 · 연도 구간 · 종목별 첫 사건만(센 사건 뒤 20 시장 거래일 제외)은
research/rebound/rebound.py 와 같다(그 파일의 prepare 를 그대로 쓴다).

정의 — 평균선 n = 20 · 40 · 60 각각 (봉은 그 종목의 자기 봉)
  평균선      최근 n봉(당일 포함) 종가 평균
  닿음        그날 저가 ≤ 평균선 × 1.01
  지킴        닿은 날 종가 ≥ 평균선
  평균선 상승  오늘 평균선 > 20봉 전 평균선
  닿음 묶음    연속으로 닿은 날들 = 1회. 묶음의 '지킴' = 그 묶음의 모든 날 종가 ≥ 평균선
              (마지막 날만 보면 묶음이 끝났다는 것 자체가 회복이라 거의 다 지킴이 된다)
  잘 지키는 종목(오늘 t)  직전 120봉(t−120 ~ t−1) 안에서 **시작한** 닿음 묶음이 3회 이상이고,
              그중 지킨 묶음(t−1 까지의 날만 보고 판정) ÷ 묶음 수 ≥ 75% 이며, 오늘 평균선 상승.
  사건 P      잘 지키는 종목이 오늘 닿고 지킴.
  대조 Q      오늘 평균선 상승 · 닿음 · 지킴이지만 잘 지키는 종목이 아님.
  P · Q 모두 직전 120봉의 평균선과 그 앞 하루가 정의될 때(자기 봉 n+121개 이상)만 판정하고,
  그날 판정용 범위 안에 있어야 한다.

측정 (평균선 n × 보유 h=20·60 × 기간)
  a  P 첫 사건의 순수익률 평균 · 가운데 · 오른 비율 · −10% 닿은 비율,
     차이 a = P 사건 − 같은 날 범위 안 전 종목 평균.
  b  차이 b = P 사건 − 같은 날 Q 인 종목 전부의 평균(그날 Q 가 없으면 그 사건은 뺀다).
     참고로 Q 첫 사건의 성적도 적는다.
  c  차이 c = P 사건 − 같은 날, 직전 60거래일 수익률이 같은 10분위(범위 안에서 나눔)인
     종목 중 그날 P(같은 평균선)가 아닌 종목의 평균.
  d  다음에 닿았을 때 지킨 비율: 첫 사건일 뒤에 새로 시작한 첫 닿음 묶음이 지킴(묶음의
     모든 날 종가 ≥ 평균선 · 자료 끝까지 본다)인 비율. P 대 Q. 다음 묶음이 없으면 뺀다.
     참고: 다음 묶음 '첫날' 종가 ≥ 평균선인 비율, 다음 묶음까지 봉 수의 가운데 값.
     P − Q 비율 차이의 95% 구간은 사건일 단위 부트스트랩.
  e  평균선 이탈 청산: 편입일부터 종가 < 그 평균선(그날 값)인 첫날의 다음 거래일 시가에 판다.
     (가) 한도 없음 — 끝까지 이탈이 없으면 마지막 종가로 평가(그 비율을 적는다)
     (나) 60거래일 한도 — 그 전에 이탈이 없으면 60일 보유와 같은 청산
     20일 · 60일 보유와 **같은 사건**(20 · 60일 수익률이 모두 있고 불연속을 지나지 않는
     P 첫 사건)으로 평균 · 가운데 · 오른 비율 · 평균 보유일(편입일 = 1일)을 비교. 판정 없음.
  국면별 · 뒤 기간 연도별(12개월 5구간) · 평균선별.
  추가  P 첫 사건 중 사건일 종가 ≥ 직전 250봉 고가 최고값 × 0.5 인 것만 따로(a · b · c).
        판정에는 넣지 않고 같은 기준을 넘는지만 적는다.

판정 — 미리 고정 (평균선 3 × 보유 2 = 6칸씩, 합계 12칸)
  "유효"            두 기간 모두 a > 0 이고 c > 0 · 뒤 기간 c 의 95% 구간이 0 을 포함하지 않음 ·
                    뒤 기간 5개 연도 중 4개 이상에서 c > 0
  "이력이 의미 있음"  두 기간 모두 b > 0 · 두 기간 모두 d 에서 P 의 지킨 비율 > Q ·
                    뒤 기간 b 의 95% 구간이 0 을 포함하지 않음

사용:  pullback.py --selftest   (구현 검사 · 정의를 그대로 옮긴 느린 계산과 대조 · 가짜 데이터 예행)
       pullback.py              (측정 1회)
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
sys.path.insert(0, str(HERE.parent / "rebound"))
import rebound as RB  # noqa: E402

A, CF = RB.A, RB.CF
OUT = A.SRC.parent / "pullback"
MAS = (20, 40, 60)
NEAR = 1.01
WIN = 120
RISE = 20
MIN_RUNS = 3
CAP = 60
COST = RB.COST
REGS = RB.REGS
SUBS = ("P", "P·고점 −50% 이내")


# ───────────────────────── 정의 ─────────────────────────
def ma_one(l: np.ndarray, c: np.ndarray, n: int) -> dict | None:
    """한 종목의 자기 봉에서 P · Q · 다음 닿음 결과 · 이탈 위치."""
    m = len(c)
    if m < n + WIN + 1:
        return None
    idx = np.arange(m)
    cs = np.r_[0.0, np.cumsum(c)]
    s = np.full(m, np.nan)
    s[n - 1:] = cs[n:] - cs[:-n]                              # 평균선 × n
    dfn = idx >= n - 1
    with np.errstate(invalid="ignore"):
        touch = dfn & (l * 100.0 * n <= s * (NEAR * 100.0))
        below = dfn & (c * n < s)
    fail = touch & below
    hold = touch & ~below
    S = touch & ~np.r_[False, touch[:-1]]                     # 묶음 시작
    csS = np.cumsum(S)
    R = int(csS[-1])
    starts = np.flatnonzero(S)
    rid = np.where(touch, csS, 0)
    BIG = m + 10
    ff = np.full(R + 1, BIG, dtype=np.int64)                  # 묶음별 첫 실패 위치
    fi = np.flatnonzero(fail)
    np.minimum.at(ff, rid[fi], fi)
    ffc = np.zeros(m)
    np.add.at(ffc, ff[1:][ff[1:] < BIG], 1)
    cumFF = np.cumsum(ffc)
    i = np.arange(n + WIN, m)
    a, b = i - WIN, i - 1
    count = csS[b] - csS[a - 1]
    fa = ff[rid[a]]
    failed = cumFF[b] - cumFF[a - 1] - (touch[a] & touch[a - 1] & (fa >= a) & (fa <= b))
    rising = s[i] > s[i - RISE]
    well = rising & (count >= MIN_RUNS) & ((count - failed) * 4 >= count * 3)
    P = np.zeros(m, dtype=bool)
    Q = np.zeros(m, dtype=bool)
    P[i] = well & hold[i]
    Q[i] = rising & hold[i] & ~well
    nx_ep = np.full(m, np.nan)
    nx_day = np.full(m, np.nan)
    nx_gap = np.full(m, np.nan)
    has = csS < R                                             # 뒤에 새로 시작하는 묶음이 있음
    st = starts[csS[has]]
    nx_ep[has] = ff[csS[has] + 1] >= BIG
    nx_day[has] = hold[st]
    nx_gap[has] = st - idx[has]
    nb = np.where(below, idx, BIG)
    nb = np.minimum.accumulate(nb[::-1])[::-1]
    nb[nb >= BIG] = -1
    return {"P": P, "Q": Q, "nx_ep": nx_ep, "nx_day": nx_day, "nx_gap": nx_gap, "nbelow": nb,
            "count": (i, count, failed, rising)}


def naive_state(l, c, n, i):
    """정의를 그대로 옮긴 느린 계산 — (묶음 수, 실패 묶음 수, 상승, 닿음, 지킴)."""
    ma = np.array([c[k - n + 1:k + 1].mean() if k >= n - 1 else np.nan for k in range(len(c))])
    tch = [(k >= n - 1) and (l[k] <= ma[k] * 1.01 + 1e-9 * 0) for k in range(len(c))]
    a, b = i - WIN, i - 1
    cnt = bad = 0
    k = a
    while k <= b:
        if tch[k] and not tch[k - 1]:
            cnt += 1
            e = k
            f = False
            while e <= b and tch[e]:
                if c[e] < ma[e]:
                    f = True
                e += 1
            bad += f
            k = e
        else:
            k += 1
    return cnt, bad, ma[i] > ma[i - RISE], tch[i], tch[i] and c[i] >= ma[i]


def build(own, pos, T, N) -> dict:
    out = {}
    for n in MAS:
        f = {"P": np.zeros((T, N), dtype=bool), "Q": np.zeros((T, N), dtype=bool),
             "nx_ep": np.full((T, N), np.nan, dtype=np.float32),
             "nx_day": np.full((T, N), np.nan, dtype=np.float32),
             "nx_gap": np.full((T, N), np.nan, dtype=np.float32), "nbelow": [None] * N}
        for j in range(N):
            rows, _, _, l, c, _ = own[j]
            r = ma_one(l, c, n)
            if r is None:
                continue
            for k in ("P", "Q", "nx_ep", "nx_day", "nx_gap"):
                f[k][rows, j] = r[k]
            f["nbelow"][j] = r["nbelow"]
        out[n] = f
    return out


def rate_diff(tp, yp, tq, yq, rng) -> dict:
    """비율(P) − 비율(Q) 와 사건일 단위 부트스트랩 95% 구간."""
    okp, okq = ~np.isnan(yp), ~np.isnan(yq)
    tp, yp, tq, yq = tp[okp], yp[okp], tq[okq], yq[okq]
    if not len(yp) or not len(yq):
        return {"n_p": int(len(yp)), "n_q": int(len(yq))}
    days = np.unique(np.r_[tp, tq])
    ip, iq = np.searchsorted(days, tp), np.searchsorted(days, tq)
    D = len(days)
    sp, np_ = np.bincount(ip, weights=yp, minlength=D), np.bincount(ip, minlength=D).astype(float)
    sq, nq = np.bincount(iq, weights=yq, minlength=D), np.bincount(iq, minlength=D).astype(float)
    diffs = []
    for a in range(0, A.N_BOOT, 500):
        w = rng.multinomial(D, np.full(D, 1.0 / D), size=500)
        with np.errstate(all="ignore"):
            diffs.append((w @ sp) / (w @ np_) - (w @ sq) / (w @ nq))
    diffs = np.concatenate(diffs)
    lo, hi = np.nanpercentile(diffs, [2.5, 97.5])
    return {"n_p": int(len(yp)), "n_q": int(len(yq)), "rate_p": float(yp.mean() * 100),
            "rate_q": float(yq.mean() * 100), "diff": float((yp.mean() - yq.mean()) * 100),
            "lo": float(lo * 100), "hi": float(hi * 100)}


# ───────────────────────── 측정 ─────────────────────────
def measure(cal, lab, PR, FE, brk, periods, year_starts, rng) -> dict:
    Rn, touch, F, own, pos = PR["Rn"], PR["touch"], PR["F"], PR["own"], PR["pos"]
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
    dec = CF.row_bins(PR["P60"], RB.N_DEC, U)
    with np.errstate(all="ignore"):
        bench = {h: np.nanmean(np.where(U, Rn[h], np.nan), axis=1) for h in A.HORIZONS}
    cb = np.cumsum(brk, axis=0)

    ta, tq_rows, ty, td, te, info = [], [], [], [], [], {"stock_days": {}, "rule_mismatch": 0, "rule_skipped": 0}
    for n in MAS:
        f = FE[n]
        Pm = f["P"] & U & in_range[:, None]
        Qm = f["Q"] & U & in_range[:, None]
        tp, jp = np.nonzero(RB.dedup(Pm, t0))
        tq, jq = np.nonzero(RB.dedup(Qm, t0))
        c50 = F["C"][tp, jp] & F["C_def"][tp, jp]
        for name, i0, i1 in pidx:
            info["stock_days"][f"{n}일선·{name}"] = {
                "P": int(Pm[i0:i1].sum()), "Q": int(Qm[i0:i1].sum()),
                "P_per_day": float(Pm[i0:i1].sum(axis=1).mean()) if i1 > i0 else 0.0,
                "Q_per_day": float(Qm[i0:i1].sum(axis=1).mean()) if i1 > i0 else 0.0,
                "P_first": int(((tp >= i0) & (tp < i1)).sum()), "Q_first": int(((tq >= i0) & (tq < i1)).sum()),
                "P_first_within50": int((c50 & (tp >= i0) & (tp < i1)).sum())}
        regp, regq = labarr[tp], labarr[tq]
        for h in A.HORIZONS:
            Rh = Rn[h]
            with np.errstate(all="ignore"):
                qctl = np.nanmean(np.where(Qm, Rh, np.nan), axis=1)
            G = CF.group_mean(np.where(U, Rh, np.nan), dec, RB.N_DEC, Pm, t0)
            x, tc = Rh[tp, jp], touch[h][tp, jp]
            dd = dec[tp, jp]
            ctl_c = np.where(dd >= 0, G[tp, np.maximum(dd, 0)], np.nan)
            D = {"a": x - bench[h][tp], "b": x - qctl[tp], "c": x - ctl_c}
            xq, tcq = Rh[tq, jq], touch[h][tq, jq]
            for sub, sm in ((SUBS[0], np.ones(len(x), dtype=bool)), (SUBS[1], c50)):
                for name, i0, i1 in pidx:
                    pm = sm & (tp >= i0) & (tp < i1)
                    for r in REGS:
                        m = pm if r == "전체" else pm & (regp == r)
                        row = {"ma": n, "h": h, "sub": sub, "period": name, "regime": r, **RB.desc(x[m], tc[m])}
                        for k, d in D.items():
                            st = CF.summarize(d[m], tp[m], rng)
                            row.update({f"{k}_{kk}": vv for kk, vv in st.items()})
                        ta.append(row)
                    if name == late:
                        for y in range(len(year_starts)):
                            my = sm & (tp >= max(i0, yidx[y])) & (tp < yidx[y + 1])
                            row = {"ma": n, "h": h, "sub": sub, "year": y + 1}
                            for k, d in D.items():
                                v = d[my]
                                v = v[~np.isnan(v)]
                                row[f"{k}_n"] = int(len(v))
                                row[k] = float(v.mean()) if len(v) else None
                            ty.append(row)
            for name, i0, i1 in pidx:
                pm = (tq >= i0) & (tq < i1)
                for r in REGS:
                    m = pm if r == "전체" else pm & (regq == r)
                    tq_rows.append({"ma": n, "h": h, "period": name, "regime": r, **RB.desc(xq[m], tcq[m])})
        # ── d: 다음에 닿았을 때 ──
        for name, i0, i1 in pidx:
            mp, mq = (tp >= i0) & (tp < i1), (tq >= i0) & (tq < i1)
            ep = rate_diff(tp[mp], f["nx_ep"][tp[mp], jp[mp]].astype(float),
                           tq[mq], f["nx_ep"][tq[mq], jq[mq]].astype(float), rng)
            dy = rate_diff(tp[mp], f["nx_day"][tp[mp], jp[mp]].astype(float),
                           tq[mq], f["nx_day"][tq[mq], jq[mq]].astype(float), rng)
            gp, gq = f["nx_gap"][tp[mp], jp[mp]], f["nx_gap"][tq[mq], jq[mq]]
            td.append({"ma": n, "period": name, **ep,
                       "day_rate_p": dy.get("rate_p"), "day_rate_q": dy.get("rate_q"),
                       "day_diff": dy.get("diff"), "day_lo": dy.get("lo"), "day_hi": dy.get("hi"),
                       "gap_median_p": float(np.nanmedian(gp)) if np.isfinite(gp).any() else None,
                       "gap_median_q": float(np.nanmedian(gq)) if np.isfinite(gq).any() else None})
        # ── e: 평균선 이탈 청산 ──
        rows_e = []
        for t, j in zip(tp, jp):
            r20, r60 = Rn[20][t, j], Rn[60][t, j]
            if np.isnan(r20) or np.isnan(r60):
                continue
            rows_j, o, _, _, c, _ = own[j]
            m = len(c)
            k0 = pos[t + 1, j]
            entry = float(o[k0])
            kb = int(f["nbelow"][j][k0])
            if kb < 0:
                kx, px, cens = m - 1, float(c[m - 1]), 1.0
            elif kb + 1 < m:
                kx, px, cens = kb + 1, float(o[kb + 1]), 0.0
            else:
                kx, px, cens = kb, float(c[kb]), 1.0
            if cb[rows_j[kx], j] - cb[rows_j[k0], j] > 0:
                info["rule_skipped"] += 1
                continue
            k60 = int(np.searchsorted(rows_j, t + CAP))
            if k60 >= m:
                k60 = m - 1
            if 0 <= kb < k60:
                kx2, px2 = kb + 1, float(o[kb + 1])
            else:
                kx2, px2 = k60, float(c[k60])
                if abs((px2 / entry - 1.0) * 100.0 - COST - r60) > 1e-6:
                    info["rule_mismatch"] += 1
            rows_e.append({"t": int(t), "regime": labarr[t], "r20": r20, "r60": r60,
                           "ru": (px / entry - 1.0) * 100.0 - COST, "du": int(rows_j[kx] - rows_j[k0] + 1),
                           "cens": cens, "rc": (px2 / entry - 1.0) * 100.0 - COST,
                           "dc": int(rows_j[kx2] - rows_j[k0] + 1),
                           "stopc": float(0 <= kb < k60)})
        e = pd.DataFrame(rows_e)
        for name, i0, i1 in pidx:
            for r in REGS:
                s = e[(e["t"] >= i0) & (e["t"] < i1)] if len(e) else e
                if len(s) and r != "전체":
                    s = s[s["regime"] == r]
                for var, col, dcol in (("20일 보유", "r20", None), ("60일 보유", "r60", None),
                                       ("이탈 청산·한도 없음", "ru", "du"), ("이탈 청산·60일 한도", "rc", "dc")):
                    row = {"ma": n, "period": name, "regime": r, "variant": var,
                           **RB.desc(s[col].to_numpy(dtype=float) if len(s) else np.array([]))}
                    if row["n"]:
                        row["days_mean"] = float(s[dcol].mean()) if dcol else float(col[1:])
                        row["days_median"] = float(s[dcol].median()) if dcol else float(col[1:])
                        if var.endswith("한도 없음"):
                            row["censored"] = float(s["cens"].mean() * 100)
                        if var.endswith("60일 한도"):
                            row["exited_by_rule"] = float(s["stopc"].mean() * 100)
                    te.append(row)

    # ── 판정 ──
    da, dy_, dd_ = pd.DataFrame(ta), pd.DataFrame(ty), pd.DataFrame(td)
    names = [p[0] for p in pidx]
    verdicts = []
    for sub in SUBS:
        for n in MAS:
            for h in A.HORIZONS:
                g = da[(da["ma"] == n) & (da["h"] == h) & (da["sub"] == sub) & (da["regime"] == "전체")].set_index("period")
                yy = dy_[(dy_["ma"] == n) & (dy_["h"] == h) & (dy_["sub"] == sub)]
                d_ = dd_[dd_["ma"] == n].set_index("period")

                def pos_(k, nm):
                    v = g.loc[nm].get(f"{k}_diff")
                    return bool(g.loc[nm, "n"] and v is not None and v == v and v > 0)
                pos_y = int((yy["c"] > 0).sum())
                v1 = [all(pos_("a", nm) for nm in names), all(pos_("c", nm) for nm in names),
                      bool(pos_("c", late) and g.loc[late, "c_lo"] > 0), pos_y >= 4]
                f1 = [lbl for ok, lbl in zip(v1, ("a 두 기간 양수", "c 두 기간 양수", "뒤 기간 c 구간", "연도 4/5")) if not ok]
                d_ok = all(bool(d_.loc[nm].get("rate_p") is not None and d_.loc[nm, "rate_p"] > d_.loc[nm, "rate_q"])
                           for nm in names)
                v2 = [all(pos_("b", nm) for nm in names), d_ok, bool(pos_("b", late) and g.loc[late, "b_lo"] > 0)]
                f2 = [lbl for ok, lbl in zip(v2, ("b 두 기간 양수", "d P>Q 두 기간", "뒤 기간 b 구간")) if not ok]
                base = {"sub": sub, "ma": n, "h": h, "pos_years_c": pos_y,
                        **{f"{nm}_{k}": g.loc[nm].get(f"{k}_{s}") for nm in names for k in "abc"
                           for s in ("diff", "lo", "hi")}}
                verdicts.append({**base, "kind": "유효", "pass": all(v1), "fail": " · ".join(f1)})
                verdicts.append({**base, "kind": "이력이 의미 있음", "pass": all(v2), "fail": " · ".join(f2)})
    return {"a": ta, "q": tq_rows, "years": ty, "d": td, "e": te, "verdict": verdicts, "info": info}


# ───────────────────────── 출력 ─────────────────────────
f = RB.f


def ci(r, k):
    return f"{f(r.get(f'{k}_diff'))} [{f(r.get(f'{k}_lo'))},{f(r.get(f'{k}_hi'))}]"


def report(res: dict, periods) -> None:
    da, dq, dy_, dd_, de, vd = (pd.DataFrame(res[k]) for k in ("a", "q", "years", "d", "e", "verdict"))
    names = [p[0] for p in periods]
    for sub in SUBS:
        print(f"\n════════ {sub} ════════")
        print("[a·b·c] 평균선 h 기간 국면 | n 평균 가운데 오른% −10%닿음% | a 전종목 대비 [구간] | b Q 대비 [구간] (n) "
              "| c 같은 10분위 대비 [구간] | 날짜가중 a/b/c")
        for r in da[da["sub"] == sub].to_dict("records"):
            if not r.get("n"):
                continue
            print(f"{r['ma']}일선 {r['h']:>2} {r['period']} {r['regime']:<3} | {r['n']:>6} {f(r['mean'])} {f(r['median'])} "
                  f"{f(r['up'], '.1f')} {f(r['touch10'], '.1f')} | {ci(r, 'a')} | {ci(r, 'b')} ({f(r.get('b_n'), '.0f')}) "
                  f"| {ci(r, 'c')} | {f(r.get('a_day_weighted'))}/{f(r.get('b_day_weighted'))}/{f(r.get('c_day_weighted'))}")
        print("[연도별 — 뒤 기간 1~5년차] 평균선 h | 차이 a / b / c (c 표본)")
        for n in MAS:
            for h in A.HORIZONS:
                g = dy_[(dy_["ma"] == n) & (dy_["h"] == h) & (dy_["sub"] == sub)].sort_values("year")
                print(f"{n}일선 {h:>2} | " + " | ".join(
                    f"{f(r['a'])} / {f(r['b'])} / {f(r['c'])} ({int(r['c_n'])})" for r in g.to_dict("records")))
        print("[판정]")
        g = vd[vd["sub"] == sub]
        for kind in ("유효", "이력이 의미 있음"):
            q = g[g["kind"] == kind]
            print(f"— {kind}: {len(q)}칸 중 통과 {int(q['pass'].sum())}칸")
            for r in q.to_dict("records"):
                print(f"  {r['ma']}일선 · {r['h']}일 | {'통과' if r['pass'] else '미통과(' + r['fail'] + ')'}"
                      + (f" | c 양수 연도 {r['pos_years_c']}/5" if kind == "유효" else ""))
    print("\n[Q 첫 사건] 평균선 h 기간 국면 | n 평균 가운데 오른% −10%닿음%")
    for r in dq.to_dict("records"):
        if r.get("n"):
            print(f"{r['ma']}일선 {r['h']:>2} {r['period']} {r['regime']:<3} | {r['n']:>6} {f(r['mean'])} {f(r['median'])} "
                  f"{f(r['up'], '.1f')} {f(r['touch10'], '.1f')}")
    print("\n[d] 다음에 닿았을 때 지킨 비율 — 평균선 기간 | P% (n) Q% (n) 차이 [구간] | 첫날 기준 P% Q% 차이 [구간] "
          "| 다음 닿음까지 봉 수 가운데 P / Q")
    for r in dd_.to_dict("records"):
        print(f"{r['ma']}일선 {r['period']} | {f(r.get('rate_p'), '.1f')} ({r.get('n_p')}) {f(r.get('rate_q'), '.1f')} "
              f"({r.get('n_q')}) {f(r.get('diff'))} [{f(r.get('lo'))},{f(r.get('hi'))}] | {f(r.get('day_rate_p'), '.1f')} "
              f"{f(r.get('day_rate_q'), '.1f')} {f(r.get('day_diff'))} [{f(r.get('day_lo'))},{f(r.get('day_hi'))}] "
              f"| {f(r.get('gap_median_p'), '.0f')} / {f(r.get('gap_median_q'), '.0f')}")
    print("\n[e] 평균선 이탈 청산 (P 첫 사건 · 같은 사건) — 평균선 기간 국면 방식 | n 평균 가운데 오른% 하위10% "
          "| 평균 보유일 (가운데) | 미청산% / 이탈로 판 비율%")
    for r in de.to_dict("records"):
        if r.get("n"):
            print(f"{r['ma']}일선 {r['period']} {r['regime']:<3} {r['variant']:<12} | {r['n']:>6} {f(r['mean'])} "
                  f"{f(r['median'])} {f(r['up'], '.1f')} {f(r['p10'])} | {f(r.get('days_mean'), '.1f')} "
                  f"({f(r.get('days_median'), '.0f')}) | {f(r.get('censored'), '.1f')} / {f(r.get('exited_by_rule'), '.1f')}")


# ───────────────────────── 구현 검사 (성적을 보지 않는다) ─────────────────────────
def selftest() -> int:
    # 손으로 만든 예: 20일선, 닿음 묶음 4회(3회 지킴 · 1회 실패) → 75% → 잘 지키는 종목
    n = 20
    m = 200
    c = 1000.0 + np.arange(m) * 2.0                       # 꾸준히 오름 → 평균선 상승, 평균선은 종가보다 19 낮음
    l = c - 5.0                                            # 평소 저가는 평균선 × 1.01 보다 높다
    ma = np.array([c[k - 19:k + 1].mean() if k >= 19 else np.nan for k in range(m)])
    for k in (90, 91, 110, 130):                           # 닿고 지킴 (90·91 은 한 묶음)
        l[k] = ma[k] * 1.005
    l[150] = ma[150] * 0.99                                # 닿고
    c2 = c.copy()
    r = ma_one(l, c2, n)
    i, count, failed, rising = r["count"]
    k = 160
    assert count[i == k][0] == 4 and failed[i == k][0] == 0 and rising[i == k][0]
    l[k] = ma[k] * 1.0
    r = ma_one(l, c2, n)
    assert r["P"][k] and not r["Q"][k] and not r["P"][k - 1]
    assert r["nx_gap"][130] == 20 and r["nx_ep"][130] == 1.0 and r["nx_gap"][90] == 20   # 90 의 다음 묶음은 110
    assert np.isnan(r["nx_ep"][k])                         # 160 뒤에는 새 묶음이 없다
    # 묶음 2회뿐 → Q
    l3 = c - 5.0
    for kk in (110, 130, 160):
        l3[kk] = ma[kk]
    r3 = ma_one(l3, c2, n)
    assert r3["Q"][160] and not r3["P"][160]
    # 정의를 그대로 옮긴 느린 계산과 대조 (난수 시세)
    rng = np.random.default_rng(11)
    n_cmp = n_p = n_q = 0
    for q_ in range(30):
        m = 420
        dr, vol = ((0.0008, 0.02), (0.003, 0.012), (0.005, 0.01))[q_ % 3]     # 횡보 · 완만한 상승 · 강한 상승
        c = 5000 * np.exp(np.cumsum(rng.normal(dr, vol, m)))
        l = c * (1 - np.abs(rng.normal(0, 0.012, m)))
        for n in MAS:
            r = ma_one(l, c, n)
            i, count, failed, rising = r["count"]
            below = np.array([(k >= n - 1) and c[k] < c[k - n + 1:k + 1].mean() for k in range(m)])
            pick = np.unique(np.r_[rng.choice(i, 40, replace=False), np.flatnonzero(r["P"])[:25],
                                   np.flatnonzero(r["Q"])[:25]])
            for k in pick:
                cnt, bad, rise, tch, hld = naive_state(l, c, n, int(k))
                q = int(k) - i[0]
                assert (count[q], failed[q], bool(rising[q])) == (cnt, bad, bool(rise)), (n, k)
                well = rise and cnt >= 3 and (cnt - bad) / cnt >= 0.75
                assert r["P"][k] == bool(well and hld) and r["Q"][k] == bool(rise and hld and not well)
                nb = next((x for x in range(int(k), m) if below[x]), -1)
                assert r["nbelow"][k] == nb
                n_cmp += 1
                n_p += int(r["P"][k])
                n_q += int(r["Q"][k])
    assert n_p > 20 and n_q > 20
    # 비율 차이
    rd = rate_diff(np.array([1, 1, 2, 3]), np.array([1.0, 1.0, 0.0, 1.0]), np.array([1, 2, 3, 3]),
                   np.array([0.0, 1.0, 0.0, np.nan]), np.random.default_rng(0))
    assert rd["n_p"] == 4 and rd["n_q"] == 3 and abs(rd["rate_p"] - 75.0) < 1e-9 and abs(rd["diff"] - (75 - 100 / 3)) < 1e-9
    # 가짜 데이터 전체 예행
    cal, O, H, L, C, V, shares, lab = RB.synth()
    brk = np.zeros(C.shape, dtype=bool)
    PR = RB.prepare(cal, O, H, L, C, V, shares, brk)
    FE = build(PR["own"], PR["pos"], *C.shape)
    for n in MAS:
        assert not (FE[n]["P"] & FE[n]["Q"]).any() and FE[n]["P"].any() and FE[n]["Q"].any()
    periods = (("앞 기간", cal[320], cal[520]), ("뒤 기간", cal[520], "9999-12-31"))
    ys = tuple(cal[i] for i in (520, 575, 630, 685, 740))
    res = measure(cal, lab, PR, FE, brk, periods, ys, np.random.default_rng(A.SEED))
    assert res["info"]["rule_mismatch"] == 0
    da, de = pd.DataFrame(res["a"]), pd.DataFrame(res["e"])
    assert (da[(da["sub"] == "P") & (da["regime"] == "전체")]["n"] > 0).all()
    q = de[(de["regime"] == "전체") & (de["variant"] == "이탈 청산·60일 한도")]
    assert (q["days_mean"] <= 62).all() and (q["n"] > 0).all()
    assert len(res["verdict"]) == 24
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        report(res, periods)
    print(f"구현 검사 통과 (손 예제 · 정의 그대로 계산과 {n_cmp}건 일치(P {n_p} · Q {n_q}) · 비율 차이 · 가짜 데이터 전체 예행)")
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
    FE = build(PR["own"], PR["pos"], T, N)
    res = measure(cal, lab, PR, FE, brk, RB.PERIODS, RB.YEAR_STARTS, np.random.default_rng(A.SEED))
    for name in ("a", "q", "years", "d", "e", "verdict"):
        pd.DataFrame(res[name]).to_csv(OUT / f"{name}.csv", index=False)
    info = {**res["info"], "calendar": [cal[0], cal[-1]], "tickers": N, "cost": COST,
            "periods": [list(p) for p in RB.PERIODS], "year_blocks": list(RB.YEAR_STARTS)}
    (OUT / "summary.json").write_text(json.dumps(info, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False, indent=1, default=float))
    report(res, RB.PERIODS)
    return 0


if __name__ == "__main__":
    raise SystemExit(selftest() if "--selftest" in sys.argv else main())
