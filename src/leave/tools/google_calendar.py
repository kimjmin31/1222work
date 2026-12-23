"""Google Calendar 연동. 담당: B

일정 ID를 run_id로 만들어, 같은 신청이 두 번 등록되지 않고 응답이 끊겨도 조회할 수 있게 합니다.
다시 시도하는 일은 여기서 하지 않습니다 (담당: C).
"""

import os
from datetime import date, timedelta
from urllib.parse import quote

import requests
from dotenv import load_dotenv
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.service_account import Credentials

from leave.tools.base import ToolError

SCOPE = "https://www.googleapis.com/auth/calendar.events"
TIMEOUT = 10  # 초 (docs/policy.md)


class GoogleCalendar:
    def __init__(self, session: requests.Session, calendar_id: str):
        self._session = session
        self._url = f"https://www.googleapis.com/calendar/v3/calendars/{quote(calendar_id, safe='')}/events"

    def find_event(self, run_id):
        response = self._call("GET", f"/{_event_id(run_id)}", allow=(404,))
        # 삭제한 일정도 한동안 cancelled 상태로 조회됩니다.
        if response.status_code == 404 or response.json()["status"] == "cancelled":
            return None
        return response.json()["id"]

    def create_event(self, run_id, employee, kind, start, end, hours):
        if hours:
            begin = {"dateTime": f"{start}T{hours[0]}:00", "timeZone": "Asia/Seoul"}
            finish = {"dateTime": f"{end}T{hours[1]}:00", "timeZone": "Asia/Seoul"}
        else:
            begin = {"date": start}
            # Google은 종료일을 일정에 포함하지 않으므로 하루 뒤를 보냅니다.
            finish = {"date": (date.fromisoformat(end) + timedelta(days=1)).isoformat()}
        body = {"id": _event_id(run_id), "summary": f"{employee} {kind}", "start": begin, "end": finish}
        response = self._call("POST", "", allow=(409,), json=body)
        if response.status_code == 409:
            existing = self.find_event(run_id)
            if existing is None:
                raise ToolError("Google Calendar POST: 409, 이미 삭제한 일정과 ID가 같습니다")
            return existing
        return response.json()["id"]

    def delete_event(self, event_id):
        self._call("DELETE", f"/{event_id}", allow=(410,))  # 410: 이미 삭제된 일정

    def _call(self, method, path, allow=(), **kwargs):
        try:
            response = self._session.request(method, self._url + path, timeout=TIMEOUT, **kwargs)
        except (requests.RequestException, GoogleAuthError) as e:
            # 오류 문구에 캘린더 주소나 계정이 섞일 수 있어 종류만 남깁니다.
            raise ToolError(f"Google Calendar {method}: {type(e).__name__}") from e
        if not response.ok and response.status_code not in allow:
            raise ToolError(f"Google Calendar {method}: {response.status_code}")
        return response


def _event_id(run_id: str) -> str:
    return run_id.replace("-", "")  # 일정 ID에는 소문자 a~v와 숫자만 쓸 수 있습니다


def calendar_from_env() -> GoogleCalendar:
    load_dotenv(override=True)  # 컴퓨터에 남아 있는 예전 환경 변수보다 .env를 우선합니다
    credentials = Credentials.from_service_account_file(os.environ["GOOGLE_SERVICE_ACCOUNT_FILE"], scopes=[SCOPE])
    return GoogleCalendar(AuthorizedSession(credentials), os.environ["GOOGLE_CALENDAR_ID"])
