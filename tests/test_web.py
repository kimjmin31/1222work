import pytest
from fastapi.testclient import TestClient

from leave.api import create_app
from leave.service import LeaveService
from leave.tools.fake import fake_extractor, fake_tools
from leave.web import _readable, add_page
from leave.webhook import add_webhook, sign

AUTH = {"Authorization": "Bearer right-token"}
FORM = {"employee": "kim", "text": "2027-01-04부터 2027-01-05까지"}


@pytest.fixture
def web():
    service = LeaveService(fake_tools(), fake_extractor)
    app = create_app(service, "manager", "right-token")
    add_webhook(app, service, "hook-secret")
    add_page(app, service, "manager", "right-token", "hook-secret", real=False)
    return TestClient(app)


def submit(web, form=FORM):
    signed = web.post("/web/sign", json=form).json()
    return web.post("/webhooks/leave", content=signed["body"], headers={"X-Signature": signed["signature"]}).json()


def requests(web):
    return web.get("/web/requests", headers=AUTH).json()


@pytest.mark.parametrize("path", ["/", "/approve", "/static/common.js", "/static/common.css"])
def test_pages_open_and_have_no_secret(web, path):
    page = web.get(path)
    assert page.status_code == 200
    assert "hook-secret" not in page.text and "right-token" not in page.text


def test_full_list_needs_the_approver_token(web):
    submit(web)
    for headers in ({}, {"Authorization": "Bearer wrong"}):
        assert web.get("/web/requests", headers=headers).status_code == 401


def test_applicant_sees_own_result_but_not_approval_details(web):
    run_id = submit(web)["run_id"]
    seen = web.get(f"/web/requests/{run_id}").json()
    assert (seen["status"], seen["days"]) == ("WAITING_APPROVAL", 2)
    assert not {"approval", "approver", "completed_steps"} & seen.keys()
    assert web.get("/web/requests/unknown").status_code == 404


def test_applicant_cannot_approve(web):
    run_id = submit(web)["run_id"]
    assert web.post(f"/requests/{run_id}/decision", json={"approved": True}).status_code == 401
    assert web.get(f"/web/requests/{run_id}").json()["status"] == "WAITING_APPROVAL"


def test_signed_form_passes_the_webhook_and_is_listed(web):
    created = submit(web)
    [item] = requests(web)
    assert item["run_id"] == created["run_id"]
    assert item["status"] == "WAITING_APPROVAL"
    assert (item["employee"], item["text"]) == (FORM["employee"], FORM["text"])
    assert item["approval"]["days"] == 2


def test_each_submission_is_a_new_event(web):
    submit(web)
    submit(web)
    assert len({item["run_id"] for item in requests(web)}) == 2


def test_result_is_listed_newest_first(web):
    first, second = submit(web), submit(web, FORM | {"text": "날짜 없음"})
    web.post(f"/requests/{first['run_id']}/decision", json={"approved": True}, headers=AUTH)
    newest, oldest = requests(web)
    assert (newest["run_id"], newest["status"]) == (second["run_id"], "FAILED")
    assert newest["error"]
    assert (oldest["status"], oldest["approver"], oldest["days"]) == ("SUCCEEDED", "manager", 2)
    assert oldest["completed_steps"] == ["calendar", "ledger", "notify"]


def test_request_without_employee_does_not_break_the_list(web):
    body = b'{"event_id": "e-1"}'
    web.post("/webhooks/leave", content=body, headers={"X-Signature": sign("hook-secret", body)})
    assert requests(web)[0]["status"] == "FAILED"


def test_applicant_error_has_no_internal_words():
    assert _readable("llm: 신청 문장에서 휴가 기간을 찾지 못했습니다") == "신청 문장에서 휴가 기간을 찾지 못했습니다"
    assert _readable("employee: string_type, text: missing") == "신청 내용을 확인해 주세요: 직원 이름, 신청 문장"
    assert _readable("ledger: Airtable PATCH: 503") == "ledger: Airtable PATCH: 503"
    assert _readable(None) is None
