# 휴가 신청 처리 자동화

휴가 신청을 받아 관리자 승인을 거친 뒤 Google Calendar 등록, Airtable 연차 차감, Slack 알림을 처리합니다.

**진행 상황:** 흐름, LLM 추출, 승인 API, 결과 재조회를 만들었고 업무 규칙을 확정했습니다. 신청 웹훅과 캘린더, Airtable, Slack 연동도 만들었습니다. 다만 실패했을 때 되돌리는 기능은 없습니다.

## 실행

Python 3.11 이상이 필요합니다. Windows PowerShell 기준입니다.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m leave.demo
.venv\Scripts\python -m leave.demo --reject
.venv\Scripts\python -m pytest
```

### 신청·승인 화면 실행

`.env.example`을 `.env`로 복사해 `APPROVER_TOKEN`과 `WEBHOOK_SECRET`을 정한 뒤 실행합니다. 가짜 도구와 시험용 신청 한 건으로 시작합니다.

```powershell
.venv\Scripts\python -m leave.serve
```

- 신청: http://127.0.0.1:8000 (로그인 없음. 이 브라우저 탭에서 보낸 신청의 결과만 보임)
- 승인: http://127.0.0.1:8000/approve (`APPROVER_TOKEN` 값으로 로그인. 전체 신청이 보임)

신청 화면은 직원을 확인하지 않아 다른 사람 이름으로도 신청할 수 있습니다. 그래서 서버는 이 컴퓨터에서만 접속되게 열고, 승인자가 신청자를 확인합니다. API를 직접 부르려면 http://127.0.0.1:8000/docs 를 엽니다.

실제 LLM, 캘린더, Airtable, Slack으로 실행하려면 [계정 준비](docs/accounts.md)대로 `.env`를 모두 채우고 `--real`을 붙입니다. 이때는 시험용 신청을 넣지 않으므로 화면이나 아래 웹훅으로 신청합니다. **승인하면 실제로 바뀝니다.**

```powershell
.venv\Scripts\python -m leave.serve --real
```

### 터미널에서 웹훅으로 신청 보내기

서버를 켜 둔 채 다른 터미널에서 실행합니다. 본문에 서명해서 보내고 신청 번호와 상태를 출력합니다. `--real` 없이 켠 서버는 가짜 LLM을 쓰므로 날짜를 `YYYY-MM-DD`로 적습니다.

```powershell
.venv\Scripts\python -m leave.webhook kim "2027-01-04부터 2027-01-05까지 쉬겠습니다"
```

### LLM 추출 확인

`.env`에 `OPENAI_API_KEY`와 `OPENAI_MODEL`을 넣은 뒤 실행합니다. 실제로 호출하므로 비용이 듭니다.

```powershell
.venv\Scripts\python -m leave.llm "다음 주 월요일부터 화요일까지 가족 여행으로 쉬겠습니다"
```

### 시험용 실패 장치

T6~T8처럼 일부러 실패를 내야 하는 시험에 씁니다. `.env`에 적거나 실행할 때 환경 변수로 넘깁니다.
**기본은 꺼짐**이고, 켜져 있으면 서버를 시작할 때 화면에 경고가 뜹니다.

| 설정값 | 무슨 일이 일어나나 | 쓰이는 시험 |
|---|---|---|
| `ledger_deduct` | 연차를 차감하지 않고 실패 | T7 되돌리기 성공 |
| `calendar_delete` | 일정을 지우지 않고 실패 | T8 되돌리기 실패 |
| `calendar_timeout` | 일정은 등록하고 응답만 끊김 | T6 오류와 지연 |

`FAULT_AT`에 쉼표로 여러 곳을 적을 수 있고, `FAULT_MODE`는 `once`(기본, 한 곳당 한 번만)와 `always`(계속)입니다.

```powershell
$env:FAULT_AT="ledger_deduct"; .venv\Scripts\python -m leave.serve
```

실패 장치는 실제 도구를 감싸고, 재시도는 그 바깥을 감쌉니다. 순서가 반대면 일부러 낸 실패에 재시도가 걸립니다.

### 감사로그

접수부터 알림, 복구까지 단계마다 한 줄씩 `logs/audit.jsonl`에 쌓입니다. `AUDIT_LOG_FILE`로 파일을 바꿀 수 있습니다.
신청 번호(`run_id`) 하나로 처음부터 끝까지 따라갈 수 있고, **덧붙이기만 하며 이미 쓴 줄은 고치지 않습니다.**
실패한 줄도 그대로 두고 다음 줄을 추가합니다.

한 줄에 담기는 것 — 시각, `run_id`, `event_id`, 단계 이름, 바뀌기 전과 후의 상태, 부른 도구와 작업,
성공 여부, 걸린 시간, 재시도 횟수, 만들어진 일정 ID, 승인자와 승인·거절, 오류, 되돌리기 결과.

**남기지 않는 것** — 토큰과 비밀값, 신청 문장과 사유. 직원 이름은 `kim` → `k**`로 가립니다.
오류 문구도 원문을 쓰지 않습니다. 입력 오류는 칸 이름과 오류 종류만(`event_id: missing`),
AI 형식 오류는 `llm: 추출 실패`만 남기고, 도구가 돌려준 문구에서는 이름을 가립니다.
원문은 승인 화면과 API에만 남습니다.

`logs/`는 Git에서 제외되어 있습니다. 제출 방법은 [정해야 할 것](docs/decisions.md)의 D3에서 정합니다.

## 나눠서 할 일

흐름, LLM 추출, 연차 계산, 승인 API, 신청 웹훅, 외부 서비스 연동은 끝났습니다. 남은 일은 아래와 같습니다. `TODO(B)`, `TODO(C)`를 검색하면 코드에서 바꿀 위치가 나옵니다.

| 담당 | 할 일 | 위치 |
|---|---|---|
| A | 감사로그, 실패를 일부러 내는 장치 | 새 파일 |
| A | 결과 보고서 | `report.md` (새 파일) |
| A | 재실행 준비, 보안 점검, 합치기와 제출 | `README.md`, 태그 `ax1-project4-submit` |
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
- [외부 도구 계약](docs/tools.md): 도구별 입출력, 권한, 재시도 오류, 성공 확인, 되돌리기
- [운영 절차](docs/runbook.md): 재시도, 수동 복구(`MANUAL_REQUIRED`) 처리 순서
- [C 시연 대본](docs/demo-c.md): 발표 영상에서 T4·T6·T7·T8과 재시작을 보여 주는 순서
- [정해야 할 것과 결정 기록](docs/decisions.md)
- [시험 계획과 판정표](docs/test-plan.md), [시나리오 원본 결과](tests/scenarios/results/) (`tests/scenarios/run.py`로 만듦)
- [기여 기록](contributions.md)
