"""Google Calendar 연동. 실제로 호출하지 않고, 보내는 내용과 응답 처리를 확인합니다."""

import pytest
import requests
from google.auth.exceptions import RefreshError

from leave.tools.base import ToolError
from leave.tools.google_calendar import GoogleCalendar
from stub_session import StubSession

RUN_ID = "0b9f6c1e-1111-4222-8333-444455556666"
EVENT_ID = "0b9f6c1e111142228333444455556666"
URL = "https://www.googleapis.com/calendar/v3/calendars/team%40group.calendar.google.com/events"


def calendar(*replies):
    session = StubSession(*replies)
    return GoogleCalendar(session, "team@group.calendar.google.com"), session


def create(cal, kind="휴가", start="2027-01-04", end="2027-01-05", hours=None):
    return cal.create_event(RUN_ID, "kim", kind, start, end, hours)


def test_all_day_event_ends_the_day_after():
    cal, session = calendar((200, {"id": EVENT_ID}))
    assert create(cal, end="2027-01-31") == EVENT_ID
    method, url, kwargs = session.calls[0]
    assert (method, url) == ("POST", URL)
    assert kwargs["json"] == {
        "id": EVENT_ID,
        "summary": "kim 휴가",
        "start": {"date": "2027-01-04"},
        "end": {"date": "2027-02-01"},
    }
    assert kwargs["timeout"] == 10


def test_half_day_event_uses_korean_time():
    cal, session = calendar((200, {"id": EVENT_ID}))
    create(cal, "오전 반차", end="2027-01-04", hours=("09:00", "14:00"))
    body = session.calls[0][2]["json"]
    assert body["start"] == {"dateTime": "2027-01-04T09:00:00", "timeZone": "Asia/Seoul"}
    assert body["end"] == {"dateTime": "2027-01-04T14:00:00", "timeZone": "Asia/Seoul"}


def test_duplicate_id_returns_the_existing_event():
    cal, session = calendar((409, {}), (200, {"id": EVENT_ID, "status": "confirmed"}))
    assert create(cal) == EVENT_ID
    assert [c[0] for c in session.calls] == ["POST", "GET"]


def test_duplicate_id_of_a_deleted_event_fails():
    cal, _ = calendar((409, {}), (200, {"id": EVENT_ID, "status": "cancelled"}))
    with pytest.raises(ToolError, match="409"):
        create(cal)


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ((200, {"id": EVENT_ID, "status": "confirmed"}), EVENT_ID),
        ((200, {"id": EVENT_ID, "status": "cancelled"}), None),
        ((404, {}), None),
    ],
)
def test_find_event(reply, expected):
    cal, session = calendar(reply)
    assert cal.find_event(RUN_ID) == expected
    assert session.calls[0][:2] == ("GET", f"{URL}/{EVENT_ID}")


@pytest.mark.parametrize("status", [204, 410])
def test_delete_accepts_deleted_and_already_deleted(status):
    cal, session = calendar((status, None))
    cal.delete_event(EVENT_ID)
    assert session.calls[0][:2] == ("DELETE", f"{URL}/{EVENT_ID}")


def test_delete_of_unknown_event_is_not_a_success():
    cal, _ = calendar((404, {}))
    with pytest.raises(ToolError, match="404"):
        cal.delete_event(EVENT_ID)


@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_http_error_becomes_tool_error(status):
    cal, _ = calendar((status, {}), (status, {}), (status, {}))
    for call in (lambda: create(cal), lambda: cal.find_event(RUN_ID), lambda: cal.delete_event(EVENT_ID)):
        with pytest.raises(ToolError, match=str(status)):
            call()


@pytest.mark.parametrize("error", [requests.Timeout("secret"), RefreshError("secret")])
def test_connection_error_becomes_tool_error_without_details(error):
    cal, _ = calendar(error)
    with pytest.raises(ToolError) as caught:
        create(cal)
    assert "secret" not in str(caught.value)
    assert type(error).__name__ in str(caught.value)
