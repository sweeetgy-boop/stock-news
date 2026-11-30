# -*- coding: utf-8 -*-
"""[연구 전용] 앞 기간(예열 구간) 재현 확인 — 측정 창 앞의 2019-04 ~ 2021-11 에서
같은 규칙·같은 측정을 다시 본다. 이 기간은 그때 상장폐지된 종목이 데이터에
없어(2021-11 이후 폐지분만 받음) 생존 편향이 있다. 참고용이다."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze as A  # noqa: E402
import zones as Z  # noqa: E402

START, END = "2019-04-01", A.WINDOW_START


def main() -> int:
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
    zs, _ = A.build_events(px, tick, cal, selfcheck=0)
    w0 = next(i for i, d in enumerate(cal) if d >= START)
    w1 = next(i for i, d in enumerate(cal) if d >= END)
    ev = A.events_frame(zs, tick, cal, lab, RV, FLAG, BV, w0)
    ev = ev[ev["t"] < w1]
    rng = np.random.default_rng(A.SEED)
    rows = [r for r in A.tables(ev, f"앞 기간 {cal[w0]} ~ {cal[w1 - 1]}", rng)
            if r["regime"] == "전체"]
    pd.DataFrame(rows).to_csv(A.OUT / "holdout_stats.csv", index=False)
    print(f"앞 기간 {cal[w0]} ~ {cal[w1 - 1]} ({w1 - w0}거래일) · 사건 {len(ev):,}건")
    for r in rows:
        print(f"{r['base']} {r['type']} {r['h']:>2} {r['count']:<6} n={r['n']:>6} | 평균 {r['mean']:+6.2f} "
              f"가운데 {r['median']:+6.2f} 오른 {r['up']:4.1f}% | 전종목 {r['b_mean']:+6.2f} | 차이 "
              f"{r['diff']:+6.2f} [{r['ci_lo']:+.2f},{r['ci_hi']:+.2f}] | 추천:{'O' if r['rec'] == '해당' else '-'} "
              f"경고:{'O' if r['warn'] == '해당' else '-'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
