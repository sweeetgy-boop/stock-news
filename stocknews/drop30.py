# -*- coding: utf-8 -*-
"""[S] −30%선 (DROP30_LINE · 2026-11-30 지시). 표시 전용.

기준일 종가에서 DROP30_PCT(30%) 내린 가격을 호가 단위에 맞춰 **내림**한 값 하나.
차트 앨범(가로 점선 또는 왼쪽 아래 한 줄)과 추천 메시지 【최종 추천 · 차트 첨부】 의
종목 첫 줄 끝, 【점수】 의 종목 이름 뒤에 붙는다. 매일 그날 종가로 다시 계산하고 저장하지
않는다. 기준일 종가가 없는 종목(거래정지 등)은 표시하지 않는다. 점수·추천 선정·차트 선정·recos 기록에 닿지 않는다 — 종가를
읽어 숫자 하나를 만들 뿐이다. 청산 밴드의 "-30% 청산중심"(P0 × 0.70)과는 다른 값이다.

  −30% 가격 = floor_호가(기준일 종가 × (1 − DROP30_PCT))
  호가 단위 = config.KRX_TICK_TABLE (내린 뒤 가격이 속한 구간의 단위)

곱셈은 십진수로 한다. 이진 부동소수로 곱하면 호가 경계에 딱 걸리는 값
(예: 100,000 × 0.7)이 한 호가 아래로 내려갈 수 있다.

플래그 OFF(기본)면 어떤 함수도 불리지 않는다 — 차트·메시지가 그대로다.
한 종목에서 실패하면 그 종목의 표시만 빠진다. 전 종목이 실패하면(설정 오류 등) 표시만
통째로 빠지고 관리자 채팅에 한 줄이 간다 — 스캔·recos·브리핑·차트 발송은 그대로다.
"""
from __future__ import annotations

import logging
from decimal import Decimal

from . import config as C

log = logging.getLogger(__name__)

__all__ = ["on", "ratio", "tick_size", "price", "price_map", "pct_label",
           "chart_label", "below_label", "msg_suffix", "score_suffix", "legend_note"]

MINUS = "−"


def on() -> bool:
    return bool(getattr(C, "DROP30_LINE", False))


def ratio() -> Decimal:
    """내리는 비율(0 < r < 1). 범위를 벗어난 설정은 ValueError."""
    r = Decimal(str(C.DROP30_PCT))
    if not r.is_finite() or not (0 < r < 1):
        raise ValueError(f"DROP30_PCT 는 0 과 1 사이여야 합니다: {C.DROP30_PCT!r}")
    return r


def tick_size(price) -> int:
    """그 가격이 속한 구간의 호가 단위(원)."""
    p = Decimal(str(price))
    for upper, tick in C.KRX_TICK_TABLE:
        if upper is None or p < upper:
            return int(tick)
    raise ValueError("KRX_TICK_TABLE 의 마지막 구간은 상한이 None 이어야 합니다")


def price(close, r=None) -> int:
    """종가 → −30% 가격(원 · 호가 단위 내림). 종가가 양의 유한값이 아니면 ValueError."""
    c = Decimal(str(close))
    if not c.is_finite() or c <= 0:
        raise ValueError(f"종가가 양수가 아닙니다: {close!r}")
    raw = c * (Decimal(1) - (ratio() if r is None else Decimal(str(r))))
    tick = tick_size(raw)
    out = int(raw // tick) * tick
    if out <= 0:
        raise ValueError(f"−30% 가격이 0 이하입니다 (종가 {close!r})")
    return out


def price_map(closes: dict) -> dict[str, int]:
    """{종목: 기준일 종가} → {종목: −30% 가격}. 종목 단위로 격리한다.

    한 종목이 실패하면 그 종목만 결과에서 빠진다(경고 한 줄). 설정(DROP30_PCT)이 잘못됐거나
    **요청한 전 종목이 실패**하면 예외를 올린다 — 호출부가 '표시 기능 전체 실패'로 잡아
    관리자에게 알린다. 종가가 없는 종목은 애초에 넣지 않는다(표시 생략 · 오류 아님).
    """
    r = ratio()
    out: dict[str, int] = {}
    bad: list[str] = []
    for t, c in (closes or {}).items():
        try:
            out[str(t)] = price(c, r)
        except Exception as exc:  # noqa: BLE001 - 표시 하나 때문에 메시지를 잃지 않는다
            bad.append(f"{t}: {type(exc).__name__}: {exc}")
            log.warning("−30%%선 계산 실패 %s — 그 종목의 표시만 뺍니다 (%s: %s)", t,
                        type(exc).__name__, exc)
    if bad and not out:
        raise RuntimeError(f"전 종목 계산 실패 {len(bad)}종목 · {bad[0]}"[:140])
    return out


def pct_label(ascii_minus: bool = False) -> str:
    """"−30%" (설정 비율을 따른다). 차트는 ascii_minus=True — 한글 폰트에 U+2212 글리프가
    없는 호스트(macOS Apple SD Gothic Neo)에서 □ 로 깨진다. 차트의 다른 라벨("-30% 청산중심")도
    ASCII 빼기를 쓴다. 메시지는 다른 줄과 같이 U+2212 다."""
    return f"{'-' if ascii_minus else MINUS}{float(ratio() * 100):g}%"


def chart_label(p) -> str:
    """차트 오른쪽 끝 라벨: "-30% 50,600원"."""
    return f"{pct_label(True)} {int(p):,}원"


def below_label(p) -> str:
    """세로축 범위 밖일 때 차트 왼쪽 아래 한 줄: "-30% 50,600원 ↓"."""
    return f"{chart_label(p)} ↓"


def msg_suffix(p) -> str:
    """메시지 종목 첫 줄 끝: " · −30%선 50,600원"."""
    return f" · {pct_label()}선 {int(p):,}원"


def score_suffix(p) -> str:
    """【점수】 종목 이름 뒤: " −30%선 50,600" (원 없음)."""
    return f" {pct_label()}선 {int(p):,}"


def legend_note() -> str:
    """차트 범례 한 줄."""
    return f"{pct_label(True)}선 = 현재가에서 {float(ratio() * 100):g}% 내린 가격(참고용)"
