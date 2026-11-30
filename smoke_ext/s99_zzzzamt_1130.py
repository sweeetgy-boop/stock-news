# -*- coding: utf-8 -*-
"""2026-11-30: 거래대금 입력 수리 — 유동성 필터·섹터 거래대금 행렬(빈 날은 종가×거래량) ·
KRX 확정값으로 빈 칸 채움(amt_fill · amt-backfill) · 스캔 점검 알림 · "추천 없음(수집 장애)".
채점·점수는 건드리지 않는다. 일부러 그 상황을 만들어 알림이 나가는지 본다(발송은 가짜).
"""
from __future__ import annotations

import contextlib
import io
import json
import logging
import sqlite3
import types
from contextlib import closing
from datetime import date, timedelta

S = "11-30 거래대금 수리·스캔 점검"


def _cal(n: int, start: str = "2026-03-02") -> list[str]:
    out, cur = [], date.fromisoformat(start)
    while len(out) < n:
        if cur.weekday() < 5:
            out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def run(check, near, tmp):
    import pandas as pd

    import run_screen as RS
    from stocknews import amt_fill as AF
    from stocknews import config as C
    from stocknews import paper_render as R
    from stocknews import scan_health as SH
    from stocknews import sector_metrics as SM
    from stocknews import universe as U
    from stocknews.joblock import MODE_TIMEOUTS
    from stocknews.store import Store

    N = 130
    cal = _cal(N)
    # 종목마다 종가 1만원. 거래량으로 종가×거래량을 정한다(6만주 = 6억, 1만주 = 1억).
    #   A  거래대금 전부 빔 · 6억                          → 통과 (예전에도 통과)
    #   B  거래대금이 창 밖 하루(60봉 전)에만 있음 · 6억    → 통과 (예전: 탈락 — 10-28·11-26 의 고장)
    #   C  최근 20봉 거래대금 저장값 1억 · 종가×거래량 6억  → 탈락 (저장값 우선)
    #   D  최근 20봉 중 하루만 저장값 100억 · 나머지 1억    → 통과 ((100+19)/20 = 5.95억)
    #   E  최근 20봉 중 하루만 저장값 50억 · 나머지 1억     → 탈락 (3.45억 · 예전: 그 하루로 통과)
    spec = {"900001": (6e4, {}), "900002": (6e4, {N - 60: 9e9}),
            "900003": (6e4, {i: 1e8 for i in range(N - 20, N)}),
            "900004": (1e4, {N - 5: 100e8}), "900005": (1e4, {N - 5: 50e8})}

    def build(name):
        st = Store(tmp / name)
        rows = []
        for t, (vol, amts) in spec.items():
            for i, d in enumerate(cal):
                rows.append((t, d, 10000.0, 10100.0, 9900.0, 10000.0, vol, amts.get(i)))
        with closing(sqlite3.connect(st.path)) as con:
            con.executemany("INSERT INTO prices(ticker,d,o,h,l,c,v,amt) VALUES(?,?,?,?,?,?,?,?)", rows)
            con.executemany("INSERT INTO tickers(ticker,name,market,sector,active) VALUES(?,?,?,?,1)",
                            [(t, f"종목{t[-1]}", "KOSPI", "업종") for t in spec])
            con.commit()
        return st

    st = build("amt.db")
    names = {t: f"종목{t[-1]}" for t in spec}

    def q(store, sql, args=()):
        with closing(sqlite3.connect(store.path)) as con:
            return con.execute(sql, args).fetchall()

    def old_filter(store, tickers, min_amt=5e8, min_bars=120):
        """고치기 전 로직(값이 하나라도 있으면 저장값만 쓴다) — 고장을 재현해 대조한다."""
        keep = {}
        for code, name in tickers.items():
            df = store.load_ohlcv(code, days=max(min_bars, 40))
            if df is None or len(df) < min_bars:
                continue
            if "거래대금" in df.columns and df["거래대금"].notna().any():
                amt = df["거래대금"].tail(20).mean()
            else:
                amt = (df["종가"] * df["거래량"]).tail(20).mean()
            if pd.notna(amt) and amt >= min_amt:
                keep[code] = name
        return keep

    def liquidity():
        assert set(old_filter(st, names)) == {"900001", "900004", "900005"}      # 고장 재현
        assert set(U.liquidity_filter(st, names)) == {"900001", "900002", "900004"}
        df = st.load_ohlcv("900004", days=120)
        tv = U.trading_value(df)
        assert tv.iloc[-5] == 100e8 and tv.iloc[-6] == 1e8 and len(tv) == 120      # 저장값 우선
        near(float(tv.tail(20).mean()), (100e8 + 19 * 1e8) / 20, 1.0)
        assert "거래대금" not in st.load_ohlcv("900001").columns                    # 전부 비면 컬럼 없음
        near(float(U.trading_value(st.load_ohlcv("900001")).tail(20).mean()), 6e8, 1.0)
        # 표시용 평균도 같은 함수를 쓴다
        near(U.avg_trading_value(st, "900005", days=20), (50e8 + 19 * 1e8) / 20, 1.0)
        near(U.avg_trading_value(st, "900002", days=20), 6e8, 1.0)
        # until: 그 날짜까지만 본다 — 저장값(100억)이 든 날 이전이면 D 는 1억이라 탈락
        early = U.liquidity_filter(st, names, min_bars=100, until=cal[N - 10])
        assert set(early) == {"900001", "900002"}, early
        assert set(U.liquidity_filter(st, names, until=cal[-1])) == {"900001", "900002", "900004"}
        # 거래대금이 하나도 없는 DB 에서는 예전과 결과가 같다(09-04 이전과 같은 상태)
        st0 = build("amt0.db")
        with closing(sqlite3.connect(st0.path)) as con:
            con.execute("UPDATE prices SET amt=NULL")
            con.commit()
        assert U.liquidity_filter(st0, names) == old_filter(st0, names) \
            == {t: names[t] for t in ("900001", "900002", "900003")}
        # 채점 코드는 건드리지 않았다 — 거래대금을 읽는 채점 함수는 그대로다
        import inspect
        from stocknews import cost_basis as CB
        src = inspect.getsource(CB.vwap_series)
        assert "v.notna().sum() >= max(10, int(len(ohlcv) * 0.5))" in src
        assert "trading_value" not in inspect.getsource(CB)
    check(S, "유동성 필터: 빈 날은 종가×거래량 · 저장값 우선 · 창에 저장값이 없어도 무너지지 않음", liquidity)

    def sector_turnover():
        m, src = SM.turnover_matrix(st, 40)
        assert src == "amt+close*volume", src
        d_amt = pd.Timestamp(cal[N - 5])
        assert m.at[d_amt, "900004"] == 100e8                     # 저장값
        assert m.at[pd.Timestamp(cal[N - 6]), "900004"] == 1e8     # 빈 칸 → 종가×거래량
        assert m.at[d_amt, "900001"] == 6e8 and not m.tail(30).isna().any().any()
        st0 = build("amt0s.db")
        with closing(sqlite3.connect(st0.path)) as con:
            con.execute("UPDATE prices SET amt=NULL")
            con.commit()
        m0, src0 = SM.turnover_matrix(st0, 40)
        assert src0 == "close*volume" and m0.at[d_amt, "900004"] == 1e8
        full = build("amt_full.db")
        with closing(sqlite3.connect(full.path)) as con:
            con.execute("UPDATE prices SET amt=7e8")
            con.commit()
        m1, src1 = SM.turnover_matrix(full, 40)
        assert src1 == "amt" and float(m1.iloc[-1].min()) == 7e8
    check(S, "섹터 거래대금 행렬: 칸 단위로 채움 · 출처 표시", sector_turnover)

    def fill():
        s2 = build("fill.db")
        d = cal[-1]
        before = q(s2, "SELECT ticker,o,h,l,c,v,source,is_final FROM prices WHERE d=? ORDER BY ticker", (d,))
        n0 = q(s2, "SELECT COUNT(*) FROM prices")[0][0]
        assert AF.coverage(s2, d) == (1, 5)                        # C 만 저장값(1억)
        krx = pd.DataFrame({"거래대금": [6.1e8, 6.2e8, 9.9e9, 0.0, float("nan")]},
                           index=["900001", "900002", "900003", "900004", "900005"])
        logging.disable(logging.CRITICAL)
        try:
            rep = AF.fill_day(s2, d, krx)
            again = AF.fill_day(s2, d, krx)                                   # 다시 돌려도 안전
            none = AF.fill_day(s2, d, None)
            ymd = AF.fill_day(s2, d.replace("-", ""), krx)
        finally:
            logging.disable(logging.NOTSET)
        assert (rep["filled"], rep["already"], rep["no_value"], rep["total"]) == (2, 1, 2, 5), rep
        got = dict(q(s2, "SELECT ticker, amt FROM prices WHERE d=?", (d,)))
        assert got == {"900001": 6.1e8, "900002": 6.2e8, "900003": 1e8,      # 저장값은 그대로
                       "900004": None, "900005": None}, got                    # 0·빈 값은 안 채움
        assert q(s2, "SELECT ticker,o,h,l,c,v,source,is_final FROM prices WHERE d=? ORDER BY ticker",
                 (d,)) == before                                              # 다른 컬럼 불변
        assert q(s2, "SELECT COUNT(*) FROM prices")[0][0] == n0
        assert q(s2, "SELECT d,source,rows,total FROM amt_fill_log") == [(d, "krx_api", 2, 5)]
        assert again["filled"] == 0 and again["already"] == 3
        assert q(s2, "SELECT rows FROM amt_fill_log")[0][0] == 2
        assert none["filled"] == 0 and ymd["d"] == d                          # YYYYMMDD 도 받는다
        assert AF.prev_trading_day(s2, d) == cal[-2] and AF.prev_trading_day(s2, cal[0]) is None
        # 근사값(종가×거래량)은 저장하지 않는다
        import inspect
        assert "종가" not in inspect.getsource(AF.fill_day)
        # reconcile 단계가 채운다(중단돼도) — 시세 보정 뒤에
        src = inspect.getsource(RS.mode_reconcile)
        assert src.count("_fill_amt(store, iso, krx)") == 2
        assert src.index("reconcile_day(") < src.index("_fill_amt(store, iso, krx)")
    check(S, "거래대금 채움: 빈 칸만 · 저장값·다른 컬럼 불변 · 기록 · 다시 돌려도 안전", fill)

    def backfill_mode():
        assert "amt-backfill" in RS.MODES and "amt-backfill" in RS._WRITE_MODES
        assert "amt-backfill" in MODE_TIMEOUTS
        s3 = build("bf.db")
        with closing(sqlite3.connect(s3.path)) as con:
            con.execute("UPDATE prices SET amt=NULL WHERE ticker<>'900003'")
            con.commit()
        recos0 = q(s3, "SELECT COUNT(*) FROM recos")[0][0]
        empty = tmp / "empty.env"
        empty.write_text("", encoding="utf-8")
        calls = []
        status = {"mode": "ok"}

        def fake_krx(bas_dd, key=None, timeout=30.0, report=None):
            calls.append(bas_dd)
            if status["mode"] == "nokey":
                report["status"] = "NOKEY"
                return None
            if status["mode"] == "fail" and bas_dd == cal[-2].replace("-", ""):
                report["status"] = "ERROR"
                return None
            return pd.DataFrame({"거래대금": [6e8, 6e8, 6e8, 1e8, 1e8]},
                                index=["900001", "900002", "900003", "900004", "900005"])

        def call(*argv):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                rc = RS.main(["--db", str(s3.path), "--json", "--env-file", str(empty),
                              "--mode", "amt-backfill", *argv])
            lines = [x for x in out.getvalue().splitlines() if x.startswith("{")]
            return rc, (json.loads(lines[-1]) if lines else {})
        saved = RS.krx_daily_prices
        RS.krx_daily_prices = fake_krx
        logging.disable(logging.CRITICAL)
        try:
            rc, js = call()
            assert rc == 64 and js.get("reason") == "no_start", (rc, js)
            status["mode"] = "nokey"
            rc, js = call("--amt-start", cal[-3])
            assert rc == 4 and js.get("reason") == "no_api_key", (rc, js)
            assert q(s3, "SELECT COUNT(*) FROM prices WHERE amt IS NOT NULL AND ticker<>'900003'")[0][0] == 0
            status["mode"] = "fail"
            calls.clear()
            rc, js = call("--amt-start", cal[-3])
            assert rc == 2 and js["days"] == 3 and js["filled"] == 8, (rc, js)       # 2일 × 4종목
            assert js["failed"] == [{"d": cal[-2], "status": "error"}]
            assert AF.coverage(s3, cal[-2]) == (1, 5) and AF.coverage(s3, cal[-1]) == (5, 5)
            status["mode"] = "ok"
            calls.clear()
            rc, js = call("--amt-start", cal[-3], "--amt-end", cal[-1])
            assert rc == 0 and js["filled"] == 4 and calls == [cal[-2].replace("-", "")], (rc, js, calls)
            assert q(s3, "SELECT COUNT(*) FROM recos")[0][0] == recos0               # recos 는 안 건드린다
            assert q(s3, "SELECT amt FROM prices WHERE ticker='900003' AND d=?", (cal[-1],))[0][0] == 1e8
        finally:
            RS.krx_daily_prices = saved
            logging.disable(logging.NOTSET)
    check(S, "amt-backfill 모드: 종료 코드 0/2/4/64 · 채워진 날은 다시 묻지 않음 · recos 불변", backfill_mode)

    def health():
        assert (C.HEALTH_POOL_MIN_RATIO, C.HEALTH_AMT_MIN_RATIO) == (0.5, 0.5)
        s4 = build("health.db")
        d0, d1, d2, d3 = cal[-4], cal[-3], cal[-2], cal[-1]
        with closing(sqlite3.connect(s4.path)) as con:
            con.execute("UPDATE prices SET amt=5e8 WHERE d<=?", (d1,))               # d1 까지 채워짐
            con.execute("UPDATE prices SET amt=NULL WHERE d>=?", (d2,))
            con.execute("UPDATE prices SET amt=5e8 WHERE d=? AND ticker IN ('900001','900002')", (d2,))
            con.commit()
        # 기준이 없는 첫날: 배치 이력(runs)에서 전날 스캔 수를 찾는다
        from datetime import datetime
        s4.log_run("daily", datetime(2026, 9, 1, 22, 0), 979, 0, note=f"rc=0 trade_date={d0}")
        s4.log_run("daily", datetime(2026, 9, 2, 21, 30), 1, 0,                    # 발송 전용 회차는 무시
                   note=f"rc=0 trade_date={d0}")
        assert SH.previous_pool(s4, d1) == (d0, 979)
        ok = SH.check(s4, d1, 1000, 10)
        assert ok["alerts"] == [] and ok["prev_pool"] == [d0, 979] and ok["amt_d"] == d0, ok
        assert SH.previous_pool(s4, d2) == (d1, 1000)                               # 이제 scan_health 가 기준
        # ① 전날의 절반 미만  ② 추천 0건  ③ 전 거래일 거래대금 절반 미만
        r1 = SH.check(s4, d2, 499, 10)
        assert r1["alerts"] == [f"유동성 필터 통과 499종목 — 전날({d1[5:]}) 1,000종목의 절반 미만"], r1
        assert SH.check(s4, d2, 500, 10)["alerts"] == []                            # 정확히 절반은 아님
        r2 = SH.check(s4, d2, 800, 0)
        assert r2["alerts"] == ["추천 0건"], r2
        r3 = SH.check(s4, d3, 800, 10)                                              # 전 거래일 d2: 2/5
        assert r3["alerts"] == [f"거래대금 채움 {d2[5:]} 2/5종목 — 절반 미만"], r3
        all3 = SH.check(s4, d3, 53, 0)                                              # 11-26 과 같은 밤
        assert len(all3["alerts"]) == 3
        assert SH.message(d3, all3["alerts"]) == (
            f"⚠ 스캔 점검 (기준일 {d3[5:]}) — 유동성 필터 통과 53종목 — 전날({d2[5:]}) 800종목의 "
            f"절반 미만 / 추천 0건 / 거래대금 채움 {d2[5:]} 2/5종목 — 절반 미만")
        row = q(s4, "SELECT pool,recos,amt_d,amt_have,amt_total,alerts FROM scan_health WHERE d=?", (d3,))
        assert row[0][:5] == (53, 0, d2, 2, 5) and row[0][5].count(" / ") == 2
        # 발송 경로: 해당하면 관리자 채팅에만 한 줄 · 정상이면 조용 · 점검이 죽어도 daily 는 계속
        admin, sent = [], []
        o_admin, o_emit = RS._emit_admin, RS._emit
        RS._emit_admin = lambda text, dry: (admin.append((text, dry)), True)[1]
        RS._emit = lambda text, dry: (sent.append(text), True)[1]
        args = types.SimpleNamespace(dry_run=True)
        logging.disable(logging.CRITICAL)
        try:
            RS.SUMMARY.clear()
            RS._scan_health(s4, args, d3, 53, 0)
            assert len(admin) == 1 and admin[0][0].startswith("⚠ 스캔 점검 (기준일 ") and admin[0][1] is True
            assert not sent and len(RS.SUMMARY["scan_health"]["alerts"]) == 3
            admin.clear()
            RS._scan_health(s4, args, d1, 1000, 10)
            assert admin == [] and RS.SUMMARY["scan_health"]["alerts"] == []
            RS._scan_health(s4, args, None, 0, 0)                                    # 기준일 없음 → 아무것도 안 함
            saved = SH.check
            SH.check = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("일부러"))
            try:
                RS._scan_health(s4, args, d3, 53, 0)                                 # 예외가 새지 않는다
            finally:
                SH.check = saved
            assert admin == [] and "error" in RS.SUMMARY["scan_health"]
        finally:
            RS._emit_admin, RS._emit = o_admin, o_emit
            RS.SUMMARY.clear()
            logging.disable(logging.NOTSET)
        import inspect
        src = inspect.getsource(RS.mode_daily)
        assert '_scan_health(store, args, res["trade_date"], len(tickers), len(res["picks"]))' in src
        assert "_scan_health(store, args, trade_date, 0, 0)" in src                 # 필터가 전부 떨어뜨린 밤
    check(S, "스캔 점검: 절반 미만 · 추천 0건 · 거래대금 절반 미만 → 관리자 한 줄(일부러 만든 상황)", health)

    def outage():
        assert C.RECO_OUTAGE_DAYS == {"2026-10-28": "수집 장애", "2026-11-26": "수집 장애",
                                      "2026-11-27": "수집 장애"}
        assert R.outage_line("2026-11-23", "2026-11-27") == "• 11-26·27 추천 없음(수집 장애)"
        assert R.outage_line("2026-11-27", "2026-11-27") == "• 11-27 추천 없음(수집 장애)"
        assert R.outage_line("2026-11-30", "2026-12-04") is None
        assert R.outage_line("2026-10-26", "2026-10-30") == "• 10-28 추천 없음(수집 장애)"
        assert R.outage_line("0000-00-00", "2026-12-04") == "• 10-28·11-26·27 추천 없음(수집 장애)"
        assert R.outage_line("0000-00-00", "2026-11-26") == "• 10-28·11-26 추천 없음(수집 장애)"
        saved = dict(C.RECO_OUTAGE_DAYS)
        try:
            C.RECO_OUTAGE_DAYS = {"2026-11-27": "수집 장애", "2026-12-01": "수집 장애",
                                  "2026-12-02": "휴장 오판"}
            assert R.outage_line("2026-11-23", "2026-12-04") == (
                "• 11-27·12-01 추천 없음(수집 장애) / 12-02 추천 없음(휴장 오판)")
            C.RECO_OUTAGE_DAYS = {}
            assert R.outage_line("2026-11-23", "2026-12-04") is None
        finally:
            C.RECO_OUTAGE_DAYS = saved
        import inspect
        sc = inspect.getsource(R.sunday_scorecard)
        assert "outage_line(" in sc and "timedelta" in sc                # ① 이번 주 + 지난주
        wk = inspect.getsource(RS.mode_weekly)
        assert '_pr2.outage_line("0000-00-00", td)' in wk                # 주간 파일: 전체 기간
        assert "recos" not in inspect.getsource(R.outage_line).replace("recos 는", "")   # recos 를 안 건드린다
    check(S, "추천 없음 표시: 10-28 · 11-26·27 (수집 장애) · recos 소급 없음", outage)

    def fix_split():
        assert (C.FILTER_FIX_DATE, C.FILTER_FIX_LAST_PRE, C.FILTER_FIX_MIN_N) == (
            "2026-11-30", "2026-11-25", 20)
        # 기록: 기준일 11-30 부터 "post_fix"
        assert SH.era_of("2026-11-27") == "pre_fix" and SH.era_of("2026-11-30") == "post_fix" \
            and SH.era_of("2026-12-01") == "post_fix"
        s5 = build("era.db")
        with closing(sqlite3.connect(s5.path)) as con:
            con.execute("INSERT INTO prices(ticker,d,o,h,l,c,v,amt) VALUES('900001','2026-11-27',1,1,1,1,1,1)")
            con.execute("INSERT INTO prices(ticker,d,o,h,l,c,v,amt) VALUES('900001','2026-11-30',1,1,1,1,1,1)")
            con.commit()
        a = SH.check(s5, "2026-11-27", 1000, 10)
        b = SH.check(s5, "2026-11-30", 1000, 10)
        assert a["era"] == "pre_fix" and b["era"] == "post_fix"
        assert q(s5, "SELECT d, era FROM scan_health ORDER BY d") == [
            ("2026-11-27", "pre_fix"), ("2026-11-30", "post_fix")]
        # 어제 만든 표(era 컬럼 없음)에도 컬럼이 붙는다 — 운영 DB 가 그 상태다
        old = tmp / "era_old.db"
        with closing(sqlite3.connect(old)) as con:
            con.execute("CREATE TABLE scan_health (d TEXT PRIMARY KEY, pool INTEGER, recos INTEGER, "
                        "amt_d TEXT, amt_have INTEGER, amt_total INTEGER, alerts TEXT, created TEXT)")
            con.execute("INSERT INTO scan_health(d,pool,recos) VALUES('2026-11-27',52,0)")
            con.commit()
        so = Store(old)
        cols = [r[1] for r in q(so, "PRAGMA table_info(scan_health)")]
        assert "era" in cols and q(so, "SELECT d,pool,era FROM scan_health") == [("2026-11-27", 52, None)]

        def frame(pre, post):
            rows = [{"signal_d": "2026-11-20", "net": 2.0 if i % 3 else -1.0, "ex_idx": 1.0}
                    for i in range(pre)]
            rows += [{"signal_d": "2026-11-30" if i % 2 else "2026-12-01", "net": 3.0 if i % 4 else -2.0,
                      "ex_idx": 0.5} for i in range(post)]
            return pd.DataFrame(rows, columns=["signal_d", "net", "ex_idx"])
        note = "• 11-30 유동성 필터 수리 — 이전 추천과 후보군이 다름"
        out = "• 10-28·11-26·27 추천 없음(수집 장애)"
        # 기준 거래일이 수리 전 마지막 추천일보다 앞 → 나눌 것이 없다(예전 성적표 그대로)
        assert R.fix_split_lines(frame(30, 0), "2026-11-24") == []
        l0 = R.fix_split_lines(frame(30, 0), "2026-11-27")
        assert l0 == [note, "• 수리 전(~11-25) 만기 30건 · 지수 대비 평균 +1.00%p · 승률 67%",
                      "• 수리 후(11-30~) 표본 부족(n=0)", out], l0
        l1 = R.fix_split_lines(frame(30, 19), "2026-12-30")              # 19건 → 표본 부족
        assert l1[2] == "• 수리 후(11-30~) 표본 부족(n=19)" and l1[1] == l0[1]
        l2 = R.fix_split_lines(frame(30, 20), "2026-12-30")              # 20건부터 숫자
        assert l2[2] == "• 수리 후(11-30~) 만기 20건 · 지수 대비 평균 +0.50%p · 승률 75%", l2[2]
        assert l2[0] == note and l2[3] == out and len(l2) == 4
        l3 = R.fix_split_lines(None, "2026-11-27")
        assert l3 == [note, "• 수리 전(~11-25) 없음", "• 수리 후(11-30~) 표본 부족(n=0)", out]
        assert "매수" not in "\n".join(l2) and "매도" not in "\n".join(l2)
        # 신호일이 수리일인 건은 수리 후로 센다(경계)
        edge = pd.DataFrame({"signal_d": ["2026-11-25", "2026-11-30"], "net": [1.0, 1.0],
                             "ex_idx": [1.0, 1.0]})
        le = R.fix_split_lines(edge, "2026-12-30")
        assert le[1].startswith("• 수리 전(~11-25) 만기 1건") and le[2] == "• 수리 후(11-30~) 표본 부족(n=1)"
        import inspect
        sc = inspect.getsource(R.sunday_scorecard)
        assert "*cum, *fix_split_lines(m_all, trade_d)," in sc           # ④ 누적 성적 바로 아래
        wk = inspect.getsource(RS.mode_weekly)
        assert "paper_render.fix_split_block(pd_, pd_.upto)" in wk       # 주간 파일
        assert "fix_split" not in inspect.getsource(R._cum_lines)        # 기존 누적 두 줄은 그대로
    check(S, "수리 전후 구분: scan_health.era 기록 · 성적 나눔 · 20건 미만 표본 부족 · 한 줄 안내", fix_split)
