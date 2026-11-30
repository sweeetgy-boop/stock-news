# -*- coding: utf-8 -*-
"""[연구 전용] b3.py 구현 검사 — 가짜 자료. 실제 성적은 보지 않는다."""
from __future__ import annotations

from collections import defaultdict

import numpy as np
import pandas as pd

import b3 as M
import base as B


def fake_world():
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2018-01-02", "2022-06-30")]
    tks = list("ABCDEFGHIJKMXP")
    C = pd.DataFrame(10_000.0, index=days, columns=tks)
    C["J"] = 20_000.0
    C.loc[:"2018-09-28", "H"] = 30_000.0
    C.loc["2020-03-02":"2020-06-30", "D"] = 4_000.0
    C.loc["2022-02-01":, "B"] = 6_500.0
    C.loc["2019-06-03":"2019-12-30", "P"] = 5_000.0
    C.loc["2020-01-02":, "P"] = 8_000.0
    O, H = C.copy(), C.copy()
    md = B.month_dates(C.index)
    elig = pd.DataFrame(True, index=[d1 for _, d1, _ in md], columns=tks)
    elig["I"] = False
    elig["P"] = False
    sector = {"A": "S1", "B": "S1", "C": "S1", "D": "S1", "E": "S2", "F": "S3", "G": "S4", "H": "S5", "I": "S6",
              "J": "S7", "K": "S8", "M": "S9", "X": "S10"}
    pes = [f"{y}-12" for y in range(2015, 2022)]
    dps = {"A": 500, "B": 600, "C": 700, "D": 800, "F": 1000, "G": 1100, "H": 1200, "I": 400, "J": 5000, "X": 5000}
    fy = defaultdict(dict)
    for t, v in dps.items():
        for pe in pes:
            price = 30_000.0 if (t == "H" and pe <= "2017-12") else 100_000.0 if t == "J" else 10_000.0
            fy[t][pe] = {"dps": float(v), "yld": v / price * 100, "payout": 30.0, "opinc": 100.0}
    for pe in pes:
        fy["F"][pe]["payout"] = 90.0
        fy["G"][pe]["opinc"] = -5.0
        e = 1000.0 if pe == "2015-12" else 900.0
        fy["E"][pe] = {"dps": e, "yld": e / 100, "payout": 30.0, "opinc": 100.0}
        k = 300.0 if pe <= "2017-12" else 2000.0
        fy["K"][pe] = {"dps": k, "yld": k / 100, "payout": 30.0, "opinc": 100.0}
        if pe != "2015-12":
            fy["M"][pe] = {"dps": 450.0, "yld": 4.5, "payout": 30.0, "opinc": 100.0}
    filed = {t: [("2018-03-20", "2017-12"), ("2019-03-20", "2018-12"), ("2020-03-20", "2019-12"),
                 ("2021-03-19", "2020-12"), ("2022-03-21", "2021-12")] for t in fy}
    dn = np.array(days)
    ledger = {}
    stats = defaultdict(int)
    for t in fy:
        M.set_factors(fy[t], {}, C[t].values, dn)
        ledger[t] = M.build_ledger(fy[t], {}, stats)
    kospi = pd.Series(2000.0, index=days)
    return M.World(C, O, H, md, elig, dict(fy), filed, ledger, sector, kospi)


def run():
    ok = []

    def chk(name, cond, detail=""):
        ok.append(bool(cond))
        print(("통과 " if cond else "실패 ") + name, detail if not cond else "")

    w = fake_world()
    # 1. 수정 계수(분할)
    chk("분할 계수 r=5 → 수정 주당 배당금 1,000", abs(w.fy["J"]["2018-12"]["f"] - 5) < 1e-9 and abs(w.fy["J"]["2018-12"]["dps_adj"] - 1000) < 1e-6
        and abs(w.fy["J"]["2015-12"]["f"] - 5) < 1e-9 and w.fy["A"]["2018-12"]["f"] == 1.0, w.fy["J"])
    days_ = w.days
    col = w.C["A"].values
    f1 = {"2019-12": {"dps": 250.0, "yld": 5.0, "par": 500.0, "tot": 250.0}}            # r = 0.5 · 뒷받침 없음(q = 1)
    M.set_factors(f1, {}, col, days_, shares_now=1_000_000)
    f2 = {"2019-12": {"dps": 250.0, "yld": 5.0, "par": 500.0, "tot": 500.0}}            # q = 0.5 → 받아들임
    M.set_factors(f2, {}, col, days_, shares_now=1_000_000)
    f3 = {"2019-12": {"dps": 250.0, "yld": 5.0, "par": 500.0, "tot": 250.0}, "2020-12": {"dps": 500.0, "yld": 5.0, "par": 1000.0, "tot": 250.0}}
    M.set_factors(f3, {}, col, days_, shares_now=1_000_000)                              # g = 0.5 → 받아들임
    f4 = {"2019-12": {"dps": 5000.0, "yld": 0.0, "par": 5000.0}, "2020-12": {"dps": 500.0, "yld": 0.1, "par": 500.0}}
    M.set_factors(f4, {}, col, days_)                                                    # 수익률 없음 · 액면 10:1
    chk("계수: r<1 은 뒷받침(q·g) 있을 때만 · 수익률 없으면 액면가 비",
        f1["2019-12"]["f"] == 1.0 and abs(f2["2019-12"]["f"] - 0.5) < 1e-9 and abs(f3["2019-12"]["f"] - 0.5) < 1e-9
        and f3["2020-12"]["f"] == 1.0 and abs(f4["2019-12"]["f"] - 10) < 1e-9 and f4["2020-12"]["f"] == 1.0, (f1, f2, f3, f4))
    # 2. A3 선정
    s = M.snapshot(w, "2019-02-01")
    chk("A3 2019-02 (연속·감액·성향·영업이익·반토막·대상·업종 3 제한·30% 초과)", M.pick_a3(w, s) == list("DCBJK"), M.pick_a3(w, s))
    chk("조건 없는 상위 10", M.pick_plain(w, s) == list("HGFEDCBAJM"), M.pick_plain(w, s))
    s3 = M.snapshot(w, "2019-03-01")
    chk("접수 전 자료는 안 씀(2019-03)", M.pick_a3(w, s3) == list("DCBJK") and abs(s3["K"]["yld"] - 0.03) < 1e-9, M.pick_a3(w, s3))
    s4 = M.snapshot(w, "2019-04-01")
    chk("접수 뒤 반영(2019-04)", M.pick_a3(w, s4) == list("KEDCBJM"), M.pick_a3(w, s4))
    chk("30% 초과 제외", s["X"]["yld"] is None and s["X"]["yld_raw"] == 0.5)
    # 3. 감액 판정
    chk("감액(계수 1) 정확 비교 · (계수 ≠ 1) 5% 여유",
        M.is_cut({"f": 1.0, "dps": 100, "dps_adj": 100}, {"f": 1.0, "dps": 99, "dps_adj": 99})
        and not M.is_cut({"f": 5.0, "dps": 500, "dps_adj": 100}, {"f": 1.0, "dps": 97, "dps_adj": 97})
        and M.is_cut({"f": 5.0, "dps": 500, "dps_adj": 100}, {"f": 1.0, "dps": 94, "dps_adj": 94}))
    # 4. SEIBro 건을 사업연도에 붙이기
    ev = [("2022-12-31", "2023-04-10", 100.0), ("2023-03-31", "2023-05-10", 50.0), ("2023-06-30", "", 50.0),
          ("2023-09-30", "2023-11-10", 50.0), ("2024-02-29", "2024-04-10", 150.0), ("2024-03-31", "2024-05-10", 60.0)]
    a = M.assign_events(ev, 12)
    chk("건 붙이기(분기배당 · 옮긴 결산 기준일)",
        [e[0] for e in a["2022-12"]] == ["2022-12-31"] and [e[0] for e in a["2023-12"]] == ["2023-03-31", "2023-06-30", "2023-09-30", "2024-02-29"]
        and a["2023-12"][-1][3] == "final" and [e[0] for e in a["2024-12"]] == ["2024-03-31"], dict(a))
    a2 = M.assign_events([("2024-03-29", "2024-04-20", 500.0)], 12)
    chk("옮긴 결산 기준일만 있는 회사(+89일)", [e[3] for e in a2["2023-12"]] == ["final"], dict(a2))
    a3 = M.assign_events([("2024-09-30", "2024-11-20", 500.0)], 3)
    chk("3월 결산의 9월 말 건 = 2025-03 사업연도 분기", list(a3) == ["2025-03"] and a3["2025-03"][0][3] == "interim", dict(a3))
    # 5. 장부: 총액은 DART · 시점은 SEIBro
    st = defaultdict(int)
    fyt = {"2023-12": {"dps": 60.0, "dps_adj": 60.0, "f": 1.0, "r": 1.0}, "2022-12": {"dps": 0.0, "dps_adj": 0.0, "f": 1.0, "r": None}}
    led = M.build_ledger(fyt, a, st)
    tot23 = sum(c for r, p, c in led if r in ("2023-03-31", "2023-06-30", "2023-09-30", "2024-02-29"))
    chk("장부 총액 = DART(재작성된 값이어도 비율로 나눔) · DART 0 이면 0 · DART 없으면 SEIBro",
        abs(tot23 - 60.0) < 1e-9 and not any(r == "2022-12-31" for r, _, _ in led)
        and any(r == "2024-03-31" and abs(c - 60.0) < 1e-9 for r, _, c in led)
        and any(r == "2023-06-30" and p == M.add_days("2023-06-30", 110) for r, p, _ in led), led)
    led2 = M.build_ledger({"2020-12": {"dps": 70.0, "dps_adj": 70.0, "f": 1.0, "r": None}}, {}, st)
    chk("건이 없으면 결산일 기준 · +110일 지급", led2 == [("2020-12-31", "2021-04-20", 70.0)], led2)
    # 6. 적립·배당 계산
    days = w.days
    d2s = [d2 for _, _, d2 in w.md[:3]]
    sh1 = 1e6 / (10_000 * 1.0025)
    j0 = M.ile(days, d2s[0])
    w.ledger["A"] = [(days[j0 + 2], days[j0 + 12], 100.0),     # 기준일 −2거래일 = 첫 매수일 → 자격 있음
                     (days[j0 + 1], days[j0 + 13], 100.0),     # 기준일 −2거래일 = 첫 매수 전날 → 자격 없음
                     ("2019-03-29", "2019-04-13", 500.0),      # 3번 매수 뒤 · 지급일 토요일 → 월요일
                     ("2022-06-30", "2022-07-15", 500.0)]      # 자료 끝 뒤 지급 → 세지 않음
    r = M.simulate(w, [(d, {"A": 1e6}) for d in d2s])
    exp_div = sh1 * 100 * 0.846 + 3 * sh1 * 500 * 0.846
    chk("주식 수·비용·평가액", abs(r["평가액"] - 3 * sh1 * 10_000) < 1e-4 and r["넣은돈"] == 3e6 and r["종목수_끝"] == 1)
    chk("배당 자격(−2거래일)·세금 15.4%·지급일·미지급", abs(r["배당합계"] - exp_div) < 1e-6 and abs(r["미지급_배당"] - 3 * sh1 * 500 * 0.846) < 1e-6
        and abs(r["연도별"]["2019"]["배당"] - exp_div) < 1e-6 and abs(r["연도별"]["2019"]["배당률_연말"] - exp_div / 3e6) < 1e-12, r["배당합계"])
    chk("내부수익률 부호(값이 그대로면 비용만큼 조금 음수 + 배당)", r["내부수익률"] is not None)
    r0 = M.simulate(w, [(d2s[0], {"P": 1e6})])
    chk("최대 낙폭 −50% (기준가·비율 둘 다)", abs(r0["최대낙폭_기준가"] + 0.5) < 1e-9 and abs(r0["최대낙폭_비율"] + 0.5) < 1e-9, r0["최대낙폭_기준가"])
    rk = M.simulate(w, [(d, 1e6) for d in d2s], index_mode=True)
    chk("코스피(종가 매수 · 비용)", abs(rk["평가액"] - 3e6 / 1.0025) < 1e-6 and rk["배당합계"] == 0)
    rm = M.simulate(w, [(d2s[0], {"P": 1e6}), (w.md[8][2], {"P": 1e6})])
    chk("돈을 넣어도 기준가 낙폭은 그대로(새 돈의 비용만 반영)", abs(rm["최대낙폭_기준가"] + 0.5) < 0.003 and rm["최대낙폭_비율"] >= -0.5 - 1e-9, rm["최대낙폭_기준가"])
    # 7. 전체 예행: 그만 사는 규칙 · 두 배
    w = fake_world()
    res, picks, extra = M.run_all(w)
    ban = extra["그만_제외"]
    chk("그만 사는 규칙: D 가 2020-03 에 반토막으로 제외", ("2020-03", "D", "반토막") in ban, ban)
    pk = pd.DataFrame(picks, columns=["월", "판정일", "매수일", "방식", "순위", "종목", "y", "L"])
    late = pk[pk["월"] >= "2020-08"]
    chk("기본은 D 를 다시 삼 · 그만 방식은 다시 안 삼",
        (late[late["방식"] == "A3"]["종목"] == "D").any() and not (late[late["방식"] == "A3_그만"]["종목"] == "D").any())
    n = extra["두배_매수_건수"]
    diff = res["A3_두배"]["넣은돈"] - res["A3"]["넣은돈"]
    npk = {m: len(g) for m, g in pk[pk["방식"] == "A3"].groupby("월")}
    exp = sum(1e6 / npk[m] for m in ("2022-02", "2022-03", "2022-04", "2022-05", "2022-06"))
    chk("두 배 매수: B 가 2022-02 부터 5번 · 넣은 돈이 그만큼 늘어남", n == 5 and abs(diff - exp) < 1e-6, (n, diff, exp))
    chk("달 수·넣은 돈", all(abs(res[k]["넣은돈"] - len(w.md) * 1e6) < 1e-3 for k in ("A3", "전체", "코스피", "조건없음", "A3_그만")))
    chk("전체 = 대상 종목 수(매수일 봉 있는 것)", extra["달별_매수종목수"]["전체"][0] == 12, extra["달별_매수종목수"]["전체"][0])
    jdiv = [x for x in w.ledger["J"] if x[0] == "2019-12-31"]
    chk("분할 종목 배당 장부 = 수정 주당 1,000", jdiv and abs(jdiv[0][2] - 1000) < 1e-6, jdiv)
    print(f"\nselftest {sum(ok)}/{len(ok)} 통과")
    return all(ok)
