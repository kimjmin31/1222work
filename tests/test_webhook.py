import json

import pytest
from fastapi.testclient import TestClient

from leave.api import create_app
from leave.service import LeaveService
from leave.tools.fake import fake_extractor, fake_tools
from leave.webhook import add_webhook, sign

SECRET = "right-secret"
REQUEST = {"event_id": "e-1", "employee": "kim", "text": "2027-01-04부터 2027-01-05까지"}


@pytest.fixture
def server():
    service = LeaveService(fake_tools(), fake_extractor)
    app = create_app(service, "manager", "token")
    add_webhook(app, service, SECRET)
    service.submitted = []
    submit = service.submit
    service.submit = lambda payload: service.submitted.append(payload) or submit(payload)
    return TestClient(app), service


def post(api, body: bytes, signature):
    headers = {} if signature is None else {"X-Signature": signature}
    return api.post("/webhooks/leave", content=body, headers=headers)


def test_signed_request_waits_for_approval(server):
    api, service = server
    body = json.dumps(REQUEST).encode()
    response = post(api, body, sign(SECRET, body))
    assert response.status_code == 200
    assert response.json() == {"run_id": response.json()["run_id"], "status": "WAITING_APPROVAL"}
    assert service.get(response.json()["run_id"])["payload"] == REQUEST


@pytest.mark.parametrize("signature", [None, "", "sha256=00", sign("wrong", json.dumps(REQUEST).encode()), "é".encode()])
def test_missing_or_wrong_signature_starts_nothing(server, signature):
    api, service = server
    assert post(api, json.dumps(REQUEST).encode(), signature).status_code == 401
    assert service.submitted == []


def test_changed_body_is_rejected(server):
    api, service = server
    signature = sign(SECRET, json.dumps(REQUEST).encode())
    changed = json.dumps(REQUEST | {"employee": "lee"}).encode()
    assert post(api, changed, signature).status_code == 401
    assert service.submitted == []


@pytest.mark.parametrize("body", [b"not json", b"[]", b"\xff"])
def test_body_that_is_not_a_json_object(server, body):
    api, service = server
    assert post(api, body, sign(SECRET, body)).status_code == 400
    assert service.submitted == []


def test_missing_field_is_recorded_as_failed(server):
    api, _ = server
    body = json.dumps({"event_id": "e-1", "employee": "kim"}).encode()
    assert post(api, body, sign(SECRET, body)).json()["status"] == "FAILED"


def test_empty_secret_is_refused(server):
    api, service = server
    with pytest.raises(ValueError):
        add_webhook(api.app, service, "")
