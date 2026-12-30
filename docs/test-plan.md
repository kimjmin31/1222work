# T1~T8 시험 계획과 판정표

아래는 시험 전에 정한 예상 결과이고, 실제 결과는 이 문서 뒤쪽의 판정표에 있습니다. 취합: A

| ID | 상황 | 예상 상태 | 예상 외부 변경 | 담당 |
|---|---|---|---|---|
| T1 | 신청 후 승인 | `WAITING_APPROVAL` → `SUCCEEDED` | 승인 전 없음. 승인 후 일정 1건, 연차 차감, 알림 1건 | B |
| T2 | 신청 후 거절 | `WAITING_APPROVAL` → `REJECTED` | 없음 | A |
| T3 | 잘못된 입력, 잘못된 LLM 출력 | 제한된 재시도 후 `FAILED` | 없음 | A |
| T4 | T1과 같은 신청 재수신 | 기존 신청의 상태 | 추가 변경 없음 | C |
| T5-1 | 같은 승인 재전송 | 기존 상태 유지 | 추가 변경 없음 | A |
| T5-2 | 권한 없는 승인 | `WAITING_APPROVAL` 유지 | 없음 | A |
| T6 | 외부 API 오류, 응답 지연 | 조회 후 이어서 진행하면 `SUCCEEDED`, 되돌리면 `COMPENSATED`, 자동으로 끝내지 못하면 `MANUAL_REQUIRED` | 중복 변경 없음 | C |
| T7 | 일정 등록 후 연차 차감 실패 | `COMPENSATED` | 등록한 일정 삭제, 연차 그대로 | C |
| T8 | T7에서 일정 삭제도 실패 | `MANUAL_REQUIRED` | 일정이 남고, 남은 일이 기록됨 | C |

## 한 번에 실행하기

T1~T8을 웹훅(서명 확인)과 승인 API를 거쳐 한 번에 실행하고, 요청과 응답, run_id, 변경 전후 재조회, 걸린 시간, 일부러 낸 실패, 실제 API·Mock 구분을 `tests/scenarios/results/`에 남깁니다.

```powershell
.venv\Scripts\python tests\scenarios\run.py
.venv\Scripts\python tests\scenarios\run.py --real
```

`--real`은 B의 `.env`가 있는 컴퓨터에서 실행합니다. 실제로 일정과 차감이 생기고, T8은 일정을 일부러 남기므로 끝난 뒤 [runbook](runbook.md)대로 지웁니다. 실제 실행에서도 T3의 잘못된 LLM 출력은 가짜 추출기로 주입하고, T6~T8의 실패는 A의 실패 장치로 냅니다. 결과에 그렇게 표시됩니다.

결과는 시험 하나가 끝날 때마다 저장합니다. 한 시험에서 예상하지 못한 오류가 나도 `오류`로 적고 다음 시험으로 넘어가므로, 중간에 멈춰도 그때까지의 증빙이 남습니다. 실제 서비스에서 오류가 난 시험은 메모대로 캘린더와 Airtable을 확인합니다.

## C 시험의 실제 서비스 실행 절차 (화면으로 하나씩)

B의 컴퓨터에서 `python -m leave.serve --real`로 켜고, 아래 결과를 위 판정표에 새 줄로 추가합니다. 각 시험 전후에 캘린더, Airtable(Employees, Deductions), Slack 채널 화면을 캡처합니다. 토큰과 키가 화면에 나오지 않게 합니다.

| ID | 하는 방법 | 실제로 부르는 것 | 일부러 낸 실패 | 통과 기준 |
|---|---|---|---|---|
| T4 | `python tests/scenarios/send_twice.py kim "2027-01-04부터 2027-01-05까지 쉬겠습니다"`(두 번 보냄) → 승인 화면에서 승인 → `python tests/scenarios/send_twice.py --again`(저장한 같은 본문을 한 번 더) | 캘린더, Airtable, Slack | 없음 | 세 응답의 `run_id`가 같고, 일정 1, 차감 1줄, 메시지 1 |
| T6 | A의 실패 장치로 "일정 등록 뒤 응답 끊김"을 켜고 신청 → 승인 | 캘린더 등록은 실제 | 응답 끊김 (실패 장치) | 일정 1개, `SUCCEEDED` |
| T7 | A의 실패 장치로 "연차 차감 실패"를 켜고 신청 → 승인 | 캘린더 등록과 삭제, Airtable 조회 | 차감 실패 (실패 장치) | `COMPENSATED`, 캘린더에 일정 없음, 연차 그대로 |
| T8 | "연차 차감 실패"와 "일정 삭제 실패"를 켜고 신청 → 승인 | 캘린더 등록, Airtable 조회 | 차감, 삭제 실패 (실패 장치) | `MANUAL_REQUIRED`, 일정이 남고 `error`에 남은 일. 끝나면 [runbook](runbook.md)대로 일정을 직접 지움 |

## 실행 결과

실패한 기록도 지우지 않고 다음 줄에 재시험을 추가합니다.

| ID | 일시 | 실행한 사람 | run_id | 실제 결과 | 실제 API / Mock | 통과 |
|---|---|---|---|---|---|---|
| T4 | 2026-12-23 | C | 테스트마다 새로 만듦 | 같은 `event_id` 재전송(대기 중, `SUCCEEDED` 뒤), 동시 5건 모두 같은 `run_id`. 일정 1, 차감 1, 알림 1 | Mock (`test_t4_*`) | 통과 |
| T6 | 2026-12-23 | C | 테스트마다 새로 만듦 | 일정 등록 후 응답 끊김 → 조회로 확인해 `SUCCEEDED`, 재등록 0회. 차감 503 두 번 → 1초·2초 쉬고 성공. 계속 실패 → `COMPENSATED`. 결과 불명확+조회 실패 → 재차감 없이 `MANUAL_REQUIRED`. Slack 응답 끊김 → 재전송 없이 `MANUAL_REQUIRED`, 휴가 유지 | Mock (`test_t6_*`, `tests/test_retry.py`), 실패 주입: 각 도구 함수 | 통과 |
| T7 | 2026-12-23 | C | 테스트마다 새로 만듦 | 차감 실패 주입 → `COMPENSATED`, 일정 재조회 없음, 연차 15 | Mock (`test_t7_*`), 실패 주입: `ledger.deduct` | 통과 |
| T8 | 2026-12-23 | C | 테스트마다 새로 만듦 | 차감 실패 + 일정 삭제 실패 주입 → `MANUAL_REQUIRED`, 일정 남음, 남은 일 기록 | Mock (`test_t8_*`), 실패 주입: `ledger.deduct`, `calendar.delete_event` | 통과 |
| T6 | 2026-12-24 | C | f1464425-84b8-4281-9b07-f396bd6735dc | 서버(`FAULT_AT=calendar_timeout`)로 신청→승인. 1초 쉬고 조회해 이미 등록된 일정을 확인, 재등록 없이 `SUCCEEDED` | Mock(가짜 도구) + A 실패 장치, 웹훅·승인 API 경유 | 통과 |
| T7 | 2026-12-24 | C | 4cffee74-c9dd-4568-81d9-475c5b01575a | 서버(`FAULT_AT=ledger_deduct`)로 신청→승인. 재시도 없이 일정 삭제 후 `COMPENSATED` | Mock(가짜 도구) + A 실패 장치, 웹훅·승인 API 경유 | 통과 |
| T8 | 2026-12-24 | C | a195ae98-c452-4bc2-83b0-db380bc38334 | 서버(`FAULT_AT=ledger_deduct,calendar_delete`)로 신청→승인. `MANUAL_REQUIRED`, `error`에 남은 일정 ID와 할 일 | Mock(가짜 도구) + A 실패 장치, 웹훅·승인 API 경유 | 통과 |
| T1~T8 | 2026-12-24 | C | 결과 파일에 시험별로 | `run.py`로 9개(T5 두 개 포함) 모두 통과. [결과](../tests/scenarios/results/20261224-0920-fake.md) | Mock(가짜 도구), T3 LLM 오류는 가짜 추출기, T6~T8은 A 실패 장치 | 통과 |
| T4 (재시작) | 2026-12-24 | C | 시험마다 새로 만듦 | 저장 파일(`LEAVE_DB`)을 켜고 신청 → 서버 강제 종료 → 다시 켬 → 같은 신청 재전송은 같은 번호·WAITING_APPROVAL, 그대로 승인해 SUCCEEDED. `tests/test_restart.py` 7개 | Mock(가짜 도구), 웹훅·승인 API 경유 | 통과 |
| T6 (실행 중 종료) | 2026-12-24 | C | 시험마다 새로 만듦 | 승인 처리 중 Slack을 보낸 직후 프로세스를 강제 종료(`os._exit`) 3번 → 다시 켜면 매번 `notify`에서 멈춘 것으로 남고 Slack 재전송 없이 `MANUAL_REQUIRED`. 등록·차감 중 종료는 조회 후 건너뛰어 일정 1개·차감 1번으로 `SUCCEEDED` (`tests/test_restart.py`) | Mock(가짜 도구) | 통과 |
| T1~T8 (재현) | 2026-12-28 | C | 결과 파일에 시험별로 | 새 폴더에 `72f34f4`를 받아 README대로 설치한 뒤 `run.py`로 9개 모두 통과. [결과](../tests/scenarios/results/20261228-095636-fake.md), [재현 기록](reproduce.md) | Mock(가짜 도구), T6~T8은 A 실패 장치 | 통과 |
| T1 | 2026-12-24 12:31 | B | 649b1542-7d0e-48e3-ae00-ea5ce5b7c8e6 | `WAITING_APPROVAL` → `SUCCEEDED`. 승인 전 변경 없음, 승인 후 일정 있음·차감 있음, 연차 13 → 11. [결과](../tests/scenarios/results/20261224-123156-real.md) | 실제 API | 통과 |
| T1 | 2026-12-24 16:04 | B | 40864fa7-6437-4238-aed6-7d21f96a45b2 | `WAITING_APPROVAL` → `SUCCEEDED`. 승인 전 변경 없음, 승인 후 일정 있음·차감 있음, 연차 11 → 9. T1~T8 원본: [결과](../tests/scenarios/results/20261224-160432-real.md) | 실제 API | 통과 |
| T2 | 2026-12-24 16:04 | B | 5e381d27-7562-4db9-b610-c99134ba473d | `WAITING_APPROVAL` → `REJECTED`. 일정·차감 없음, 연차 9 그대로 | 실제 API | 통과 |
| T3 | 2026-12-24 16:04 | B | - | 입력 누락 `FAILED`, LLM 형식 오류는 3번 시도 후 `FAILED`. 연차 9 그대로 | 실제 API, LLM 형식 오류는 가짜 추출기 | 통과 |
| T4 | 2026-12-24 16:04 | B | 40864fa7-6437-4238-aed6-7d21f96a45b2 | T1과 같은 본문을 두 번 더 보냄. 같은 `run_id`와 `SUCCEEDED`, 일정·차감·연차 그대로 | 실제 API | 통과 |
| T5-1 | 2026-12-24 16:04 | B | 40864fa7-6437-4238-aed6-7d21f96a45b2 | 같은 승인 재전송에 409. 추가 변경 없음 | 실제 API | 통과 |
| T5-2 | 2026-12-24 16:04 | B | 6bdd84c6-aa50-47f6-8577-de4e695bf1ba | 틀린 토큰에 401, `WAITING_APPROVAL` 유지, 변경 없음. 시험 뒤 거절로 정리 | 실제 API | 통과 |
| T6 | 2026-12-24 16:04 | B | 12e23dcd-eb3a-4348-9f90-f9aa8f5c5a09 | 일정 등록 뒤 응답 끊김 → 조회로 확인해 `SUCCEEDED`. 캘린더 화면에서 일정 1개 확인, 연차 9 → 7 | 실제 API, 실패 주입: `calendar_timeout` | 통과 |
| T7 | 2026-12-24 16:05 | B | 343d47f6-1492-4177-aa3a-c337597423ef | 실제로 등록한 일정을 삭제하고 `COMPENSATED`. 재조회에서 일정·차감 없음, 연차 7 그대로 | 실제 API, 실패 주입: `ledger_deduct` | 통과 |
| T8 | 2026-12-24 16:05 | B | 49d8d982-098c-4499-8a3c-b2efa52d1487 | `MANUAL_REQUIRED`, 일정이 남고 `error`에 남은 일. 캘린더에서 직접 삭제하고 16:15에 다시 조회해 일정·차감 없음, 연차 7 확인 | 실제 API, 실패 주입: `ledger_deduct`, `calendar_delete` | 통과 |
| T1 | 2026-12-29 09:18 | B | 8393efdf-f060-4754-9039-6c3ddadb4850 | 최종 코드 `dd447fd`. `WAITING_APPROVAL` → `SUCCEEDED`. 승인 전 변경 없음, 승인 후 일정 있음·차감 있음, 연차 15 → 13. T1~T8 원본: [결과](../tests/scenarios/results/20261229-091834-real.md) | 실제 API | 통과 |
| T2 | 2026-12-29 09:18 | B | b861a0e0-46bb-4c27-95c9-517f8521a898 | `WAITING_APPROVAL` → `REJECTED`. 일정·차감 없음 | 실제 API | 통과 |
| T3 | 2026-12-29 09:18 | B | - | 입력 누락 `FAILED`, LLM 형식 오류는 3번 시도 후 `FAILED`. 일정·차감 없음 | 실제 API, LLM 형식 오류는 가짜 추출기 | 통과 |
| T4 | 2026-12-29 09:18 | B | 8393efdf-f060-4754-9039-6c3ddadb4850 | T1과 같은 본문을 두 번 더 보냄. 같은 `run_id`와 `SUCCEEDED`, 추가 변경 없음 | 실제 API | 통과 |
| T5-1 | 2026-12-29 09:18 | B | 8393efdf-f060-4754-9039-6c3ddadb4850 | 같은 승인 재전송에 409. 추가 변경 없음 | 실제 API | 통과 |
| T5-2 | 2026-12-29 09:18 | B | 2cfa98a2-9b26-4725-b532-234f14737ea6 | 틀린 토큰에 401, `WAITING_APPROVAL` 유지, 변경 없음. 시험 뒤 거절로 정리 | 실제 API | 통과 |
| T6 | 2026-12-29 09:18 | B | 53cb4131-9adb-4f86-84a9-5f20f8fa03a2 | 일정 등록 뒤 응답 끊김 → 조회로 확인해 `SUCCEEDED`. 연차 13 → 11 | 실제 API, 실패 주입: `calendar_timeout` | 통과 |
| T7 | 2026-12-29 09:18 | B | dba78c5b-4ebf-4b94-83c2-50634b45589f | 실제로 등록한 일정을 삭제하고 `COMPENSATED`. 재조회에서 일정·차감 없음, 연차 11 그대로 | 실제 API, 실패 주입: `ledger_deduct` | 통과 |
| T8 | 2026-12-29 09:18 | B | abfd9ad0-c572-40cc-9641-c63a1473318c | `MANUAL_REQUIRED`, 일정이 남고 `error`에 남은 일. 캘린더에서 직접 삭제하고 09:33에 다시 조회해 일정·차감 없음, 연차 11 확인 | 실제 API, 실패 주입: `ledger_deduct`, `calendar_delete` | 통과 |
| T1~T8 (실제 재현) | 2026-12-29 14:25 | C | 결과 파일에 시험별로 | B와 다른 컴퓨터에서 B의 `.env`로 `run.py --real`. 9개 모두 통과, 연차 15 → 11(T1, T6). T8 일정은 14:40에 지우고 재조회로 없음 확인. [결과](../tests/scenarios/results/20261229-142535-real.md), [재현 기록](reproduce.md) | 실제 API, T3 LLM 오류는 가짜 추출기, T6~T8은 A 실패 장치 | 통과 |
