"""승인자에게 보여 주는 경고: 같은 기간의 다른 신청, 지난 날짜. 막지 않고 알리기만 합니다 (docs/policy.md)."""

import pytest

from leave.service import LeaveService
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
    submit(service, "c", employee="park")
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
