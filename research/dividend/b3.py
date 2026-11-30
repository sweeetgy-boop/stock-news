# -*- coding: utf-8 -*-
"""[연구 전용] B3 "고배당 적립" 조사 — 2026-11-20 고정 조건. **한 번만 측정한다.**

운영 코드는 이 파일을 부르지 않는다. 운영 DB 도 읽지 않는다(업종만 아침 사본에서 읽는다).
자료   가격  data/research/prices_adj.db (네이버 수정주가 · 2018-01-02 ~ 2026-11-19 · 상장 2,563 +
             2021-11 이후 상장폐지 155종목. **2021-11 이전에 상장폐지된 종목은 없다 = 생존 편향**)
       배당  DART alotMatter(사업보고서) — 주당 현금배당금(보통주) · 현금배당성향 · 현금배당수익률
       접수일 DART list.json(사업보고서 A001) — (회사, 결산 연월)별 가장 이른 접수일
       영업이익 DART fnlttMultiAcnt — 그해 보고서의 당기 값(연결 우선, 없으면 별도)
       기준일·지급일 예탁결제원 SEIBro 배당내역(건별 배정 기준일 · 지급 개시일 · 주당 현금)
       받는 규칙은 fetch.py · fetch2.py · seibro.py 머리말.

측정 규약 — 측정 전에 고정 (결과를 보고 바꾸지 않는다)
[달력] 2019-01 ~ 2026-11 의 매월: 판정일 = 그달 첫 거래일(종가까지의 자료로 고름),
       매수일 = 그 다음 거래일 시가. 95개월.
[공시 시점] 사업연도 자료는 그 사업보고서의 **가장 이른 접수일이 판정일보다 앞(전날까지)** 일 때부터 쓴다.
       판정일의 "최근 사업연도 L" = 그때까지 접수된 사업보고서 중 결산 연월이 가장 늦은 것.
       L 의 배당 자료가 없으면(못 받음·응답 없음) 그 종목은 그달 배당 순위에서 빠진다.
       L−1·L−2 는 결산 연월이 1년·2년 앞인 값(뒤 연도 보고서의 전기·전전기 칸 = 정정이 반영됐을 수 있음).
[대상] "운영 배제 통과" = base.py 의 가격 재현분(시총 1,000억 근사 · 252봉 · 거래정지 흔적 · 동전주 ·
       판정일 봉 있음). 관리종목·감사의견 등은 재현 못 함.
[수정 계수] 가격이 수정주가라서 주당 배당금(당시 주식 수 기준)을 오늘 주식 수 기준으로 바꾼다.
       사업연도별 r = (주당 배당금 ÷ 회사가 적은 현금배당수익률) ÷ 수정종가 기준가.
         기준가 = 그 종목의 봉 중 (결산 배당 기준일 이전 마지막 거래일 − 2거래일) 까지의 마지막 5봉 종가 평균.
         결산 배당 기준일 = SEIBro 에서 결산일 −5일 ~ +105일 사이 가장 이른 현금배당 건의 기준일(없으면 결산일).
         2017 사업연도는 가격이 2018-01-02 부터라 첫 5봉 평균으로 대신한다.
         r 은 주당 배당금 > 0 이고 적힌 수익률 ≥ 0.2% 이고 기준가가 있을 때만 정의.
       회사가 적은 수익률이 틀린 경우(액면 기준 배당률을 적은 회사 등)가 있어서 **의심스러우면 배당이 작아지는
       쪽**으로 정한다:
         1/1.2 ≤ r ≤ 1.2 → f = 1.   r > 1.2 → f = r (분할·무상증자 등. 배당이 작아지는 쪽이라 그대로 받는다).
         r < 1/1.2 (병합·감자·인적분할이면 배당이 커지는 쪽) → 다른 자료가 뒷받침할 때만 f = r, 아니면 f = 1.
           뒷받침 = g(그 연도 액면가 ÷ 그 종목의 가장 최근 보고서 액면가)와 r 의 비가 1.2배 이내, 또는
                   q(최근 상장주식수 ÷ (현금배당금총액 ÷ 주당 배당금))와 r 의 비가 1.5배 이내.
         r 이 정의되지 않는 연도 → 그 종목에서 결산일이 가장 가까운 '정의된 연도'의 f(같은 거리면 뒤 연도)에
           두 연도의 액면가 비(g ÷ g′)를 곱한 값. 정의된 연도가 하나도 없으면 g > 1.2 일 때 g, 아니면 1.
       수정 주당 배당금 = 주당 배당금 ÷ f.
       → 20% 이내 무상증자는 고치지 못한다(배당 최대 20% 과대). 2017 이전 변동은 2017 계수를 따른다.
[배당수익률] 수정 주당 배당금(L) ÷ 판정일 수정종가. **30% 초과는 자료 오류로 보고 그달 순위에서 뺀다.**
[감액] 연속한 두 연도 a→b: 두 계수가 모두 1 이면 주당 배당금(b) < 주당 배당금(a),
       아니면 수정 주당 배당금(b) < 0.95 × 수정 주당 배당금(a).
[A3 조건] ① 대상 통과 ② L·L−1·L−2 주당 현금배당금 모두 > 0 (셋 다 자료 있음) ③ L−2→L−1, L−1→L 감액 없음
       ④ 0 < 현금배당성향(L · 연결 우선) ≤ 80 (값 없음·음수는 불통과) ⑤ 영업이익(L) > 0
          영업이익 출처 순서: ㉠ fnlttMultiAcnt(주요계정)의 그해 당기 값 ㉡ 주요계정에 영업이익이 없는 회사(주로
          금융업)는 fnlttSinglAcntAll(전체 재무제표 · 2019·2022·2025 보고서의 당기·전기·전전기)에서 받은 값
          ㉢ 둘 다 없으면 **(연결)당기순이익(alotMatter)의 부호로 대신**(근사 · 건수를 적는다). 셋 다 없으면 불통과.
       ⑥ 판정일 종가 ≥ 0.5 × 최근 250 시장 거래일(판정일 포함) 고가의 최고값(봉 120개 미만이면 불통과.
          2019-01 은 자료 시작 때문에 245일)
       배당수익률 높은 순(같으면 종목코드 순) 상위 10. 한 업종 최대 3종목, 넘으면 다음 순위.
       업종 = 오늘 아침 운영 사본의 현재 업종(과거 업종 근사). 업종 모르는 종목은 제한 없음.
       통과 종목이 10개 미만이면 있는 만큼만 산다(그달 100만 원을 그 수로 나눔).
[적립] 매월 100만 원을 고른 종목에 똑같이 나눠 매수일 시가에 산다. 매수일에 봉이 없는 종목은 빼고
       나머지에 나눈다(대체 종목 없음). 주식 수 = 금액 ÷ (시가 × 1.0025). 소수 주 허용. 팔지 않는다.
       평가 = 마지막 거래 종가(상장폐지·정지 종목 포함) × 주식 수. 마지막 날 2026-11-19.
[배당 현금] 사업연도별 총액은 DART 의 수정 주당 배당금, 시점은 SEIBro 건별 기준일·지급일.
       SEIBro 현금배당 건(보통주, 주당 현금 > 0)을 사업연도에 붙인다: 결산일 −5일 ~ +84일 = 그 연도 결산배당,
       +85 ~ +105일 = 같은 종목에 −5 ~ +84일 건이 있으면 다음 연도 분기배당·없으면 그 연도 결산배당,
       그 밖 = 그 날짜가 속한 사업연도의 분기·중간배당. 한 사업연도 안에서 건별 금액 비율대로 DART 주당
       배당금을 나눈다. 붙은 건이 없으면 기준일 = 결산일, 지급일 = 결산일 + 110일 한 건으로 본다.
       DART 주당 배당금이 0 인데 SEIBro 건이 있으면 DART 를 따른다(0원). DART 자료가 없는 연도는
       SEIBro 금액 ÷ (가장 가까운 연도의 f) 를 쓴다.
       받을 자격 = (기준일 이전 마지막 거래일 − 2거래일) 까지 산 주식. 지급일(휴일이면 다음 거래일)에
       주식 수 × 주당 × (1 − 0.154) 가 현금으로 쌓인다(재투자 안 함 · 이자 없음).
       지급일이 지급일 칸에 없으면 기준일 + 110일. 2026-11-19 뒤 지급분은 세지 않는다(따로 적음).
[지표] 넣은 돈 · 주식 평가액 · 받은 세후 배당(합계 · 지급 연도별) · 합계(평가액 + 배당 현금)
       연 배당률 = 그해 받은 세후 배당 ÷ 그해 말 누적 넣은 돈 (참고: ÷ 그해 일평균 누적 넣은 돈).
                  최근 12개월(2025-11-20 ~ 2026-11-19) 받은 배당 ÷ 현재 넣은 돈.
       최대 낙폭 = 기준가 방식(넣는 돈의 효과를 뺀 일별 수익률 지수; 자산 = 평가액 + 배당 현금)의 고점 대비
                  최대 하락. 참고로 (자산 ÷ 누적 넣은 돈) 비율의 최대 하락도 적는다.
       연 환산 수익률(돈 넣은 날 기준 내부수익률), 종목 수(끝에 보유), 업종별 비중(평가액 기준).
[비교] 코스피: 같은 날 같은 돈으로 코스피 지수를 삼(지수는 종가만 있어 **매수일 종가**, 비용 0.25%,
              **배당 없음 = 가격 지수**).
       조건 없는 상위 10: 대상 통과 종목 중 배당수익률 상위 10(A3 조건 ②~⑥ 과 업종 제한 없음).
       대상 전체: 그달 대상 통과 종목 전부를 똑같이 나눠 삼.
[그만 사는 규칙] "계속 샀을 때" = 위 A3 그대로(걸렸던 종목도 다시 상위 10에 들면 삼).
       "사지 않았을 때" = 한 번이라도 산 종목이 그 뒤 어느 판정일에 아래 중 하나에 걸리면 그 뒤로는 영영
       사지 않고 다음 순위로 채운다(가진 주식은 그대로 둠).
       ㉮ L 의 주당 배당금이 0 이거나 L−1→L 감액 ㉯ 영업이익(L · ⑤ 와 같은 출처 순서) < 0 ㉰ 배당성향(L) > 100
       ㉱ 판정일 종가 < 0.5 × 250일 고가 최고값. 값이 없으면 걸리지 않은 것으로 본다.
[두 배 매수 · 참고] A3 로 고른 종목 중, 그달 배당수익률 ≥ 1.3 × (그 종목의 이전 판정일 배당수익률 가운데 값 ·
       직전 최대 60개월 · **36개월 이상 있을 때만** — 자료가 2019-01 부터라 2022-01 부터 작동) 인 종목은
       그 종목 몫을 두 배로 산다(그달 넣는 돈이 그만큼 늘어난다).
[기준일을 옮긴 회사] SEIBro 의 결산 현금배당 건(위 붙이는 규칙)에서 기준일이 결산일보다 4일 이상 뒤인 것 =
       "옮김". 2023·2024·2025 사업연도(최근 3개) 중 한 번이라도 옮긴 상장(유가·코스닥) 보통주 회사 수.

사용:  b3.py --selftest   (가짜 자료로 구현 검사 · 성적을 보지 않는다)
       b3.py              (측정 1회 → data/research/dividend/summary.json · picks.csv)
"""
from __future__ import annotations

import calendar
import json
import sqlite3
import sys
from collections import defaultdict
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import base as B  # noqa: E402

MONTHLY = 1_000_000.0
COST = 0.0025
TAX = 0.154
TOPN = 10
SECTOR_MAX = 3
MAX_YIELD = 0.30
PAYOUT_MAX = 80.0
HIGH_N, HIGH_MIN, HIGH_RATIO = 250, 120, 0.5
BAND = 1.2
CUT_TOL = 0.95
MIN_REP_YIELD = 0.2
G_TOL, Q_TOL = 1.2, 1.5
PAY_LAG = 110
DBL_MULT, DBL_WIN, DBL_MIN = 1.3, 60, 36
LAST12_FROM = "2025-11-20"


# ───────────────────────── 날짜 도우미 ─────────────────────────
def pe_end(pe: str) -> str:
    y, m = int(pe[:4]), int(pe[5:7])
    return f"{y}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}"


def pe_shift(pe: str, years: int) -> str:
    return f"{int(pe[:4]) + years}-{pe[5:7]}"


def add_days(d: str, n: int) -> str:
    return (pd.Timestamp(str(d)) + pd.Timedelta(days=n)).strftime("%Y-%m-%d")


def ile(days: np.ndarray, d: str) -> int:
    return int(np.searchsorted(days, d, side="right")) - 1


def ige(days: np.ndarray, d: str) -> int:
    return int(np.searchsorted(days, d, side="left"))


# ───────────────────────── 배당 자료 가공 ─────────────────────────
def assign_events(evs, setmm: int):
    """SEIBro 건 [(rec, pay, amt)] → {결산 연월 pe: [(rec, pay, amt, kind)]}. kind = 'final'|'interim'."""
    out = defaultdict(list)
    recs = [e[0] for e in evs]
    for rec, pay, amt in evs:
        y = int(rec[:4])
        cands = [f"{yy}-{setmm:02d}" for yy in (y - 1, y, y + 1)]
        hit = None
        for pe in cands:
            E = pe_end(pe)
            if add_days(E, -5) <= rec <= add_days(E, 105):
                hit = pe
                break
        if hit is not None:
            E = pe_end(hit)
            if rec <= add_days(E, 84):
                out[hit].append((rec, pay, amt, "final"))
                continue
            lo, hi = add_days(E, -5), add_days(E, 84)
            if any(lo <= r <= hi for r in recs):
                out[pe_shift(hit, 1)].append((rec, pay, amt, "interim"))
            else:
                out[hit].append((rec, pay, amt, "final"))
            continue
        for pe in cands:                                # 그 날짜가 속한 사업연도
            if rec <= pe_end(pe):
                out[pe].append((rec, pay, amt, "interim"))
                break
    return out


def ref_price(col: np.ndarray, days: np.ndarray, rec: str, db_start_ok: bool = True):
    """기준가: (rec 이전 마지막 거래일 − 2) 까지의 그 종목 마지막 5봉 종가 평균."""
    i = ile(days, rec) - 2
    if i < 0:
        if rec >= add_days(days[0], -40):               # 자료 시작 직전 결산(2017) → 첫 5봉
            seg = col[:30]
            seg = seg[~np.isnan(seg)][:5]
            return float(seg.mean()) if len(seg) else None
        return None
    seg = col[max(0, i - 29):i + 1]
    seg = seg[~np.isnan(seg)][-5:]
    return float(seg.mean()) if len(seg) else None


def _near(x, y, tol):
    return x is not None and y is not None and x > 0 and y > 0 and (1 / tol) <= x / y <= tol


def set_factors(fy_t: dict, ev_by_pe: dict, col: np.ndarray, days: np.ndarray, shares_now=None):
    """사업연도별 r · g · q · f · dps_adj 를 채운다(머리말 [수정 계수])."""
    pars = [(pe, r.get("par")) for pe, r in fy_t.items() if r.get("par") and r["par"] > 0]
    par_now = max(pars)[1] if pars else None
    defined = []
    for pe, rec in fy_t.items():
        rec["r"] = None
        rec["g"] = (rec["par"] / par_now) if (par_now and rec.get("par") and rec["par"] > 0) else None
        rec["q"] = None
        if shares_now and rec.get("tot") and rec["tot"] > 0 and rec["dps"] and rec["dps"] > 0:
            rec["q"] = shares_now / (rec["tot"] * 1e6 / rec["dps"])
        E = pe_end(pe)
        fin = sorted(e[0] for e in ev_by_pe.get(pe, []) if e[3] == "final")
        rdate = fin[0] if fin else E
        rec["rec_ref"] = rdate
        if rec["dps"] and rec["dps"] > 0 and rec.get("yld") and rec["yld"] >= MIN_REP_YIELD:
            p = ref_price(col, days, rdate)
            if p and p > 0:
                rec["r"] = (rec["dps"] / (rec["yld"] / 100.0)) / p
                defined.append(pe)
    for pe, rec in fy_t.items():
        r = rec["r"]
        if r is None:
            continue
        if 1 / BAND <= r <= BAND:
            rec["f"], rec["fk"] = 1.0, "1"
        elif r > BAND:
            rec["f"], rec["fk"] = r, "r>"
        elif _near(r, rec["g"], G_TOL) or _near(r, rec["q"], Q_TOL):
            rec["f"], rec["fk"] = r, "r<확인"
        else:
            rec["f"], rec["fk"] = 1.0, "r<미확인"
    for pe, rec in fy_t.items():
        if rec["r"] is None:
            if defined:
                k = min(defined, key=lambda q_: (abs(pd.Period(q_, "M").ordinal - pd.Period(pe, "M").ordinal), -pd.Period(q_, "M").ordinal))
                f = fy_t[k]["f"]
                if rec["g"] and fy_t[k]["g"]:
                    f = f * rec["g"] / fy_t[k]["g"]
                rec["f"], rec["fk"] = f, "이웃"
            elif rec["g"] and rec["g"] > BAND:
                rec["f"], rec["fk"] = rec["g"], "액면"
            else:
                rec["f"], rec["fk"] = 1.0, "없음"
    for rec in fy_t.values():
        rec["dps_adj"] = (rec["dps"] / rec["f"]) if rec["dps"] is not None else None


def near_f(fy_t: dict, d: str) -> float:
    c = [(abs((pd.Timestamp(pe_end(pe)) - pd.Timestamp(d)).days), pe) for pe, r in fy_t.items() if r.get("r") is not None]
    return fy_t[min(c)[1]]["f"] if c else 1.0


def build_ledger(fy_t: dict, ev_by_pe: dict, stats: dict):
    """[(기준일, 지급일, 수정 주당 현금)] — 총액은 DART, 시점은 SEIBro."""
    led = []
    for pe in sorted(set(fy_t) | set(ev_by_pe)):
        rec = fy_t.get(pe)
        evs = ev_by_pe.get(pe, [])
        E = pe_end(pe)
        if rec is not None and rec["dps"] is not None:
            if rec["dps"] > 0:
                if evs:
                    tot = sum(e[2] for e in evs)
                    stats["fy_with_events"] += 1
                    if abs(tot / rec["dps"] - 1) <= 0.02:
                        stats["fy_sum_match"] += 1
                    for r_, p_, a_, _ in evs:
                        led.append((r_, p_ or add_days(r_, PAY_LAG), rec["dps_adj"] * a_ / tot))
                else:
                    stats["fy_synthetic"] += 1
                    led.append((E, add_days(E, PAY_LAG), rec["dps_adj"]))
            elif evs:
                stats["fy_dart_zero_seibro_paid"] += 1
        elif evs:
            stats["fy_seibro_only"] += 1
            for r_, p_, a_, _ in evs:
                led.append((r_, p_ or add_days(r_, PAY_LAG), a_ / near_f(fy_t, r_)))
    return sorted(led)


def is_cut(a: dict, b: dict) -> bool:
    if a["f"] == 1.0 and b["f"] == 1.0:
        return b["dps"] < a["dps"]
    return b["dps_adj"] < CUT_TOL * a["dps_adj"]


# ───────────────────────── 세계(자료 묶음) ─────────────────────────
class World:
    """C·O·H(일×종목), days, md[(월, 판정일, 매수일)], elig(판정일×종목), fy{t:{pe:rec}},
    filed{t:[(접수일, pe)]}, ledger{t:[(rec,pay,cash)]}, sector{t:업종}, kospi(Series)."""

    def __init__(self, C, O, H, md, elig, fy, filed, ledger, sector, kospi):
        self.C, self.O, self.H = C, O, H
        self.days = np.array(C.index)
        self.tk = list(C.columns)
        self.pos = {t: i for i, t in enumerate(self.tk)}
        self.md, self.elig, self.fy, self.filed, self.ledger, self.sector, self.kospi = md, elig, fy, filed, ledger, sector, kospi
        self.Cv, self.Ov, self.Hv = C.values, O.values, H.values
        self.Cff = C.ffill().fillna(0.0).values


def snapshot(w: World, d1: str) -> dict:
    """판정일 d1 의 종목별 자료. {t: dict(elig, yld, ok3, nocut, payout, opinc, hi_ok, trig…)}"""
    i = ile(w.days, d1)
    lo = max(0, i - HIGH_N + 1)
    blk = w.Hv[lo:i + 1]
    cnt = (~np.isnan(blk)).sum(axis=0)
    with np.errstate(all="ignore"):
        hi = np.where(cnt >= HIGH_MIN, np.nanmax(np.where(np.isnan(blk), -np.inf, blk), axis=0), np.nan)
    close = w.Cv[i]
    el = w.elig.loc[d1]
    snap = {}
    for t in w.tk:
        k = w.pos[t]
        c = close[k]
        s = {"elig": bool(el.get(t, False)), "close": c, "yld": None, "a3": False, "trig": None, "L": None, "has": False}
        hi_ok = (not np.isnan(c)) and (not np.isnan(hi[k])) and c >= HIGH_RATIO * hi[k]
        hi_bad = (not np.isnan(c)) and (not np.isnan(hi[k])) and c < HIGH_RATIO * hi[k]
        fl = w.filed.get(t)
        fyt = w.fy.get(t, {})
        L = None
        if fl:
            pes = [pe for rd, pe in fl if rd < d1]
            if pes:
                L = max(pes)
        s["L"] = L
        r0 = fyt.get(L) if L else None
        if r0 is not None and r0["dps"] is not None:
            s["has"] = True
            r1, r2 = fyt.get(pe_shift(L, -1)), fyt.get(pe_shift(L, -2))
            if not np.isnan(c) and c > 0:
                y = r0["dps_adj"] / c
                s["yld_raw"] = y
                if y <= MAX_YIELD:
                    s["yld"] = y
            ok3 = all(r is not None and r["dps"] is not None and r["dps"] > 0 for r in (r0, r1, r2))
            nocut = ok3 and not is_cut(r2, r1) and not is_cut(r1, r0)
            po, oi = r0.get("payout"), r0.get("opinc")
            s["a3"] = bool(s["elig"] and ok3 and nocut and po is not None and 0 < po <= PAYOUT_MAX
                           and oi is not None and oi > 0 and hi_ok and s["yld"] is not None and s["yld"] > 0)
            trig = []
            if r0["dps"] == 0 or (r1 is not None and r1["dps"] is not None and r1["dps"] > 0 and r0["dps"] > 0 and is_cut(r1, r0)):
                trig.append("배당")
            if oi is not None and oi < 0:
                trig.append("적자")
            if po is not None and po > 100:
                trig.append("성향")
            if hi_bad:
                trig.append("반토막")
            s["trig"] = trig or None
            s["opsrc"] = r0.get("opsrc")
        elif hi_bad:
            s["trig"] = ["반토막"]
        snap[t] = s
    return snap


def pick_a3(w: World, snap: dict, banned=frozenset()):
    c = sorted((t for t, s in snap.items() if s["a3"] and t not in banned), key=lambda t: (-snap[t]["yld"], t))
    out, per = [], defaultdict(int)
    for t in c:
        sec = w.sector.get(t)
        if sec and per[sec] >= SECTOR_MAX:
            continue
        out.append(t)
        if sec:
            per[sec] += 1
        if len(out) == TOPN:
            break
    return out


def pick_plain(w: World, snap: dict):
    c = sorted((t for t, s in snap.items() if s["elig"] and s["yld"] is not None and s["yld"] > 0), key=lambda t: (-snap[t]["yld"], t))
    return c[:TOPN]


def split_money(w: World, d2: str, picks, weights=None, base=MONTHLY):
    """매수일에 봉이 있는 종목만. {t: 금액}. weights 가 있으면 종목 몫 × weight(두 배 매수)."""
    j = ile(w.days, d2)
    ok = [t for t in picks if not np.isnan(w.Ov[j, w.pos[t]]) and w.Ov[j, w.pos[t]] > 0]
    if not ok:
        return {}
    each = base / len(ok)
    return {t: each * (weights.get(t, 1.0) if weights else 1.0) for t in ok}


# ───────────────────────── 적립 계산 ─────────────────────────
def irr(flows, end_d: str, end_v: float) -> float | None:
    if not flows:
        return None
    t1 = pd.Timestamp(end_d)
    yrs = np.array([(t1 - pd.Timestamp(d)).days / 365.25 for d, _ in flows])
    amt = np.array([a for _, a in flows])

    def f(r):
        return (amt * (1 + r) ** yrs).sum() - end_v
    lo, hi = -0.95, 3.0
    if f(lo) > 0 or f(hi) < 0:
        return None
    for _ in range(80):
        mid = (lo + hi) / 2
        if f(mid) > 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def simulate(w: World, buys, index_mode: bool = False) -> dict:
    """buys = [(매수일, {t: 금액})]. index_mode 면 코스피(종가 매수 · 배당 없음)."""
    days = w.days
    n = len(days)
    contrib = np.zeros(n)
    flows = []
    if index_mode:
        k = w.kospi.reindex(w.C.index).ffill().values
        units = np.zeros(n)
        for d2, amt in buys:
            j = ile(days, d2)
            units[j:] += amt / (k[j] * (1 + COST))
            contrib[j] += amt
            flows.append((d2, amt))
        V = units * k
        divd = np.zeros(n)
        S, cols, pending = None, [], 0.0
    else:
        cols = sorted({t for _, b in buys for t in b})
        cp = {t: i for i, t in enumerate(cols)}
        S = np.zeros((n, len(cols)))
        for d2, b in buys:
            j = ile(days, d2)
            for t, amt in b.items():
                S[j:, cp[t]] += amt / (w.Ov[j, w.pos[t]] * (1 + COST))
                contrib[j] += amt
            if b:
                flows.append((d2, sum(b.values())))
        V = (S * w.Cff[:, [w.pos[t] for t in cols]]).sum(axis=1) if cols else np.zeros(n)
        divd = np.zeros(n)
        pending = 0.0
        for t in cols:
            for rec, pay, cash in w.ledger.get(t, []):
                i = ile(days, rec) - 2
                if i < 0:
                    continue
                sh = S[i, cp[t]]
                if sh <= 0:
                    continue
                net = sh * cash * (1 - TAX)
                if pay > days[-1]:
                    pending += net
                    continue
                divd[ige(days, pay)] += net
    Dcum = divd.cumsum()
    Ccum = contrib.cumsum()
    Wv = V + Dcum
    nav = np.ones(n)
    started = False
    for i in range(n):
        if not started:
            if Ccum[i] > 0:
                started = True
                nav[i] = Wv[i] / contrib[i]
            continue
        nav[i] = nav[i - 1] * (Wv[i] - contrib[i]) / Wv[i - 1] if Wv[i - 1] > 0 else nav[i - 1]
    first = int(np.argmax(Ccum > 0)) if started else 0
    navs = nav[first:]
    mdd = float((navs / np.maximum.accumulate(navs) - 1).min()) if started else 0.0
    ratio = (Wv[first:] / Ccum[first:]) if started else np.ones(1)
    mdd_ratio = float((ratio / np.maximum.accumulate(ratio) - 1).min())
    yrs = pd.Series(days).str.slice(0, 4).values
    by_year = {}
    for y in sorted(set(yrs[first:])):
        m = yrs == y
        dv = float(divd[m].sum())
        endc = float(Ccum[m][-1])
        avgc = float(Ccum[m & (Ccum > 0)].mean()) if (m & (Ccum > 0)).any() else 0.0
        by_year[y] = {"배당": dv, "연말_넣은돈": endc, "배당률_연말": dv / endc if endc else None,
                      "배당률_일평균": dv / avgc if avgc else None}
    last12 = float(divd[days >= LAST12_FROM].sum())
    res = {"넣은돈": float(Ccum[-1]), "평가액": float(V[-1]), "배당합계": float(Dcum[-1]), "합계": float(Wv[-1]),
           "수익배수": float(Wv[-1] / Ccum[-1]) if Ccum[-1] else None, "연도별": by_year,
           "최근12개월_배당": last12, "최근12개월_배당률": last12 / float(Ccum[-1]) if Ccum[-1] else None,
           "최대낙폭_기준가": mdd, "최대낙폭_비율": mdd_ratio, "내부수익률": irr(flows, days[-1], float(Wv[-1])),
           "미지급_배당": float(pending)}
    if S is not None:
        fin = S[-1]
        vals = fin * w.Cff[-1, [w.pos[t] for t in cols]] if cols else np.zeros(0)
        res["종목수_끝"] = int((fin > 0).sum())
        sec = defaultdict(float)
        for t, v in zip(cols, vals):
            sec[w.sector.get(t) or "미상"] += float(v)
        tot = sum(sec.values()) or 1.0
        res["업종비중"] = {k_: v / tot for k_, v in sorted(sec.items(), key=lambda x: -x[1])}
        res["종목별_평가액"] = {t: float(v) for t, v in sorted(zip(cols, vals), key=lambda x: -x[1])}
        res["거래정지_또는_폐지_보유"] = [t for t in cols if np.isnan(w.Cv[-1, w.pos[t]])]
    return res


def run_all(w: World):
    """다섯 가지 적립 + 코스피. 고른 종목 기록도 돌려준다."""
    buys = {k: [] for k in ("A3", "조건없음", "전체", "A3_그만", "A3_두배")}
    picks_log = []
    banned, held_stop = set(), set()
    ban_log = []
    yhist = defaultdict(list)
    n_dbl = 0
    stat = {"달": 0, "A3_통과수": [], "수익률30초과": 0, "L자료없음": [], "A3_고른종목_영업이익출처": defaultdict(int)}
    for mi, (m, d1, d2) in enumerate(w.md):
        snap = snapshot(w, d1)
        stat["달"] += 1
        stat["A3_통과수"].append(sum(1 for s in snap.values() if s["a3"]))
        stat["수익률30초과"] += sum(1 for s in snap.values() if s["elig"] and s.get("yld_raw", 0) > MAX_YIELD)
        stat["L자료없음"].append(sum(1 for s in snap.values() if s["elig"] and not s["has"]))
        a3 = pick_a3(w, snap)
        buys["A3"].append((d2, split_money(w, d2, a3)))
        buys["조건없음"].append((d2, split_money(w, d2, pick_plain(w, snap))))
        buys["전체"].append((d2, split_money(w, d2, [t for t, s in snap.items() if s["elig"]])))
        # 그만 사는 규칙
        for t in sorted(held_stop - banned):
            tr = snap[t]["trig"]
            if tr:
                banned.add(t)
                ban_log.append((m, t, "·".join(tr)))
        a3s = pick_a3(w, snap, banned)
        b = split_money(w, d2, a3s)
        buys["A3_그만"].append((d2, b))
        held_stop |= set(b)
        # 두 배
        wts = {}
        for t in a3:
            h = [y for k, y in yhist[t] if mi - DBL_WIN <= k < mi]
            if len(h) >= DBL_MIN and snap[t]["yld"] >= DBL_MULT * float(np.median(h)):
                wts[t] = 2.0
        bd = split_money(w, d2, a3, wts)
        n_dbl += sum(1 for t in bd if wts.get(t) == 2.0)
        buys["A3_두배"].append((d2, bd))
        for t, s in snap.items():
            if s["has"] and s.get("yld_raw") is not None:
                yhist[t].append((mi, s["yld_raw"]))
        for t in a3:
            stat["A3_고른종목_영업이익출처"][snap[t].get("opsrc")] += 1
        for rk, t in enumerate(a3, 1):
            picks_log.append((m, d1, d2, "A3", rk, t, snap[t]["yld"], snap[t]["L"]))
        for rk, t in enumerate(pick_plain(w, snap), 1):
            picks_log.append((m, d1, d2, "조건없음", rk, t, snap[t]["yld"], snap[t]["L"]))
        for rk, t in enumerate(a3s, 1):
            picks_log.append((m, d1, d2, "A3_그만", rk, t, snap[t]["yld"], snap[t]["L"]))
    res = {k: simulate(w, v) for k, v in buys.items()}
    res["코스피"] = simulate(w, [(d2, MONTHLY) for _, _, d2 in w.md], index_mode=True)
    extra = {"그만_제외": ban_log, "두배_매수_건수": n_dbl, "stat": stat,
             "달별_매수종목수": {k: [len(b) for _, b in v] for k, v in buys.items()}}
    return res, picks_log, extra


# ───────────────────────── 실제 자료 읽기 ─────────────────────────
def load_world():
    import fetch as F
    C, O, H, meta, kospi = B.load_prices()
    md = B.month_dates(C.index)
    elig = B.eligible_matrix(C, B.load_shares(), [d1 for _, d1, _ in md])
    days = np.array(C.index)
    cm = F.corp_map()
    rev = {v: k for k, v in cm.items() if k in C.columns}
    with closing(sqlite3.connect(f"file:{F.RAW}?mode=ro", uri=True)) as con:
        ff = F.first_filings(con)
        al = con.execute("select corp_code,bsns_year,status,stlm_dt,rcept_no,rows from alot").fetchall()
        op = con.execute("select corp_code,bsns_year,fs_div,amount,thstrm_dt from opinc").fetchall()
        why = dict(con.execute("select why,count(*) from alot group by 1").fetchall())
        st = dict(con.execute("select status,count(*) from alot group by 1").fetchall())
    filed, avail = defaultdict(list), {}
    for corp, py, pm, rd in ff[["corp_code", "py", "pm", "rcept_d"]].itertuples(index=False):
        t = rev.get(corp)
        if t:
            pe = f"{py}-{pm:02d}"
            filed[t].append((rd, pe))
            avail[(t, pe)] = rd
    opinc = {}
    for corp, by, fs, amt, dt in op:
        t = rev.get(corp)
        v = F.num(amt)
        if not t or v is None or not dt:
            continue
        e = dt.replace(" ", "").split("~")[-1]
        pe = f"{e[:4]}-{e[5:7]}"
        if (t, pe) not in opinc or fs == "CFS":
            if fs == "CFS" or (t, pe) not in opinc:
                opinc[(t, pe)] = v
    fy = defaultdict(dict)
    kq = defaultdict(lambda: 9)
    for corp, by, status, stlm, rno, rows in al:
        t = rev.get(corp)
        if not t or status != "000":
            continue
        pe0 = stlm[:7] if stlm else f"{by}-12"
        rows = json.loads(rows)

        def val(key, common, col):
            cand = [x for x in rows if key in (x["se"] or "").replace(" ", "")]
            if common:
                c2 = [x for x in cand if not any(z in (x["stock_knd"] or "") for z in ("우선", "종류", "없는", "기타", "전환", "상환"))]
                cand = c2
            else:
                c2 = [x for x in cand if "연결" in (x["se"] or "")]
                cand = c2 or cand
            for x in cand:
                v = F.num(x[col])
                if v is not None:
                    return v
            return None if not cand else 0.0 if common else None
        for k, col in enumerate(("thstrm", "frmtrm", "lwfr")):
            pe = pe_shift(pe0, -k)
            if kq[(t, pe)] <= k:
                continue
            kq[(t, pe)] = k
            dps = val("주당현금배당금", True, col)
            fy[t][pe] = {"dps": dps, "yld": val("현금배당수익률", True, col), "payout": val("현금배당성향", False, col),
                         "opinc": opinc.get((t, pe)), "opsrc": "주요계정" if (t, pe) in opinc else None,
                         "ni": val("당기순이익", False, col), "src": by,
                         "par": val("주당액면가액", False, col), "tot": val("현금배당금총액", False, col)}
    # 영업이익 보충: 전체 재무제표 → 없으면 (연결)당기순이익 부호
    with closing(sqlite3.connect(f"file:{F.RAW}?mode=ro", uri=True)) as con:
        has_tbl = con.execute("select 1 from sqlite_master where name='opinc_all'").fetchone()
        oa = con.execute("select corp_code,bsns_year,thstrm,frmtrm,bfefrmtrm from opinc_all where status='000'").fetchall() if has_tbl else []
    for corp, by, a0, a1, a2 in oa:
        t = rev.get(corp)
        if not t or t not in fy:
            continue
        mm = max(fy[t])[5:7]
        for k, amt in enumerate((a0, a1, a2)):
            v = F.num(amt)
            rec = fy[t].get(f"{by - k}-{mm}")
            if v is not None and rec is not None and rec["opinc"] is None:
                rec["opinc"], rec["opsrc"] = v, "전체재무제표"
    for t in fy:
        for rec in fy[t].values():
            if rec["opinc"] is None and rec.get("ni") is not None:
                rec["opinc"], rec["opsrc"] = rec["ni"], "순이익대신"
    # SEIBro
    sb = pd.read_csv(B.OUT / "seibro.csv", dtype=str).fillna("")
    sb["amt"] = pd.to_numeric(sb["CASH_ALOC_AMT"], errors="coerce").fillna(0.0)
    cash = sb[(sb["SECN_DTAIL_KANM"] == "보통주") & (sb["amt"] > 0)].copy()
    cash["rec"] = cash["RGT_STD_DT"].str.slice(0, 4) + "-" + cash["RGT_STD_DT"].str.slice(4, 6) + "-" + cash["RGT_STD_DT"].str.slice(6, 8)
    p = cash["TH1_PAY_TERM_BEGIN_DT"]
    cash["pay"] = np.where(p.str.len() == 8, p.str.slice(0, 4) + "-" + p.str.slice(4, 6) + "-" + p.str.slice(6, 8), "")
    cash = cash.drop_duplicates(["SHOTN_ISIN", "rec", "pay", "amt"])
    setmm = sb[sb["SETACC_MMDD"].str.len() == 4].groupby("SHOTN_ISIN")["SETACC_MMDD"].agg(lambda s: int(s.mode().iloc[0][:2])).to_dict()
    evs = defaultdict(list)
    for t, rec, pay, amt in cash[["SHOTN_ISIN", "rec", "pay", "amt"]].itertuples(index=False):
        evs[t].append((rec, pay, float(amt)))
    stats = defaultdict(int)
    ledger, ev_pe_all = {}, {}
    pos = {t: i for i, t in enumerate(C.columns)}
    Cv = C.values
    shares = B.load_shares().to_dict()
    for t in C.columns:
        fyt = fy.get(t, {})
        mm = setmm.get(t)
        if mm is None:
            mm = int(max(fyt)[5:7]) if fyt else 12
        ev_pe = assign_events(sorted(evs.get(t, [])), mm)
        ev_pe_all[t] = ev_pe
        if fyt:
            set_factors(fyt, ev_pe, Cv[:, pos[t]], days, shares.get(t))
        ledger[t] = build_ledger(fyt, ev_pe, stats)
    for t in fy:
        for r in fy[t].values():
            if r["dps"] and r["dps"] > 0:
                stats["배당연도_영업이익_" + str(r.get("opsrc"))] += 1
            stats["계수_" + r.get("fk", "?")] += 1
            if r.get("f", 1.0) != 1.0:
                stats["factor_not_1"] += 1
    stats["fy_records"] = sum(len(v) for v in fy.values())
    stats["tickers_with_fy"] = len(fy)
    for t in filed:
        filed[t].sort()
    sector = B.load_sector().to_dict()
    w = World(C, O, H, md, elig, dict(fy), dict(filed), ledger, sector, kospi)
    w.meta = meta
    info = {"stats": dict(stats), "alot_why": why, "alot_status": st, "ev_pe": ev_pe_all, "seibro": sb, "setmm": setmm}
    return w, info


def movers(info, w: World):
    """결산 현금배당 기준일을 옮긴 회사 수(2023·2024·2025 사업연도)."""
    sb = info["seibro"]
    listed = set(sb[sb["LIST_TPNM"].isin(["유가증권시장", "코스닥시장"]) & (sb["SECN_DTAIL_KANM"] == "보통주")]["SHOTN_ISIN"])
    out = {}
    moved_any, base_any = set(), set()
    late = [d1 for _, d1, _ in w.md][-36:]
    uni = set(w.elig.columns[w.elig.loc[late].any()])
    for fyr in (2022, 2023, 2024, 2025):
        n_pay, n_mv, mv = 0, 0, set()
        for t, ev_pe in info["ev_pe"].items():
            if t not in listed:
                continue
            mm = info["setmm"].get(t, 12)
            pe = f"{fyr}-{mm:02d}" if mm == 12 else f"{fyr + 1}-{mm:02d}"
            fin = sorted(e[0] for e in ev_pe.get(pe, []) if e[3] == "final")
            if not fin:
                continue
            n_pay += 1
            if fin[0] >= add_days(pe_end(pe), 4):
                n_mv += 1
                mv.add(t)
        out[str(fyr)] = {"결산배당_낸_회사": n_pay, "기준일_옮김": n_mv}
        if fyr >= 2023:
            moved_any |= mv
            base_any |= {t for t, ev_pe in info["ev_pe"].items() if t in listed}
    out["최근3개연도_한번이라도"] = len(moved_any)
    out["그중_대상(최근 36개월 통과)"] = len(moved_any & uni)
    out["_set"] = moved_any
    return out


# ───────────────────────── 출력 ─────────────────────────
def won(x):
    return f"{x / 1e4:,.0f}만"


def show(name, r):
    print(f"\n■ {name}")
    print(f"  넣은 돈 {won(r['넣은돈'])} · 주식 평가액 {won(r['평가액'])} · 받은 세후 배당 {won(r['배당합계'])} · 합계 {won(r['합계'])}"
          f" (넣은 돈의 {r['수익배수']:.3f}배) · 연 환산 {r['내부수익률'] * 100:.2f}%")
    print(f"  최대 낙폭(기준가) {r['최대낙폭_기준가'] * 100:.1f}% · (자산÷넣은 돈 비율) {r['최대낙폭_비율'] * 100:.1f}%"
          f" · 최근 12개월 배당률 {r['최근12개월_배당률'] * 100:.2f}% · 미지급 {won(r['미지급_배당'])}")
    print("  연도별 배당(만 원) · 배당률(연말 넣은 돈 대비 / 일평균 대비): " + " | ".join(
        f"{y} {v['배당'] / 1e4:,.1f} · {v['배당률_연말'] * 100:.2f}%/{(v['배당률_일평균'] or 0) * 100:.2f}%" for y, v in r["연도별"].items()))
    if "종목수_끝" in r:
        print(f"  끝에 가진 종목 {r['종목수_끝']} · 정지·폐지 보유 {len(r['거래정지_또는_폐지_보유'])}")
        print("  업종 비중: " + " · ".join(f"{k} {v * 100:.1f}%" for k, v in list(r["업종비중"].items())[:8]))


def main():
    w, info = load_world()
    res, picks, extra = run_all(w)
    mv = movers(info, w)
    names = w.meta["name"].to_dict()
    for k in ("A3", "코스피", "조건없음", "전체", "A3_그만", "A3_두배"):
        show(k, res[k])
    print("\n자료 통계", json.dumps(info["stats"], ensure_ascii=False), info["alot_why"], info["alot_status"])
    st = extra["stat"]
    print("A3 통과 종목 수(달별) 최소·가운데·최대", min(st["A3_통과수"]), int(np.median(st["A3_통과수"])), max(st["A3_통과수"]),
          "· 달별 A3 매수 종목 수 최소", min(extra["달별_매수종목수"]["A3"]),
          "· 수익률 30% 초과 제외(종목·달)", st["수익률30초과"], "· 대상인데 L 자료 없음(달 평균)", round(float(np.mean(st["L자료없음"])), 1))
    print("A3 로 고른 종목·달의 영업이익 출처", dict(st["A3_고른종목_영업이익출처"]))
    print("그만 사는 규칙으로 제외된 종목", len(extra["그만_제외"]), [(m, names.get(t, t), why) for m, t, why in extra["그만_제외"]])
    print("두 배 매수 건수", extra["두배_매수_건수"])
    print("기준일 옮김", {k: v for k, v in mv.items() if k != "_set"})
    a3hold = set(res["A3"]["종목별_평가액"])
    print("A3 보유 종목 중 기준일 옮긴 회사", len(a3hold & mv["_set"]), "/", len(a3hold))
    print("A3 보유 상위", [(names.get(t, t), round(v / 1e4)) for t, v in list(res["A3"]["종목별_평가액"].items())[:15]])
    held_all = {k: set(res[k]["종목별_평가액"]) for k in ("A3", "조건없음", "전체")}
    miss = {k: sum(1 for t in v if t not in w.fy) for k, v in held_all.items()}
    print("보유 종목 중 DART 배당 자료가 전혀 없는 종목 수", miss)
    gap = {}
    for k, v in held_all.items():
        n_gap = 0
        for t in v:
            fl = w.filed.get(t, [])
            if fl and max(pe for _, pe in fl) not in w.fy.get(t, {}):
                n_gap += 1
        gap[k] = n_gap
    print("보유 종목 중 가장 최근 사업보고서의 배당 자료를 못 받은 종목 수(그 연도 배당은 SEIBro 금액으로 대신)", gap)
    for k in ("A3", "조건없음", "A3_그만"):
        cnt = extra["달별_매수종목수"][k]
        print(k, "달별 매수 종목 수: 10개인 달", sum(1 for c in cnt if c == 10), "· 10개 미만인 달", sum(1 for c in cnt if c < 10), "· 최소", min(cnt))
    pk = pd.DataFrame(picks, columns=["월", "판정일", "매수일", "방식", "순위", "종목", "배당수익률", "L"])
    for k in ("A3", "조건없음"):
        g = pk[pk["방식"] == k]
        print(k, "고른 종목의 배당수익률 가운데 값(연도별)", g.groupby(g["월"].str.slice(0, 4))["배당수익률"].median().round(4).to_dict(),
              "· 가장 자주 고른 종목", [(names.get(t, t), n) for t, n in g["종목"].value_counts().head(12).items()])
    pd.DataFrame(picks, columns=["월", "판정일", "매수일", "방식", "순위", "종목", "배당수익률", "L"]).assign(
        이름=lambda d: d["종목"].map(names), 업종=lambda d: d["종목"].map(w.sector)).to_csv(B.OUT / "picks.csv", index=False, encoding="utf-8")
    out = {"결과": res, "그만_제외": extra["그만_제외"], "두배_매수_건수": extra["두배_매수_건수"],
           "기준일_옮김": {k: v for k, v in mv.items() if k != "_set"}, "자료_통계": info["stats"],
           "alot": {"why": info["alot_why"], "status": info["alot_status"]},
           "stat": {"A3_통과수": st["A3_통과수"], "수익률30초과": st["수익률30초과"], "L자료없음": st["L자료없음"],
                    "A3_고른종목_영업이익출처": dict(st["A3_고른종목_영업이익출처"])},
           "달별_매수종목수": extra["달별_매수종목수"], "이름": {t: names.get(t) for t in held_all["A3"] | held_all["조건없음"]}}
    (B.OUT / "summary.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n저장", B.OUT / "summary.json", B.OUT / "picks.csv")


def check():
    """자료 점검만(성적을 계산하지 않는다)."""
    w, info = load_world()
    print("자료 통계", json.dumps(info["stats"], ensure_ascii=False), info["alot_why"], info["alot_status"])
    for t in sys.argv[2:]:
        print(t, w.meta["name"].get(t))
        for pe in sorted(w.fy.get(t, {})):
            r = w.fy[t][pe]
            print("  ", pe, {k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()})
        print("   filed", w.filed.get(t))
        print("   ledger", [(a, b, round(c, 2)) for a, b, c in w.ledger.get(t, [])][-14:])
    names = w.meta["name"].to_dict()
    lowr = [(t, names.get(t), pe, r["dps"], r["yld"], round(r["r"], 2), None if r["g"] is None else round(r["g"], 2), None if r["q"] is None else round(r["q"], 2), r["fk"])
            for t in w.fy for pe, r in sorted(w.fy[t].items()) if r.get("r") is not None and r["r"] < 1 / BAND]
    print("r < 1/1.2 표본", lowr[:60])
    fs = [r["f"] for t in w.fy for r in w.fy[t].values() if r.get("r") is not None]
    rs = np.array([r["r"] for t in w.fy for r in w.fy[t].values() if r.get("r") is not None])
    print("r 정의된 연도", len(rs), "· 계수 1", int(sum(1 for f in fs if f == 1.0)), "· 분위", np.round(np.quantile(rs, [0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99]), 3))
    print("r 구간별", {k: int(((rs >= a) & (rs < b)).sum()) for k, (a, b) in {"<0.5": (0, 0.5), "0.5~0.83": (0.5, 1 / 1.2), "0.83~0.95": (1 / 1.2, 0.95),
          "0.95~1.05": (0.95, 1.05), "1.05~1.2": (1.05, 1.2), "1.2~1.8": (1.2, 1.8), "1.8~": (1.8, 1e9)}.items()})


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        import selftest
        sys.exit(0 if selftest.run() else 1)
    elif "--check" in sys.argv:
        check()
    else:
        main()
