# 휴가 신청 처리 자동화

휴가 신청을 받아 관리자 승인을 거친 뒤 Google Calendar 등록, Airtable 연차 차감, Slack 알림을 처리합니다.

**진행 상황:** 흐름, LLM 추출, 승인 API, 결과 재조회를 만들었고 업무 규칙을 확정했습니다. 캘린더, Airtable, Slack은 아직 가짜 도구이고, 실패했을 때 되돌리는 기능은 없습니다.

## 실행

Python 3.11 이상이 필요합니다. Windows PowerShell 기준입니다.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m leave.demo
.venv\Scripts\python -m leave.demo --reject
.venv\Scripts\python -m pytest
```

### 승인 API 실행

`.env.example`을 `.env`로 복사해 `APPROVER_TOKEN`을 정한 뒤 실행합니다. 가짜 도구와 시험용 신청 한 건으로 시작합니다.

```powershell
.venv\Scripts\python -m leave.serve
```

http://127.0.0.1:8000/docs 에서 **Authorize**에 토큰을 넣고, 화면에 출력된 신청 번호로 조회하고 승인합니다.

### LLM 추출 확인

`.env`에 `OPENAI_API_KEY`와 `OPENAI_MODEL`을 넣은 뒤 실행합니다. 실제로 호출하므로 비용이 듭니다.

```powershell
.venv\Scripts\python -m leave.llm "다음 주 월요일부터 화요일까지 가족 여행으로 쉬겠습니다"
```

## 나눠서 할 일

흐름, LLM 추출, 연차 계산, 승인 API는 끝났습니다. 남은 일은 아래와 같습니다. `TODO(B)`, `TODO(C)`를 검색하면 코드에서 바꿀 위치가 나옵니다.

| 담당 | 할 일 | 위치 |
|---|---|---|
| A | 감사로그, 실패를 일부러 내는 장치 | 새 파일 |
| A | 결과 보고서 | `report.md` (새 파일) |
| A | 재실행 준비, 보안 점검, 합치기와 제출 | `README.md`, 태그 `ax1-project4-submit` |
| B | 캘린더, Airtable, Slack 연동과 취소·복원 | `src/leave/tools/`에 새 파일. 형식은 `base.py` |
| B | 신청 웹훅과 서명 검증, 실제 도구 연결 | 새 파일에서 `submit` 호출, `src/leave/serve.py`에 연결 |
| B | 도구 명세, 복구 안내서 | `docs/`에 새 파일. 안내서는 `docs/runbook.md` |
| C | 같은 신청 재수신 차단 | `src/leave/service.py`의 `submit` |
| C | 응답 지연과 재시도 | 새 파일. 기준은 `docs/policy.md` |
| C | 보상 실행과 수동 전환 | `src/leave/compensate.py` |

시험은 A가 T2·T3·T5, B가 T1, C가 T4·T6·T7·T8을 맡습니다. C는 `tests/test_scenarios.py`에서 `skip`을 지우고 테스트를 작성합니다. 실제 서비스로 실행한 결과는 [판정표](docs/test-plan.md)에 적습니다.

발표자료는 각자 맡은 부분을 만듭니다. 기여 기록은 노션에 매일 적고, 제출 전에 [contributions.md](contributions.md)에 옮깁니다. 코드 리뷰는 A가 B, B가 C, C가 A의 코드를 봅니다.

## 문서

- [문제 정의](docs/problem.md), [승인·복구 정책](docs/policy.md)
- [외부 서비스 계정 준비](docs/accounts.md)
- [구조와 약속](docs/architecture.md)
- [시험 계획과 판정표](docs/test-plan.md)
- [기여 기록](contributions.md)
