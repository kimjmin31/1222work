"""발제문의 T1~T8. 예상 결과는 docs/test-plan.md에 있습니다.

여기서는 가짜 도구를 씁니다. T1, T2, T4, T5와 T7의 변경·보상은 실제 서비스 증빙이 따로 필요합니다.
"""

from concurrent.futures import ThreadPoolExecutor
from time import sleep

import pytest
from fastapi.testclient import TestClient

from leave.api import create_app
from leave.extract import MAX_ATTEMPTS, Extraction
from leave.service import LeaveService
from leave.tools.fake import fake_extractor, fake_tools

PAYLOAD = {"event_id": "e-1", "employee": "kim", "text": "2027-01-04부터 2027-01-05까지 쉬겠습니다"}


@pytest.fixture
def tools():
    return fake_tools()


@pytest.fixture
def service(tools):
    return LeaveService(tools, fake_extractor)


@pytest.fixture
def api(service):
    return TestClient(create_app(service, "manager", "right-token"))


def send_decision(api, run_id, token="right-token", approved=True):
    return api.post(
        f"/requests/{run_id}/decision", json={"approved": approved}, headers={"Authorization": f"Bearer {token}"}
    )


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


def test_t2_reject(service, tools, api):
    run_id = service.submit(PAYLOAD)["run_id"]
    response = send_decision(api, run_id, approved=False)
    assert response.status_code == 200
    assert response.json()["status"] == "REJECTED"
    assert service.get(run_id)["approver"] == "manager"
    assert_unchanged(tools)


def test_t3_invalid_input(tools):
    calls = []
    state = LeaveService(tools, calls.append).submit({"event_id": "e-1", "employee": "kim"})
    assert state["status"] == "FAILED"
    assert calls == []
    assert_unchanged(tools)


def test_t3_invalid_llm_output(tools):
    calls = []

    def broken_llm(text):
        calls.append(text)
        return Extraction.model_validate({"kind": "휴가", "start": "다음 주", "end": "2027-01-05", "reason": ""})

    state = LeaveService(tools, broken_llm).submit(PAYLOAD)
    assert state["status"] == "FAILED"
    assert state["llm_attempts"] == len(calls) == MAX_ATTEMPTS
    assert_unchanged(tools)


@pytest.mark.skip(reason="C: 중복 신청 차단을 만든 뒤 작성")
def test_t4_same_event_again(): ...


def assert_changed_once(tools):
    assert len(tools.calendar.events) == 1
    assert tools.ledger.balances["kim"] == 13
    assert len(tools.notify.messages) == 1


def test_t5_1_same_approval_again(service, tools, api):
    run_id = service.submit(PAYLOAD)["run_id"]
    assert send_decision(api, run_id).status_code == 200
    assert send_decision(api, run_id).status_code == 409
    assert service.get(run_id)["status"] == "SUCCEEDED"
    assert_changed_once(tools)


def test_t5_1_same_approval_at_once(service, tools, api, monkeypatch):
    create_event = tools.calendar.create_event

    def slow_create_event(*args):
        sleep(0.1)
        return create_event(*args)

    monkeypatch.setattr(tools.calendar, "create_event", slow_create_event)
    run_id = service.submit(PAYLOAD)["run_id"]
    with ThreadPoolExecutor(5) as pool:
        codes = list(pool.map(lambda _: send_decision(api, run_id).status_code, range(5)))
    assert sorted(codes) == [200, 409, 409, 409, 409]
    assert_changed_once(tools)


def test_t5_2_unauthorized_approval(service, tools, api):
    run_id = service.submit(PAYLOAD)["run_id"]
    assert send_decision(api, run_id, token="wrong-token").status_code == 401
    no_token = api.post(f"/requests/{run_id}/decision", json={"approved": True, "approver": "manager"})
    assert no_token.status_code == 401
    assert service.get(run_id)["status"] == "WAITING_APPROVAL"
    assert_unchanged(tools)


@pytest.mark.skip(reason="C: 응답 지연 처리를 만든 뒤 작성")
def test_t6_api_error_or_timeout(): ...


@pytest.mark.skip(reason="C: 보상 실행을 만든 뒤 작성")
def test_t7_compensation_succeeds(): ...


@pytest.mark.skip(reason="C: 보상 실행을 만든 뒤 작성")
def test_t8_compensation_fails(): ...
