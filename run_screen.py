# -*- coding: utf-8 -*-
"""배치 실행부.

최초 구축 (한 번만, 20~40분)
  python run_screen.py --mode master        # 전종목 마스터 + 업종
  python run_screen.py --mode backfill      # 히스토리 적재 (중단되면 재실행)

매일
  python run_screen.py --mode update        # 당일 시세 증분 (요청 2회)
  python run_screen.py --mode flags         # 배제 플래그 갱신 (청산 계층 0)
  python run_screen.py --mode daily         # 전종목 스캔 + 추천 10선 발송

다음 날 아침 (08:00 이후, 수동)
  python run_screen.py --mode reconcile     # 전 거래일 시세를 KRX 확정값으로 보정
  python run_screen.py --mode reconcile --date 2026-09-15

매일 (뉴스)
  python run_screen.py --mode news            # 수집 + 정리만 (발송 없음)
  python run_screen.py --mode brief-morning   # 아침 브리핑 (개장 전)
  python run_screen.py --mode brief-evening   # 저녁 뉴스 정리

매주 금요일
  python run_screen.py --mode weekly        # 누적 데이터 주간 분석
  python run_screen.py --mode brief-weekly  # 주간 뉴스 테마 부침

포지션 / 청산
  python run_screen.py --mode pos-open --ticker 329180 --qty 100 --price 455500
  python run_screen.py --mode pos-list
  python run_screen.py --mode exits           # 청산 판정 + 발송 (매일)
  python run_screen.py --mode fill --log-id 3 --fill-price 452000
  python run_screen.py --mode pos-close --id 1

수시
  python run_screen.py --mode fib           # 피보 0.618 이하 목록
  python run_screen.py --mode flash         # 아침 즉시 속보

모든 모드에 --dry-run 을 붙이면 텔레그램 대신 콘솔로 출력한다.

설정
----
저장소 루트의 `.env` 를 자동으로 읽는다 (`--env-file` 로 경로 변경).
이미 설정된 OS 환경변수가 `.env` 보다 우선한다. 키 목록은 `.env.example`
과 `stocknews/env.py` 의 KNOWN_KEYS 를 참조.
  필수  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
  선택  DART_API_KEY, KIWOOM_APP_KEY, KIWOOM_APP_SECRET, KRX_CREDIT_BLD,
        KRX_API_KEY (reconcile · master 의 종목기본정보 필터)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from stocknews import config as _cfg
from stocknews.config import DEFAULT
from stocknews.data import krx_daily_prices
from stocknews.daily import run_daily, scan_all, select_recommendations
from stocknews.dividend_calendar import (build_dividend_report,
                                         report_send_allowed)
from stocknews.dividend_data import (collect_dividends, dart_key_present,
                                     latest_fiscal_year)
from stocknews.env import load_env
from stocknews.exits import run_exits, stop_price_for
from stocknews.backtest import (BacktestConfig, control_random, control_rsi,
                                attach_regime, exits_vs_hold, score_context,
                                backtest_candidates, finish_events,
                                score_rows, simulate_exit_rules,
                                summarize, summarize_exits, sweep_thresholds)
from stocknews.events import fmt_cell, load_index_history, trading_calendar
from stocknews.flags import (flag_summary, refresh_credit,
                             refresh_credit_chain, refresh_flags)
from stocknews import kiwoom_rest
from stocknews.kiwoom import CREDIT_CSV as KIWOOM_CREDIT_CSV
from stocknews.kiwoom import build_plan as kiwoom_plan
from stocknews.kiwoom import check_environment as kiwoom_env
from stocknews.kiwoom import estimate_seconds as kiwoom_estimate
from stocknews.kiwoom import write_credit_csv
from stocknews.krx_credit import diagnose as krx_diagnose
from stocknews.krx_credit import refresh_credit_auto
from stocknews.joblock import JobLock, clear_locks
from stocknews.notify import TelegramNotConfigured, now_kst
from stocknews.reconcile import ReconcileRefused, date_refusal, reconcile_day
from stocknews.trading_day import (is_definitely_closed, market_status,
                                   news_window_hours, should_scan_intraday)
from stocknews.news import process_and_store, theme_shift
from stocknews.news_freq import collect_news_freq
from stocknews.news_sources import collect_all
from stocknews.notify import (AlertGate, reco_send_allowed,  # noqa: F401
                             reco_send_dow_label, send_album, send_telegram)
from stocknews.renderer import (render_daily_holdings, render_detail,
                                render_dividend_report,
                                render_evening_brief, render_exit_alert,
                                render_exit_digest, render_fib_list,
                                render_morning_brief, render_news_weekly,
                                render_positions, render_reco_missing,
                                render_reco_stored,
                                render_reconcile, render_top10,
                                render_weekly)
from stocknews.regime import with_banner as with_regime_banner
from stocknews.screener import screen_one
from stocknews.store import Store
from stocknews.universe import (avg_trading_value, backfill_one, fetch_day,
                                fill_sectors, liquidity_filter, refresh_master)
from stocknews.weekly import weekly_report

# 로그는 stderr 와 파일에 동시에 쓴다. stdout 은 --json 결과 전용이어야
# 에이전트가 파싱할 수 있으므로 절대 쓰지 않는다.
#
# 파일이 필요한 이유: 발송 실패 같은 사건은 그것이 일어난 밤에는 아무도
# 안 보고, 며칠 뒤에야 "그때 왜 안 왔지"로 되돌아온다. 콘솔 스크롤백은
# 그때 이미 없다.
LOG_DIR = Path("logs")
LOG_RETENTION_DAYS = 30
# 우리가 만든 일자 로그만 고른다. 이 디렉터리에는 nightly.py 가 만드는
# 잡별 로그(daily.log, brief-morning_20260909.log ...)도 함께 살고 있어서,
# 정리 대상을 이 접두어로 좁히지 않으면 남의 파일을 지운다.
_LOG_GLOB = "stocknews_*.log"


def _log_path(day=None) -> Path:
    return LOG_DIR / f"stocknews_{(day or now_kst().date()):%Y%m%d}.log"


def _prune_logs(keep_days: int = LOG_RETENTION_DAYS) -> list[str]:
    """보존 기간이 지난 일자 로그를 지운다. 지운 파일명을 돌려준다.

    이름에서 날짜를 못 읽는 파일은 건드리지 않는다. mtime 이 아니라
    파일명의 날짜로 판단하는 이유는, 복사·동기화로 mtime 이 갱신된
    오래된 로그가 영원히 남는 일을 막기 위해서다.
    """
    cutoff = now_kst().date() - timedelta(days=keep_days)
    removed: list[str] = []
    try:
        paths = sorted(LOG_DIR.glob(_LOG_GLOB))
    except OSError:
        return removed
    for p in paths:
        stem = p.name[len("stocknews_"):-len(".log")]
        try:
            day = datetime.strptime(stem, "%Y%m%d").date()
        except ValueError:
            continue          # 규칙에 안 맞는 이름은 우리 것이 아니다
        if day < cutoff:
            try:
                p.unlink()
                removed.append(p.name)
            except OSError:
                pass          # 정리 실패가 배치를 막으면 안 된다
    return removed


def _setup_logging() -> None:
    """stderr + 일자 파일. 파일을 못 열어도 배치는 계속한다."""
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(_log_path(), encoding="utf-8"))
    except OSError as exc:
        # 로그를 못 쓴다고 배치를 죽이지는 않는다. 다만 조용히 넘기면
        # 파일이 없는 이유를 나중에 알 수 없으므로 stderr 에는 남긴다.
        # (_say 는 아직 정의 전이고 SUMMARY 도 비어 있다. 여기서는
        #  stderr 가 유일한 정답이므로 직접 고른다.)
        msg = f"[run] 파일 로깅 비활성 ({exc}) — stderr 로만 기록합니다"
        print(msg, file=sys.stderr)
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s [%(levelname)s] %(message)s")


_setup_logging()
log = logging.getLogger("run")

# ── 종료 코드 규약 (Hermes 가 이 값으로 재시도/알림을 판단한다) ──
EXIT_OK = 0            # 정상
EXIT_FAIL = 1          # 예외 또는 치명적 실패
EXIT_PARTIAL = 2       # 부분 실패 (실패율 임계 초과) — 알림 대상
EXIT_LOCKED = 3        # 다른 잡 실행 중 — 재시도 대상
EXIT_PRECOND = 4       # 전제조건 미충족 (마스터/시세/설정 없음)
EXIT_USAGE = 64        # 인자 오류. argparse 기본값 2 는 EXIT_PARTIAL 과
                       # 충돌하므로 EX_USAGE(64) 로 옮긴다.


class _Parser(argparse.ArgumentParser):
    """인자 오류를 exit 64 로 낸다.

    argparse 는 기본적으로 exit 2 를 쓰는데, 그건 우리 규약의
    '부분 실패'와 같은 값이다. 에이전트가 '오타'와 '스캔 실패 다수'를
    구분할 수 없게 되므로 분리한다.
    """

    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"{self.prog}: error: {message}", file=sys.stderr)
        raise SystemExit(EXIT_USAGE)

# 스캔 실패율이 이 비율을 넘으면 부분 실패로 본다.
PARTIAL_FAIL_RATIO = 0.10

# DB 를 쓰는 모드. 락으로 직렬화한다. 읽기 전용 조회는 제외.
_WRITE_MODES = {"master", "backfill", "update", "flags", "credit",
                "credit-kiwoom", "collect-dividends", "dividend-report",
                "daily", "exits", "news", "brief-morning", "brief-evening",
                "flash", "dispute-watch", "pos-open", "fill", "pos-close", "holidays",
                "reconcile", "reco-events-backfill", "regime-backfill",
                "paper", "risk-backfill", "amt-backfill",
                "indicators-backfill", "hurst-backfill"}
# backtest 는 읽기 전용이지만 오래 걸린다. 락을 잡으면 그동안 daily 가
# 막히므로 제외한다. credit-probe 도 조회만 한다.

SUMMARY: dict = {}     # --json 출력용. 각 모드가 여기에 결과를 적는다.


def _out():
    """사람이 읽는 보고문을 낼 스트림.

    `--json` 일 때 stdout 은 JSON 한 줄 전용이다. AGENTS.md 가 그렇게
    규정하고 에이전트가 그걸 파싱한다. 사람용 출력이 섞이면
    `ConvertFrom-Json` 이 깨진다. 그래서 --json 이면 stderr 로 보낸다.
    """
    return sys.stderr if SUMMARY.get("_json") else sys.stdout


def _say(*args, **kwargs) -> None:
    """print 대체. 모드 핸들러는 맨 print 를 쓰지 말고 이것을 쓴다."""
    kwargs.setdefault("file", _out())
    print(*args, **kwargs)


def _emit(text: str, dry: bool) -> bool | None:
    """발송. 반환: 실발송이면 한 명 이상 받았는가(bool), dry-run 이면 None."""
    if dry:
        # --json 과 함께 쓸 때 stdout 을 오염시키지 않도록 stderr 로 보낸다.
        out = _out()
        print("=" * 62, file=out)
        print(text, file=out)
        print("=" * 62, file=out)
        SUMMARY["messages"] = SUMMARY.get("messages", 0) + 1
        return None
    # 발송 실패를 성공으로 집계하면 무음 장애를 알아챌 수 없다.
    report = send_telegram(text)
    SUMMARY["messages"] = SUMMARY.get("messages", 0) + 1
    if report:
        log.info("텔레그램 발송 완료 (%d자 · 수신자 %d명)",
                 len(text), report.sent)
        return True
    # 수신자별 상세를 남긴다. 개수만 세면 "두 명 중 누가 못 받았나"를
    # 알 수 없고, 그게 바로 알아야 하는 정보다.
    SUMMARY["send_failed"] = (SUMMARY.get("send_failed", 0)
                              + len(report.failures))
    SUMMARY.setdefault("send_failures", []).extend(report.as_dicts())
    log.error("텔레그램 %s (%d자 · 성공 %d명)",
              report.summary(), len(text), report.sent)
    return report.sent > 0


def _signal_alert(where: str, errors, dry: bool) -> None:
    """[S] 신호 기능(눌림목·분쟁 공시·반토막·첫 보도) 오류 한 줄 — **관리자 채팅에만**.

    신호 기능은 기록·표시 전용이라 실패해도 스캔·recos 기록·브리핑 발송은 정상으로
    끝난다. 그 사실과 실패한 부분만 알린다. 알림 자체가 실패해도 조용히 넘어간다.
    """
    errs = [str(e) for e in (errors or []) if e]
    if not errs:
        return
    SUMMARY.setdefault("signal_errors", []).append({"where": where, "errors": errs})
    msg = (f"⚠ 신호 기능 오류 ({where}) — 스캔·추천 기록·발송은 정상입니다 · "
           + " / ".join(errs))[:600]
    log.error("%s", msg)
    try:
        _emit_admin(msg, dry)
    except Exception as exc:  # noqa: BLE001 - 알림 실패가 잡을 죽이면 안 된다
        log.warning("신호 기능 오류 알림 실패 (%s)", type(exc).__name__)


def _partial(ok: int, failed: int) -> bool:
    """실패율이 임계를 넘었는지. 넘으면 exit 2 로 알린다."""
    total = ok + failed
    if total == 0:
        return False
    return (failed / total) > PARTIAL_FAIL_RATIO


# ── 실행 이력용 카운트 해석 ──
# 모드마다 '몇 건 처리했나'를 다른 키로 보고한다. runs 테이블은 두 칸
# (ok/failed)뿐이므로 여기서 한 번만 접는다. 순서가 우선순위다.
_OK_KEYS = ("ok", "scanned", "stored", "written", "picks", "decisions",
            "parsed", "messages", "total", "categories")
_FAIL_KEYS = ("failed", "empty")


def _run_counts(rc: int) -> tuple[int, int]:
    """SUMMARY 에서 runs 테이블용 (ok, failed) 를 뽑는다.

    카운트를 보고하지 않는 모드(pos-close 등)는 성공 1건 / 실패 1건으로
    센다. 0/0 으로 남기면 '돌았지만 아무것도 안 했다'와 '안 돌았다'가
    구분되지 않는다.
    """
    ok = failed = None
    for k in _OK_KEYS:
        v = SUMMARY.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            ok = int(v)
            break
    for k in _FAIL_KEYS:
        v = SUMMARY.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            failed = int(v)
            break
    if ok is None and failed is None:
        return (1, 0) if rc == EXIT_OK else (0, 1)
    return int(ok or 0), int(failed or 0)


def _pad(text, width: int, align: str = "<") -> str:
    """한글을 섞은 표를 맞춘다.

    파이썬의 `{:<16}` 은 **글자 수**로 채운다. 한글은 콘솔에서 두 칸을
    차지하므로 헤더가 한글이면 표가 어긋난다. 동아시아 전각 폭을 세서
    실제 표시 폭으로 맞춘다.
    """
    s = str(text)
    w = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)
    fill = " " * max(0, width - w)
    return (s + fill) if align == "<" else (fill + s)


def _run_note(rc: int) -> str:
    """runs.note 에 남길 한 줄. 사람이 이력만 보고 원인을 짚을 수 있게."""
    bits = [f"rc={rc}"]
    for k in ("trade_date", "reason", "error", "locked_by", "window",
              "send_failed", "skipped"):
        v = SUMMARY.get(k)
        if v not in (None, "", False):
            bits.append(f"{k}={str(v)[:80]}")
    # [G] 수집 회차면 소스별 건수 (news_health 가 이 칸으로 연속 0건을 센다)
    ns = SUMMARY.get("news_sources")
    if isinstance(ns, dict):
        from stocknews.news_health import NOTE_KEY, format_counts
        bits.append(f"{NOTE_KEY}={format_counts(ns)}")
    return " ".join(bits)


# ────────────────────────── 모드 구현 ──────────────────────────
def mode_master(store: Store, args) -> int:
    rep: dict = {}
    refresh_master(store, include_preferred=args.include_preferred,
                   report=rep)
    SUMMARY["universe_filter"] = {
        "krx_filter": rep.get("krx_filter"),
        "krx_info": rep.get("krx_info"),
        "krx_only_excluded": len(rep.get("krx_only_excluded") or {}),
        "legacy_only_excluded": rep.get("legacy_only_excluded"),
    }
    sectors = fill_sectors(store)
    n = len(store.active_tickers())
    cov = store.sector_coverage()
    log.info("활성 종목 %d개 · 업종 %d/%d (%.1f%%, %d업종)",
             n, cov["with_sector"], cov["active"], cov["pct"], cov["sectors"])
    SUMMARY.update({"active_tickers": n, "sectors_filled": sectors,
                    "sector_coverage": cov})
    # 섹터가 비면 추천 10선의 분산 제한이 조용히 꺼진다. 에러가 아니므로
    # 보고에 남겨야 사람이 알아챈다.
    if cov["pct"] < 50.0:
        log.warning("업종 커버리지 %.1f%% — 추천 섹터 분산 제한이 대부분 "
                    "적용되지 않습니다.", cov["pct"])
    # 마스터가 비면 이후 전부가 무의미하다. 조회 실패를 성공으로 보고하면
    # 에이전트가 다음 단계로 넘어가 더 큰 혼란이 생긴다.
    return EXIT_OK if n > 0 else EXIT_FAIL


def mode_backfill(store: Store, args) -> int:
    """히스토리 적재. 체크포인트 기반으로 재개 가능하다."""
    started = datetime.now()
    tickers = store.active_tickers()
    if not tickers:
        # 순서가 틀린 것이다. exit 1 로 내면 에이전트가 3회 재시도하는데
        # master 를 돌리지 않는 한 영원히 실패한다. 전제조건으로 분류한다.
        log.error("종목 마스터가 비어 있습니다. --mode master 를 먼저 "
                  "실행하십시오.")
        return EXIT_PRECOND

    done = store.backfill_done()
    todo = [t for t in tickers if t not in done]
    if args.limit:
        todo = todo[: args.limit]
    log.info("백필 대상 %d종목 (완료 %d / 전체 %d)",
             len(todo), len(done), len(tickers))

    ok = fail = 0
    for i, code in enumerate(todo, 1):
        n = backfill_one(store, code, days=args.days, throttle=args.throttle)
        if n > 0:
            ok += 1
        else:
            fail += 1
        if i % 100 == 0:
            elapsed = (datetime.now() - started).total_seconds()
            rate = i / max(elapsed, 1)
            eta = (len(todo) - i) / max(rate, 1e-6) / 60
            log.info("  %d/%d 적재 (성공 %d, 빈값 %d) · 잔여 약 %.0f분",
                     i, len(todo), ok, fail, eta)

    # runs 기록은 main() 이 전 모드에 대해 한 번만 남긴다. 여기서 또
    # 부르면 backfill 만 이력이 두 줄씩 생겨 집계가 틀어진다.
    bars = store.bar_count(120)
    log.info("백필 완료: 성공 %d / 빈값 %d · 120봉 이상 확보 %d종목",
             ok, fail, bars)
    remaining = len(store.active_tickers()) - len(store.backfill_done())
    SUMMARY.update({"ok": ok, "empty": fail, "with_120_bars": bars,
                    "remaining": max(0, remaining)})
    if remaining > 0:
        log.info("남은 종목 %d개 — 같은 명령을 다시 실행하면 이어서 받습니다",
                 remaining)
    return EXIT_OK


def mode_update(store: Store, args) -> int:
    """당일(또는 최근 누락일) 시세 증분 적재.

    PC/서버가 며칠 꺼져 있었어도 빠진 거래일을 자동으로 메운다.
    """
    started = now_kst()
    since = (started - timedelta(days=args.catchup + 5)).strftime("%Y-%m-%d")
    # 부분 적재일은 '아직 안 받은 날'로 취급해 다시 요청한다. 행이 1개라도
    # 있으면 완료로 보던 예전 조건이 2026-09 의 구멍 4일을 영구화했다.
    have = store.complete_dates(since=since)
    partial = store.partial_dates(since=since)
    if partial:
        log.warning("부분 적재 %d일 재요청: %s", len(partial),
                    ", ".join(f"{d}({n}종목)"
                              for d, n in sorted(partial.items())))
    SUMMARY["partial_refetch"] = dict(sorted(partial.items()))
    # 이미 휴장일로 확인된 날짜는 다시 요청하지 않는다. 이게 없으면
    # 공휴일을 catchup 기간 내내 매번 재요청한다(0건이라 have 에 안 들어감).
    holidays = store.known_non_trading_days(since=since)
    total, skipped = 0, 0
    # 날짜별 판정 근거. '적재 0건'이 휴장인지 장애인지를 구분해서 위로
    # 올린다. 이게 없으면 nightly 가 소스 장애를 '실패 없음'으로 보고한다.
    outages: list[str] = []
    marked: list[str] = []
    pending: list[str] = []
    for back in range(args.catchup, -1, -1):
        day = started - timedelta(days=back)
        if day.weekday() >= 5:            # 토/일
            continue
        ds = day.strftime("%Y-%m-%d")
        if ds in have:
            continue
        if ds in holidays:
            skipped += 1
            continue
        rep: dict = {}
        n = fetch_day(store, day.strftime("%Y%m%d"), report=rep)
        total += n
        verdict = rep.get("verdict")
        if verdict == "OUTAGE":
            outages.append(ds)
        elif verdict == "PENDING":
            pending.append(ds)
        elif verdict == "CLOSED" and rep.get("path") == "closed":
            marked.append(ds)
        if n:
            time.sleep(0.6)
    if skipped:
        log.info("알려진 휴장일 %d일 건너뜀", skipped)
    if marked:
        log.info("휴장일로 새로 기록: %s", ", ".join(marked))
    if pending:
        log.info("장 마감 전이라 판정 보류: %s", ", ".join(pending))
    SUMMARY["holidays_skipped"] = skipped
    last = store.last_price_date()
    log.info("증분 적재 %d건 · 최신 거래일 %s", total, last)
    SUMMARY.update({"rows": total, "last_price_date": last,
                    "source_outage": outages,
                    "marked_non_trading": marked,
                    "judge_pending": pending})
    if not total and not have:
        # 시세가 하나도 없다. backfill 이 선행돼야 한다.
        return EXIT_PRECOND
    if outages:
        # **성공으로 끝내지 않는다.** 거래일인데 시세를 못 받은 것은
        # 조용히 넘어가면 안 되는 상태다. 휴장일로 기록하지 않았으니
        # 다음 실행이 다시 요청하지만, 그 사실이 사람에게 보여야 한다.
        log.error("소스 장애로 적재하지 못한 거래일 %d일: %s — 휴장일로 "
                  "기록하지 않았으므로 다음 실행에서 다시 요청합니다.",
                  len(outages), ", ".join(outages))
        return EXIT_PARTIAL
    return EXIT_OK


def _reconcile_target(store: Store, args, now: datetime | None = None) -> str:
    """보정 기준일 'YYYY-MM-DD'. --date 가 없으면 **이미 공개된** 마지막 거래일.

    주말·공휴일·기록된 휴장일만 건너뛴다. 미확인 평일은 거래일로 본다 —
    KRX 가 빈 응답을 주면 그때 판정한다.

    KRX 는 D일분을 익영업일 `KRX_PUBLISH_HOUR`(08:00) 에 연다. 21:30
    nightly 면 전 거래일이 그대로 기준일이다. 자정을 넘겨 뜬 catch-up
    (예: 화 00:30 에 뜬 월요일 회차)은 '전 거래일'(월)이 아직 미공개라
    그 앞날(금)을 고른다 — 그 회차가 원래 확정했어야 할 날이다.
    """
    if args.date:
        raw = str(args.date).strip().replace("-", "")
        return datetime.strptime(raw, "%Y%m%d").strftime("%Y-%m-%d")
    now = now or now_kst()
    publish_hour = int(getattr(_cfg, "KRX_PUBLISH_HOUR", 8))

    def _open(d) -> bool:
        return not is_definitely_closed(store, d.isoformat())

    day = now.date()
    first = None
    for _ in range(21):
        day -= timedelta(days=1)
        if not _open(day):
            continue
        first = first or day
        pub = day + timedelta(days=1)
        for _ in range(14):
            if _open(pub):
                break
            pub += timedelta(days=1)
        if datetime(pub.year, pub.month, pub.day, publish_hour) <= now:
            return day.isoformat()
    return (first or now.date() - timedelta(days=1)).isoformat()


def mode_reconcile(store: Store, args) -> int:
    """전 거래일 시세를 KRX 오픈API 확정값으로 보정한다. **시세만.**

    21:30 nightly 는 pykrx 로 잠정 적재한다(KRX 는 익영업일 08:00 에야
    당일분을 연다). 이 모드가 다음 날 그 값을 정본으로 덮어쓰고 차이를
    price_diffs 에 남긴다. scans · recos 는 다시 만들지 않는다.

    종료 코드
      0   보정 완료 · 또는 휴장일이라 할 일 없음
      1   KRX 호출 실패 / 한 시장만 응답
      4   KRX_API_KEY 없음 · 거래일인데 아직 미공개(익영업일 08:00 전)
          · 수정주가 의심으로 중단 (아무것도 쓰지 않음)
      64  RECONCILE_MIN_DATE 이전 날짜 (백필 수정주가 구간, KRX 도 부르지 않음)
    """
    iso = _reconcile_target(store, args)
    bas_dd = iso.replace("-", "")
    SUMMARY["trade_date"] = iso

    why = date_refusal(iso)
    if why:
        log.error("보정 거부: %s", why)
        SUMMARY.update({"reason": "before_min_date", "refused": why})
        return EXIT_USAGE

    rep: dict = {}
    krx = krx_daily_prices(bas_dd, report=rep)
    SUMMARY["krx"] = {"status": rep.get("status"), "rows": rep.get("rows"),
                      "elapsed_sec": rep.get("elapsed_sec")}
    if krx is None:
        status = rep.get("status")
        if status == "NOKEY":
            SUMMARY["reason"] = "no_api_key"
            return EXIT_PRECOND
        if status == "EMPTY":
            if (is_definitely_closed(store, iso)
                    or store.is_known_non_trading(iso)):
                log.info("%s 휴장일 — 보정할 시세가 없습니다", iso)
                SUMMARY["reason"] = "closed"
                return EXIT_OK
            log.warning("%s KRX 미공개 — 익영업일 08:00 이후에 다시 "
                        "실행하십시오 (미등록 휴장일일 수도 있음)", iso)
            SUMMARY["reason"] = "not_published"
            return EXIT_PRECOND
        SUMMARY["reason"] = str(status).lower()
        SUMMARY["error"] = rep.get("error")
        return EXIT_FAIL

    try:
        res = reconcile_day(store, iso, krx,
                            universe=set(store.active_tickers()))
    except ReconcileRefused as exc:
        log.error("보정 중단: %s", exc.reason)
        SUMMARY.update({"reason": exc.code, "refused": exc.reason,
                        **exc.detail})
        _fill_amt(store, iso, krx)        # 거래대금은 수정주가와 무관 — 중단돼도 채운다
        return EXIT_PRECOND
    _fill_amt(store, iso, krx)
    SUMMARY.update({k: v for k, v in res.items()
                    if k not in ("warnings", "missing_in_krx",
                                 "halted_in_krx", "skipped_split")})
    SUMMARY.update({"warn_count": len(res["warnings"]),
                    "warn_top": [list(w) for w in res["warnings"][:10]],
                    "missing_in_krx": len(res["missing_in_krx"]),
                    "halted_in_krx": len(res["halted_in_krx"]),
                    "skipped_split": len(res["skipped_split"]),
                    "skipped_split_top": [list(x) for x in
                                          res["skipped_split"][:20]]})
    _emit_admin(render_reconcile(res), args.dry_run)
    return EXIT_OK


def _fill_amt(store: Store, iso: str, krx) -> None:
    """[T] 그날의 빈 거래대금을 KRX 확정값으로 채운다(빈 칸만 · amt_fill.fill_day).
    실패해도 reconcile 의 종료 코드는 바뀌지 않는다 — 결과는 --json 의 amt_fill."""
    try:
        from stocknews import amt_fill
        SUMMARY["amt_fill"] = amt_fill.fill_day(store, iso, krx)
    except Exception as exc:  # noqa: BLE001 - 시세 보정은 이미 끝났다
        log.warning("거래대금 채움 실패 %s (%s: %s)", iso, type(exc).__name__, exc)
        SUMMARY["amt_fill"] = {"error": f"{type(exc).__name__}: {exc}"[:200]}


def mode_amt_backfill(store: Store, args) -> int:
    """[T] 거래대금 소급 채움 — 1회성 수동 · nightly 밖. 지시가 있을 때만.

    --amt-start(필수) ~ --amt-end(기본: 최신 시세일) 사이 시세가 있는 날마다 KRX 오픈API
    일별 매매정보를 받아 prices.amt 의 **빈 칸만** 채운다. 다른 컬럼·scans·recos 는 건드리지
    않는다. 다시 돌려도 안전하다(채워진 칸은 그대로 둔다).

    종료 코드: 0 전 날짜 처리 · 2 일부 날짜 실패(받지 못한 날은 빈 채로) ·
               4 KRX_API_KEY 없음 · 64 시작일 없음/형식 오류
    """
    import sqlite3
    from contextlib import closing
    from stocknews import amt_fill
    start = str(getattr(args, "amt_start", None) or "")[:10]
    if len(start) != 10:
        log.error("--amt-start YYYY-MM-DD 가 필요합니다")
        SUMMARY["reason"] = "no_start"
        return EXIT_USAGE
    end = str(getattr(args, "amt_end", None) or store.last_price_date() or "")[:10]
    with closing(sqlite3.connect(store.path, timeout=30.0)) as con:
        days = [r[0] for r in con.execute(
            "SELECT DISTINCT d FROM prices WHERE d>=? AND d<=? ORDER BY d", (start, end))]
    done, failed, filled = [], [], 0
    for iso in days:
        have, total = amt_fill.coverage(store, iso)
        if total and have >= total:
            done.append({"d": iso, "filled": 0, "already": have, "no_value": 0,
                         "total": total, "skipped": "full"})
            continue
        rep: dict = {}
        krx = krx_daily_prices(iso.replace("-", ""), report=rep)
        if krx is None:
            status = str(rep.get("status") or "").upper()
            if status == "NOKEY":
                SUMMARY.update({"reason": "no_api_key", "days": len(days)})
                return EXIT_PRECOND
            failed.append({"d": iso, "status": status.lower() or "error"})
            log.warning("%s KRX 자료 없음(%s) — 빈 채로 둡니다", iso, status)
            continue
        r = amt_fill.fill_day(store, iso, krx)
        filled += r["filled"]
        done.append(r)
    SUMMARY.update({"start": start, "end": end, "days": len(days), "filled": filled,
                    "failed": failed, "by_day": done})
    _say(f"거래대금 소급 채움 {start} ~ {end}: {len(days)}일 · 채움 {filled:,}행 · "
         f"실패 {len(failed)}일")
    return EXIT_PARTIAL if failed else EXIT_OK


def _scan_health(store: Store, args, trade_date, pool: int, recos: int) -> None:
    """[T] 스캔 점검(scan_health.check) — 해당하면 관리자 채팅에 한 줄. 종료 코드는 그대로.
    점검이 실패해도 daily 는 정상으로 끝난다."""
    if not trade_date:
        return
    try:
        from stocknews import scan_health
        rep = scan_health.check(store, str(trade_date), pool, recos)
        SUMMARY["scan_health"] = rep
        if rep["alerts"]:
            msg = scan_health.message(rep["d"], rep["alerts"])
            log.error("%s", msg)
            _emit_admin(msg, args.dry_run)
    except Exception as exc:  # noqa: BLE001 - 점검은 부가 기능이다
        log.warning("스캔 점검 실패 (%s: %s)", type(exc).__name__, exc)
        SUMMARY["scan_health"] = {"error": f"{type(exc).__name__}: {exc}"[:200]}


def _emit_admin(text: str, dry: bool) -> bool | None:
    """운영 알림. **관리자 채팅에만** 보낸다(notify.send_admin).

    시세 보정은 nightly 첫 단계로 매일 돈다. 결과 한 줄은 운영 정보라 전
    수신자에게 보낼 이유가 없다. dry-run 표시는 `_emit` 과 같다(stderr).
    """
    if dry:
        return _emit(text, True)
    from stocknews.notify import send_admin
    SUMMARY["messages"] = SUMMARY.get("messages", 0) + 1
    try:
        report = send_admin(text)
    except TelegramNotConfigured as exc:
        log.warning("관리자 알림 생략 — %s", exc)
        return None
    if report:
        return True
    SUMMARY["send_failed"] = (SUMMARY.get("send_failed", 0)
                              + len(report.failures))
    SUMMARY.setdefault("send_failures", []).extend(report.as_dicts())
    log.error("관리자 알림 %s", report.summary())
    return False


def _scan_pool(store: Store, args):
    """스캔 대상 종목. 유동성 필터를 통과한 것만."""
    tickers = store.active_tickers()
    if not tickers:
        # 예외로 던지면 exit 1(치명적 실패)이 된다. 실제로는 순서가 틀린
        # 것이므로 호출부가 exit 4(전제조건)로 끝내게 빈 dict 를 돌린다.
        log.error("종목 마스터가 비어 있습니다. --mode master 를 먼저 실행하십시오.")
        return {}
    if args.limit:
        tickers = dict(list(tickers.items())[: args.limit])
    before = len(tickers)
    tickers = liquidity_filter(store, tickers, min_amt_20d=args.min_amount)
    log.info("유동성 필터: %d → %d종목 (20일 평균 거래대금 %.1f억 이상)",
             before, len(tickers), args.min_amount / 1e8)
    return tickers


def _closed_guard(store: Store, args, mode: str) -> str | None:
    """휴장일/중복 실행 사유. None 이면 진행해도 된다.

    휴장일에 돌면 last_price_date 가 직전 거래일을 가리키므로 같은
    스냅샷을 재생성하고 같은 알림을 토·일에 반복 발송한다.
    """
    if args.force:
        return None
    # nightly 가 밀린 회차를 다음 날 돌릴 때 `--asof <회차 날짜>` 를 붙인다.
    # 금요일 회차를 토요일에 돌리면 '오늘' 기준으로는 휴장이라 생략된다.
    when = getattr(args, "asof", None)
    if is_definitely_closed(store, when):
        return f"{market_status(store, when)} — {mode} 생략"
    return None


def _holdings_msg(store: Store, args, asof, trade_date: str, scanned: int,
                  picks: int, dow_label: str) -> None:
    """발송 요일이 아닌 날의 daily 메시지. 신규 추천은 넣지 않는다."""
    positions = store.list_positions("OPEN")
    pm = {p.ticker: store.load_ohlcv(p.ticker, days=5) for p in positions}
    # [v2 D·F] 평일 종목 발송을 켜면 추천은 저녁 브리핑에서 나간다.
    note = ("• 새 추천은 저녁 브리핑에서 발송됩니다"
            if (_cfg.PAPER_TRACKING or _cfg.DAILY_LIST_V2) else None)
    text = render_daily_holdings(positions, pm, asof, trade_date,
                                 scanned, picks, dow_label, reco_note=note)
    # 보유 포지션이 없으면 '스캔 n종목 · 추천 n건 기록' 운영 상태뿐이다 —
    # 관리자 채팅에만. 보유가 있으면 실제 자금 정보라 전원에게.
    if positions:
        _emit(text, args.dry_run)
    else:
        _emit_admin(text, args.dry_run)


def _send_charts(store: Store, args, trade_date: str, picks=None,
                 rows=None, jobs=None, key: str = "charts",
                 prefix: str = "", header: str | None = None) -> None:
    """추천 발송 **뒤에** 10선 차트를 앨범 1개로 붙인다 (CHART_MAX_COUNT).

    어떤 실패도 텍스트 발송으로 번지지 않는다. 텍스트는 이미 나갔고,
    차트 생성 실패(데이터·폰트·matplotlib)는 그 종목만 앨범에서 빠진다.
    앨범이 실패한 수신자에게는 send_album 이 사진을 한 장씩 다시 보낸다.
    그래도 못 받은 수신자만 send_failed 로 센다 — 텍스트 발송 실패와 같은
    규칙(exit 2 + nightly 요약의 수신자별 실패)으로 드러나야 하기 때문이다.
    --dry-run 이면 PNG 와 앨범 요청 구성까지만 만들고 보내지 않는다.

    picks : 방금 채점한 [(slot, ScreenResult)] (스캔 경로)
    rows  : recos 행 (일요일 경로 — DB 시세로 재계산해 그린다)
    jobs  : 이미 고르고 자른 ChartJob 목록 (관심종목 앨범). 주면 picks/rows 와
            CHART_* 선정을 건너뛴다.
    key   : SUMMARY 에 남길 이름 (추천 "charts" · 관심종목 "watch_charts")
    prefix/header : chart_path 파일 접두사 · 첫 장 캡션 머리말
    """
    info: dict = {"eligible": 0, "made": 0, "sent": 0, "files": [],
                  "failed": []}
    SUMMARY[key] = info
    try:
        from stocknews import chart as ch
        from stocknews.notify import album_payload, caption_units, fit_caption
        if jobs is not None:
            targets = list(jobs)
        else:
            targets = ch.select_targets(
                ch.jobs_from_picks(picks) if picks is not None
                else ch.jobs_from_rows(rows), DEFAULT)
        info["eligible"] = len(targets)
        if not targets:
            return
        ch.prune_chart_dirs(DEFAULT)
        outs = ch.build_charts(store, targets, trade_date, DEFAULT,
                               prefix=prefix)
        # [S] −30%선이 전 종목 실패했으면 관리자에게 한 줄 (차트는 선 없이 그대로 나간다).
        try:
            _signal_alert("차트 앨범", ch.drop30_report(), args.dry_run)
        except Exception as exc:  # noqa: BLE001 - 알림이 앨범을 막지 않는다
            log.warning("−30%%선 알림 실패 (%s)", type(exc).__name__)
        items = ch.album_items(outs, DEFAULT, header=header)
        # 실제 요청과 같은 함수로 구성한다. dry-run 에서 본 것이 나가는 것이다.
        media, _names = album_payload(
            [(p, *fit_caption(c)) for p, c in items])
    except Exception as exc:  # noqa: BLE001 - 차트는 부가 정보다
        info["error"] = f"{type(exc).__name__}: {exc}"[:200]
        log.warning("차트 단계 실패 — 텍스트 발송은 이미 끝났습니다 (%s)",
                    info["error"])
        return

    for o in outs:
        if o.path is None:
            info["failed"].append({"ticker": o.ticker, "stage": "render",
                                   "error": (o.error or "")[:200]})
    info["made"] = len(items)
    info["files"] = [str(p) for p, _c in items]
    info["album"] = {"photos": len(media),
                     "caption_max": max((caption_units(m["caption"])
                                         for m in media), default=0)}
    if not items:
        return
    if args.dry_run:
        _say("-" * 62)
        label = "관심종목 차트 앨범" if key == "watch_charts" else "차트 앨범"
        _say(f"[{label} {len(media)}장 · 캡션 최대 "
             f"{info['album']['caption_max']}자]")
        for (p, _c), m in zip(items, media):
            _say(f"  {p}")
            _say("    " + m["caption"].replace("\n", "\n    "))
        log.info("차트 대상 %d · 생성 %d · 실패 %d (dry-run: 앨범 발송 안 함)",
                 info["eligible"], info["made"], len(info["failed"]))
        return

    try:
        report = send_album(items)
    except Exception as exc:  # noqa: BLE001
        msg = f"{type(exc).__name__}: {exc}"[:200]
        info["failed"].append({"ticker": "*", "stage": "send", "error": msg})
        log.warning("차트 앨범 발송 실패 — 건너뜀: %s", msg)
        return
    info["sent"] = report.sent
    if report.fallback:
        info["fallback"] = list(report.fallback)
        log.warning("앨범 대신 개별 사진으로 받은 수신자: %s",
                    ", ".join(report.fallback))
    if not report:
        SUMMARY["send_failed"] = (SUMMARY.get("send_failed", 0)
                                  + len(report.failures))
        SUMMARY.setdefault("send_failures", []).extend(
            {**d, "kind": "chart"} for d in report.as_dicts())
        info["failed"].append({"ticker": "*", "stage": "send",
                               "error": report.summary()})
        log.error("차트 앨범 %s", report.summary())
    log.info("차트 대상 %d · 생성 %d · 앨범 수신 %d명 · 실패 %d",
             info["eligible"], info["made"], report.sent, len(info["failed"]))


def _iso_date(text: str):
    """--asof 파서. 형식이 틀리면 exit 64 (인자 오류)."""
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise argparse.ArgumentTypeError(f"YYYY-MM-DD 가 아닙니다: {text!r}")


def _prev_trading_day(store: Store, day) -> str | None:
    """day **전** 의 마지막 거래일 (달력 기준). 일요일 -> 금요일.

    `last_price_date()` 를 쓰지 않는다. 금요일 적재가 실패했으면 그 값이
    목요일을 가리키고, 목요일 추천이 '금요일 추천'으로 나간다. 달력으로
    '있어야 할 날'을 정하고, 기록이 그 날짜인지를 따로 확인한다.
    휴장이 확실한 날(주말·공휴일·기록된 휴장일)만 건너뛴다.
    """
    d = day - timedelta(days=1)
    for _ in range(14):
        if not is_definitely_closed(store, d):
            return d.isoformat()
        d -= timedelta(days=1)
    return None


def _reco_size_map(store: Store, tickers: list[str],
                   trade_date: str) -> dict | None:
    """추천 종목별 (시가총액, 일거래대금 평균). 표시용 — 선정과 무관하다.

    실패하면 None 을 돌려 메시지가 예전처럼 한 묶음으로 나간다. 규모 구분
    때문에 추천 발송이 막히면 주객이 바뀐다.
    """
    from stocknews.renderer import is_large
    try:
        meta = store.ticker_meta()
        days = DEFAULT.reco_group.amt_days
        out: dict = {}
        for t in tickers:
            mc = None
            if t in meta.index:
                v = meta.at[t, "market_cap"]
                mc = float(v) if v is not None and v == v else None
            out[t] = (mc, avg_trading_value(store, t, until=trade_date, days=days))
    except Exception as exc:  # noqa: BLE001 - 표시 부가 정보
        log.warning("추천 규모 구분 실패 — 한 묶음으로 보냅니다 (%s: %s)",
                    type(exc).__name__, exc)
        SUMMARY["reco_groups"] = {"error": f"{type(exc).__name__}: {exc}"[:200]}
        return None
    SUMMARY["reco_groups"] = {
        "large": [t for t in tickers if is_large(*out[t], DEFAULT)],
        "other": [t for t in tickers if not is_large(*out[t], DEFAULT)],
        "unknown": [t for t in tickers if None in out[t]],
    }
    return out


def _daily_send_only(store: Store, args, asof, send_ok: bool,
                     dow_label: str) -> int:
    """nightly 의 발송 요일(일요일) 단계. **스캔하지 않는다.**

    직전 거래일에 기록된 recos 가 있으면 텍스트 + 차트를 보낸다. 없으면
    "발송할 추천 없음" 알림 한 건만 보낸다 — 평소의 '0건이면 조용히'와
    다르다. 이 경로의 0건은 '추천이 없다'가 아니라 '금요일 daily 가
    기록을 남기지 못했다'는 뜻이라서 사람이 알아야 한다.
    """
    SUMMARY["send_only"] = True
    if not send_ok:
        # nightly 는 발송 요일에만 이 단계를 부른다. 다른 날 불렸다면 호출이
        # 잘못된 것이므로 아무것도 보내지 않는다.
        log.warning("--send-only 인데 발송 요일(%s)이 아님 — 생략", dow_label)
        SUMMARY.update({"skipped": True, "reason": "off_dow"})
        return EXIT_OK
    expected = _prev_trading_day(store, asof.date())
    if _cfg.PAPER_TRACKING:
        # [v2 D] 새 추천 목록 대신 주간 성적표. 추천은 평일 저녁에 이미 나갔다.
        return _paper_sunday(store, args, asof, expected)
    rows = store.reco_history(days=1)
    got = str(rows.iloc[0]["d"]) if rows is not None and len(rows) else None
    SUMMARY.update({"trade_date": expected, "reco_date": got})
    if expected is None or got != expected:
        log.warning("발송할 추천 없음 — 기준일 %s 기록 없음 (마지막 기록 %s)",
                    expected, got or "없음")
        SUMMARY.update({"picks": 0, "skipped": True, "reason": "no_recos"})
        # 운영 상태(그날 daily 가 기록을 못 남김) — 관리자 채팅에만.
        _emit_admin(render_reco_missing(asof, expected, got), args.dry_run)
        return EXIT_OK
    n = int(len(rows))
    SUMMARY.update({"picks": n, "from_db": True})
    log.info("주간 추천 발송: 기준일 %s 기록 %d건 (스캔 없음)", got, n)
    _send_stored(store, args, asof, dow_label, rows)
    return EXIT_OK


def _send_stored(store: Store, args, asof, dow_label: str, rows) -> None:
    """기록된 recos 로 주간 추천을 보낸다 (일요일 경로 둘이 같이 쓴다).

    [B] 추천 필터 플래그가 전부 OFF 면 예전과 똑같이 보낸다. 하나라도
    켜져 있으면 발송 대상 판정(①SEQ ②보충 ③국면 ④재추천 제한)을 거친
    새 추천만 보내고, 재추천 제한 종목은 '추천 유지 n일째' 한 줄,
    맨 아래에 '오늘 제외 — ...' 한 줄을 붙인다. 새 추천이 0개면
    "오늘 새 추천 없음" 을 보낸다. recos 는 읽기만 한다.
    """
    from stocknews import send_filter as sf
    d = str(rows.iloc[0]["d"])
    if not sf.any_on():
        size = _reco_size_map(store, [str(t) for t in rows["ticker"]], d)
        _emit(render_reco_stored(rows, asof, dow_label, size=size), args.dry_run)
        SUMMARY["reco_sent"] = True
        _send_charts(store, args, d, rows=rows)
        return
    try:
        sf.record(store, d)
    except Exception as exc:  # noqa: BLE001 - 기록 실패가 발송을 막지 않는다
        log.warning("추천 필터 기록 실패 (%s: %s)", type(exc).__name__, exc)
    res = sf.evaluate(store, d)
    SUMMARY["send_filter"] = res.summary()
    new = res.new
    size = (_reco_size_map(store, [r["ticker"] for r in new], d)
            if new else None)
    _emit(sf.render_send(res, asof, dow_label, size=size), args.dry_run)
    SUMMARY["reco_sent"] = bool(new)
    SUMMARY["picks_sent"] = len(new)
    if new:
        _send_charts(store, args, d, rows=pd.DataFrame(new))


def _asof(args) -> datetime:
    """판정 기준 시각. --asof 가 있으면 그 날짜에 지금 시각을 붙인다."""
    now = now_kst()
    day = getattr(args, "asof", None)
    return datetime.combine(day, now.time()) if day else now


def mode_daily(store: Store, args) -> int:
    """저녁 전종목 스캔 + 추천 10선.

    스캔과 기록은 매일, 추천 발송은 주 1회(`GateConfig.reco_send_dow`).
    채점 표본은 매일 쌓여야 하고, 사람의 결정은 주 1회여야 한다.
    """
    asof = _asof(args)
    send_ok, send_reason = reco_send_allowed(asof, DEFAULT, force=args.force)
    dow_label = reco_send_dow_label(DEFAULT)
    SUMMARY.update({"dow": asof.weekday(), "send_reason": send_reason,
                    "reco_sent": False})
    if getattr(args, "send_only", False):
        return _daily_send_only(store, args, asof, send_ok, dow_label)

    # 스캔 생략 판정과 발송 판정을 분리한다. 발송 요일(일요일)은 휴장이라
    # 스캔이 항상 생략되는데, 예전처럼 여기서 함께 return 하면 주간 발송이
    # 영구히 나가지 않는다.
    skip = _closed_guard(store, args, "daily")
    trade_date = store.last_price_date()
    if not skip and trade_date and store.has_scan(trade_date) and not args.force:
        # 같은 거래일 스냅샷이 이미 있다. 재실행하면 스냅샷이 중복 생성된다.
        skip = "snapshot exists"

    if skip:
        log.info("%s", skip)
        SUMMARY.update({"skipped": True, "reason": skip,
                        "trade_date": trade_date})
        if not send_ok:
            return EXIT_OK
        if _cfg.PAPER_TRACKING:
            return _paper_sunday(store, args, asof,
                                 _prev_trading_day(store, asof.date()))
        # 발송 요일이다. 새로 스캔하지 않고 마지막 거래일에 기록된 추천을 낸다.
        rows = store.reco_history(days=1)
        n = 0 if rows is None else int(len(rows))
        SUMMARY.update({"picks": n, "from_db": True})
        if not n:
            # 보낼 게 없으면 보내지 않는다. "추천 없음" 알림은 소음이다.
            # 배치가 안 돈 것 자체는 --mode runs 가 잡는다.
            log.warning("발송 요일이지만 기록된 추천이 없습니다 — 발송 생략")
            return EXIT_OK
        log.info("주간 추천 발송: 기록된 %d건 (스캔 생략)", n)
        _send_stored(store, args, asof, dow_label, rows)
        return EXIT_OK

    tickers = _scan_pool(store, args)
    if not tickers:
        log.error("스캔 대상이 없습니다. master/backfill 을 먼저 실행하십시오.")
        if store.active_tickers():        # 마스터는 있는데 필터가 전부 떨어뜨렸다
            _scan_health(store, args, trade_date, 0, 0)
        return EXIT_PRECOND

    res = run_daily(store, cfg=DEFAULT, top_n=args.top, tickers=tickers)
    _scan_health(store, args, res["trade_date"], len(tickers), len(res["picks"]))

    # [B] 추천 필터 판정 기록 (플래그가 전부 OFF 면 아무것도 쓰지 않는다).
    # recos 를 읽기만 하고, 같은 날 재실행·--force 재스캔에도 결과가 같다.
    from stocknews import send_filter as sf
    filter_on = sf.any_on()
    if filter_on:
        try:
            SUMMARY["send_filter"] = sf.record(store, res["trade_date"])
        except Exception as exc:  # noqa: BLE001 - 스캔·추천 기록은 이미 끝났다
            log.warning("추천 필터 기록 실패 (%s: %s)", type(exc).__name__, exc)
            SUMMARY["send_filter"] = {"error": f"{type(exc).__name__}: {exc}"[:200]}

    rows = (store.recos_between(res["trade_date"], res["trade_date"])
            if send_ok and filter_on and res["picks"] else None)
    if rows is not None and len(rows):
        # 필터가 켜져 있으면 방금 기록된 recos 로 일요일과 같은 발송 경로를 탄다.
        _send_stored(store, args, asof, dow_label, rows)
    elif send_ok:
        size = _reco_size_map(store, [r.ticker for _s, r in res["picks"]],
                              res["trade_date"])
        _emit(render_top10(res["picks"], asof, res["trade_date"],
                           scanned=len(res["results"]), cfg=DEFAULT, size=size),
              args.dry_run)
        SUMMARY["reco_sent"] = True
        _send_charts(store, args, res["trade_date"], picks=res["picks"])
    else:
        # 평일. 추천은 DB 에만 쌓고 보유 종목 상태만 보낸다.
        log.info("발송 요일(%s) 이 아님 — 보유 요약만 발송 (추천 %d건 기록)",
                 dow_label, len(res["picks"]))
        _holdings_msg(store, args, asof, res["trade_date"],
                      len(res["results"]), len(res["picks"]), dow_label)

    if args.with_fib:
        picked = [r for r in res["results"]
                  if r.fib and r.fib.below_target and not r.excluded
                  and r.fib.confidence != "LOW"]
        _emit(render_fib_list(picked[:30], asof, DEFAULT), args.dry_run)

    if res.get("indicator_log") is not None:      # [H] 플래그 ON 일 때만
        SUMMARY["indicator_log"] = res["indicator_log"]
    if res.get("signals") is not None:            # [S] 플래그 ON 일 때만
        SUMMARY["signals"] = res["signals"]
        _signal_alert("daily", res["signals"].get("errors"), args.dry_run)
    ok, failed = len(res["results"]), len(res["errors"])
    reg = res.get("regime") or {}
    SUMMARY["regime"] = {k: reg.get(k) for k in
                         ("label", "raw_label", "fresh", "above_ma60_pct")}
    if res.get("index_confirm") is not None:     # [C] 지수 확정 (R3-3)
        SUMMARY["index_confirm"] = res["index_confirm"]
    SUMMARY.update({"trade_date": res["trade_date"], "scanned": ok,
                    "failed": failed, "picks": len(res["picks"]),
                    "top": [{"rank": i, "ticker": r.ticker, "name": r.name,
                             "grade": r.grade, "slot": slot,
                             "value": r.value_score, "trend": r.trend_score}
                            for i, (slot, r) in enumerate(res["picks"], 1)]})
    if res.get("risk_metrics") is not None:      # [E] RISK_INFO ON 일 때만
        SUMMARY["risk_metrics"] = res["risk_metrics"]
    if failed:
        log.warning("스캔 실패 %d종목, 예시: %s", failed, res["errors"][:3])
    if not ok:
        return EXIT_PRECOND
    return EXIT_PARTIAL if _partial(ok, failed) else EXIT_OK


def mode_weekly(store: Store, args) -> int:
    """금요일 주간 리포트 — **발송하지 않는다** (2026-11-16).

    계산·기록은 예전 그대로 하고, 예전에 텔레그램으로 나가던 전체 내용
    (자기검증 표·매집점수 상승·연속 등재·신규/이탈·청산 중심선·주중 이벤트·
    업종 분포·전월 회고·원뿔 적중률·추천 필터 검증 표·그림자 청산 비교, 주간
    분석 v2 가 돌았으면 그 텍스트까지)을 data/reports/weekly_YYYYMMDD.txt 에
    저장만 한다. 저장되면 관리자 채팅(첫 수신자)에만 한 줄을 보낸다.
    주간 메시지는 일요일 성적표 하나다.
    """
    # --monthly 를 주면 전월 회고를 강제로 붙인다. 기본은 '그 달의 첫
    # 금요일인가'로 자동 판정한다.
    rep = weekly_report(store, cfg=DEFAULT, week_days=args.week_days,
                        horizon=args.horizon,
                        monthly=True if args.monthly else None)
    SUMMARY["days_covered"] = rep.get("days_covered", 0)
    mon = rep.get("monthly")
    SUMMARY["monthly"] = bool(mon)
    if mon:
        c = mon.get("compliance") or {}
        SUMMARY["monthly_review"] = {
            "month": mon.get("month"), "recos": mon.get("recos", 0),
            "entries": len(mon.get("entries") or []),
            "exits": len(mon.get("exits") or []),
            "min_hold_violations": c.get("min_hold_violations", 0),
            "stop_not_executed": c.get("stop_not_executed", 0),
            "reentry_violations": c.get("reentry_violations", 0),
            "compliance_pct": c.get("compliance_pct"),
        }
    if rep.get("cone"):                          # [E] RISK_INFO ON 일 때만
        SUMMARY["cone"] = {k: rep["cone"].get(k) for k in
                           ("days", "reco", "all", "first_origin",
                            "last_origin")}
    text = render_weekly(rep, now_kst(), DEFAULT)
    # [B] 발송된 추천 vs 사유별 제외 종목 20일 초과수익. 플래그 ON 일 때만.
    from stocknews import send_filter as sf
    if sf.any_on():
        try:
            tab = sf.score_table(store, horizon=20,
                                 cache_dir=Path("data") / "index_cache")
            SUMMARY["send_filter_table"] = {"units": tab.get("units", 0),
                                            "rows": len(tab.get("rows") or [])}
            lines = text.split("\n")
            # 마지막 '⏰' 줄 앞에 넣는다.
            text = "\n".join(lines[:-1] + sf.render_score_table(tab)
                             + ["", lines[-1]])
        except Exception as exc:  # noqa: BLE001 - 주간 리포트 본문은 지킨다
            log.warning("추천 필터 검증 표 실패 (%s: %s)",
                        type(exc).__name__, exc)
    if _cfg.PAPER_TRACKING:
        # [v2 D] 그림자 청산 비교표 (기록 전용 · 신호 발송 아님)
        try:
            from stocknews import paper, paper_render
            pd_ = paper.PaperData(
                store, paper.brief_date(store, getattr(args, "asof", None)))
            text += "\n\n" + paper_render.weekly_shadow_block(pd_, pd_.upto)
        except Exception as exc:  # noqa: BLE001 - 부가 표
            log.warning("그림자 청산 표 실패 — 생략: %s", exc)
    # [S] 신호 유형별 성적 (PULLBACK_LIST / DISPUTE_LIST ON 일 때만 · 파일 전용)
    try:
        from stocknews import signals as _signals
        sig_lines = _signals.type_lines(store, rep.get("trade_date") or "9999-12-31",
                                        scope="file")
        if sig_lines:
            text += "\n\n" + "\n".join(
                ["━━ 신호 유형별 성적 (기록 전용 · 종이 추적) ━━", *sig_lines])
    except Exception as exc:  # noqa: BLE001 - 부가 표
        log.warning("신호 유형별 성적 실패 — 생략: %s", exc)
    # [T] 추천이 기록되지 않은 거래일 — 이번 주와 지난주, 전월 회고가 붙는 날은 전월까지.
    try:
        from datetime import date as _date, timedelta as _td
        from stocknews import paper_render as _pr2
        td = str(rep.get("trade_date") or "")[:10]
        if len(td) == 10:
            t = _date.fromisoformat(td)
            start = t - _td(days=t.weekday() + 7)
            if mon and mon.get("month"):
                start = min(start, _date.fromisoformat(str(mon["month"])[:7] + "-01"))
            ol = _pr2.outage_line(start.isoformat(), td)
            if ol:
                text += "\n\n" + "\n".join(["━━ 추천 기록이 없는 거래일 ━━", ol])
                SUMMARY["outage_line"] = ol
    except Exception as exc:  # noqa: BLE001 - 부가 줄
        log.warning("추천 없음 표시 실패 — 생략: %s", exc)
    v2_text = _weekly_v2(store, args)
    SUMMARY["weekly_sent"] = False
    path = save_weekly_report(text, v2_text, rep.get("trade_date"))
    SUMMARY["report_file"] = str(path) if path else None
    SUMMARY["report_chars"] = len(text) + len(v2_text or "")
    if path is not None:
        _emit_admin(f"주간 상세 저장됨 · {path}", args.dry_run)
    return EXIT_OK


def weekly_file_text(text: str, v2_text: str | None, trade_date) -> str:
    """주간 리포트 파일 본문. 텔레그램 HTML 태그를 떼고 엔티티를 푼다."""
    import html as _html
    import re as _re

    def plain(s: str) -> str:
        return _html.unescape(_re.sub(r"<[^>]+>", "", s))
    out = [f"[주간 리포트 상세] 기준 거래일 {trade_date or '-'} · "
           f"생성 {now_kst():%Y-%m-%d %H:%M:%S} KST",
           "※ 발송하지 않음 — 파일 전용. 주간 메시지는 일요일 성적표 하나만 나간다.",
           "", plain(text)]
    if v2_text:
        out += ["", "━━ 주간 분석 v2 (기록 전용) ━━", plain(v2_text)]
    return "\n".join(out) + "\n"


def save_weekly_report(text: str, v2_text: str | None, trade_date,
                       pattern: str | None = None) -> Path | None:
    """data/reports/weekly_YYYYMMDD.txt 에 저장. 실패하면 None (경고만)."""
    d = str(trade_date or now_kst().date())
    pat = pattern or getattr(_cfg, "WEEKLY_REPORT_FILE",
                             "data/reports/weekly_{d}.txt")
    path = Path(pat.format(d=d.replace("-", "")))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(weekly_file_text(text, v2_text, trade_date),
                        encoding="utf-8")
    except OSError as exc:
        log.warning("주간 리포트 파일 기록 실패 (%s: %s)", type(exc).__name__, exc)
        SUMMARY["report_file_error"] = f"{type(exc).__name__}: {exc}"[:200]
        return None
    return path.resolve()


def append_weekly_section(trade_date, section: str, head: str,
                          pattern: str | None = None) -> Path | None:
    """주간 파일(weekly_<trade_date>.txt)에 구역 하나를 덧붙인다.

    같은 머리말(head)로 시작하는 구역이 이미 있으면 그 자리부터 끝까지를
    새 구역으로 바꾼다 — 일요일 단계가 다시 돌아도 같은 내용이 두 번 쌓이지
    않는다. 금요일 파일이 없으면(휴장 등) 이 구역만으로 새로 만든다.
    """
    d = str(trade_date or now_kst().date())
    pat = pattern or getattr(_cfg, "WEEKLY_REPORT_FILE",
                             "data/reports/weekly_{d}.txt")
    path = Path(pat.format(d=d.replace("-", "")))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        old = path.read_text(encoding="utf-8") if path.exists() else ""
        i = old.find(head)
        if i >= 0:
            old = old[:i]
        body = (old.rstrip("\n") + "\n\n" if old.strip() else "") + section.rstrip("\n") + "\n"
        path.write_text(body, encoding="utf-8")
    except OSError as exc:
        log.warning("주간 파일 덧붙이기 실패 (%s: %s)", type(exc).__name__, exc)
        return None
    return path.resolve()


def _weekly_v2(store: Store, args) -> str | None:
    """[I] 주간 분석. 플래그 OFF 이고 --weekly-v2 도 없으면 아무것도 안 한다.

    텍스트를 돌려준다 — mode_weekly 가 주간 리포트 파일에 함께 저장한다(발송
    없음). 실패해도 weekly 의 종료 코드를 바꾸지 않는다(기록 전용 분석이 주간
    리포트를 막으면 안 된다).
    """
    from stocknews import config as _C
    if not (getattr(_C, "WEEKLY_ANALYSIS_V2", False)
            or getattr(args, "weekly_v2", False)):
        return None
    try:
        from stocknews.weekly_v2 import run_weekly_v2
        text, summ = run_weekly_v2(store, no_lock=args.no_lock)
        SUMMARY["weekly_v2"] = summ
        log.info("주간 분석 v2 %.1f초 · 리포트 %s",
                 summ.get("elapsed_sec", 0.0), summ.get("report_file"))
        return text
    except Exception as exc:  # noqa: BLE001
        log.exception("주간 분석 v2 실패: %s", exc)
        SUMMARY["weekly_v2"] = {"error": f"{type(exc).__name__}: {exc}"}
        return None


def mode_hurst_backfill(store: Store, args) -> int:
    """[I] 허스트(DFA) 소급 기록 — 1회성. 주별 표본일마다 kind='소급'.

    indicator_log 가 없으면(H 미병합) 전제조건 미충족 exit 4.
    """
    from stocknews.weekly_v2 import hurst_backfill
    res = hurst_backfill(store)
    SUMMARY["hurst_backfill"] = res
    if res.get("reason"):
        log.error("허스트 소급 불가: %s", res["reason"])
        return EXIT_PRECOND
    log.info("허스트 소급 %d일 · %d행 기록 · %.1f초", res["dates"],
             res["written"], res["elapsed_sec"])
    return EXIT_OK


def mode_fib(store: Store, args) -> int:
    tickers = _scan_pool(store, args)
    if not tickers:
        return EXIT_PRECOND
    results, errors = scan_all(store, tickers, DEFAULT)
    picked = [r for r in results
              if r.fib and r.fib.below_target and not r.excluded
              and r.fib.confidence != "LOW"]
    log.info("피보 %.3f 이하 %d종목 (실패 %d)",
             DEFAULT.fib.target, len(picked), len(errors))
    SUMMARY.update({"below_target": len(picked), "scanned": len(results),
                    "failed": len(errors)})
    _emit(render_fib_list(picked[:30], now_kst(), DEFAULT), args.dry_run)
    return EXIT_PARTIAL if _partial(len(results), len(errors)) else EXIT_OK


def mode_flash(store: Store, args) -> int:
    """장중 즉시 속보. 당일 봉이 필요하므로 시세를 먼저 갱신한다."""
    asof = now_kst()
    # 휴장일·장시간 밖이면 시세 조회조차 하지 않는다. 5분 간격 cron 이
    # 하루 288번 도는데 그때마다 KRX 를 찌르면 차단당한다.
    ok, why = should_scan_intraday(store, asof)
    if not ok and not args.ignore_window:
        log.info("스캔 생략: %s", why)
        SUMMARY.update({"skipped": True, "reason": why,
                        "window": None, "sent": 0})
        return EXIT_OK

    gate = AlertGate(cfg=DEFAULT, store=store)
    win = gate.current_window(asof)
    if win is None and not args.ignore_window:
        # 장중이지만 4대 시간창 밖이다. 스캔하지 않는다.
        log.info("시간창 밖 (%s) — 스캔 생략", asof.strftime("%H:%M"))
        SUMMARY.update({"window": None, "sent": 0, "skipped": True,
                        "reason": "outside alert window"})
        return EXIT_OK

    if not args.no_update:
        fetch_day(store, asof.strftime("%Y%m%d"))

    tickers = _scan_pool(store, args)
    if not tickers:
        return EXIT_PRECOND
    results, errs = scan_all(store, tickers, DEFAULT, progress_every=0)
    picked = gate.filter_tier1(results, now=asof,
                              ignore_window=args.ignore_window)
    SUMMARY.update({"window": win.name if win else "forced",
                    "scanned": len(results), "failed": len(errs),
                    "sent": len(picked),
                    "tickers": [r.ticker for r in picked]})
    if not picked:
        log.info("즉시 속보 대상 없음 (정상)")
        return EXIT_OK
    for r in picked:
        _emit(render_detail(r, cfg=DEFAULT), args.dry_run)
    if not args.dry_run:
        gate.commit(picked, now=asof, window=win)
    return EXIT_OK


def _collect_news(store: Store, args) -> dict:
    """[G] 수집 + 정리. 소스별 건수를 SUMMARY["news_sources"] 에 남긴다.

    runs 기록은 main() 이 `_run_note` 로 싣는다(모드 안에서 log_run 금지).
    이어서 평일 연속 0건 판정 — 상태가 바뀐 소스만 관리자 채팅에 한 번.
    """
    from stocknews import news_health
    from stocknews import news_sources as _ns
    counts: dict = {}
    raw = collect_all(use_naver=not args.no_naver,
                      use_google=not args.no_google,
                      use_yahoo=not args.no_yahoo,
                      use_dart=not args.no_dart,
                      counts=counts)
    # [S] 경영권 분쟁 검색 6개 (DISPUTE_NEWS_LINE / _INSTANT ON 일 때만). 기존 검색어에는
    # 분쟁 관련 검색이 없어 첫 보도가 수집되지 않는다. 소스별 건수(counts)에는 넣지 않는다.
    from stocknews import dispute_news as _dnews
    dn_info: dict = {}
    if _dnews.enabled() and not args.no_google:
        try:
            first = _dnews.is_first_run(store)
            extra = (_dnews.collect_watch(days=_dnews.SEED_DAYS, per_query=_dnews.SEED_PER_QUERY)
                     if first else _dnews.collect_watch())
            raw = list(raw) + list(extra)
            dn_info["extra_collected"] = len(extra)
            if first:
                dn_info["seed_days"] = _dnews.SEED_DAYS
        except Exception as exc:  # noqa: BLE001 - 부가 수집
            dn_info["collect_error"] = f"{type(exc).__name__}: {exc}"[:160]
    res = process_and_store(store, raw)
    SUMMARY["news_sources"] = dict(counts)
    if _ns.LAST_WARN:
        SUMMARY["news_source_warn"] = dict(_ns.LAST_WARN)
    alert = news_health.check_and_alert(store, counts,
                                        dry_run=bool(args.dry_run),
                                        now=now_kst(),
                                        warns=dict(_ns.LAST_WARN))
    if alert:
        SUMMARY["news_source_alert"] = alert
    # [S] 경영권 분쟁 공시 감지 (DISPUTE_LIST ON 일 때만 · 기록 전용 · 예외를 삼킨다).
    from stocknews import signals as _signals
    dis = _signals.maybe_collect_disputes(store)
    if dis is not None:
        SUMMARY["disputes"] = dis
        _signal_alert("news · 분쟁 공시", [dis.get("error")], bool(args.dry_run))
    # [S] 경영권 분쟁 첫 보도 감지 (분쟁 공시 적재 뒤 — "공시 뒤 보도" 판정에 쓴다).
    det = _dnews.maybe_detect(store)
    if det is not None:
        SUMMARY["dispute_news"] = {**dn_info, **det}
        _signal_alert("news · 분쟁 첫 보도", [det.get("error"), dn_info.get("collect_error")],
                      bool(args.dry_run))
        # [S] 즉시 알림 — 장중 30분 잡 밖의 회차(06:00 · 21:30 · 23:00)에서 감지된 것.
        ins = _instant_alerts(store, args, "news")
        if ins is not None:
            SUMMARY["dispute_instant"] = ins
            _signal_alert("news · 첫 보도 즉시 알림", [ins.get("error")], bool(args.dry_run))
    return res


def _news_source_line(store: Store, args, hours) -> str:
    """[G] 브리핑 맨 아래 '뉴스 소스 n개 중 m개 수집' (정의: news_health.source_line)."""
    from stocknews import news_health
    from stocknews import news_sources as _ns
    enabled = _ns.enabled_sources(not getattr(args, "no_naver", False),
                                  not getattr(args, "no_google", False),
                                  not getattr(args, "no_yahoo", False),
                                  not getattr(args, "no_dart", False))
    line, info = news_health.source_line(store, enabled, hours,
                                         current=SUMMARY.get("news_sources"),
                                         now=now_kst())
    SUMMARY["news_source_line"] = {**info, "line": line}
    return line


def mode_news(store: Store, args) -> int:
    """뉴스 수집 + 정리만 수행 (발송 없음).

    브리핑 전에 먼저 돌려두는 배치다. 수집과 발송을 분리한 이유는
    한 소스가 느려도 브리핑 시각이 밀리지 않게 하기 위함이다.
    """
    res = _collect_news(store, args)
    log.info("뉴스 정리 완료: 수집 %d → 저장 %d · 종목링크 %d",
             res["collected"], res["stored"], res["links"])
    SUMMARY.update({"collected": res["collected"], "stored": res["stored"],
                    "links": res["links"]})
    # 테마 언급 빈도 기록. 수집 직후라야 그날 최신 건수가 잡힌다.
    # 기록 전용이고 실패를 삼키므로 이 모드의 종료 코드에 영향이 없다.
    freq = collect_news_freq(store, cfg=DEFAULT)
    SUMMARY["news_freq"] = {k: v for k, v in freq.items() if k != "top"}
    return EXIT_OK


def _instant_alerts(store: Store, args, via: str) -> dict | None:
    """[S] 경영권 분쟁 첫 보도 즉시 알림 (DISPUTE_NEWS_INSTANT). 꺼져 있으면 None.

    새 첫 보도마다 별도 메시지 1건을 **전체 수신자**에게 보낸다(종목 정보다). 그 종목 하나의
    현재가를 받아 "지금 ±x%" 를 싣고, 못 받으면 그 줄만 뺀다. 보낸 것은 sig_dispute_instant 에
    적는다(사건당 한 번). '표시함'으로 적지 않으므로 그날 밤 추천 메시지에는 그대로 실린다.
    **예외를 올리지 않는다** — 뉴스 수집·브리핑을 죽이지 않는다.
    """
    from stocknews import dispute_news as _dnews
    if not _dnews.instant_on():
        return None
    out: dict = {"via": via, "sent": 0}
    try:
        d = store.last_price_date()
        d = str(d)[:10] if d else None
        cands, info = _dnews.instant_candidates(store, d)
        out.update(info)
        tickers = []
        for r in cands:
            quote = _dnews.fetch_now(r["ticker"])
            text = _dnews.instant_text(store, d, r, quote)
            sent = _emit(text, args.dry_run)
            if sent and not args.dry_run:
                _dnews.record_instant(store, r, via=via, price_ok=bool(quote))
            if sent or args.dry_run:
                out["sent"] += 1
                tickers.append(str(r["ticker"]))
            else:
                out["failed"] = out.get("failed", 0) + 1
        if tickers:
            out["tickers"] = tickers
    except Exception as exc:  # noqa: BLE001 - 부가 알림
        out["error"] = f"{type(exc).__name__}: {exc}"[:160]
        log.exception("첫 보도 즉시 알림 실패 — 건너뜁니다: %s", exc)
    return out


def mode_dispute_watch(store: Store, args) -> int:
    """[S] 장중 경영권 분쟁 첫 보도 확인 (DISPUTE_NEWS_INSTANT · 평일 09:00~15:30 30분 간격).

    분쟁 관련 Google 검색 6개만 받아 정리하고(뉴스 표에 저장), 첫 보도를 감지한다.
    새 첫 보도가 있으면 바로 별도 메시지를 전체 수신자에게 보낸다(_instant_alerts).
    플래그가 꺼져 있거나 거래일 09:00~15:30 밖이면 아무것도 하지 않는다.
    수집·감지가 실패하면 예외로 끝난다(rc 1) — nightly 가 연속 실패를 세어 3회째에만 알린다.
    """
    from stocknews import dispute_news as _dnews
    if not _dnews.instant_on():
        SUMMARY.update({"skipped": True, "reason": "DISPUTE_NEWS_INSTANT off", "sent": 0})
        return EXIT_OK
    asof = now_kst()
    ok, why = should_scan_intraday(store, asof)
    t = asof.strftime("%H:%M")
    if ok and not ("09:00" <= t <= "15:35"):
        ok, why = False, f"장시간 밖 ({t})"
    if not ok and not args.ignore_window:
        SUMMARY.update({"skipped": True, "reason": why, "sent": 0})
        return EXIT_OK
    t0 = time.time()
    raw = _dnews.collect_watch()
    res = process_and_store(store, raw)
    det = _dnews.detect(store)
    SUMMARY.update({"requests": len(_dnews.WATCH_QUERIES), "collected": res["collected"],
                    "stored": res["stored"], "detect": det, "sent": 0})
    ins = _instant_alerts(store, args, "watch") or {}
    SUMMARY["instant"] = ins
    SUMMARY["sent"] = ins.get("sent", 0)
    SUMMARY["tickers"] = ins.get("tickers", [])
    SUMMARY["work_sec"] = round(time.time() - t0, 1)
    if ins.get("error"):
        raise RuntimeError(f"즉시 알림 실패: {ins['error']}")
    return EXIT_OK


def mode_brief_morning(store: Store, args) -> int:
    """아침 브리핑. 개장 전 밤사이 해외 + 매크로 + 내 종목."""
    if not args.no_collect:
        _collect_news(store, args)
    # 월요일이나 연휴 뒤에는 '최근 16시간'만 보면 주말 뉴스를 통째로
    # 놓친다. 마지막 거래일 마감 이후 전부를 덮도록 자동 확장한다.
    hours = args.news_hours
    if not args.no_auto_window:
        hours = news_window_hours(store, now_kst(), base=args.news_hours)
        if hours > args.news_hours:
            log.info("뉴스 창 확장 %d → %d시간 (마지막 거래일 %s)",
                     args.news_hours, hours, store.last_price_date())
    SUMMARY["news_hours"] = hours
    from stocknews.news_health import append_line
    text = render_morning_brief(store, now_kst(), hours=hours)
    if args.no_collect:
        # 아침은 수집하지 않는다(06:00 news 가 한다). 직전 news 회차의 결과를
        # 적고, 그 기록이 없으면 줄을 생략한다.
        from stocknews.news_health import last_news_round_line
        line, info = last_news_round_line(store)
        SUMMARY["news_source_line"] = {**info, "line": line}
        if line:
            text = append_line(text, line)
    else:
        text = append_line(text, _news_source_line(store, args, hours))
    _emit(with_regime_banner(store, text), args.dry_run)
    _news_v2_summary()
    return EXIT_OK


def _news_v2_summary() -> None:
    """[G] NEWS_V2 ON 일 때만 --json 에 렌더 요약을 싣는다. OFF 면 아무것도 안 한다."""
    from stocknews import news_v2
    if news_v2.enabled():
        SUMMARY["news_v2"] = dict(news_v2.LAST_INFO)


def mode_brief_evening(store: Store, args) -> int:
    """저녁 뉴스 정리. 오늘 추천 10선과 교차해서 보여준다."""
    if not args.no_collect:
        _collect_news(store, args)

    if _cfg.PAPER_TRACKING or _cfg.DAILY_LIST_V2:
        return _brief_evening_v2(store, args)

    from stocknews import paper_render as _pr
    if _pr.reco_line_mode() != "off":
        # ① 이 없는 예전 경로다. 넣을 자리가 없으므로 넣지 않고 알린다.
        log.warning("DAILY_RECO_LINE=%s 무시 — 종목 부분(①)이 있는 경로"
                    "(PAPER_TRACKING 또는 DAILY_LIST_V2)에서만 동작합니다",
                    _pr.reco_line_mode())
        SUMMARY["reco_line"] = {"mode": _pr.reco_line_mode(),
                                "skipped": "no_stock_block"}

    picks = None
    foot = None
    rec = store.reco_history(days=1)
    if rec is not None and not rec.empty:
        # 오늘 추천 목록을 렌더러가 쓰는 최소 형태로 재구성한다.
        picks = [(r["slot"], _RecoRow(r)) for _, r in rec.iterrows()]
        # [B] 추천 필터가 켜져 있으면 발송 대상(새 추천 + 추천 유지)만 남기고
        # 종목 부분 맨 아래에 '오늘 제외 — ...' 한 줄. 전부 OFF 면 그대로.
        from stocknews import send_filter as sf
        if sf.any_on():
            from stocknews import v2_hooks as hk
            d0 = str(rec.iloc[0]["d"])
            keep = {t["ticker"] for t in hk.send_targets(store, d0)}
            picks = [(s_, r_) for s_, r_ in picks if r_.ticker in keep]
            line = hk.exclusion_line(store, d0)
            foot = [line] if line else None
            SUMMARY["send_filter"] = {"d": d0, "targets": len(picks),
                                      "line": line}

    from stocknews.news_health import append_line
    text = append_line(render_evening_brief(
        store, now_kst(), picks=picks, hours=args.news_hours,
        foot_lines=foot), _news_source_line(store, args, args.news_hours))
    _emit(with_regime_banner(store, text), args.dry_run)
    SUMMARY.update({"news_hours": args.news_hours,
                    "picks": 0 if picks is None else len(picks)})
    _news_v2_summary()
    # 텍스트 **뒤에** 관심종목 차트 앨범 1개. 텍스트는 이미 나갔으므로
    # 여기서 무엇이 실패해도 브리핑에는 영향이 없다(_send_charts 와 같은 격리).
    _send_watch_charts(store, args)
    return EXIT_OK


def _send_watch_charts(store: Store, args) -> None:
    """관심종목 중 **당일 스캔** 등급이 매겨진 종목의 차트 앨범.

    '당일' = 최신 스캔일이 최신 거래일(last_price_date)과 같을 때만. daily 가
    오늘 실패해 스냅샷이 어제 것이면 어제 차트를 오늘 것처럼 보내지 않는다.
    대상 0개면 앨범 없이 끝난다 (SUMMARY.watch_charts.eligible = 0).
    """
    info: dict = {"eligible": 0}
    try:
        from stocknews import chart as ch
        sc = store.scan_history(days=1)
        if sc is None or sc.empty:
            info["skipped"] = "no_scan"
        else:
            scan_d = str(sc["d"].max())
            last_d = store.last_price_date()
            info["scan_date"] = scan_d
            if last_d and scan_d != str(last_d):
                info["skipped"] = f"stale_scan (최신 거래일 {last_d})"
            else:
                jobs = ch.watchlist_jobs(sc[sc["d"] == scan_d], DEFAULT)
                if jobs:
                    _send_charts(store, args, scan_d, jobs=jobs,
                                 key="watch_charts", prefix="W",
                                 header=ch.watchlist_header(len(jobs), scan_d))
                    SUMMARY["watch_charts"]["scan_date"] = scan_d
                    SUMMARY["watch_charts"]["tickers"] = [j.ticker for j in jobs]
                    return
    except Exception as exc:  # noqa: BLE001 - 앨범은 부가 정보다
        info["error"] = f"{type(exc).__name__}: {exc}"[:200]
        log.warning("관심종목 차트 앨범 준비 실패 — 텍스트 브리핑은 이미 끝났습니다"
                    " (%s)", info["error"])
    SUMMARY["watch_charts"] = info
    log.info("관심종목 차트 앨범 없음 (%s)",
             info.get("skipped") or info.get("error") or "등급 매겨진 관심종목 0")


def _paper_update(store, d) -> dict:
    """[v2 D] 추적 갱신. 실패해도 발송은 계속한다."""
    from stocknews import paper
    try:
        st = paper.update(store, upto=d)
    except Exception as exc:  # noqa: BLE001
        log.exception("추천 추적 갱신 실패 — 발송은 계속: %s", exc)
        SUMMARY["paper"] = {"error": f"{type(exc).__name__}: {exc}"[:200]}
        return {}
    data = st.pop("_data", None)
    SUMMARY["paper"] = st
    if st.get("warning"):
        SUMMARY.setdefault("warnings", []).append(st["warning"])
    return {"data": data}


def _brief_evening_v2(store, args) -> int:
    """[v2 D·F] 평일 저녁 브리핑 — 뉴스 + 종목 부분(①②③④).

    관심종목 목록·관심종목 앨범은 DAILY_LIST_V2 면 빠진다. 앨범은 ① 종목만.
    ① 이 실제로 발송되면(dry-run 아님, 한 명 이상 수신) 발송 기록을 남긴다
    — 추적 편입의 근거다(PAPER_TRACKING 이면 다음 거래일 시가에 편입).
    """
    from stocknews import paper, paper_render
    d = paper.brief_date(store, getattr(args, "asof", None))
    SUMMARY.update({"news_hours": args.news_hours, "trade_date": d})
    if d is None:
        log.error("시세가 없어 기준 거래일을 정할 수 없습니다")
        return EXIT_PRECOND
    pdata = None
    if _cfg.PAPER_TRACKING:
        pdata = _paper_update(store, d).get("data")
    block, info = paper_render.weekday_block(store, d, pdata=pdata)
    asof = _asof(args)
    show_watch = not _cfg.DAILY_LIST_V2
    text = render_evening_brief(store, asof, picks=None, hours=args.news_hours,
                                stock_block=block, watchlist=show_watch)
    if len(text) > paper_render.TEXT_LIMIT and _cfg.PAPER_TRACKING:
        # ③ 을 먼저 줄인다. 그래도 넘으면 send_telegram 이 4,096 자로 나눈다.
        room = paper_render.TEXT_LIMIT - (len(text) - len(block))
        block, info = paper_render.weekday_block(store, d, pdata=pdata,
                                                 limit_room=max(0, room))
        text = render_evening_brief(store, asof, picks=None,
                                    hours=args.news_hours, stock_block=block,
                                    watchlist=show_watch)
    # [G] 맨 아래 '뉴스 소스 n개 중 m개 수집' 한 줄(사용자 지시 추가). ③ 축소
    # 예산에는 넣지 않는다 — 넣으면 경계 근처에서 ③ 내용이 바뀐다.
    from stocknews.news_health import append_line
    text = append_line(text, _news_source_line(store, args, args.news_hours))
    SUMMARY.update({"picks": info.get("rows", 0),
                    "new_recos": info.get("new_tickers", []),
                    "stale_recos": info.get("stale"),
                    "tracking": info.get("tracking"),
                    "text_len": len(text)})
    # [C] 국면 배너는 맨 위 한 줄 (REGIME_BANNER OFF 면 그대로).
    text = with_regime_banner(store, text)
    sent = _emit(text, args.dry_run)
    if sent and info.get("new_tickers"):
        SUMMARY["sends_recorded"] = paper.record_sends(
            store, d, info["new_tickers"], paper.KIND_NEW)
    _daily_reco_line(store, args, d, info, brief_sent=sent)
    if info.get("new_rows"):
        from stocknews.chart import brief_rows
        rows = brief_rows(info["new_rows"])         # rank = ① 의 번호 (【최종 추천】 과 같은 입력)
        _send_charts(store, args, d, rows=rows, key="new_charts", prefix="N")
    if show_watch:
        _send_watch_charts(store, args)
    return EXIT_OK


def _daily_reco_line(store, args, d: str, info: dict, brief_sent=None) -> None:
    """DAILY_RECO_LINE — "오늘 기록된 추천" 문단의 집계와 별도 발송.

    all   : 문단은 이미 브리핑 안(① 바로 위)에 있다. 여기서는 집계만 싣는다.
    admin : 브리핑은 그대로다. 같은 문단을 관리자 채팅에만 별도 메시지로 보낸다.
    separate : 브리핑은 그대로다. admin 과 같은 별도 메시지를 전체 수신자에게
            보낸다. 일부 수신자만 실패하면 `_emit` 이 수신자별로 로그와
            SUMMARY.send_failures 에 남기고(여기서 kind=reco_line 을 붙인다)
            main() 이 exit 2 로 올린다 — nightly 의 관리자 알림에 그 수신자가
            실린다.
    off   : 아무것도 하지 않는다(SUMMARY 도 그대로).
    recos 는 읽기만 한다. 발송 기록(paper.record_sends)과 무관하다 — 이 목록에
    실렸다고 추적에 편입되지 않는다. 실패해도 브리핑(이미 나감)에는 영향이 없다.

    [S] 신호 후보 플래그가 켜져 있으면 문단이 여러 구역이 된다. 4,096자를 넘으면
    구역 단위로 나눠 여러 메시지로 보낸다(signals.pack_messages). 실제로 나간 첫 보도는
    표시했다고 기록하고(다음 회차에 다시 싣지 않는다), 신호 부분의 오류는 관리자에게만
    한 줄 알린다 — 그때도 【점수】 줄은 나간다.
    """
    from stocknews import paper_render
    mode = paper_render.reco_line_mode()
    if mode == "off":
        return

    def _after(sig: dict | None, sent) -> None:
        if not sig:
            return
        _signal_alert("기록된 추천 메시지", sig.get("errors"), args.dry_run)
        if sent and not args.dry_run and sig.get("news_ids"):
            try:
                from stocknews import dispute_news as _dnews
                SUMMARY["reco_line"]["news_marked"] = _dnews.mark_shown(store, sig["news_ids"])
            except Exception as exc:  # noqa: BLE001 - 기록 전용
                _signal_alert("첫 보도 표시 기록", [f"{type(exc).__name__}: {exc}"[:160]],
                              args.dry_run)

    def _public(rinfo: dict) -> dict:
        """SUMMARY 에 싣는 집계 — 메시지 본문(signals.messages)은 뺀다."""
        if "signals" not in rinfo:
            return dict(rinfo)
        sig = {k: v for k, v in rinfo["signals"].items() if k != "messages"}
        return {**rinfo, "signals": sig}

    if mode == "all":
        if info.get("reco_line"):
            SUMMARY["reco_line"] = {"mode": mode, **_public(info["reco_line"])}
            _after(info["reco_line"].get("signals"), brief_sent)
        return
    try:
        lines, rinfo = paper_render.reco_line_block(store, d, chart_rows=info.get("new_rows"))
        text = "\n".join(lines)
        sig = rinfo.get("signals")
        msgs = (sig or {}).get("messages") or [text]
        SUMMARY["reco_line"] = {"mode": mode, **_public(rinfo), "len": len(text)}
        if len(msgs) > 1:
            SUMMARY["reco_line"]["parts"] = [len(m) for m in msgs]
        if mode == "admin":
            sent = None
            for m in msgs:
                r = _emit_admin(m, args.dry_run)
                sent = r if sent is None else (sent or r)
            SUMMARY["reco_line"]["sent"] = sent
            _after(sig, sent)
            return
        # separate — 전체 수신자. 이 메시지에서 새로 생긴 실패만 골라 표시한다.
        SUMMARY["reco_line"]["to"] = "all"
        n0 = len(SUMMARY.get("send_failures", []))
        sent = None
        for m in msgs:
            r = _emit(m, args.dry_run)
            sent = r if sent is None else (sent or r)
        SUMMARY["reco_line"]["sent"] = sent
        new = SUMMARY.get("send_failures", [])[n0:]
        if new:
            for f in new:
                f["kind"] = "reco_line"
            failed = [f"{f.get('chat', '????')}: {f.get('status') or '무응답'}"
                      for f in new]
            SUMMARY["reco_line"]["failed"] = failed
            log.error("기록된 추천 목록(전체 수신자) %d명 실패 — 수신자 %s · "
                      "브리핑 본문은 이미 나갔습니다", len(new), ", ".join(failed))
        _after(sig, sent)
    except Exception as exc:  # noqa: BLE001 - 부가 메시지다
        SUMMARY.setdefault("reco_line", {"mode": mode})["error"] = (
            f"{type(exc).__name__}: {exc}"[:200])
        log.warning("기록된 추천 목록(%s) 발송 실패 — 브리핑은 이미 "
                    "끝났습니다 (%s)", "관리자" if mode == "admin" else "전체 수신자",
                    SUMMARY["reco_line"]["error"])


def _paper_sunday(store, args, asof, trade_d: str | None) -> int:
    """[v2 D] 일요일 — 새 추천 목록 대신 주간 성적표 + 코호트별 수익률 막대
    1장 + 이번 주 새 추천 차트 앨범(없으면 생략). 발송에서 빠진 상세(최대
    낙폭·유형별·국면별)는 그 주 주간 파일(weekly_<기준 거래일>.txt)에 덧붙인다."""
    from stocknews import paper, paper_render
    from stocknews.chart import chart_path
    trade_d = trade_d or paper.brief_date(store, None)
    SUMMARY.update({"trade_date": trade_d, "paper_scorecard": True,
                    "reco_sent": False})
    if trade_d is None:
        return EXIT_PRECOND
    pdata = _paper_update(store, trade_d).get("data")
    pd_ = pdata or paper.PaperData(store, trade_d)
    text, info = paper_render.sunday_scorecard(store, asof, trade_d, pdata=pd_)
    SUMMARY["scorecard"] = {k: v for k, v in info.items()
                            if k not in ("week_tickers", "messages")}
    # 상한을 넘으면 ③ 이 다음 메시지로 떨어져 있다(종목 생략 없음).
    for msg in info.get("messages") or [text]:
        _emit(msg, args.dry_run)
    try:
        detail = paper_render.sunday_detail(pd_, trade_d, asof)
        dpath = append_weekly_section(trade_d, detail,
                                      paper_render.SUNDAY_DETAIL_HEAD)
        SUMMARY["sunday_detail_file"] = str(dpath) if dpath else None
    except Exception as exc:  # noqa: BLE001 - 파일은 부가 기록
        log.warning("일요일 상세 파일 기록 실패 — 건너뜀: %s", exc)
        SUMMARY["sunday_detail_error"] = f"{type(exc).__name__}: {exc}"[:200]
    try:
        pts = paper_render.curve_points(pd_, trade_d)
        path = paper_render.curve_chart(
            pd_, trade_d, chart_path(trade_d, 0, "curve", DEFAULT, prefix="P"))
        if path is not None:
            cap = paper_render.curve_caption(pts, trade_d)
            SUMMARY["curve_chart"] = str(path)
            if args.dry_run:
                _say("-" * 62)
                _say(f"[코호트 차트 1장] {path}")
                _say("    " + cap.replace("\n", "\n    "))
            else:
                send_album([(path, cap)])
    except Exception as exc:  # noqa: BLE001 - 차트는 부가 정보
        log.warning("코호트 차트 실패 — 건너뜀: %s", exc)
        SUMMARY["curve_chart_error"] = f"{type(exc).__name__}: {exc}"[:200]
    wk = info.get("week_tickers") or []
    if wk:
        # 이번 주 새로 추천된 종목만. 신호일의 recos 행으로 그린다.
        rec = store.recos_between(info["week"][0], info["week"][1])
        pos = paper.PaperBook(store).positions()
        pos = pos[pos["signal_d"].between(info["week"][0], info["week"][1])]
        keys = set(zip(pos["signal_d"], pos["ticker"]))
        rows = rec[[(str(d), str(t)) in keys
                    for d, t in zip(rec["d"], rec["ticker"])]]
        rows = rows.drop_duplicates("ticker").reset_index(drop=True)
        rows["rank"] = range(1, len(rows) + 1)
        if len(rows):
            _send_charts(store, args, trade_d, rows=rows, key="week_charts",
                         prefix="P")
    return EXIT_OK


def mode_paper(store: Store, args) -> int:
    """[v2 D] 추천 추적 갱신 / 소급 편입(--backfill). nightly 밖 1회성 명령.

    --backfill : 운영 로그(--sent-log-dir, 기본 logs)에서 실제 발송된 추천
                 기준일을 찾아 발송 기록을 만들고, 같은 날짜로 편입·성적·
                 무작위 대조군·그림자 청산을 채운다. 다시 돌려도 같다(추가 전용).
    """
    from stocknews import paper
    t0 = time.time()
    upto = paper.brief_date(store, getattr(args, "asof", None))
    if args.backfill:
        st = paper.backfill(store, log_dir=args.sent_log_dir, upto=upto)
        SUMMARY["event_counts"] = paper.event_counts(
            store, st.get("sent_dates") or [])
    else:
        st = paper.update(store, upto=upto)
    st.pop("_data", None)
    SUMMARY["paper"] = st
    book = paper.PaperBook(store)
    pos = book.positions()
    SUMMARY["totals"] = {
        "positions": int(len(pos)),
        "enrolled": int((pos["enrolled"] == 1).sum()) if len(pos) else 0,
        "not_enrolled": int((pos["enrolled"] == 0).sum()) if len(pos) else 0,
        "results": int(len(book.results())),
        "bundles": int(len(book.bundles())),
        "random_results": int(len(book.random_results())),
        "shadow": int(len(book.shadow())),
    }
    SUMMARY["elapsed_paper_sec"] = round(time.time() - t0, 1)
    return EXIT_PARTIAL if st.get("errors") else EXIT_OK


class _RecoRow:
    """recos 테이블 행을 렌더러가 기대하는 속성 형태로 감싼다.

    ScreenResult 전체를 다시 계산하지 않기 위한 얇은 어댑터다.
    저녁 브리핑은 종목명/코드/점수만 필요하다.
    """

    __slots__ = ("ticker", "name", "price", "grade",
                 "value_score", "trend_score")

    def __init__(self, row):
        self.ticker = str(row["ticker"])
        self.name = str(row["name"])
        self.price = float(row["price"]) if row["price"] is not None else 0.0
        self.grade = str(row["grade"])
        self.value_score = float(row["value_score"] or 0.0)
        self.trend_score = float(row["trend_score"] or 0.0)


def mode_brief_weekly(store: Store, args) -> int:
    """주간 뉴스 테마 부침."""
    shift = theme_shift(store, week_days=args.week_days)
    _emit(render_news_weekly(shift, now_kst()), args.dry_run)
    # theme_shift 는 DataFrame 을 준다 (index=category, delta 내림차순).
    SUMMARY.update({"week_days": args.week_days,
                    "categories": int(len(shift)),
                    "top_rising": (str(shift.index[0]) if len(shift) else None),
                    "top_falling": (str(shift.index[-1]) if len(shift) else None)})
    return EXIT_OK


def mode_credit_probe(store: Store, args) -> int:
    """신용잔고 자동 수집 가능성 진단.

    2026-08 조사 결론은 '불가'다. KRX 는 종목별 신용거래융자 잔고를
    공개하지 않는다. 그 결론을 문서에만 적어두면 KRX 가 정책을 바꿨을 때
    아무도 모르므로, 실행 시점에 엔드포인트와 메뉴를 다시 확인한다.
    """
    td = (args.date or store.last_price_date() or
          now_kst().strftime("%Y-%m-%d"))
    ymd = str(td).replace("-", "")[:8]
    extra = (args.bld,) if args.bld else ()
    rep = krx_diagnose(ymd, extra_blds=extra)
    SUMMARY["diagnose"] = rep

    _say(f"\n신용잔고 자동 수집 진단 (기준일 {ymd})\n")

    ep = rep.get("endpoint", {})
    if ep.get("reachable"):
        _say(f"  엔드포인트   응답함 (HTTP {ep.get('status')})")
    elif ep.get("login_required"):
        _say(f"  엔드포인트   로그인 필요 — HTTP {ep.get('status')} "
             f"{ep.get('body')}")
        _say("               익명 조회 경로가 닫혔습니다.")
    else:
        _say(f"  엔드포인트   실패 — {ep.get('status') or ep.get('note')}")

    mn = rep.get("menu", {})
    hits = mn.get("credit_hits") or []
    if mn.get("ok"):
        _say(f"  통계 메뉴     {mn.get('menus')}개 중 신용거래융자 화면 "
             f"{len(hits)}건")
        for h in hits:
            _say(f"                - {h}")
    else:
        _say(f"  통계 메뉴     확인 실패 — {mn.get('status') or mn.get('note')}")

    for t in rep.get("bld_tested") or []:
        mark = "OK " if t["usable"] else "   "
        _say(f"  {mark}bld       {t['bld']}  rows={t['rows']}")

    cov = store.credit_coverage()
    _say(f"\n  수동 주입     {cov['with_credit']}/{cov['active']}종목")
    _say(f"\n  판정: {rep.get('verdict')}\n")
    for i, s in enumerate(rep.get("next_steps") or [], 1):
        _say(f"    {i}. {s}")
    _say()

    SUMMARY.update({"verdict": rep.get("verdict"),
                    "coverage": cov,
                    "menu_hits": len(hits)})
    return EXIT_OK if rep.get("verdict") == "가능" else EXIT_PRECOND


def mode_kiwoom_plan(store: Store, args) -> int:
    """키움 OpenAPI+ 수집 계획 + 환경 준비도.

    OCX 를 건드리지 않으므로 64비트 본체에서 그대로 돌아간다. 실제 조회는
    32비트 `kiwoom_bridge.py` 가 한다.

    전종목이 왜 안 되는지를 말이 아니라 수치로 낸다. 시간당 1,000건
    제한이 지배적이라 2,800종목은 세 시간이 걸린다.
    """
    env = kiwoom_env()
    plan = kiwoom_plan(store, limit=args.kw_limit, scan_days=args.kw_days)
    SUMMARY["kiwoom_env"] = {k: v for k, v in env.items() if k != "missing"}
    SUMMARY["kiwoom_plan"] = {k: v for k, v in plan.items() if k != "tickers"}

    rest_ready = kiwoom_rest.credentials_from_env() is not None
    rest_base = kiwoom_rest.base_url_from_env()
    rest_limiter = kiwoom_rest.limiter_from_env()
    rest_caps = [cap for _, cap in rest_limiter.windows]
    rest_eta = kiwoom_estimate(plan["targets"], per_second=rest_caps[0],
                               per_minute=rest_caps[1], per_hour=rest_caps[2])
    SUMMARY["kiwoom_rest"] = {
        "ready": rest_ready, "base_url": rest_base,
        "per_second": rest_caps[0], "per_minute": rest_caps[1],
        "per_hour": rest_caps[2],
        "limits_published": kiwoom_rest.LIMITS_ARE_PUBLISHED,
        "eta_sec": round(rest_eta, 1),
    }

    _say("\n키움 REST 경로 (권장 · 에이전트가 직접 실행 가능)")
    _say(f"  도메인         {rest_base}")
    _say(f"  앱키/시크릿    {'설정됨' if rest_ready else '미설정 (.env)'}")
    _say(f"  유량 기본값    초당 {rest_caps[0]} / 분당 {rest_caps[1]} "
         f"/ 시간당 {rest_caps[2]}")
    _say("  ! 키움이 REST 유량 제한 수치를 공개하지 않습니다. 보수적 "
         "기본값으로 시작해")
    _say("    return_code 1700/1701/1702 나 HTTP 429 를 받으면 스스로 "
         "절반으로 줄입니다.")
    _say(f"  예상 소요      {rest_eta / 60:.1f}분  ({plan['targets']}종목)")
    if not rest_ready:
        _say("  준비: https://openapi.kiwoom.com 에서 앱 등록 후 "
             ".env 의 KIWOOM_APP_KEY / KIWOOM_APP_SECRET 를 채우십시오.")

    bit_note = ""
    if env.get("ocx_wow64_only"):
        bit_note = "  (InprocServer32 가 WOW6432Node 에만 = 32비트 전용)"
    _say(f"\n키움 OpenAPI+ (구 OCX 경로)  (파이썬 {env['python_bits']}비트)")
    _say(f"  OCX 파일       {env['ocx_inproc_path'] or '없음'}")
    _say(f"  COM 등록       {env['ocx_registered']}{bit_note}")
    _say(f"  TR 정의 파일   {env['tr_defs']}")
    _say(f"  pywin32 {env['win32com']}   PyQt5 {env['PyQt5']}   "
         f"KOA Studio {env['koa_studio']}")
    _say(f"  준비 완료      {env['ready']}")
    if env["missing"]:
        _say("\n  남은 준비:")
        for i, m in enumerate(env["missing"], 1):
            _say(f"    {i}. {m}")

    lim = plan["limits"]
    _say(f"\n호출 제한  초당 {lim['per_second']} / 분당 {lim['per_minute']} "
         f"/ 시간당 {lim['per_hour']}  (안전마진 적용 "
         f"{plan['safe_limits']['per_hour']}/시간)")
    _say("  분당·시간당 제한에 걸리면 프로그램을 재실행해야 하므로 "
         "여유를 둡니다.")

    _say(f"\n수집 대상  {plan['targets']}종목 / 활성 {plan['active_tickers']}종목")
    for reason, n in plan["by_reason"].items():
        _say(f"    {reason:12s} {n}종목")
    _say(f"\n  예상 소요    {plan['eta_sec'] / 60:.1f}분  "
         f"({plan['requests']}건)")
    _say(f"  전수조사면   {plan['full_scan_eta_sec'] / 3600:.2f}시간  "
         f"({plan['full_scan_requests']}건)  <- 매일 불가")
    if not plan["feasible_daily"]:
        _say("  ! 대상이 많아 1시간을 넘습니다. --kw-limit 을 줄이십시오.")

    cov = plan.get("coverage_now")
    if cov:
        _say(f"\n현재 신용잔고 커버리지  {cov['with_credit']}/{cov['active']}종목"
             f" · 기준일 {cov['asof'] or '-'}")

    if args.write_targets:
        p = Path(args.write_targets)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join(plan["tickers"]) + "\n", encoding="utf-8")
        _say(f"\n대상 목록 기록 -> {p}  ({len(plan['tickers'])}종목)")
        _say("  REST 경로(권장):")
        _say(f"    hermes\\run.cmd --mode credit-kiwoom --targets-file {p}")
    else:
        _say("\n  목록을 파일로 뽑으려면: --write-targets "
             "data/kiwoom_targets.txt")
    _say()

    if not plan["targets"]:
        log.warning("대상이 0종목입니다. 먼저 --mode daily 로 스캔 이력을 "
                    "만들거나 포지션을 등록하십시오.")
        return EXIT_PRECOND
    # 준비 판정은 REST 를 기준으로 한다. OCX 는 이제 대체 경로이고, 그쪽이
    # 안 돼 있다고 exit 4 를 내면 REST 가 준비된 환경에서도 계속 실패한다.
    if rest_ready or env["ready"]:
        return EXIT_OK
    return EXIT_PRECOND


def mode_credit_kiwoom(store: Store, args) -> int:
    """키움 REST(ka10013)로 종목별 신용잔고를 실측 수집한다.

    OCX 브릿지를 대체하는 경로다. 32비트 프로세스도, 로그인 창도, 필드명
    탐침도 필요 없다. 앱키/시크릿만 `.env` 에 있으면 무인으로 돈다.

    조회 전용이다. 주문 TR 은 호출하지 않는다 (AGENTS.md 8장).

    대상은 전종목이 아니다. 유량 제한 때문에 판정을 바꾸는 종목만 고른다
    (`--mode kiwoom-plan` 이 그 계획을 보여준다).
    """
    creds = kiwoom_rest.credentials_from_env()
    if not creds:
        log.error("KIWOOM_APP_KEY / KIWOOM_APP_SECRET 가 없습니다. "
                  ".env 에 넣으십시오 (발급: https://openapi.kiwoom.com).")
        SUMMARY.update({"skipped": True, "reason": "no_credentials"})
        return EXIT_PRECOND

    trade_date = args.date or store.last_price_date()
    if not trade_date:
        log.error("시세가 없어 기준일을 정할 수 없습니다. "
                  "--mode master -> update 를 먼저 실행하십시오.")
        SUMMARY.update({"skipped": True, "reason": "no_prices"})
        return EXIT_PRECOND

    if args.targets_file:
        p = Path(args.targets_file)
        if not p.exists():
            log.error("대상 파일이 없습니다: %s "
                      "(--mode kiwoom-plan --write-targets 로 만드십시오)", p)
            SUMMARY.update({"skipped": True, "reason": "no_targets_file"})
            return EXIT_PRECOND
        tickers = [ln.strip() for ln in p.read_text(encoding="utf-8").splitlines()
                   if ln.strip()]
        origin = str(p)
    else:
        plan = kiwoom_plan(store, limit=args.kw_limit, scan_days=args.kw_days)
        tickers = plan["tickers"]
        origin = f"build_plan(limit={args.kw_limit})"

    if not tickers:
        log.error("대상이 0종목입니다. --mode daily 로 스캔 이력을 만들거나 "
                  "포지션을 등록하십시오.")
        SUMMARY.update({"skipped": True, "reason": "no_targets"})
        return EXIT_PRECOND

    base = kiwoom_rest.base_url_from_env(mock=args.kiwoom_mock)
    limiter = kiwoom_rest.limiter_from_env()
    eta = kiwoom_estimate(len(tickers),
                          per_second=limiter.windows[0][1],
                          per_minute=limiter.windows[1][1],
                          per_hour=limiter.windows[2][1])
    log.info("키움 REST %s · 대상 %d종목 · 기준일 %s · 예상 %.1f분",
             base, len(tickers), trade_date, eta / 60)

    # 상장주식수는 잔고(remn) 단위를 검증하는 데 쓴다. 문서에 단위가 없다.
    try:
        meta = store.ticker_meta()
        listed = {t: float(v) for t, v in meta["shares"].dropna().items()
                  if float(v) > 0}
    except Exception as exc:  # noqa: BLE001
        log.debug("상장주식수 조회 실패: %s", exc)
        listed = {}

    client = kiwoom_rest.KiwoomRestClient(
        *creds, base_url=base, limiter=limiter,
        max_retries=args.kw_retries)

    def _progress(i: int, total: int, code: str) -> None:
        if i == 1 or i % 25 == 0 or i == total:
            log.info("  %d/%d  %s", i, total, code)

    try:
        rows, stats = kiwoom_rest.collect_credit(
            client, tickers, trade_date=str(trade_date),
            listed_shares=listed, max_pages=args.kw_pages,
            progress=_progress)
    except kiwoom_rest.CredentialsMissing as exc:
        log.error("%s", exc)
        SUMMARY.update({"skipped": True, "reason": "no_credentials"})
        return EXIT_PRECOND
    except kiwoom_rest.AuthError as exc:
        log.error("인증 실패: %s", exc)
        SUMMARY.update({"error": str(exc), "reason": "auth"})
        return EXIT_PRECOND

    out = Path(args.kiwoom_out)
    written = write_credit_csv(rows, out)
    res = refresh_credit(store, out, source="kiwoom")
    cov = res.get("coverage") or store.credit_coverage()

    SUMMARY.update({"base_url": base, "targets": len(tickers),
                    "origin": origin, "trade_date": str(trade_date),
                    "csv": str(out), "written": written,
                    "stored": res.get("stored"),
                    "derived": res.get("derived"),
                    "coverage": cov, "by_source": store.credit_sources()})
    SUMMARY.update({k: v for k, v in stats.items() if k != "failures"})
    SUMMARY["failures"] = stats.get("failures")

    _say(f"\n키움 REST 신용잔고  {base}")
    _say(f"  대상 {len(tickers)}종목 · 응답 {stats['answered']} · "
         f"기록 {written} · 실패 {stats['failed']}")
    _say(f"  잔고 단위    {stats['share_unit_note']}")
    _say(f"  CSV          {out}")
    _say(f"  DB 적재      {res.get('stored')}종목 (source=kiwoom)")
    _say(f"  커버리지     {cov['with_credit']}/{cov['active']}종목 "
         f"· 최신 기준일 {cov['asof'] or '-'}")
    for src, info in (store.credit_sources() or {}).items():
        _say(f"    {src:12s} {info['n']:5d}종목  기준일 {info['asof'] or '-'}")
    _say()

    if not written:
        log.warning("기록된 종목이 0건입니다. 실패 사유를 확인하십시오.")
        # reason 을 반드시 남긴다. 비워 두면 nightly 가 이 exit 4 를 '키
        # 없음'과 구분하지 못한다. 2026-09-03~10 매일 300/300 종목이 8050
        # 인증 실패였는데 '기대된 스킵'으로 세어져 "실패 없음"이 나갔다.
        SUMMARY["reason"] = "all_failed" if stats["failed"] else "no_rows"
        return EXIT_PRECOND
    return EXIT_PARTIAL if _partial(written, stats["failed"]) else EXIT_OK


def mode_collect_dividends(store: Store, args) -> int:
    """배당 실적 수집 (OpenDART). **월 1회 갱신용이다.**

    nightly 에 넣지 않는다. 배당은 사업보고서 시즌(3월)에만 바뀌므로
    매일 도는 것은 DART 호출을 태우는 짓이다. 스케줄은 월 1회로 잡고,
    중간에 끊기면 같은 명령을 다시 부르면 된다 — `--div-ttl` 일 안에
    이미 받은 종목은 건너뛴다.

    호출 수를 줄인 근거는 `dividend_data` 모듈 독스트링에 있다. 응답
    하나가 3개 사업연도를 주므로 5년치가 종목당 2회다.
    """
    if not dart_key_present():
        log.error("DART_API_KEY 가 없습니다. .env 에 넣으십시오 "
                  "(발급: https://opendart.fss.or.kr).")
        SUMMARY.update({"skipped": True, "reason": "no_dart_key"})
        return EXIT_PRECOND

    if not store.active_tickers():
        log.error("종목 마스터가 비어 있습니다. --mode master 를 먼저 "
                  "실행하십시오.")
        SUMMARY.update({"skipped": True, "reason": "no_master"})
        return EXIT_PRECOND

    base = args.div_year or latest_fiscal_year()
    t0 = time.time()

    def _progress(i: int, total: int, code: str) -> None:
        if i == 1 or i % 100 == 0 or i == total:
            log.info("  %d/%d  %s", i, total, code)

    res = collect_dividends(
        store, years=args.div_years, base_year=base, limit=args.limit,
        ttl_days=args.div_ttl, force=args.force,
        with_cashflow=not args.div_no_cashflow, progress=_progress)

    if res.get("error"):
        log.error("배당 수집 전제조건 미충족: %s", res["error"])
        SUMMARY.update({k: v for k, v in res.items() if k != "failures"})
        return EXIT_PRECOND

    took = time.time() - t0
    done = res["stored"] + res["failed"]
    per = (took / done) if done else 0.0
    cov = res.get("coverage") or {}
    # 전종목 1회 소요를 실측값으로 환산해 남긴다. 추정이 아니라 이번
    # 실행의 종목당 실측 시간을 쓴다.
    full = cov.get("active", 0) * per

    SUMMARY.update({k: v for k, v in res.items() if k != "failures"})
    SUMMARY.update({"sec_per_ticker": round(per, 3),
                    "full_scan_min": round(full / 60.0, 1)})
    SUMMARY["failures"] = res.get("failures")

    _say(f"\n배당 실적 수집  기준 사업연도 {base} · 최근 {args.div_years}년")
    _say(f"  대상 {res['targets']}종목 · 적재 {res['stored']} · "
         f"실패 {res['failed']} · TTL 스킵 {res['skipped_ttl']}")
    _say(f"  DART 호출 {res['calls']}회 · 종목당 {per:.2f}초")
    _say(f"  전종목 1회 환산 {full / 60.0:.1f}분 "
         f"({cov.get('active', 0)}종목 기준)")
    for st, n in sorted(res.get("by_status", {}).items()):
        _say(f"    {st:<10} {n:6d}행")
    _say(f"  커버리지     {cov.get('collected', 0)}/{cov.get('active', 0)}종목"
         f" · 배당 {cov.get('paid', 0)} · 무배당 {cov.get('no_dividend', 0)}")
    if res.get("no_corp_code"):
        _say(f"  corp_code 없음 {res['no_corp_code']}종목 (비상장 매핑 누락)")
    _say()

    if not res["stored"] and res["targets"]:
        log.warning("적재 0종목 — 실패 사유를 확인하십시오: %s",
                    res.get("failures")[:3])
        return EXIT_PRECOND
    return EXIT_PARTIAL if _partial(res["stored"], res["failed"]) else EXIT_OK


def mode_dividend_report(store: Store, args) -> int:
    """월간 배당 팩트 리포트. **텔레그램 발송은 매월 첫 토요일 1회.**

    발송일이 아니어도 계산은 한다. 필터 판정을 저장해 두면 나중에 '그때
    무엇이 통과했나'를 되짚을 수 있고, 사람이 아무 날에 명령을 쳐서
    표를 확인할 수도 있어야 한다. 발송만 요일로 묶는다 (12장과 같은
    이유다 — 알림 빈도가 판단을 지배하지 않게).
    """
    allowed, reason = report_send_allowed(cfg=DEFAULT, force=args.force)
    rep = build_dividend_report(
        store, DEFAULT, trade_date=args.date or None,
        base_year=args.div_year or None, force_screen=args.force)

    scr = rep.get("screen") or {}
    SUMMARY.update({
        "trade_date": rep.get("trade_date"), "base_year": rep.get("base_year"),
        "dow": now_kst().weekday(), "send_reason": reason,
        "evaluated": rep.get("evaluated", 0), "passed": rep.get("passed", 0),
        "stored": scr.get("stored", 0), "funnel": rep.get("funnel"),
        "rows": len(rep.get("rows") or []),
        "confirmed_calendar": rep.get("confirmed_calendar"),
    })
    if rep.get("reason"):
        SUMMARY["reason"] = rep["reason"]

    text = render_dividend_report(rep, now_kst(), DEFAULT)
    if allowed:
        _emit(text, args.dry_run)
        SUMMARY["report_sent"] = True
    else:
        # 발송일이 아니다. 사람이 읽을 수 있게 콘솔로만 낸다.
        log.info("발송일(매월 첫 토요일)이 아님 — 표만 표시합니다 (%s)", reason)
        _say("\n" + text + "\n")
        SUMMARY["report_sent"] = False

    SUMMARY["top"] = [
        {"rank": i, "ticker": r["code"], "name": r["name"],
         "price": r["price"], "dps": r["dps"], "yield": r["div_yield"],
         "payout": r["payout"], "years": r["years_paid"], "cagr": r["cagr"],
         "record_date": str(r["record_date"]) if r["record_date"] else None,
         "last_buy": str(r["last_buy"]) if r["last_buy"] else None}
        for i, r in enumerate(rep.get("rows") or [], 1)]
    return EXIT_OK


def mode_holidays(store: Store, args) -> int:
    """공휴일 적재 (한국천문연구원 API). 휴장일 판정의 사전 필터.

    올해 + 내년 2회 호출. nightly 에 넣지 않는다 — 공휴일은 분기에 한 번
    갱신하면 충분하고, API 가 죽은 날 nightly 까지 흔들 이유가 없다.
    한 해가 실패해도 나머지는 적재하고 exit 2 로 알린다.
    """
    from stocknews.holidays import ENV_KEY, refresh_holidays

    if not os.getenv(ENV_KEY):
        log.error("%s 가 없습니다. .env 에 넣으십시오 (data.go.kr 특일정보).", ENV_KEY)
        SUMMARY.update({"skipped": True, "reason": f"no_{ENV_KEY.lower()}"})
        return EXIT_PRECOND

    base = int(args.year) if args.year else now_kst().year
    years = (base, base + 1)
    res = refresh_holidays(store, years)
    SUMMARY.update({"years": res["years"], "stored": res["stored"],
                    "failed": res["failed"]})
    for y in years:
        got = res["years"].get(y, {})
        if "error" in got:
            _say(f"{y}: 실패 — {got['error']}")
            continue
        rows = store.holidays_in_year(y)
        _say(f"{y}: {len(rows)}건" + (" ⚠ totalCount 초과(잘림)" if got.get("truncated") else ""))
        for d, name in rows:
            _say(f"   {d}  {name}")
    if len(res["failed"]) == len(years):
        return EXIT_FAIL
    return EXIT_PARTIAL if res["failed"] else EXIT_OK


def mode_credit(store: Store, args) -> int:
    """신용잔고 주입. 이 시스템 핵심 가설의 데이터 구멍을 메운다.

    값이 들어온 종목만 LPS credit_heat 가 프록시 캡(1.25점)을 벗고
    만점(4.0점)까지 열리며, 청산 계층 6의 재급증 규칙이 살아난다.

    적재 순서: KRX 자동 → 키움 REST 결과 CSV → 수동 CSV.
    수동이 마지막이므로 항상 사람의 값이 이긴다. 예전에는 수동 파일
    하나만 읽어서, 키움이 만든 `credit_kiwoom.csv` 가 아무도 읽지 않는
    채로 남아 있었다.
    """
    if not args.no_krx:
        auto = refresh_credit_auto(store, trade_date=args.date, bld=args.bld)
        SUMMARY["krx"] = auto
        if auto.get("ok"):
            log.info("KRX 자동 수집: %d종목 적재 (bld=%s)",
                     auto.get("stored", 0), auto.get("bld"))
        else:
            log.warning("KRX 자동 수집 실패: %s — CSV 로 진행",
                        auto.get("note"))

    res = refresh_credit_chain(store, manual_path=args.credit_file)
    cov = res.get("coverage") or store.credit_coverage()
    log.info("파싱 %s · 적재 %s · 주식수 역산 %s",
             res.get("parsed"), res.get("stored"), res.get("derived"))
    _say(f"\n신용잔고 커버리지: {cov['with_credit']}/{cov['active']}종목 "
         f"· 최신 기준일 {cov['asof'] or '-'}")
    for step in res.get("steps") or []:
        _say(f"    {step['source']:12s} {step['stored']:5d}종목  {step['path']}")
    if not cov["with_credit"]:
        _say(f"  {args.credit_file} 이 비어 있습니다.")
        _say("  템플릿: data/credit_manual.csv.example")
        _say("  자동 경로: hermes\\run.cmd --mode credit-kiwoom")
        _say("  값이 없으면 매집 점수 상한이 8.49점으로 눌립니다.\n")
    else:
        _say("  해당 종목은 실측으로 채점됩니다 (credit_heat 최대 4.0점).\n")
    SUMMARY.update({"parsed": res.get("parsed"), "stored": res.get("stored"),
                    "derived": res.get("derived"), "coverage": cov,
                    "steps": res.get("steps"),
                    "by_source": res.get("by_source")})
    return EXIT_OK


# ── 스케줄 기대치 (AGENTS.md 4장) ──
# '어제 daily 가 안 돌았다'를 알아채려면 무엇이 매일 돌아야 하는지를
# 코드가 알고 있어야 한다. 휴장일에도 각 모드는 skipped 로 exit 0 을
# 내고 이력을 남기므로, 이력의 공백은 곧 cron/전원 문제다.
_SCHEDULE_DAILY = ("news", "brief-morning", "master", "update", "flags",
                   "daily", "exits", "brief-evening")
_SCHEDULE_WEEKLY = ("weekly", "brief-weekly", "export", "credit")
STALE_DAILY_HOURS = 36.0      # 하루 + 여유
STALE_WEEKLY_HOURS = 24.0 * 9   # 주간 + 연휴 여유


def mode_runs(store: Store, args) -> int:
    """배치 이력 조회 + 스케줄 공백 점검. 읽기 전용.

    `runs` 테이블은 쓰기만 하고 읽는 코드가 없었다. AGENTS.md 7장이
    "모든 배치 이력이 남습니다"라고 약속하는데 확인할 명령이 없으면
    그 약속은 검증되지 않는다. 그리고 실제로는 22개 모드 중 둘만
    기록하고 있었다.

    이게 전략 검증의 전제다. 스캔 결과가 비었을 때 '시장이 조용했다'와
    '잡이 죽어 있었다'를 구분해야 성과 해석이 성립한다.
    """
    hist = store.run_history(days=args.runs_days, mode=args.runs_mode,
                            limit=args.runs_limit)
    summary = store.run_summary(days=args.runs_days)

    stale: list[dict] = []
    for group, modes, limit_h in (("daily", _SCHEDULE_DAILY, STALE_DAILY_HOURS),
                                  ("weekly", _SCHEDULE_WEEKLY,
                                   STALE_WEEKLY_HOURS)):
        for m in modes:
            info = summary.get(m)
            if info is None:
                stale.append({"mode": m, "group": group, "age_hours": None,
                              "note": f"최근 {args.runs_days}일 이력 없음"})
            elif info["age_hours"] is not None and info["age_hours"] > limit_h:
                stale.append({"mode": m, "group": group,
                              "age_hours": info["age_hours"],
                              "note": f"{limit_h:.0f}시간 기준 초과"})

    failing = {m: i for m, i in summary.items() if i["failed"] > 0}

    SUMMARY.update({"days": args.runs_days, "total": int(len(hist)),
                    "modes": len(summary), "by_mode": summary,
                    "stale": stale, "failing": sorted(failing)})

    _say(f"\n배치 이력  최근 {args.runs_days}일 · {len(hist)}회 · "
         f"{len(summary)}개 모드")
    if hist.empty:
        _say("  이력이 없습니다. 아직 배치를 돌리지 않았거나 DB 가 새 것입니다.")
    else:
        _say("\n  " + _pad("모드", 16) + _pad("최근 실행", 21)
             + _pad("경과", 8, ">") + _pad("회", 5, ">")
             + _pad("성공", 9, ">") + _pad("실패", 8, ">")
             + _pad("평균초", 9, ">"))
        for m, i in summary.items():
            age = "-" if i["age_hours"] is None else f"{i['age_hours']:.1f}h"
            _say(f"  {m:<16}{str(i['last'] or '-'):<21}{age:>8}"
                 f"{i['runs']:>5}{i['ok']:>9}{i['failed']:>8}"
                 f"{i['avg_sec']:>9.1f}")

    if stale:
        _say(f"\n  ! 스케줄 공백 {len(stale)}건 — cron 또는 전원 절전을 "
             "확인하십시오")
        for s in stale:
            age = "이력 없음" if s["age_hours"] is None \
                else f"{s['age_hours']:.1f}시간 전"
            _say(f"      {s['mode']:<16}{s['group']:<8}{age}")
    else:
        _say("\n  스케줄 공백 없음")

    if failing:
        _say(f"\n  실패가 집계된 모드: {', '.join(sorted(failing))}")

    if args.runs_mode and not hist.empty:
        _say(f"\n  {args.runs_mode} 최근 {min(len(hist), 15)}회")
        for _, r in hist.head(15).iterrows():
            _say(f"      {r['started']}  {r['elapsed']:>7.1f}s  "
                 f"ok={r['ok']} fail={r['failed']}  "
                 f"{str(r['note'] or '')[:50]}")
    _say()

    # 공백이 있으면 exit 2 로 알린다. 조회 자체는 성공했으므로 실패가 아니다.
    return EXIT_PARTIAL if stale else EXIT_OK


def mode_backtest(store: Store, args) -> int:
    """워크포워드 백테스트. 운영 코드를 절단해 호출하므로 룩어헤드가 없다."""
    tickers = _scan_pool(store, args)
    if not tickers:
        return EXIT_PRECOND

    bt = BacktestConfig(step=args.bt_step, cost_pct=args.bt_cost,
                        max_hold=args.bt_max_hold)
    log.info("백테스트 시작: %d종목 · 간격 %d거래일 · 비용 %.2f%%",
             len(tickers), bt.step, bt.cost_pct)

    outdir = Path(args.export_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    # 채점 재료는 한 번만 만든다 — 전략·대조군이 같은 재료로 채점돼야
    # 같은 지표가 된다(v2-A). 지수는 지수 대비(ex_idx) 참고용이다.
    cal = trading_calendar(store)
    index = load_index_history(start=cal[0] if cal else "2024-01-01",
                               cache_dir=outdir / "index_cache")
    ctx = score_context(store, index=index)

    cands = backtest_candidates(store, tickers, DEFAULT, bt)
    events = finish_events(store, cands, bt, ctx)
    if events.empty:
        log.error("이벤트가 0건입니다. 시세 기간이나 --limit 을 확인하십시오.")
        SUMMARY["events"] = 0
        return EXIT_PRECOND
    raw_n = int(events.attrs.get("raw_events", len(events)))
    events = attach_regime(events, store)
    events.attrs["raw_events"] = raw_n

    rnd = control_random(store, tickers, len(events), bt, ctx=ctx) \
        if not args.bt_no_controls else pd.DataFrame()
    rsi = control_rsi(store, tickers, 30.0, bt, ctx=ctx) \
        if not args.bt_no_controls else pd.DataFrame()

    summary = summarize(events, bt, rnd, rsi)
    # 중복 제거 전(판정 후보 전체)을 같은 지표로 채점해 둔다. 전후 비교용
    # 기록이며 판정·경고에는 쓰지 않는다.
    cands_scored = score_rows(cands, ctx, bt)
    summary["no_dedup"] = summarize(cands_scored, bt).get("by_horizon")
    sweep = sweep_thresholds(events, bt)
    exits_sim = (simulate_exit_rules(store, events, DEFAULT, bt)
                 if not args.bt_no_exits else pd.DataFrame())
    exit_sum = summarize_exits(exits_sim)
    exit_sum["vs_hold"] = exits_vs_hold(exits_sim)

    _print_backtest_report(summary, sweep, exit_sum, bt, args)

    stamp = now_kst().strftime("%Y%m%d_%H%M")
    events.to_csv(outdir / f"bt_events_{stamp}.csv", index=False,
                  encoding="utf-8-sig")
    for tag, frame in (("candidates", cands_scored), ("random", rnd),
                       ("rsi", rsi), ("sweep", sweep), ("exits", exits_sim)):
        if frame is not None and not frame.empty:
            frame.to_csv(outdir / f"bt_{tag}_{stamp}.csv", index=False,
                         encoding="utf-8-sig")
    log.info("결과 CSV: %s (bt_*_%s.csv)", outdir, stamp)

    SUMMARY.update({"events": int(len(events)), "raw_events": raw_n,
                    "event_window": bt.event_window, "summary": summary,
                    "exits": exit_sum, "out_dir": str(outdir),
                    "stamp": stamp})
    # 경고가 있으면 부분 실패로 알린다. 전략이 검증되지 않았다는 신호다.
    return EXIT_PARTIAL if summary.get("warnings") else EXIT_OK


def _print_backtest_report(s: dict, sweep, ex: dict, bt, args) -> None:
    w = 66
    p = _say

    p("\n" + "=" * w)
    p(" 백테스트 결과")
    p("=" * w)
    if not s.get("n"):
        p(f"  {s.get('note', '이벤트 없음')}")
        return
    p(f"  표본 {s['n']:,}건 · 종목 {s['tickers']}개 · "
      f"기간 {s['period'][0]} ~ {s['period'][1]}")
    if s.get("raw_events") is not None:
        p(f"  판정 후보 {s['raw_events']:,}건 → 이벤트 {s['n']:,}건 "
          f"(같은 종목 {s.get('event_window')}거래일 안 재포착은 같은 이벤트)")
    p(f"  익일 시가 진입(1일째) → h일째 종가 · 왕복비용 {bt.cost_pct}% 차감")
    p("  초과 = 같은 구간 전종목 중위 대비 (전략·대조군 같은 지표)")

    p("\n── 보유기간별 (비용 차감 후) ──")
    p(f"  {'구간':<6}{'표본':>7}{'승률':>8}{'평균':>9}{'중위':>9}"
      f"{'초과':>9}{'최대역행':>10}")
    for h, item in (s.get("by_horizon") or {}).items():
        n = item.get("net", {})
        a = item.get("alpha", {})
        m = item.get("mae", {})
        if not n:
            continue
        p(f"  {h:>2}일 {n['n']:>8,}{n['win']:>7.0f}%{n['mean']:>+9.2f}"
          f"{n['median']:>+9.2f}{a.get('mean', float('nan')):>+9.2f}"
          f"{m.get('mean', float('nan')):>+10.2f}")

    ref = s.get("ref_horizon")
    p(f"\n── 대조군 비교 ({ref}일 기준, 시장 중위 대비 초과수익 — 같은 지표) ──")
    ctrl = s.get("controls") or {}
    cnet = s.get("controls_net") or {}
    base = (s.get("by_horizon", {}).get(ref, {}).get("alpha", {}) or {})
    p(f"  우리 전략      {base.get('mean', float('nan')):>+8.2f}%p  "
      f"(승률 {base.get('win', 0):.0f}%, n={base.get('n', 0):,})  "
      f"순수익 {cnet.get('strategy', {}).get('mean', float('nan')):+.2f}%")
    for key, label in (("random", "무작위 진입"), ("rsi30", "단순 RSI<30")):
        c = ctrl.get(key)
        if c:
            p(f"  {label:<14}{c.get('mean', float('nan')):>+8.2f}%p  "
              f"(승률 {c.get('win', 0):.0f}%, n={c.get('n', 0):,})  "
              f"순수익 {cnet.get(key, {}).get('mean', float('nan')):+.2f}%")
    mr = s.get("market_ret")
    if mr:
        p(f"  (참고) 같은 구간 시장 중위 수익률 평균 {mr['mean']:+.2f}% "
          f"— 시장 중위의 초과수익은 정의상 0")

    for key, label in (("by_grade", "등급"), ("by_track", "트랙"),
                       ("by_regime", "국면(구 20일 중위)"),
                       ("by_regime_v2", "국면(C 라벨)")):
        d = s.get(key)
        if not d:
            continue
        p(f"\n── {label}별 초과수익 ──")
        for k, v in sorted(d.items(), key=lambda kv: -(kv[1].get("mean") or 0)):
            p(f"  {k:<10}{v.get('mean', float('nan')):>+8.2f}%p  "
              f"승률 {v.get('win', 0):>3.0f}%  n={v.get('n', 0):,}")

    if sweep is not None and len(sweep):
        p("\n── 점수 임계값 스윕 ──")
        p(f"  {'트랙':<6}{'임계':>6}{'표본':>8}{'승률':>7}{'초과평균':>10}")
        for _, r in sweep.iterrows():
            p(f"  {r['track']:<6}{r['threshold']:>6.1f}{int(r['n']):>8,}"
              f"{r['win']:>6.0f}%{r['mean']:>+10.2f}")

    if ex.get("n"):
        p("\n── 청산 규칙 시뮬레이션 (실제 엔진) ──")
        n = ex["net"]
        p(f"  표본 {ex['n']:,}건 · 평균 보유 {ex['held_days']['mean']}거래일")
        p(f"  순수익 평균 {n['mean']:+.2f}% · 승률 {n['win']:.0f}% · "
          f"중위 {n['median']:+.2f}%")
        p(f"  최대역행 평균 {ex['mae']['mean']:+.2f}%")
        p("\n  계층별 (어느 규칙이 실제로 일하는가):")
        names = {0: "무효화", 1: "손절", 2: "트레일링", 3: "목표3차",
                 4: "목표2차", 5: "목표1차", 6: "시간", 7: "순환매",
                 99: "최대보유"}
        for layer, v in sorted(ex["by_layer"].items()):
            p(f"    {layer} {names.get(layer, '?'):<8}n={v['n']:>6,}  "
              f"평균 {v['mean']:>+7.2f}%  승률 {v['win']:>3.0f}%  "
              f"보유 {v['held_mean']:>4.1f}일")
        vs = ex.get("vs_hold") or {}
        if vs:
            p(f"\n  엔진 청산 vs 같은 이벤트 고정 {bt.hold_compare}일 보유 "
              "(순수익, 국면별):")
            for k, v in vs.items():
                p(f"    {k:<8} 엔진  {fmt_cell(v['engine'])}")
                p(f"    {'':<8} 보유  {fmt_cell(v['hold'])}")

    if s.get("warnings"):
        p("\n" + "!" * w)
        p(" 경고")
        p("!" * w)
        for wr in s["warnings"]:
            p(f"  · {wr}")
        p("\n  실탄 규모를 키우기 전에 파라미터를 재검토하십시오.")
    else:
        p("\n  대조군 대비 우위가 확인되었습니다.")

    p("\n── 이 결과의 한계 (반드시 인지) ──")
    p("  · 배제 플래그의 과거 시점 값이 없어 당시 관리종목이 표본에 섞임")
    p("  · 신용잔고 실측 히스토리가 없어 credit_heat 가 프록시 캡 상태")
    p("  · 상장폐지 종목이 DB 에 없어 생존 편향 존재")
    p("  → 결과는 실제보다 낙관적입니다.\n")


def mode_export(store: Store, args) -> int:
    """스냅샷·추천·플래그를 CSV 로 내보낸다.

    김승곤 차장이 신용잔고 증감률과 대조할 수 있게 하는 협업 경로다.
    엑셀에서 한글이 깨지지 않도록 utf-8-sig(BOM) 로 쓴다.
    """
    written = store.export_csv(out_dir=args.export_dir, days=args.export_days)
    _say(f"\nCSV 내보내기 ({args.export_dir}):")
    for name, info in written.items():
        _say(f"  {name:<14} {info['rows']:>7,}행   {info['path']}")
    _say("\n  인코딩 utf-8-sig — 한글 엑셀에서 바로 열립니다.")
    _say("  scans 파일이 전종목 점수표입니다. 신용잔고 대조용으로 넘기십시오.\n")
    SUMMARY.update({"out_dir": args.export_dir,
                    "files": {k: v["rows"] for k, v in written.items()}})
    return EXIT_OK


def mode_flags(store: Store, args) -> int:
    """배제 플래그 갱신. 청산 계층 0(무효화)의 데이터 공급원이다.

    자본잠식(DART)은 종목당 최대 8회 조회가 들어가므로 TTL 캐시로
    호출을 줄이고, --dart-limit 으로 하루 분량을 나눠 돌릴 수 있다.
    """
    stats = refresh_flags(
        store,
        use_fdr=not args.no_fdr,
        use_dart=not args.no_dart,
        use_local=not args.no_local,
        use_manual=not args.no_manual,
        dart_limit=args.dart_limit,
        dart_ttl_days=args.dart_ttl,
        offering_days=args.offering_days,
    )
    for k, v in stats.items():
        if not k.startswith("_"):
            log.info("  %-26s %s", k, v)

    disc = stats.get("_discontinuity_list") or []
    if disc:
        _say("\n시세 불연속 의심 (재적재 권고):")
        for code, memo in disc:
            _say(f"  {code}  {memo}")
        _say("  조치: DELETE FROM prices WHERE ticker='코드' 후 backfill 재실행\n")

    cool = stats.get("_cooldown_list") or []
    if cool:
        _say(f"\n재진입 금지 {stats.get('cooldown_active', 0)}종목 "
             f"(손절 후 {DEFAULT.exit.cooldown_days}거래일 · 만료 시 자동 해제):")
        _say("  " + ", ".join(cool))
        _say()

    summary = flag_summary(store)
    n_excluded = 0 if summary is None else int(len(summary))
    if n_excluded:
        _say(f"\n배제 대상 {n_excluded}종목 (상위 25):")
        for _, r in summary.head(25).iterrows():
            imp = r.get("capital_impair")
            it = f" (잠식 {float(imp):.1f}%)" if imp == imp and imp else ""
            _say(f"  {r['ticker']} {r['name'][:14]:<14} {r['reasons']}{it}")
        _say()
    else:
        log.warning("배제 대상 0건 — 공급원이 모두 실패했을 수 있다")

    SUMMARY.update({k: v for k, v in stats.items() if not k.startswith("_")})
    SUMMARY.update({"excluded": n_excluded, "discontinuity": len(disc)})
    return EXIT_OK


# ────────────────────────── 포지션 / 청산 ──────────────────────────
def mode_exits(store: Store, args) -> int:
    """보유 포지션 청산 판정.

    무효화·손절(계층 0~1)은 단건으로 즉시 발송하고, 나머지는 요약 1건으로
    묶는다. 청산은 진입 알림 예산(하루 3건) 밖에서 나간다.
    """
    reason = _closed_guard(store, args, "exits")
    if reason:
        log.info("%s", reason)
        SUMMARY.update({"skipped": True, "reason": reason})
        return EXIT_OK

    td = store.last_price_date()
    if td and store.has_exit_signal(td) and not args.force:
        # 손절·트레일링은 매일 재발송하는 설계다. 휴장일에 돌면 같은
        # 거래일 신호가 반복되므로 거래일 단위로 한 번만 낸다.
        log.info("%s 청산 신호가 이미 기록돼 있습니다 — 생략 (--force)", td)
        SUMMARY.update({"skipped": True, "reason": "signals exist",
                        "trade_date": td})
        return EXIT_OK

    res = run_exits(store, cfg=DEFAULT, include_rotation=not args.no_rotation)
    asof = now_kst()
    decs = res.get("decisions") or []

    for d in decs:
        if d.layer <= 1:
            _emit(render_exit_alert(d, DEFAULT), args.dry_run)

    # 청산 신호가 없으면 '보유 n건 · 해당 없음' 운영 상태 — 관리자 채팅에만.
    # 신호가 있으면 사람이 집행해야 하므로 전원에게.
    if decs:
        _emit(render_exit_digest(res, asof, DEFAULT), args.dry_run)
    else:
        _emit_admin(render_exit_digest(res, asof, DEFAULT), args.dry_run)

    errs = res.get("errors") or []
    SUMMARY.update({
        "positions": res.get("positions", 0),
        "decisions": len(decs),
        "urgent": sum(1 for d in decs if d.layer <= 1),
        "failed": len(errs),
        "exits": [{"ticker": d.ticker, "name": d.name, "layer": d.layer,
                   "rule": d.rule, "action": d.action, "qty": d.qty,
                   "ret_pct": d.ret_pct} for d in decs],
        # 손절이 난 종목은 그 자리에서 재진입 금지가 걸린다.
        "cooldown_added": res.get("cooldown_added") or [],
    })
    if errs:
        log.warning("청산 판정 오류 %d건: %s", len(errs), errs[:3])
    return EXIT_PARTIAL if _partial(res.get("positions", 0), len(errs)) else EXIT_OK


def mode_pos_open(store: Store, args) -> int:
    """포지션 개시. 진입 시점 밴드/피보 레벨을 스냅샷으로 고정한다."""
    if not args.ticker or not args.qty:
        # 인자 오류다. exit 1 은 재시도 대상이라 무한히 실패한다.
        log.error("--ticker 와 --qty 가 필요합니다")
        return EXIT_USAGE

    code = str(args.ticker).zfill(6)
    ohlcv = store.load_ohlcv(code, days=420)
    if ohlcv is None or len(ohlcv) < DEFAULT.ma.long + 30:
        log.error("%s 시세가 부족합니다 (backfill/update 를 먼저 실행)", code)
        return EXIT_PRECOND

    names = store.active_tickers()
    name = args.name or names.get(code, code)
    entry_price = float(args.price) if args.price else float(ohlcv["종가"].iloc[-1])
    entry_date = args.date or ohlcv.index[-1].strftime("%Y-%m-%d")

    res = screen_one(code, name, ohlcv, cfg=DEFAULT)
    snap: dict = {}
    if res.liq is not None:
        snap.update({"p0": res.liq.cost_basis, "band_hi": res.liq.band_hi,
                     "band_mid": res.liq.band_mid, "band_lo": res.liq.band_lo,
                     "credit_ratio": res.liq.credit_ratio
                     if res.liq.credit_ratio == res.liq.credit_ratio else None})
    if res.fib is not None:
        snap["fib_0382"] = res.fib.levels.get(0.382)
        snap["fib_0618"] = res.fib.levels.get(0.618)
    if (res.trend is not None and res.trend.best_cross
            and res.trend.best_cross.kind == "GOLDEN"):
        try:
            snap["cross_low"] = float(ohlcv.loc[res.trend.best_cross.date, "저가"])
        except KeyError:
            snap["cross_low"] = None

    track = args.track or ("TREND" if res.trend_score >= res.value_score
                           else "VALUE")
    # 손절선은 여기서 한 번 확정된다. 이후 재계산·수정 경로는 없다.
    stop_price = stop_price_for(entry_price, DEFAULT)
    pos_id = store.open_position(code, name, track, entry_date, entry_price,
                                 int(args.qty), stop_price=stop_price,
                                 snapshot=snap,
                                 opened_by="cli", note=args.note or "")

    log.info("포지션 개시 #%d %s(%s) %s %d주 @ %.0f",
             pos_id, name, code, track, int(args.qty), entry_price)

    def _won(key: str) -> str:
        v = snap.get(key)
        return f"{float(v):,.0f}원" if v else "없음"

    _say(f"\n포지션 #{pos_id} 개시: {name} ({code}) [{track}]")
    _say(f"  진입 {entry_date} @ {entry_price:,.0f}원 x {int(args.qty):,}주")
    _say(f"  손절선(진입가 -{DEFAULT.exit.stop_loss_pct:.0f}%) "
         f": {stop_price:,.0f}원   ← 고정. 수정 API 없음")
    _say(f"  보유기간 {DEFAULT.exit.min_hold_days}~"
         f"{DEFAULT.exit.max_hold_days}거래일 "
         f"(최소 전 비손절 청산 억제 / 최대 도달 시 재평가)")
    _say(f"  밴드 하단(-44%)        : {_won('band_lo')}")
    _say(f"  대량청산 중심(-30%)    : {_won('band_mid')}")
    _say(f"  목표선(밴드 상단 -16%) : {_won('band_hi')}")
    _say(f"  피보 0.382 (2차 익절)  : {_won('fib_0382')}")
    _say(f"  골든크로스 봉 저가     : {_won('cross_low')}")
    _say("  ※ 위 값은 고정됩니다. 이후 재계산하지 않습니다.\n")

    SUMMARY.update({"pos_id": int(pos_id), "ticker": code, "name": name,
                    "track": track, "entry_date": entry_date,
                    "entry_price": entry_price, "qty": int(args.qty),
                    "stop_price": stop_price,
                    "min_hold_days": DEFAULT.exit.min_hold_days,
                    "max_hold_days": DEFAULT.exit.max_hold_days,
                    "snapshot": snap})
    return EXIT_OK


def mode_pos_list(store: Store, args) -> int:
    """보유 현황 조회. 로컬 상태 확인용이므로 텔레그램으로 보내지 않는다."""
    positions = store.list_positions(None if args.all else "OPEN")
    price_map = {p.ticker: store.load_ohlcv(p.ticker, days=5)
                 for p in positions}
    # 상태 조회는 stdout(--json 이면 stderr)으로만 낸다. 토큰이 없어도
    # 실패하지 않아야 한다.
    _say(render_positions(positions, price_map))

    SUMMARY["positions"] = len(positions)
    SUMMARY["open"] = [{"id": p.id, "ticker": p.ticker, "name": p.name,
                        "track": p.track, "entry_price": p.entry_price,
                        "remaining": p.remaining}
                       for p in positions if p.status == "OPEN"]

    pending = store.pending_exits(days=args.catchup)
    if pending is not None and not pending.empty:
        _say("\n미체결 청산 신호:")
        for _, r in pending.iterrows():
            _say(f"  log#{int(r['id'])} {r['name']}({r['ticker']}) "
                 f"L{int(r['layer'])} {r['action']} {int(r['qty'])}주 "
                 f"@ {float(r['signal_price']):,.0f} · {r['d']}")
        _say("  체결 반영: --mode fill --log-id N --fill-price 가격\n")
        SUMMARY["pending_exits"] = int(len(pending))
    else:
        SUMMARY["pending_exits"] = 0
    return EXIT_OK


def mode_fill(store: Store, args) -> int:
    """체결 확인. 여기서만 잔량이 줄어든다."""
    if not args.log_id or args.fill_price is None:
        log.error("--log-id 와 --fill-price 가 필요합니다")
        return EXIT_USAGE
    out = store.confirm_exit(int(args.log_id), float(args.fill_price),
                             int(args.fill_qty) if args.fill_qty else None)
    log.info("체결 반영: %s %d주 · 잔량 %d · %s",
             out["ticker"], out["filled_qty"], out["remaining"], out["status"])
    SUMMARY.update({"ticker": out["ticker"], "filled_qty": out["filled_qty"],
                    "remaining": out["remaining"], "status": out["status"],
                    "log_id": int(args.log_id)})
    return EXIT_OK


def mode_pos_close(store: Store, args) -> int:
    if not args.id:
        log.error("--id 가 필요합니다")
        return EXIT_USAGE
    store.close_position(int(args.id), args.note or "manual close")
    log.info("포지션 #%s 수동 종료", args.id)
    SUMMARY.update({"closed_id": int(args.id), "status": "CLOSED"})
    return EXIT_OK


def mode_reco_events_backfill(store: Store, args) -> int:
    """[B] 과거 recos 전체로 reco_events 를 소급 구성한다 (1회성 · nightly 밖).

    RECO_COOLDOWN_DAYS 를 켜기 **전에** 한 번 돌린다. recos 는 읽기만
    한다. 다시 돌려도 같은 결과다(이벤트를 지우고 결정적으로 다시 쓴다).
    """
    from stocknews import send_filter as sf
    out = sf.backfill_events(store, window=args.cooldown_days or None)
    SUMMARY.update({"reco_events": out})
    log.info("reco_events 소급: 창 %d거래일 · recos %d행/%d일 → 이벤트 %d건 (%.2f초)",
             out["window"], out["recos"], out["days"], out["events"],
             out["elapsed_sec"])
    _say(f"reco_events 소급 완료: 창 {out['window']}거래일 · recos "
         f"{out['recos']}행 · 이벤트 {out['events']}건 · {out['elapsed_sec']}초")
    return EXIT_OK


def mode_regime_backfill(store: Store, args) -> int:
    """[C] 국면 소급 — 달력 전 기간. 1회성, nightly 밖.

    지수는 FDR 히스토리 현재 값에 KRX 확정 종가(market_context)를 덮어쓴
    공식 값이다. '실시간' 행도 그 값으로 관측값을 다시 계산한다(R3-3 —
    지수 히스토리에 그날이 없을 때만 그날 밤 관측값 유지). 다시 돌려도
    같은 결과다(멱등).
    """
    from stocknews.regime import backfill, periods, regime_rows, transitions
    res = backfill(store, start=args.regime_index_start,
                   cache_dir=args.regime_index_cache)
    if not res.get("ok"):
        log.error("국면 소급 불가: %s", res.get("reason"))
        SUMMARY.update(res)
        return EXIT_PRECOND
    df = regime_rows(store)
    tr = transitions(df)
    SUMMARY.update({k: v for k, v in res.items()})
    SUMMARY["transitions"] = tr
    SUMMARY["periods"] = periods(df)
    _say(f"국면 소급 {res['rows']}행 · 실시간 공식 값 재계산 "
         f"{res.get('live_recomputed', 0)}행(관측값 변경 "
         f"{res.get('live_changed', 0)}) · 실시간 유지 {res['kept_live']}행 · "
         f"추천 스냅샷 {res['reco_rows']}행 · {res['elapsed_sec']}초")
    _say(f"국면별 거래일 {res['counts']}")
    for t in tr:
        _say(f"  {t['d']}  {t['from'] or '-'} -> {t['to']}")
    return EXIT_OK


def mode_risk_backfill(store: Store, args) -> int:
    """[E] 과거 거래일 EWMA σ 를 risk_metrics 에 '소급' 으로 채운다 (1회성).

    nightly 와 분리된 명령이다. 그날까지의 데이터만 쓰는 정의라 실시간
    기록과 값이 같고, 이미 있는 행은 건드리지 않는다(재실행 = 빈 날짜만).
    RISK_INFO 플래그와 무관하게 사람이 직접 칠 때만 돈다.
    """
    from stocknews import risk
    if not store.last_price_date():
        log.error("시세 데이터가 없습니다. backfill/update 를 먼저 실행하십시오.")
        return EXIT_PRECOND
    if not risk.enabled():
        log.info("RISK_INFO 가 꺼져 있습니다 — 기록만 하고 표시는 하지 않습니다")
    rep = risk.backfill(store, start=args.risk_start, end=args.risk_end)
    SUMMARY.update({"risk_backfill": rep})
    _say(f"σ 소급: {rep.get('first')} ~ {rep.get('last')} · "
         f"{rep['dates']}거래일 · {rep['written']:,}행 기록 · "
         f"{rep['elapsed_sec']}초")
    return EXIT_OK


def mode_rebalance(store: Store, args) -> int:
    """[E] 보유 파일 비중 한도 점검. 읽기 전용 · 발송 없음 (콘솔 + --json).

    위반 항목과 '한도까지 줄일 금액'만 보인다. 매수 제안·추천 연결·손익
    금액은 없다. 보유 내역은 개인 정보라 텔레그램으로 보내지 않는다.
    """
    from stocknews import config as _cfg
    from stocknews import rebalance as rb
    path = args.holdings or _cfg.REBAL_HOLDINGS_FILE
    try:
        holdings = rb.read_holdings(path)
    except FileNotFoundError:
        log.error("보유 파일이 없습니다: %s (템플릿 data/holdings.csv.example "
                  "을 복사해 채우십시오)", path)
        SUMMARY["reason"] = "no_holdings_file"
        return EXIT_PRECOND
    except ValueError as exc:
        log.error("%s", exc)
        SUMMARY["reason"] = "bad_holdings_file"
        return EXIT_PRECOND
    if not holdings:
        log.error("보유 파일이 비어 있습니다: %s", path)
        SUMMARY["reason"] = "empty_holdings_file"
        return EXIT_PRECOND
    val = rb.value_holdings(store, holdings,
                            asof=args.date or store.last_price_date())
    chk = rb.check_limits(val["holdings"])
    SUMMARY["rebalance"] = rb.summary(val, chk)
    _say(rb.render_rebalance(val, chk))
    return EXIT_OK


def mode_indicators_backfill(store: Store, args) -> int:
    """[H] 지표 소급 기록 — nightly 와 분리된 1회성 명령 (쓰기 · 락).

    보유한 가격 전 기간의 지표를 kind='소급' 으로 indicator_log 에 넣는다.
    INSERT OR IGNORE 라 실시간 행·이전 계산버전 행은 건드리지 않는다.
    INDICATOR_LOG 플래그와 무관하게 돈다(사람이 부르는 명령).
    """
    from stocknews import indicator_log as ind
    db = Path(args.db)
    size0 = db.stat().st_size if db.exists() else 0
    date_from = args.ind_from
    if not date_from and not getattr(args, "ind_all", False):
        # 기본 = 최근 INDICATOR_BACKFILL_DAYS 거래일 (전 기간은 --ind-all)
        from stocknews.events import trading_calendar
        cal = trading_calendar(store)
        n = int(getattr(_cfg, "INDICATOR_BACKFILL_DAYS", 250))
        date_from = cal[-n] if len(cal) >= n else (cal[0] if cal else None)
    SUMMARY["indicators_from"] = date_from
    rep = ind.backfill(store, date_from=date_from, date_to=args.ind_to,
                       cache_dir=args.index_cache)
    size1 = db.stat().st_size if db.exists() else 0
    rep["db_bytes_before"], rep["db_bytes_after"] = size0, size1
    SUMMARY["indicators"] = rep
    log.info("지표 소급: %d일 · %d종목 · 후보 %d행 · 추가 %d행 · %.1f초 · DB %.1f→%.1fMB",
             rep.get("dates", 0), rep.get("tickers", 0), rep.get("rows", 0),
             rep.get("written", 0), rep.get("elapsed_sec", 0.0),
             size0 / 1e6, size1 / 1e6)
    if not rep.get("dates"):
        return EXIT_PRECOND
    return EXIT_OK


MODES = {
    "master": mode_master,
    "backfill": mode_backfill,
    "update": mode_update,
    "reconcile": mode_reconcile,
    "daily": mode_daily,
    "weekly": mode_weekly,
    "hurst-backfill": mode_hurst_backfill,
    "fib": mode_fib,
    "flash": mode_flash,
    "dispute-watch": mode_dispute_watch,
    "news": mode_news,
    "brief-morning": mode_brief_morning,
    "brief-evening": mode_brief_evening,
    "brief-weekly": mode_brief_weekly,
    "flags": mode_flags,
    "credit": mode_credit,
    "holidays": mode_holidays,
    "credit-kiwoom": mode_credit_kiwoom,
    "collect-dividends": mode_collect_dividends,
    "dividend-report": mode_dividend_report,
    "credit-probe": mode_credit_probe,
    "kiwoom-plan": mode_kiwoom_plan,
    "backtest": mode_backtest,
    "runs": mode_runs,
    "export": mode_export,
    "exits": mode_exits,
    "pos-open": mode_pos_open,
    "pos-list": mode_pos_list,
    "fill": mode_fill,
    "pos-close": mode_pos_close,
    "reco-events-backfill": mode_reco_events_backfill,
    "regime-backfill": mode_regime_backfill,
    "paper": mode_paper,
    "risk-backfill": mode_risk_backfill,
    "amt-backfill": mode_amt_backfill,
    "rebalance": mode_rebalance,
    "indicators-backfill": mode_indicators_backfill,
}


def main(argv=None) -> int:
    ap = _Parser()
    ap.add_argument("--mode", choices=tuple(MODES), default="daily")
    ap.add_argument("--db", default="data/quant.db")
    ap.add_argument("--dry-run", action="store_true", help="콘솔 출력만")
    ap.add_argument("--limit", type=int, default=0, help="상위 N종목만 (테스트)")
    ap.add_argument("--top", type=int, default=10, help="추천 종목 수")
    ap.add_argument("--min-amount", type=float, default=5e8,
                    help="20일 평균 거래대금 하한(원)")
    ap.add_argument("--with-fib", action="store_true",
                    help="daily 모드에서 피보 목록도 함께 발송")
    ap.add_argument("--send-only", action="store_true",
                    help="daily: 스캔 없이 직전 거래일에 기록된 추천만 발송 "
                         "(nightly 의 발송 요일 단계)")
    ap.add_argument("--asof", type=_iso_date, default=None,
                    help="daily·exits: 발송 요일·직전 거래일·휴장 판정 "
                         "기준일 (YYYY-MM-DD). nightly 가 넘긴다 "
                         "(일요일 발송 · 밀린 회차 catch-up)")
    ap.add_argument("--include-preferred", action="store_true",
                    help="우선주 포함 (기본 제외)")
    ap.add_argument("--days", type=int, default=420, help="backfill 적재 봉 수")
    ap.add_argument("--throttle", type=float, default=0.35,
                    help="backfill 요청 간 대기(초)")
    ap.add_argument("--catchup", type=int, default=7,
                    help="update 시 소급 확인할 일수")
    ap.add_argument("--week-days", type=int, default=5, help="주간 집계 거래일수")
    ap.add_argument("--monthly", action="store_true",
                    help="weekly 에 전월 회고를 강제로 붙인다 "
                         "(기본: 매월 첫 금요일에만 자동)")
    ap.add_argument("--weekly-v2", action="store_true",
                    help="weekly: 주간 분석 v2 를 플래그와 무관하게 1회 실행 "
                         "(WEEKLY_ANALYSIS_V2)")
    ap.add_argument("--horizon", type=int, default=5,
                    help="자기검증 보유 가정 거래일수")
    ap.add_argument("--ignore-window", action="store_true",
                    help="flash 시간창 무시 (테스트)")
    ap.add_argument("--no-update", action="store_true",
                    help="flash 시 시세 갱신 생략")
    # ── 뉴스 관련 ──
    ap.add_argument("--news-hours", type=int, default=16,
                    help="브리핑에 포함할 최근 시간 범위")
    ap.add_argument("--no-collect", action="store_true",
                    help="브리핑 시 수집 생략 (이미 news 모드로 받았을 때)")
    ap.add_argument("--no-naver", action="store_true", help="네이버 금융 제외")
    ap.add_argument("--no-google", action="store_true", help="Google News 제외")
    ap.add_argument("--no-yahoo", action="store_true", help="Yahoo Finance 제외")
    ap.add_argument("--no-dart", action="store_true", help="DART 공시 제외")
    # ── 포지션 / 청산 ──
    ap.add_argument("--ticker", help="pos-open 종목코드")
    ap.add_argument("--name", help="pos-open 종목명 (생략 시 마스터에서 조회)")
    ap.add_argument("--qty", type=int, help="pos-open 수량")
    ap.add_argument("--price", type=float,
                    help="pos-open 진입가 (생략 시 최근 종가)")
    ap.add_argument("--date", help="pos-open 진입일 / reconcile 기준일 "
                                   "YYYY-MM-DD")
    ap.add_argument("--year", type=int, default=None,
                    help="holidays: 기준 연도 (그 해 + 다음 해 조회). 기본 올해")
    ap.add_argument("--track", choices=("VALUE", "TREND"),
                    help="pos-open 트랙 지정 (생략 시 점수로 자동 판정)")
    ap.add_argument("--note", help="포지션 메모")
    ap.add_argument("--id", type=int, help="pos-close 포지션 id")
    ap.add_argument("--log-id", type=int, help="fill 대상 exit_log id")
    ap.add_argument("--fill-price", type=float, help="fill 실제 체결가")
    ap.add_argument("--fill-qty", type=int,
                    help="fill 실제 체결 수량 (생략 시 신호 수량 전부)")
    ap.add_argument("--all", action="store_true",
                    help="pos-list 에서 종료된 포지션까지 표시")
    ap.add_argument("--no-rotation", action="store_true",
                    help="exits 에서 순환매(계층 7) 판정 제외")
    # ── 배제 플래그 ──
    ap.add_argument("--no-fdr", action="store_true",
                    help="flags: 관리종목(FDR) 조회 제외")
    ap.add_argument("--no-local", action="store_true",
                    help="flags: 로컬 판정(거래정지·동전주) 제외")
    ap.add_argument("--no-manual", action="store_true",
                    help="flags: 수동 CSV 오버라이드 제외")
    ap.add_argument("--dart-limit", type=int, default=0,
                    help="flags: 자본잠식 조회 종목 수 상한 (0=제한없음)")
    ap.add_argument("--dart-ttl", type=int, default=30,
                    help="flags: 자본잠식 캐시 유효일수")
    ap.add_argument("--offering-days", type=int, default=60,
                    help="flags: 증자/감사의견 공시 소급 일수")
    # ── 신용잔고 / 내보내기 ──
    # ── 배당 (collect-dividends) ──
    ap.add_argument("--div-years", type=int, default=5,
                    help="수집할 최근 사업연도 수")
    ap.add_argument("--div-year", type=int, default=0,
                    help="기준 사업연도 (기본: 사업보고서가 나온 최신 연도)")
    ap.add_argument("--div-ttl", type=int, default=30,
                    help="이 일수 안에 받은 종목은 건너뛴다 (월 1회 갱신)")
    ap.add_argument("--div-no-cashflow", action="store_true",
                    help="현금흐름표 조회 생략 (FCF 없이 배당만)")
    ap.add_argument("--credit-file", default="data/credit_manual.csv",
                    help="credit: 수동 신용잔고 CSV 경로")
    ap.add_argument("--export-dir", default="data/export",
                    help="export: 출력 디렉터리")
    ap.add_argument("--export-days", type=int, default=10,
                    help="export: 스냅샷 소급 일수")
    # ── 에이전트 연동 ──
    ap.add_argument("--backfill", action="store_true",
                    help="paper: 운영 로그 기준 소급 편입 (1회성)")
    ap.add_argument("--sent-log-dir", default="logs",
                    help="paper --backfill: 발송 기록을 찾을 로그 폴더")
    ap.add_argument("--json", action="store_true",
                    help="결과 요약을 stdout 에 JSON 한 줄로 출력 "
                         "(로그는 stderr 로 분리)")
    ap.add_argument("--env-file",
                    help="읽을 .env 경로 (기본: 저장소 루트의 .env)")
    ap.add_argument("--no-lock", action="store_true",
                    help="잡 락 사용하지 않음 (동시 실행 위험, 디버그용)")
    ap.add_argument("--lock-wait", type=int, default=0,
                    help="락이 잡혀 있을 때 대기할 초 (0=즉시 exit 3)")
    ap.add_argument("--force-unlock", action="store_true",
                    help="남아 있는 락을 강제 해제하고 시작")
    # ── 휴장일 / 중복 실행 ──
    ap.add_argument("--force", action="store_true",
                    help="휴장일 가드와 중복 실행 가드를 무시하고 실행")
    ap.add_argument("--no-auto-window", action="store_true",
                    help="brief-morning 의 뉴스 창 자동 확장을 끔")
    # ── [C] 국면 소급 ──
    ap.add_argument("--regime-index-start", default="2024-01-01",
                    help="regime-backfill: 지수 히스토리 시작일 (MA200 에 200봉 필요)")
    ap.add_argument("--regime-index-cache", default="data/index_cache",
                    help="regime-backfill: 지수 히스토리 CSV 캐시 폴더")
    # ── KRX 신용잔고 자동 수집 ──
    ap.add_argument("--bld", help="credit/credit-probe: KRX bld 코드 직접 지정")
    ap.add_argument("--no-krx", action="store_true",
                    help="credit: KRX 자동 수집 없이 수동 CSV 만 사용")
    # ── 키움 (계획 + REST 수집) ──
    ap.add_argument("--kw-limit", type=int, default=300,
                    help="kiwoom-plan/credit-kiwoom: 수집 대상 상한 (기본 300)")
    ap.add_argument("--kw-days", type=int, default=5,
                    help="kiwoom-plan: 스캔/추천 이력 조회 일수 (기본 5)")
    ap.add_argument("--write-targets",
                    help="kiwoom-plan: 대상 종목코드를 이 파일에 기록")
    ap.add_argument("--targets-file",
                    help="credit-kiwoom: 대상 종목코드 목록 파일 "
                         "(없으면 계획기가 직접 고름)")
    ap.add_argument("--kiwoom-out", default=KIWOOM_CREDIT_CSV,
                    help=f"credit-kiwoom: 결과 CSV 경로 "
                         f"(기본 {KIWOOM_CREDIT_CSV})")
    ap.add_argument("--kiwoom-mock", action="store_true",
                    help="credit-kiwoom: 모의투자 도메인 사용 "
                         "(KIWOOM_API_BASE 가 있으면 그쪽이 우선)")
    ap.add_argument("--kw-pages", type=int, default=1,
                    help="credit-kiwoom: ka10013 연속조회 페이지 상한 "
                         "(기본 1. 늘리면 종목당 요청이 늘어남)")
    ap.add_argument("--kw-retries", type=int, default=3,
                    help="credit-kiwoom: TR 재시도 횟수 (기본 3)")
    # ── 배치 이력 ──
    ap.add_argument("--runs-days", type=int, default=14,
                    help="runs: 조회 일수 (기본 14)")
    ap.add_argument("--runs-mode", help="runs: 특정 모드만 조회")
    # ── [E] 위험 정보 ──
    ap.add_argument("--amt-start", help="amt-backfill: 시작일 YYYY-MM-DD (필수)")
    ap.add_argument("--amt-end", help="amt-backfill: 끝일 YYYY-MM-DD (기본: 최신 시세일)")
    ap.add_argument("--risk-start", help="risk-backfill: 시작일 YYYY-MM-DD "
                                         "(기본: 시세 첫날)")
    ap.add_argument("--risk-end", help="risk-backfill: 끝일 YYYY-MM-DD "
                                       "(기본: 최신 거래일)")
    ap.add_argument("--holdings", help="rebalance: 보유 파일 경로 "
                                       "(기본 config.REBAL_HOLDINGS_FILE)")
    ap.add_argument("--runs-limit", type=int, default=200,
                    help="runs: 최대 행 수 (기본 200)")
    # ── 백테스트 ──
    ap.add_argument("--bt-step", type=int, default=5,
                    help="backtest: 평가 간격(거래일). 1이면 전수")
    ap.add_argument("--bt-cost", type=float, default=0.5,
                    help="backtest: 왕복 비용(%%)")
    ap.add_argument("--bt-max-hold", type=int, default=40,
                    help="backtest: 청산 시뮬 최대 보유 거래일")
    ap.add_argument("--bt-no-controls", action="store_true",
                    help="backtest: 대조군 생략 (빠른 확인용)")
    ap.add_argument("--bt-no-exits", action="store_true",
                    help="backtest: 청산 규칙 시뮬 생략")
    # ── [B] 추천 필터 ──
    ap.add_argument("--cooldown-days", type=int, default=0,
                    help="reco-events-backfill: 재추천 제한 창(거래일). "
                         "0 이면 RECO_COOLDOWN_DAYS, 그것도 0 이면 20")
    # ── [H] 지표 소급 ──
    ap.add_argument("--ind-from", help="indicators-backfill: 시작일 "
                    "(기본 최근 INDICATOR_BACKFILL_DAYS=250 거래일)")
    ap.add_argument("--ind-all", action="store_true",
                    help="indicators-backfill: 전 기간 (기본은 최근 250거래일)")
    ap.add_argument("--ind-to", help="indicators-backfill: 종료일 (기본 전 기간)")
    ap.add_argument("--index-cache", default="data/index_cache",
                    help="indicators-backfill: 지수 히스토리 CSV 캐시 폴더")
    args = ap.parse_args(argv)

    SUMMARY.clear()
    SUMMARY["_json"] = bool(args.json)
    SUMMARY["mode"] = args.mode
    SUMMARY["started"] = now_kst().isoformat(timespec="seconds")

    # 보존 기간이 지난 일자 로그 정리. 실행마다 한 번이면 충분하고,
    # 파일 수가 적어 비용이 없다.
    pruned = _prune_logs()
    if pruned:
        log.info("오래된 로그 %d개 정리 (%d일 보존): %s",
                 len(pruned), LOG_RETENTION_DAYS,
                 ", ".join(pruned[:5]) + ("..." if len(pruned) > 5 else ""))
        SUMMARY["logs_pruned"] = len(pruned)

    # ── 진입점 추적 ──
    # nightly.cmd 와 nightly.py 가 자식 환경에 STOCKNEWS_ENTRY=nightly 를
    # 넣는다. 없다면 누군가 run_screen.py 를 직접 부른 것이다.
    #
    # **차단하지 않는다.** 사람이 특정 모드를 지시하는 정당한 경로가 있고
    # (AGENTS.md 1장의 예외), 여기서 막으면 그 경로까지 죽는다. 기록만
    # 남겨서 나중에 '누가 직접 불렀나'를 추적할 수 있게 한다.
    #
    # 2026-09-07 에 파이프라인 진입점이 둘이라 사고가 났다. 그 뒤에도
    # 에이전트가 개별 모드를 직접 부르는 경로가 남아 있었는데, 그 사실을
    # runs 테이블을 뒤져서야 알았다. 이 로그가 있었으면 즉시 보였다.
    # strip() 은 장식이 아니다. cmd 에서 `set VAR=nightly && ...` 로 쓰면
    # 값에 후행 공백이 붙어 비교가 조용히 실패한다. 실측으로 겪었다.
    entry = os.getenv("STOCKNEWS_ENTRY", "").strip()
    SUMMARY["entry"] = entry or "direct"
    if entry != "nightly":
        log.warning(
            "진입점 표시 없음 — run_screen.py 직접 호출 "
            "(mode=%s pid=%s ppid=%s). 파이프라인 단계라면 "
            "hermes\\nightly.cmd 를 쓰십시오 (AGENTS.md 1장).",
            args.mode, os.getpid(), os.getppid())

    # .env 를 환경변수로 올린다. 여기가 아니면 TELEGRAM_* / DART_API_KEY 를
    # 읽는 시점에 이미 늦다. OS 환경변수가 이기므로 주입된 값은 보존된다.
    env_rep = load_env(args.env_file)
    SUMMARY["env_file"] = {"path": env_rep["path"], "exists": env_rep["exists"],
                           "keys": env_rep["keys"]}
    if not env_rep["exists"]:
        log.debug(".env 없음 (%s) — OS 환경변수만 사용", env_rep["path"])
    elif env_rep["unknown_keys"]:
        log.warning(".env 에 알 수 없는 키: %s",
                    ", ".join(sorted(env_rep["unknown_keys"])))

    if args.force_unlock:
        removed = clear_locks()
        log.warning("락 강제 해제: %s", removed or "없음")
        SUMMARY["unlocked"] = removed

    store = Store(args.db)
    t0 = time.time()
    started_at = now_kst().replace(tzinfo=None)
    lock = None
    try:
        # DB 쓰기 모드는 직렬화한다. 겹치면 database is locked 로 죽는다.
        if args.mode in _WRITE_MODES and not args.no_lock:
            lock = JobLock(mode=args.mode, wait_seconds=args.lock_wait)
            if not lock.acquire():
                log.error("다른 잡이 실행 중입니다: %s", lock.holder)
                SUMMARY["locked_by"] = lock.holder
                rc = EXIT_LOCKED
            else:
                rc = MODES[args.mode](store, args)
        else:
            rc = MODES[args.mode](store, args)
    except TelegramNotConfigured as exc:
        # 설정 문제다. 코드나 데이터 문제가 아니므로 전제조건으로 분류한다.
        log.error("%s", exc)
        rc = EXIT_PRECOND
        SUMMARY["error"] = str(exc)
    except KeyboardInterrupt:
        log.warning("사용자 중단")
        rc = EXIT_FAIL
        SUMMARY["error"] = "KeyboardInterrupt"
    except Exception as exc:  # noqa: BLE001
        log.exception("배치 실패 (%s): %s", args.mode, exc)
        rc = EXIT_FAIL
        SUMMARY["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if lock is not None:
            lock.release()

    elapsed = time.time() - t0
    # 발송이 실패했는데 exit 0 이면 무음 장애를 아무도 모른다. 판정 자체는
    # 성공했으므로 치명적 실패가 아니라 부분 실패로 알린다.
    if SUMMARY.get("send_failed") and rc == EXIT_OK:
        detail = ", ".join(
            f"{f.get('chat', '????')}: {f.get('status') or '무응답'}"
            for f in SUMMARY.get("send_failures", []))
        log.error("텔레그램 발송 %d건 실패%s — 부분 실패로 보고합니다",
                  SUMMARY["send_failed"], f" (수신자 {detail})" if detail else "")
        rc = EXIT_PARTIAL
    SUMMARY["exit_code"] = int(rc)
    SUMMARY["elapsed_sec"] = round(elapsed, 1)
    SUMMARY["finished"] = now_kst().isoformat(timespec="seconds")
    log.info("[%s] 종료 rc=%d · 소요 %.1f초", args.mode, rc, elapsed)

    # 배치 이력은 여기서 한 번만 남긴다. 모드 안에서 각자 부르면 빠뜨리는
    # 모드가 생긴다 (실제로 22개 중 2개만 기록하고 있었다). 예외로 죽은
    # 실행도 여기까지는 오므로 실패 이력이 남는다 — 그게 더 중요하다.
    if args.mode != "runs":
        ok_n, fail_n = _run_counts(rc)
        try:
            store.log_run(args.mode, started_at, ok_n, fail_n,
                          note=_run_note(rc), elapsed=elapsed)
        except Exception as exc:  # noqa: BLE001
            # 이력 기록 실패가 배치 결과를 바꾸면 안 된다.
            log.warning("runs 기록 실패: %s", exc)

    if args.json:
        payload = {k: v for k, v in SUMMARY.items() if not k.startswith("_")}
        print(json.dumps(payload, ensure_ascii=False, default=str))
    return rc


if __name__ == "__main__":
    sys.exit(main())
