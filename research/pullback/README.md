# 평균선 눌림목 — 조사 (2026-11-20 · 조건·판정 고정 · 1회 측정)

**연구 전용입니다.** 운영 코드(점수·추천·발송)는 이 폴더를 부르지 않습니다.
데이터·기간·판정용 범위·편입·비용·부트스트랩은 `research/rebound/rebound.py` 와 같습니다
(그 파일의 `prepare` 를 그대로 씁니다).

`pullback.py` — 정의(닿음 · 지킴 · 닿음 묶음 · 잘 지키는 종목 · 사건 P · 대조 Q)와 판정은
파일 머리말에 고정해 두었습니다.

```
venv/bin/python -B research/pullback/pullback.py --selftest   # 구현 검사 · 정의 그대로 계산과 대조 · 가짜 데이터 예행
venv/bin/python -B research/pullback/pullback.py              # 측정
```

결과: `data/research/pullback/` (a · q · years · d · e · verdict .csv, summary.json),
실행 출력 전문 `data/research/pullback/run.txt`.

판정: 12칸 중 통과 0칸 — "유효" 0/6, "이력이 의미 있음" 0/6. **결과를 보고 조건을 바꾸지 않는다.**
