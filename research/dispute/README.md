# 경영권 분쟁 공시 — 조사 A2 (2026-11-20 · 조건·판정 고정 · 1회 측정)

**연구 전용입니다.** 운영 코드·운영 DB 와 무관합니다.

| 파일 | 하는 일 |
|---|---|
| `dart.py` | Open DART 호출 도우미. 키는 운영 `.env` 를 읽기만 해서 프로세스 환경변수에만 올린다(값·주소를 남기지 않음). 0.35초 간격 · 호출 수 누적(상한 8,000) |
| `fetch.py` | KIND 상세검색(접수 시각 있음)과 DART 목록(D003·D004 전체, D001 건수, I001 두 달 대조용)을 받아 `data/research/dispute/raw_*.csv` 로 저장 |
| `dispute.py` | 유형 분류 → 사건일 → 종목별 첫 공시(120거래일) → 편입 후 5·20·60거래일 측정. 정의·판정은 머리말에 고정 |

```
venv/bin/python -B research/dispute/fetch.py                 # 이미 받은 묶음은 건너뜀
venv/bin/python -B research/dispute/dispute.py --selftest
venv/bin/python -B research/dispute/dispute.py
```

결과: `data/research/dispute/` — `types.md`(받을 수 있는 유형·식별 조건·연도별 건수),
`filings.csv`(후보 공시 2,496건), `events.csv`(첫 공시 807건), `stats.csv` · `heads.csv` ·
`verdict.csv` · `summary.json`, 실행 출력 전문 `run.txt`.

판정(판정용 범위 · 20거래일): 4칸 중 유효 0칸 — 전체·소송·위임장 미통과, 공개매수 표본 부족(57건).
**결과를 보고 조건을 바꾸지 않는다.**
