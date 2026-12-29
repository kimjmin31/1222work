"""도구가 성공했다고 답해도 다시 조회해서 맞을 때만 성공으로 끝냅니다."""

import pytest

from leave.service import LeaveService
from leave.tools.base import ToolError
from leave.tools.fake import fake_extractor, fake_tools


def unreachable(run_id):
    raise ToolError("조회 실패")


@pytest.mark.parametrize(
    "tool, method, answer",
    [
        ("calendar", "find_event", lambda run_id: None),
        ("calendar", "find_event", lambda run_id: "다른 일정"),
        ("calendar", "find_event", unreachable),
        ("ledger", "is_deducted", lambda run_id: False),
        ("ledger", "is_deducted", unreachable),
    ],
)
def test_unconfirmed_result_is_not_success(monkeypatch, tool, method, answer):
    tools = fake_tools()
    monkeypatch.setattr(getattr(tools, tool), method, answer)
    service = LeaveService(tools, fake_extractor)
    state = service.submit({"event_id": "e-1", "employee": "kim", "text": "2027-01-04부터 2027-01-05까지"})
    state = service.decide(state["run_id"], approved=True, approver="manager")
    assert state["status"] == "MANUAL_REQUIRED"
    assert state["error"].startswith(f"verify: {tool}")
    assert state["completed_steps"] == ["calendar", "ledger"]
    assert tools.notify.messages == []
