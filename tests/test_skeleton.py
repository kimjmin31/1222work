"""기본 틀의 안전장치. T1~T8을 대신하지 않습니다."""

import pytest

from leave.service import LeaveService, NotWaitingError
from leave.tools.base import ToolError
from leave.tools.fake import fake_extractor, fake_tools

PAYLOAD = {"event_id": "e-1", "employee": "kim", "text": "2027-01-04부터 2027-01-05까지 쉬겠습니다"}


def fail(*args):
    raise ToolError("일부러 낸 오류")


@pytest.mark.parametrize(
    "payload",
    [
        {"event_id": "e-1", "employee": "kim"},
        {**PAYLOAD, "text": "다음 주에 쉴게요"},
        {**PAYLOAD, "text": "2027-01-05부터 2027-01-04까지"},
        {**PAYLOAD, "employee": "없는 사람"},
    ],
)
def test_bad_request_stops_before_approval(payload):
    tools = fake_tools()
    state = LeaveService(tools, fake_extractor).submit(payload)
    assert state["status"] == "FAILED"
    assert state["error"]
    assert tools.calendar.events == {}


def test_insufficient_balance_changes_nothing():
    tools = fake_tools()
    service = LeaveService(tools, fake_extractor)
    state = service.submit({**PAYLOAD, "employee": "lee"})
    state = service.decide(state["run_id"], approved=True, approver="manager")
    assert state["status"] == "FAILED"
    assert tools.calendar.events == {}
    assert tools.ledger.get_balance("lee") == 1


def test_decided_or_unknown_run_is_refused():
    tools = fake_tools()
    service = LeaveService(tools, fake_extractor)
    run_id = service.submit(PAYLOAD)["run_id"]
    service.decide(run_id, approved=True, approver="manager")
    for target in (run_id, "unknown"):
        with pytest.raises(NotWaitingError):
            service.decide(target, approved=True, approver="manager")
    assert len(tools.calendar.events) == 1
    assert tools.ledger.get_balance("kim") == 13


@pytest.mark.parametrize(
    "tool, method, done, status",
    [
        # 캘린더, 연차가 실패하면 되돌립니다. Slack만 실패하면 휴가는 유지하고 사람에게 넘깁니다 (docs/policy.md).
        ("calendar", "create_event", [], "COMPENSATED"),
        ("ledger", "deduct", ["calendar"], "COMPENSATED"),
        ("notify", "send", ["calendar", "ledger"], "MANUAL_REQUIRED"),
    ],
)
def test_failed_change_is_undone_or_goes_to_a_person(monkeypatch, tool, method, done, status):
    tools = fake_tools()
    monkeypatch.setattr(getattr(tools, tool), method, fail)
    service = LeaveService(tools, fake_extractor)
    state = service.submit(PAYLOAD)
    state = service.decide(state["run_id"], approved=True, approver="manager")
    assert state["status"] == status
    assert state["completed_steps"] == done
    assert tool in state["error"]
