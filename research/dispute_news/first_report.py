# -*- coding: utf-8 -*-
"""[연구 전용] 경영권 분쟁 "첫 보도" 뒤 주가 (B1) — 2026-11-20 고정 조건. **한 번만 측정한다.**

운영 코드·운영 DB 와 무관하다(운영 모듈은 import 만 한다). 결과를 보고 조건을 바꾸지 않는다.

기사 (받을 수 있었던 것만 — 수집 방법 조사는 보고에 따로 적는다)
  ① 운영 DB 읽기 전용 사본(data/research/snap/quant_20261120.db)의 뉴스 표 전체.
     종목 연결은 그 사본의 news_tickers(운영 news.map_tickers 가 저장한 결과) 그대로.
     기사 시각은 운영과 같이 published → collected → d 순으로 처음 읽히는 값(KST).
  ② (있을 때만) data/research/dispute_news/inbox/ 의 *.csv — 사람이 내려받아 둔 기사 목록
     (빅카인즈 엑셀을 CSV 로 저장한 것 등). 열 이름은 제목|title, 일자|date|published|at,
     언론사|source, 뉴스 식별자(있으면). 종목 연결은 운영 news.map_tickers(제목, 사본의
     active 종목 사전) 을 그대로 부른다. 분류(category)는 운영 news.classify(제목).
     시각: '뉴스 식별자'의 점 뒤 14자리(YYYYMMDDHHMMSS)가 있으면 그것, 날짜 열에 시:분이
     있으면 그것, 날짜뿐이면 "시각 모름". 같은 (정규화 제목, 정규화 매체)는 가장 이른 1건.
  감지 = 운영 dispute_news.classify(제목, origin, region, category, 연결 종목 수) 가 유형 이름을
     돌려준 기사(표현 목록 · 제외 규칙 · "연결된 종목이 정확히 1개" 전부 운영 그대로).

사건 묶기 — 운영 dispute_news.detect 와 같다
  종목별로 감지 기사를 시각순으로 본다. 그 종목의 바로 앞 감지 기사(표현 유형과 무관)와의
  간격이 (뒤 − 앞).days ≤ 60 이면 같은 사건(기사 수만 늘림), 아니면 새 사건.
  ※ 과제 문구 "직전 60일 같은 유형 기사 없음"의 '같은 유형'을 운영 정의대로 "그 종목의 분쟁
    관련 기사(표현 유형 무관)"로 읽었다. 표현 유형별로 따로 세지 않는다.
  직전 분쟁 공시: 운영 _prior_filing 과 같다 — 기사일 d 의 달력 위치 i(휴장일이면 그 전 마지막
  거래일), [cal[i−120], d] 안(양 끝 포함 · **같은 날 공시도 '직전'으로 센다**)에 그 종목의 분쟁
  공시(data/research/dispute/filings.csv: 소송·공개매수·위임장)가 있으면 "공시 뒤 보도".
  첫 보도 = 새 사건이고 직전 120거래일 분쟁 공시가 없음.
  판정 불가: 새 사건의 첫 기사 시각이 (확보한 기사 중 가장 이른 시각 + 60일)보다 앞이면 직전
  60일을 볼 수 없으므로 첫 보도로 세지 않는다("판정 불가(수집 시작 60일 이내)").
  새 분쟁 / 재점화: 첫 보도 중, 직전 365일(달력일) 안에 그 종목의 감지 기사도 분쟁 공시도
  없으면 "새 분쟁", 하나라도 있으면 "재점화". 기사 수집이 직전 365일을 다 덮지 못하는데
  (첫 기사 시각 < 가장 이른 기사 + 365일) 찾은 것이 없으면 "미확인"(새 분쟁으로 세지 않음).

사건일 · 편입 · 청산 — research/dispute/dispute.py 관례 그대로
  사건일   기사 시각이 거래일 15:30 전이면 그날, 아니면 다음 거래일. 시각 모름(날짜만)은
           장 마감 뒤로 보고 다음 거래일(근사).
  종목별 첫 사건만: 첫 보도를 사건일 순으로 보고, 센 사건 뒤 120 시장 거래일 안의 첫 보도는
           세지 않는다. 이 묶기는 범위 판정보다 먼저 한다.
  범위     사건일에 판정용 범위(research/rebound/rebound.py: 거래대금 하위 30% 제외 + 시총
           1,000억 · 상장 252봉 · 거래정지 흔적 · 동전주 제외) 안. 운영은 '그날 scans' 를
           쓰지만 과거 scans 가 없어 이 범위로 대신한다(근사).
  편입     사건일 다음 시장 거래일 시가. 거래 없으면 편입 불가. 시가 × 1000 ≥ 직전 거래 종가 ×
           1295 이면 '상한가 시가'로 편입 불가(수정주가 근사).
  청산     편입일을 1일째로 센 h(5·20·60)번째 거래일 종가. 왕복 1.0%p(사건·대조 같은 비용).

측정
  첫 보도 전 20거래일 수익률 · 사건일 당일 수익률 · 편입 후 5·20·60거래일 평균 · 가운데 값 ·
  오른 비율 · 하위 10% 값 · −10% 닿은 비율. 차이 A = 사건 − 같은 날 범위 안 전 종목 평균,
  차이 B = 사건 − 같은 날 직전 60거래일 수익률 같은 10분위(그날 사건 종목 제외) 평균,
  95% 구간은 사건일 단위 부트스트랩 5,000회(시드 20261120). 연도별(사건일 연도).
  나눠 보기: 당일 +5% 이상 / 미만(당일 수익률 없는 사건은 어느 쪽에도 넣지 않음) ·
  새 분쟁 / 재점화 / 미확인 · 유형별(사건 첫 기사의 운영 표현 유형 이름) · 참고로 범위 밖 포함.
  첫 보도 뒤 공시: 첫 기사일 뒤(같은 날 제외 — 같은 날이면 '공시 뒤 보도'다) 그 종목의 첫 분쟁
  공시. 걸린 거래일 = (공시 접수일 이후 첫 거래일 위치) − (사건일 위치), 0 미만은 0.
  비율은 사건일 뒤 자료가 60 / 120 거래일 이상 남은 사건만으로 각각 낸다.
  "첫 보도 다음 날 매수" 와 "공시 다음 날 매수"(data/research/dispute/stats.csv 의 전체 줄)를 나란히.

판정 — 판정용 범위 · 20거래일. 칸 = 전체(본 판정) + 나눠 보기 각 칸(같은 기준, 참고)
  표본(20일 수익률이 있는 사건) 100건 미만이면 "표본 부족".
  "유효" = 20거래일 평균 > 0 · 가운데 값 > 0 · 차이 B > 0 이고 95% 구간이 0 을 포함하지 않음.

사용:  first_report.py --selftest   (가짜 데이터로 구현 검사 · 성적을 보지 않는다)
       first_report.py              (측정 1회)
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
import warnings
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE.parent / "dispute"))
import dispute as D  # noqa: E402  (연구 A2 — 사건일·측정 관례)
from stocknews import dispute_news as DN  # noqa: E402  (운영 감지 규칙 — 읽기만)
from stocknews import events as E  # noqa: E402
from stocknews import news as NW  # noqa: E402  (운영 종목 연결)

RB, A, CF = D.RB, D.A, D.CF
OUT = A.SRC.parent / "dispute_news"
SNAP = A.SRC.parent / "snap" / "quant_20261120.db"
FILINGS = A.SRC.parent / "dispute" / "filings.csv"
A2_STATS = A.SRC.parent / "dispute" / "stats.csv"
INBOX = OUT / "inbox"
HS = D.HS
GAP = 120
SAME_DAYS = DN.SAME_EVENT_DAYS            # 60
PRIOR_TD = DN.PRIOR_FILING_TDAYS          # 120
NEW_DAYS = 365
DAY0_CUT = 5.0
K_FIRST, K_AFTER, K_NA = "첫 보도", "공시 뒤 보도", "판정 불가(수집 시작 60일 이내)"
N_NEW, N_RE, N_UNK = "새 분쟁", "재점화", "미확인"
LABELS = tuple(lab for lab, _ in DN.EXPRESSIONS)
_ID_TS = re.compile(r"\.(\d{14})\d*$")


# ───────────────────────── 기사 ─────────────────────────
def snap_con():
    return sqlite3.connect(f"file:{SNAP}?immutable=1", uri=True)


def alias_index():
    with closing(snap_con()) as con:
        tk = {t: (n or t) for t, n in con.execute("SELECT ticker,name FROM tickers WHERE active=1")}
    return NW.build_alias_index(tk)


def load_snapshot() -> pd.DataFrame:
    with closing(snap_con()) as con:
        rows = con.execute("SELECT id,d,published,collected,title,source,origin,region,category FROM news").fetchall()
        links: dict[str, list] = {}
        for nid, t, nm in con.execute("SELECT news_id,ticker,name FROM news_tickers"):
            links.setdefault(nid, []).append((str(t), nm))
    out = []
    for nid, d, pub, col, title, source, origin, region, cat in rows:
        at = DN._ts(pub, col, d)
        if at is None:
            continue
        out.append({"id": nid, "at": at, "has_time": bool(pub or col), "title": title, "source": source or "",
                    "origin": origin or "", "region": region or "KR", "category": cat or "",
                    "links": links.get(nid, []), "src": "운영 사본"})
    return pd.DataFrame(out)


def _pick(cols, *names):
    low = {str(c).strip().lower(): c for c in cols}
    for n in names:
        if n.lower() in low:
            return low[n.lower()]
    return None


def parse_when(ident: str, raw: str) -> tuple[datetime | None, bool]:
    """(시각, 시:분을 아는가). 식별자의 14자리 → 날짜 열 순."""
    m = _ID_TS.search(str(ident or "").strip())
    if m:
        try:
            return datetime.strptime(m.group(1), "%Y%m%d%H%M%S"), True
        except ValueError:
            pass
    s = str(raw or "").strip()
    if not s:
        return None, False
    if re.fullmatch(r"\d{8}", s):
        return datetime.strptime(s, "%Y%m%d"), False
    try:
        t = pd.Timestamp(s)
    except (ValueError, TypeError):
        return None, False
    if t.tzinfo is not None:
        t = t.tz_convert("Asia/Seoul").tz_localize(None)
    return t.to_pydatetime(), bool(re.search(r"\d{1,2}:\d{2}", s))


def load_inbox(alias) -> pd.DataFrame:
    out = []
    for fp in sorted(INBOX.glob("*.csv")) if INBOX.is_dir() else []:
        df = pd.read_csv(fp, dtype=str, encoding="utf-8-sig").fillna("")
        ct, cd = _pick(df.columns, "제목", "title"), _pick(df.columns, "일자", "date", "published", "at")
        cs, ci = _pick(df.columns, "언론사", "source"), _pick(df.columns, "뉴스 식별자", "news_id", "id")
        if ct is None or (cd is None and ci is None):
            print(f"[inbox] {fp.name}: 제목·일자 열을 못 찾아 건너뜀")
            continue
        for k, r in enumerate(df.to_dict("records")):
            title = " ".join(str(r[ct]).split())
            at, has = parse_when(r[ci] if ci else "", r[cd] if cd else "")
            if at is None or len(title) < 8:
                continue
            out.append({"id": f"{fp.name}:{k}", "at": at, "has_time": has, "title": title,
                        "source": str(r[cs]).strip() if cs else "", "origin": "INBOX", "region": "KR",
                        "category": NW.classify(title, None), "links": NW.map_tickers(title, alias),
                        "src": f"inbox/{fp.name}"})
    df = pd.DataFrame(out)
    if len(df):
        df["_k"] = [(NW.normalize_title(t), NW.canonical_source(s)) for t, s in zip(df["title"], df["source"])]
        df = df.sort_values("at").drop_duplicates("_k", keep="first").drop(columns="_k")
    return df


def detect_hits(art: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """운영 classify 를 기사마다 적용. (감지 기사 표, 제외 이유별 건수)"""
    rej: dict[str, int] = {}
    rows = []
    for r in art.itertuples():
        label, why = DN.classify(r.title, r.origin, r.region or "KR", r.category, len(r.links))
        if label is None:
            if why:
                rej[why] = rej.get(why, 0) + 1
            continue
        rows.append({"id": r.id, "at": r.at, "has_time": r.has_time, "ticker": r.links[0][0], "name": r.links[0][1],
                     "label": label, "title": " ".join(str(r.title).split()), "source": r.source, "src": r.src})
    cols = ["id", "at", "has_time", "ticker", "name", "label", "title", "source", "src"]
    h = pd.DataFrame(rows, columns=cols)
    return h.sort_values(["at", "id"]).reset_index(drop=True), rej


# ───────────────────────── 사건 ─────────────────────────
def filing_dates(f: pd.DataFrame) -> dict[str, list[str]]:
    return {t: sorted(g["date"]) for t, g in f.groupby("ticker")}


def prior_filing(dates: list[str], at: datetime, cal: list[str]) -> str | None:
    """운영 _prior_filing 과 같다: [cal[i−120], d] 안의 가장 최근 공시일."""
    d = at.strftime("%Y-%m-%d")
    i = E._pos(cal, d)
    lo = cal[max(0, i - PRIOR_TD)] if cal and i >= PRIOR_TD else \
        (at - timedelta(days=int(PRIOR_TD * 1.5))).strftime("%Y-%m-%d")
    hit = [x for x in dates if lo <= x <= d]
    return hit[-1] if hit else None


def build_events(hits: pd.DataFrame, fdates: dict[str, list[str]], cal: list[str], cov0: datetime) -> pd.DataFrame:
    """감지 기사 → 사건(종목별 60일 묶기) → 첫 보도 / 공시 뒤 보도 / 판정 불가 · 새 분쟁 / 재점화 / 미확인."""
    rows = []
    for ticker, g in hits.sort_values(["at", "id"]).groupby("ticker", sort=False):
        prev_at, cur, seen = None, None, []
        for r in g.itertuples():
            if prev_at is not None and abs((r.at - prev_at).days) <= SAME_DAYS:
                cur["n_articles"] += 1
                cur["last_at"] = max(cur["last_at"], r.at)
            else:
                fd = fdates.get(ticker, [])
                pf = prior_filing(fd, r.at, cal)
                kind = K_AFTER if pf else (K_NA if r.at < cov0 + timedelta(days=SAME_DAYS) else K_FIRST)
                d = r.at.strftime("%Y-%m-%d")
                lo = r.at - timedelta(days=NEW_DAYS)
                old_art = any(lo <= x < r.at for x in seen)
                old_fil = any(lo.strftime("%Y-%m-%d") <= x <= d for x in fd)
                nov = N_RE if (old_art or old_fil) else (N_NEW if r.at >= cov0 + timedelta(days=NEW_DAYS) else N_UNK)
                cur = {"ticker": ticker, "name": r.name, "first_at": r.at, "has_time": bool(r.has_time),
                       "label": r.label, "title": r.title, "source": r.source, "src": r.src, "n_articles": 1,
                       "last_at": r.at, "kind": kind, "prior_filing": pf or "", "novelty": nov}
                rows.append(cur)
            prev_at = r.at
            seen.append(r.at)
    cols = ["ticker", "name", "first_at", "has_time", "label", "title", "source", "src", "n_articles", "last_at",
            "kind", "prior_filing", "novelty"]
    return pd.DataFrame(rows, columns=cols).sort_values(["first_at", "ticker"]).reset_index(drop=True)


def first_only(ev: pd.DataFrame) -> pd.DataFrame:
    """종목별 첫 사건만: 센 사건 뒤 120 거래일 안은 세지 않는다."""
    ev = ev.sort_values(["ticker", "t", "first_at"])
    keep = []
    for _, g in ev.groupby("ticker", sort=False):
        last = -10 ** 9
        for ix, t in zip(g.index, g["t"]):
            if t - last > GAP:
                keep.append(ix)
                last = t
    return ev.loc[keep].sort_values(["t", "ticker"]).reset_index(drop=True)


def next_filing(dates: list[str], d: str) -> str | None:
    return next((x for x in dates if x > d), None)


# ───────────────────────── 측정 ─────────────────────────
def verdict_of(r: dict) -> tuple[str, str]:
    n = int(r.get("n") or 0)
    if n < 100:
        return "표본 부족", f"{n}건"
    c = [r["mean"] > 0, r["median"] > 0, r["b_diff"] > 0 and r["b_lo"] > 0]
    fails = [lbl for ok, lbl in zip(c, ("평균", "가운데 값", "같은 10분위 대비")) if not ok]
    return ("유효", "") if all(c) else ("미통과", " · ".join(fails))


def measure(cal, tick, events: pd.DataFrame, fdates: dict, PP: dict, rng) -> dict:
    col = {t: j for j, t in enumerate(tick)}
    pos = {d: i for i, d in enumerate(cal)}
    U = PP["univ"][RB.PRIMARY_U]
    T, N = U.shape
    info = {"events_all": int(len(events)), "kind": events["kind"].value_counts().to_dict()}
    ev = events[events["kind"] == K_FIRST].copy()
    ev["in_db"] = ev["ticker"].isin(col)
    info["first_not_in_price_db"] = int((~ev["in_db"]).sum())
    ev = ev[ev["in_db"]].copy()
    ev["t"] = [D.event_index(a.strftime("%Y-%m-%d"), a.strftime("%H:%M") if h else "", cal, pos)
               for a, h in zip(ev["first_at"], ev["has_time"])]
    info["event_day_outside_calendar"] = int(ev["t"].isna().sum())
    ev = ev[ev["t"].notna()].copy()
    ev["t"] = ev["t"].astype(int)
    ev["j"] = ev["ticker"].map(col).astype(int)
    info["first_before_dedup"] = int(len(ev))
    ev = first_only(ev)
    info["first_events"] = int(len(ev))
    tt, jj = ev["t"].to_numpy(dtype=int), ev["j"].to_numpy(dtype=int)
    ev["event_day"] = pd.Series([cal[t] for t in tt], index=ev.index, dtype=object)
    ev["year"] = pd.Series([cal[t][:4] for t in tt], index=ev.index, dtype=object)
    ev["in_univ"] = U[tt, jj]
    ev["pre20"], ev["day0"] = PP["pre20"][tt, jj], PP["day0"][tt, jj]
    ev["entry_open"] = PP["ent"][tt, jj]
    ev["limit_open"] = PP["limit_open"][tt, jj] & ~np.isnan(ev["entry_open"].to_numpy(dtype=float))
    ev["status"] = np.where(np.isnan(ev["entry_open"].to_numpy(dtype=float)), "편입 불가(다음 날 거래 없음)",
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
    # 첫 보도 뒤 공시
    nf, lag = [], []
    for r in ev.itertuples():
        x = next_filing(fdates.get(r.ticker, []), r.first_at.strftime("%Y-%m-%d"))
        nf.append(x or "")
        lag.append(max(0, int(np.searchsorted(cal, x)) - int(r.t)) if x else np.nan)
    ev["filing_after"], ev["filing_lag"] = nf, lag
    ev["follow"] = (T - 1) - ev["t"]
    iu = ev[ev["in_univ"]]
    info["events_in_universe"] = int(len(iu))
    info["status_in_universe"] = iu["status"].value_counts().to_dict()
    info["novelty_in_universe"] = iu["novelty"].value_counts().to_dict()
    info["label_in_universe"] = iu["label"].value_counts().to_dict()
    info["time_known_in_universe"] = int(iu["has_time"].sum())
    groups = [("전체", "전체", iu)]
    groups += [("당일", f"+{DAY0_CUT:.0f}% 이상", iu[iu["day0"] >= DAY0_CUT]), ("당일", f"+{DAY0_CUT:.0f}% 미만", iu[iu["day0"] < DAY0_CUT])]
    groups += [("새로움", n, iu[iu["novelty"] == n]) for n in (N_NEW, N_RE, N_UNK)]
    groups += [("유형", lab, iu[iu["label"] == lab]) for lab in LABELS]
    groups += [("연도", y, iu[iu["year"] == y]) for y in sorted(iu["year"].unique())]
    groups += [("참고", "범위 밖 포함 전체", ev)]
    rows, heads = [], []
    for kind, name, g in groups:
        heads.append({"split": kind, "group": name, **D.head_stats(g),
                      "entered": int((g["status"] == "편입").sum()),
                      "limit_open": int((g["status"] == "편입 불가(상한가 시가)").sum()),
                      "no_trade": int((g["status"] == "편입 불가(다음 날 거래 없음)").sum())})
        for h in HS:
            rows.append({"split": kind, "group": name, "h": h, **D.stats(g, h, rng, with_b=(kind != "참고"))})
    verdicts = []
    for r in rows:
        if r["h"] != 20 or r["split"] in ("연도", "참고"):
            continue
        v, why = verdict_of(r)
        verdicts.append({"split": r["split"], "group": r["group"], "n": int(r.get("n") or 0), "mean": r.get("mean"),
                         "median": r.get("median"), "b_diff": r.get("b_diff"), "b_lo": r.get("b_lo"),
                         "b_hi": r.get("b_hi"), "verdict": v, "why": why,
                         "role": "본 판정" if r["split"] == "전체" else "참고"})
    fl = {}
    for name, g in (("판정용 범위", iu), ("범위 밖 포함", ev)):
        d = {"events": int(len(g))}
        for w in (60, 120):
            gg = g[g["follow"] >= w]
            d[f"base{w}"] = int(len(gg))
            d[f"within{w}"] = int((gg["filing_lag"] <= w).sum())
        got = g["filing_lag"].dropna()
        d["ever"] = int(len(got))
        d["lag_median"] = float(got.median()) if len(got) else None
        d["lag_median_within120"] = float(got[got <= 120].median()) if (got <= 120).any() else None
        fl[name] = d
    return {"events": ev, "rows": rows, "heads": heads, "verdict": verdicts, "info": info, "filing_after": fl}


# ───────────────────────── 출력 ─────────────────────────
f_ = RB.f


def report(res: dict) -> None:
    print("\n[사건 수 · 첫 보도 전 · 당일] 나눔 묶음 | 사건 편입 상한가시가 다음날거래없음 | 첫 보도 전 20일 평균/가운데 | 사건일 당일 평균/가운데/오른%")
    for r in res["heads"]:
        print(f"{r['split']} {r['group']} | {r['events']} {r['entered']} {r['limit_open']} {r['no_trade']} | "
              f"{f_(r['pre20_mean'])}/{f_(r['pre20_median'])} | {f_(r['day0_mean'])}/{f_(r['day0_median'])}/{f_(r['day0_up'], '.1f')}")
    print("\n[편입 후] 나눔 묶음 h | n 평균 가운데 오른% 하위10% −10%닿음% | A 전 종목 대비 [구간] | B 같은 10분위 대비 [구간] (n)")
    for r in res["rows"]:
        if not r.get("n"):
            print(f"{r['split']} {r['group']} {r['h']:>2} | 0")
            continue
        print(f"{r['split']} {r['group']} {r['h']:>2} | {r['n']:>4} {f_(r['mean'])} {f_(r['median'])} {f_(r['up'], '.1f')} "
              f"{f_(r['p10'])} {f_(r['touch10'], '.1f')} | "
              f"{f_(r.get('a_diff'))} [{f_(r.get('a_lo'))},{f_(r.get('a_hi'))}] | "
              f"{f_(r.get('b_diff'))} [{f_(r.get('b_lo'))},{f_(r.get('b_hi'))}] ({r.get('b_n', '-')})")
    print("\n[첫 보도 뒤 공시] 묶음 | 사건 | 60거래일 안(대상) | 120거래일 안(대상) | 언제든 | 걸린 거래일 가운데(전체 / 120일 안)")
    for name, d in res["filing_after"].items():
        print(f"  {name} | {d['events']} | {d['within60']}({d['base60']}) | {d['within120']}({d['base120']}) | {d['ever']} | "
              f"{f_(d['lag_median'], '.0f')} / {f_(d['lag_median_within120'], '.0f')}")
    vd = res["verdict"]
    print(f"\n[판정] {len(vd)}칸 중 유효 {sum(v['verdict'] == '유효' for v in vd)}칸 (본 판정 = 전체)")
    for v in vd:
        print(f"  {v['role']} {v['split']} {v['group']} | n {v['n']} | 20일 평균 {f_(v['mean'])} 가운데 {f_(v['median'])} | B {f_(v['b_diff'])} "
              f"[{f_(v['b_lo'])},{f_(v['b_hi'])}] | {v['verdict']}" + (f"({v['why']})" if v["why"] else ""))


def side_by_side(res: dict) -> None:
    if not A2_STATS.exists():
        return
    a2 = pd.read_csv(A2_STATS)
    a2 = a2[(a2["split"] == "전체") & (a2["group"] == "전체")].set_index("h")
    b1 = {r["h"]: r for r in res["rows"] if r["split"] == "전체"}
    print("\n[나란히] h | 첫 보도 다음 날 매수: n 평균 가운데 오른% B[구간] | 공시 다음 날 매수(A2): n 평균 가운데 오른% B[구간]")
    for h in HS:
        b, a = b1.get(h, {}), a2.loc[h].to_dict() if h in a2.index else {}
        print(f"  {h:>2} | {b.get('n', 0)} {f_(b.get('mean'))} {f_(b.get('median'))} {f_(b.get('up'), '.1f')} "
              f"{f_(b.get('b_diff'))} [{f_(b.get('b_lo'))},{f_(b.get('b_hi'))}] | "
              f"{int(a.get('n', 0))} {f_(a.get('mean'))} {f_(a.get('median'))} {f_(a.get('up'), '.1f')} "
              f"{f_(a.get('b_diff'))} [{f_(a.get('b_lo'))},{f_(a.get('b_hi'))}]")


# ───────────────────────── 구현 검사 ─────────────────────────
def selftest() -> int:
    dt = datetime
    # ① 운영 분류 + 종목 연결(운영 함수 그대로 부르는지)
    alias = NW.build_alias_index({"000010": "가나전자", "000020": "다라화학", "000030": "마바중공업"})
    lk = lambda s: NW.map_tickers(s, alias)  # noqa: E731
    art = pd.DataFrame([
        {"id": "a", "at": dt(2020, 1, 6, 10), "has_time": True, "title": "가나전자, 경영권 분쟁 본격화", "source": "s",
         "origin": "GOOGLE", "region": "KR", "category": "", "links": lk("가나전자, 경영권 분쟁 본격화"), "src": "x"},
        {"id": "b", "at": dt(2020, 1, 6, 11), "has_time": True, "title": "가나전자·다라화학 경영권 분쟁", "source": "s",
         "origin": "GOOGLE", "region": "KR", "category": "", "links": lk("가나전자·다라화학 경영권 분쟁"), "src": "x"},
        {"id": "c", "at": dt(2020, 1, 6, 12), "has_time": True, "title": "다라화학 경영권 분쟁 종결", "source": "s",
         "origin": "GOOGLE", "region": "KR", "category": "", "links": lk("다라화학 경영권 분쟁 종결"), "src": "x"},
        {"id": "d", "at": dt(2020, 1, 6, 13), "has_time": True, "title": "[공시] 마바중공업 공개매수신고서", "source": "s",
         "origin": "DART", "region": "KR", "category": "", "links": lk("마바중공업 공개매수"), "src": "x"},
        {"id": "e", "at": dt(2020, 1, 6, 14), "has_time": True, "title": "마바중공업 공개매수 나선 사모펀드", "source": "s",
         "origin": "NAVER", "region": "KR", "category": "", "links": lk("마바중공업 공개매수 나선 사모펀드"), "src": "x"},
        {"id": "f", "at": dt(2020, 1, 6, 15), "has_time": True, "title": "이름 없는 회사 경영권 분쟁", "source": "s",
         "origin": "NAVER", "region": "KR", "category": "", "links": [], "src": "x"},
    ])
    hits, rej = detect_hits(art)
    assert list(zip(hits["id"], hits["ticker"], hits["label"])) == [("a", "000010", "경영권 분쟁"), ("e", "000030", "공개매수")]
    assert rej == {"여러 종목을 나열": 1, "분쟁 종결 기사": 1, "공시 목록 항목(보도 아님)": 1, "연결된 종목이 없음": 1}, rej
    # ② 시각 읽기
    assert parse_when("01100101.20190305172210001", "20190305") == (dt(2019, 3, 5, 17, 22, 10), True)
    assert parse_when("", "20190305") == (dt(2019, 3, 5), False)
    assert parse_when("", "2019-03-05 09:10") == (dt(2019, 3, 5, 9, 10), True)
    assert parse_when("", "2019-03-05T00:10:00+00:00") == (dt(2019, 3, 5, 9, 10), True)
    assert parse_when("", "") == (None, False)
    # ③ 사건 묶기 · 직전 공시 · 새로움 — 달력은 평일
    cal = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2018-01-02", periods=900)]
    cov0 = dt(2018, 1, 2)

    def H(rows):
        return pd.DataFrame([{"id": str(k), "at": a, "has_time": True, "ticker": t, "name": t, "label": lab,
                              "title": "t", "source": "s", "src": "x"} for k, (t, a, lab) in enumerate(rows)])
    base = dt(2020, 3, 2, 10, 0)
    hs = H([("A", base, "경영권 분쟁"), ("A", base + timedelta(days=30), "공개매수"),
            ("A", base + timedelta(days=90, hours=23), "주주제안"),                 # 앞 기사와 60일 23시간 → 같은 사건
            ("A", base + timedelta(days=152), "표 대결"),                           # 61일 1시간 → 새 사건(재점화)
            ("B", base, "공개매수"), ("C", base, "공개매수"), ("D", base, "공개매수"), ("E", dt(2018, 2, 1, 9), "가처분"),
            ("F", dt(2018, 6, 1, 9), "가처분")])
    i0 = E._pos(cal, base.strftime("%Y-%m-%d"))
    fd = {"B": [cal[i0 - 120]], "C": [cal[i0 - 121]], "D": [base.strftime("%Y-%m-%d")]}
    ev = build_events(hs, fd, cal, cov0)
    g = {(r.ticker, r.first_at): r for r in ev.itertuples()}
    a1, a2 = g[("A", base)], g[("A", base + timedelta(days=152))]
    assert len(ev[ev.ticker == "A"]) == 2 and a1.n_articles == 3 and a1.label == "경영권 분쟁" and a1.kind == K_FIRST
    assert a1.novelty == N_NEW and a2.kind == K_FIRST and a2.novelty == N_RE and a2.label == "표 대결"
    assert g[("B", base)].kind == K_AFTER and g[("B", base)].prior_filing == cal[i0 - 120]      # 120거래일 전 = 안
    assert g[("C", base)].kind == K_FIRST and g[("C", base)].novelty == N_RE                    # 121거래일 전 = 밖, 365일 안
    assert g[("D", base)].kind == K_AFTER                                                       # 같은 날 공시
    assert g[("E", dt(2018, 2, 1, 9))].kind == K_NA                                             # 수집 시작 60일 이내
    assert g[("F", dt(2018, 6, 1, 9))].kind == K_FIRST and g[("F", dt(2018, 6, 1, 9))].novelty == N_UNK
    assert prior_filing(["2020-02-29"], dt(2020, 3, 1, 9), cal) == "2020-02-29"                 # 휴장일 기사
    assert next_filing(["2020-03-02", "2020-03-05"], "2020-03-02") == "2020-03-05"
    # ④ 종목별 첫 사건만
    fo = first_only(pd.DataFrame({"ticker": ["A", "A", "A", "B"], "t": [10, 130, 131, 5],
                                  "first_at": [dt(2020, 1, 1)] * 4}))
    assert list(zip(fo["ticker"], fo["t"])) == [("B", 5), ("A", 10), ("A", 131)]
    # ⑤ 가짜 가격으로 전체 예행 + 손 계산 대조
    cal, O, Hh, L, C, V, shares, _ = RB.synth()
    T, N = C.shape
    tick = [f"{i:05d}0" for i in range(N)]
    brk = np.zeros((T, N), dtype=bool)
    PP = D.prepare(cal, O, Hh, L, C, V, shares, brk)
    rng = np.random.default_rng(5)
    U = PP["univ"][RB.PRIMARY_U]
    tt, jj = np.nonzero(U[300:700])
    pick = rng.choice(len(tt), 300, replace=False)
    hm = rng.choice(["09:10", "15:29", "15:30", "20:00"], 300)
    rows = [(tick[j], dt.strptime(f"{cal[t + 300]} {m}", "%Y-%m-%d %H:%M"), str(rng.choice(LABELS)))
            for t, j, m in zip(tt[pick], jj[pick], hm)]
    hs = H(rows)
    hs.loc[hs.index[::7], "has_time"] = False
    fdates = {tick[j]: [cal[min(T - 1, t + 300 + int(rng.integers(1, 90)))]] for t, j in list(zip(tt[pick], jj[pick]))[::3]}
    events = build_events(hs, fdates, cal, dt.strptime(cal[0], "%Y-%m-%d"))
    res = measure(cal, tick, events, fdates, PP, np.random.default_rng(A.SEED))
    ev = res["events"]
    assert len(ev) and (ev.groupby("ticker")["t"].diff().dropna() > GAP).all() and (ev["kind"] == K_FIRST).all()
    pos = {d: i for i, d in enumerate(cal)}
    for r in ev.head(60).itertuples():                           # 사건일: 15:30 전이면 그날, 아니면(시각 모름 포함) 다음 거래일
        d0 = pos[r.first_at.strftime("%Y-%m-%d")]
        same = r.has_time and r.first_at.strftime("%H:%M") < "15:30"
        assert r.t == (d0 if same else d0 + 1), (r.first_at, r.has_time, r.t, d0)
    r = ev[(ev["status"] == "편입") & ev["net20"].notna() & ev["in_univ"]].iloc[0]
    t, j = int(r.t), int(r.j)
    Cf = pd.Series(C[:, j]).ffill().to_numpy()
    ext = C[t + 20, j] if np.isfinite(C[t + 20, j]) else pd.Series(C[:, j]).bfill().to_numpy()[t + 20]
    assert abs(r.net20 - ((ext / O[t + 1, j] - 1) * 100 - D.COST)) < 1e-9
    assert abs(r.pre20 - (Cf[t - 1] / Cf[t - 21] - 1) * 100) < 1e-9
    assert r.touch20 == float(np.nanmin(L[t + 1:t + 21, j]) * 10 <= O[t + 1, j] * 9)
    w = ev[ev["filing_after"] != ""].iloc[0]
    assert w.filing_lag == max(0, pos[w.filing_after] - int(w.t)) and w.filing_after > w.first_at.strftime("%Y-%m-%d")
    assert {v["group"] for v in res["verdict"]} >= {"전체", "+5% 이상", "+5% 미만", N_NEW, N_RE} | set(LABELS)
    assert sum(v["role"] == "본 판정" for v in res["verdict"]) == 1
    assert verdict_of({"n": 99, "mean": 5, "median": 5, "b_diff": 5, "b_lo": 1}) == ("표본 부족", "99건")
    assert verdict_of({"n": 100, "mean": 5, "median": 5, "b_diff": 5, "b_lo": 1}) == ("유효", "")
    assert verdict_of({"n": 100, "mean": 5, "median": -1, "b_diff": 5, "b_lo": -1})[0] == "미통과"
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        report(res)
        side_by_side(res)
        empty = measure(cal, tick, build_events(hs.iloc[:0], {}, cal, dt(2018, 1, 2)), {}, PP, np.random.default_rng(1))
        report(empty)                                             # 사건 0건이어도 끝까지 돈다
    assert empty["info"]["first_events"] == 0 and empty["verdict"][0]["verdict"] == "표본 부족"
    print("구현 검사 통과 (운영 분류·종목 연결 호출 · 시각 읽기 · 60일 묶기 · 직전 120거래일 공시 · 새 분쟁/재점화/미확인 · "
          "수집 시작 60일 · 사건일 15:30 · 종목별 첫 사건 · 수익률 손 계산 대조 · 첫 보도 뒤 공시 · 판정 · 사건 0건 예행)")
    return 0


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    alias = alias_index()
    art = pd.concat([load_snapshot(), load_inbox(alias)], ignore_index=True)
    cov0, cov1 = art["at"].min().to_pydatetime(), art["at"].max().to_pydatetime()
    hits, rej = detect_hits(art)
    ainfo = {"articles": int(len(art)), "by_src": art["src"].value_counts().to_dict(),
             "by_origin": art["origin"].value_counts().to_dict(),
             "by_year": art["at"].dt.year.astype(str).value_counts().sort_index().to_dict(),
             "coverage": [cov0.isoformat(timespec="minutes"), cov1.isoformat(timespec="minutes")],
             "hits": int(len(hits)), "hits_by_year": hits["at"].dt.year.astype(str).value_counts().sort_index().to_dict()
             if len(hits) else {}, "hits_by_label": hits["label"].value_counts().to_dict(),
             "hit_tickers": int(hits["ticker"].nunique()), "rejected": rej}
    hits.to_csv(OUT / "hits.csv", index=False)
    f = pd.read_csv(FILINGS, dtype=str).fillna("")
    fdates = filing_dates(f)
    px, meta, kospi, cal = RB.load()
    px, tick, M = RB.mats(px, cal)
    O, H, L, C, V = M["o"], M["h"], M["l"], M["c"], M["v"]
    T, N = C.shape
    brk = A.break_days(px, T, N)[A.PRIMARY]
    sh = CF.shares_map(meta)
    shares = np.array([sh.get(t, np.nan) for t in tick])
    PP = D.prepare(cal, O, H, L, C, V, shares, brk)
    events = build_events(hits, fdates, cal, cov0)
    events.to_csv(OUT / "events_all.csv", index=False)
    res = measure(cal, tick, events, fdates, PP, np.random.default_rng(A.SEED))
    res["events"].drop(columns=["j"]).to_csv(OUT / "events.csv", index=False)
    pd.DataFrame(res["rows"]).to_csv(OUT / "stats.csv", index=False)
    pd.DataFrame(res["heads"]).to_csv(OUT / "heads.csv", index=False)
    pd.DataFrame(res["verdict"]).to_csv(OUT / "verdict.csv", index=False)
    info = {"articles": ainfo, **res["info"], "filing_after": res["filing_after"], "filings": int(len(f)),
            "calendar": [cal[0], cal[-1]], "tickers": N, "cost": D.COST}
    (OUT / "summary.json").write_text(json.dumps(info, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False, indent=1, default=str))
    if len(events):
        print("\n[사건 전체 — 판정 포함] 종목 | 첫 기사 시각 | 유형 | 판정 · 새로움 | 기사 수 | 제목")
        for r in events.itertuples():
            print(f"  {r.name}({r.ticker}) | {r.first_at:%Y-%m-%d %H:%M} | {r.label} | {r.kind} · {r.novelty} | {r.n_articles} | {r.title[:60]}")
    report(res)
    side_by_side(res)
    return 0


if __name__ == "__main__":
    raise SystemExit(selftest() if "--selftest" in sys.argv else main())
