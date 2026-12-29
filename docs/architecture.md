# 구조

책임: A

```mermaid
flowchart TD
  S([신청]) --> validate[validate<br>입력 확인]
  validate --> plan[plan<br>종류·기간·사유 추출, 일수 계산]
  plan --> request_approval[request_approval<br>WAITING_APPROVAL 저장]
  request_approval --> wait_approval{{wait_approval<br>여기서 멈춤}}
  wait_approval -- 거절 --> R([REJECTED])
  wait_approval -- 승인 --> recheck_balance[recheck_balance<br>남은 연차 재확인]
  recheck_balance --> add_calendar[add_calendar]
  add_calendar --> deduct_leave[deduct_leave]
  deduct_leave --> verify[verify<br>캘린더·연차 재조회]
  verify --> notify[notify]
  notify --> OK([SUCCEEDED])
  validate & plan & recheck_balance -- 실패 --> F([FAILED<br>외부 변경 없음])
  add_calendar & deduct_leave -- 실패 --> compensate[compensate]
  compensate --> C([COMPENSATED / MANUAL_REQUIRED])
  verify & notify -- 실패 --> M([MANUAL_REQUIRED])
```

## 신청 단계

- `POST /webhooks/leave`로 `event_id`, `employee`, `text`를 받습니다.
- 본문 전체를 `WEBHOOK_SECRET`으로 서명한 값을 `X-Signature: sha256=...` 헤더에 넣어야 합니다 (HMAC-SHA256).

| 요청 | 응답 | 신청 |
|---|---|---|
| 서명이 없거나 틀림, 본문이 바뀜 | 401 | 만들지 않음 |
| JSON 객체가 아님 | 400 | 만들지 않음 |
| 빠진 값이 있음 | 200, `FAILED` | 실패로 기록 |
| 정상 | 200, `WAITING_APPROVAL` | 승인 대기 |

- 서명만으로는 같은 요청을 다시 보내는 것을 막지 못하므로 `event_id`로 막습니다 (담당: C, `service.submit`).
  - 같은 `event_id`가 다시 오면 새로 실행하지 않고 처음 받은 신청의 `run_id`와 지금 상태를 돌려줍니다. 내용이 달라도 처음 신청을 돌려주므로, 고친 신청은 새 `event_id`로 보냅니다.
  - 같은 `event_id`가 동시에 와도 하나만 실행하고, 나머지는 그 실행이 끝나길 기다렸다가 같은 결과를 받습니다.
  - `event_id`가 없으면 막지 않고 실행해 `validate`가 `FAILED`로 끝냅니다.
  - 승인 전에 예상하지 못한 오류로 멈추면 기억을 지워 같은 신청을 다시 받을 수 있게 합니다. 승인 전에는 외부를 바꾸지 않으므로 안전합니다.

## LLM 단계

- LLM은 종류(휴가, 오전 반차, 오후 반차), 시작일, 종료일, 사유만 뽑습니다. 차감 일수는 규칙으로 계산하고, 승인 여부와 실행할 도구는 LLM이 정하지 않습니다.
- 출력 형식이 틀리면 최대 3번까지 시도합니다. 종류나 날짜를 알 수 없거나 순서가 틀리면 신청 내용의 문제이므로 다시 묻지 않습니다.
- 호출이 실패하면 OpenAI SDK가 한 번만 재시도하고, 한 번에 20초까지 기다립니다.
- 실패는 모두 승인 전에 `FAILED`로 끝나므로 외부 변경이 없습니다.

## 승인 단계

- 승인 화면에 종류, 기간, 반차 시간, 일수, 남은 연차, 예정 작업, 위험을 보여줍니다.
- 승인자는 서버에 저장한 토큰으로 확인합니다. 요청 본문의 이름은 쓰지 않습니다.

| 요청 | 응답 | 신청 상태 |
|---|---|---|
| 토큰이 없거나 틀림 | 401 | 그대로 |
| 없는 신청 번호 | 404 | - |
| 이미 처리된 신청 | 409 | 그대로 |
| 승인 대기 중인 신청 | 200 | 승인이면 실행, 거절이면 `REJECTED` |

## 확인 단계

- 도구가 성공했다고 답해도 `verify`에서 `find_event`와 `is_deducted`로 다시 조회합니다. 둘 다 맞아야 Slack을 보내고 `SUCCEEDED`로 끝냅니다.
- 조회 결과가 다르거나 조회하지 못하면 원인을 알 수 없으므로, 자동으로 되돌리지 않고 `MANUAL_REQUIRED`로 끝냅니다. Slack은 보내지 않습니다.
- 일정과 차감 기록이 있는지만 봅니다. 날짜와 일수가 맞는지는 비교하지 않습니다.
- Slack 봇에는 조회 권한이 없어 전송 응답만 확인합니다.

## 보상 단계

캘린더 등록이나 연차 차감이 실패하면 `compensate`로 옵니다. 담당: C
- 바꾼 순서의 반대로 연차 복원 → 일정 삭제를 합니다.
- `completed_steps`를 믿지 않고 `is_deducted`, `find_event`로 실제 상태를 먼저 조회합니다. 응답만 끊긴 단계는 처리됐어도 `completed_steps`에 없기 때문입니다. 일정은 `find_event`가 돌려준 ID로 지웁니다.
- 차감 기록이 없으면 `restore`를 부르지 않습니다.
- 되돌린 뒤 다시 조회해 정말 없어졌을 때만 `COMPENSATED`로 끝냅니다.
- 되돌리기나 조회가 하나라도 실패하면 `MANUAL_REQUIRED`로 멈춥니다. `error`에 첫 실패 이유, 되돌리기 실패, 되돌린 것, 남은 일을 차례로 적습니다. 남은 일은 "확인하고, 남아 있으면 삭제/복원"으로 적어 사람이 두 번 되돌리지 않게 합니다.
- 상태 필드를 늘리지 않으려고 되돌리기 결과도 `error`에 덧붙입니다. A의 감사로그가 생기면 따로 남깁니다.
- `COMPENSATING` 상태는 거치지 않고 한 노드 안에서 끝납니다.

## 재시도 층

`--real`로 실행하면 실제 도구를 `with_retry`로 감쌉니다 (`retry.py`, 담당: C). 규칙은 [정책](policy.md#응답-대기와-재시도)을 따릅니다.
- 처음을 포함해 최대 3번 시도하고 1초, 2초를 쉽니다. Airtable 한도 초과(429)는 30초 쉽니다.
- 조회는 그냥 다시 시도합니다. 등록, 차감, 삭제, 복원은 `run_id`로 먼저 조회해 이미 처리됐으면 다시 부르지 않습니다. 조회도 실패하면 처리 여부를 모르므로 다시 부르지 않고 오류를 냅니다. 그러면 흐름이 `compensate`로 가서 다시 조회하고, 그래도 모르면 `MANUAL_REQUIRED`로 멈춥니다.
- Slack은 조회할 수 없으므로 응답 지연과 서버 오류는 다시 보내지 않습니다. 한도 초과만 다시 보냅니다.
- 그 밖의 4xx와 알 수 없는 오류는 다시 시도하지 않습니다.
- `with_retry(tools, on_retry=...)`로 재시도마다 (도구, 작업, 실패 횟수, 오류, 다음 행동)을 받을 수 있습니다. A의 감사로그가 쓸 자리입니다.
- 연결 순서는 실제 도구 → A의 실패 장치 → 재시도입니다.

## 약속

- 상태 필드는 `state.py`, 도구 함수 형식은 `tools/base.py`에만 정의합니다. 바꿀 때는 셋이 합의합니다.
- 실제 도구는 서비스 오류를 `ToolError`로 바꿔 던집니다. 다른 오류는 흐름이 처리하지 못합니다.
- `ToolError`에는 다시 시도할 수 있는지가 담기지 않아, 재시도 층(`retry.py`의 `classify`)이 문구 끝의 상태 코드나 오류 종류, 원인 예외로 판단합니다. `tools/`의 문구 형식(`서비스 메서드: 500`, `서비스 메서드: ReadTimeout`)을 바꾸면 `classify`도 함께 바꿉니다. B와 다른 방법(예: `ToolError`에 `retryable`, `retry_after` 담기)을 정하면 `classify`가 그 값을 먼저 쓰게 되어 있습니다.
- `run_id`는 내부 실행 번호이고 LangGraph `thread_id`와 같습니다. `event_id`는 신청자가 보낸 번호입니다.
- `wait_approval`은 재개할 때 처음부터 다시 실행됩니다. `interrupt` 앞에 외부 변경을 넣지 않습니다.

## 한계

- 실행 상태와 같은 신청 기억은 `--real`에서 SQLite 파일 하나에 저장합니다 (`store.py`). 서버를 껐다 켜면 승인 대기는 그대로 남고, 실행 중에 꺼진 신청은 조회부터 해서 이어 끝냅니다. 다만 Slack 알림 중에 꺼진 신청은 보냈는지 알 수 없어 사람에게 넘깁니다 ([runbook](runbook.md)). 가짜 도구는 메모리에만 둡니다.
- 승인은 한 번에 하나씩 처리합니다. 서버를 여러 개 띄우면 이 순서가 지켜지지 않아 중복 실행이나 초과 차감이 생길 수 있습니다.
- Airtable 한도 초과로 30초씩 쉬는 동안에는 다른 신청의 승인과 거절도 기다립니다 (최대 1분 정도).
- 승인 화면의 남은 연차는 신청을 받을 때, 같은 직원의 다른 신청이 승인됐을 때, 서버를 켤 때만 읽습니다. 그 사이 Airtable을 직접 고치면 화면에는 예전 숫자가 보입니다. 승인하면 흐름이 다시 확인하므로 초과 차감은 되지 않습니다.
- 겹치는 신청 경고는 저장 파일에 남은 신청만 봅니다. 캘린더에 직접 넣은 일정은 확인하지 않습니다.
- 직원 확인은 신청 화면에만 있습니다 (`login.py`). 웹훅으로 직접 온 신청은 `WEBHOOK_SECRET`을 가진 시스템을 믿고 본문의 직원 이름을 그대로 씁니다.
- 직원 로그인 상태와 잠금은 메모리에만 둡니다. 서버를 껐다 켜면 다시 로그인하고, 잠금도 풀립니다.
- 승인자는 한 명이고 모든 신청을 승인할 수 있습니다. 토큰이 새면 바꿔야 합니다.
- 같은 신청 차단은 저장 파일 하나를 기준으로 합니다. 서버를 여러 개 띄우거나 저장 파일을 지우면 같은 `event_id`를 다시 실행할 수 있습니다. 이때 새 `run_id`가 생겨 캘린더 일정 ID와 Airtable 차감 기록으로도 막지 못합니다.
- Slack 한도 초과는 `Retry-After` 대신 1초, 2초를 쉽니다. 지금 `ToolError`에 그 값이 담기지 않기 때문입니다.
- Google 403은 권한 오류인지 한도 초과인지 문구만으로 구분하지 못해 다시 시도하지 않습니다.
- 재시도 판단이 `ToolError` 문구 형식에 기대므로, 문구를 바꾸면 판단이 틀어질 수 있습니다. `tests/test_retry.py`가 이를 잡습니다.
