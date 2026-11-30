# -*- coding: utf-8 -*-
"""[연구 전용] 규칙의 성질 진단 — 규칙은 바꾸지 않고 결과를 쪼개 본다.

  ① 진입이 기준 캔들 뒤 며칠 만에 일어났는가(간격)별 성적
  ② 구간 폭 · 구간 나이 분포
  ③ 종목·날짜 중 '살아 있는 구간 안에 종가가 있는' 비율(지표의 흔함)
  ④ 연구 데이터로 다시 계산한 국면과 운영 DB 국면의 일치율(겹치는 기간)
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze as A  # noqa: E402

OUT = A.OUT


def main(prod_regime_csv: str | None = None) -> int:
    ev = pd.read_csv(OUT / "events.csv", dtype={"ticker": str})
    zs = pd.read_csv(OUT / "zones.csv", dtype={"ticker": str})
    rng = np.random.default_rng(A.SEED)
    print("① 진입 간격(알게 된 날 → 진입일, 거래일)별 — 전부 세기 · 기본 변형")
    bins = [(1, 1, "다음 날"), (2, 5, "2~5일"), (6, 20, "6~20일"), (21, 60, "21~60일"),
            (61, 250, "61~250일"), (251, 10 ** 6, "251일+")]
    rows = []
    for base, bl in (("W", "주봉"), ("M", "월봉")):
        e = ev[(ev["base"] == base) & (ev["type"] == "entry")]
        for lo, hi, name in bins:
            sub = e[(e["since_known"] >= lo) & (e["since_known"] <= hi)]
            for h in A.HORIZONS:
                r = A.stat_row(sub, h, rng)
                if not r.get("n"):
                    continue
                rec, warn = A.verdict(r)
                rows.append({"기준": bl, "간격": name, "h": h, **r, "추천": rec, "경고": warn})
                print(f"  {bl} {name:<8} {h:>2}일 n={r['n']:>6} ({100 * len(sub) / len(e):4.1f}%) | "
                      f"평균 {r['mean']:+6.2f} 가운데 {r['median']:+6.2f} 오른 {r['up']:4.1f}% | "
                      f"전종목 {r['b_mean']:+6.2f} | 차이 {r['diff']:+6.2f} "
                      f"[{r['ci_lo']:+.2f},{r['ci_hi']:+.2f}] | 추천:{'O' if rec == '해당' else '-'} "
                      f"경고:{'O' if warn == '해당' else '-'}")
    pd.DataFrame(rows).to_csv(OUT / "diag_entry_gap.csv", index=False)

    print("\n② 구간 폭(상단÷하단−1) · 진입 시 구간 나이")
    w0 = A.WINDOW_START
    for base, bl in (("W", "주봉"), ("M", "월봉")):
        z = zs[(zs["base"] == base) & (zs["known_d"] >= w0)]
        width = (z["hi"] / z["lo"] - 1) * 100
        q = np.percentile(width, [10, 25, 50, 75, 90])
        print(f"  {bl} 구간 {len(z):,}개 · 폭 10/25/50/75/90% 분위 = "
              + " / ".join(f"{x:.0f}%" for x in q)
              + f" · 폭 50% 넘는 구간 {100 * (width > 50).mean():.1f}%"
              + f" · 몸통 배수 가운데 {z['body_ratio'].replace(np.inf, np.nan).median():.1f}배")

    print("\n③ 흔함 — 측정 창의 종목·날짜 중 살아 있는 구간이 있는 비율 / 종가가 그 안에 있는 비율")
    px, meta, kospi, cal = A.load()
    px, tick, O, C = A.matrices(px, cal)
    T, N = C.shape
    i0 = next(i for i, d in enumerate(cal) if d >= w0)
    col = {t: j for j, t in enumerate(tick)}
    pos = {d: i for i, d in enumerate(cal)}
    for base, bl in (("W", "주봉"), ("M", "월봉")):
        alive = np.zeros((T, N), dtype=np.int16)
        inside = np.zeros((T, N), dtype=bool)
        for z in zs[zs["base"] == base].itertuples():
            a = pos[z.known_d] + 1
            b = pos[z.exit_d] if isinstance(z.exit_d, str) else T      # 이탈일 전날까지 살아 있음
            if b <= a:
                continue
            j = col[z.ticker]
            alive[a:b, j] += 1
            c = C[a:b, j]
            inside[a:b, j] |= (c >= z.lo) & (c < z.hi)
        traded = ~np.isnan(C[i0:])
        al = alive[i0:][traded]
        print(f"  {bl}: 살아 있는 구간 1개 이상 {100 * (al > 0).mean():.1f}% · 평균 {al.mean():.2f}개 "
              f"(최대 {al.max()}) · 종가가 구간 안 {100 * inside[i0:][traded].mean():.1f}%")

    if prod_regime_csv and Path(prod_regime_csv).exists():
        print("\n④ 국면 대조 (연구 재계산 vs 운영 DB market_regime)")
        mine = pd.read_csv(OUT / "regime_daily.csv")
        prod = pd.read_csv(prod_regime_csv)
        m = mine.merge(prod, on="d", suffixes=("_r", "_p"))
        both = m[m["label_p"].notna() & m["label_r"].notna()]
        print(f"  겹치는 날 {len(m)} · 양쪽 확정 {len(both)} · 확정 국면 일치 "
              f"{100 * (both['label_r'] == both['label_p']).mean():.1f}% · "
              f"그날 조건(raw) 일치 {100 * (m['raw_r'] == m['raw_p']).mean():.1f}% · "
              f"MA60 위 비율 차이 평균 {(m['above_pct_r'] - m['above_pct_p']).abs().mean():.2f}%p")
        print("  운영 DB 는 2024-12-04 부터라 그 전 60봉이 없는 초기 구간이 다르다:",
              pd.crosstab(both["label_p"], both["label_r"]).to_dict())
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
