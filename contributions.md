# 기여 기록

각자 매일 적습니다. 승인 버튼을 누른 것은 개발 기여로 적지 않습니다.

| 날짜 | 이름 | 작성·수정한 코드 | 정상·실패 검증 | 리뷰한 PR |
|---|---|---|---|---|
| 2026-12-22 | kimjmin31 (B) | 기본 흐름(`graph.py`, `state.py`, `service.py`), LLM 추출(`llm.py`, `extract.py`), 연차 계산과 반차, 승인 API(`api.py`), 성공 처리 전 재조회, 정책·계정 준비 문서 | 정상: 승인 → SUCCEEDED, 거절 → REJECTED. 실패: LLM 형식 오류 → 3번까지만 시도 후 FAILED, 틀린 토큰 → 401 (Mock) | - |
| 2026-12-23 | kimjmin31 (B) | Google Calendar·Airtable·Slack 연동(`tools/`), 서명 확인 웹훅(`webhook.py`), 신청·승인 화면(`web.py`, `static/`) | 도구별 정상 응답과 오류 응답 테스트(`test_google_calendar.py`, `test_airtable.py`, `test_slack.py`), 웹훅 서명 테스트 | - |
| 2026-12-23 | 배유민 (C) | 같은 신청 차단(`service.py`), 되돌리기(`compensate.py`), 수동 처리 전환, 재시도(`retry.py`), T4·T6·T7·T8 테스트, `runbook.md`, `send_twice.py` | 정상: 같은 신청 5건 동시 → 1번만 실행. 실패: 차감 실패 → COMPENSATED, 삭제도 실패 → MANUAL_REQUIRED, 응답 끊김 → 조회 후 이어서 SUCCEEDED (Mock) | - |
| 2026-12-24 | kimjmin31 (B) | A·C 브랜치 합치기, 러너에 감사로그 연결, 겹치는 신청·지난 날짜 경고, 틀린 토큰 시도 기록, 감사로그 쓰기 실패와 Google 로그인 연결 끊김 처리 | 실제 서비스로 T1~T8 9개 통과([결과](tests/scenarios/results/20261224-160432-real.md)), T8 일정 수동 정리 후 재조회. 테스트 232개 통과 | C `feature/c-recovery`, A `feature/a-audit`를 검토하고 문제점을 전달 (PR 없이 브랜치로) |
| 2026-12-24 | 배유민 (C) | A 실패 장치와 재시도 연결(`serve.py`, `faults.py`의 `retryable`), T1~T8 러너(`tests/scenarios/run.py`), `docs/tools.md`, 재시작 저장소(`store.py`), 실행 중에 꺼진 신청 복구(`service.recover`) | 서버로 T6 SUCCEEDED·T7 COMPENSATED·T8 MANUAL_REQUIRED, 러너 9/9, 서버 껐다 켠 뒤 승인 대기 유지, 처리 중 강제 종료 3번 → Slack 재전송 없이 MANUAL_REQUIRED (Mock) | A 실패 장치 커밋 `a48644a`에 리뷰 코멘트 |
| 2026-12-28 | kimjmin31 (B) | C의 보고서·재현 기록 합치기, 보고서와 판정표에 실제 시험 결과 반영, 신청 화면의 직원 로그인(`login.py`) | 테스트 239개, T1~T8 9개 통과, 화면에서 승인·거절 확인. 틀린 코드 → 401, 5번 틀림 → 잠금, 다른 직원 신청은 보이지 않음 (Mock) | - |
| 2026-12-28 | 배유민 (C) | README 설치 안내 보완(`py -3`), 결과 보고서 초안(`report.md`), 재현 기록(`docs/reproduce.md`), 감사로그 샘플(`docs/audit-sample.jsonl`), D3·D7 진행 | 새 폴더에서 README대로 재현: 설치·데모·거절 데모·테스트 232개·서버·웹훅·실패 장치·T1~T8 9개 통과. 저장소 전체 보안 점검 | 통합 브랜치(`72f34f4`) 전체를 재현하며 확인 |
| 2026-12-29 | 배유민 (C) | 보안 재점검(`report.md` 7장), 시연 대본에 실제 결과(`docs/demo-c.md`), 실제 서비스 재현 기록(`docs/reproduce.md` 2차), 보고서·판정표에 실행 5 추가 | B와 다른 컴퓨터에서 B의 `.env`로 `run.py --real` T1~T8 9개 통과, T8 일정 삭제 후 재조회. 화면에서 연차·반차를 한 번에 신청 → FAILED, 연차 1일 신청 → 승인 → SUCCEEDED, 공유받은 캘린더에서 일정 확인 (실제 API) | B의 로그인 커밋(`afa2522`)을 보안 재점검하며 확인 |
