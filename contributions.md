# 기여 기록

각자 매일 적습니다. 승인 버튼을 누른 것은 개발 기여로 적지 않습니다.

| 날짜 | 이름 | 작성·수정한 코드 | 정상·실패 검증 | 리뷰한 PR |
|---|---|---|---|---|
| 2026-12-23 | 배유민 (C) | 같은 신청 차단(`service.py`), 되돌리기(`compensate.py`), 수동 처리 전환, 재시도(`retry.py`), T4·T6·T7·T8 테스트, `runbook.md`, `send_twice.py` | 정상: 같은 신청 5건 동시 → 1번만 실행. 실패: 차감 실패 → COMPENSATED, 삭제도 실패 → MANUAL_REQUIRED, 응답 끊김 → 조회 후 이어서 SUCCEEDED (Mock) | - |
| 2026-12-24 | 배유민 (C) | A 실패 장치와 재시도 연결(`serve.py`, `faults.py`의 `retryable`), T1~T8 러너(`tests/scenarios/run.py`), `docs/tools.md`, 재시작 저장소(`store.py`), 실행 중에 꺼진 신청 복구(`service.recover`) | 서버로 T6 SUCCEEDED·T7 COMPENSATED·T8 MANUAL_REQUIRED, 러너 9/9, 서버 껐다 켠 뒤 승인 대기 유지, 처리 중 강제 종료 3번 → Slack 재전송 없이 MANUAL_REQUIRED (Mock) | A 실패 장치 커밋 `a48644a`에 리뷰 코멘트 |
| 2026-12-28 | 배유민 (C) | README 설치 안내 보완(`py -3`), 결과 보고서 초안(`report.md`), 재현 기록(`docs/reproduce.md`), 감사로그 샘플(`docs/audit-sample.jsonl`), D3·D7 진행 | 새 폴더에서 README대로 재현: 설치·데모·거절 데모·테스트 232개·서버·웹훅·실패 장치·T1~T8 9개 통과. 저장소 전체 보안 점검 | 통합 브랜치(`72f34f4`) 전체를 재현하며 확인 |
