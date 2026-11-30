# -*- coding: utf-8 -*-
"""[연구 전용] 지지 구간 예시 차트 — 임의 3종목. 발송용 차트(stocknews/chart.py)와 무관하다.

종목마다 위 = 월봉 기준 구간, 아래 = 주봉 기준 구간. 일봉(고가-저가 선 + 종가)
위에 구간을 상자로 그린다. 상자 왼쪽 = 기준 캔들 첫 거래일, 오른쪽 = 이탈일
(이탈 전이면 데이터 끝). 초록 세모 = 진입일 종가, 빨간 X = 이탈일 종가.

사용: venv/bin/python -I research/support_zone/charts.py [--seed 20261120] [--years 3]
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

SRC = ROOT / "data" / "research" / "prices_adj.db"
OUT = ROOT / "data" / "research" / "support_zone"
COLOR = {"M": "#d97706", "W": "#2563eb"}
LABEL = {"M": "월봉 기준", "W": "주봉 기준"}


def pick(zones: pd.DataFrame, meta: pd.DataFrame, since: str, seed: int, n: int = 3):
    """측정 창 안에 월봉·주봉 구간이 둘 다 있는 상장 종목 중 무작위."""
    z = zones[zones["known_d"] >= since]
    has = z.groupby("ticker")["base"].nunique()
    ok = sorted(set(has[has == 2].index) & set(meta[meta["status"] == "listed"]["ticker"]))
    rng = np.random.default_rng(seed)
    return list(rng.choice(ok, size=n, replace=False)), len(ok)


def draw(ticker: str, name: str, px: pd.DataFrame, zones: pd.DataFrame,
         since: str, path: Path) -> dict:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    from stocknews.chart import korean_font

    font = korean_font()
    if font:
        plt.rcParams["font.family"] = font
    plt.rcParams["axes.unicode_minus"] = False
    p = px[px["d"] >= since].copy()
    p["dt"] = pd.to_datetime(p["d"])
    end = p["dt"].iloc[-1]
    fig, axes = plt.subplots(2, 1, figsize=(15, 10), sharex=True)
    info = {}
    for ax, base in zip(axes, ("M", "W")):
        ax.vlines(p["dt"], p["l"], p["h"], color="#9ca3af", linewidth=0.6, zorder=1)
        ax.plot(p["dt"], p["c"], color="#111827", linewidth=0.9, zorder=2)
        zz = zones[(zones["ticker"] == ticker) & (zones["base"] == base)]
        zz = zz[(zz["exit_d"].isna()) | (zz["exit_d"] >= since)]
        n_ent = n_ex = 0
        for z in zz.itertuples():
            x0 = max(pd.Timestamp(z.first_d), p["dt"].iloc[0])
            x1 = pd.Timestamp(z.exit_d) if isinstance(z.exit_d, str) else end
            ax.add_patch(Rectangle((mdates.date2num(x0), z.lo),
                                   mdates.date2num(x1) - mdates.date2num(x0), z.hi - z.lo,
                                   facecolor=COLOR[base], alpha=0.16, edgecolor=COLOR[base],
                                   linewidth=1.0, zorder=0))
            k0, k1 = pd.Timestamp(z.first_d), pd.Timestamp(z.known_d)
            if k1 >= p["dt"].iloc[0]:                     # 기준 캔들 기간을 진하게
                ax.add_patch(Rectangle((mdates.date2num(max(k0, p["dt"].iloc[0])), z.lo),
                                       mdates.date2num(k1) - mdates.date2num(max(k0, p["dt"].iloc[0])),
                                       z.hi - z.lo, facecolor=COLOR[base], alpha=0.35,
                                       edgecolor="none", zorder=0))
            if isinstance(z.entry_d, str) and z.entry_d >= since:
                r = p[p["d"] == z.entry_d]
                ax.scatter(r["dt"], r["c"], marker="^", s=70, color="#16a34a",
                           edgecolor="white", linewidth=0.6, zorder=4)
                n_ent += 1
            if isinstance(z.exit_d, str) and z.exit_d >= since:
                r = p[p["d"] == z.exit_d]
                ax.scatter(r["dt"], r["c"], marker="X", s=70, color="#dc2626",
                           edgecolor="white", linewidth=0.6, zorder=4)
                n_ex += 1
        info[base] = {"zones": int(len(zz)), "entries": n_ent, "exits": n_ex}
        ax.set_title(f"{name}({ticker}) · {LABEL[base]} 구간 {len(zz)}개 · "
                     f"진입(초록 세모) {n_ent} · 이탈(빨간 X) {n_ex}", loc="left", fontsize=12)
        ax.set_yscale("log")
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
        ax.yaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
        ax.grid(True, color="#e5e7eb", linewidth=0.5)
        ax.set_xlim(p["dt"].iloc[0], end + pd.Timedelta(days=10))
    axes[1].xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    axes[1].xaxis.set_major_formatter(mdates.DateFormatter("%y-%m"))
    fig.text(0.01, 0.005,
             "연구용 예시 · 일봉 수정주가(고가-저가 선 + 종가, 로그 축) · 상자 = 기준 캔들 시가~종가, "
             "진한 부분 = 기준 캔들 기간, 오른쪽 끝 = 이탈일(이탈 전이면 데이터 끝)",
             fontsize=9, color="#6b7280")
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(path, dpi=110)
    plt.close(fig)
    return info


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=20261120)
    ap.add_argument("--years", type=float, default=3.0)
    a = ap.parse_args()
    zones = pd.read_csv(OUT / "zones.csv", dtype={"ticker": str})
    with closing(sqlite3.connect(f"file:{SRC}?mode=ro", uri=True)) as con:
        meta = pd.read_sql_query("SELECT ticker, name, status FROM meta", con)
        last = con.execute("SELECT MAX(d) FROM prices").fetchone()[0]
        since = (pd.Timestamp(last) - pd.Timedelta(days=int(365.25 * a.years))).strftime("%Y-%m-%d")
        tick, pool = pick(zones, meta, since, a.seed)
        print(f"후보 {pool}종목 중 무작위 3종목 (시드 {a.seed}): {tick} · 표시 구간 {since} ~ {last}")
        names = meta.set_index("ticker")["name"]
        for t in tick:
            px = pd.read_sql_query("SELECT d, o, h, l, c FROM prices WHERE ticker=? ORDER BY d",
                                   con, params=(t,))
            path = OUT / f"example_{t}.png"
            info = draw(t, names[t], px, zones, since, path)
            print(f"  {names[t]}({t}) {info} -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
