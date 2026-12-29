# 외부 서비스 계정 준비

책임: B. 2026-12-22에 세 서비스의 계정을 준비하고 실제로 호출해 확인했습니다. 서비스 화면은 아래 설명과 조금 다를 수 있습니다.

- 모두 **테스트 전용**으로 새로 만듭니다. 실제 직원 정보나 평소 쓰는 캘린더, 채널을 쓰지 않습니다.
- 이 저장소는 공개입니다. 키와 토큰은 `.env`와 `credentials/`에만 두고, 채팅이나 화면 캡처에도 남기지 않습니다. 두 곳은 Git에서 제외되어 있습니다.

## 1. Google Calendar (먼저 하세요)

막힐 가능성이 가장 큽니다. **회사나 학교 계정 말고 개인 Google 계정**을 추천합니다. 2024년 5월 3일 이후 만든 조직은 3번의 키 만들기가 기본으로 막혀 있습니다.

1. [Google Cloud Console](https://console.cloud.google.com/)에서 프로젝트를 만들고, **API 및 서비스 → 라이브러리**에서 **Google Calendar API**를 사용 설정합니다.
2. **IAM 및 관리자 → 서비스 계정 → 서비스 계정 만들기**. 이름만 넣고 역할은 비워 둡니다. 만들어진 이메일 주소를 복사합니다.
3. 서비스 계정을 누르고 **키 → 키 추가 → 새 키 만들기 → JSON**. 내려받은 파일을 `credentials/` 폴더에 넣습니다. 다시 내려받을 수 없습니다.
4. [Google Calendar](https://calendar.google.com/)에서 **휴가 테스트** 캘린더를 새로 만듭니다.
5. 그 캘린더의 **설정 및 공유 → 공유 대상**에 2번의 이메일을 추가하고 **변경 및 일정 세부정보 보기** 권한을 줍니다. (영어: Make changes and see event details)
6. 같은 설정 화면의 **캘린더 통합**에서 캘린더 ID를 복사합니다.

| `.env` | 값 |
|---|---|
| `GOOGLE_SERVICE_ACCOUNT_FILE` | `credentials/파일이름.json` |
| `GOOGLE_CALENDAR_ID` | 6번의 ID |

연동할 때 알아둘 점

- 하루 종일 일정의 종료일은 **포함되지 않습니다.** 1월 5일까지 쉬면 종료일을 1월 6일로 보냅니다.
- 반차는 종일 일정이 아니라 한국 시간(`Asia/Seoul`)의 시간 일정으로 보냅니다.
- 일정 ID를 직접 정할 수 있습니다. 소문자 a~v와 숫자만 되므로 `run_id`에서 `-`를 빼면 쓸 수 있습니다. 같은 신청이 두 번 등록되는 것을 막는 데 씁니다. 다만 Google은 ID 중복을 항상 잡아낸다고 보장하지 않습니다.

## 2. Airtable

1. [Airtable](https://airtable.com/)에서 빈 베이스를 만들고 표 두 개를 넣습니다.

   **Employees**

   | 필드 | 종류 | 내용 |
   |---|---|---|
   | `name` | 한 줄 텍스트 | 가상 직원 5명. `kim`, `lee`, `park`, `choi`, `jeong` |
   | `granted` | 숫자 (소수점 한 자리) | 받은 연차. 순서대로 `15`, `1`, `3`, `25`, `8` |
   | `deducted` | Rollup | 연결된 Deductions의 `days` 합계 |
   | `balance` | Formula | `granted - deducted` |

   **Deductions**

   | 필드 | 종류 | 내용 |
   |---|---|---|
   | `run_id` | 한 줄 텍스트 | 신청 실행 번호 |
   | `employee` | Employees 연결 | |
   | `days` | 숫자 (소수점 한 자리) | 차감 일수. 반차는 `0.5` |

   차감은 Deductions에 한 줄 추가, 복원은 그 줄 삭제입니다. 남은 연차 숫자를 직접 고치지 않으므로 중간에 끊겨도 숫자와 기록이 어긋나지 않습니다.
2. [토큰 만들기](https://airtable.com/create/tokens)에서 개인 액세스 토큰을 만듭니다.
   - 범위(scope): `data.records:read`, `data.records:write`
   - 접근(access): 방금 만든 베이스 **하나만**
3. 베이스를 연 주소에서 `app`으로 시작하는 부분이 베이스 ID입니다.

| `.env` | 값 |
|---|---|
| `AIRTABLE_TOKEN` | 2번의 토큰 |
| `AIRTABLE_BASE_ID` | 3번의 ID |

무료 플랜은 워크스페이스마다 **한 달에 1,000번**, 베이스마다 1초에 5번까지 호출할 수 있습니다. 반복 시험은 가짜 도구로 하고, 실제 호출은 증빙을 남길 때 씁니다.

## 3. Slack

1. 테스트용 워크스페이스와 `#leave-test` 채널을 만듭니다.
2. [Slack 앱 관리](https://api.slack.com/apps)에서 **Create New App → From scratch**로 앱을 만듭니다.
3. **OAuth & Permissions → Bot Token Scopes**에 `chat:write`를 추가합니다.
4. 같은 화면 위쪽의 **Install to Workspace → Allow**를 누르고 봇 토큰을 복사합니다. `xoxb-`로 시작합니다.
5. `#leave-test` 채널에서 `/invite @앱이름`을 입력합니다. 빠뜨리면 `not_in_channel` 오류가 납니다.
6. 채널 이름을 눌러 나오는 정보의 맨 아래에서 채널 ID를 복사합니다.

| `.env` | 값 |
|---|---|
| `SLACK_BOT_TOKEN` | 4번의 토큰 |
| `SLACK_CHANNEL_ID` | 6번의 ID |

## 4. 나머지 `.env` 값

`--real`로 실행하려면 아래 값도 채웁니다. 승인 토큰, 웹훅 비밀, 직원 코드는 다른 사람이 맞히기 어려운 긴 값으로 직접 정합니다.

| `.env` | 값 |
|---|---|
| `OPENAI_API_KEY` | [OpenAI API 키 화면](https://platform.openai.com/api-keys)에서 만든 키. 호출할 때마다 비용이 듭니다 |
| `OPENAI_MODEL` | 신청 문장을 읽을 모델. `.env.example`의 값을 그대로 써도 됩니다 |
| `APPROVER_NAME` | 승인자 이름. 감사로그에 남습니다 |
| `APPROVER_TOKEN` | 승인 화면에 로그인할 때 쓰는 값 |
| `WEBHOOK_SECRET` | 웹훅 본문에 서명할 때 쓰는 값 |
| `EMPLOYEE_CODES` | 신청 화면의 직원별 코드. `이름:코드`를 쉼표로 이어 적고, 이름은 Airtable의 `name`과 같게 합니다 |

## 준비 확인

2026-12-22에 서비스마다 한 번씩 실제로 호출해 확인했습니다. 연동 코드 없이 계정만 확인한 것이라 T1~T8 증빙은 아닙니다.

| 서비스 | 조회 | 쓰기 | 취소 |
|---|---|---|---|
| Google Calendar | [x] 일정 조회 | [x] 종일 일정 등록 | [x] 그 일정 삭제 |
| Airtable | [x] 직원 목록 | [x] 차감 기록 추가 | [x] 그 기록 삭제, `balance` 복구 확인 |
| Slack | - | [x] 메시지 전송 | 되돌릴 수 없음 |

## 참고한 문서

- Google: [인증 정보 만들기](https://developers.google.com/workspace/guides/create-credentials), [서비스 계정 키](https://docs.cloud.google.com/iam/docs/keys-create-delete), [캘린더 공유](https://support.google.com/calendar/answer/37082), [일정 등록 API](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert)
- Airtable: [범위](https://airtable.com/developers/web/api/scopes), [호출 한도](https://support.airtable.com/docs/managing-api-call-limits-in-airtable)
- Slack: [앱 만들기](https://docs.slack.dev/app-management/quickstart-app-settings/), [메시지 보내기](https://docs.slack.dev/reference/methods/chat.postMessage/)
