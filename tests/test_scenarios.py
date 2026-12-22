"""발제문의 T1~T8. 예상 결과는 docs/test-plan.md에 있습니다.

여기서는 가짜 도구를 씁니다. T1, T2, T4, T5와 T7의 변경·보상은 실제 서비스 증빙이 따로 필요합니다.
"""

import pytest

from leave.service import LeaveService
from leave.tools.fake import fake_tools

PAYLOAD = {"event_id": "e-1", "employee": "kim", "text": "2027-01-04부터 2027-01-05까지 쉬겠습니다"}


@pytest.fixture
def tools():
    return fake_tools()


@pytest.fixture
def service(tools):
    return LeaveService(tools)


def assert_unchanged(tools):
    assert tools.calendar.events == {}
    assert tools.ledger.balances == {"kim": 15, "lee": 1}
    assert tools.notify.messages == []


def test_t1_approve(service, tools):
    state = service.submit(PAYLOAD)
    assert state["status"] == "WAITING_APPROVAL"
    assert_unchanged(tools)

    state = service.decide(state["run_id"], approved=True, approver="manager")
    assert state["status"] == "SUCCEEDED"
    assert state["completed_steps"] == ["calendar", "ledger", "notify"]
    assert tools.calendar.find_event(state["run_id"]) == state["calendar_event_id"]
    assert tools.ledger.get_balance("kim") == 13
    assert len(tools.notify.messages) == 1


def test_t2_reject(service, tools):
    state = service.submit(PAYLOAD)
    state = service.decide(state["run_id"], approved=False, approver="manager")
    assert state["status"] == "REJECTED"
    assert_unchanged(tools)


@pytest.mark.skip(reason="A: LLM 추출을 붙인 뒤 작성")
def test_t3_invalid_input_or_llm_output(): ...


@pytest.mark.skip(reason="C: 중복 신청 차단을 만든 뒤 작성")
def test_t4_same_event_again(): ...


@pytest.mark.skip(reason="A: 승인자 권한 확인을 만든 뒤 작성")
def test_t5_duplicate_and_unauthorized_approval(): ...


@pytest.mark.skip(reason="C: 응답 지연 처리를 만든 뒤 작성")
def test_t6_api_error_or_timeout(): ...


@pytest.mark.skip(reason="C: 보상 실행을 만든 뒤 작성")
def test_t7_compensation_succeeds(): ...


@pytest.mark.skip(reason="C: 보상 실행을 만든 뒤 작성")
def test_t8_compensation_fails(): ...
