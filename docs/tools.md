# 외부 도구 계약

정리: C. 연동 코드(`src/leave/tools/`)는 B, 재시도(`retry.py`)와 되돌리기(`compensate.py`)는 C가 맡습니다.
계정과 권한을 만드는 방법은 [accounts.md](accounts.md), 상황별 규칙의 원문은 [policy.md](policy.md)에 있습니다.
이 문서는 발제 STEP 2의 "도구별 입력·출력, 인증 범위, 변경 전 상태, timeout, 재시도 가능 오류, 성공 확인 방법, 취소·보상 API"를 한곳에 모은 것입니다.

## 왜 이 세 서비스인가

| 서비스 | 업무에서 맡는 일 | 없으면 생기는 문제 |
|---|---|---|
| Google Calendar | 팀이 누가 언제 쉬는지 보는 곳 | 승인돼도 팀이 모름. 사람이 일정을 따로 옮겨 적다 빠뜨림 |
| Airtable | 연차 원장 (받은 연차, 차감 기록, 남은 연차) | 캘린더와 연차가 따로 놀아 남은 연차가 틀림 |
| Slack | 승인 결과를 팀 채널에 알림 | 신청자와 팀이 결과를 모름 |

세 곳이 서로 다른 서비스라 하나의 트랜잭션으로 묶을 수 없습니다. 그래서 바꾼 순서의 반대로 하나씩 되돌리는 보상으로 맞춥니다.

## 한눈에 보기

| 항목 | Google Calendar | Airtable | Slack |
|---|---|---|---|
| 승인 전에 하는 일 | 없음 | 남은 연차 조회 | 없음 |
| 승인 후 바꾸는 것 | 일정 1건 등록 | Deductions에 차감 1줄 | 채널에 메시지 1건 |
| 인증·권한 | 서비스 계정, 범위 `calendar.events`, 테스트 캘린더 하나에만 "변경 및 일정 세부정보 보기" | 개인 액세스 토큰, `data.records:read`·`write`, 베이스 하나에만 | 봇 토큰, `chat:write`, `#leave-test` 채널에만 초대 |
| 한 번 기다리는 시간 | 10초 | 10초 | 10초 |
| 같은 신청 두 번 막기 | 일정 ID를 `run_id`로 정함. 이미 있으면 409 → 조회해 그 ID 사용 | `run_id`로 upsert. 두 번 불러도 한 줄 | 막을 방법 없음. 그래서 결과를 모르면 다시 보내지 않음 |
| 성공 확인 | `find_event(run_id)`가 등록한 ID와 같음 | `is_deducted(run_id)`가 참 | 응답의 `ok`가 참 (조회 권한 없음) |
| 되돌리기 | `delete_event(ID)`. 이미 지운 일정(410)도 성공으로 봄 | `restore`: 그 `run_id`의 Deductions 줄 삭제 | 불가. 맨 마지막 단계에 둠 |
| 되돌린 뒤 확인 | `find_event`가 없음(삭제된 `cancelled`도 없음으로 봄) | `is_deducted`가 거짓 | - |
| 호출 한도 | 서비스 한도 내 | 무료 플랜 월 1,000번, 초당 5번 | 서비스 한도 내 |

## 함수 계약

가짜 도구와 실제 도구가 똑같이 지킵니다 (`tools/base.py`). 실패는 모두 `ToolError`로 던집니다.

| 함수 | 입력 | 출력 | 실제 호출 | 바꾸는가 |
|---|---|---|---|---|
| `calendar.find_event` | `run_id` | 일정 ID 또는 없음 | `GET events/{run_id에서 - 뺀 값}` | 아니오 |
| `calendar.create_event` | `run_id`, 직원, 종류, 시작, 끝, 반차 시간 | 일정 ID | `POST events` (ID 지정) | 예 |
| `calendar.delete_event` | 일정 ID | 없음 | `DELETE events/{ID}` | 예 |
| `ledger.get_balance` | 직원 | 남은 연차 | `GET Employees?filterByFormula` | 아니오 |
| `ledger.is_deducted` | `run_id` | 참/거짓 | `GET Deductions?filterByFormula` | 아니오 |
| `ledger.deduct` | `run_id`, 직원, 일수 | 없음 | `PATCH Deductions` (`run_id`로 upsert) | 예 |
| `ledger.restore` | `run_id`, 직원, 일수 | 없음 | 그 `run_id`의 Deductions 줄마다 `DELETE` | 예 |
| `notify.send` | `run_id`, 문장 | 없음 | `POST chat.postMessage` | 예 (되돌릴 수 없음) |

## 바꾸기 전 상태와 바꾼 뒤 상태

| 단계 | 바꾸기 전 | 성공 뒤 | 되돌린 뒤 |
|---|---|---|---|
| 캘린더 등록 | 그 `run_id`의 일정 없음 | 일정 1건 | 일정 없음 |
| 연차 차감 | 그 `run_id`의 Deductions 줄 없음, 남은 연차 N | 줄 1개, 남은 연차 N - 일수 | 줄 없음, 남은 연차 N |
| Slack 알림 | 메시지 없음 | 메시지 1건 | (되돌리지 않음) |

남은 연차는 Airtable이 `granted - 차감 합계`로 계산하므로 숫자를 직접 고치지 않습니다. 중간에 끊겨도 숫자와 기록이 어긋나지 않습니다.

## 다시 시도하는 오류

판단은 `retry.classify` 한 곳에 있습니다. 처음 포함 최대 3번, 1초·2초 쉽니다.

| 오류 | 조회·일정 삭제 | 등록·차감·복원 | Slack |
|---|---|---|---|
| 응답 지연, 연결 끊김 | 다시 시도 | `run_id`로 조회해 안 됐을 때만 다시 | 다시 보내지 않음 → 승인자에게 |
| 서버 오류 5xx | 다시 시도 | 위와 같음 | 다시 보내지 않음 → 승인자에게 |
| 한도 초과 429 | 다시 시도 (Airtable은 30초) | 위와 같음 | 다시 보냄 (보내지 않은 것이 확실) |
| Google 403 | 다시 시도하지 않음 (권한 오류와 구분 불가) | 〃 | - |
| 그 밖의 4xx, 알 수 없는 오류 | 다시 시도하지 않음 | 〃 | 〃 |
| 재시도 전 조회도 실패 | - | 처리 여부를 모르므로 다시 부르지 않고 실패 → 되돌리기에서 다시 조회 → 그래도 모르면 `MANUAL_REQUIRED` | - |

3번 모두 실패하면 등록과 차감은 되돌리기로, Slack은 승인자에게 넘깁니다.

## 시험에서 확인한 곳

| 계약 | 시험 |
|---|---|
| 승인 전 변경 없음 | T1(승인 대기 중 재조회), T2, T3 |
| 같은 신청·승인 두 번 막기 | T4, T5-1, `test_retry.py` |
| 응답 끊김 뒤 조회해 이어 가기 | T6 |
| 되돌리기와 재조회 | T7 |
| 되돌리기 실패 시 남은 일 기록 | T8 |

원본 결과는 `tests/scenarios/results/`에 있습니다 (`tests/scenarios/run.py`로 만듦).
