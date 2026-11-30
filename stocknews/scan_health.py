# -*- coding: utf-8 -*-
"""[T] 스캔 점검 — 조용히 무너진 스캔을 그날 밤 관리자에게 알린다 (2026-11-30).

2026-11-26~27 에 유동성 필터 통과 종목이 979 → 53 으로 줄어 추천이 0건이었는데 daily 는
rc 0 이었다(10-28 도 같았다). 어느 단계도 실패를 보고하지 않아 나흘 뒤에야 알았다.

daily 스캔 직후 세 가지를 본다. 하나라도 해당하면 관리자 채팅에 한 줄이 간다.
  ① 유동성 필터 통과 종목 수가 전날의 HEALTH_POOL_MIN_RATIO(절반) 미만
  ② 추천 0건
  ③ 전 거래일의 거래대금이 채워진 종목이 전체의 HEALTH_AMT_MIN_RATIO(절반) 미만
     (거래대금은 다음 날 밤 reconcile 이 KRX 확정값으로 채운다 — 스캔하는 날의 것은 아직
      없는 것이 정상이라 전 거래일을 본다)

기록·알림 전용이다. 스캔·추천 기록·발송을 바꾸지 않고, 여기서 실패해도 daily 는 정상으로
끝난다(호출부가 감싼다). 종료 코드도 바꾸지 않는다.
"""
from __future__ import annotations

import logging
import re
import sqlite3
from contextlib import closing

from . import config as C
from .amt_fill import coverage, prev_trading_day

log = logging.getLogger(__name__)

__all__ = ["check", "message", "previous_pool", "era_of", "ERA_PRE", "ERA_POST"]

ERA_PRE, ERA_POST = "pre_fix", "post_fix"


def era_of(d) -> str:
    """기준일이 유동성 필터 수리(config.FILTER_FIX_DATE) 전인지 후인지."""
    return ERA_POST if str(d)[:10] >= str(C.FILTER_FIX_DATE)[:10] else ERA_PRE


def previous_pool(store, d: str) -> tuple[str, int] | None:
    """d 보다 앞선 가장 최근 스캔의 (날짜, 유동성 필터 통과 수). 없으면 None.

    scan_health 에 없으면 배치 이력(runs · mode=daily 의 스캔 수)에서 찾는다 — 이 점검을
    처음 켠 날에도 기준이 있게.
    """
    d = str(d)[:10]
    with closing(sqlite3.connect(store.path, timeout=30.0)) as con:
        r = con.execute("SELECT d, pool FROM scan_health WHERE d<? AND pool IS NOT NULL "
                        "ORDER BY d DESC LIMIT 1", (d,)).fetchone()
        if r:
            return str(r[0]), int(r[1])
        try:
            rows = con.execute("SELECT ok, note FROM runs WHERE mode='daily' AND ok>1 "
                               "ORDER BY started DESC LIMIT 60").fetchall()
        except sqlite3.Error:
            return None
    best = None
    for ok, note in rows:
        m = re.search(r"trade_date=(\d{4}-\d{2}-\d{2})", str(note or ""))
        if m and m.group(1) < d and (best is None or m.group(1) > best[0]):
            best = (m.group(1), int(ok))
    return best


def check(store, trade_date: str, pool: int, recos: int) -> dict:
    """세 조건을 보고 scan_health 에 그날 행을 남긴다. 반환 {"alerts": [문구…], …}."""
    d = str(trade_date)[:10]
    pool, recos = int(pool), int(recos)
    alerts: list[str] = []
    prev = previous_pool(store, d)
    if prev and pool < prev[1] * float(C.HEALTH_POOL_MIN_RATIO):
        alerts.append(f"유동성 필터 통과 {pool:,}종목 — 전날({prev[0][5:]}) {prev[1]:,}종목의 "
                      f"절반 미만")
    if recos <= 0:
        alerts.append("추천 0건")
    amt_d = prev_trading_day(store, d)
    have = total = 0
    if amt_d:
        have, total = coverage(store, amt_d)
        if total and have < total * float(C.HEALTH_AMT_MIN_RATIO):
            alerts.append(f"거래대금 채움 {amt_d[5:]} {have:,}/{total:,}종목 — 절반 미만")
    from .trading_day import now_kst
    with closing(sqlite3.connect(store.path, timeout=30.0)) as con:
        con.execute(
            "INSERT INTO scan_health(d,pool,recos,amt_d,amt_have,amt_total,alerts,created,era) "
            "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(d) DO UPDATE SET pool=excluded.pool,"
            "recos=excluded.recos,amt_d=excluded.amt_d,amt_have=excluded.amt_have,"
            "amt_total=excluded.amt_total,alerts=excluded.alerts,created=excluded.created,"
            "era=excluded.era",
            (d, pool, recos, amt_d, have, total, " / ".join(alerts) or None,
             now_kst().replace(tzinfo=None).isoformat(timespec="seconds"), era_of(d)))
        con.commit()
    return {"d": d, "pool": pool, "prev_pool": list(prev) if prev else None, "recos": recos,
            "amt_d": amt_d, "amt_have": have, "amt_total": total, "alerts": alerts,
            "era": era_of(d)}


def message(d: str, alerts: list[str]) -> str:
    """관리자 채팅 한 줄."""
    return f"⚠ 스캔 점검 (기준일 {str(d)[5:10]}) — " + " / ".join(alerts)
