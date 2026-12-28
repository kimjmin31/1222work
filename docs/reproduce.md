# 다른 팀원 재현 기록

README만 보고 새 폴더에서 처음부터 실행한 기록입니다. 코드를 만든 사람이 아닌 팀원이 다른 컴퓨터에서 했습니다.
실제 서비스 재현(`--real`)은 B의 `.env`가 있어야 해서 아래 "남은 것"에 따로 둡니다.

## 1차: 가짜 도구 (2026-12-28, C 배유민)

| 항목 | 내용 |
|---|---|
| 받은 코드 | `feature/b-flow-approval-2`의 `72f34f4`를 새 폴더에 `git clone` |
| 컴퓨터 | Windows 11, PowerShell, 코드를 만든 B와 다른 컴퓨터 |
| Python | 3.15.2 (`py -3`). README의 "3.11 이상"과 맞음 |
| 기존 `.env`, 가상환경 | 쓰지 않음. `.env.example`을 복사해 그대로 사용 |

### README 순서대로 한 결과

| 순서 | README 명령 | 결과 |
|---|---|---|
| 1 | `python -m venv .venv` | **실패.** 이 컴퓨터에서는 `python`이 Microsoft Store 바로가기라 "Python was not found"가 나옴. `py -3 -m venv .venv`로 대신해 성공 |
| 2 | `.venv\Scripts\python -m pip install -e ".[dev]"` | 성공, 약 75초 |
| 3 | `python -m leave.demo` | 성공. 신청 후 `WAITING_APPROVAL`(캘린더 0, 연차 15, 알림 0) → 승인 후 `SUCCEEDED`(캘린더 1, 연차 13, 알림 1) |
| 4 | `python -m leave.demo --reject` | 성공. 거절 후 `REJECTED`, 캘린더 0, 연차 15, 알림 0 |
| 5 | `python -m pytest` | 232개 모두 통과, 건너뜀 0 |
| 6 | `.env.example` → `.env` 복사 후 `python -m leave.serve` | 서버 켜짐. 시험용 신청 1건, 감사로그 경로, 신청·승인 화면 주소 출력 |
| 7 | 다른 터미널에서 `python -m leave.webhook kim "2027-01-11부터 2027-01-12까지 쉬겠습니다"` | `200`, `WAITING_APPROVAL`. 승인 목록에 대기 2건(시험용 + 방금 보낸 것) |
| 8 | `FAULT_AT` 줄을 지우고 `$env:FAULT_AT="ledger_deduct"`로 서버 실행 | 시작할 때 `[주의] 실패 장치가 켜져 있습니다 ... ledger_deduct` 경고가 뜸 |
| 9 | `python tests\scenarios\run.py` | T1~T8 9개 모두 통과. [결과](../tests/scenarios/results/20261228-095636-fake.md), 감사로그 55줄([샘플](audit-sample.jsonl)) |

### 고친 것

- README 1번에 `python`이 없을 때 `py -3 -m venv .venv`를 쓰라는 안내를 넣었습니다.

## 남은 것: 실제 서비스 재현

B가 아닌 팀원이 B의 테스트 계정 `.env`를 받아 `python -m leave.serve --real`과 `python tests\scenarios\run.py --real`을 실행하고 아래에 2차 기록을 추가합니다.
`.env`는 메신저나 Git으로 보내지 않고 직접 옮깁니다.
