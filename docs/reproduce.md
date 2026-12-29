# 다른 팀원 재현 기록

README만 보고 새 폴더에서 처음부터 실행한 기록입니다. 코드를 만든 사람이 아닌 팀원이 다른 컴퓨터에서 했습니다.
1차는 가짜 도구로, 2차는 B의 `.env`를 받아 실제 서비스로 했습니다.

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

## 2차: 실제 서비스 (2026-12-29, C 배유민)

B가 아닌 팀원이 B와 다른 컴퓨터에서 실제 Google Calendar, Airtable, Slack, LLM으로 돌린 기록입니다.

| 항목 | 내용 |
|---|---|
| 코드 | `feature/c-recovery`의 `fb2ecd5` (통합 브랜치 `afa2522` + 문서 수정) |
| 컴퓨터 | Windows 11, PowerShell, B와 다른 컴퓨터. Python 3.13 |
| 키 | B에게 테스트 계정 `.env`와 구글 서비스 계정 키 파일을 받아 저장소 폴더의 `.env`, `credentials/`에 둠. 둘 다 `.gitignore`에 있어 Git에 올라가지 않음을 `git status`로 확인 |
| 넣기 전 확인 | 받은 `.env`의 12개 항목이 모두 채워져 있고, 키 파일 경로가 `credentials/` 아래인 것만 확인(값은 열어 보지 않음). `pytest` 239개 통과 |

### 러너: `python tests\scenarios\run.py --real` (14:25)

9개 모두 통과. [결과](../tests/scenarios/results/20261229-142535-real.md), 감사로그 55줄(`logs/`에만 둠).

| 시험 | 결과 | kim 연차 |
|---|---|---|
| T1 | `WAITING_APPROVAL` → `SUCCEEDED`. 승인 전 일정·차감 없음, 승인 뒤 일정·차감 있음. 신청~승인 대기 2.84초, 승인~완료 2.61초 | 15 → 13 |
| T2 | `REJECTED`, 일정·차감 없음 | 13 그대로 |
| T3 | 입력 누락 `FAILED`, LLM 형식 오류는 3번 시도 후 `FAILED` | 13 그대로 |
| T4 | T1과 같은 신청을 두 번 더 보냄 → 같은 `run_id`, `SUCCEEDED`, 일정 ID 그대로 | 13 그대로 |
| T5-1 | 같은 승인 재전송 → 409 | 13 그대로 |
| T5-2 | 틀린 토큰 → 401, `WAITING_APPROVAL` 유지 | 13 그대로 |
| T6 | 일정 등록 뒤 응답 끊김(`calendar_timeout`) → 조회로 확인해 `SUCCEEDED`. 승인~끝 3.96초 | 13 → 11 |
| T7 | 차감 실패(`ledger_deduct`) → 실제 일정을 지우고 `COMPENSATED` | 11 그대로 |
| T8 | 차감·삭제 실패 → `MANUAL_REQUIRED`, 남은 일정 ID가 `error`에 남음 | 11 그대로 |

시간은 모두 목표(신청~승인 대기 15초, 승인~완료 10초) 안이며 B의 실행 4(약 3초)와 비슷했습니다.

### 시험 뒤 정리

- T8이 남긴 일정(`bda351678812424c8f6bb5ab1732b990`)을 서비스 계정으로 지우고, 14:40에 다시 조회해 없음을 확인했습니다.
- 같은 조회에서 T1·T6 일정은 있고(성공한 시험), T7 일정은 없음(되돌림)도 확인했습니다.

### 화면으로 직접 신청·승인 (`python -m leave.serve --real`)

| 시각 | 한 일 | 결과 |
|---|---|---|
| 14:31 | 신청 화면에 `kim`으로 로그인해 연차와 반차를 한 줄에 적어 신청 | `FAILED` "신청 종류를 알 수 없습니다 … 휴가와 반차는 따로 신청하세요". 외부 변경 없음 |
| 14:34 | `1월 15일 하루 연차 쓸게요` 신청 | 4초 뒤 `WAITING_APPROVAL`. 2027-01-15, 1일로 읽음 |
| 14:37 | 승인 화면에서 승인 | 4초 뒤 `SUCCEEDED` (재조회·일정·차감·검증·Slack 모두 성공, 재시도 0번) |
| 승인 뒤 | B가 공유해 준 Google 캘린더를 내 계정으로 열어 봄 | 2027-01-15에 kim 일정이 들어온 것을 화면에서 확인 |

### 알게 된 것

- 받은 키를 저장소 폴더에 넣기만 하면 README 순서 그대로 실제 서비스가 돌아갑니다. 코드나 설정을 고친 것은 없습니다.
- 서비스 계정 키는 프로그램 전용이라, 사람이 캘린더를 눈으로 보려면 캘린더 주인(B)이 그 사람 계정에 공유해 줘야 합니다. 시연 전에 미리 공유받아 두면 됩니다.
- 시험할 때마다 kim의 실제 연차가 줄어듭니다(이번에 15 → 10). 시연 전에 Airtable에서 되돌려 둘지 B와 맞추면 됩니다.
