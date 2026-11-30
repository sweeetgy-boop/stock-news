# -*- coding: utf-8 -*-
"""[T] 거래대금 채우기 — `prices.amt` 가 빈 칸을 KRX 확정 자료로 채운다 (2026-11-30).

왜 필요한가
  거래대금을 주는 수집 경로는 update 의 전종목 스냅샷 하나뿐이고, 그 경로는 기준 종목
  종가 대조를 통과한 날에만 쓰인다. 21:30 에는 거의 매일 대조에서 떨어져 종목별 경로로
  내려가는데 그쪽(pykrx 종목별 = 네이버 차트)은 거래대금을 주지 않는다. 그래서 DB 전체에서
  거래대금이 든 날이 4일(09-07 · 09-11 · 09-28 · 10-29)뿐이었다. reconcile(KRX 오픈API)은
  거래대금(ACC_TRDVAL)을 받으면서도 덮지 않았다.

무엇을 하는가
  KRX 일별 매매정보의 거래대금으로 **빈 칸만** 채운다. 저장된 값이 있으면 건드리지 않는다.
  시가·고가·저가·종가·거래량·source·is_final 은 건드리지 않는다. KRX 거래대금은 실제 체결
  금액이라 수정주가(분할)와 무관하다 — reconcile 이 분할 흔적으로 건너뛴 종목도 채운다.
  **근사값(종가 x 거래량)은 저장하지 않는다.** 근사는 읽을 때 한다(universe.trading_value).
  저장하면 실제 값과 구분할 수 없고, 매입단가 추정의 VWAP(거래대금 ÷ 거래량)가 종가로
  바뀐다.

기록
  amt_fill_log(d, source, rows, total, at) — 날짜별로 어느 자료로 몇 행을 채웠는지.
  source = 'krx_api'. (전종목 스냅샷으로 들어온 날은 이 표에 없다.)

채점·점수·추천 선정 코드는 여기서 바꾸지 않는다. 바뀌는 것은 거래대금 입력뿐이다.
"""
from __future__ import annotations

import logging
import sqlite3
from contextlib import closing

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

__all__ = ["fill_day", "coverage", "prev_trading_day", "SOURCE_KRX"]

SOURCE_KRX = "krx_api"


def _iso(d) -> str:
    s = str(d)
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 and s.isdigit() else s[:10]


def coverage(store, d) -> tuple[int, int]:
    """(거래대금이 저장된 종목 수, 그날 시세가 있는 종목 수)."""
    with closing(sqlite3.connect(store.path, timeout=30.0)) as con:
        r = con.execute("SELECT SUM(amt IS NOT NULL), COUNT(*) FROM prices WHERE d=?",
                        (_iso(d),)).fetchone()
    return int(r[0] or 0), int(r[1] or 0)


def prev_trading_day(store, d) -> str | None:
    """d 보다 앞선 가장 가까운 시세 날짜(전 거래일)."""
    with closing(sqlite3.connect(store.path, timeout=30.0)) as con:
        r = con.execute("SELECT MAX(d) FROM prices WHERE d<?", (_iso(d),)).fetchone()
    return r[0] if r and r[0] else None


def fill_day(store, d, krx: pd.DataFrame | None, source: str = SOURCE_KRX) -> dict:
    """하루치 빈 거래대금을 채운다. krx = data.krx_daily_prices 의 반환값.

    반환: {"d", "filled", "already", "no_value", "total", "source"}
      filled    이번에 채운 행 수
      already   이미 값이 있어 그대로 둔 행 수
      no_value  KRX 에 그 종목이 없거나 거래대금이 0·빈 값이라 못 채운 행 수(빈 채로 둔다)
    """
    iso = _iso(d)
    out = {"d": iso, "filled": 0, "already": 0, "no_value": 0, "total": 0, "source": source}
    with closing(sqlite3.connect(store.path, timeout=30.0)) as con:
        have = con.execute("SELECT ticker, amt FROM prices WHERE d=?", (iso,)).fetchall()
        out["total"] = len(have)
        vals: dict[str, float] = {}
        if krx is not None and len(krx) and "거래대금" in krx.columns:
            s = pd.to_numeric(krx["거래대금"], errors="coerce")
            vals = {str(t): float(v) for t, v in s.items() if np.isfinite(v) and v > 0}
        rows = []
        for t, amt in have:
            if amt is not None:
                out["already"] += 1
            elif str(t) in vals:
                rows.append((vals[str(t)], str(t), iso))
            else:
                out["no_value"] += 1
        if rows:
            from .trading_day import now_kst
            cur = con.executemany(
                "UPDATE prices SET amt=? WHERE ticker=? AND d=? AND amt IS NULL", rows)
            out["filled"] = cur.rowcount if cur.rowcount and cur.rowcount > 0 else len(rows)
            con.execute(
                "INSERT INTO amt_fill_log(d,source,rows,total,at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(d,source) DO UPDATE SET rows=amt_fill_log.rows+excluded.rows,"
                "total=excluded.total,at=excluded.at",
                (iso, source, out["filled"], out["total"],
                 now_kst().replace(tzinfo=None).isoformat(timespec="seconds")))
            con.commit()
    log.info("%s 거래대금 채움(%s): %d행 · 기존 %d · 못 채움 %d · 전체 %d", iso, source,
             out["filled"], out["already"], out["no_value"], out["total"])
    return out
