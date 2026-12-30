# C 시연 대본: 안전·복구

담당: C. 발표 영상에서 C 부분을 찍는 순서입니다. 모두 가짜 도구로 할 수 있고, 한 장면에 1~2분이면 됩니다.
실제 서비스로 찍으려면 각 장면의 서버 명령에 `--real`을 붙입니다. 이때는 시험용 신청이 없으므로 장면 2~4는 신청 화면에서 먼저 신청하고, 승인 토큰은 `.env`의 `APPROVER_TOKEN` 값을 씁니다. 끝난 뒤 [runbook](runbook.md)대로 남은 일정을 지웁니다.
실제 서비스로는 B가 T1~T8 9개를 2026-12-24([결과](../tests/scenarios/results/20261224-160432-real.md))와 2026-12-29([결과](../tests/scenarios/results/20261229-091834-real.md))에 모두 통과시켰습니다. 24일의 Airtable 차감 기록은 비웠으므로, 영상에서 실제 화면이 필요하면 새로 신청해 찍습니다.

명령은 저장소 폴더의 PowerShell에서 실행합니다. 화면은 신청 `http://127.0.0.1:8000`, 승인 `http://127.0.0.1:8000/approve`(토큰 `fake-approver-token`)입니다.
장면이 끝날 때마다 서버를 `Ctrl+C`로 끄고 다음 장면으로 넘어갑니다.

## 0. 한 번에 보여 주기 (30초)

```powershell
.venv\Scripts\python tests\scenarios\run.py
```

- 보여 줄 것: T1~T8이 한 줄씩 `통과`로 찍히는 화면, 그리고 `tests/scenarios/results/`에 생긴 결과 파일
- 말할 것: "웹훅 서명과 승인 API를 거쳐 실제와 같은 경로로 돌리고, 바꾸기 전과 후를 다시 조회해서 판정합니다."

## 1. 같은 신청이 두 번 와도 한 번만 (T4)

```powershell
.venv\Scripts\python -m leave.serve
```

다른 PowerShell 창에서:

```powershell
.venv\Scripts\python tests\scenarios\send_twice.py kim "2027-01-11부터 2027-01-12까지 쉬겠습니다"
```

- 보여 줄 것: 두 응답의 `run_id`가 같고 `같은 신청 번호: 예`. 승인 화면에는 이 신청이 한 건만 늘어남(서버를 켤 때 생긴 시험용 신청까지 모두 2건)
- 승인 화면에서 승인한 뒤 한 번 더 보냄:

```powershell
.venv\Scripts\python tests\scenarios\send_twice.py --again
```

- 말할 것: "같은 `event_id`면 새로 실행하지 않고 처음 신청의 결과를 돌려줍니다. 동시에 5건이 와도 한 번만 실행됩니다."

## 2. 응답이 끊겨도 두 번 등록하지 않음 (T6)

```powershell
$env:FAULT_AT="calendar_timeout"; .venv\Scripts\python -m leave.serve
```

- 서버 화면의 `[주의] 실패 장치가 켜져 있습니다` 경고를 먼저 보여 줍니다.
- 승인 화면에서 시험용 신청(kim)을 승인 → `SUCCEEDED`
- 말할 것: "일정은 등록됐는데 응답만 끊긴 상황입니다. 응답이 없다고 처리가 안 된 건 아니라서, 다시 보내기 전에 신청 번호로 조회해 이미 등록된 걸 확인하고 이어 갔습니다. 일정은 하나입니다."

## 3. 중간에 실패하면 되돌림 (T7)

```powershell
$env:FAULT_AT="ledger_deduct"; .venv\Scripts\python -m leave.serve
```

- 승인 → `COMPENSATED`. 승인 화면의 오류 칸에 `되돌림 완료: 일정 ... 삭제`
- 말할 것: "일정은 등록됐는데 연차 차감이 실패했습니다. 세 서비스는 하나의 트랜잭션으로 묶을 수 없어서, 바꾼 순서의 반대로 하나씩 되돌리고 다시 조회해 정말 없어졌을 때만 완료로 둡니다."

## 4. 되돌리기도 실패하면 사람에게 (T8)

```powershell
$env:FAULT_AT="ledger_deduct,calendar_delete"; .venv\Scripts\python -m leave.serve
```

- 승인 → `MANUAL_REQUIRED`. 오류 칸의 `남은 일: 캘린더에서 ... 일정(일정 ID ...)이 남아 있는지 확인하고, 남아 있으면 삭제`
- 말할 것: "추측해서 성공이라고 하지 않고 멈춥니다. 무엇을 되돌렸고 무엇이 남았는지 적어 두어, 승인자가 [runbook](runbook.md)대로 정리합니다."

끝나면 실패 장치를 끕니다.

```powershell
Remove-Item Env:FAULT_AT
```

## 5. 서버를 껐다 켜도 이어짐

```powershell
$env:LEAVE_DB="data/demo.sqlite"; .venv\Scripts\python -m leave.serve
```

- 신청 화면에 직원 코드로 로그인해 신청 하나를 보내고 승인 화면에 대기 중인 것을 보여 줍니다.
- `Ctrl+C`로 끄고 같은 명령으로 다시 켭니다. 승인 화면에 그 신청이 그대로 있고, 승인하면 `SUCCEEDED`
- 말할 것: "승인 대기와 같은 신청 기억을 파일에 저장합니다. 처리 도중에 꺼진 신청도 다시 켤 때 조회부터 해서 이어 끝내고, Slack 중에 꺼졌으면 다시 보내지 않고 사람에게 넘깁니다."
- 처리 도중 강제 종료는 화면으로 만들기 어려우니 테스트로 보여 줍니다:

```powershell
.venv\Scripts\python -m pytest tests\test_restart.py -v
```

끝나면 정리합니다.

```powershell
Remove-Item Env:LEAVE_DB; Remove-Item data\demo.sqlite*
```

## 예상 질문

| 질문 | 답 |
|---|---|
| 응답이 없으면 그냥 다시 보내면 되지 않나요? | 응답이 없다고 처리가 안 된 건 아닙니다. 다시 보내기 전에 신청 번호로 조회하고, 조회도 안 되면 추측하지 않고 되돌리기나 사람에게 넘깁니다. |
| Slack은 왜 다시 안 보내나요? | 보낸 메시지를 조회할 수 없고 되돌릴 수도 없습니다. 알림이 두 번 가는 것보다 사람이 확인하는 게 안전합니다. 그래서 맨 마지막 단계에 둡니다. |
| 실제 서비스로도 돌려 봤나요? | 네. 12월 24일과 29일에 실제 Google Calendar, Airtable, Slack으로 T1~T8 9개가 모두 통과했습니다. T7은 실제로 등록한 일정을 지웠고, T8로 남은 일정은 runbook대로 직접 지운 뒤 다시 조회해 확인했습니다. |
| 왜 완료 기록(`completed_steps`)을 안 믿나요? | 응답이 끊긴 단계는 실제로 처리됐어도 기록에 없습니다. 그래서 되돌릴 때는 기록 대신 실제 상태를 조회합니다. |
| 한계는요? | 같은 신청 기억은 저장 파일 하나 기준이라, 서버를 여러 개 띄우면 막지 못합니다. 외부 서비스끼리 정확히 한 번만 실행되는 것은 보장하지 못하고, 조회와 보상, 수동 처리로 어긋남을 드러내고 정리합니다. |
