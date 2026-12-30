# 기여 기록

각자 매일 적습니다. 승인 버튼을 누른 것은 개발 기여로 적지 않습니다.

### 서종찬 (A)

| 날짜 | 작성·수정한 코드 | 정상·실패 검증 | 리뷰한 PR |
|---|---|---|---|
| 12.23 | 시험용 실패 장치(`faults.py`)와 `serve.py` 연결, 테스트 17개, 정해야 할 항목 정리(`docs/decisions.md`) | 정상: 장치를 끄면 승인 → SUCCEEDED, 연차 15→13, 일정 1건. 실패: 차감은 차감 전에, 일정 등록은 등록 뒤에 실패시켜 T7·T6이 성립함을 확인. once/always 횟수, 잘못된 설정값은 서버 기동 전 중단 (Mock) | - |
| 12.24 | 감사로그(`audit.py`), `graph.py` 단계별 기록과 `service.py`의 접수·거부된 승인 기록, 테스트 11개, README | 정상: 신청 번호 하나로 submit→notify 10단계가 이어짐. 실패: 차감 실패 시 앞 단계 기록은 그대로 남고 새 줄이 쌓임, 재개해도 승인 줄은 한 번만 (Mock) | - |
| 12.24 | 통합 브랜치 합치고 팀 리뷰 반영: `LeaveService`가 `store`와 `audit`을 모두 받도록, 로그 유출 차단(입력 오류는 칸 이름만, AI 오류는 요약만, 이름 가림), 도구 재시도 횟수 기록(C의 `on_retry` 연결), `recover` 경로 기록 | 유출 세 경우(`event_id` 누락, 연차 기록에 없는 직원, AI 형식 오류)에 이름과 신청 문장이 로그에 남지 않음을 테스트로 확인. 전체 215개 통과, 건너뜀 0 (Mock) | B·C의 리뷰 지적 3건을 받아 반영 |
| 12.29 | 기여 기록 정리, 보고서 도입 판단 검토 | 저장소 보안 재점검: 커밋 기록 전체에 `.env`·`credentials/`·저장 파일·`logs/` 없음, 키 모양 없음, [감사로그 샘플](docs/audit-sample.jsonl) 55줄에 실명·신청 문장·토큰 없음(이름은 `k**`) | 보고서 5장 도입 판단에 동의 |

### 김정민 (B)

| 날짜 | 작성·수정한 코드 | 정상·실패 검증 | 리뷰한 PR |
|---|---|---|---|
| 12.22 | 기본 흐름(`graph.py`, `state.py`, `service.py`), LLM 추출(`llm.py`, `extract.py`), 연차 계산과 반차, 승인 API(`api.py`), 성공 처리 전 재조회, 정책·계정 준비 문서 | 정상: 승인 → SUCCEEDED, 거절 → REJECTED. 실패: LLM 형식 오류 → 3번까지만 시도 후 FAILED, 틀린 토큰 → 401 (Mock) | - |
| 12.23 | Google Calendar·Airtable·Slack 연동(`tools/`), 서명 확인 웹훅(`webhook.py`), 신청·승인 화면(`web.py`, `static/`) | 도구별 정상 응답과 오류 응답 테스트(`test_google_calendar.py`, `test_airtable.py`, `test_slack.py`), 웹훅 서명 테스트 | - |
| 12.24 | A·C 브랜치 합치기, 러너에 감사로그 연결, 겹치는 신청·지난 날짜 경고, 틀린 토큰 시도 기록, 감사로그 쓰기 실패와 Google 로그인 연결 끊김 처리 | 실제 서비스로 T1~T8 9개 통과([결과](tests/scenarios/results/20261224-160432-real.md)), T8 일정 수동 정리 후 재조회. 테스트 232개 통과 | C `feature/c-recovery`, A `feature/a-audit`를 검토하고 문제점을 전달 (PR 없이 브랜치로) |
| 12.28 | C의 보고서·재현 기록 합치기, 보고서와 판정표에 실제 시험 결과 반영, 신청 화면의 직원 로그인(`login.py`) | 테스트 239개, T1~T8 9개 통과, 화면에서 승인·거절 확인. 틀린 코드 → 401, 5번 틀림 → 잠금, 다른 직원 신청은 보이지 않음 (Mock) | - |
| 12.29 | 승인 대기 신청의 남은 연차와 부족 경고를 다른 신청 승인 뒤, 서버 재시작 뒤에 갱신(`service.py`) | 테스트 243개, T1~T8 9개 통과. 15일에서 2일을 승인하면 대기 중인 신청이 13일로 바뀌는 것을 화면에서 확인, 조회 실패 시 승인은 그대로 처리 (Mock). 최종 코드 `dd447fd`로 실제 서비스 T1~T8 9개 통과([결과](tests/scenarios/results/20261229-091834-real.md)), T8 일정 수동 정리 후 재조회 | - |

### 배유민 (C)

| 날짜 | 작성·수정한 코드 | 정상·실패 검증 | 리뷰한 PR |
|---|---|---|---|
| 12.23 | 같은 신청 차단(`service.py`), 되돌리기(`compensate.py`), 수동 처리 전환, 재시도(`retry.py`), T4·T6·T7·T8 테스트, `runbook.md`, `send_twice.py` | 정상: 같은 신청 5건 동시 → 1번만 실행. 실패: 차감 실패 → COMPENSATED, 삭제도 실패 → MANUAL_REQUIRED, 응답 끊김 → 조회 후 이어서 SUCCEEDED (Mock) | - |
| 12.24 | A 실패 장치와 재시도 연결(`serve.py`, `faults.py`의 `retryable`), T1~T8 러너(`tests/scenarios/run.py`), `docs/tools.md`, 재시작 저장소(`store.py`), 실행 중에 꺼진 신청 복구(`service.recover`) | 서버로 T6 SUCCEEDED·T7 COMPENSATED·T8 MANUAL_REQUIRED, 러너 9/9, 서버 껐다 켠 뒤 승인 대기 유지, 처리 중 강제 종료 3번 → Slack 재전송 없이 MANUAL_REQUIRED (Mock) | A 실패 장치 커밋 `a48644a`에 리뷰 코멘트 |
| 12.28 | README 설치 안내 보완(`py -3`), 결과 보고서 초안(`report.md`), 재현 기록(`docs/reproduce.md`), 감사로그 샘플(`docs/audit-sample.jsonl`), D3·D7 진행 | 새 폴더에서 README대로 재현: 설치·데모·거절 데모·테스트 232개·서버·웹훅·실패 장치·T1~T8 9개 통과. 저장소 전체 보안 점검 | 통합 브랜치(`72f34f4`) 전체를 재현하며 확인 |
| 12.29 | 보안 재점검(`report.md` 7장), 시연 대본에 실제 결과(`docs/demo-c.md`), 실제 서비스 재현 기록(`docs/reproduce.md` 2차), 보고서·판정표에 실행 6 추가 | B와 다른 컴퓨터에서 B의 `.env`로 `run.py --real` T1~T8 9개 통과, T8 일정 삭제 후 재조회. 화면에서 연차·반차를 한 번에 신청 → FAILED, 연차 1일 신청 → 승인 → SUCCEEDED, 공유받은 캘린더에서 일정 확인 (실제 API) | B의 로그인 커밋(`afa2522`)을 보안 재점검하며 확인 |
