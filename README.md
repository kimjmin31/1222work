# 휴가 신청 처리 자동화

휴가 신청을 받아 관리자 승인을 거친 뒤 Google Calendar 등록, Airtable 연차 차감, Slack 알림을 처리합니다.

**지금은 기본 틀입니다.** 가짜 도구로 신청, 승인, 거절이 돌아갑니다. 실제 서비스 연동과 LLM 호출은 없습니다.

## 실행

Python 3.11 이상이 필요합니다. Windows PowerShell 기준입니다.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m leave.demo
.venv\Scripts\python -m leave.demo --reject
.venv\Scripts\python -m pytest
```

## 나눠서 할 일

코드에서 `TODO(A)`, `TODO(B)`, `TODO(C)`를 검색하면 바꿀 위치가 나옵니다.

| 담당 | 할 일 | 위치 |
|---|---|---|
| A | LLM 추출, 연차 계산 규칙 | `src/leave/extract.py` |
| A | 승인 API, 승인자 권한 확인, 동시 승인 차단 | `src/leave/service.py`의 `decide` |
| B | 캘린더, Airtable, Slack 연동과 취소·복원 | `src/leave/tools/`에 새 파일. 형식은 `base.py` |
| B | 신청 웹훅과 서명 검증 | 새 파일에서 `submit` 호출 |
| C | 같은 신청 재수신 차단 | `src/leave/service.py`의 `submit` |
| C | 보상 실행과 수동 전환 | `src/leave/compensate.py` |
| C | 응답 지연과 재시도, 감사로그, 실패 장치 | 새 파일 |

테스트는 `tests/test_scenarios.py`에서 담당하는 항목의 `skip`을 지우고 작성합니다.

## 문서

- [문제 정의](docs/problem.md), [승인·복구 정책](docs/policy.md): **[합의 필요]** 항목을 먼저 정합니다.
- [구조와 약속](docs/architecture.md)
- [시험 계획과 판정표](docs/test-plan.md)
- [기여 기록](contributions.md)
