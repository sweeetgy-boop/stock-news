# -*- coding: utf-8 -*-
"""v2 개편이 추가하는 테이블. `Store._init()` 이 `apply()` 를 부른다.

묶음마다 구역을 나눴다. **자기 구역 안에만** 추가한다.

  DDL_<묶음>        = "CREATE TABLE IF NOT EXISTS ... ;"   (여러 문장 가능)
  MIGRATIONS_<묶음> = (("테이블", "컬럼", "타입"), ...)      기존 테이블 컬럼 추가

`apply()` 는 이름이 DDL_ / MIGRATIONS_ 로 시작하는 모듈 전역을 이름순으로
모아 실행한다. 등록 목록을 따로 두지 않는 이유는 그 목록 한 줄이 묶음마다
같은 자리를 고쳐 병합 충돌이 나기 때문이다.

기존 테이블(recos, scans 등)의 **기존 컬럼은 바꾸지 않는다.** 컬럼 추가만
한다. recos 기록은 지금과 동일해야 한다.
"""
from __future__ import annotations

import sqlite3

__all__ = ["apply"]


# ── [A] 측정 바로잡기 ──
# (A 구역 시작)
# price_provisional : 확정 보정(reconcile)이 덮기 직전의 잠정 행 전체.
#   price_diffs 는 '달랐던 필드'만 남기므로, 보정 전 행을 그대로 되살리려면
#   이 표가 필요하다. (ticker, d) 당 한 번만 쓴다(INSERT OR IGNORE) — 처음
#   덮은 잠정값이 남는다. 확정 행은 다시 보정하지 않으므로 두 번 쓸 일도 없다.
DDL_A = """
CREATE TABLE IF NOT EXISTS price_provisional (
  ticker TEXT NOT NULL,
  d      TEXT NOT NULL,
  o REAL, h REAL, l REAL, c REAL, v REAL, amt REAL,
  source TEXT,                    -- 잠정 적재 경로 (pykrx/naver/fdr_snapshot)
  saved  TEXT,
  PRIMARY KEY (ticker, d)
);
CREATE INDEX IF NOT EXISTS ix_price_provisional_d ON price_provisional(d);
"""
# (A 구역 끝)


# ── [B] 추천 필터 ──
# (B 구역 시작)
# reco_events     : 재추천 제한용 이벤트([0] assign_events 결과의 이벤트 행).
#                   (ticker, event_date) 가 키라 재실행·--force 재스캔에도
#                   행이 늘지 않는다. send_filter.record() 가 그 날짜까지의
#                   이벤트를 지우고 다시 쓴다(결정적 재계산 = 멱등).
# reco_filter_log : 그날 발송·추적 대상에서 빠진 recos 행과 사유.
#                   (d, ticker) 키. 그날 행을 지우고 다시 쓴다.
DDL_B = """
CREATE TABLE IF NOT EXISTS reco_events (
  ticker TEXT NOT NULL,
  event_date TEXT NOT NULL,       -- 이벤트 날짜(첫 추천일 = 1일째)
  window_end TEXT,                -- 제한 종료일(N일째). 달력 밖이면 예상 거래일
  window_days INTEGER NOT NULL,   -- N (RECO_COOLDOWN_DAYS)
  name TEXT,
  slot TEXT,                      -- 이벤트 시작 행의 슬롯·등급·점수
  grade TEXT,
  score REAL,                     -- VALUE=매집, TREND=추세, 그 외=max(매집,추세)
  last_d TEXT,                    -- 기간 중 마지막 추천일
  last_slot TEXT,
  last_grade TEXT,
  days_listed INTEGER,            -- 기간 중 추천 목록에 오른 거래일 수
  changes TEXT,                   -- 기간 중 슬롯·등급 변화 기록 (없으면 NULL)
  PRIMARY KEY (ticker, event_date)
);
CREATE INDEX IF NOT EXISTS ix_reco_events_end ON reco_events(window_end);

CREATE TABLE IF NOT EXISTS reco_filter_log (
  d TEXT NOT NULL,
  ticker TEXT NOT NULL,
  name TEXT,
  rank INTEGER,
  slot TEXT,
  grade TEXT,
  reason TEXT NOT NULL,           -- SEQ / 보충 / 국면 / 재추천 제한
  regime TEXT,                    -- 그날 국면 라벨 (없으면 NULL)
  event_date TEXT,                -- 재추천 제한일 때 소속 이벤트 날짜
  day_in_window INTEGER,
  PRIMARY KEY (d, ticker)
);
CREATE INDEX IF NOT EXISTS ix_reco_filter_log_reason ON reco_filter_log(reason);
"""
# (B 구역 끝)


# ── [C] 국면 라벨 ──
# (C 구역 시작)
# market_regime : 거래일별 국면. 정의·전환 규칙은 stocknews/regime.py.
#   label      확정 국면(상승/중립/하락). NULL = 판정 불가(null_reason) 또는
#              확정 전(첫 5거래일 연속 충족 전).
#   raw_label  그날 조건만으로 본 국면(5일 확인 전). NULL = 판정 불가.
#   pending_*  전환 대기 중인 새 조건과 연속 일수.
#   fresh      지수 마지막 날짜 = 기준일. 0 이면 지수 칸·label 은 NULL.
#   kind       '소급'(regime-backfill) / '실시간'(daily 단계).
# reco_regime : 추천 시점 국면 스냅샷. recos 테이블은 컬럼 하나도 건드리지
#   않는다(기존 smoke 'recos 스키마 불변' 이 정확한 컬럼 목록을 강제한다).
#   (d, rank) 로 recos 와 1:1 조인.
DDL_C = """
CREATE TABLE IF NOT EXISTS market_regime (
  d               TEXT PRIMARY KEY,
  label           TEXT,
  raw_label       TEXT,
  pending_label   TEXT,
  pending_days    INTEGER,
  kospi_close     REAL,
  kospi_ma200     REAL,
  ma200_gap_pct   REAL,
  kospi_ret_20d   REAL,
  above_ma60_pct  REAL,
  n_ma60_universe INTEGER,
  fresh           INTEGER NOT NULL DEFAULT 0,
  null_reason     TEXT,
  kind            TEXT,
  calc_version    INTEGER,
  created         TEXT
);
CREATE TABLE IF NOT EXISTS reco_regime (
  d       TEXT NOT NULL,
  rank    INTEGER NOT NULL,
  ticker  TEXT,
  regime  TEXT,
  kind    TEXT,
  created TEXT,
  PRIMARY KEY (d, rank)
);
"""
# 지수 확정 표시 (R3-3, stocknews/index_confirm.py) — market_context·market_regime 공통
#   is_final      1 = KRX 오픈API 공식 값으로 확정. 0 = 잠정. NULL = 이 컬럼 이전 기록
#   index_source  'KRX'(공식) / 'FDR잠정'(그날 밤 FinanceDataReader) /
#                 'FDR'(regime-backfill 이 FDR 히스토리 현재 값으로 소급) / NULL
#   confirmed_at  확정 시각(KST)
MIGRATIONS_C = (
    ("market_context", "is_final", "INTEGER"),
    ("market_context", "index_source", "TEXT"),
    ("market_context", "confirmed_at", "TEXT"),
    ("market_regime", "is_final", "INTEGER"),
    ("market_regime", "index_source", "TEXT"),
    ("market_regime", "confirmed_at", "TEXT"),
)
# (C 구역 끝)


# ── [D·F] 추천 추적 · 평일 종목 발송 개편 ──
# (DF 구역 시작)
# 전부 **추가 전용**이다. UPDATE·DELETE 는 트리거가 막는다(정정은 정정 행
# 추가 — paper_positions.corrects_id / paper_results.corrects_id). 코드에도
# 수정 경로가 없다(smoke s40 이 PaperBook 공개 메서드 이름을 검사한다).
#
#   paper_sends          실제 발송 기록 (d, ticker, kind). 편입의 근거
#   paper_positions      편입(또는 미편입 + 사유) 1행 = 발송된 이벤트 1건
#   paper_results        보유기간 h 확정 성적 (5/10/20/40/60, 20 = 최종 표시)
#   paper_random_bundles 신호일별 무작위 100묶음 구성 (고정 시드)
#   paper_random_results 묶음별 h 성적 + 추천 묶음의 백분위(bundle = -1)
#   paper_shadow         그림자 청산 (현행 엔진 / 대안 세트 / 고정 20일)
DDL_DF = """
CREATE TABLE IF NOT EXISTS paper_sends (
  d TEXT NOT NULL, ticker TEXT NOT NULL, kind TEXT NOT NULL,
  sent_at TEXT, source TEXT,
  PRIMARY KEY (d, ticker, kind)
);
CREATE TABLE IF NOT EXISTS paper_positions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id TEXT NOT NULL, ticker TEXT NOT NULL, name TEXT,
  signal_d TEXT NOT NULL, event_date TEXT, day_in_window INTEGER,
  enrolled INTEGER NOT NULL, entry_date TEXT, entry_price REAL,
  entry_status TEXT, skip_reason TEXT,
  market TEXT, slot TEXT, grade TEXT, rank INTEGER,
  value_score REAL, trend_score REAL, regime TEXT, track TEXT,
  stop_price REAL, alt_stop_price REAL, atr14 REAL,
  band_hi REAL, band_mid REAL, band_lo REAL, fib_0382 REAL, cross_low REAL,
  backfill INTEGER DEFAULT 0, corrects_id INTEGER, note TEXT, created TEXT
);
CREATE INDEX IF NOT EXISTS ix_paper_pos_event ON paper_positions(event_id);
CREATE TABLE IF NOT EXISTS paper_results (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  position_id INTEGER NOT NULL, horizon INTEGER NOT NULL,
  exit_date TEXT, exit_price REAL, status TEXT,
  ret REAL, net REAL, idx REAL, ex_idx REAL, med REAL, ex_med REAL,
  mdd REAL, corrects_id INTEGER, created TEXT
);
CREATE INDEX IF NOT EXISTS ix_paper_res_pos ON paper_results(position_id, horizon);
CREATE TABLE IF NOT EXISTS paper_random_bundles (
  signal_d TEXT NOT NULL, bundle INTEGER NOT NULL, k INTEGER, seed TEXT,
  universe_n INTEGER, tickers TEXT, created TEXT,
  PRIMARY KEY (signal_d, bundle)
);
CREATE TABLE IF NOT EXISTS paper_random_results (
  signal_d TEXT NOT NULL, horizon INTEGER NOT NULL, bundle INTEGER NOT NULL,
  mean_net REAL, n_ok INTEGER, pct REAL, rank INTEGER, created TEXT,
  PRIMARY KEY (signal_d, horizon, bundle)
);
CREATE TABLE IF NOT EXISTS paper_shadow (
  position_id INTEGER NOT NULL, rule_set TEXT NOT NULL, seq INTEGER NOT NULL,
  rule TEXT, layer INTEGER, ratio REAL,
  signal_date TEXT, exec_date TEXT, exec_price REAL,
  plan_price REAL, gap_pct REAL, net REAL, hold_net REAL,
  regime TEXT, created TEXT,
  PRIMARY KEY (position_id, rule_set, seq)
);
CREATE TRIGGER IF NOT EXISTS paper_sends_no_upd BEFORE UPDATE ON paper_sends
  BEGIN SELECT RAISE(ABORT, 'paper_sends is append-only'); END;
CREATE TRIGGER IF NOT EXISTS paper_sends_no_del BEFORE DELETE ON paper_sends
  BEGIN SELECT RAISE(ABORT, 'paper_sends is append-only'); END;
CREATE TRIGGER IF NOT EXISTS paper_positions_no_upd BEFORE UPDATE ON paper_positions
  BEGIN SELECT RAISE(ABORT, 'paper_positions is append-only'); END;
CREATE TRIGGER IF NOT EXISTS paper_positions_no_del BEFORE DELETE ON paper_positions
  BEGIN SELECT RAISE(ABORT, 'paper_positions is append-only'); END;
CREATE TRIGGER IF NOT EXISTS paper_results_no_upd BEFORE UPDATE ON paper_results
  BEGIN SELECT RAISE(ABORT, 'paper_results is append-only'); END;
CREATE TRIGGER IF NOT EXISTS paper_results_no_del BEFORE DELETE ON paper_results
  BEGIN SELECT RAISE(ABORT, 'paper_results is append-only'); END;
CREATE TRIGGER IF NOT EXISTS paper_rb_no_upd BEFORE UPDATE ON paper_random_bundles
  BEGIN SELECT RAISE(ABORT, 'paper_random_bundles is append-only'); END;
CREATE TRIGGER IF NOT EXISTS paper_rb_no_del BEFORE DELETE ON paper_random_bundles
  BEGIN SELECT RAISE(ABORT, 'paper_random_bundles is append-only'); END;
CREATE TRIGGER IF NOT EXISTS paper_rr_no_upd BEFORE UPDATE ON paper_random_results
  BEGIN SELECT RAISE(ABORT, 'paper_random_results is append-only'); END;
CREATE TRIGGER IF NOT EXISTS paper_rr_no_del BEFORE DELETE ON paper_random_results
  BEGIN SELECT RAISE(ABORT, 'paper_random_results is append-only'); END;
CREATE TRIGGER IF NOT EXISTS paper_shadow_no_upd BEFORE UPDATE ON paper_shadow
  BEGIN SELECT RAISE(ABORT, 'paper_shadow is append-only'); END;
CREATE TRIGGER IF NOT EXISTS paper_shadow_no_del BEFORE DELETE ON paper_shadow
  BEGIN SELECT RAISE(ABORT, 'paper_shadow is append-only'); END;
"""
# (DF 구역 끝)


# ── [E] 위험 정보 ──
# (E 구역 시작)
# 종목별 EWMA 일간 변동성 σ (stocknews/risk.py). 기록 전용.
#   sigma_ewma    일간 σ, 소수(0.023 = 2.3%). NULL 행은 쓰지 않는다.
#   lam           그 행을 계산한 λ
#   calc_version  config.RISK_CALC_VERSION. 정의가 바뀌면 새 버전으로 쌓인다
#   kind          '실시간' = daily 스캔 단계가 그날 기록 (그날까지 데이터만)
#                 '소급'   = --mode risk-backfill 이 과거 날짜를 채움
#                 같은 정의·같은 입력이라 값은 같다. 실시간 행이 이긴다
#                 (소급은 INSERT OR IGNORE, 실시간은 INSERT OR REPLACE).
# 스키마는 I 묶음(상관 행렬·GARCH 비교)과의 계약이다. 바꾸지 않는다.
DDL_E = """
CREATE TABLE IF NOT EXISTS risk_metrics (
    d            TEXT NOT NULL,
    ticker       TEXT NOT NULL,
    sigma_ewma   REAL,
    lam          REAL,
    calc_version INTEGER NOT NULL,
    kind         TEXT NOT NULL,
    created      TEXT,
    PRIMARY KEY (d, ticker, calc_version)
);
CREATE INDEX IF NOT EXISTS idx_risk_metrics_ticker
    ON risk_metrics(ticker, d);
"""
# (E 구역 끝)


# ── [G] 뉴스 ──
# (G 구역 시작)
# (G 구역 끝)


# ── [H] 지표 기록 ──
# (H 구역 시작)
# 지표 기록. 1행 = (날짜, 종목, 지표, 계산버전). value NULL = 계산했지만 규칙상
# 값 없음(점프·신선도·상장일수). kind = '소급' | '실시간'.
# 이전 calc_version 행은 덮어쓰지 않는다 — 쓰기는 전부 INSERT OR IGNORE.
# WITHOUT ROWID: PK 가 곧 테이블이라 PK 인덱스 사본이 따로 생기지 않는다
# (약 1천만 행 규모. 사본 실측 rowid 표 1,158MB → 782MB). 소급 행은
# created 를 NULL 로 둬 560MB (계산 시각은 runs 테이블에 있다).
DDL_H = """
CREATE TABLE IF NOT EXISTS indicator_log (
  d            TEXT    NOT NULL,
  ticker       TEXT    NOT NULL,
  name         TEXT    NOT NULL,
  value        REAL,
  calc_version INTEGER NOT NULL,
  kind         TEXT    NOT NULL,
  created      TEXT,
  PRIMARY KEY (d, ticker, name, calc_version)
) WITHOUT ROWID;
"""
# (H 구역 끝)


# ── [I] 주간 분석 ──
# (I 구역 시작)
# (I 구역 끝)


# ── [J] 정리 ──
# (J 구역 시작)
# (J 구역 끝)


# ── [S] 신호 후보 (눌림목 · 경영권 분쟁) — 2026-11-20 ──
# (S 구역 시작)
# sig_pullback : 그날 눌림목 판정에 걸린 종목 전부(제외된 것도 skip 사유와 함께).
#                (d, ticker) 키. 그날 행을 지우고 다시 쓴다(결정적 재계산).
#                listed=1 이 그날 목록에 오른 종목(하루 최대 5 · 재등재 제한 통과).
# sig_dispute  : 감지된 경영권 분쟁 공시. 접수번호 키(INSERT OR IGNORE).
# sig_paper    : 종이 추적 편입(유형별). **추가 전용.** recos·paper_* 와 섞지 않는다.
# sig_results  : 확정 성적. rule = h5/h20/h60(보유 거래일) / ma_exit(평균선 이탈 종료). 추가 전용.
# sig_dispute_news       : 경영권 분쟁 보도 사건(종목별 · 60일 묶음). 표시 여부·뒤따른 공시를 갱신한다.
# sig_dispute_news_items : 사건에 묶인 기사(뉴스 id 키 — 같은 기사를 두 번 세지 않는다).
# sig_meta     : 신호 기능의 1회성 표시(분쟁 공시 초기 적재 등).
DDL_S = """
CREATE TABLE IF NOT EXISTS sig_pullback (
  d TEXT NOT NULL, ticker TEXT NOT NULL, name TEXT,
  ma INTEGER NOT NULL,            -- 해당한 평균선 중 가장 짧은 것 (20/40/60)
  ma_value REAL,                  -- 그날 평균선 값
  runs INTEGER, held INTEGER,     -- 직전 120봉의 닿음 묶음 수 / 지킨 묶음 수
  ratio REAL,                     -- held / runs
  close REAL, low REAL,
  high250 REAL,                   -- 직전 250봉 고가 최고값(당일 제외)
  drop_pct REAL,                  -- 종가가 그보다 낮은 비율(%). 신고가면 0
  amt20 REAL,                     -- 최근 20봉 평균 거래대금
  listed INTEGER NOT NULL DEFAULT 0,
  rank INTEGER,
  skip TEXT,                      -- drop / cooldown / max / bars
  created TEXT,
  PRIMARY KEY (d, ticker)
);
CREATE INDEX IF NOT EXISTS ix_sig_pullback_ticker ON sig_pullback(ticker);
CREATE TABLE IF NOT EXISTS sig_dispute (
  rcept_no TEXT PRIMARY KEY,
  ticker TEXT NOT NULL, name TEXT,
  kind TEXT NOT NULL,             -- lawsuit / tender / proxy
  rcept_dt TEXT NOT NULL,         -- 공시 접수일
  title TEXT, filer TEXT, source TEXT, detected TEXT
);
CREATE INDEX IF NOT EXISTS ix_sig_dispute_dt ON sig_dispute(rcept_dt);
CREATE TABLE IF NOT EXISTS sig_paper (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,             -- pullback / dispute
  ticker TEXT NOT NULL, name TEXT,
  signal_d TEXT NOT NULL,         -- 신호일(눌림목 = 판정일, 분쟁 = 사건일)
  ref TEXT,                       -- 눌림목 = 평균선(20/40/60), 분쟁 = 접수번호
  sub TEXT,                       -- 분쟁 유형
  entry_date TEXT, entry_price REAL, entry_status TEXT,
  enrolled INTEGER NOT NULL DEFAULT 0,
  skip_reason TEXT, created TEXT,
  UNIQUE (kind, ticker, signal_d)
);
CREATE TABLE IF NOT EXISTS sig_results (
  paper_id INTEGER NOT NULL,
  rule TEXT NOT NULL,             -- h20 / ma_exit
  exit_date TEXT, exit_price REAL, status TEXT,
  ret REAL, net REAL, days INTEGER, created TEXT,
  PRIMARY KEY (paper_id, rule)
);
CREATE TABLE IF NOT EXISTS sig_dispute_news (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticker TEXT NOT NULL, name TEXT,
  kind TEXT NOT NULL,             -- first(첫 보도) / after_filing(공시 뒤 보도)
  first_news_id TEXT,
  first_at TEXT NOT NULL,         -- 첫 기사 시각(KST)
  title TEXT, source TEXT, url TEXT,
  expr TEXT,                      -- 걸린 표현(유형 이름)
  n_articles INTEGER NOT NULL DEFAULT 1,   -- 지금까지 같은 사건으로 묶인 기사 수
  last_at TEXT,
  detected TEXT,                  -- 감지 시각
  prior_filing_dt TEXT,           -- 직전 120거래일 안 분쟁 공시 접수일(있으면 after_filing)
  show_skip TEXT,                 -- 표시하지 않는 이유(공시 뒤 보도 / 소급 / 60일 안 표시). NULL = 표시 대상
  shown INTEGER NOT NULL DEFAULT 0,
  shown_at TEXT,
  filing_after_dt TEXT,           -- 첫 기사 뒤 실제로 나온 첫 분쟁 공시
  filing_after_no TEXT
);
CREATE INDEX IF NOT EXISTS ix_sig_dispute_news_ticker ON sig_dispute_news(ticker);
CREATE TABLE IF NOT EXISTS sig_dispute_news_items (
  news_id TEXT PRIMARY KEY,
  ticker TEXT NOT NULL, expr TEXT, published TEXT,
  event_id INTEGER, created TEXT
);
CREATE INDEX IF NOT EXISTS ix_sig_dispute_news_items_t ON sig_dispute_news_items(ticker, published);
CREATE TABLE IF NOT EXISTS sig_meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS sig_dispute_instant (   -- 첫 보도 즉시 알림(사건당 한 번 · 같은 종목은 60일 안 한 번)
  event_id INTEGER PRIMARY KEY, ticker TEXT NOT NULL, name TEXT,
  sent_at TEXT NOT NULL, day TEXT NOT NULL,          -- 보낸 시각 · 그 날짜(하루 상한 계산)
  via TEXT, price_ok INTEGER
);
CREATE TABLE IF NOT EXISTS sig_dividend_data (     -- 고배당: 그날 받은 종목별 값과 판정
  d TEXT NOT NULL, ticker TEXT NOT NULL, name TEXT, sector TEXT,
  close REAL, high250 REAL,
  fy TEXT,                        -- 가장 최근 확정 사업연도 (예: 202512)
  dps0 REAL, dps1 REAL, dps2 REAL,   -- 주당 배당금: 최근 · 1년 전 · 2년 전
  eps REAL, op REAL,              -- 최근 연도 EPS(원) · 영업이익(억원)
  yield_pct REAL, payout_pct REAL,
  ok INTEGER NOT NULL DEFAULT 0, fail TEXT,          -- 조건 통과 여부 · 탈락 사유
  stop TEXT,                      -- "그만 사는 신호" 사유(없으면 NULL)
  PRIMARY KEY (d, ticker)
);
CREATE TABLE IF NOT EXISTS sig_dividend_list (     -- 고배당: 날짜별 목록(상위 10)
  d TEXT NOT NULL, rank INTEGER NOT NULL, ticker TEXT NOT NULL, name TEXT,
  yield_pct REAL, sector TEXT,
  PRIMARY KEY (d, rank)
);
CREATE INDEX IF NOT EXISTS ix_sig_dividend_list_t ON sig_dividend_list(ticker, d);
CREATE TRIGGER IF NOT EXISTS sig_paper_no_upd BEFORE UPDATE ON sig_paper
BEGIN SELECT RAISE(ABORT, 'sig_paper is append-only'); END;
CREATE TRIGGER IF NOT EXISTS sig_paper_no_del BEFORE DELETE ON sig_paper
BEGIN SELECT RAISE(ABORT, 'sig_paper is append-only'); END;
CREATE TRIGGER IF NOT EXISTS sig_results_no_upd BEFORE UPDATE ON sig_results
BEGIN SELECT RAISE(ABORT, 'sig_results is append-only'); END;
CREATE TRIGGER IF NOT EXISTS sig_results_no_del BEFORE DELETE ON sig_results
BEGIN SELECT RAISE(ABORT, 'sig_results is append-only'); END;
"""
# (S 구역 끝)


# ── [T] 거래대금 채움 기록 · 스캔 점검 (2026-11-30) ──
# amt_fill_log : 날짜별로 prices.amt 의 빈 칸을 어느 자료로 몇 행 채웠는지(amt_fill.fill_day).
# scan_health  : 매일 스캔의 크기 — 유동성 필터 통과 수·추천 수·전 거래일 거래대금 채움.
#                다음 날 '전날의 절반 미만' 판정의 기준이다(scan_health.check).
DDL_T = """
CREATE TABLE IF NOT EXISTS amt_fill_log (
  d TEXT NOT NULL, source TEXT NOT NULL,
  rows INTEGER NOT NULL DEFAULT 0, total INTEGER, at TEXT,
  PRIMARY KEY (d, source)
);
CREATE TABLE IF NOT EXISTS scan_health (
  d TEXT PRIMARY KEY,
  pool INTEGER,                   -- 유동성 필터 통과 종목 수
  recos INTEGER,                  -- 그날 기록된 추천 수
  amt_d TEXT,                     -- 거래대금 채움을 본 날(전 거래일)
  amt_have INTEGER, amt_total INTEGER,
  alerts TEXT,                    -- 그날 나간 알림 문구(없으면 NULL)
  created TEXT
);
"""
# era : 유동성 필터 수리 전후 구분("pre_fix" / "post_fix" · config.FILTER_FIX_DATE 기준).
MIGRATIONS_T = (("scan_health", "era", "TEXT"),)


def apply(con: sqlite3.Connection) -> None:
    """v2 DDL·컬럼 추가를 멱등하게 적용한다."""
    g = globals()
    for name in sorted(k for k in g if k.startswith("DDL_")):
        sql = g[name]
        if sql and str(sql).strip():
            con.executescript(str(sql))
    for name in sorted(k for k in g if k.startswith("MIGRATIONS_")):
        for table, col, coltype in g[name] or ():
            have = {r[1] for r in con.execute(
                f"PRAGMA table_info({table})").fetchall()}
            if have and col not in have:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {coltype}")
