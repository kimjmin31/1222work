from fastapi.testclient import TestClient

from leave.api import create_app
from leave.service import LeaveService
from leave.tools.fake import fake_extractor, fake_tools

AUTH = {"Authorization": "Bearer right-token"}


def submit(text, employee="kim"):
    service = LeaveService(fake_tools(), fake_extractor)
    state = service.submit({"event_id": "e-1", "employee": employee, "text": text})
    return TestClient(create_app(service, "manager", "right-token")), state["run_id"]


def test_approver_sees_what_will_change():
    api, run_id = submit("2027-01-08부터 2027-01-11까지", employee="lee")
    approval = api.get(f"/requests/{run_id}", headers=AUTH).json()["approval"]
    assert (approval["days"], approval["balance"]) == (2, 1)
    assert approval["planned"] == ["캘린더 등록", "연차 차감", "Slack 알림"]
    assert len(approval["risks"]) == 2


def test_weekend_only_request_never_reaches_approval():
    api, run_id = submit("2027-01-09부터 2027-01-10까지")
    body = api.get(f"/requests/{run_id}", headers=AUTH).json()
    assert body["status"] == "FAILED"
    assert body["approval"] is None
    assert api.post(f"/requests/{run_id}/decision", json={"approved": True}, headers=AUTH).status_code == 409


def test_unknown_request_and_missing_token():
    api, run_id = submit("2027-01-04")
    assert api.get("/requests/unknown", headers=AUTH).status_code == 404
    assert api.get(f"/requests/{run_id}").status_code == 401
