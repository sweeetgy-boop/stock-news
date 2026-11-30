# -*- coding: utf-8 -*-
"""코스피+코스닥 전종목 유니버스 관리.

전종목(약 2,800개)을 그대로 돌리면 안 되는 것들이 섞여 있다.
스팩, 우선주, 리츠, ETN/ETF 는 이 시스템의 로직(신용 청산 + 이평선
추세)이 성립하지 않거나 왜곡된다. 스팩은 2,000원에 붙어 있어 피보나치가
무의미하고, 우선주는 본주와 중복 신호를 만든다.

네트워크 전략
------------
  refresh_master()  : 하루 1회, 전종목 목록/시총 조회 (요청 2~3회)
  fetch_day()       : 하루 1회, '특정 일자 전종목' 시세 (요청 2회)
  backfill_one()    : 최초 1회만 종목별 히스토리 (재개 가능)
"""
from __future__ import annotations

import logging
import random
import time
from datetime import datetime, timedelta

import pandas as pd

from .data import (REF_PROBE_RETRIES, REF_TICKERS, close_on,
                   close_on_status, krx_base_info, market_snapshot,
                   verify_snapshot_date)
from .holidays import holiday_name
from .trading_day import is_definitely_closed, market_status_reason
from .trading_day import now_kst as _now_kst
from .catchup import is_intraday
from .store import in_progress_date

log = logging.getLogger(__name__)

__all__ = ["EXCLUDE_KEYWORDS", "is_tradable_name", "refresh_master",
           "fill_sectors", "sector_source", "SECTOR_LISTINGS",
           "fetch_day", "backfill_one", "liquidity_filter",
           "MARKETS_WANTED", "probe_refs", "load_floor",
           "DAY_MIN_EXPECTED", "DAY_SHRINK_TOLERANCE", "JUDGE_AFTER_HOUR",
           "krx_exclusion_reason", "latest_krx_base_info"]

# 하루치 적재량 하한. refresh_master 의 (min_expected, shrink_tolerance) 와
# 같은 논리다 — 직전 수준의 절반, 또는 절대 하한 중 큰 쪽.
DAY_MIN_EXPECTED = 500
DAY_SHRINK_TOLERANCE = 0.5
# 하한을 적용하려면 비교 대상이 있어야 한다. 표본이 이보다 적으면
# 판정을 보류한다(백필 초기에 모든 날을 '소스 장애'로 만들지 않기 위함).
DAY_FLOOR_MIN_SAMPLE = 3

# '오늘'을 휴장일로 판정해도 되는 가장 이른 시각(KST). 장 마감은 15:30 이고
# 시세 반영에 여유를 둔다.
#
# 이게 없으면 자정~오전에 도는 catch-up 이 **오늘을 휴장일로 박는다.**
# 그 시각에는 기준 종목이 정상적으로 '데이터 없음'을 응답하기 때문에
# 네트워크가 멀쩡해도 CLOSED 판정이 나온다. 아직 열리지도 않은 장을
# 두고 휴장이라고 단정할 수는 없다.
JUDGE_AFTER_HOUR = 16

# 스냅샷의 Market 값. KONEX 는 유동성이 없어 제외한다.
MARKETS_WANTED = {"KOSPI": "KOSPI", "KOSDAQ": "KOSDAQ",
                  "KOSDAQ GLOBAL": "KOSDAQ"}

# 종목명 기반 배제 키워드
EXCLUDE_KEYWORDS = (
    "스팩", "SPAC", "리츠", "REIT", "ETN", "인프라", "선박투자",
    "고배당", "레버리지", "인버스", "TIGER", "KODEX", "PLUS", "ACE",
    "SOL ", "RISE", "KIWOOM", "HANARO", "ARIRANG", "TIMEFOLIO",
)


def is_tradable_name(name: str) -> bool:
    """종목명으로 1차 배제. 우선주(코드 끝자리 0 아님)는 별도 처리."""
    if not name:
        return False
    upper = name.upper()
    return not any(k.upper() in upper for k in EXCLUDE_KEYWORDS)


def _is_common_share(code: str) -> bool:
    """보통주만. 우선주는 종목코드 끝자리가 0이 아니다(005935 등).

    영숫자 코드도 같은 규칙이다. 보통주 `0126Z0` / 우선주 `00088K`.
    """
    return len(code) == 6 and code.endswith("0")


# KRX 종목기본정보로 거르는 경로. 이름 키워드(EXCLUDE_KEYWORDS)·코드
# 끝자리 규칙과 **병행**한다 — 둘 중 하나라도 배제하면 배제된다. 기존
# 필터를 없애지 않는 이유는 기본정보를 못 받는 날(키 없음·장애)에도
# 유니버스가 그대로여야 하기 때문이다.
KRX_COMMON_KIND = "보통주"             # 구형우선주 · 신형우선주 · 종류주권 배제
KRX_EXCLUDE_SECUGRP = ("부동산투자회사", "사회간접자본투융자회사", "투자회사")
# 스팩은 증권구분 '주권' · 주식종류 '보통주' 라서 위 두 필드로는 안 걸린다
# (2026-09-15 실측 66종목 전부). 코스닥 소속부로만 구분된다. 단 관리종목으로
# 지정된 스팩은 소속부가 '관리종목(소속부없음)' 으로 바뀌어 이 판정을
# 빠져나간다(같은 날 3종목). 그건 이름 키워드 필터가 받친다 — 병행하는 이유.
KRX_SPAC_SECT_PREFIX = "SPAC"


def krx_exclusion_reason(info: dict, include_preferred: bool = False
                         ) -> str | None:
    """KRX 종목기본정보 1행으로 배제 사유를 판정한다. 통과면 None."""
    kind = str(info.get("주식종류") or "").strip()
    grp = str(info.get("증권구분") or "").strip()
    sect = str(info.get("소속부") or "").strip()
    if sect.upper().startswith(KRX_SPAC_SECT_PREFIX):
        return "스팩"
    if grp in KRX_EXCLUDE_SECUGRP:
        return grp
    if not include_preferred and kind and kind != KRX_COMMON_KIND:
        return kind
    return None


def latest_krx_base_info(on_date: str | None = None, lookback: int = 7,
                         report: dict | None = None) -> pd.DataFrame | None:
    """가장 최근에 열린 종목기본정보. 당일분은 익영업일 08:00 에 열린다.

    어제부터 하루씩 거슬러 빈 응답이 아닌 첫 날짜를 쓴다. 키가 없거나
    호출이 실패하면 더 거슬러 봐야 같은 결과라 바로 None 을 준다.
    """
    rep = report if report is not None else {}
    base = (datetime.strptime(on_date, "%Y%m%d") if on_date
            else _now_kst().replace(tzinfo=None))
    for back in range(1, lookback + 1):
        ds = (base - timedelta(days=back)).strftime("%Y%m%d")
        sub: dict = {}
        info = krx_base_info(ds, report=sub)
        rep.update({"bas_dd": ds, "status": sub.get("status")})
        if info is not None:
            return info
        if sub.get("status") != "EMPTY":
            return None
    return None


def refresh_master(store, on_date: str | None = None,
                   include_preferred: bool = False,
                   min_expected: int = 500,
                   shrink_tolerance: float = 0.5,
                   krx_info: pd.DataFrame | None = None,
                   use_krx_info: bool = True,
                   report: dict | None = None) -> int:
    """전종목 목록 + 시가총액 + 상장주식수를 마스터 테이블에 반영.

    상장폐지된 종목은 active=0 으로 내려 스캔 대상에서 자동 제외된다.

    ★ 데이터 소스
    -------------
    KRX 전종목 엔드포인트가 로그인 뒤로 들어가면서 pykrx 의
    `get_market_ticker_list` / `get_market_cap_by_ticker` 가 빈 결과를
    준다(2026-08 실측). 그래서 FinanceDataReader 스냅샷을 1순위로 쓴다.
    스냅샷 한 번에 종목명·시장·시가총액·상장주식수가 다 들어온다.

    ★ 휴장일 안전장치
    ----------------
    목록 조회가 비면 mark_inactive(빈집합) 이 **전 종목을 비활성화**해
    이후 모든 배치가 멈춘다. 그래서 목록이 비정상적으로 적으면 마스터를
    갱신하지 않고 그대로 둔다.

    **조회 실패를 휴장일로 기록하지 않는다.** 예전에는 목록이 적으면
    `mark_non_trading_day` 를 불렀는데, 소스 장애로 빈 결과가 오면 실제
    거래일이 영구히 휴장일로 박혀서 그 날짜를 두 번 다시 받지 못했다.
    휴장 판정은 주말/기지정 공휴일 같은 **적극적 근거**가 있을 때만 한다.

    ★ KRX 종목기본정보 병행 필터
    ----------------------------
    `krx_info` (없으면 `use_krx_info` 일 때 직접 조회) 가 있으면 코드
    끝자리·이름 키워드 필터를 통과한 종목에 `krx_exclusion_reason` 을
    한 번 더 건다. 기본정보에 없는 종목은 기존 필터만 적용한다.
    두 필터의 판정이 갈린 종목은 로그와 report 에 남긴다.
    """
    ds = on_date or _now_kst().strftime("%Y%m%d")
    iso = f"{ds[:4]}-{ds[4:6]}-{ds[6:8]}"
    rows: list[dict] = []
    alive: set[str] = set()
    rep = report if report is not None else {}

    _, meta = market_snapshot()

    if krx_info is None and use_krx_info and not meta.empty:
        info_rep: dict = {}
        krx_info = latest_krx_base_info(report=info_rep)
        rep["krx_info"] = info_rep
    legacy_only: dict[str, str] = {}  # 기존 필터는 배제, KRX 는 보통주
    krx_only: dict[str, str] = {}    # 기존 필터는 통과, KRX 가 배제

    if not meta.empty and "종목명" in meta.columns:
        for code, r in meta.iterrows():
            code = str(code).zfill(6)
            mk = MARKETS_WANTED.get(str(r.get("시장", "")).strip().upper())
            if mk is None:
                continue
            name = str(r.get("종목명") or code).strip()
            legacy_ok = ((include_preferred or _is_common_share(code))
                         and is_tradable_name(name))
            why = None
            if krx_info is not None and code in krx_info.index:
                why = krx_exclusion_reason(krx_info.loc[code].to_dict(),
                                           include_preferred)
                if not legacy_ok and why is None:
                    legacy_only[code] = name
            if not legacy_ok:
                continue
            if why is not None:
                krx_only[code] = f"{name}({why})"
                continue
            alive.add(code)
            mc = r.get("시가총액")
            shares = r.get("상장주식수")
            rows.append({
                "ticker": code, "name": name, "market": mk, "sector": None,
                "market_cap": float(mc) if pd.notna(mc) else None,
                "shares": float(shares) if pd.notna(shares) else None,
            })
    else:
        rows, alive = _refresh_master_pykrx(ds, include_preferred)

    rep.update({"krx_filter": krx_info is not None, "alive": len(alive),
                "krx_only_excluded": krx_only,
                "legacy_only_excluded": len(legacy_only)})
    if krx_info is None:
        log.info("KRX 종목기본정보 없음 — 코드·이름 필터만 적용")
    else:
        log.info("KRX 종목기본정보 병행 필터: 추가 배제 %d · 기존 필터만 배제 "
                 "%d (KRX 는 보통주로 봄)", len(krx_only), len(legacy_only))
        if krx_only:
            log.warning("기존 필터를 통과했으나 KRX 기본정보가 배제: %s",
                        ", ".join(f"{c} {v}" for c, v
                                  in list(krx_only.items())[:15]))
        if legacy_only:
            # 2026-09-16 실측 8종목. 이름 키워드 오탐 5(메리츠금융지주·
            # 블리츠웨이엔터테인먼트 '리츠', YG PLUS 'PLUS', NICE인프라·
            # 바이오인프라 '인프라') + 소속부가 '관리종목'이라 KRX 스팩
            # 판정을 빠져나간 스팩 3. 병행이라 둘 다 배제 상태로 남는다.
            log.info("기존 필터만 배제 (KRX 는 보통주): %s",
                     ", ".join(f"{c} {n}" for c, n
                               in list(legacy_only.items())[:15]))

    # ── 휴장일/조회실패 방어 ──
    prev = len(store.active_tickers())
    floor = max(min_expected, int(prev * shrink_tolerance))
    if len(alive) < floor:
        if is_definitely_closed(store, iso):
            log.info("%s 는 휴장일입니다. 마스터를 갱신하지 않습니다.", iso)
        else:
            log.error(
                "종목 목록이 비정상적으로 적습니다 (%d개, 하한 %d). "
                "소스 장애로 판단해 마스터를 갱신하지 않고 기존 %d종목을 "
                "유지합니다. 휴장일로 기록하지 않으므로 다음 실행에서 "
                "다시 시도합니다.", len(alive), floor, prev)
        return 0

    n = store.upsert_tickers(rows)
    dead = store.mark_inactive(alive)
    log.info("마스터 갱신: 활성 %d종목, 비활성 처리 %d종목", n, dead)
    return n


def _refresh_master_pykrx(ds: str, include_preferred: bool
                          ) -> tuple[list[dict], set[str]]:
    """구 경로 폴백. KRX 가 전종목 조회를 다시 열면 이쪽이 살아난다."""
    from .quiet_import import pykrx_stock
    stock = pykrx_stock()

    log.warning("스냅샷 실패 → pykrx 전종목 경로로 폴백 "
                "(현재 KRX 가 막아둔 상태일 수 있음)")
    rows: list[dict] = []
    alive: set[str] = set()
    for market in ("KOSPI", "KOSDAQ"):
        try:
            cap = stock.get_market_cap_by_ticker(ds, market=market)
        except Exception as exc:  # noqa: BLE001
            log.warning("시총 조회 실패 %s: %s", market, exc)
            cap = pd.DataFrame()
        try:
            codes = stock.get_market_ticker_list(ds, market=market)
        except Exception as exc:  # noqa: BLE001
            log.error("종목목록 조회 실패 %s: %s", market, exc)
            continue
        for code in codes:
            code = str(code).zfill(6)
            if not include_preferred and not _is_common_share(code):
                continue
            try:
                name = stock.get_market_ticker_name(code)
            except Exception:  # noqa: BLE001
                name = code
            if not is_tradable_name(name):
                continue
            alive.add(code)
            mc = shares = None
            if not cap.empty and code in cap.index:
                mc = float(cap.loc[code].get("시가총액", float("nan")))
                shares = float(cap.loc[code].get("상장주식수", float("nan")))
            rows.append({"ticker": code, "name": name, "market": market,
                         "sector": None, "market_cap": mc, "shares": shares})
    return rows, alive


def probe_refs(trade_date: str, refs: tuple[str, ...] = REF_TICKERS,
               retries: int = REF_PROBE_RETRIES) -> tuple[str, str]:
    """기준 종목으로 그 날이 거래일인지 독립 판정한다.

    반환 (verdict, detail)

        "TRADING"  하나라도 종가가 있다          -> 거래일 확정
        "CLOSED"   전부 '데이터 없음'으로 응답   -> 휴장일 확정
        "OUTAGE"   하나라도 조회 자체가 실패     -> 아무것도 확정 못 함

    ★ OUTAGE 를 CLOSED 로 접으면 안 된다
    ----------------------------------
    2026-09-08(화) 실측. 21:30 회차가 PC 종료로 밀려 부팅 직후 23:58 에
    catch-up 으로 돌았는데, DNS 가 아직 올라오지 않아 기준 종목 3개가
    전부 예외로 죽었다. 예전 코드는 그것을 '데이터 없음'과 같이 취급해
    정상 거래일을 `non_trading_days` 에 박았고, 그 테이블은 자기학습
    캐시라 이후 update 가 그 날짜를 두 번 다시 요청하지 않았다.
    실패는 답이 아니다. 답이 아닌 것으로 하루를 버리지 않는다.

    빈 응답은 재시도하지 않는다. 같은 답이 온다. 예외만 재시도한다
    (`close_on_status` 가 처리).
    """
    statuses = {t: close_on_status(t, trade_date, retries=retries)[0]
                for t in refs}
    detail = " ".join(f"{k}={v}" for k, v in statuses.items())
    seen = set(statuses.values())
    if "DATA" in seen:
        return "TRADING", detail
    if "ERROR" in seen:
        return "OUTAGE", detail
    return "CLOSED", detail


def load_floor(store, since: str | None = None) -> int:
    """하루치 적재량 하한. 표본이 모자라면 0(=검사 안 함).

    `refresh_master` 가 종목 목록에 거는 가드와 같은 논리를 시세 적재에
    건다. 소스가 반쯤 죽어서 몇십 종목만 넘어오는 날이 '적재 완료'로
    굳으면, flags 가 그 날을 거래일로 믿고 나머지 전 종목을 거래정지로
    오탐한다(2026-09 실측: 스냅샷 883행 -> 37행).
    """
    counts = store.date_counts(since=since)
    if len(counts) < DAY_FLOOR_MIN_SAMPLE:
        return 0
    ordered = sorted(counts.values())
    median = ordered[len(ordered) // 2]
    if median <= 0:
        return 0
    return max(DAY_MIN_EXPECTED, int(median * DAY_SHRINK_TOLERANCE))


def fetch_day(store, trade_date: str, per_ticker_limit: int = 3200,
              throttle: float = 0.3,
              ref_retries: int = REF_PROBE_RETRIES,
              report: dict | None = None) -> int:
    """'특정 일자 전종목' 시세 1판을 받아 적재. 일일 증분 경로.

    trade_date : 'YYYYMMDD'

    ★ 0건의 두 가지 의미를 구분한다
    ------------------------------
    예전 구현은 0건이면 무조건 휴장일로 기록했다. 그런데 KRX 전종목
    엔드포인트가 막히면서(2026-08) 실제 거래일에도 0건이 나온다. 그
    상태로 휴장일에 박아버리면 **그 날짜를 두 번 다시 받지 못한다.**
    스케줄이 매일 도니까 영업일이 하루씩 영구 소실된다.

    그래서 이렇게 판정한다.

        주말/기지정 공휴일        -> 조회하지 않고 생략 (근거 있음)
        기준 종목이 '없다'고 응답 -> 휴장일로 기록 (근거 있음)
        기준 종목 조회가 실패     -> 소스 장애. 기록하지 않는다
        기준 종목은 데이터 있음   -> 거래일. 종목별로 받는다

    기준 종목(삼성전자 등)은 종목별 엔드포인트로 조회한다. 전종목이
    막혀도 이쪽은 동작하므로 '거래일인지'를 독립적으로 판정할 수 있다.
    판정은 `probe_refs()` 에 있다 — '데이터 없음'과 '물어보지 못했음'을
    가르는 것이 이 함수의 전부다.

    report : 호출부에 판정 근거를 돌려줄 dict. 실행에는 영향이 없다.
             {"verdict","detail","rows","floor","path"} 가 채워진다.
    """
    rep = report if report is not None else {}
    rep.update({"verdict": None, "detail": "", "rows": 0,
                "floor": 0, "path": None})
    iso = f"{trade_date[:4]}-{trade_date[4:6]}-{trade_date[6:8]}"

    # ── 1) 근거 있는 휴장일이면 네트워크를 쓰지 않는다 ──
    #    주말 · 공휴일(천문연구원 API / 증시 전용 보완) · non_trading_days.
    #    공휴일 사전 필터가 여기서 프로브를 건너뛰게 한다.
    if is_definitely_closed(store, iso):
        _, why = market_status_reason(store, iso)
        log.info("%s 휴장일 (%s) → 시세 조회·프로브 생략", iso, why)
        store.mark_non_trading_day(iso, why)
        rep.update({"verdict": "CLOSED", "path": "known", "detail": why})
        return 0

    # ── 1-b) 오늘 봉이 아직 미완성이면 묻지 않는다 ──
    #    2026-11-12 13:32 장중 catch-up 이 당일분을 종목별로 2,560종목
    #    헛조회(21분)했다. 저장 단(in_progress_date)에서 전부 버려져 0건이
    #    되자 '소스 장애'로 rc=2 를 냈다. 물어봐도 적재할 수 없는 날짜다.
    now = _now_kst()
    if iso == in_progress_date(now):
        log.info("%s 는 아직 봉이 완성되지 않았습니다 (%02d:%02d) — 조회하지 "
                 "않고 판정 보류", iso, now.hour, now.minute)
        rep.update({"verdict": "PENDING", "path": "in_progress",
                    "detail": f"{now:%H:%M} 장 마감 전"})
        return 0

    # ── 2) 전종목 스냅샷 (요청 1회). 날짜를 반드시 대조한다 ──
    floor = load_floor(store)
    rep["floor"] = floor
    if is_intraday(now, store):
        # 장중 FDR 스냅샷은 오늘 현재가다. 기준 종목 2/3 이 어제 종가와
        # 1원 이내면 대조를 통과해 전 종목 장중값이 지난 날짜로 적재될 수
        # 있다. 장중에는 지난 날짜도 종목별 경로로만 받는다.
        prices = None
        ok, why = False, "장중이라 지난 날짜 스냅샷 경로 생략"
    else:
        prices, _ = market_snapshot()
        ok, why = verify_snapshot_date(prices, trade_date)
    if ok:
        total = store.upsert_cross_section(iso, prices, source="fdr_snapshot")
        log.info("%s 시세 적재 %d건 (스냅샷, %s)", iso, total, why)
        if floor and 0 < total < floor:
            # 소스가 반쯤 살아 있는 상태다. 이 날짜를 완료로 굳히지 않고
            # 종목별 경로로 넘어가 채운다. 부분 적재로 남으면
            # `store.partial_dates()` 가 다음 실행에서 재요청한다.
            log.error("%s 스냅샷 적재 %d건 (하한 %d) — 소스 장애로 판단해 "
                      "종목별 경로로 보완합니다.", iso, total, floor)
        elif total:
            rep.update({"verdict": "TRADING", "path": "snapshot",
                        "rows": total, "detail": why})
            return total
    else:
        log.info("%s 스냅샷 사용 불가: %s", iso, why)

    # ── 3) 그 날이 거래일인지 독립 판정 ──
    verdict, detail = probe_refs(trade_date, retries=ref_retries)
    rep.update({"verdict": verdict, "detail": detail})
    is_weekday = datetime.strptime(trade_date, "%Y%m%d").weekday() < 5

    if verdict == "OUTAGE":
        # 물어보지 못했다. 기록하지 않는다 — 다음 실행에서 다시 시도한다.
        log.error("%s 기준 종목 조회가 재시도 %d회까지 실패했습니다 (%s). "
                  "소스/네트워크 장애로 판단해 휴장일로 기록하지 않습니다. "
                  "다음 실행에서 다시 요청합니다.",
                  iso, ref_retries + 1, detail)
        rep["path"] = "outage"
        return 0

    if verdict == "CLOSED":
        now = _now_kst()
        if iso == now.strftime("%Y-%m-%d") and now.hour < JUDGE_AFTER_HOUR:
            log.warning("%s 는 아직 장 마감 전입니다 (%02d:%02d, 판정 기준 "
                        "%02d:00). 휴장 판정을 보류합니다.",
                        iso, now.hour, now.minute, JUDGE_AFTER_HOUR)
            rep.update({"verdict": "PENDING", "path": "too_early"})
            return 0
        if not is_weekday:
            # 여기까지 올 수 없다(1단계에서 걸러진다). 방어적으로 남긴다.
            log.warning("%s 는 주말입니다 — 1단계에서 걸러졌어야 합니다", iso)
        if is_weekday and not holiday_name(store, iso):
            # 공휴일 테이블에 없는 평일인데 기준 종목이 '데이터 없음'이다.
            # 임시휴장일 수도 있지만 소스 장애일 가능성이 크다. 판정(CLOSED
            # 기록)은 종전 그대로 두고 — 프로브 로직을 약화하지 않는다 —
            # 근거를 남겨 사람이 non_trading_days 를 의심할 수 있게 한다.
            log.warning("%s 공휴일 아님 + 기준 종목 데이터 없음 = 소스 장애 의심. "
                        "임시휴장이 아니라면 non_trading_days 에서 지우고 "
                        "재요청하십시오 (%s)", iso, detail)
            rep["suspect_outage"] = True
        store.mark_non_trading_day(
            iso, f"reference tickers report no data ({detail}, "
                 f"retries={ref_retries + 1})")
        log.info("%s 기준 종목 %s 전부 '데이터 없음' 응답 → 휴장일로 기록 "
                 "(%s)", iso, "/".join(REF_TICKERS), detail)
        rep["path"] = "closed"
        return 0

    # ── 4) 거래일이다. 종목별로 받는다 (느리지만 정확) ──
    codes = list(store.active_tickers())
    if not codes:
        log.error("%s 활성 종목이 없습니다. 먼저 --mode master 를 "
                  "실행하십시오.", iso)
        return 0

    log.warning("%s 전종목 경로가 막혀 종목별 폴백으로 진행합니다 "
                "(%d종목 x %.2fs ≈ %.0f분)",
                iso, min(len(codes), per_ticker_limit), throttle,
                min(len(codes), per_ticker_limit) * throttle / 60)

    total = failed = 0
    for i, code in enumerate(codes[:per_ticker_limit]):
        c = close_on(code, trade_date)
        if c is None:
            failed += 1
        else:
            total += _upsert_one_day(store, code, trade_date, iso)
        time.sleep(throttle + random.random() * 0.1)
        if (i + 1) % 250 == 0:
            log.info("  ... %d/%d 적재 %d 실패 %d",
                     i + 1, min(len(codes), per_ticker_limit), total, failed)

    rep.update({"rows": total, "path": "per_ticker"})
    if total == 0:
        # 기준 종목은 데이터가 있는데 전 종목이 0건이다. 휴장일이 아니라
        # 소스 장애다. 기록하지 않는다.
        log.error("%s 기준 종목은 데이터가 있으나 적재 0건입니다. "
                  "소스 장애로 판단하고 휴장일로 기록하지 않습니다.", iso)
        rep["verdict"] = "OUTAGE"
    elif floor and total < floor:
        log.error("%s 적재 %d건 (하한 %d) — 소스 장애로 판단합니다. "
                  "부분 적재로 남겨 다음 실행에서 재요청합니다. (실패 %d)",
                  iso, total, floor, failed)
        rep["verdict"] = "OUTAGE"
    else:
        log.info("%s 시세 적재 %d건 (종목별 폴백, 실패 %d)",
                 iso, total, failed)
    return total


def _upsert_one_day(store, ticker: str, trade_date: str, iso: str) -> int:
    """종목 1개의 특정 거래일 1행을 적재."""
    from .quiet_import import pykrx_stock
    stock = pykrx_stock()
    try:
        df = stock.get_market_ohlcv(trade_date, trade_date, ticker)
    except Exception:  # noqa: BLE001
        return 0
    if df is None or df.empty:
        return 0
    need = ("시가", "고가", "저가", "종가", "거래량")
    if any(c not in df.columns for c in need):
        return 0
    try:
        if float(df["거래량"].iloc[-1]) <= 0:
            return 0
    except (IndexError, ValueError, TypeError):
        return 0
    # pykrx 종목별 조회(adjusted=True)는 네이버 차트를 읽는다.
    return store.upsert_prices(ticker, df.tail(1), source="naver")


def backfill_one(store, ticker: str, days: int = 420,
                 throttle: float = 0.35) -> int:
    """종목 1개 히스토리 적재. 최초 1회용.

    2,800종목 × 0.35초 ≈ 17분. 중간에 끊겨도 backfill_state 체크포인트로
    다음 실행에서 이어서 진행된다.
    """
    from .quiet_import import pykrx_stock
    stock = pykrx_stock()

    # KST 기준. UTC 호스트에서 datetime.now() 를 쓰면 조회 종료일이 하루
    # 뒤처져 최신 봉이 조용히 빠진다.
    end = _now_kst()
    start = end - timedelta(days=int(days * 1.7))
    for attempt in range(3):
        try:
            df = stock.get_market_ohlcv(start.strftime("%Y%m%d"),
                                        end.strftime("%Y%m%d"), ticker)
            if df is None or df.empty:
                store.mark_backfilled(ticker, 0)
                return 0
            need = ("시가", "고가", "저가", "종가", "거래량")
            if any(c not in df.columns for c in need):
                store.mark_backfilled(ticker, 0)
                return 0
            df = df[df["거래량"] > 0]
            n = store.upsert_prices(ticker, df.tail(days))
            store.mark_backfilled(ticker, n)
            time.sleep(throttle + random.random() * 0.15)
            return n
        except Exception as exc:  # noqa: BLE001
            wait = 2 ** attempt + random.random()
            log.warning("백필 실패 %s (%d/3): %s → %.1fs 대기",
                        ticker, attempt + 1, exc, wait)
            time.sleep(wait)
    return 0


def trading_value(df: pd.DataFrame) -> pd.Series:
    """일별 거래대금(원). 저장된 값이 있는 날은 그 값, 빈 날은 종가 x 거래량.

    **날짜 단위로 채운다.** 종목별 수집 경로는 거래대금을 주지 않아 `prices.amt` 는
    대부분의 날이 비어 있다(전종목 스냅샷으로 받은 날과 KRX 확정값으로 채운 날만 있다).
    '값이 하나라도 있으면 저장된 값만 쓴다'로 가르면 20일 평균이 그 며칠의 평균이 되고,
    최근 20봉에 저장된 값이 하나도 없으면 전 종목이 탈락한다 — 2026-10-28 과
    11-26~27 에 스캔 대상이 53종목으로 줄어 추천이 0건이었다.
    """
    approx = df["종가"] * df["거래량"]
    return df["거래대금"].fillna(approx) if "거래대금" in df.columns else approx


def liquidity_filter(store, tickers: dict, min_amt_20d: float = 5e8,
                     min_bars: int = 120, until=None) -> dict:
    """유동성/데이터 하한 필터.

    20일 평균 거래대금 5억 미만은 슬리피지가 커서 실전 진입이 불가능하다.
    거래대금이 빈 날은 종가×거래량으로 근사한다(`trading_value` — 날짜 단위).
    until : 그 날짜(포함)까지의 봉만 본다. None 이면 최신까지(운영 경로).
    """
    keep: dict = {}
    cut = None if until is None else pd.Timestamp(str(until))
    for code, name in tickers.items():
        df = store.load_ohlcv(code, days=max(min_bars, 40) if cut is None else 4000)
        if df is not None and cut is not None:
            df = df[df.index <= cut].tail(max(min_bars, 40))
        if df is None or len(df) < min_bars:
            continue
        amt = trading_value(df).tail(20).mean()
        if pd.notna(amt) and amt >= min_amt_20d:
            keep[code] = name
    return keep


def avg_trading_value(store, ticker: str, until=None,
                      days: int = 20) -> float | None:
    """기준일(until, 포함)까지 days 거래일 평균 거래대금(원). 모르면 None.

    거래대금이 비어 있는 날은 종가 x 거래량으로 채운다(`trading_value` —
    liquidity_filter 와 같은 함수). 표시용이다 — 스캔 대상 선정은 liquidity_filter 가 한다.
    """
    df = store.load_ohlcv(ticker, days=int(days) + 10)
    if df is None or df.empty:
        return None
    if until is not None:
        df = df[df.index <= pd.Timestamp(str(until))]
    tail = df.tail(int(days))
    if tail.empty:
        return None
    v = float(trading_value(tail).mean())
    return v if pd.notna(v) else None


# 업종 컬럼이 있는 FDR 상장목록. 순서가 우선순위다.
#
# 2026-08 실측: `StockListing("KRX")` 에는 업종 컬럼이 **없다**.
#   KRX       Code ISU_CD Name Market Dept Close ... Marcap Stocks MarketId
#   KRX-DESC  Code Name Market Sector Industry Products ListingDate ...
#
# 그동안 KRX 만 조회해서 매번 "업종 컬럼 없음" 경고를 내고 0을 반환했고,
# 그 결과 전 종목 sector 가 NULL 이라 추천 10선의 섹터 분산 제한
# (per_sector=2) 이 조용히 비활성 상태였다. `sec and ...` 조건이라
# 에러 없이 통과해서 아무도 몰랐다.
SECTOR_LISTINGS: tuple[str, ...] = ("KRX-DESC", "KRX")
SECTOR_CODE_COLS = ("Code", "Symbol", "종목코드")

# **`Industry` 가 1순위다. `Sector` 는 업종이 아니다.**
#
# 이름이 헷갈리는데 KRX-DESC 의 `Sector` 는 코스닥 **소속부**다
# (`KRX` 목록의 `Dept` 와 같은 값). 2026-08-27 실측 분포:
#
#   Sector    9종      중견기업부 513 / 우량기업부 466 / 벤처기업부 343 /
#                      기술성장기업부 256 / 관리종목(소속부없음) 122 / ...
#   Industry  158종    소프트웨어 개발 및 공급업 191 / 특수 목적용 기계
#                      제조업 169 / 전자부품 제조업 136 / ...
#
# 소속부를 섹터로 쓰면 분산 제한이 엉뚱하게 걸린다. '우량기업부' 안에는
# 반도체와 제약과 은행이 같이 있는데 `per_sector=2` 가 그 셋을 서로
# 경쟁시킨다. 게다가 관리종목·투자주의환기는 섹터가 아니라 배제 플래그다.
SECTOR_NAME_COLS = ("Industry", "업종", "Sector")


def sector_source(listings: tuple[str, ...] = SECTOR_LISTINGS) -> dict:
    """업종을 실제로 주는 상장목록을 찾는다. 조회 결과를 근거로 낸다.

    반환: {"listing","code_col","sector_col","rows","tried":[...]}
    못 찾으면 listing 이 None 이다.
    """
    rep: dict = {"listing": None, "code_col": None, "sector_col": None,
                 "rows": 0, "tried": []}
    try:
        import FinanceDataReader as fdr
    except Exception as exc:  # noqa: BLE001
        rep["error"] = f"FinanceDataReader 임포트 실패: {exc}"
        return rep

    for name in listings:
        try:
            lst = fdr.StockListing(name)
        except Exception as exc:  # noqa: BLE001
            rep["tried"].append({"listing": name,
                                 "error": f"{type(exc).__name__}: {exc}"[:120]})
            continue
        cols = list(lst.columns)
        code_col = next((c for c in SECTOR_CODE_COLS if c in cols), None)
        sec_col = next((c for c in SECTOR_NAME_COLS if c in cols), None)
        rep["tried"].append({"listing": name, "cols": cols[:12],
                             "code_col": code_col, "sector_col": sec_col})
        if code_col and sec_col:
            rep.update({"listing": name, "code_col": code_col,
                        "sector_col": sec_col, "rows": int(len(lst)),
                        "_frame": lst})
            return rep
    return rep


def fill_sectors(store) -> int:
    """업종 정보 보강. 추천 10선의 섹터 편중을 막는 데 쓴다.

    pykrx 에는 업종 API 가 없어서 FinanceDataReader 의 상장목록을 쓴다.
    업종 컬럼이 있는 목록을 순서대로 찾는다 (`SECTOR_LISTINGS` 주석 참조).
    전부 실패하면 섹터 없이 진행하고, 그 경우 섹터 분산 제한만 비활성된다.
    그 사실을 로그에 명시한다 — 조용히 비활성되면 아무도 모른다.
    """
    rep = sector_source()
    lst = rep.pop("_frame", None)
    if lst is None:
        log.warning("업종 정보를 주는 상장목록이 없습니다. 섹터 분산 제한 "
                    "비활성. 시도: %s", rep.get("tried") or rep.get("error"))
        return 0

    code_col, sec_col = rep["code_col"], rep["sector_col"]
    log.info("업종 출처 %s (%s / %s) · %d행",
             rep["listing"], code_col, sec_col, rep["rows"])

    existing = store.active_tickers()
    rows = []
    for _, r in lst[[code_col, sec_col]].dropna().iterrows():
        code = str(r[code_col]).zfill(6)
        if code in existing:
            rows.append({"ticker": code, "name": existing[code],
                         "sector": str(r[sec_col])[:40]})
    if rows:
        store.upsert_tickers(rows)
    cov = len(rows) / max(1, len(existing)) * 100.0
    log.info("업종 정보 %d/%d종목 반영 (%.1f%%)", len(rows), len(existing), cov)
    if cov < 50.0:
        log.warning("업종 커버리지가 %.1f%% 입니다. 섹터 분산 제한이 "
                    "대부분의 종목에 걸리지 않습니다.", cov)
    return len(rows)
