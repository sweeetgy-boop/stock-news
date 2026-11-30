# -*- coding: utf-8 -*-
"""[연구 전용] stats.csv · summary.json → tables.md (보고용 표)."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

OUT = Path(__file__).resolve().parents[2] / "data" / "research" / "support_zone"
HEAD = ("| 기준 | 사건 | 보유 | 세는 법 | 국면 | 표본(사건일) | 사건 평균 | 가운데 | 오른 비율 | "
        "전 종목 평균 | 가운데 | 오른 비율 | 차이(%p) | 95% 구간 | 추천 기준 | 하락 경고 기준 |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")


def line(r) -> str:
    if not r.n or r.n != r.n:
        return f"| {r.base} | {r.type} | {r.h}일 | {r['count']} | {r.regime} | 0 | - | - | - | - | - | - | - | - | - | - |"
    return (f"| {r.base} | {r.type} | {r.h}일 | {r['count']} | {r.regime} | {int(r.n):,} ({int(r.days)}) | "
            f"{r['mean']:+.2f}% | {r['median']:+.2f}% | {r.up:.1f}% | {r.b_mean:+.2f}% | "
            f"{r.b_median:+.2f}% | {r.b_up:.1f}% | {r['diff']:+.2f} | "
            f"{r.ci_lo:+.2f} ~ {r.ci_hi:+.2f} | {r.rec} | {r.warn} |")


def table(df: pd.DataFrame) -> str:
    return HEAD + "\n" + "\n".join(line(r) for _, r in df.iterrows())


def main() -> int:
    s = pd.read_csv(OUT / "stats.csv")
    sm = json.loads((OUT / "summary.json").read_text(encoding="utf-8"))
    sets = list(dict.fromkeys(s["set"]))
    prim = sets[0]
    md = ["# 지지 구간 — 측정 표 (연구용 · 자동 생성)", "",
          f"데이터 {sm['data']['tickers']}종목(상장 {sm['data']['listed']} · 상장폐지 "
          f"{sm['data']['delisted']}) · {sm['data']['cal_first']} ~ {sm['data']['cal_last']} · "
          f"측정 창 {sm['data']['window_first']} ~ ({sm['data']['window_days']}거래일)", ""]
    a = s[s["set"] == prim]
    md += [f"## 1. {prim} · 국면 전체", "", table(a[a["regime"] == "전체"]), ""]
    md += ["## 2. 국면별", "", table(a[(a["regime"] != "전체") & (a["n"] > 0)]), ""]
    for name in sets[1:]:
        b = s[(s["set"] == name) & (s["regime"] == "전체")]
        md += [f"## 민감도 — {name} · 국면 전체", "", table(b), ""]
    (OUT / "tables.md").write_text("\n".join(md), encoding="utf-8")
    print("저장", OUT / "tables.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
