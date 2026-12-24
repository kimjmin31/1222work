"""발제문의 T1~T8. 예상 결과는 docs/test-plan.md에 있습니다.

여기서는 가짜 도구를 씁니다. T1, T2, T4, T5와 T7의 변경·보상은 실제 서비스 증빙이 따로 필요합니다.
"""

from concurrent.futures import ThreadPoolExecutor
from time import sleep

import pytest
from fastapi.testclient import TestClient

from leave.api import create_app
from leave.compensate import compensate
from leave.extract import MAX_ATTEMPTS, Extraction
from leave.retry import with_retry
from leave.service import LeaveService
from leave.tools.base import ToolError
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


def assert_changed_once(tools):
    assert len(tools.calendar.events) == 1
    assert tools.ledger.balances["kim"] == 13
    assert len(tools.notify.messages) == 1


def test_t4_same_event_again(service, tools):
    first = service.submit(PAYLOAD)
    again = service.submit(PAYLOAD)
    assert again["run_id"] == first["run_id"]
    assert again["status"] == "WAITING_APPROVAL"
    assert service.run_ids == [first["run_id"]]

    service.decide(first["run_id"], approved=True, approver="manager")
    after = service.submit(PAYLOAD)  # T1이 끝난 뒤 같은 신청이 또 옴
    assert after["run_id"] == first["run_id"]
    assert after["status"] == "SUCCEEDED"
    assert_changed_once(tools)


def test_t4_same_event_at_once(tools):
    calls = []

    def slow_extractor(text):
        calls.append(text)
        sleep(0.1)
        return fake_extractor(text)

    service = LeaveService(tools, slow_extractor)
    with ThreadPoolExecutor(5) as pool:
        states = list(pool.map(lambda _: service.submit(PAYLOAD), range(5)))
    assert len({s["run_id"] for s in states}) == 1
    assert {s["status"] for s in states} == {"WAITING_APPROVAL"}
    assert len(calls) == 1
    assert len(service.run_ids) == 1


def test_t4_different_events_are_separate(service):
    first = service.submit(PAYLOAD)
    second = service.submit(PAYLOAD | {"event_id": "e-2"})
    assert first["run_id"] != second["run_id"]


def test_t4_without_event_id_still_fails(service, tools):
    payload = {k: v for k, v in PAYLOAD.items() if k != "event_id"}
    assert service.submit(payload)["status"] == "FAILED"
    assert service.submit(payload)["status"] == "FAILED"
    assert_unchanged(tools)


def test_t4_unexpected_error_can_be_sent_again(tools):
    calls = []

    def flaky_extractor(text):
        calls.append(text)
        if len(calls) == 1:
            raise RuntimeError("예상하지 못한 오류")
        return fake_extractor(text)

    service = LeaveService(tools, flaky_extractor)
    with pytest.raises(RuntimeError):
        service.submit(PAYLOAD)
    assert service.submit(PAYLOAD)["status"] == "WAITING_APPROVAL"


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


def no_answer_after(method, message):
    """실제로 처리한 뒤 응답만 끊긴 것처럼 만듭니다."""

    def call(*args):
        call.calls += 1
        method(*args)
        raise ToolError(message)

    call.calls = 0
    return call


@pytest.fixture
def retry_service(tools):
    sleeps = []
    service = LeaveService(with_retry(tools, sleeps.append), fake_extractor)
    service.sleeps = sleeps
    return service


def test_t6_lost_response_continues(retry_service, tools):
    # 일정은 등록됐는데 응답만 끊김 → 조회로 확인하고 이어서 SUCCEEDED
    tools.calendar.create_event = no_answer_after(tools.calendar.create_event, "Google Calendar POST: ReadTimeout")
    run_id = retry_service.submit(PAYLOAD)["run_id"]
    state = retry_service.decide(run_id, approved=True, approver="manager")
    assert state["status"] == "SUCCEEDED"
    assert state["calendar_event_id"] == f"event-{run_id}"
    assert tools.calendar.create_event.calls == 1  # 다시 등록하지 않음
    assert_changed_once(tools)


def test_t6_server_error_then_success(retry_service, tools):
    original = tools.ledger.deduct
    calls = []

    def fails_twice(*args):
        calls.append(args)
        if len(calls) <= 2:
            raise ToolError("Airtable PATCH: 503")
        return original(*args)

    tools.ledger.deduct = fails_twice
    run_id = retry_service.submit(PAYLOAD)["run_id"]
    assert retry_service.decide(run_id, approved=True, approver="manager")["status"] == "SUCCEEDED"
    assert retry_service.sleeps == [1, 2]
    assert_changed_once(tools)


def test_t6_keeps_failing_is_compensated(retry_service, tools, monkeypatch):
    monkeypatch.setattr(tools.ledger, "deduct", fail("Airtable PATCH: 500"))
    run_id = retry_service.submit(PAYLOAD)["run_id"]
    state = retry_service.decide(run_id, approved=True, approver="manager")
    assert state["status"] == "COMPENSATED"
    assert_unchanged(tools)


def test_t6_unknown_result_goes_to_a_person(retry_service, tools, monkeypatch):
    # 차감 응답이 끊기고 조회도 계속 실패 → 처리됐는지 모르므로 사람에게
    monkeypatch.setattr(tools.ledger, "deduct", no_answer_after(tools.ledger.deduct, "Airtable PATCH: ReadTimeout"))
    run_id = retry_service.submit(PAYLOAD)["run_id"]
    monkeypatch.setattr(tools.ledger, "is_deducted", fail("Airtable GET: 503"))
    state = retry_service.decide(run_id, approved=True, approver="manager")
    assert state["status"] == "MANUAL_REQUIRED"
    assert tools.ledger.deduct.calls == 1  # 모르는 채로 다시 차감하지 않음
    assert "처리 여부 조회 실패" in state["error"]
    assert "차감됐는지 확인하고, 차감됐으면" in state["error"]  # 남은 일
    assert tools.notify.messages == []


def test_t6_slack_timeout_keeps_leave(retry_service, tools, monkeypatch):
    monkeypatch.setattr(tools.notify, "send", fail("Slack: ReadTimeout"))
    run_id = retry_service.submit(PAYLOAD)["run_id"]
    state = retry_service.decide(run_id, approved=True, approver="manager")
    assert state["status"] == "MANUAL_REQUIRED"  # 휴가는 유지하고 알림만 사람이
    assert len(tools.calendar.events) == 1
    assert tools.ledger.balances["kim"] == 13
    assert retry_service.sleeps == []  # 다시 보내지 않음


def fail(message):
    def raise_error(*args):
        raise ToolError(message)

    return raise_error


def test_t7_compensation_succeeds(service, tools, monkeypatch):
    monkeypatch.setattr(tools.ledger, "deduct", fail("Airtable PATCH: 500"))
    run_id = service.submit(PAYLOAD)["run_id"]
    state = service.decide(run_id, approved=True, approver="manager")

    assert state["status"] == "COMPENSATED"
    assert state["error"].startswith("ledger: Airtable PATCH: 500")  # 첫 실패 이유가 남아 있음
    assert tools.calendar.find_event(run_id) is None  # 다시 조회해도 일정이 없음
    assert_unchanged(tools)


def test_t7_calendar_fails_nothing_to_undo(service, tools, monkeypatch):
    monkeypatch.setattr(tools.calendar, "create_event", fail("Google 500"))
    run_id = service.submit(PAYLOAD)["run_id"]
    state = service.decide(run_id, approved=True, approver="manager")
    assert state["status"] == "COMPENSATED"
    assert_unchanged(tools)


def run_until_deduct(tools):
    """일정 등록과 연차 차감까지 실제로 된 상태를 만듭니다. 응답이 끊겨 completed_steps에는 없는 경우입니다."""
    tools.calendar.create_event("r-1", "kim", "휴가", "2027-01-04", "2027-01-05", None)
    tools.ledger.deduct("r-1", "kim", 2)
    return {
        "run_id": "r-1",
        "payload": PAYLOAD,
        "status": "FAILED",
        "start": "2027-01-04",
        "end": "2027-01-05",
        "days": 2,
        "completed_steps": [],
        "error": "ledger: 응답 시간 초과",
    }


def test_t7_undoes_steps_whose_response_was_lost(tools):
    result = compensate(run_until_deduct(tools), tools)
    assert result["status"] == "COMPENSATED"
    assert_unchanged(tools)


def test_t7_does_not_restore_when_not_deducted(tools, monkeypatch):
    # 가짜 restore는 차감 기록이 없으면 연차를 늘린 뒤 오류를 냅니다. 부르지 않아야 합니다.
    state = run_until_deduct(tools)
    tools.ledger.restore("r-1", "kim", 2)  # 차감이 없던 상태로 준비
    monkeypatch.setattr(tools.ledger, "restore", fail("부르면 안 됨"))
    assert compensate(state, tools)["status"] == "COMPENSATED"
    assert_unchanged(tools)


def test_t8_compensation_fails(service, tools, monkeypatch):
    monkeypatch.setattr(tools.ledger, "deduct", fail("Airtable PATCH: 500"))
    monkeypatch.setattr(tools.calendar, "delete_event", fail("Google DELETE: 503"))
    run_id = service.submit(PAYLOAD)["run_id"]
    state = service.decide(run_id, approved=True, approver="manager")

    assert state["status"] == "MANUAL_REQUIRED"
    error = state["error"]
    assert error.startswith("ledger: Airtable PATCH: 500")  # 첫 실패 이유
    assert "일정 삭제 실패(Google DELETE: 503)" in error  # 되돌리기 실패
    assert f"event-{run_id}" in error and "2027-01-04~2027-01-05" in error  # 남은 일정
    assert "남은 일:" in error
    assert tools.calendar.find_event(run_id) == f"event-{run_id}"  # 일정은 남아 있음
    assert tools.ledger.balances["kim"] == 15  # 연차는 그대로
    assert tools.notify.messages == []


def test_t8_restore_fails(tools, monkeypatch):
    state = run_until_deduct(tools)
    monkeypatch.setattr(tools.ledger, "restore", fail("Airtable PATCH: 500"))
    result = compensate(state, tools)
    assert result["status"] == "MANUAL_REQUIRED"
    assert "연차 복원 실패" in result["error"]
    assert "되돌린 것: 일정 event-r-1 삭제" in result["error"]
    assert "차감 기록이 남아 있는지 확인" in result["error"]
    assert tools.calendar.events == {}
    assert tools.ledger.balances["kim"] == 13


def test_t8_cannot_check_is_manual(tools, monkeypatch):
    # 조회를 못 하면 되돌렸는지 알 수 없으므로 성공으로 보지 않습니다.
    state = run_until_deduct(tools)
    monkeypatch.setattr(tools.ledger, "is_deducted", fail("Airtable GET: 503"))
    result = compensate(state, tools)
    assert result["status"] == "MANUAL_REQUIRED"
    assert "연차 차감 여부 조회 실패" in result["error"]
    assert tools.ledger.balances["kim"] == 13  # 확인하지 못했으니 복원하지 않음


def test_t8_still_there_after_delete_is_manual(tools, monkeypatch):
    state = run_until_deduct(tools)
    monkeypatch.setattr(tools.calendar, "delete_event", lambda event_id: None)  # 삭제했다고 하지만 남아 있음
    result = compensate(state, tools)
    assert result["status"] == "MANUAL_REQUIRED"
    assert "삭제 후 다시 조회해도 일정이 남아 있습니다" in result["error"]
