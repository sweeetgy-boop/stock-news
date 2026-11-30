# -*- coding: utf-8 -*-
"""[연구 전용] 지지 구간 사건(진입·이탈)의 이후 수익률 측정.

입력  data/research/prices_adj.db  (fetch_prices.py 가 만든 별도 파일)
출력  data/research/support_zone/  events.csv · zones.csv · tables.md · summary.json

측정 규약 (보고서에 그대로 적는다)
- 측정 창: 사건일이 WINDOW_START 이후인 사건. 그 전 데이터는 구간을 미리
  만들어 두는 예열용이다.
- 수익률: 사건일 **다음 시장 거래일 시가**에 편입, 편입일을 1일째로 센
  h 번째 거래일 종가에 청산(운영 추적 paper.py 와 같은 셈법). 왕복 0.5%p 차감.
  · 다음 거래일에 그 종목 거래가 없으면 편입 불가(표본에서 뺀다 · 건수 보고)
  · 청산일에 거래가 없으면 그 뒤 첫 거래 종가, 다시 거래되지 않으면(상장폐지)
    마지막 거래 종가.
- 전 종목 평균: 같은 날 같은 규약으로 편입할 수 있었던 연구 범위 전 종목의
  단순 평균(같은 비용 차감). 차이 = 사건 수익률 − 그날 전 종목 평균.
- 신뢰구간: 차이 평균의 95% 부트스트랩. 같은 날 사건은 시장 움직임을 같이
  타므로 **사건일 단위로** 다시 뽑는다(5,000회 · 고정 시드).
- 가격 불연속(수정주가 흠) 처리 — 세 가지로 계산해 나란히 본다. 기준은 종가의
  전 거래 종가 대비 변동이 ±JUMP_PCT(가격제한폭 30% + 수정주가 반올림 여유)를
  넘는 날. 편입일 뒤 ~ 청산일까지에 그런 날이 끼면 그 수익률을 뺀다(사건과
  전 종목 평균에 똑같이 적용).
    up_halt (기본) 거래정지 뒤 **급등**만 뺀다. 감자·병합 거래정지 뒤 수정되지
                   않은 가격(예: 2,080원 → 890,000원)이라 수익률이 아니다.
                   정리매매 급락·정지 뒤 급락은 실제 손실이므로 남긴다.
    raw            아무것도 빼지 않는다.
    sym            ±JUMP_PCT 초과를 전부 뺀다(운영 PRICE_JUMP_BREAK_PCT 관례 ·
                   정리매매 손실도 빠진다).
- 국면: stocknews.regime 의 classify · confirm 을 그대로 써서 연구 데이터로
  날짜별 확정 국면을 다시 계산한다(그날까지의 값만 쓴다).
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import zones as Z  # noqa: E402

SRC = ROOT / "data" / "research" / "prices_adj.db"
OUT = ROOT / "data" / "research" / "support_zone"
WINDOW_START = "2021-11-20"      # 최근 5년
HORIZONS = (20, 60)
COST = 0.5                       # 왕복 %p
N_BOOT = 5000
SEED = 20261120
MIN_N = 100                      # 판정 최소 표본
JUMP_PCT = 30.6                  # 가격제한폭 30% + 수정주가 정수 반올림 여유
VARIANTS = ("up_halt", "raw", "sym")
VARIANT_LABEL = {"up_halt": "정지 뒤 급등만 제외(기본)", "raw": "원자료 그대로",
                 "sym": "±30.6% 초과 전부 제외"}
PRIMARY = "up_halt"
TYPES = ("entry", "exit")
TYPE_LABEL = {"entry": "진입", "exit": "이탈"}


# ───────────────────────── 적재 ─────────────────────────
def load():
    with closing(sqlite3.connect(f"file:{SRC}?mode=ro", uri=True)) as con:
        px = pd.read_sql_query("SELECT ticker, d, o, c FROM prices ORDER BY ticker, d", con)
        meta = pd.read_sql_query("SELECT * FROM meta", con)
        idx = pd.read_sql_query("SELECT name, d, c FROM idx ORDER BY d", con)
    kospi = idx[idx["name"] == "KOSPI"].set_index("d")["c"]
    # 시장 달력 = 지수가 있고 500종목 이상 거래된 날
    cnt = px.groupby("d")["ticker"].size()
    cal = sorted(set(cnt[cnt >= 500].index) & set(kospi.index))
    return px, meta, kospi, cal


def matrices(px: pd.DataFrame, cal: list[str]):
    pos = {d: i for i, d in enumerate(cal)}
    px = px[px["d"].isin(pos)].copy()
    px["i"] = px["d"].map(pos).astype(np.int32)
    tick = sorted(px["ticker"].unique())
    col = {t: j for j, t in enumerate(tick)}
    px["j"] = px["ticker"].map(col).astype(np.int32)
    T, N = len(cal), len(tick)
    O = np.full((T, N), np.nan)
    C = np.full((T, N), np.nan)
    O[px["i"].values, px["j"].values] = px["o"].values
    C[px["i"].values, px["j"].values] = px["c"].values
    return px, tick, O, C


# ───────────────────────── 국면 ─────────────────────────
def regimes(C: np.ndarray, cal: list[str], kospi: pd.Series) -> list:
    from stocknews import config as cfg
    from stocknews import regime as rg
    w = int(cfg.REGIME_BREADTH_MA)
    T, N = C.shape
    above = np.zeros(T)
    denom = np.zeros(T)
    for j in range(N):
        col = C[:, j]
        m = ~np.isnan(col)
        v = col[m]
        if len(v) < w:
            continue
        cs = np.cumsum(v)
        wsum = cs[w - 1:] - np.r_[0.0, cs[:-w]]
        ii = np.flatnonzero(m)[w - 1:]
        denom[ii] += 1
        above[ii] += (v[w - 1:] * w > wsum)
    ks = kospi.sort_index()
    ma = ks.rolling(int(cfg.REGIME_MA_LONG)).mean()
    raw = []
    rows = []
    for i, d in enumerate(cal):
        pct = 100.0 * above[i] / denom[i] if denom[i] >= int(cfg.REGIME_MIN_BREADTH_N) else None
        c = float(ks[d]) if d in ks.index else None
        m200 = float(ma[d]) if d in ma.index and not np.isnan(ma[d]) else None
        r = rg.classify(c, m200, pct)
        raw.append(r)
        rows.append((d, c, m200, pct, int(denom[i]), r))
    conf = rg.confirm(raw)
    lab = [x["label"] for x in conf]
    df = pd.DataFrame(rows, columns=["d", "kospi", "ma200", "above_pct", "n", "raw"])
    df["label"] = lab
    return lab, df


# ───────────────────────── 수익률 ─────────────────────────
def break_days(px: pd.DataFrame, T: int, N: int) -> dict[str, np.ndarray]:
    """변형별 불연속일 표시 (T×N bool). px 는 ticker·i 순으로 정렬돼 있어야 한다."""
    g = px.groupby("j", sort=False)
    gap = g["i"].diff()
    r = (px["c"] / g["c"].shift() - 1.0) * 100.0
    out = {"raw": np.zeros((T, N), dtype=bool)}
    for name, m in (("up_halt", (r > JUMP_PCT) & (gap > 1)), ("sym", r.abs() > JUMP_PCT)):
        b = np.zeros((T, N), dtype=bool)
        b[px.loc[m, "i"].to_numpy(), px.loc[m, "j"].to_numpy()] = True
        out[name] = b
    return out


def forward_returns(O: np.ndarray, C: np.ndarray, brk: np.ndarray | None = None):
    """R[h][t, n] = 사건일 t 기준 순수익률(%). 편입 불가·미도래·불연속 통과는 NaN."""
    T, N = C.shape
    Cb = pd.DataFrame(C).bfill().to_numpy()
    Cf = pd.DataFrame(C).ffill().to_numpy()
    halted = np.isnan(C)
    Cx = np.where(np.isnan(Cb), Cf, Cb)          # 뒤 첫 거래 종가, 없으면 마지막 거래 종가
    delisted_fill = np.isnan(Cb)                 # 그 뒤로 다시 거래 없음
    cross = None
    if brk is not None and brk.any():
        cb = np.cumsum(brk, axis=0).astype(float)            # 그날까지 불연속 횟수
        at_trade = np.where(halted, np.nan, cb)
        nxt = pd.DataFrame(at_trade).bfill().to_numpy()      # 실제 청산 거래일의 값
        cbx = np.where(np.isnan(nxt), cb, nxt)
        cross = (cbx, cb)
    R, FLAG = {}, {}
    for h in HORIZONS:
        r = np.full((T, N), np.nan)
        fl = np.zeros((T, N), dtype=np.int8)     # 0 정상 · 1 정지 뒤 첫 종가 · 2 마지막 종가
        if T > h:
            ent = O[1:T - h + 1]                 # t+1
            ext = Cx[h:T]                        # t+h
            r[:T - h] = (ext / ent - 1.0) * 100.0 - COST
            fl[:T - h] = np.where(delisted_fill[h:T], 2, np.where(halted[h:T], 1, 0))
            if cross is not None:
                # 편입일(t+1) 뒤 ~ 실제 청산일까지 불연속이 있으면 뺀다.
                bad = (cross[0][h:T] - cross[1][1:T - h + 1]) > 0
                r[:T - h][bad] = np.nan
        R[h], FLAG[h] = r, fl
    return R, FLAG


def bench(R: dict) -> dict:
    out = {}
    for h, r in R.items():
        with np.errstate(all="ignore"):
            n = np.sum(~np.isnan(r), axis=1)
            mean = np.nanmean(r, axis=1)
            med = np.nanmedian(r, axis=1)
            up = np.nansum(r > 0, axis=1) / np.where(n > 0, n, np.nan)
        out[h] = {"mean": mean, "median": med, "up": up, "n": n}
    return out


# ───────────────────────── 사건 ─────────────────────────
def build_events(px, tick, cal, selfcheck: int = 150):
    cal_dates = np.array(cal, dtype="datetime64[D]")
    pk = {b: Z.period_keys(cal_dates, b) for b in Z.BASES}
    pe = {b: Z.period_ends(pk[b]) for b in Z.BASES}
    zs: list[Z.Zone] = []
    rng = np.random.default_rng(SEED)
    check = set(rng.choice(tick, size=min(selfcheck, len(tick)), replace=False))
    for t, g in px.groupby("ticker", sort=True):
        idx = g["i"].to_numpy()
        o = g["o"].to_numpy(dtype=float)
        c = g["c"].to_numpy(dtype=float)
        zs += Z.find_zones(t, idx, o, c, pk, pe)
        if t in check:
            Z.selfcheck_no_lookahead(t, idx, o, c, cal_dates)
    return zs, len(check)


def events_frame(zs, tick, cal, lab, RV, FLAG, BV, w0: int) -> pd.DataFrame:
    """사건 한 줄에 변형별 수익률을 다 싣는다(net20@raw 처럼). 접미사 없는 열은 기본 변형."""
    col = {t: j for j, t in enumerate(tick)}
    T = len(cal)
    rows = []
    for zi, z in enumerate(zs):
        for typ, t in (("entry", z.entry_i), ("exit", z.exit_i)):
            if t < 0 or t < w0:
                continue
            j = col[z.ticker]
            rec = {"zone": zi, "ticker": z.ticker, "base": z.base, "type": typ, "t": t,
                   "d": cal[t], "lo": z.lo, "hi": z.hi, "known_d": cal[z.known_i],
                   "since_known": t - z.known_i, "regime": lab[t] or "국면 없음",
                   "had_entry": int(z.entry_i >= 0) if typ == "exit" else 1}
            for h in HORIZONS:
                rec[f"flag{h}"] = int(FLAG[h][t, j])
                rec[f"matured{h}"] = int(t + h <= T - 1)
                for v in VARIANTS:
                    sfx = "" if v == PRIMARY else f"@{v}"
                    rec[f"net{h}{sfx}"] = RV[v][h][t, j]
                    rec[f"bench{h}{sfx}"] = BV[v][h]["mean"][t]
                    rec[f"bmed{h}{sfx}"] = BV[v][h]["median"][t]
                    rec[f"bup{h}{sfx}"] = BV[v][h]["up"][t]
            rows.append(rec)
    return pd.DataFrame(rows)


def first_only(ev: pd.DataFrame, h: int) -> pd.Series:
    """같은 종목·같은 기준·같은 종류에서, 앞서 센 사건의 보유 기간(h)과 겹치면 뺀다."""
    keep = pd.Series(False, index=ev.index)
    for _, g in ev.sort_values(["t", "zone"]).groupby(["ticker", "base", "type"], sort=False):
        last = -10 ** 9
        for ix, t in zip(g.index, g["t"]):
            if t - last >= h:
                keep[ix] = True
                last = t
    return keep


# ───────────────────────── 통계 ─────────────────────────
def boot_ci(diff: np.ndarray, t: np.ndarray, rng) -> tuple[float, float]:
    """사건일 단위 부트스트랩 — 평균(차이)의 95% 구간."""
    df = pd.DataFrame({"t": t, "x": diff}).groupby("t")["x"].agg(["sum", "count"])
    s, n = df["sum"].to_numpy(), df["count"].to_numpy().astype(float)
    D = len(s)
    if D < 2:
        return (np.nan, np.nan)
    means = np.empty(N_BOOT)
    step = 500
    for a in range(0, N_BOOT, step):
        w = rng.multinomial(D, np.full(D, 1.0 / D), size=step)
        means[a:a + step] = (w @ s) / (w @ n)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return float(lo), float(hi)


def stat_row(sub: pd.DataFrame, h: int, rng) -> dict:
    x = sub[f"net{h}"].to_numpy(dtype=float)
    ok = ~np.isnan(x)
    x = x[ok]
    b = sub[f"bench{h}"].to_numpy(dtype=float)[ok]
    t = sub["t"].to_numpy()[ok]
    n = len(x)
    if n == 0:
        return {"n": 0}
    diff = x - b
    lo, hi = boot_ci(diff, t, rng) if n >= 2 else (np.nan, np.nan)
    return {"n": n, "days": int(len(np.unique(t))), "mean": float(x.mean()),
            "median": float(np.median(x)), "up": float((x > 0).mean() * 100),
            "b_mean": float(b.mean()),
            "b_median": float(sub[f"bmed{h}"].to_numpy(dtype=float)[ok].mean()),
            "b_up": float(sub[f"bup{h}"].to_numpy(dtype=float)[ok].mean() * 100),
            "diff": float(diff.mean()), "ci_lo": lo, "ci_hi": hi}


def verdict(r: dict) -> tuple[str, str]:
    """(추천 기준, 하락 경고 기준) — 각각 '해당' / '미해당(이유)'."""
    if not r.get("n"):
        return "미해당(표본 없음)", "미해당(표본 없음)"

    def judge(sign: int) -> str:
        miss = []
        if not (r["mean"] * sign > 0):
            miss.append("평균 부호")
        if not (r["diff"] * sign > 0):
            miss.append("전 종목 대비")
        edge = r["ci_lo"] if sign > 0 else r["ci_hi"]
        if not (edge * sign > 0):
            miss.append("신뢰구간이 0 포함")
        if r["n"] < MIN_N:
            miss.append(f"표본 {r['n']} < {MIN_N}")
        return "해당" if not miss else "미해당(" + " · ".join(miss) + ")"
    return judge(+1), judge(-1)


def tables(ev: pd.DataFrame, label: str, rng) -> list[dict]:
    out = []
    keeps = {h: first_only(ev, h) for h in HORIZONS}
    for base in Z.BASES:
        for typ in TYPES:
            for h in HORIZONS:
                for cnt_name, mask in (("전부", pd.Series(True, index=ev.index)),
                                       ("첫 사건만", keeps[h])):
                    sel = ev[(ev["base"] == base) & (ev["type"] == typ) & mask]
                    for reg in ("전체", "상승", "중립", "하락", "국면 없음"):
                        sub = sel if reg == "전체" else sel[sel["regime"] == reg]
                        r = stat_row(sub, h, rng)
                        r.update({"set": label, "base": Z.BASE_LABEL[base],
                                  "type": TYPE_LABEL[typ], "h": h, "count": cnt_name,
                                  "regime": reg, "events": int(len(sub)),
                                  "no_entry": int(sub[f"net{h}"].isna().sum()
                                                  - (sub[f"matured{h}"] == 0).sum())
                                  if len(sub) else 0,
                                  "not_matured": int((sub[f"matured{h}"] == 0).sum())
                                  if len(sub) else 0})
                        r["rec"], r["warn"] = verdict(r)
                        out.append(r)
    return out


def entry_to_exit(zs, cal, w0: int) -> list[dict]:
    T = len(cal)
    out = []
    for base in Z.BASES:
        ent = [z for z in zs if z.base == base and z.entry_i >= w0]
        if not ent:
            continue
        dur = np.array([z.exit_i - z.entry_i for z in ent if z.exit_i >= 0])
        row = {"base": Z.BASE_LABEL[base], "entries": len(ent),
               "exited": int(len(dur)), "exited_pct": 100.0 * len(dur) / len(ent),
               "dur_median": float(np.median(dur)) if len(dur) else None,
               "dur_mean": float(dur.mean()) if len(dur) else None,
               "dur_p25": float(np.percentile(dur, 25)) if len(dur) else None,
               "dur_p75": float(np.percentile(dur, 75)) if len(dur) else None}
        for k in (5, 20, 60, 120, 250):
            fol = [z for z in ent if z.entry_i + k <= T - 1]       # 그만큼 지켜본 진입만
            hit = sum(1 for z in fol if 0 <= z.exit_i <= z.entry_i + k)
            row[f"within{k}"] = 100.0 * hit / len(fol) if fol else None
            row[f"within{k}_n"] = len(fol)
        out.append(row)
    return out


def zone_counts(zs, cal, w0: int) -> list[dict]:
    out = []
    for base in Z.BASES:
        zz = [z for z in zs if z.base == base]
        inw = [z for z in zz if z.known_i >= w0]
        ex = [z for z in zz if z.exit_i >= w0]
        gap = np.array([z.entry_i - z.known_i for z in zz if z.entry_i >= w0])
        out.append({
            "base": Z.BASE_LABEL[base], "zones_all": len(zz), "zones_in_window": len(inw),
            "tickers": len({z.ticker for z in inw}),
            "entered_pct": 100.0 * sum(z.entry_i >= 0 for z in inw) / max(1, len(inw)),
            "exited_pct": 100.0 * sum(z.exit_i >= 0 for z in inw) / max(1, len(inw)),
            "alive_at_end": sum(z.exit_i < 0 for z in zz),
            "exits_in_window": len(ex),
            "exits_without_entry_pct": 100.0 * sum(z.entry_i < 0 for z in ex) / max(1, len(ex)),
            "entry_gap_median": float(np.median(gap)) if len(gap) else None,
            "entry_gap_day1_pct": 100.0 * float((gap == 1).mean()) if len(gap) else None,
            "entry_gap_le5_pct": 100.0 * float((gap <= 5).mean()) if len(gap) else None,
            "entry_gap_gt250_pct": 100.0 * float((gap > 250).mean()) if len(gap) else None})
    return out


def main() -> int:
    t0 = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    px, meta, kospi, cal = load()
    px, tick, O, C = matrices(px, cal)
    T, N = C.shape
    w0 = next(i for i, d in enumerate(cal) if d >= WINDOW_START)
    print(f"시세 {len(px):,}행 · {N}종목 · 달력 {cal[0]} ~ {cal[-1]} ({T}거래일) · "
          f"측정 창 {cal[w0]} ~ {cal[-1]} ({T - w0}거래일) · {time.time() - t0:.0f}s", flush=True)
    lab, reg = regimes(C, cal, kospi)
    reg.to_csv(OUT / "regime_daily.csv", index=False)
    brk = break_days(px, T, N)
    RV, BV, FLAG = {}, {}, None
    for v in VARIANTS:
        RV[v], fl = forward_returns(O, C, brk[v])
        BV[v] = bench(RV[v])
        FLAG = FLAG or fl
    zs, nchk = build_events(px, tick, cal)
    print(f"구간 {len(zs):,}개 · 미래 데이터 자기검사 {nchk}종목 통과 · {time.time() - t0:.0f}s",
          flush=True)
    ev = events_frame(zs, tick, cal, lab, RV, FLAG, BV, w0)
    st = meta.set_index("ticker")["status"]
    ev["status"] = ev["ticker"].map(st)
    ev.to_csv(OUT / "events.csv", index=False)
    pd.DataFrame([{**z.__dict__, "known_d": cal[z.known_i], "first_d": cal[z.first_i],
                   "entry_d": cal[z.entry_i] if z.entry_i >= 0 else None,
                   "exit_d": cal[z.exit_i] if z.exit_i >= 0 else None} for z in zs]
                 ).to_csv(OUT / "zones.csv", index=False)

    def view(frame: pd.DataFrame, v: str) -> pd.DataFrame:
        """변형 v 의 열을 기본 이름(net20 …)으로 올린 사본."""
        if v == PRIMARY:
            return frame
        f = frame.copy()
        for h in HORIZONS:
            for k in ("net", "bench", "bmed", "bup"):
                f[f"{k}{h}"] = f[f"{k}{h}@{v}"]
        return f

    rng = np.random.default_rng(SEED)
    rows = []
    for v in VARIANTS:
        rows += tables(view(ev, v), f"전체(상장폐지 포함) · {VARIANT_LABEL[v]}", rng)

    # 생존 편향 민감도: 지금 상장된 종목만으로 사건·전 종목 평균을 다시 계산 (기본 변형)
    listed = np.array([st.get(t) == "listed" for t in tick])
    Rl = {h: np.where(listed[None, :], RV[PRIMARY][h], np.nan) for h in HORIZONS}
    Bl = bench(Rl)
    evl = ev[ev["status"] == "listed"].copy()
    for h in HORIZONS:
        evl[f"bench{h}"] = Bl[h]["mean"][evl["t"].to_numpy()]
        evl[f"bmed{h}"] = Bl[h]["median"][evl["t"].to_numpy()]
        evl[f"bup{h}"] = Bl[h]["up"][evl["t"].to_numpy()]
    rows_l = tables(evl, f"상장 종목만 · {VARIANT_LABEL[PRIMARY]}", rng)
    B = BV[PRIMARY]

    res = pd.DataFrame(rows + rows_l)
    res.to_csv(OUT / "stats.csv", index=False)
    summary = {
        "data": {"tickers": N, "listed": int(listed.sum()), "delisted": int((~listed).sum()),
                 "rows": int(len(px)), "cal_first": cal[0], "cal_last": cal[-1], "days": T,
                 "window_first": cal[w0], "window_days": T - w0},
        "regime_days_in_window": pd.Series([x or "국면 없음" for x in lab[w0:]]
                                           ).value_counts().to_dict(),
        "zones": zone_counts(zs, cal, w0),
        "entry_to_exit": entry_to_exit(zs, cal, w0),
        "delisted_events": {
            f"{Z.BASE_LABEL[b]}·{TYPE_LABEL[ty]}": {
                "events": int(len(s)), "delisted": int((s["status"] == "delisted").sum()),
                **{f"exit_fill_last_close_{h}": int((s[f"flag{h}"] == 2).sum()) for h in HORIZONS},
                **{f"exit_fill_after_halt_{h}": int((s[f"flag{h}"] == 1).sum()) for h in HORIZONS}}
            for b in Z.BASES for ty in TYPES
            for s in [ev[(ev["base"] == b) & (ev["type"] == ty)]]},
        "bench_window": {str(h): {"mean": float(np.nanmean(B[h]["mean"][w0:])),
                                  "median": float(np.nanmean(B[h]["median"][w0:])),
                                  "up": float(np.nanmean(B[h]["up"][w0:]) * 100)}
                         for h in HORIZONS},
        "breaks_in_window": {v: {"days": int(brk[v][w0:].sum()),
                                 "excluded_event_windows": {
                                     str(h): int((ev[f"net{h}@raw"].notna()
                                                  & view(ev, v)[f"net{h}"].isna()).sum())
                                     for h in HORIZONS}}
                             for v in VARIANTS},
        "params": {"jump_pct": JUMP_PCT, "primary": PRIMARY, "lookback": Z.LOOKBACK, "body_mult": Z.BODY_MULT, "cost": COST,
                   "horizons": HORIZONS, "n_boot": N_BOOT, "seed": SEED, "min_n": MIN_N},
    }
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print(f"끝 · {time.time() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
