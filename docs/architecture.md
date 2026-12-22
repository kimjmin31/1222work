# 구조

책임: A

```mermaid
flowchart TD
  S([신청]) --> validate[validate<br>입력 확인]
  validate --> plan[plan<br>기간·사유 추출, 일수 계산]
  plan --> request_approval[request_approval<br>WAITING_APPROVAL 저장]
  request_approval --> wait_approval{{wait_approval<br>여기서 멈춤}}
  wait_approval -- 거절 --> R([REJECTED])
  wait_approval -- 승인 --> recheck_balance[recheck_balance<br>남은 연차 재확인]
  recheck_balance --> add_calendar[add_calendar]
  add_calendar --> deduct_leave[deduct_leave]
  deduct_leave --> notify[notify]
  notify --> OK([SUCCEEDED])
  validate & plan & recheck_balance -- 실패 --> F([FAILED<br>외부 변경 없음])
  add_calendar & deduct_leave -- 실패 --> compensate[compensate]
  compensate --> C([COMPENSATED / MANUAL_REQUIRED])
  notify -- 실패 --> M([MANUAL_REQUIRED])
```

지금 `compensate`는 되돌리지 않고 항상 `MANUAL_REQUIRED`로 끝납니다. 되돌리기는 C가 만듭니다.

## 약속

- 상태 필드는 `state.py`, 도구 함수 형식은 `tools/base.py`에만 정의합니다. 바꿀 때는 셋이 합의합니다.
- 실제 도구는 서비스 오류를 `ToolError`로 바꿔 던집니다. 다른 오류는 흐름이 처리하지 못합니다.
- `run_id`는 내부 실행 번호이고 LangGraph `thread_id`와 같습니다. `event_id`는 신청자가 보낸 번호입니다.
- `wait_approval`은 재개할 때 처음부터 다시 실행됩니다. `interrupt` 앞에 외부 변경을 넣지 않습니다.

## 한계

- Checkpointer가 메모리에만 저장합니다. 프로그램을 끄면 승인 대기 중인 신청이 사라집니다.
- 두 신청이 동시에 승인되면 남은 연차보다 많이 차감될 수 있습니다.
