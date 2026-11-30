# -*- coding: utf-8 -*-
"""2026-11-30: −30%선 (DROP30_LINE) — 차트 가로 점선 · 【최종 추천 · 차트 첨부】 첫 줄 끝.
표시 전용 · 기본 OFF · 축을 늘리지 않음 · 한 종목 오류는 그 표시만 빠짐.
"""
from __future__ import annotations

import dataclasses
import logging
from datetime import datetime
from fractions import Fraction

S = "11-30 −30%선"


def _expect(close) -> int:
    """독립 검산: 분수 계산 + 여기 따로 적은 호가표(KRX 2023-01-25)."""
    raw = Fraction(str(close)) * Fraction(7, 10)
    tick = (1 if raw < 2000 else 5 if raw < 5000 else 10 if raw < 20000
            else 50 if raw < 50000 else 100 if raw < 200000
            else 500 if raw < 500000 else 1000)
    return int(raw // tick) * tick


def run(check, near, tmp):
    import numpy as np
    import pandas as pd
    from matplotlib.figure import Figure

    from stocknews import chart as CH
    from stocknews import config as C
    from stocknews import drop30 as D30
    from stocknews import paper_render as R
    from stocknews import pricectx as PX
    from stocknews import signals as G
    from stocknews.contracts import ScreenResult
    from stocknews.env import KNOWN_KEYS
    from stocknews.renderer import stock_label

    from . import s99_zzpicks_1120 as P

    FLAGS = P.FLAGS + ("DROP30_LINE", "DROP30_PCT")

    def _keep():
        return {n: getattr(C, n) for n in FLAGS}

    def _back(snap):
        for n, v in snap.items():
            setattr(C, n, v)

    def defaults():
        assert C.DROP30_LINE is False and C.DROP30_PCT == 0.30
        assert C.ENV_OVERRIDE_FLAGS["DROP30_LINE"] is bool and "DROP30_LINE" in KNOWN_KEYS
        assert not D30.on() and not G.any_on()          # 혼자서는 추천 메시지 모양을 바꾸지 않는다
        assert D30.price_or_none(72300) is None         # OFF → 계산조차 안 함
        r = C.apply_env_flags({"DROP30_LINE": "1"})
        try:
            assert r["applied"] == {"DROP30_LINE": True} and D30.on()
        finally:
            C.DROP30_LINE = False
        assert C.KRX_TICK_TABLE[-1][0] is None
        ups = [u for u, _t in C.KRX_TICK_TABLE[:-1]]
        assert ups == sorted(ups) and all(u % t == 0 for u, t in C.KRX_TICK_TABLE[:-1])
    check(S, "기본 OFF · .env 로만 켜짐 · 호가표 모양", defaults)

    def prices():
        cases = {72300: 50600, 100000: 70000, 8400: 5880, 11340: 7930, 31150: 21800,
                 36900: 25800, 22000: 15400, 2857: 1999, 2858: 2000, 7150: 5000,
                 28580: 20000, 71430: 50000, 285720: 200000, 714300: 500000,
                 1000000: 700000, 1234500: 864000, 1000: 700, 3: 2}
        for c, want in cases.items():
            assert D30.price(c) == want == _expect(c), (c, D30.price(c), want)
            assert D30.price(float(c)) == want and D30.price(np.float64(c)) == want
        # 넓은 범위 훑기: 독립 검산과 같고 · 호가 단위의 배수이고 · 내림이다
        for c in list(range(2, 3000)) + list(range(3000, 1_600_000, 37)):
            p = D30.price(c)
            raw = Fraction(c) * Fraction(7, 10)
            t = D30.tick_size(p)
            assert p == _expect(c) and p % t == 0 and p <= raw < p + t, c
        assert [D30.tick_size(x) for x in (1999, 2000, 4999, 5000, 19990, 20000, 49950, 50000,
                                           199900, 200000, 499500, 500000)] \
            == [1, 5, 5, 10, 10, 50, 50, 100, 100, 500, 500, 1000]
        for bad in (0, -5, float("nan"), float("inf"), None, "x", 1):
            try:
                D30.price(bad)
            except Exception:  # noqa: BLE001
                continue
            raise AssertionError(f"잘못된 종가를 받아들임: {bad!r}")
        assert D30.pct_label() == "−30%" and D30.pct_label(True) == "-30%"
        assert D30.chart_label(50600) == "-30% 50,600원"
        assert D30.below_label(50600) == "-30% 50,600원 ↓"
        assert D30.msg_suffix(50600) == " · −30%선 50,600원"
        assert D30.legend_note() == "-30%선 = 현재가에서 30% 내린 가격(참고용)"
        snap = _keep()
        try:
            C.DROP30_LINE, C.DROP30_PCT = True, 0.25      # 비율은 설정값을 따른다
            assert D30.price(72300) == 54200 and D30.chart_label(54200) == "-25% 54,200원"
            assert D30.msg_suffix(54200) == " · −25%선 54,200원"
            C.DROP30_PCT = 1.5                            # 잘못된 설정 → 표시만 빠진다
            logging.disable(logging.CRITICAL)
            assert D30.price_or_none(72300, "t") is None
        finally:
            logging.disable(logging.NOTSET)
            _back(snap)
    check(S, "가격: 종가 × 0.7 호가 단위 내림 · 독립 검산과 일치 · 비율은 설정값", prices)

    # ── 차트 ──
    n = 140
    idx = pd.bdate_range("2026-01-01", periods=n)
    cl = 1000 * np.exp(np.cumsum(np.random.default_rng(7).normal(0, 0.01, n)))
    df = pd.DataFrame({"시가": cl, "고가": cl * 1.01, "저가": cl * 0.99, "종가": cl,
                       "거래량": 1e5, "거래대금": cl * 1e5}, index=idx)
    fields = {f.name for f in dataclasses.fields(ScreenResult)}
    res = ScreenResult(**{k: v for k, v in dict(
        ticker="000010", name="가상", price=float(cl[-1]),
        asof=datetime(2026, 1, 1)).items() if k in fields})

    def _render(name, **kw):
        """render_chart 를 돌리고 저장 직전의 Figure 를 붙잡는다."""
        got = {}
        orig = Figure.savefig

        def spy(self, *a, **k):
            got["fig"] = self
            return orig(self, *a, **k)
        Figure.savefig = spy
        try:
            p = CH.render_chart(res, df, tmp / name, **kw)
        finally:
            Figure.savefig = orig
        fig = got["fig"]
        ax = fig.axes[0]
        return {"path": p, "ylim": ax.get_ylim(), "xlim": ax.get_xlim(), "ax": ax,
                "texts": [t.get_text() for t in ax.texts],
                "legends": [[t.get_text() for t in lg.get_texts()] for lg in fig.legends],
                "n_coll": len(ax.collections), "n_lines": len(ax.lines)}

    def _gray(ax):
        from matplotlib.colors import to_hex
        return [c for c in ax.collections
                if len(c.get_edgecolor()) and to_hex(c.get_edgecolor()[0]) == CH.DROP30]

    def chart_line():
        base = _render("d_none.png")
        lo, hi = base["ylim"]
        inside = float(round(lo + (hi - lo) * 0.2))
        below = float(round(lo * 0.6))
        assert not _gray(base["ax"]) and len(base["legends"]) == 1
        assert not any("30%" in t for t in base["texts"])
        # 플래그 OFF 경로(drop30=None) = 인자를 안 준 그림과 바이트가 같다
        p2 = CH.render_chart(res, df, tmp / "d_none2.png", drop30=None)
        assert p2.read_bytes() == base["path"].read_bytes()

        a = _render("d_in.png", drop30=inside)
        assert a["ylim"] == base["ylim"] and a["xlim"] == base["xlim"]      # 축 그대로
        g = _gray(a["ax"])
        assert len(g) == 1 and a["n_coll"] == base["n_coll"] + 1
        seg = g[0].get_segments()[0]
        near(seg[0][1], inside, 1e-9)
        near(seg[1][1], inside, 1e-9)
        assert g[0].get_linestyle()[0][1] is not None                       # 점선
        assert a["texts"].count(D30.chart_label(inside)) == 1
        assert not any("↓" in t for t in a["texts"])
        assert a["legends"][0] == base["legends"][0]                        # 기존 범례 그대로
        assert a["legends"][1] == [D30.legend_note()]
        assert a["path"].read_bytes() != base["path"].read_bytes()

        b = _render("d_out.png", drop30=below)
        assert b["ylim"] == base["ylim"] and b["xlim"] == base["xlim"]      # 축을 늘리지 않는다
        assert not _gray(b["ax"]) and b["n_coll"] == base["n_coll"]         # 선 없음
        assert b["n_lines"] == base["n_lines"]
        assert b["texts"].count(D30.below_label(below)) == 1
        t = [x for x in b["ax"].texts if x.get_text() == D30.below_label(below)][0]
        assert t.get_position() == (0.005, 0.015) and t.get_ha() == "left" \
            and t.get_va() == "bottom" and t.get_transform() == b["ax"].transAxes   # 왼쪽 아래
        assert D30.chart_label(below) not in b["texts"]
        assert b["legends"][1] == [D30.legend_note()]

        # 경계: 축 끝값 그대로면 안, 살짝 벗어나면 밖
        assert _gray(_render("d_edge.png", drop30=lo)["ax"])
        assert not _gray(_render("d_edge2.png", drop30=lo * 0.9999)["ax"])
        # 이상한 값 → 표시만 빠지고 그림은 인자 없는 것과 같다
        logging.disable(logging.CRITICAL)
        try:
            for i, bad in enumerate((float("nan"), 0, -3, "x")):
                pb = CH.render_chart(res, df, tmp / f"d_bad{i}.png", drop30=bad)
                assert pb.read_bytes() == base["path"].read_bytes(), bad
        finally:
            logging.disable(logging.NOTSET)
    check(S, "차트: 축 안 = 점선 + 오른쪽 라벨 · 축 밖 = 선 없이 왼쪽 아래 ↓ · 축 불변 · 범례 한 줄",
          chart_line)

    def chart_error_isolated():
        base = _render("e_none.png")
        lo, hi = base["ylim"]
        saved = CH._draw_drop30
        CH._draw_drop30 = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("일부러"))
        logging.disable(logging.CRITICAL)
        try:
            r = _render("e_err.png", drop30=float(round(lo + (hi - lo) * 0.2)))
        finally:
            CH._draw_drop30 = saved
            logging.disable(logging.NOTSET)
        assert r["path"].is_file() and r["path"].stat().st_size > 0        # 차트는 나온다
        assert not _gray(r["ax"]) and len(r["legends"]) == 1               # 표시(선·범례)만 빠짐
        assert r["ylim"] == base["ylim"]
    check(S, "차트: 그리다 오류 → 그 표시만 빠지고 차트는 정상", chart_error_isolated)

    # ── build_charts · 메시지 (zzpicks 의 가상 DB) ──
    st, cal = P._build(tmp)
    d = cal[P.D0]
    NEW = [{"ticker": t, "name": P.NAMES[t], "slot": "VALUE", "grade": "A", "value_score": 7.0,
            "trend_score": 5.0, "is_new_event": True} for t in ("830003", "830001")]

    def build_path():
        import inspect
        src = inspect.getsource(CH.build_charts)
        assert "drop30=_drop30(res.price, job.ticker)" in src       # 기준일 종가로 계산
        assert "drop30" not in inspect.getsource(CH.select_targets)  # 선정에 닿지 않는다
        assert "drop30" not in inspect.getsource(CH.brief_targets)
        assert "drop30" not in inspect.getsource(CH.chart_caption)   # 캡션(1,024자)은 그대로
        snap = _keep()
        seen = []
        saved = CH.render_chart

        def spy(res_, ohlcv, path, *a, **k):
            seen.append((res_.ticker, res_.price, k.get("drop30")))
            return saved(res_, ohlcv, path, *a, **k)
        CH.render_chart = spy
        saved_price = D30.price
        logging.disable(logging.CRITICAL)
        try:
            jobs = CH.brief_targets(NEW)
            C.DROP30_LINE = False
            outs = CH.build_charts(st, jobs, d, root=tmp / "bc_off")
            made = [o for o in outs if o.path is not None]
            if not made:           # 가상 DB 로 채점이 안 되는 환경이면 배선 검사(위)로 갈음
                return
            assert all(x[2] is None for x in seen), seen
            off_bytes = {o.ticker: o.path.read_bytes() for o in made}
            off_caps = {o.ticker: o.caption for o in made}
            seen.clear()
            C.DROP30_LINE = True
            outs = CH.build_charts(st, jobs, d, root=tmp / "bc_on")
            assert [o.ticker for o in outs if o.path is not None] == list(off_bytes)
            for t, price, d30 in seen:
                assert d30 == D30.price(price) == _expect(price), (t, price, d30)
            assert {o.ticker: o.caption for o in outs if o.path} == off_caps   # 캡션 불변
            assert all(o.path.read_bytes() != off_bytes[o.ticker] for o in outs if o.path)
            # 한 종목의 계산이 실패 → 그 종목만 표시 없이(= OFF 그림과 같게) 나온다
            seen.clear()
            bad_close = [x[1] for x in CH.build_charts(st, jobs[:1], d, root=tmp / "bc_x")
                         and seen][0]
            seen.clear()

            def boom(close, r=None):
                if float(close) == float(bad_close):
                    raise RuntimeError("일부러")
                return saved_price(close, r)
            D30.price = boom
            outs = CH.build_charts(st, jobs, d, root=tmp / "bc_err")
            assert all(o.path is not None and o.error is None for o in outs
                       if o.ticker in off_bytes)
            got = {t: v for t, _p, v in seen}
            assert got[jobs[0].ticker] is None
            assert all(v is not None for t, v in got.items() if t != jobs[0].ticker)
            first = [o for o in outs if o.ticker == jobs[0].ticker][0]
            assert first.path.read_bytes() == off_bytes[first.ticker]
        finally:
            D30.price = saved_price
            CH.render_chart = saved
            logging.disable(logging.NOTSET)
            _back(snap)
    check(S, "앨범 경로: 기준일 종가로 계산해 넘김 · OFF 면 None · 캡션·선정 불변 · 한 종목 오류 격리",
          build_path)

    def message():
        snap = _keep()
        saved_price = D30.price
        logging.disable(logging.CRITICAL)
        try:
            C.CHART_PICKS_LINE = True
            C.DROP30_LINE = False
            off, ioff = R.reco_line_block(st, d, chart_rows=NEW)
            assert not any("30%선" in x for x in off)
            C.DROP30_LINE = True
            on, ion = R.reco_line_block(st, d, chart_rows=NEW)
            assert "errors" not in ion["signals"], ion["signals"]
            assert ion["signals"]["chart_picks"] == ioff["signals"]["chart_picks"]
            c3, c1 = P._close(2, P.D0), P._close(0, P.D0)
            ctx = PX.context(st, d, ["830003", "830001"])
            assert on[2] == off[2] + f" · −30%선 {_expect(ctx['830003']['close']):,}원", on[2]
            assert on[4] == off[4] + f" · −30%선 {_expect(ctx['830001']['close']):,}원", on[4]
            near(ctx["830003"]["close"], c3, 1e-6)
            near(ctx["830001"]["close"], c1, 1e-6)
            assert on[2].startswith("⚠" + stock_label("마바건설", "830003"))
            # 그 두 줄 말고는 전부 그대로 (둘째 줄 · 【점수】 · 맨 아래 줄 · 줄 수)
            assert len(on) == len(off)
            assert [x for i, x in enumerate(on) if i not in (2, 4)] \
                == [x for i, x in enumerate(off) if i not in (2, 4)]
            assert len(ion["signals"]["messages"]) == 1
            assert len(ion["signals"]["messages"][0]) - len(ioff["signals"]["messages"][0]) \
                == len(on[2]) - len(off[2]) + len(on[4]) - len(off[4])
            # 다른 구역(【점수】 등)에는 붙지 않는다
            assert sum("30%선" in x for x in on) == 2
            # DROP30_LINE 만 켜고 CHART_PICKS_LINE 이 꺼져 있으면 메시지는 예전 세 줄 그대로
            C.CHART_PICKS_LINE = False
            plain, pinfo = R.reco_line_block(st, d, chart_rows=NEW)
            assert len(plain) == 3 and "signals" not in pinfo and "30%" not in "\n".join(plain)
            C.CHART_PICKS_LINE = True

            # 한 종목 계산 실패 → 그 종목 줄만 표시 없이, 나머지·메시지는 정상
            def boom(close, r=None):
                if abs(float(close) - ctx["830003"]["close"]) < 1e-9:
                    raise RuntimeError("일부러")
                return saved_price(close, r)
            D30.price = boom
            err, ierr = R.reco_line_block(st, d, chart_rows=NEW)
            assert err[2] == off[2] and err[4] == on[4]
            assert [x for i, x in enumerate(err) if i != 2] == [x for i, x in enumerate(on) if i != 2]
            assert ierr["signals"]["chart_picks"] == ["830003", "830001"]
            assert "errors" not in ierr["signals"]        # 구역은 살아 있다
        finally:
            D30.price = saved_price
            logging.disable(logging.NOTSET)
            _back(snap)
    check(S, "메시지: 【최종 추천】 첫 줄 끝 ' · −30%선 n원' · 다른 줄 불변 · 한 종목 오류 격리", message)
