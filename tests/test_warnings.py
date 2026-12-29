"""승인자에게 보여 주는 경고: 같은 기간의 다른 신청, 지난 날짜. 막지 않고 알리기만 합니다 (docs/policy.md)."""

import pytest

from leave.service import LeaveService
from leave.store import RunStore
from leave.tools.base import ToolError
from leave.tools.fake import fake_extractor, fake_tools

JAN_4_5 = "2027-01-04부터 2027-01-05까지"


@pytest.fixture
def service():
    return LeaveService(fake_tools(), fake_extractor)


def submit(service, event_id, text=JAN_4_5, employee="kim"):
    return service.submit({"event_id": event_id, "employee": employee, "text": text})["run_id"]


def warned(service, run_id, word):
    return any(word in risk for risk in service.pending(run_id)["risks"])


def test_both_waiting_requests_warn_whichever_is_opened_first(service):
    first, second = submit(service, "a"), submit(service, "b", "2027-01-05부터 2027-01-06까지")
    assert warned(service, first, "같은 기간") and warned(service, second, "같은 기간")


def test_already_approved_leave_warns(service):
    service.decide(submit(service, "a"), True, "manager")
    assert warned(service, submit(service, "b"), "같은 기간")


def test_rejected_or_other_dates_or_other_people_do_not_warn(service):
    service.decide(submit(service, "a"), False, "manager")
    submit(service, "b", "2027-01-06부터 2027-01-07까지")
    submit(service, "c", employee="lee")
    assert not warned(service, submit(service, "d"), "같은 기간")


def test_morning_and_afternoon_of_one_day_do_not_overlap(service):
    submit(service, "a", "2027-01-04 오전 반차")
    assert not warned(service, submit(service, "b", "2027-01-04 오후 반차"), "같은 기간")
    assert warned(service, submit(service, "c", "2027-01-04 오전 반차"), "같은 기간")


def test_past_dates_warn_but_can_still_be_approved(service):
    run_id = submit(service, "a", "2020-01-06부터 2020-01-07까지")
    assert warned(service, run_id, "지난 날짜")
    assert service.decide(run_id, True, "manager")["status"] == "SUCCEEDED"
    assert not warned(service, submit(service, "b"), "지난 날짜")


def test_waiting_request_shows_the_balance_after_another_approval(service):
    first, second = submit(service, "a"), submit(service, "b", "2027-01-11부터 2027-01-12까지")
    other = submit(service, "c", employee="lee")
    before, others = service.pending(second)["balance"], service.pending(other)["balance"]
    service.decide(first, True, "manager")
    assert service.pending(second)["balance"] == before - 2
    assert service.pending(other)["balance"] == others


def test_shortage_warning_follows_the_current_balance(service):
    first, second = submit(service, "a"), submit(service, "b", "2027-01-11부터 2027-01-12까지")
    service.tools.ledger.balances["kim"] = 3
    assert not warned(service, second, "부족")
    service.decide(first, True, "manager")
    assert warned(service, second, "부족")


def test_failed_balance_lookup_keeps_the_old_number_and_the_approval(service, monkeypatch):
    first, second = submit(service, "a"), submit(service, "b", "2027-01-11부터 2027-01-12까지")
    before, read, calls = service.pending(second)["balance"], service.tools.ledger.get_balance, []

    def only_first_read(employee):
        calls.append(employee)
        if len(calls) > 1:
            raise ToolError("Airtable GET: 503")
        return read(employee)

    monkeypatch.setattr(service.tools.ledger, "get_balance", only_first_read)
    assert service.decide(first, True, "manager")["status"] == "SUCCEEDED"
    assert len(calls) == 2
    assert service.pending(second)["balance"] == before


def test_balance_is_read_again_after_a_restart(tmp_path):
    tools, path = fake_tools(), str(tmp_path / "leave.sqlite")
    waiting = submit(LeaveService(tools, fake_extractor, RunStore(path)), "a")
    tools.ledger.balances["kim"] = 4
    restarted = LeaveService(tools, fake_extractor, RunStore(path))
    restarted.recover()
    assert restarted.pending(waiting)["balance"] == 4
