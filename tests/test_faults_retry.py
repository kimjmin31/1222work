"""A의 실패 장치와 C의 재시도를 serve.py와 같은 순서(도구 → 실패 장치 → 재시도)로 묶어 T6~T8을 시험합니다. 담당: C

화면에서 FAULT_AT을 켜고 시연할 때와 같은 결과가 나와야 합니다.
"""

import pytest

from leave.faults import Faults, with_faults
from leave.retry import classify, with_retry
from leave.service import LeaveService
from leave.tools.fake import fake_extractor, fake_tools

PAYLOAD = {"event_id": "e-1", "employee": "kim", "text": "2027-01-04부터 2027-01-05까지 쉬겠습니다"}


def run(spots, mode="once"):
    tools = fake_tools()
    sleeps = []
    service = LeaveService(with_retry(with_faults(tools, Faults(frozenset(spots), mode)), sleeps.append), fake_extractor)
    run_id = service.submit(PAYLOAD)["run_id"]
    state = service.decide(run_id, approved=True, approver="manager")
    return state, tools, sleeps


def test_t6_calendar_timeout_is_found_and_continues():
    state, tools, sleeps = run({"calendar_timeout"})
    assert state["status"] == "SUCCEEDED"
    assert len(tools.calendar.events) == 1  # 다시 등록하지 않음
    assert tools.ledger.balances["kim"] == 13
    assert len(tools.notify.messages) == 1
    assert sleeps == [1]  # 한 번 쉬고 조회해서 이미 등록된 것을 확인


def test_t6_calendar_timeout_always_is_still_one_event():
    state, tools, _ = run({"calendar_timeout"}, mode="always")
    # 매번 응답이 끊겨도 첫 재시도 전에 조회로 등록된 것을 찾으므로 이어서 진행합니다.
    assert state["status"] == "SUCCEEDED"
    assert len(tools.calendar.events) == 1


def test_t7_deduct_fault_is_compensated_without_retry():
    state, tools, sleeps = run({"ledger_deduct"})
    assert state["status"] == "COMPENSATED"
    assert tools.calendar.events == {}
    assert tools.ledger.balances["kim"] == 15
    assert tools.notify.messages == []
    assert sleeps == []  # 다시 시도하지 않는 실패


def test_t8_delete_fault_goes_to_a_person():
    state, tools, _ = run({"ledger_deduct", "calendar_delete"})
    assert state["status"] == "MANUAL_REQUIRED"
    assert "일정 삭제 실패" in state["error"] and "남은 일:" in state["error"]
    assert len(tools.calendar.events) == 1  # 일정이 남음
    assert tools.ledger.balances["kim"] == 15
    assert tools.notify.messages == []


@pytest.mark.parametrize("spot, retry", [("calendar_timeout", True), ("ledger_deduct", False), ("calendar_delete", False)])
def test_fault_errors_say_whether_to_retry(spot, retry):
    tools = with_faults(fake_tools(), Faults(frozenset({spot}), "always"))
    calls = {
        "calendar_timeout": lambda: tools.calendar.create_event("r-1", "kim", "휴가", "2027-01-04", "2027-01-05", None),
        "ledger_deduct": lambda: tools.ledger.deduct("r-1", "kim", 2),
        "calendar_delete": lambda: tools.calendar.delete_event("event-r-1"),
    }
    with pytest.raises(Exception) as caught:
        calls[spot]()
    assert classify(caught.value, "calendar").retry is retry
