"""반차는 휴가와 같은 흐름을 쓰고, 시간과 차감 일수만 다릅니다."""

import pytest

from leave.service import LeaveService
from leave.tools.fake import fake_extractor, fake_tools


def submit(text):
    tools = fake_tools()
    service = LeaveService(tools, fake_extractor)
    return tools, service, service.submit({"event_id": "e-1", "employee": "kim", "text": text})


@pytest.mark.parametrize("kind, start, end", [("오전 반차", "09:00", "14:00"), ("오후 반차", "14:00", "18:00")])
def test_half_day_is_approved_with_hours(kind, start, end):
    tools, service, state = submit(f"2027-01-08 {kind} 쓰겠습니다")
    approval = service.pending(state["run_id"])
    assert (approval["kind"], approval["hours"], approval["days"]) == (kind, [start, end], 0.5)  # 저장하면서 목록이 됩니다

    state = service.decide(state["run_id"], approved=True, approver="manager")
    assert state["status"] == "SUCCEEDED"
    event = tools.calendar.events[state["calendar_event_id"]]
    assert (event["kind"], event["start"], event["end"], event["hours"]) == (kind, "2027-01-08", "2027-01-08", (start, end))
    assert tools.ledger.get_balance("kim") == 14.5
    assert tools.notify.messages == [f"kim {kind} 승인: 2027-01-08 {start}~{end} (0.5일)"]


def test_full_day_has_no_hours():
    tools, service, state = submit("2027-01-04부터 2027-01-05까지 쉬겠습니다")
    service.decide(state["run_id"], approved=True, approver="manager")
    assert [event["hours"] for event in tools.calendar.events.values()] == [None]
    assert tools.notify.messages == ["kim 휴가 승인: 2027-01-04 ~ 2027-01-05 (2일)"]


@pytest.mark.parametrize(
    "text",
    [
        "2027-01-08 반차 쓰겠습니다",  # 오전인지 오후인지 모름
        "2027-01-09 오전 반차 쓰겠습니다",  # 토요일
        "2027-01-07부터 2027-01-08까지 오전 반차 쓰겠습니다",  # 이틀
    ],
)
def test_unclear_half_day_stops_before_approval(text):
    tools, _, state = submit(text)
    assert state["status"] == "FAILED"
    assert state["error"]
    assert tools.calendar.events == {}
