# 반등 종목 찾기 — 조사 (2026-11-20 · 조건·판정 고정 · 1회 측정)

**연구 전용입니다.** 운영 코드(점수·추천·발송)는 이 폴더를 부르지 않습니다.
가격은 `data/research/prices_adj.db`(지지 구간 조사 때 받은 수정주가)를 그대로 씁니다.

`rebound.py` — 조건·해석·판정은 파일 머리말에 고정해 두었습니다.

- [1] 매일 범위 안 종목을 직전 60거래일 수익률 10분위로 나눠 분위별 이후 20·60거래일 성적,
  1분위(낙폭 종목) − 같은 날 전 종목 차이.
- [2] 낙폭 종목 안에서 조건 4가지(A 반등 시작 · B 거래량 · C 덜 과열 · D 매집 점수 가격 항목)의
  만족 − 같은 날 불만족 차이. 국면별 · 연도별.
- [3] 손절 없음 / 편입가 −10% / 편입가 − 2×ATR14 (장중 손절 · 종가 손절).

```
venv/bin/python -B research/rebound/rebound.py --selftest   # 구현 검사 · 가짜 데이터 예행 · 운영 식 대조
venv/bin/python -B research/rebound/rebound.py              # 측정
```

결과: `data/research/rebound/` (t1 · t1d · t2 · t2y · t3 · verdict .csv, summary.json),
실행 출력 전문 `data/research/rebound/run.txt`.

판정(판정용 범위): 10칸 중 통과 2칸 — 기본 효과 0/2, 조건 2/8(A·20일, C·60일).
**결과를 보고 조건을 바꾸지 않는다.**
