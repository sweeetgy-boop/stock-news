# -*- coding: utf-8 -*-
"""추천 종목 차트 PNG + 텔레그램 캡션.

추천 10선 텍스트는 숫자만 준다. '밴드 중심까지 -12%' 는 읽어야 알지만
차트는 보면 안다. 그래서 발송하는 날 상위 등급 몇 종목만 그림을 붙인다.

그리는 것은 **채점에 실제로 쓴 값뿐이다.** 밴드·피보·P0·매물대를 차트에서
따로 계산하면 발송된 점수와 그림이 어긋나도 알 수 없다. 그래서
  - 밴드·피보·P0 는 ScreenResult 의 값을 그대로 쓰고,
  - 매물대는 P0(방법 C)와 같은 함수·같은 구간·같은 칸 수로 센다
    (`cost_basis.volume_profile`).
예외는 하단 OBV 띠와 캡션 마지막 줄이다. 채점에 쓰지 않는 기록 전용
지표이고, 값은 `scans.obv_slope20` 에 기록되는 것과 같다.

실패는 종목 단위로 격리한다. 차트는 부가 정보이고, 차트 한 장 때문에
텍스트 발송이 막히면 주객이 바뀐다.
"""
from __future__ import annotations

import html
import logging
import os
import re
import shutil
import warnings
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from .config import Config, DEFAULT, watchlist_codes
from .contracts import ObvSignal, ScreenResult
from .cost_basis import POC_MIN_LOOKBACK, volume_profile
from .indicators import moving_averages, obv_fit, obv_series, split_traces
from .notify import TELEGRAM_CAPTION_MAX, caption_units, fit_caption, now_kst
from .renderer import bar, stock_label
from .screener import HARD_EXCLUSION_FLAGS

log = logging.getLogger(__name__)

__all__ = ["GRADE_RANK", "grade_at_least", "ChartJob", "ChartOut",
           "jobs_from_picks", "jobs_from_rows", "select_targets",
           "korean_font", "render_chart", "chart_caption", "chart_path",
           "prune_chart_dirs", "build_charts", "line_levels", "album_items",
           "obv_line", "obv_display", "obv_panel_note", "draw_obv_panel",
           "OBV_EXCLUDED_NOTE", "watchlist_jobs", "watchlist_header",
           "drop30_report"]

# 등급 순서. 작을수록 높다. NONE 은 차트 대상이 아니므로 없다.
GRADE_RANK = {"S+": 0, "S": 1, "A": 2, "B": 3}

# 색. 캔들은 국내 관례(상승 빨강 · 하락 파랑)를 따른다. 나머지는
# dataviz 기본 팔레트의 범주 슬롯이고, 선마다 선 모양도 달리해
# 색만으로 구분하지 않는다(범례 + 우측 직접 라벨).
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK2 = "#52514e"
GRID = "#e4e3df"
UP = "#e34948"
DOWN = "#2a78d6"
MA_COLORS = ("#eb6834", "#1baf7a", "#4a3aa7")   # MA 단·중·장
BAND = "#d55181"
FIB = "#008300"
VP = "#9c9a92"
CONE = "#138d90"     # [E] 20일 예상 범위 (RISK_INFO)
STOP = "#b42318"     # [E] 가정 손절선 (원뿔 구간에만)
HIGH52 = "#b07d2b"   # [H] 52주 고가선 (INDICATOR_LOG ON 일 때만)
DROP30 = "#6f7d8c"   # [S] −30%선 (DROP30_LINE ON 일 때만) — 청회색 긴 점선
DROP30_DASH = (0, (5, 3))

TRACK_KR = {"VALUE": "매집", "TREND": "추세", "BOTH": "시퀀스"}
OBV_NULL_KR = {"split": "분할 흔적", "price_gap": "가격 단절",
               "short": "봉 부족", "no_volume": "거래량 없음"}
DIV_KR = {1: "강세", -1: "약세", 0: "없음"}
# 분할 흔적(split · price_gap)으로 NULL 인 종목의 OBV 패널 문구. 선은 없다.
OBV_EXCLUDED_NOTE = "OBV 계산 제외(수정주가 구간)"


def grade_at_least(grade: str | None, min_grade: str) -> bool:
    """grade 가 min_grade 이상인가. 모르는 등급(NONE 포함)은 False."""
    if min_grade not in GRADE_RANK:
        raise ValueError(f"CHART_MIN_GRADE 는 {list(GRADE_RANK)} 중 하나여야"
                         f" 합니다: {min_grade!r}")
    g = GRADE_RANK.get(str(grade or "").strip())
    return g is not None and g <= GRADE_RANK[min_grade]


# ══════════════════════════ 대상 선정 ══════════════════════════
@dataclass(frozen=True)
class ChartJob:
    """차트 1장의 주문. 추천 행 하나에 대응한다.

    result   : 방금 채점한 ScreenResult (스캔 경로). None 이면 DB 시세로
               재계산한다 (일요일 경로 — recos 에는 원본 객체가 없다).
    recorded : recos 에 기록된 (매집, 추세). 재계산 값과 다르면 캡션에 적는다.
    """

    rank: int
    ticker: str
    name: str
    grade: str
    slot: str = ""
    result: ScreenResult | None = None
    recorded: tuple[float, float] | None = None


@dataclass(frozen=True)
class ChartOut:
    rank: int
    ticker: str
    name: str
    path: Path | None
    caption: str = ""
    error: str | None = None


def jobs_from_picks(picks: list) -> list[ChartJob]:
    """[(slot, ScreenResult), ...] -> ChartJob. 순위는 1부터."""
    return [ChartJob(rank=i, ticker=r.ticker, name=r.name, grade=r.grade,
                     slot=str(slot), result=r)
            for i, (slot, r) in enumerate(picks, 1)]


def jobs_from_rows(rows) -> list[ChartJob]:
    """recos 행(DataFrame) -> ChartJob."""
    if rows is None or len(rows) == 0:
        return []
    out = []
    for _, r in rows.iterrows():
        out.append(ChartJob(
            rank=int(r["rank"]), ticker=str(r["ticker"]),
            name=str(r["name"] or r["ticker"]), grade=str(r["grade"]),
            slot=str(r["slot"] or ""),
            recorded=(float(r["value_score"]), float(r["trend_score"]))))
    return out


def select_targets(jobs: list[ChartJob], cfg: Config = DEFAULT) -> list[ChartJob]:
    """추천 순위 순으로 max_count 까지. min_grade 가 있으면 그 이상만.

    기본은 등급 필터 없음 · 10장 = 10선 전부 (config CHART_* 주석 참조).
    """
    c = cfg.chart
    ok = [j for j in jobs
          if c.min_grade is None or grade_at_least(j.grade, c.min_grade)]
    ok.sort(key=lambda j: j.rank)
    return ok[:max(0, int(c.max_count))]


def brief_rows(new_rows):
    """평일 저녁 브리핑 ① 대상(dict 목록) → 차트 앨범 입력(DataFrame · rank = ① 의 번호).
    앨범(run_screen._brief_evening_v2)과 추천 메시지의 【최종 추천 · 차트 첨부】 가 같이 쓴다."""
    if not new_rows:
        return None
    rows = pd.DataFrame(list(new_rows))
    rows["rank"] = range(1, len(rows) + 1)      # ① 의 번호와 같게
    return rows


def brief_targets(new_rows, cfg: Config = DEFAULT) -> list[ChartJob]:
    """평일 저녁 브리핑 차트 앨범의 대상(앨범 순서). 앨범이 쓰는 함수 그대로:
    brief_rows → jobs_from_rows → select_targets. 새 선정 기준을 두지 않는다."""
    return select_targets(jobs_from_rows(brief_rows(new_rows)), cfg)


def watchlist_jobs(scans, cfg: Config = DEFAULT) -> list[ChartJob]:
    """저녁 브리핑 관심종목 앨범 대상. scans 는 **한 스캔일**의 행이다.

    WATCHLIST 중 등급이 cfg.chart.watch_grades 에 든 종목만. NONE 과
    스냅샷에 없는 종목('스캔 제외')은 빠진다. 정렬은 등급 높은 순, 같은
    등급이면 max(매집, 추세) → min(매집, 추세) → 코드 순. watch_max 개까지.
    스캔 결과를 읽기만 한다 — 점수·등급을 새로 매기지 않는다.
    """
    c = cfg.chart
    bad = [g for g in c.watch_grades if g not in GRADE_RANK]
    if bad:
        raise ValueError(f"WATCHLIST_ALBUM_GRADES 는 {list(GRADE_RANK)} 중에서만"
                         f" 고를 수 있습니다: {bad}")
    if scans is None or len(scans) == 0:
        return []
    watch = watchlist_codes()
    cand = []
    for _, r in scans.iterrows():
        code = str(r["ticker"]).zfill(6)
        g = str(r["grade"] or "").strip()
        if code not in watch or g not in c.watch_grades:
            continue
        v = float(r["value_score"] or 0.0)
        t = float(r["trend_score"] or 0.0)
        cand.append((GRADE_RANK[g], -max(v, t), -min(v, t), code,
                     str(r.get("name") or watch[code][0]), g, v, t))
    cand.sort()
    return [ChartJob(rank=i, ticker=code, name=name, grade=g,
                     recorded=(v, t))
            for i, (_gr, _a, _b, code, name, g, v, t)
            in enumerate(cand[:max(0, int(c.watch_max))], 1)]


def watchlist_header(n: int, scan_date: str) -> str:
    """관심종목 앨범 첫 장 캡션 맨 위 한 줄. 추천 앨범과 헷갈리지 않게 한다."""
    return f"📌 <b>관심종목 차트 {n}종목</b> (스캔 {scan_date} · 추천 아님)"


# ══════════════════════════ 폰트 ══════════════════════════
_FONT: dict = {}


def korean_font(cfg: Config = DEFAULT) -> str | None:
    """한글 폰트 이름. 없으면 경고 한 번 남기고 None (기본 폰트로 그린다).

    matplotlib 기본 폰트(DejaVu Sans)에는 한글이 없어 □ 로 나온다. 에러가
    아니라 경고만 나고 PNG 는 멀쩡히 생기므로, 보기 전에는 모른다.

    찾는 순서: `cfg.chart.font`(맑은 고딕) -> Windows 면 malgun.ttf 직접 등록
    -> `cfg.chart.font_fallbacks`(macOS·Linux 의 한글 폰트). Windows 에서는
    첫 단계에서 끝나므로 예전과 같은 폰트가 잡힌다.
    """
    if "name" in _FONT:
        return _FONT["name"]
    from matplotlib import font_manager

    want = cfg.chart.font
    have = {f.name for f in font_manager.fontManager.ttflist}
    name = want if want in have else None
    if name is None and os.name == "nt":
        # 폰트 캐시가 시스템 폰트를 못 본 경우. 파일을 직접 등록한다.
        windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
        p = Path(windir) / "Fonts" / "malgun.ttf"
        if p.is_file():
            try:
                font_manager.fontManager.addfont(str(p))
                name = font_manager.FontProperties(fname=str(p)).get_name()
            except Exception as exc:  # noqa: BLE001
                log.warning("맑은 고딕 등록 실패 (%s): %s", p, exc)
    if name is None:
        name = next((f for f in cfg.chart.font_fallbacks if f in have), None)
    if name is None:
        log.warning("한글 폰트 '%s' 없음 (후보 %s 도 없음) — 차트의 한글이 □ 로 "
                    "깨집니다. 맑은 고딕(Windows) 또는 후보 폰트 중 하나를 "
                    "설치하십시오.", want, ", ".join(cfg.chart.font_fallbacks) or "-")
    _FONT["name"] = name
    return name


# ══════════════════════════ 차트 ══════════════════════════
def line_levels(res: ScreenResult, cfg: Config = DEFAULT) -> list[dict]:
    """차트에 긋는 수평선. 채점 결과 값을 그대로 옮긴다 (재계산 없음)."""
    out: list[dict] = []
    q, f = res.liq, res.fib
    if q is not None:
        out += [
            {"kind": "band", "key": "hi", "price": q.band_hi, "label": "-16% 마진콜"},
            {"kind": "band", "key": "mid", "price": q.band_mid, "label": "-30% 청산중심"},
            {"kind": "band", "key": "lo", "price": q.band_lo, "label": "-44% 연쇄청산"},
            {"kind": "p0", "key": "p0", "price": q.cost_basis,
             "label": f"P0 평균단가({q.basis_method})"},
        ]
    if f is not None:
        for k in cfg.chart.fib_levels:
            if k in f.levels:
                out.append({"kind": "fib", "key": k, "price": f.levels[k],
                            "label": f"피보 {k:.3f}"})
    return [x for x in out if x["price"] is not None and np.isfinite(x["price"])
            and x["price"] > 0]


def _spread(ys: list[float], gap: float) -> list[float]:
    """라벨 y 를 최소 간격 gap 으로 벌린다 (아래에서 위로 한 번, 중심 보정)."""
    if not ys:
        return []
    order = sorted(range(len(ys)), key=lambda i: ys[i])
    placed = [ys[i] for i in order]
    for i in range(1, len(placed)):
        placed[i] = max(placed[i], placed[i - 1] + gap)
    # 위로만 밀면 무리가 통째로 올라간다. 평균 이동만큼 되돌린다.
    shift = (sum(placed) - sum(ys[i] for i in order)) / len(placed)
    placed = [p - shift for p in placed]
    out = [0.0] * len(ys)
    for j, i in enumerate(order):
        out[i] = placed[j]
    return out


def obv_display(df: pd.DataFrame, cfg: Config = DEFAULT):
    """표시 구간(120봉)의 OBV. (첫 봉 = 0 으로 리베이스한 시리즈, 흔적 목록).

    OBV 의 수준은 시작점에 따라 달라지는 임의의 값이라, 표시 구간 첫 봉을
    0 으로 둔다. 흔적 목록은 20일 창 밖이라 NULL 이 아닌데 표시 구간에는
    들어 있는 분할 흔적이다 — 그 날 선에 단위가 바뀌므로 표시만 한다.
    """
    return (obv_series(df["종가"], df["거래량"]),
            split_traces(df["종가"], df["거래량"], cfg.obv))


def obv_panel_note(sig: ObvSignal | None) -> str | None:
    """OBV 패널에 선 대신 문구만 쓸 경우 그 문구. 선을 그리면 None."""
    if sig is None or sig.slope is not None:
        return None
    return obv_line(sig)


def draw_obv_panel(axo, res: ScreenResult, df: pd.DataFrame,
                   cfg: Config = DEFAULT, label_x: float | None = None) -> None:
    """OBV 패널. 기록·표시 전용 — 채점과 무관하다.

    - 선: 표시 구간 첫 봉 = 0. 굵은 점선 = scans.obv_slope20 을 만든 회귀선.
    - NULL(분할 흔적) 종목: 선·눈금·격자 없이 OBV_EXCLUDED_NOTE 만.
    """
    note = obv_panel_note(res.obv)
    if note is not None:
        axo.grid(False)
        axo.set_yticks([])
        axo.text(0.5, 0.5, note, transform=axo.transAxes, ha="center",
                 va="center", fontsize=9.5, color=INK2, zorder=6)
        return

    n = len(df)
    x = np.arange(n)
    ser, traces = obv_display(df, cfg)
    axo.axhline(0, color=GRID, linewidth=1.0, zorder=1)
    axo.plot(x, ser.to_numpy(float), color=INK2, linewidth=1.3, zorder=3)
    sig = res.obv
    w = int(cfg.obv.window)
    if sig is not None and sig.slope is not None and n >= w + 1:
        k_, b_ = obv_fit(ser.iloc[-(w + 1):])
        axo.plot(x[-(w + 1):], b_ + k_ * np.arange(w + 1), color=INK,
                 linewidth=2.0, linestyle="--", zorder=4)
    # 차트 라벨은 캡션보다 한 단계 자세하다 — 기록된 기울기 값까지 쓴다.
    if sig is not None and sig.slope is not None:
        notes = [f"OBV 20일 {_obv_arrow(sig.slope)} {sig.slope:+.2f}",
                 f"다이버전스 {DIV_KR.get(sig.divergence, '-')}"]
    else:
        notes = [obv_line(sig)]
    for d, _k in traces:
        axo.axvline(int(df.index.get_loc(d)), color=INK2, linewidth=0.9,
                    linestyle=":", zorder=2)
    if traces:
        notes.append(f"{pd.Timestamp(traces[-1][0]):%m/%d} 분할 흔적(점선)")
    # 선과 겹치지 않게 우측 여백(빈 봉 자리)에 쓴다. 가격 라벨과 같은 열.
    axo.text(n + 0.8 if label_x is None else label_x, 0.5, "\n".join(notes),
             transform=axo.get_xaxis_transform(), va="center", ha="left",
             fontsize=8, color=INK2, zorder=6)
    axo.set_ylabel("OBV")
    from matplotlib.ticker import FuncFormatter
    axo.yaxis.set_major_formatter(
        FuncFormatter(lambda v, _p: f"{v / 1e4:,.0f}만" if v else "0"))
    axo.locator_params(axis="y", nbins=3)


def render_chart(res: ScreenResult, ohlcv: pd.DataFrame, path,
                 cfg: Config = DEFAULT, trade_date: str | None = None,
                 risk: dict | None = None,
                 high52: float | None = None,
                 drop30: float | None = None) -> Path:
    """최근 N봉 캔들 + MA + 청산밴드 + 피보 + P0 + 매물대(상위 3) + OBV 띠 PNG.

    risk : [E] `risk.chart_risk()` 결과. 있으면 마지막 봉 오른쪽에 20일
           예상 범위(±1σ·±2σ 원뿔)와 가정 손절선을 그린다. None 이면
           지금과 같은 그림이다(RISK_INFO OFF).
    high52 : [H] 52주 고가. 있으면 고가선 1줄(INDICATOR_LOG ON). None 이면 그대로.
    drop30 : [S] −30% 가격(drop30.price). 있으면 가로 점선 + 오른쪽 라벨. **세로축은
             이 값으로 늘리지 않는다** — 축 밖이면 선 없이 왼쪽 아래에 한 줄만 쓴다.
             None 이면 지금과 같은 그림이다(DROP30_LINE OFF). 그리다 실패하면 그 표시만 뺀다.
    """
    from matplotlib import rc_context
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.ticker import FuncFormatter

    c = cfg.chart
    if ohlcv is None or len(ohlcv) < 30:
        raise ValueError(f"시세 부족 ({0 if ohlcv is None else len(ohlcv)}봉)")
    df = ohlcv.tail(c.bars)
    n = len(df)
    x = np.arange(n)
    o = df["시가"].to_numpy(float)
    h = df["고가"].to_numpy(float)
    lo = df["저가"].to_numpy(float)
    cl = df["종가"].to_numpy(float)
    vol = df["거래량"].to_numpy(float)
    up = cl >= o
    colors = np.where(up, UP, DOWN)
    mas = moving_averages(ohlcv["종가"].astype("float64"), cfg.ma).loc[df.index]

    levels = line_levels(res, cfg)
    if risk and risk.get("sigma") is None:
        risk = None                   # σ 없음 → 원뿔 없이 지금 그림 그대로
    cone_n = int(risk["days"]) if risk else 0
    cone = None
    if risk:
        from .risk import cone_bounds
        cone = cone_bounds(risk["price"], risk["sigma"], cone_n)
    # [H] 52주 고가선 1줄 (INDICATOR_LOG ON 일 때 build_charts 가 값을 준다).
    # None 이면 지금과 같은 차트다.
    if high52 is not None and np.isfinite(high52) and high52 > 0:
        levels = levels + [{"kind": "high52", "key": "h52",
                            "price": float(high52), "label": "52주 고가"}]
    pmin, pmax = float(np.nanmin(lo)), float(np.nanmax(h))
    span = max(pmax - pmin, pmax * 0.02)
    reach_lo = pmin - max(0.5 * span, 0.10 * pmin)
    reach_hi = pmax + max(0.5 * span, 0.10 * pmax)
    shown = [lv for lv in levels if reach_lo <= lv["price"] <= reach_hi]
    hidden = [lv for lv in levels if lv not in shown]
    ymin = min([pmin] + [lv["price"] for lv in shown])
    ymax = max([pmax] + [lv["price"] for lv in shown])
    if cone is not None:
        # ±1σ 끝과 손절선은 항상 보이게. ±2σ 는 축 밖이면 잘린다.
        ymin = min(ymin, float(cone[1][0][-1]), float(risk["stop"]))
        ymax = max(ymax, float(cone[1][1][-1]))
    pad = (ymax - ymin) * 0.04
    ylim = (ymin - pad, ymax + pad)
    # [S] −30%선. 축(ylim)을 정한 **뒤에** 본다 — 이 값은 축을 늘리지 않는다.
    d30 = None
    try:
        if drop30 is not None and np.isfinite(float(drop30)) and float(drop30) > 0:
            d30 = float(drop30)
    except (TypeError, ValueError):
        log.warning("−30%%선 값 이상 %s(%r) — 그 표시만 뺍니다", res.ticker, drop30)
    d30_in = d30 is not None and ylim[0] <= d30 <= ylim[1]

    gutter = max(14, int(n * 0.17))   # 우측 라벨 자리 (빈 봉)
    font = korean_font(cfg)
    rc = {"axes.unicode_minus": False, "font.size": 9,
          "axes.edgecolor": GRID, "axes.labelcolor": INK2,
          "xtick.color": INK2, "ytick.color": INK2}
    if font:
        rc["font.family"] = font

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with rc_context(rc), warnings.catch_warnings():
        # 폰트가 없으면 글리프마다 경고가 난다. 위에서 한 번 알렸다.
        warnings.filterwarnings("ignore", message=r"Glyph .* missing")
        # 제목·범례 영역(위 1.07in)과 날짜 눈금(아래 0.49in)은 높이와 무관하게
        # 고정이고, 메인 패널이 예전(4.5in)과 같은 크기가 되도록 전체를 늘린다.
        ratios = [float(r) for r in c.panel_ratios]
        fig_h = 4.5 * sum(ratios) / ratios[0] + 1.07 + 0.49
        fig = Figure(figsize=(12, fig_h), dpi=c.dpi, facecolor=SURFACE)
        FigureCanvasAgg(fig)
        top_y = lambda inch: 1.0 - inch / fig_h   # noqa: E731 - 위에서 inch 아래
        gs = fig.add_gridspec(3, 2, height_ratios=ratios,
                              width_ratios=[6.2, 1],
                              hspace=0.04, wspace=0.015,
                              left=0.075, right=0.985, top=top_y(1.07),
                              bottom=0.49 / fig_h)
        ax = fig.add_subplot(gs[0, 0])
        axv = fig.add_subplot(gs[1, 0], sharex=ax)
        axo = fig.add_subplot(gs[2, 0], sharex=ax)
        axp = fig.add_subplot(gs[0, 1], sharey=ax)
        fig.add_subplot(gs[1:, 1]).axis("off")
        for a in (ax, axv, axo, axp):
            a.set_facecolor(SURFACE)
            for s in a.spines.values():
                s.set_color(GRID)
            a.grid(True, color=GRID, linewidth=0.6)
            a.set_axisbelow(True)

        # ── 캔들 ──
        body = np.abs(cl - o)
        body = np.maximum(body, (ylim[1] - ylim[0]) * 0.0015)   # 도지도 보이게
        ax.vlines(x, lo, h, colors=colors, linewidth=0.8, zorder=2)
        ax.bar(x, body, bottom=np.minimum(o, cl), width=0.62, color=colors,
               linewidth=0, zorder=3)

        # ── 이평선 ──
        for col, color in zip(mas.columns, MA_COLORS):
            ax.plot(x, mas[col].to_numpy(float), color=color, linewidth=1.4,
                    label=col.upper(), zorder=4)

        # ── 청산 밴드 영역 ──
        band = {lv["key"]: lv["price"] for lv in levels if lv["kind"] == "band"}
        line_end = n - 0.5 + cone_n      # 원뿔이 있으면 수평선을 그 끝까지
        if "hi" in band and "lo" in band:
            ax.fill_between([-0.5, line_end], band["lo"], band["hi"],
                            color=BAND, alpha=0.07, linewidth=0, zorder=1)

        # ── [E] 20일 예상 범위 (기록·표시 전용) ──
        if cone is not None:
            xs = (n - 1) + cone["t"]
            ax.fill_between(xs, cone[2][0], cone[2][1], color=CONE,
                            alpha=0.08, linewidth=0, zorder=1)
            ax.fill_between(xs, cone[1][0], cone[1][1], color=CONE,
                            alpha=0.16, linewidth=0, zorder=1)
            for k, ls in ((1, "-"), (2, ":")):
                for edge in cone[k]:
                    ax.plot(xs, edge, color=CONE, linewidth=0.9, ls=ls,
                            zorder=2)
                for edge, va, sign in ((cone[k][1], "bottom", "+"),
                                       (cone[k][0], "top", "-")):
                    ax.text(xs[-1] - 0.2, float(edge[-1]),
                            f"{sign}{k}σ {float(edge[-1]):,.0f}", ha="right",
                            va=va, fontsize=7, color=CONE, zorder=6,
                            clip_on=True)
            ax.hlines(risk["stop"], n - 0.5, line_end, colors=STOP,
                      linestyles="--", linewidth=1.1, zorder=5)
            ax.text(n - 0.3, risk["stop"], f"가정 손절선 {risk['stop']:,.0f}",
                    ha="left", va="top", fontsize=7, color=STOP, zorder=6)

        style = {
            "band": {"hi": ("--", 1.1), "mid": ("-", 1.7), "lo": ("--", 1.1)},
            "fib": ("dotted", 1.3),
            "p0": ("-.", 1.6),
        }
        right = n + cone_n + 0.8
        lab_ys = _spread([lv["price"] for lv in shown]
                         + ([d30] if d30_in else []) + [cl[-1]],
                         (ylim[1] - ylim[0]) * 0.036)
        for lv, ly in zip(shown, lab_ys):
            if lv["kind"] == "band":
                ls, lw = style["band"][lv["key"]]
                color = BAND
            elif lv["kind"] == "fib":
                (ls, lw), color = style["fib"], FIB
            elif lv["kind"] == "high52":
                ls, lw, color = "-", 1.2, HIGH52
            else:
                (ls, lw), color = style["p0"], INK
            ax.hlines(lv["price"], -0.5, line_end, colors=color, linestyles=ls,
                      linewidth=lw, zorder=5)
            # 라벨이 밀려났으면 선 끝에서 라벨까지 가는 짧은 연결선
            ax.plot([line_end, right - 0.3], [lv["price"], ly], color=color,
                    linewidth=0.8, zorder=5)
            ax.text(right, ly, f"{lv['label']} {lv['price']:,.0f}",
                    va="center", ha="left", fontsize=8, color=INK2, zorder=6)
        # 종가 라벨
        ax.plot([n - 1, right - 0.3], [cl[-1], lab_ys[-1]], color=INK,
                linewidth=0.8, zorder=5)
        ax.text(right, lab_ys[-1], f"종가 {cl[-1]:,.0f}", va="center", ha="left",
                fontsize=8.5, color=INK, fontweight="bold", zorder=6)

        if hidden:
            above = [lv for lv in hidden if lv["price"] > ylim[1]]
            below = [lv for lv in hidden if lv["price"] < ylim[0]]
            note = []
            if above:
                note.append("범위 위 ↑ " + " · ".join(
                    f"{lv['label']} {lv['price']:,.0f}" for lv in above))
            if below:
                note.append("범위 아래 ↓ " + " · ".join(
                    f"{lv['label']} {lv['price']:,.0f}" for lv in below))
            ax.text(0.005, 0.985, "\n".join(note), transform=ax.transAxes,
                    va="top", ha="left", fontsize=8, color=INK2, zorder=7,
                    bbox={"facecolor": SURFACE, "edgecolor": GRID,
                          "boxstyle": "round,pad=0.3", "alpha": 0.9})

        # ── [S] −30%선 (표시 전용 · 실패하면 이 표시만 빠진다) ──
        if d30 is not None:
            try:
                _draw_drop30(ax, d30, d30_in, line_end, right,
                             lab_ys[len(shown)] if d30_in else None)
            except Exception as exc:  # noqa: BLE001 - 선 하나 때문에 차트를 잃지 않는다
                log.warning("−30%%선 그리기 실패 %s — 그 표시만 뺍니다 (%s: %s)",
                            res.ticker, type(exc).__name__, exc)
                _D30["failed"].append(f"{res.ticker}: {type(exc).__name__}: {exc}"[:120])
                d30 = None

        ax.set_xlim(-1, n + cone_n + gutter)
        ax.set_ylim(*ylim)
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v:,.0f}"))
        ax.tick_params(labelbottom=False)

        # ── 거래량 ──
        axv.bar(x, vol, width=0.62, color=colors, alpha=0.6, linewidth=0)
        axv.set_ylabel("거래량")
        axv.yaxis.set_major_formatter(
            FuncFormatter(lambda v, _p: f"{v / 1e4:,.0f}만" if v else "0"))
        axv.locator_params(axis="y", nbins=3)
        axv.tick_params(labelbottom=False)

        # ── OBV 패널 (기록·표시 전용) ──
        # 거래량과 y축을 공유하지 않는 별도 패널. 한 패널에 두면 y축이
        # 둘(일 거래량 · 누적 거래량)이 되어 두 눈금이 관계있는 것처럼 읽힌다.
        draw_obv_panel(axo, res, df, cfg, label_x=right)
        ticks = sorted(set(np.linspace(0, n - 1, 7).astype(int).tolist()))
        axo.set_xticks(ticks)
        axo.set_xticklabels([df.index[i].strftime("%y/%m/%d" if k == 0 else "%m/%d")
                             for k, i in enumerate(ticks)])

        # ── 매물대 (상위 구간만) ──
        vp = volume_profile(ohlcv, max(cfg.credit.lookback, POC_MIN_LOOKBACK),
                            c.vp_bins)
        axp.tick_params(labelleft=False, labelbottom=False, length=0)
        axp.set_title(f"매물대 상위 {c.vp_top}", fontsize=9, color=INK2)
        if vp is not None:
            edges, agg = vp
            share = agg / agg.sum() * 100.0
            top = np.argsort(agg)[::-1][:c.vp_top]
            centers = (edges[:-1] + edges[1:]) / 2.0
            width = float(edges[1] - edges[0])
            axp.barh(centers[top], share[top], height=width * 0.9, color=VP,
                     linewidth=0)
            # 상위 구간끼리 붙어 있으면 라벨이 겹친다. 막대는 제자리, 라벨만 벌린다.
            ys = _spread([float(centers[k]) for k in top],
                         (ylim[1] - ylim[0]) * 0.04)
            for rank_i, (k, ly) in enumerate(zip(top, ys)):
                tag = " POC" if rank_i == 0 else ""
                axp.text(share[k], ly, f" {share[k]:.1f}%{tag}",
                         va="center", ha="left", fontsize=8, color=INK)
            axp.set_xlim(0, float(share[top].max()) * 1.9)
        else:
            axp.text(0.5, 0.5, "계산 불가", transform=axp.transAxes,
                     ha="center", fontsize=8, color=INK2)

        # ── 제목 · 범례 ──
        fig.text(0.075, top_y(0.31),
                 f"{res.name}({res.ticker})   {res.grade} 등급   "
                 f"매집 {res.value_score:.2f} · 추세 {res.trend_score:.2f}",
                 fontsize=14, fontweight="bold", color=INK, ha="left")
        sub = [f"기준일 {trade_date or df.index[-1].strftime('%Y-%m-%d')}",
               f"종가 {res.price:,.0f}원", f"트랙 {TRACK_KR.get(res.track, res.track)}",
               f"최근 {n}봉"]
        if res.fib is not None:
            sub.append(f"피보 진행률 {res.fib.ratio:.3f}")
        if res.liq is not None and np.isfinite(res.liq.band_pos):
            sub.append(f"밴드 위치 {res.liq.band_pos * 100:.0f}%")
        if risk:
            sub.append(f"σ {risk['sigma'] * 100:.1f}%/일 (EWMA λ{risk['lam']:g})")
        fig.text(0.075, top_y(0.58), " · ".join(sub), fontsize=9.5, color=INK2, ha="left")

        from matplotlib.lines import Line2D
        handles = [Line2D([], [], color=cc, lw=1.4, label=f"MA{m}")
                   for cc, m in zip(MA_COLORS, (cfg.ma.short, cfg.ma.mid, cfg.ma.long))]
        handles += [Line2D([], [], color=BAND, lw=1.4, ls="--", label="청산밴드 -16/-30/-44%"),
                    Line2D([], [], color=FIB, lw=1.3, ls="dotted", label="피보 되돌림"),
                    Line2D([], [], color=INK, lw=1.4, ls="-.", label="P0 신용 평균단가(추정)")]
        if risk:
            from matplotlib.patches import Patch
            handles.append(Patch(facecolor=CONE, alpha=0.3, edgecolor=CONE,
                                 label=f"{cone_n}일 예상 범위 ±1σ·±2σ"))
        if any(lv["kind"] == "high52" for lv in levels):
            handles.append(Line2D([], [], color=HIGH52, lw=1.2, ls="-",
                                  label="52주 고가"))
        fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.07, top_y(0.68)),
                   ncol=max(6, len(handles)), frameon=False, fontsize=8.5, handlelength=2.2,
                   columnspacing=1.4, labelcolor=INK2)
        if d30 is not None:
            # 범례 줄이 이미 차 있어(원뿔·52주 고가까지 8칸) 설명 한 줄은 따로 둔다 —
            # 부제 줄 오른쪽 끝. 기존 범례의 자리·칸 수는 그대로다.
            try:
                from . import drop30 as D30
                fig.legend(handles=[Line2D([], [], color=DROP30, lw=1.2, ls=DROP30_DASH,
                                           label=D30.legend_note())],
                           loc="upper right", bbox_to_anchor=(0.99, top_y(0.36)),
                           frameon=False, fontsize=8.5, handlelength=2.6, labelcolor=INK2)
            except Exception as exc:  # noqa: BLE001
                log.warning("−30%%선 범례 실패 %s — 범례 줄만 뺍니다 (%s)", res.ticker, exc)

        fig.savefig(path, facecolor=SURFACE)
    return path


def _draw_drop30(ax, price: float, in_range: bool, line_end: float,
                 right: float, label_y: float | None) -> None:
    """[S] −30%선. 축 안이면 가로 점선 + 오른쪽 라벨, 밖이면 왼쪽 아래 한 줄(선 없음).

    축은 호출 전에 정해져 있다 — 여기서 늘리지 않는다. 문구를 먼저 만들고 그린다
    (문구에서 실패하면 그림에 아무것도 남지 않는다).
    """
    from . import drop30 as D30
    if not in_range:
        text = D30.below_label(price)
        ax.text(0.005, 0.015, text, transform=ax.transAxes, va="bottom",
                ha="left", fontsize=8, color=INK2, zorder=7,
                bbox={"facecolor": SURFACE, "edgecolor": GRID,
                      "boxstyle": "round,pad=0.3", "alpha": 0.9})
        return
    text = D30.chart_label(price)
    ax.hlines(price, -0.5, line_end, colors=DROP30, linestyles=[DROP30_DASH],
              linewidth=1.2, zorder=5)
    ax.plot([line_end, right - 0.3], [price, label_y], color=DROP30,
            linewidth=0.8, zorder=5)
    ax.text(right, label_y, text, va="center", ha="left", fontsize=8,
            color=INK2, zorder=6)


# ══════════════════════════ 캡션 ══════════════════════════
def _e(s) -> str:
    return html.escape(str(s), quote=False)


def active_flags(flags: dict | None) -> list[str]:
    """켜져 있는 하드 배제 플래그 이름."""
    flags = flags or {}
    return [key for key, _label in HARD_EXCLUSION_FLAGS if flags.get(key)]


def _obv_arrow(slope: float) -> str:
    return "▲" if slope > 0 else ("▼" if slope < 0 else "―")


def obv_line(sig: ObvSignal | None) -> str:
    """앨범 캡션의 OBV 한 줄. 기록 전용이라 판정 문구 없이 방향·다이버전스만.

      OBV 20일 ▲ · 다이버전스 강세
      OBV 계산 제외(수정주가 구간)        분할 흔적(split · price_gap) NULL
    """
    if sig is None:
        return "OBV - (미계산)"
    if sig.slope is None:
        if sig.null_reason in ("split", "price_gap"):
            return OBV_EXCLUDED_NOTE
        return f"OBV - ({OBV_NULL_KR.get(sig.null_reason, sig.null_reason)})"
    return (f"OBV 20일 {_obv_arrow(sig.slope)} · "
            f"다이버전스 {DIV_KR.get(sig.divergence, '-')}")


def chart_caption(res: ScreenResult, rank: int | None = None,
                  flags: dict | None = None, exclusion: str | None = None,
                  recorded: tuple[float, float] | None = None,
                  trade_date: str | None = None, cfg: Config = DEFAULT,
                  limit: int = TELEGRAM_CAPTION_MAX,
                  risk: dict | None = None) -> str:
    """사진 1장의 캡션: 등급 · 점수 · 밴드 위치 · 피보 위치 · OBV.

    앨범에서 사진을 넘길 때마다 보이는 글이라 5줄로 줄였다. OBV 는 기록
    전용이라 맨 끝에 둔다 — 캡션이 상한을 넘으면 뒷줄부터 버려지므로
    가장 먼저 빠진다. 세부 구성요소
    (LPS 항목별 점수·P0·추세)는 차트 제목과 선이 대신한다. 배제 플래그와
    '기록과 다른 재계산'은 있을 때만 경고로 붙인다 — 없을 때 '없음'을 매
    장마다 쓰면 10장이 같은 줄로 채워진다.
    """
    head = f"{rank}. " if rank is not None else ""
    lines = [
        f"📈 <b>{head}{stock_label(res.name, res.ticker)}</b> [{res.grade}] {res.mark}".rstrip(),
        f"매집 {res.value_score:.2f} · 추세 {res.trend_score:.2f} · "
        f"{TRACK_KR.get(res.track, res.track)} · 종가 {res.price:,.0f}원"
        + (f" ({trade_date})" if trade_date else ""),
    ]

    # 경고는 앞에 둔다. 캡션이 잘려도 남아야 한다.
    on = active_flags(flags)
    if exclusion and exclusion not in on:
        on.append(exclusion)
    if on:
        lines.append("⚠️ 배제 플래그: " + ", ".join(_e(x) for x in on))
    if recorded is not None:
        rv, rt = recorded
        if abs(rv - res.value_score) > 0.005 or abs(rt - res.trend_score) > 0.005:
            lines.append(f"※ 기록 점수 매집 {rv:.2f} · 추세 {rt:.2f} — 재계산과 다름")

    q = res.liq
    if q is not None and np.isfinite(q.band_pos) and q.band_mid > 0:
        gap = (res.price / q.band_mid - 1.0) * 100.0
        lines.append(f"밴드 위치 {q.band_pos * 100:.0f}% {bar(q.band_pos)} · "
                     f"청산중심 {q.band_mid:,.0f} ({gap:+.1f}%)")
    else:
        lines.append("밴드 위치 - (평균단가 추정 불가)")

    f = res.fib
    if f is not None:
        tgt = cfg.fib.target
        lines.append(
            f"피보 진행률 {f.ratio:.3f} · 구간 {_e(f.zone)} · {tgt:.3f} "
            f"{'이하✅' if f.below_target else '미도달'}"
            + (" · ⚠️ 파동 붕괴" if f.wave_broken else ""))
    else:
        lines.append("피보 - (데이터 부족)")

    # [E] 20일 내 손절선 도달 확률 (RISK_INFO ON 일 때만 risk 가 온다).
    # OBV 앞에 둔다 — 캡션이 넘치면 뒷줄(OBV)부터 빠진다.
    if risk:
        from .risk import caption_line
        rl = caption_line(risk)
        if rl:
            lines.append(rl)

    lines.append(obv_line(res.obv))

    text, _mode = fit_caption("\n".join(lines), limit)
    return text


def album_items(outs: list, cfg: Config = DEFAULT,
                limit: int = TELEGRAM_CAPTION_MAX,
                header: str | None = None) -> list[tuple[Path, str]]:
    """생성된 차트 -> 앨범 항목 [(경로, 캡션)]. 순위 순.

    첫 사진 캡션 맨 끝에 면책 문구를 붙인다. 본문을 (상한 - 문구 길이)로
    먼저 줄이고 붙이므로, 합쳐도 1,024자를 넘지 않고 문구는 잘리지 않는다.
    header 가 있으면 첫 사진 캡션 맨 위에 한 줄 붙인다(관심종목 앨범).
    줄이기는 뒷줄부터라 header 는 남는다.
    """
    ready = sorted((o for o in outs if o.path is not None), key=lambda o: o.rank)
    items = [(o.path, o.caption) for o in ready]
    if items and header:
        items[0] = (items[0][0], f"{header}\n{items[0][1]}")
    if items and cfg.chart.disclaimer:
        tail = f"\n\n<i>{_e(cfg.chart.disclaimer)}</i>"
        body, _m = fit_caption(items[0][1], limit - caption_units(tail))
        items[0] = (items[0][0], body + tail)
    return items


# ══════════════════════════ 파일 ══════════════════════════
def chart_path(trade_date, rank: int, ticker: str, cfg: Config = DEFAULT,
               root=None, prefix: str = "") -> Path:
    """data/charts/YYYYMMDD/[접두사]NN_티커.png — 폴더 날짜는 기준 거래일.

    관심종목 앨범은 접두사 W 를 쓴다(W01_…). 같은 날짜 폴더에 추천 차트
    (01_…)가 있어도 덮어쓰지 않고, 날짜 폴더 정리는 그대로 같이 된다.
    """
    ymd = pd.Timestamp(str(trade_date)).strftime("%Y%m%d")
    return (Path(root or cfg.chart.out_dir) / ymd
            / f"{prefix}{int(rank):02d}_{ticker}.png")


_YMD = re.compile(r"^\d{8}$")


def prune_chart_dirs(cfg: Config = DEFAULT, root=None,
                     today: date | None = None) -> list[str]:
    """이름이 YYYYMMDD 인 폴더 중 keep_days 보다 오래된 것을 지운다.

    이름이 날짜가 아닌 것은 건드리지 않는다 — 사람이 따로 둔 파일일 수 있다.
    정리 실패는 경고만 남긴다. 디스크 정리 때문에 발송이 멈추면 안 된다.
    """
    base = Path(root or cfg.chart.out_dir)
    if not base.is_dir():
        return []
    today = today or now_kst().date()
    cutoff = today - timedelta(days=int(cfg.chart.keep_days))
    removed = []
    for child in sorted(base.iterdir()):
        if not child.is_dir() or not _YMD.match(child.name):
            continue
        try:
            d = datetime.strptime(child.name, "%Y%m%d").date()
        except ValueError:
            continue
        if d < cutoff:
            try:
                shutil.rmtree(child)
                removed.append(child.name)
            except OSError as exc:
                log.warning("차트 폴더 정리 실패 %s: %s", child, exc)
    if removed:
        log.info("차트 폴더 정리 %d개 (%s 이전): %s", len(removed),
                 cutoff, ", ".join(removed))
    return removed


# [S] −30%선 집계 — 직전 build_charts 한 번. 전 종목이 실패했을 때만 알림이 된다.
_D30: dict = {"asked": 0, "failed": []}


def _drop30_or_none(price, ticker: str) -> int | None:
    """[S] 차트 −30%선 값. DROP30_LINE OFF·계산 실패면 None (그 종목의 표시만 빠진다).
    모듈을 못 읽는 경우까지 여기서 삼킨다 — 표시 기능이 통째로 죽어도 차트는 나온다."""
    from . import config as _C
    if not getattr(_C, "DROP30_LINE", False):
        return None
    _D30["asked"] += 1
    try:
        from . import drop30 as D30
        return D30.price(price)
    except Exception as exc:  # noqa: BLE001 - 선 하나 때문에 차트를 잃지 않는다
        _D30["failed"].append(f"{ticker}: {type(exc).__name__}: {exc}"[:120])
        log.warning("−30%%선 계산 실패 %s — 선 없이 그립니다 (%s: %s)", ticker,
                    type(exc).__name__, exc)
        return None


def drop30_report() -> list[str]:
    """직전 build_charts 에서 −30%선이 **전 종목** 실패했으면 관리자 알림용 한 줄, 아니면 []."""
    n, bad = int(_D30["asked"]), list(_D30["failed"])
    if n and len(bad) >= n:
        return [f"−30%선(차트): 전 종목 실패 {len(bad)}종목 · {bad[0]}"[:160]]
    return []


def _high52_or_none(store, ticker: str, trade_date: str) -> float | None:
    """[H] 차트 52주 고가선 값. INDICATOR_LOG OFF·계산 불가·실패면 None."""
    try:
        from .indicator_log import high52_level
        return high52_level(store, ticker, trade_date)
    except Exception as exc:  # noqa: BLE001 - 선 하나 때문에 차트를 잃지 않는다
        log.warning("52주 고가선 계산 실패 %s — 선 없이 그립니다 (%s)", ticker, exc)
        return None


def build_charts(store, jobs: list[ChartJob], trade_date: str,
                 cfg: Config = DEFAULT, root=None,
                 prefix: str = "") -> list[ChartOut]:
    """jobs 마다 PNG + 캡션. 한 종목의 실패는 그 종목의 ChartOut.error 로만 남는다."""
    from .daily import exclusion_of, scan_context, screen_ticker

    out: list[ChartOut] = []
    ctx = None
    _D30["asked"], _D30["failed"] = 0, []
    for job in jobs:
        try:
            if ctx is None:
                ctx = scan_context(store, quiet=True)
            res, ohlcv = screen_ticker(store, job.ticker, job.name, ctx, cfg,
                                       until=trade_date, apply_exclusion=False)
            if res is None:
                raise ValueError(f"시세 부족 ({0 if ohlcv is None else len(ohlcv)}봉)")
            if job.result is not None and not job.result.excluded:
                res = job.result          # 방금 채점한 그 객체를 그린다
            # [E] RISK_INFO OFF 면 None → 지금과 같은 그림·캡션
            from .risk import chart_risk
            risk = chart_risk(store, trade_date, job.ticker, res.price, cfg)
            # [S] DROP30_LINE OFF·계산 실패면 None → 지금과 같은 그림
            path = render_chart(res, ohlcv,
                                chart_path(trade_date, job.rank, job.ticker, cfg,
                                           root, prefix),
                                cfg, trade_date=trade_date, risk=risk,
                                high52=_high52_or_none(store, job.ticker,
                                                       trade_date),
                                drop30=_drop30_or_none(res.price, job.ticker))
            cap = chart_caption(res, rank=job.rank,
                                flags=ctx["flags"].get(job.ticker),
                                exclusion=exclusion_of(job.ticker, ohlcv, ctx),
                                recorded=job.recorded, trade_date=trade_date,
                                cfg=cfg, risk=risk)
            out.append(ChartOut(job.rank, job.ticker, job.name, path, cap))
            log.info("차트 생성 %d. %s(%s) -> %s", job.rank, job.name,
                     job.ticker, path)
        except Exception as exc:  # noqa: BLE001 - 종목 단위 격리
            msg = f"{type(exc).__name__}: {exc}"
            log.warning("차트 실패 %d. %s(%s) — 건너뜀: %s", job.rank, job.name,
                        job.ticker, msg)
            out.append(ChartOut(job.rank, job.ticker, job.name, None, error=msg))
    return out
