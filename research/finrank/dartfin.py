# -*- coding: utf-8 -*-
"""[연구 전용] B2 재무 순위 조사용 Open DART 호출 도우미.

키는 운영 .env 를 **읽기만** 해서 이 프로세스의 환경변수에만 올린다(research/dispute/dart.py 의
load_key 와 같은 방식). 값은 출력·기록·저장하지 않는다(요청 주소도 찍지 않는다).
호출 수는 data/research/finrank/dart_calls.txt 에 누적하고 5,000 에서 멈춘다. 간격 0.35초 이상,
timeout 필수. status 020(한도 초과)이면 STOP_020 표식을 남기고 그 뒤 모든 호출을 거부한다.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "data" / "research" / "finrank"
CALLS = OUT / "dart_calls.txt"
STOPFLAG = OUT / "STOP_020"
ENV_SRC = Path.home() / "stock-news-prod" / ".env"
LIMIT = 5000
PAUSE = 0.36
BASE = "https://opendart.fss.or.kr/api/"
UA = {"User-Agent": "Mozilla/5.0"}
_last = [0.0]


class Stop(RuntimeError):
    pass


def load_key() -> bool:
    if os.getenv("DART_API_KEY"):
        return True
    from stocknews.env import parse_env_text
    vals = parse_env_text(ENV_SRC.read_bytes().decode("utf-8", "replace"))
    k = (vals.get("DART_API_KEY") or "").strip()
    if k:
        os.environ["DART_API_KEY"] = k
    return bool(k)


def calls() -> int:
    try:
        return int(CALLS.read_text().strip() or 0)
    except (OSError, ValueError):
        return 0


def _get(path: str, params: dict):
    """요청 1회(재시도 포함). 호출 수를 센다. 예외 문구에 주소를 남기지 않는다."""
    if STOPFLAG.exists():
        raise Stop("STOP_020 표식 있음 — 호출 거부")
    n = calls()
    if n >= LIMIT:
        raise Stop(f"호출 상한 {LIMIT} 도달")
    key = os.environ["DART_API_KEY"]
    err = None
    for attempt in range(3):
        wait = PAUSE - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        try:
            n = calls() + 1
            CALLS.write_text(str(n))
            res = requests.get(BASE + path, params={**params, "crtfc_key": key},
                               timeout=(5, 30), headers=UA)
            _last[0] = time.time()
            return res
        except requests.RequestException as exc:      # 주소(키 포함)는 남기지 않는다
            _last[0] = time.time()
            err = type(exc).__name__
            time.sleep(2.0 * (attempt + 1))
    raise Stop(f"요청 실패 {err}")


def dart_api(path: str, **params) -> dict:
    """JSON API 1회. status 000/013(자료 없음)만 정상으로 돌려준다. 020 은 표식을 남기고 Stop."""
    res = _get(path, params)
    try:
        data = res.json()
    except ValueError:
        raise Stop(f"JSON 아님 (HTTP {res.status_code})")
    st = data.get("status")
    if st == "020":
        STOPFLAG.write_text(time.strftime("%Y-%m-%d %H:%M:%S") + " status 020\n")
        raise Stop("DART 응답 020(한도 초과) — 전부 멈춤")
    if st not in ("000", "013"):
        raise Stop(f"DART 응답 {st}: {data.get('message')}")
    return data


def dart_binary(path: str, **params) -> bytes:
    """zip 응답(corpCode.xml). 오류면 본문이 JSON/XML 이라 zip 서명으로 가른다."""
    res = _get(path, params)
    body = res.content
    if body[:2] != b"PK":
        if b"020" in body[:200]:
            STOPFLAG.write_text(time.strftime("%Y-%m-%d %H:%M:%S") + " status 020\n")
            raise Stop("DART 응답 020(한도 초과) — 전부 멈춤")
        raise Stop("zip 아님")
    return body
