# T1~T8 시험 계획과 판정표

예상 결과는 초안입니다. 시험 전에 팀이 확정합니다. 취합: A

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

## 실행 결과

실패한 기록도 지우지 않고 다음 줄에 재시험을 추가합니다.

| ID | 일시 | 실행한 사람 | run_id | 실제 결과 | 실제 API / Mock | 통과 |
|---|---|---|---|---|---|---|
| T4 | 2026-12-23 | C | 테스트마다 새로 만듦 | 같은 `event_id` 재전송(대기 중, `SUCCEEDED` 뒤), 동시 5건 모두 같은 `run_id`. 일정 1, 차감 1, 알림 1 | Mock (`test_t4_*`) | 통과 |
| T7 | 2026-12-23 | C | 테스트마다 새로 만듦 | 차감 실패 주입 → `COMPENSATED`, 일정 재조회 없음, 연차 15 | Mock (`test_t7_*`), 실패 주입: `ledger.deduct` | 통과 |
| T8 | 2026-12-23 | C | 테스트마다 새로 만듦 | 차감 실패 + 일정 삭제 실패 주입 → `MANUAL_REQUIRED`, 일정 남음, 남은 일 기록 | Mock (`test_t8_*`), 실패 주입: `ledger.deduct`, `calendar.delete_event` | 통과 |
