# 고점 대비 거리 — 조사 A1 (2026-11-20 · 조건·판정 고정 · 1회 측정)

**연구 전용입니다.** 운영 코드는 이 폴더를 부르지 않습니다. 데이터·기간·판정용 범위·편입·
비용·부트스트랩·눌림목 사건 P 는 `research/pullback/pullback.py` 와 같습니다.

`highdist.py` — 종가가 직전 250봉(당일 제외) 고가 최고값보다 얼마나 낮은지로 네 구간
(① 0~15% · ② 15~30% · ③ 30~50% · ④ 50% 초과)을 나눠, 전 종목과 P 를 구간별로 봅니다.
구간 경계·차이 X(①인 P − ①이 아닌 P)·Y(①인 P − 같은 날 ① 구간의 P 아닌 종목)·판정은
파일 머리말에 고정해 두었습니다.

```
venv/bin/python -B research/highdist/highdist.py --selftest
venv/bin/python -B research/highdist/highdist.py
```

결과: `data/research/highdist/` (all · p · x · y · years · verdict .csv, summary.json),
실행 출력 전문 `data/research/highdist/run.txt`.

판정("15% 기준이 의미 있음"): 6칸 중 통과 2칸(20일선·60일, 40일선·60일).
**결과를 보고 조건을 바꾸지 않는다.**
