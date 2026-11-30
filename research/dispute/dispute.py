# -*- coding: utf-8 -*-
"""[연구 전용] "경영권 분쟁" 공시 사건 조사 (A2) — 2026-11-20 고정 조건. **한 번만 측정한다.**

운영 코드·운영 DB 와 무관하다. 공시는 fetch.py 가 받은 연구용 파일, 가격은
data/research/prices_adj.db, 범위는 research/rebound/rebound.py 의 판정용 범위
(이름·코드 배제 + 거래대금 하위 30% 제외 + 시총 1,000억·상장 252봉·거래정지 흔적·동전주).

유형 (식별 조건 — data/research/dispute/types.md 와 같다)
  소송   거래소 수시공시 "소송등의제기ㆍ신청(경영권분쟁소송)…" — 제목에서 공백을 뺀 뒤
         "경영권분쟁" 을 포함. [정정] 은 뺀다. 출처 KIND(접수 시각 있음).
  공개매수 "공개매수신고서" 원본([정정]·설명서·결과보고서 제외). 출처 KIND(시각 있음) +
         DART D004 에만 있는 건(시각 없음).
  위임장  의결권대리행사권유(DART D003) 중 주주 측: 제출인 ≠ 회사인 "의결권대리행사권유참고서류"
         원본(시각 없음), 또는 회사가 낸 "의결권대리행사권유에관한의견표명서" 원본(KIND 시각).
         제출인 = 회사 판정: 이름에서 공백·(주)·주식회사·㈜ 를 빼고 대소문자를 무시해 같거나
         한쪽이 다른 쪽을 포함하면 회사로 본다.
  대량보유(보유 목적) · 주주제안은 목록으로 식별할 수 없어 받지 않았다.

사건 — 고정
  사건일   접수 시각을 알면: 접수일이 거래일이고 15:30 전이면 접수일, 아니면 다음 거래일.
          시각을 모르면(DART 목록만 있는 건): 장 마감 뒤 접수로 보고 접수일 다음 거래일.
  첫 공시만 종목별로 세 유형을 합쳐 시간순으로 보고, 센 공시 뒤 120 시장 거래일 안의 공시는
          같은 분쟁으로 세지 않는다(사건일 기준). 유형 = 그 첫 공시의 유형(같은 시각이면
          소송 > 공개매수 > 위임장). 이 묶기는 범위 판정보다 먼저 한다.
  범위    사건일에 그 종목이 판정용 범위 안이어야 한다(밖이면 '범위 밖'으로 센다).
  편입    사건일 다음 시장 거래일 시가. 그날 거래가 없으면 편입 불가.
          시가 × 1000 ≥ 직전 거래 종가 × 1295 이면 '상한가 시가'로 편입 불가(수정주가 근사).
  청산    편입일을 1일째로 센 h(5·20·60)번째 시장 거래일 종가(정지면 그 뒤 첫 거래 종가,
          없으면 마지막 거래 종가). 정지 뒤 급등(+30.6% 초과) 불연속을 지나면 제외.
          왕복 비용 1.0%p.

측정 — 고정
  공시 전 20거래일 수익률 = 사건일 전날 종가 ÷ 그 20 시장 거래일 전 종가 − 1 (정지일은 직전
      거래 종가). 사건일 당일 수익률 = 사건일 종가 ÷ 직전 거래 종가 − 1(그날 거래 없으면 없음).
  편입 후 h 일: 평균 · 가운데 · 오른 비율 · 하위 10% 값 · −10% 닿은 비율(편입일~t+h 저가 ≤
      편입가 × 0.90) · 최대 상승폭(편입일~t+h 고가 최고 ÷ 편입가 − 1) · 최대 낙폭(같은 기간 저가
      최저 ÷ 편입가 − 1) 의 가운데 값.
  차이 A = 사건 − 같은 날 범위 안 전 종목 평균. 차이 B = 사건 − 같은 날, 직전 60거래일 수익률이
      같은 10분위(범위 안에서 나눔)인 종목 중 그날 사건 종목이 아닌 종목의 평균.
      95% 구간은 사건일 단위 부트스트랩 5,000회(시드 20261120).
  나눔: 유형별 · 공시 전 20일 수익률 높은 쪽/낮은 쪽(판정용 범위의 편입 가능 사건 전체의
      가운데 값 이상 = 높은 쪽) · 연도별(사건일의 달력 연도) · 참고로 범위 밖 포함 전체
      (범위 밖 사건은 차이 B 를 구하지 않는다).

판정 — 고정. 칸 = 전체 · 소송 · 공개매수 · 위임장 = 4칸 (판정용 범위, 20거래일)
  표본(20일 수익률이 있는 사건) 100건 미만이면 "표본 부족".
  "유효" = 20거래일 평균 > 0 · 가운데 값 > 0 · 차이 B > 0 이고 95% 구간이 0 을 포함하지 않음.

예시 5건: 판정용 범위의 편입 가능 사건에서 시드 20261120 으로 임의 추출.

사용:  dispute.py --selftest   (구현 검사 · 성적을 보지 않는다)
       dispute.py              (측정 1회)
"""
from __future__ import annotations

import json
import re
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
OUT = A.SRC.parent / "dispute"
HS = (5, 20, 60)
COST = RB.COST
GAP = 120
CLOSE_HM = "15:30"
TYPES = ("소송", "공개매수", "위임장")
START = "2019-01-01"


# ───────────────────────── 공시 → 후보 ─────────────────────────
def norm_name(s: str) -> str:
    s = re.sub(r"\(주\)|주식회사|㈜|\s", "", str(s or ""))
    return s.lower()


def is_company(filer: str, corp: str) -> bool:
    a, b = norm_name(filer), norm_name(corp)
    return bool(a and b and (a == b or a in b or b in a))


def strip_tag(title: str) -> tuple[str, bool]:
    """(머리표를 뗀 제목(공백 제거), 정정·첨부 등 머리표가 있었는가)."""
    t = re.sub(r"\s", "", str(title or ""))
    m = re.match(r"^(\[[^\]]+\])+", t)
    return (t[m.end():], True) if m else (t, False)


def classify_kind(query: str, title: str) -> str | None:
    t, tagged = strip_tag(title)
    if tagged:
        return None
    if query == "소송등의제기" and "경영권분쟁" in t and t.startswith("소송등의제기"):
        return "소송"
    if query == "공개매수신고서" and t == "공개매수신고서":
        return "공개매수"
    if query == "의결권대리행사권유" and t.startswith("의결권대리행사권유에관한의견표명서"):
        return "위임장"
    return None


def classify_dart(tag: str, report_nm: str, flr_nm: str, corp_name: str) -> str | None:
    t, tagged = strip_tag(report_nm)
    if tagged:
        return None
    if tag == "D004" and t == "공개매수신고서":
        return "공개매수"
    if tag == "D003":
        if t.startswith("의결권대리행사권유에관한의견표명서"):
            return "위임장"
        if t.startswith("의결권대리행사권유참고서류") and not is_company(flr_nm, corp_name):
            return "위임장"
    return None


def filings() -> pd.DataFrame:
    """fetch.py 가 받은 원자료 → 후보 공시 표(연구용 파일 filings.csv 로도 남긴다)."""
    k = pd.read_csv(OUT / "raw_kind.csv", dtype=str).fillna("")
    d = pd.read_csv(OUT / "raw_dart.csv", dtype=str).fillna("")
    rows = []
    for r in k.itertuples():
        ty = classify_kind(r.query, r.title)
        if ty and r.code5:
            rows.append({"ticker": (r.code5 + "0")[-6:], "name": r.name.replace("상장폐지", "").strip(), "date": r.dt[:10],
                         "time": r.dt[11:16], "type": ty, "title": r.title, "rcept_no": r.acptno,
                         "filer": r.submitter, "source": "KIND"})
    for r in d.itertuples():
        ty = classify_dart(r.tag, r.report_nm, r.flr_nm, r.corp_name)
        if ty and r.stock_code:
            rows.append({"ticker": r.stock_code, "name": r.corp_name, "date": f"{r.rcept_dt[:4]}-{r.rcept_dt[4:6]}-{r.rcept_dt[6:]}",
                         "time": "", "type": ty, "title": re.sub(r"\s+", " ", r.report_nm), "rcept_no": r.rcept_no,
                         "filer": r.flr_nm, "source": "DART"})
    f = pd.DataFrame(rows)
    f = f[f["date"] >= START]
    # 같은 종목·같은 날·같은 유형이 KIND 와 DART 양쪽에 있으면 시각이 있는 KIND 것을 남긴다
    f["has_time"] = (f["time"] != "").astype(int)
    f = (f.sort_values(["ticker", "date", "type", "has_time", "time"], ascending=[True, True, True, False, True])
          .drop_duplicates(subset=["ticker", "date", "type"], keep="first").drop(columns="has_time"))
    return f.sort_values(["date", "time", "ticker"]).reset_index(drop=True)


def event_index(date: str, time: str, cal: list[str], pos: dict) -> int | None:
    """사건일의 달력 위치. 달력 밖이면 None."""
    i = int(np.searchsorted(cal, date))                       # 접수일 이후 첫 거래일
    if i >= len(cal):
        return None
    same_day = cal[i] == date
    if time and same_day and time < CLOSE_HM:
        return i
    j = i + 1 if same_day else i                              # 다음 거래일 (접수일이 휴장이면 그 뒤 첫 거래일)
    return j if j < len(cal) else None


def first_only(ev: pd.DataFrame) -> pd.DataFrame:
    """종목별 첫 공시만: 센 공시 뒤 120 거래일 안은 같은 분쟁."""
    order = {t: i for i, t in enumerate(TYPES)}
    ev = ev.assign(_o=ev["type"].map(order)).sort_values(["ticker", "t", "date", "time_key", "_o"])
    keep = []
    for _, g in ev.groupby("ticker", sort=False):
        last = -10 ** 9
        for ix, t in zip(g.index, g["t"]):
            if t - last > GAP:
                keep.append(ix)
                last = t
    return ev.loc[keep].drop(columns="_o").sort_values(["t", "ticker"]).reset_index(drop=True)


# ───────────────────────── 측정 ─────────────────────────
def prepare(cal, O, H, L, C, V, shares, brk):
    PR = RB.prepare(cal, O, H, L, C, V, shares, brk)
    T, N = C.shape
    A.HORIZONS = HS
    try:
        R, _ = A.forward_returns(O, C, brk)
    finally:
        A.HORIZONS = (20, 60)
    Rn = {h: R[h] + A.COST - COST for h in HS}
    ent = PR["ent"]
    path = {}
    for h in HS:
        lo = pd.DataFrame(L).rolling(h, min_periods=1).min().to_numpy()
        hi = pd.DataFrame(H).rolling(h, min_periods=1).max().to_numpy()
        ml, mh = np.full((T, N), np.nan), np.full((T, N), np.nan)
        ml[:T - h], mh[:T - h] = lo[h:], hi[h:]
        ok = ~np.isnan(Rn[h])
        path[h] = {"touch": np.where(ok, (ml * 10.0 <= ent * 9.0).astype(float), np.nan),
                   "mfe": np.where(ok, (mh / ent - 1.0) * 100.0, np.nan),
                   "mae": np.where(ok, (ml / ent - 1.0) * 100.0, np.nan)}
    Cf = pd.DataFrame(C).ffill().to_numpy()
    prevc = np.vstack([np.full((1, N), np.nan), Cf[:-1]])     # 직전 거래 종가
    pre20 = np.full((T, N), np.nan)
    pre20[21:] = (Cf[20:-1] / Cf[:-21] - 1.0) * 100.0         # 사건일 전날 ÷ 그 20거래일 전
    day0 = (C / prevc - 1.0) * 100.0
    limit_open = np.zeros((T, N), dtype=bool)                 # limit_open[t] = t+1 시가가 상한가
    limit_open[:T - 1] = O[1:] * 1000.0 >= Cf[:-1] * 1295.0
    return {**PR, "Rn3": Rn, "path": path, "pre20": pre20, "day0": day0, "limit_open": limit_open}


def stats(e: pd.DataFrame, h: int, rng, with_b: bool = True) -> dict:
    x = e[f"net{h}"].to_numpy(dtype=float)
    ok = ~np.isnan(x)
    v = x[ok]
    out = {"n": int(len(v))}
    if not len(v):
        return out
    t = e["t"].to_numpy()
    out.update({"mean": float(v.mean()), "median": float(np.median(v)), "up": float((v > 0).mean() * 100),
                "p10": float(np.percentile(v, 10)), "touch10": float(np.nanmean(e[f"touch{h}"].to_numpy(dtype=float)[ok]) * 100),
                "mfe_median": float(np.nanmedian(e[f"mfe{h}"].to_numpy(dtype=float)[ok])),
                "mae_median": float(np.nanmedian(e[f"mae{h}"].to_numpy(dtype=float)[ok]))})
    sa = CF.summarize(x - e[f"all{h}"].to_numpy(dtype=float), t, rng)
    out.update({f"a_{k}": vv for k, vv in sa.items()})
    if with_b:
        sb = CF.summarize(x - e[f"dec{h}"].to_numpy(dtype=float), t, rng)
        out.update({f"b_{k}": vv for k, vv in sb.items()})
    return out


def head_stats(e: pd.DataFrame) -> dict:
    p, d = e["pre20"].dropna(), e["day0"].dropna()
    return {"events": int(len(e)), "pre20_mean": float(p.mean()) if len(p) else None,
            "pre20_median": float(p.median()) if len(p) else None,
            "day0_mean": float(d.mean()) if len(d) else None, "day0_median": float(d.median()) if len(d) else None,
            "day0_up": float((d > 0).mean() * 100) if len(d) else None}


def measure(cal, tick, f: pd.DataFrame, PP: dict, rng) -> dict:
    col = {t: j for j, t in enumerate(tick)}
    pos = {d: i for i, d in enumerate(cal)}
    U = PP["univ"][RB.PRIMARY_U]
    T, N = U.shape
    f = f.copy()
    info = {"filings": int(len(f)), "by_type": f["type"].value_counts().to_dict(),
            "with_time": int((f["time"] != "").sum())}
    f["in_db"] = f["ticker"].isin(col)
    info["not_in_price_db"] = int((~f["in_db"]).sum())
    f = f[f["in_db"]].copy()
    f["t"] = [event_index(d, tm, cal, pos) for d, tm in zip(f["date"], f["time"])]
    info["event_day_outside_calendar"] = int(f["t"].isna().sum())
    f = f[f["t"].notna()].copy()
    f["t"] = f["t"].astype(int)
    f["j"] = f["ticker"].map(col).astype(int)
    f["time_key"] = f["time"].where(f["time"] != "", "99:99")
    ev = first_only(f)
    info["first_filings"] = int(len(ev))
    tt, jj = ev["t"].to_numpy(), ev["j"].to_numpy()
    ev["event_day"] = [cal[t] for t in tt]
    ev["year"] = ev["event_day"].str[:4]
    ev["in_univ"] = U[tt, jj]
    ev["pre20"], ev["day0"] = PP["pre20"][tt, jj], PP["day0"][tt, jj]
    ev["entry_open"] = PP["ent"][tt, jj]
    ev["limit_open"] = PP["limit_open"][tt, jj] & ~np.isnan(ev["entry_open"].to_numpy())
    ev["status"] = np.where(np.isnan(ev["entry_open"]), "편입 불가(다음 날 거래 없음)",
                            np.where(ev["limit_open"], "편입 불가(상한가 시가)", "편입"))
    dec = CF.row_bins(PP["P60"], RB.N_DEC, U)
    EVT = np.zeros((T, N), dtype=bool)
    EVT[tt, jj] = True
    ok_entry = (ev["status"] == "편입").to_numpy()
    for h in HS:
        Rh = PP["Rn3"][h]
        with np.errstate(all="ignore"):
            allm = np.nanmean(np.where(U, Rh, np.nan), axis=1)
        G = CF.group_mean(np.where(U, Rh, np.nan), dec, RB.N_DEC, EVT, 0)
        ev[f"net{h}"] = np.where(ok_entry, Rh[tt, jj], np.nan)
        for k in ("touch", "mfe", "mae"):
            ev[f"{k}{h}"] = np.where(ok_entry, PP["path"][h][k][tt, jj], np.nan)
        ev[f"all{h}"] = allm[tt]
        dd = dec[tt, jj]
        ev[f"dec{h}"] = np.where(dd >= 0, G[tt, np.maximum(dd, 0)], np.nan)
    iu = ev[ev["in_univ"]]
    info["events_in_universe"] = int(len(iu))
    info["status_in_universe"] = iu["status"].value_counts().to_dict()
    info["type_in_universe"] = iu["type"].value_counts().to_dict()
    info["time_known_in_universe"] = int((iu["time"] != "").sum())
    base = iu[iu["status"] == "편입"]
    med = float(base["pre20"].median()) if len(base) else float("nan")
    info["pre20_split_median"] = med
    groups = [("전체", "전체", iu)]
    groups += [("유형", ty, iu[iu["type"] == ty]) for ty in TYPES]
    groups += [("공시 전 20일", "높은 쪽", iu[iu["pre20"] >= med]), ("공시 전 20일", "낮은 쪽", iu[iu["pre20"] < med])]
    groups += [("연도", y, iu[iu["year"] == y]) for y in sorted(iu["year"].unique())]
    groups += [("참고", "범위 밖 포함 전체", ev)]
    rows, heads = [], []
    for kind, name, g in groups:
        heads.append({"split": kind, "group": name, **head_stats(g),
                      "entered": int((g["status"] == "편입").sum()),
                      "limit_open": int((g["status"] == "편입 불가(상한가 시가)").sum()),
                      "no_trade": int((g["status"] == "편입 불가(다음 날 거래 없음)").sum())})
        for h in HS:
            rows.append({"split": kind, "group": name, "h": h, **stats(g, h, rng, with_b=(kind != "참고"))})
    dr = pd.DataFrame(rows)
    verdicts = []
    for name in ("전체",) + TYPES:
        r = dr[(dr["group"] == name) & (dr["h"] == 20) & (dr["split"].isin(["전체", "유형"]))].iloc[0].to_dict()
        n = int(r.get("n") or 0)
        if n < 100:
            v, why = "표본 부족", f"{n}건"
        else:
            c = [r["mean"] > 0, r["median"] > 0, r["b_diff"] > 0 and r["b_lo"] > 0]
            fails = [lbl for ok, lbl in zip(c, ("평균", "가운데 값", "같은 10분위 대비")) if not ok]
            v, why = ("유효", "") if all(c) else ("미통과", " · ".join(fails))
        verdicts.append({"group": name, "n": n, "mean": r.get("mean"), "median": r.get("median"),
                         "b_diff": r.get("b_diff"), "b_lo": r.get("b_lo"), "b_hi": r.get("b_hi"),
                         "verdict": v, "why": why})
    return {"events": ev, "rows": rows, "heads": heads, "verdict": verdicts, "info": info}


# ───────────────────────── 출력 ─────────────────────────
f_ = RB.f


def report(res: dict, cal, C, tick) -> None:
    print("\n[사건 수 · 공시 전 · 당일] 나눔 묶음 | 사건 편입 상한가시가 다음날거래없음 | 공시 전 20일 평균/가운데 | 사건일 당일 평균/가운데/오른%")
    for r in res["heads"]:
        print(f"{r['split']} {r['group']} | {r['events']} {r['entered']} {r['limit_open']} {r['no_trade']} | "
              f"{f_(r['pre20_mean'])}/{f_(r['pre20_median'])} | {f_(r['day0_mean'])}/{f_(r['day0_median'])}/{f_(r['day0_up'], '.1f')}")
    print("\n[편입 후] 나눔 묶음 h | n 평균 가운데 오른% 하위10% −10%닿음% 최대상승(가운데) 최대낙폭(가운데) "
          "| A 전 종목 대비 [구간] | B 같은 10분위 대비 [구간] (n)")
    for r in res["rows"]:
        if not r.get("n"):
            print(f"{r['split']} {r['group']} {r['h']:>2} | 0")
            continue
        print(f"{r['split']} {r['group']} {r['h']:>2} | {r['n']:>4} {f_(r['mean'])} {f_(r['median'])} {f_(r['up'], '.1f')} "
              f"{f_(r['p10'])} {f_(r['touch10'], '.1f')} {f_(r['mfe_median'])} {f_(r['mae_median'])} | "
              f"{f_(r.get('a_diff'))} [{f_(r.get('a_lo'))},{f_(r.get('a_hi'))}] | "
              f"{f_(r.get('b_diff'))} [{f_(r.get('b_lo'))},{f_(r.get('b_hi'))}] ({r.get('b_n', '-')})")
    vd = res["verdict"]
    print(f"\n[판정] 측정 {len(vd)}칸 중 유효 {sum(v['verdict'] == '유효' for v in vd)}칸")
    for v in vd:
        print(f"  {v['group']} | n {v['n']} | 20일 평균 {f_(v['mean'])} 가운데 {f_(v['median'])} | B {f_(v['b_diff'])} "
              f"[{f_(v['b_lo'])},{f_(v['b_hi'])}] | {v['verdict']}" + (f"({v['why']})" if v["why"] else ""))
    ev = res["events"]
    base = ev[(ev["in_univ"]) & (ev["status"] == "편입")]
    if len(base):
        pick = base.sample(n=min(5, len(base)), random_state=A.SEED).sort_values("t")
        col = {t: j for j, t in enumerate(tick)}
        print("\n[예시 5건 — 임의 추출] 종목 | 유형 · 제목 | 접수 → 사건일 | 공시 전 20일 · 당일 | 편입 후 5·20·60일(순) "
              "| 60일 최대 상승/낙폭 | 종가 흐름(사건일 전날=100: 사건일, +5, +10, +20, +40, +60)")
        for r in pick.itertuples():
            j, t = col[r.ticker], int(r.t)
            Cf = pd.Series(C[:, j]).ffill().to_numpy()
            b = Cf[t - 1]
            flow = ", ".join("-" if t + k >= len(Cf) or not np.isfinite(Cf[t + k]) else f"{Cf[t + k] / b * 100:.0f}"
                             for k in (0, 5, 10, 20, 40, 60))
            print(f"  {r.name}({r.ticker}) | {r.type} · {r.title} | {r.date} {r.time or '시각 모름'} → {r.event_day} | "
                  f"{f_(r.pre20)} · {f_(r.day0)} | {f_(r.net5)} / {f_(r.net20)} / {f_(r.net60)} | "
                  f"{f_(r.mfe60)} / {f_(r.mae60)} | {flow}")


# ───────────────────────── 구현 검사 ─────────────────────────
def selftest() -> int:
    assert is_company("이화전기공업", "이화전기공업") and is_company("(주)에스앤디", "에스앤디")
    assert is_company("주식회사 고려아연", "고려아연") and not is_company("영풍", "고려아연")
    assert not is_company("", "고려아연")
    assert strip_tag("[정정] 소송 등의 제기ㆍ신청(경영권 분쟁 소송)") == ("소송등의제기ㆍ신청(경영권분쟁소송)", True)
    assert classify_kind("소송등의제기", "소송 등의 제기ㆍ신청(경영권 분쟁 소송)(검사인선임)") == "소송"
    assert classify_kind("소송등의제기", "소송등의제기ㆍ신청(일정금액이상의청구)") is None
    assert classify_kind("소송등의제기", "[정정]소송등의제기ㆍ신청(경영권분쟁소송)") is None
    assert classify_kind("공개매수신고서", "공개매수신고서") == "공개매수"
    assert classify_kind("공개매수신고서", "[정정] 공개매수신고서") is None
    assert classify_kind("의결권대리행사권유", "의결권대리행사권유에관한의견표명서") == "위임장"
    assert classify_dart("D003", "의결권대리행사권유참고서류", "영풍", "고려아연") == "위임장"
    assert classify_dart("D003", "의결권대리행사권유참고서류", "고려아연", "고려아연") is None
    assert classify_dart("D003", "[기재정정]의결권대리행사권유참고서류", "영풍", "고려아연") is None
    assert classify_dart("D004", "공개매수설명서", "가", "나") is None and classify_dart("D004", "공개매수신고서", "가", "나") == "공개매수"
    # 사건일: 2024-03-15(금) 은 거래일, 03-16·17 은 주말
    cal = ["2024-03-14", "2024-03-15", "2024-03-18", "2024-03-19"]
    pos = {d: i for i, d in enumerate(cal)}
    assert event_index("2024-03-15", "09:10", cal, pos) == 1          # 장중 → 당일
    assert event_index("2024-03-15", "15:29", cal, pos) == 1
    assert event_index("2024-03-15", "15:30", cal, pos) == 2          # 마감 뒤 → 다음 거래일
    assert event_index("2024-03-15", "", cal, pos) == 2               # 시각 모름 → 다음 거래일
    assert event_index("2024-03-16", "10:00", cal, pos) == 2          # 휴장일 접수 → 다음 거래일
    assert event_index("2024-03-16", "", cal, pos) == 2
    assert event_index("2024-03-19", "16:00", cal, pos) is None
    # 첫 공시만(120거래일) · 같은 시각이면 소송 우선
    ev = pd.DataFrame({"ticker": ["A", "A", "A", "A", "B"], "t": [10, 10, 130, 131, 5],
                       "date": ["d"] * 5, "time_key": ["10:00", "10:00", "x", "x", "x"],
                       "type": ["위임장", "소송", "공개매수", "소송", "위임장"]})
    fo = first_only(ev)
    assert list(zip(fo["ticker"], fo["t"], fo["type"])) == [("B", 5, "위임장"), ("A", 10, "소송"), ("A", 131, "소송")]
    # 가짜 가격으로 전체 예행 + 손 계산 대조
    cal, O, H, L, C, V, shares, lab = RB.synth()
    T, N = C.shape
    tick = [f"{i:06d}" for i in range(N)]
    brk = np.zeros((T, N), dtype=bool)
    PP = prepare(cal, O, H, L, C, V, shares, brk)
    rng = np.random.default_rng(5)
    U = PP["univ"][RB.PRIMARY_U]
    tt, jj = np.nonzero(U[300:700])
    pick = rng.choice(len(tt), 400, replace=False)
    f = pd.DataFrame({"ticker": [tick[j] for j in jj[pick]], "name": "가짜", "date": [cal[t + 300] for t in tt[pick]],
                      "time": rng.choice(["", "10:00", "16:00"], 400), "type": rng.choice(list(TYPES), 400),
                      "title": "t", "rcept_no": "0", "filer": "x", "source": "S"})
    res = measure(cal, tick, f, PP, np.random.default_rng(A.SEED))
    ev = res["events"]
    assert len(ev) and (ev.groupby("ticker")["t"].diff().dropna() > GAP).all()
    r = ev[(ev["status"] == "편입") & ev["net20"].notna() & ev["in_univ"]].iloc[0]
    t, j = int(r.t), int(r.j)
    Cf = pd.Series(C[:, j]).ffill().to_numpy()
    ext = C[t + 20, j] if np.isfinite(C[t + 20, j]) else pd.Series(C[:, j]).bfill().to_numpy()[t + 20]
    assert abs(r.net20 - ((ext / O[t + 1, j] - 1) * 100 - COST)) < 1e-9
    assert abs(r.pre20 - (Cf[t - 1] / Cf[t - 21] - 1) * 100) < 1e-9
    assert abs(r.mfe20 - (np.nanmax(H[t + 1:t + 21, j]) / O[t + 1, j] - 1) * 100) < 1e-9
    assert abs(r.mae20 - (np.nanmin(L[t + 1:t + 21, j]) / O[t + 1, j] - 1) * 100) < 1e-9
    assert r.touch20 == float(np.nanmin(L[t + 1:t + 21, j]) * 10 <= O[t + 1, j] * 9)
    # 상한가 시가
    O2 = O.copy()
    O2[t + 1, j] = Cf[t] * 1.30
    assert prepare(cal, O2, H, L, C, V, shares, brk)["limit_open"][t, j]
    assert not PP["limit_open"][t, j]
    assert len(res["verdict"]) == 4
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        report(res, cal, C, tick)
    print("구현 검사 통과 (분류 · 제출인 판정 · 사건일 · 첫 공시만 · 수익률·경로 손 계산 대조 · 상한가 시가 · 가짜 데이터 전체 예행)")
    return 0


def main() -> int:
    px, meta, kospi, cal = RB.load()
    px, tick, M = RB.mats(px, cal)
    O, H, L, C, V = M["o"], M["h"], M["l"], M["c"], M["v"]
    T, N = C.shape
    brk = A.break_days(px, T, N)[A.PRIMARY]
    sh = CF.shares_map(meta)
    shares = np.array([sh.get(t, np.nan) for t in tick])
    PP = prepare(cal, O, H, L, C, V, shares, brk)
    f = filings()
    f.to_csv(OUT / "filings.csv", index=False)
    res = measure(cal, tick, f, PP, np.random.default_rng(A.SEED))
    res["events"].drop(columns=["j", "time_key"]).to_csv(OUT / "events.csv", index=False)
    pd.DataFrame(res["rows"]).to_csv(OUT / "stats.csv", index=False)
    pd.DataFrame(res["heads"]).to_csv(OUT / "heads.csv", index=False)
    pd.DataFrame(res["verdict"]).to_csv(OUT / "verdict.csv", index=False)
    info = {**res["info"], "calendar": [cal[0], cal[-1]], "tickers": N, "cost": COST}
    (OUT / "summary.json").write_text(json.dumps(info, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False, indent=1, default=float))
    report(res, cal, C, tick)
    return 0


if __name__ == "__main__":
    raise SystemExit(selftest() if "--selftest" in sys.argv else main())
