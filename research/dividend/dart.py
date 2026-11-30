# -*- coding: utf-8 -*-
"""[연구 전용] B3 고배당 조사용 Open DART 호출 도우미 (research/dispute/dart.py 와 같은 방식).

키는 운영 .env 를 **읽기만** 해서 이 프로세스의 환경변수에만 올린다. 값은 출력·기록·저장하지
않는다(요청 주소도 찍지 않는다). timeout, 0.35초 간격. 호출 수는
data/research/dividend/dart_calls.txt 에 누적한다(상한 8,000). status 020(한도 초과)이면
STOP 파일을 남기고 그 뒤 모든 호출을 거부한다.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "data" / "research" / "dividend"
CALLS = OUT / "dart_calls.txt"
STOPF = OUT / "DART_STOP"
ENV_SRC = Path.home() / "stock-news-prod" / ".env"
LIMIT = 8000
PAUSE = 0.36
BASE = "https://opendart.fss.or.kr/api/"
UA = {"User-Agent": "Mozilla/5.0"}
_last = [0.0]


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


class Stop(RuntimeError):
    pass


def _gate() -> int:
    if STOPF.exists():
        raise Stop("STOP 파일 있음(한도 초과 응답을 받았음)")
    n = calls()
    if n >= LIMIT:
        raise Stop(f"호출 상한 {LIMIT} 도달")
    wait = PAUSE - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    return n


def dart_api(path: str, **params) -> dict:
    """JSON API 1회. status 000/013(자료 없음)만 정상으로 돌려준다. 그 밖은 Stop."""
    n = _gate()
    key = os.environ["DART_API_KEY"]
    err = None
    for attempt in range(3):
        try:
            res = requests.get(BASE + path, params={**params, "crtfc_key": key},
                               headers=UA, timeout=(5, 25))
            _last[0] = time.time()
            n += 1
            CALLS.write_text(str(n))
            data = res.json()
            break
        except (requests.RequestException, ValueError) as exc:      # 주소(키 포함)는 남기지 않는다
            err = type(exc).__name__
            time.sleep(2.0 * (attempt + 1))
            if n >= LIMIT:
                raise Stop(f"호출 상한 {LIMIT} 도달")
    else:
        raise Stop(f"요청 실패 {err}")
    st = data.get("status")
    if st == "020":
        STOPF.write_text("020")
        raise Stop("DART 응답 020(한도 초과) — 전부 멈춤")
    if st not in ("000", "013"):
        raise Stop(f"DART 응답 {st}: {data.get('message')}")
    return data


def dart_binary(path: str, **params) -> bytes:
    """zip 응답(corpCode.xml) 1회."""
    n = _gate()
    key = os.environ["DART_API_KEY"]
    try:
        res = requests.get(BASE + path, params={**params, "crtfc_key": key},
                           headers=UA, timeout=(5, 60))
    except requests.RequestException as exc:
        raise Stop(f"요청 실패 {type(exc).__name__}")
    _last[0] = time.time()
    CALLS.write_text(str(n + 1))
    if res.content[:2] != b"PK":
        if b"020" in res.content[:200]:
            STOPF.write_text("020")
        raise Stop("zip 아님")
    return res.content
